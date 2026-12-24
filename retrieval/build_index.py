#!/usr/bin/env python3
"""Build the retrieval index from a corpus of case records.

    python -m retrieval.build_index --corpus data/corpus/records.jsonl --out index

Writes into --out:
    vectors.faiss   bge-small-en-v1.5 embeddings, exact inner-product search
    bm25.pkl        BM25 over the same text
    docs.jsonl      the fields the prompt builder needs, one line per case
    graph.pkl       keyword / metadata graph (see retrieval/graph_store.py)
    meta.json       sizes and build time

Embeddings run on CPU on purpose: the GPU, when there is one, is left to the
generator, and bge-small is small enough that encoding is not the bottleneck.
The index is exact (IndexFlatIP); at a few thousand records there is no reason
to trade accuracy for approximate search.
"""
import argparse
import json
import os
import pickle
import time

from retrieval.engine import EMBED_MODEL, tokenize
from retrieval.graph_store import build_graph


def retrieval_text(record):
    """The text that is embedded and indexed for one case."""
    text = record.get("positive_text") or (record.get("retrieval") or {}).get("positive_text")
    if text:
        return text
    sig, ck = record.get("error_signature", {}), record.get("compact_knowledge", {})
    return "\n".join(filter(None, [
        sig.get("normalized_error") or sig.get("raw_error"),
        f"Problem: {ck.get('problem', '')}" if ck.get("problem") else "",
        f"Root cause: {ck.get('root_cause', '')}" if ck.get("root_cause") else "",
        f"Fix: {ck.get('fix', '')}" if ck.get("fix") else "",
    ]))


def slim_doc(record, text):
    sig, ck = record.get("error_signature", {}), record.get("compact_knowledge", {})
    return {
        "id": record.get("id", ""),
        "error_type": record.get("error_type", ""),
        "error_class": record.get("error_class", ""),
        "fix_scope": record.get("fix_scope", ""),
        "check_pattern": record.get("check_pattern", ""),
        "check_rule": record.get("check_rule", ""),
        "language": record.get("language", ""),
        "normalized_error": sig.get("normalized_error", ""),
        "summary": ck.get("summary", ""),
        "problem": ck.get("problem", ""),
        "root_cause": ck.get("root_cause", ""),
        "fix": ck.get("fix", ""),
        "patch_hint": ck.get("patch_hint", ""),
        "url": record.get("evidence", {}).get("url", ""),
        "text": text,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corpus", default="data/corpus/records.jsonl")
    ap.add_argument("--out", default="index")
    ap.add_argument("--model", default=EMBED_MODEL)
    ap.add_argument("--batch", type=int, default=128)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    records, seen, duplicates = [], set(), 0
    with open(args.corpus, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            record = json.loads(line)
            # A repeated id would spend top-k slots on the same case twice.
            if record.get("id") in seen:
                duplicates += 1
                continue
            seen.add(record.get("id"))
            records.append(record)
    texts = [retrieval_text(r) for r in records]
    print(f"[index] {len(records):,} records from {args.corpus}"
          + (f" ({duplicates:,} repeated ids skipped)" if duplicates else ""))

    t0 = time.time()
    import faiss
    from rank_bm25 import BM25Okapi
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(args.model, device="cpu")
    emb = model.encode(texts, batch_size=args.batch, show_progress_bar=True,
                       normalize_embeddings=True).astype("float32")
    index = faiss.IndexFlatIP(emb.shape[1])
    index.add(emb)
    faiss.write_index(index, os.path.join(args.out, "vectors.faiss"))

    with open(os.path.join(args.out, "bm25.pkl"), "wb") as f:
        pickle.dump(BM25Okapi([tokenize(t) for t in texts]), f)

    with open(os.path.join(args.out, "docs.jsonl"), "w", encoding="utf-8") as f:
        for record, text in zip(records, texts):
            f.write(json.dumps(slim_doc(record, text), ensure_ascii=False) + "\n")

    graph_meta = build_graph(args.corpus, args.out)

    size = {name: os.path.getsize(os.path.join(args.out, name))
            for name in ("vectors.faiss", "bm25.pkl", "docs.jsonl", "graph.pkl")}
    meta = {"docs": len(records), "dim": int(emb.shape[1]), "embed_model": args.model,
            "bytes": size, "index_total_mb": round(sum(size.values()) / 1024 / 1024, 1),
            "graph": graph_meta, "build_sec": round(time.time() - t0, 1)}
    with open(os.path.join(args.out, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
