"""Retrieval engine: Dense, Hybrid (Dense + BM25, fused with RRF), Graph and Vector+Graph.

Everything runs offline once the index is built and the models are pulled:
retrieval is CPU-only over local files, generation is a localhost call to Ollama.
"""
import json
import os
import pickle
import re
import time
import urllib.request

from retrieval.graph_store import GraphStore

EMBED_MODEL = "BAAI/bge-small-en-v1.5"
TOP_K, POOL, RRF_K = 5, 30, 60
CLIP = 420  # characters kept per field of a retrieved case

# Paths, line numbers and addresses in a diagnostic are noise for matching:
# a fix for /home/alice/build/libfoo.a applies just as well to /opt/ci/libfoo.a.
_NORMALIZERS = [
    (re.compile(r"(/[\w.+-]+)+/"), "PATH/"),
    # The replacement needs a doubled backslash: re.sub reads it as a template,
    # so a lone trailing backslash raises "bad escape (end of pattern)".
    (re.compile(r"[A-Za-z]:\\(?:[\w .+-]+\\)+"), "PATH\\\\"),
    (re.compile(r":\d+:\d+"), ":LINE:COL"),
    (re.compile(r":\d+:"), ":LINE:"),
    (re.compile(r"0x[0-9a-fA-F]+"), "0xADDR"),
]


def normalize_error(text):
    text = " ".join((text or "").split())
    for pattern, replacement in _NORMALIZERS:
        text = pattern.sub(replacement, text)
    return text


def tokenize(text):
    return re.findall(r"[A-Za-z0-9_+#.]+", (text or "").lower())


# ── prompts ─────────────────────────────────────────────────────────────────
RAG_PROMPT = """Fix this embedded C/C++ error.

Reference solutions to similar errors:
{context}

Error:
{query}

Prefer the exact flag, package, path, or setting a reference names. Only if every
reference is about a different component, answer from your own knowledge instead.

Cause: <one sentence>
Fix: <the exact command, flag, config line, or code>
"""

NO_RAG_PROMPT = """Fix this embedded C/C++ error.

Error:
{query}

Cause: <one sentence>
Fix: <the exact command, flag, config line, or code>
"""


def build_prompt(query, hits, clip=CLIP):
    """Prompt for one question. With no hits the model answers from its own knowledge.

    Each retrieved case contributes its error type, normalized error, root cause
    and fix. Fields are clipped rather than dropping cases: small models tend to
    ignore late context, so short entries lose less than fewer entries.
    """
    if not hits:
        return NO_RAG_PROMPT.format(query=query.strip())

    def cut(value):
        return " ".join((value or "").split())[:clip]

    blocks = []
    for n, doc in enumerate(hits, 1):
        lines = [f"[{n}] ({doc.get('error_type', '')}) {cut(doc.get('normalized_error'))}",
                 f"    Cause: {cut(doc.get('root_cause'))}",
                 f"    Fix: {cut(doc.get('fix'))}"]
        if doc.get("check_rule"):
            lines.append(f"    Check: {cut(doc['check_rule'])}")
        blocks.append("\n".join(lines))
    return RAG_PROMPT.format(context="\n\n".join(blocks), query=query.strip())


