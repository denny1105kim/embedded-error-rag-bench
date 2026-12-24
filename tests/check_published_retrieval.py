#!/usr/bin/env python3
"""Check that an index built from data/corpus reproduces the published retrieval results.

    make index
    python tests/check_published_retrieval.py index        # or: make retrieval-check

For every question, retrieval config and condition it compares the retrieved
case ids with those stored in results/answers/ (400 combinations).
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
from analysis.common import MODELS, RAG_CONFIGS, load_answers, load_questions  # noqa: E402
from retrieval.engine import Retriever  # noqa: E402


def main(index_dir):
    retriever = Retriever(index_dir)
    questions = load_questions("eval50")
    mismatches = cells = 0
    for condition in ("exclude", "include"):
        stored = {(r["config"], r["id"]): r["retrieved_ids"]
                  for r in load_answers("workstation", condition, MODELS[0])}
        for config in RAG_CONFIGS:
            for q in questions:
                exclude = [q["id"]] if condition == "exclude" else []
                hits, _, _ = retriever.search(config, q["question"], exclude_ids=exclude)
                cells += 1
                if [h["id"] for h in hits] != stored[(config, q["id"])]:
                    mismatches += 1
                    print(f"mismatch: {condition} {config} question {q['no']}")
    print(f"{cells - mismatches}/{cells} retrieval results identical to the published runs")
    return mismatches


if __name__ == "__main__":
    sys.exit(1 if main(sys.argv[1]) else 0)
