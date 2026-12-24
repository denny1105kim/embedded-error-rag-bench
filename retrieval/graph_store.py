"""Lightweight in-memory metadata graph over the case records (NetworkX).

The graph is built with deterministic rules from the structured fields of each
record: no LLM and no embeddings, so the same corpus always gives the same graph.

    Case --HAS_ERROR_TYPE--> ErrorType     Case --PLATFORM--> Platform
    Case --TOOLCHAIN-------> Toolchain     Case --LANGUAGE--> Language
    Case --IN_DOMAIN-------> Domain        Case --MENTIONS--> Keyword

Cases are connected only through attribute nodes, and traversal stops after
two edges (case -> attribute -> case); there is no recursive expansion.
Case nodes are id strings, attribute nodes are ("NodeType", value) tuples.
"""
import hashlib
import json
import math
import os
import pickle
import re
import time

SCHEMA_VERSION = "g1"
SCALAR_FIELDS = [("error_type", "ErrorType"), ("toolchain_family", "ToolchainFamily"),
                 ("platform", "Platform"), ("language", "Language")]
LIST_FIELDS = [("domains", "Domain"), ("keywords", "Keyword")]


def _normalize_value(value):
    return str(value).strip().lower()


class GraphStore:
    def __init__(self, index_dir):
        import networkx  # noqa: F401  (needed to unpickle the graph)
        with open(os.path.join(index_dir, "graph.pkl"), "rb") as f:
            data = pickle.load(f)
        self.g = data["graph"]
        self.weight = data["attr_weight"]        # attribute node -> 1 / log(1 + degree)
        self.kw_by_first = data["kw_by_first"]   # first token of a keyword -> [keywords]
        self.meta = data["meta"]
        with open(os.path.join(index_dir, "docs.jsonl"), encoding="utf-8") as f:
            self.docs_by_id = {d["id"]: d for d in map(json.loads, filter(str.strip, f))}
        self._kw_regex = {}

    # ── Graph: deterministic lexical entry through Keyword nodes ────────────
    # Classification labels such as ErrorType never appear in the raw error
    # text, so they are not used as entry points; they only contribute during
    # expansion in the Vector+Graph config.
    def match_keywords(self, query):
        from retrieval.engine import normalize_error, tokenize
        q = normalize_error(query).lower()
        candidates = set()
        for token in set(tokenize(q)):
            candidates.update(self.kw_by_first.get(token, ()))
        matched = []
        for kw in candidates:
            regex = self._kw_regex.get(kw)
            if regex is None:
                regex = self._kw_regex[kw] = re.compile(
                    r"(?<![A-Za-z0-9_])" + re.escape(kw) + r"(?![A-Za-z0-9_])")
            if regex.search(q):
                matched.append(kw)
        return sorted(matched)  # fixed order keeps the result deterministic

    def retrieve(self, query, k=5, exclude_ids=None, timings=None):
        """Cases linked to the keyword nodes that occur verbatim in the query."""
        t0 = time.perf_counter()
        matched = self.match_keywords(query)
        score = {}
        for kw in matched:
            node = ("Keyword", kw)
            w = self.weight.get(node, 0.0)
            for case in self.g.neighbors(node):
                score[case] = score.get(case, 0.0) + w
        for case_id in set(exclude_ids or ()):
            score.pop(case_id, None)
        top = sorted(score, key=lambda c: (-score[c], c))[:k]  # ties: id order
        if timings is not None:
            timings["graph_ms"] = (time.perf_counter() - t0) * 1000
        return [{**self.docs_by_id[c], "_gscore": round(score[c], 5), "_matched_kw": len(matched)}
                for c in top if c in self.docs_by_id]

    # ── Vector+Graph: dense seeds -> attribute-mediated expansion -> re-rank ─
    #   seed part    1 / (60 + r) for the seed at dense rank r, 0 for other cases
    #   graph part   sum of w(a) over the attributes a case shares with a seed
    #   A seed gets no credit for attributes that only it is attached to.
    def expand_and_rank(self, seeds, k=5, exclude_ids=None, timings=None):
        t0 = time.perf_counter()
        seed_ids = [s["id"] for s in seeds]
        seeds_per_attr = {}
        for sid in seed_ids:
            if sid in self.g:
                for attr in self.g.neighbors(sid):
                    seeds_per_attr[attr] = seeds_per_attr.get(attr, 0) + 1
        score = {}
        for attr in seeds_per_attr:
            w = self.weight.get(attr, 0.0)
            for case in self.g.neighbors(attr):
                score[case] = score.get(case, 0.0) + w
        for rank, sid in enumerate(seed_ids, 1):
            if sid in self.g:
                own_only = sum(self.weight.get(a, 0.0) for a in self.g.neighbors(sid)
                               if seeds_per_attr.get(a) == 1)
                score[sid] = score.get(sid, 0.0) - own_only
            score[sid] = score.get(sid, 0.0) + 1.0 / (60 + rank)
        for case_id in set(exclude_ids or ()):
            score.pop(case_id, None)
        top = sorted(score, key=lambda c: (-score[c], c))[:k]
        if timings is not None:
            timings["graph_expand_ms"] = (time.perf_counter() - t0) * 1000
        return [{**self.docs_by_id[c], "_gscore": round(score[c], 5)}
                for c in top if c in self.docs_by_id]

    def stats(self):
        import collections
        nodes = collections.Counter("Case" if isinstance(n, str) else n[0] for n in self.g.nodes)
        edges = collections.Counter((v if isinstance(u, str) else u)[0] for u, v in self.g.edges)
        return {"schema_version": self.meta["schema_version"], "nodes": self.g.number_of_nodes(),
                "edges": self.g.number_of_edges(), "node_types": dict(nodes),
                "edges_by_attribute": dict(edges), "corpus_sha256": self.meta["corpus_sha256"]}


def build_graph(corpus_path, index_dir):
    """Build graph.pkl from the corpus JSONL. Returns the build metadata."""
    import networkx as nx
    from retrieval.engine import tokenize
    t0 = time.time()
    g = nx.Graph()
    kw_by_first = {}
    with open(corpus_path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            record = json.loads(line)
            case_id = record["id"]
            g.add_node(case_id)
            attrs = []
            for field, node_type in SCALAR_FIELDS:
                value = record.get(field)
                if value:
                    attrs.append((node_type, _normalize_value(value)))
            for field, node_type in LIST_FIELDS:
                for value in (record.get(field) or []):
                    if value and str(value).strip():
                        attrs.append((node_type, _normalize_value(value)))
            for node in attrs:
                g.add_edge(case_id, node)
                if node[0] == "Keyword":
                    tokens = tokenize(node[1])
                    if tokens:
                        kw_by_first.setdefault(tokens[0], set()).add(node[1])
    # Inverse log degree: an attribute shared by many cases says little.
    weight = {n: 1.0 / math.log(1 + g.degree(n)) for n in g.nodes if not isinstance(n, str)}
    with open(corpus_path, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    meta = {"schema_version": SCHEMA_VERSION, "corpus_sha256": sha, "build_sec": round(time.time() - t0, 1)}
    os.makedirs(index_dir, exist_ok=True)
    with open(os.path.join(index_dir, "graph.pkl"), "wb") as f:
        pickle.dump({"graph": g, "attr_weight": weight,
                     "kw_by_first": {k: sorted(v) for k, v in kw_by_first.items()}, "meta": meta}, f)
    return meta
