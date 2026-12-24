#!/usr/bin/env python3
"""List the pairs of records that might describe the same case.

    python -m retrieval.build_index --corpus data/check/merged.jsonl --out data/check/index
    python corpus/check/pairs.py --records data/check/merged.jsonl --index data/check/index \\
        --out data/check/pairs.jsonl

A pair is a candidate when
  same_error   both records have the same normalized error string (compared in
               lower case), or
  embedding    one record is among the five nearest neighbours of the other in
               the dense index and their cosine similarity is at least 0.92.

Whether a candidate pair really is the same case is decided by the judge
(judge.py duplicates).
"""
import argparse
import collections
import itertools
import json

THRESHOLD = 0.92
NEIGHBOURS = 5


def same_error_pairs(records):
    groups = collections.defaultdict(list)
    for r in records:
        groups[r["error_signature"]["normalized_error"].strip().lower()].append(r["id"])
    for text, ids in groups.items():
        if text and len(ids) > 1:
            yield from itertools.combinations(sorted(ids), 2)


def embedding_pairs(index_dir):
    import faiss

    with open(f"{index_dir}/docs.jsonl", encoding="utf-8") as f:
        ids = [json.loads(line)["id"] for line in f]
    index = faiss.read_index(f"{index_dir}/vectors.faiss")
    vectors = index.reconstruct_n(0, index.ntotal)
    scores, neighbours = index.search(vectors, NEIGHBOURS + 1)
    for i in range(len(vectors)):
        for score, j in zip(scores[i], neighbours[i]):
            if j != i and score >= THRESHOLD:
                yield tuple(sorted((ids[i], ids[j]))), round(float(score), 4)


def candidate_pairs(records, index_dir):
    pairs = {}
    for pair in same_error_pairs(records):
        pairs.setdefault(pair, {"candidate": set(), "cos": None})["candidate"].add("same_error")
    for pair, cos in embedding_pairs(index_dir):
        entry = pairs.setdefault(pair, {"candidate": set(), "cos": None})
        entry["candidate"].add("embedding")
        entry["cos"] = cos
    return [{"a": a, "b": b, "candidate": sorted(e["candidate"]), "cos": e["cos"]} for (a, b), e in sorted(pairs.items())]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--records", required=True)
    ap.add_argument("--index", required=True, help="index built from the same records (retrieval.build_index)")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(args.records, encoding="utf-8") as f:
        records = [json.loads(line) for line in f if line.strip()]
    pairs = candidate_pairs(records, args.index)
    with open(args.out, "w", encoding="utf-8") as f:
        for p in pairs:
            f.write(json.dumps(p) + "\n")
    n = collections.Counter(c for p in pairs for c in p["candidate"])
    print(f"{len(pairs)} pairs (same_error {n['same_error']}, embedding {n['embedding']})")


if __name__ == "__main__":
    main()
