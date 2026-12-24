#!/usr/bin/env python3
"""Cut the candidates into shards for the LLM extraction step.

    python corpus/extract/make_shards.py --candidates data/candidates.jsonl --out data/extract/shards

Each shard holds 40 candidates trimmed to the fields the extractor reads:
the domains from the rule-based gates, the problem title, the raw error, the
surrounding context and the solution evidence (accepted answer or patch).
"""
import argparse
import json
import os


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--candidates", default="data/candidates.jsonl")
    ap.add_argument("--out", default="data/extract/shards")
    ap.add_argument("--per-shard", type=int, default=40)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    def flush(shard, idx):
        with open(f"{args.out}/shard_{idx:04d}.jsonl", "w", encoding="utf-8") as f:
            for c in shard:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")

    shard, idx, n = [], 0, 0
    for line in open(args.candidates, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        c = json.loads(line)
        shard.append({
            "id": c["id"], "domains": c.get("domains") or [],
            "problem": (c.get("problem_hint") or "")[:600],
            "raw_error": (c.get("raw_error_hint") or "")[:3000],
            "context": (c.get("context") or "")[:2000],
            "solution": (c.get("solution_evidence") or "")[:3000],
        })
        n += 1
        if len(shard) >= args.per_shard:
            flush(shard, idx)
            shard = []
            idx += 1
    if shard:
        flush(shard, idx)
        idx += 1
    print(f"{n:,} candidates -> {idx} shards in {args.out}")


if __name__ == "__main__":
    main()