# ── vector + lexical index ──────────────────────────────────────────────────
class VectorStore:
    """FAISS inner-product index and BM25 over the same case records."""

    def __init__(self, index_dir, embed_model=EMBED_MODEL):
        import faiss
        self.faiss = faiss.read_index(os.path.join(index_dir, "vectors.faiss"))
        with open(os.path.join(index_dir, "bm25.pkl"), "rb") as f:
            self.bm25 = pickle.load(f)
        with open(os.path.join(index_dir, "docs.jsonl"), encoding="utf-8") as f:
            self.docs = [json.loads(line) for line in f if line.strip()]
        with open(os.path.join(index_dir, "meta.json")) as f:
            self.meta = json.load(f)
        self.embed_model = embed_model
        self._embedder = None  # loaded lazily: lexical-only use never pays for it

    @property
    def embedder(self):
        if self._embedder is None:
            from sentence_transformers import SentenceTransformer
            self._embedder = SentenceTransformer(self.embed_model, device="cpu")
        return self._embedder

    def retrieve(self, query, k=TOP_K, pool=POOL, rrf_k=RRF_K, exclude_ids=None,
                 mode="hybrid", timings=None):
        """Rank the corpus by dense similarity, BM25, or both fused with RRF.

        RRF is used instead of score averaging because inner products and BM25
        scores are on incomparable scales; only the rankings are comparable.
        Each mode does only its own work (sparse never embeds), so the timings
        reflect what a deployment of that mode would pay. Ties keep insertion
        order: dense ranks first, then sparse ranks.
        """
        if mode not in ("hybrid", "dense", "sparse"):
            raise ValueError(f"unknown retrieval mode: {mode}")
        q = normalize_error(query)
        dense_rank, sparse_rank = {}, {}
        if mode in ("hybrid", "dense"):
            t0 = time.perf_counter()
            qv = self.embedder.encode([q], normalize_embeddings=True).astype("float32")
            if timings is not None:
                timings["embedding_ms"] = (time.perf_counter() - t0) * 1000
            t0 = time.perf_counter()
            _, dense_idx = self.faiss.search(qv, min(pool, len(self.docs)))
            dense_rank = {int(i): r for r, i in enumerate(dense_idx[0]) if i >= 0}
            if timings is not None:
                timings["dense_ms"] = (time.perf_counter() - t0) * 1000

        if mode in ("hybrid", "sparse"):
            t0 = time.perf_counter()
            scores = self.bm25.get_scores(tokenize(q))
            sparse_idx = sorted(range(len(scores)), key=lambda i: -scores[i])[:pool]
            sparse_rank = {i: r for r, i in enumerate(sparse_idx)}
            if timings is not None:
                timings["sparse_ms"] = (time.perf_counter() - t0) * 1000

        t0 = time.perf_counter()
        fused = {}
        for i, r in dense_rank.items():
            fused[i] = fused.get(i, 0.0) + 1.0 / (rrf_k + r + 1)
        for i, r in sparse_rank.items():
            fused[i] = fused.get(i, 0.0) + 1.0 / (rrf_k + r + 1)
        # Source-case-excluded condition: drop the record a question was built
        # from, so the model cannot read back its own reference fix.
        if exclude_ids:
            excluded = set(exclude_ids)
            fused = {i: v for i, v in fused.items() if self.docs[i].get("id") not in excluded}
        top = sorted(fused, key=lambda i: -fused[i])[:k]
        if timings is not None:
            timings["fusion_ms"] = (time.perf_counter() - t0) * 1000
        return [{**self.docs[i], "_rrf": round(fused[i], 5),
                 "_dense_rank": dense_rank.get(i), "_sparse_rank": sparse_rank.get(i)}
                for i in top]


# ── the four retrieval configs behind one call ──────────────────────────────
class Retriever:
    """Loads the index once and serves every retrieval config of the benchmark."""

    CONFIGS = ("dense", "hybrid", "graph", "vecgraph")

    def __init__(self, index_dir, embed_model=EMBED_MODEL):
        t0 = time.perf_counter()
        self.index_dir = index_dir
        self.vectors = VectorStore(index_dir, embed_model)
        self.graph = GraphStore(index_dir)
        self.vectors.embedder.encode(["warmup"], normalize_embeddings=True)
        self.load_s = round(time.perf_counter() - t0, 2)

    def search(self, config, query, exclude_ids=None, k=TOP_K):
        """Returns (hits, total retrieval ms, per-stage timings)."""
        timings = {}
        t0 = time.perf_counter()
        if config == "graph":
            hits = self.graph.retrieve(query, k=k, exclude_ids=exclude_ids, timings=timings)
        elif config == "vecgraph":
            seeds = self.vectors.retrieve(query, k=k, pool=POOL, rrf_k=RRF_K, exclude_ids=exclude_ids,
                                          mode="dense", timings=timings)
            hits = self.graph.expand_and_rank(seeds, k=k, exclude_ids=exclude_ids, timings=timings)
        elif config in ("dense", "hybrid"):
            hits = self.vectors.retrieve(query, k=k, pool=POOL, rrf_k=RRF_K, exclude_ids=exclude_ids,
                                         mode=config, timings=timings)
        else:
            raise ValueError(f"unknown retrieval config: {config}")
        return hits, (time.perf_counter() - t0) * 1000, timings


# ── generation ──────────────────────────────────────────────────────────────
def ollama_generate(url, model, prompt, options, think=None, timeout=1800):
    """One non-streaming call to Ollama's /api/generate; returns the raw response dict.

    `think=False` turns off the reasoning mode of models that have one, so every
    model answers under the same output contract. None leaves the field out.
    """
    body = {"model": model, "prompt": prompt, "stream": False, "options": options}
    if think is not None:
        body["think"] = think
    request = urllib.request.Request(f"{url}/api/generate", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())
