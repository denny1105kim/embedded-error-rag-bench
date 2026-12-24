#!/usr/bin/env python3
"""Run the 28 external questions (not drawn from the corpus) through the same pipeline.

    python -m bench.run_external [model ...]

These questions have no source record in the corpus, so nothing is excluded
from retrieval. In the thesis this set was run on the workstation only and is
reported as a separate reference. Ledger: <out>/external/answers/<model>.jsonl
"""
import argparse
import json
import os
import time

from bench.config import (CONFIGS, DEFAULT_OLLAMA_URL, GENERATION_OPTIONS, MODELS, ROOT, model_tag,
                          stay_offline)
from bench.run_bench import Ollama, ledger, load_questions
from retrieval.engine import Retriever, build_prompt


def main():
    stay_offline()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("models", nargs="*", help="Ollama tags to run (default: all 13)")
    ap.add_argument("--index", default=os.path.join(ROOT, "index"))
    ap.add_argument("--questions", default=os.path.join(ROOT, "data/questions/external28.jsonl"))
    ap.add_argument("--out", default=os.path.join(ROOT, "runs"), help="output root (default: runs/)")
    ap.add_argument("--ollama-url", default=os.environ.get("OLLAMA_URL", DEFAULT_OLLAMA_URL))
    args = ap.parse_args()

    out_dir = os.path.join(args.out, "external", "answers")
    os.makedirs(out_dir, exist_ok=True)
    questions = load_questions(args.questions)
    ollama = Ollama(args.ollama_url)
    retriever = Retriever(args.index)
    for model, think in MODELS:
        if args.models and model not in args.models:
            continue
        path = os.path.join(out_dir, model_tag(model) + ".jsonl")
        done = ledger(path)
        todo = [(c, q) for c in CONFIGS for q in questions if (c, q["id"]) not in done]
        if not todo:
            continue
        ollama.unload_all()
        ollama.generate(model, "ok", GENERATION_OPTIONS, think)
        print(f"[external] -- {model}: {len(todo)} requests", flush=True)
        for config, q in todo:
            t0 = time.perf_counter()
            if config == "none":
                hits, retrieval_ms = [], 0.0
            else:
                hits, retrieval_ms, _ = retriever.search(config, q["question"])
            out = ollama.generate(model, build_prompt(q["question"], hits), GENERATION_OPTIONS, think)
            row = {"model": model, "config": config, "id": q["id"],
                   "retrieved_ids": [h["id"] for h in hits], "retrieval_ms": round(retrieval_ms, 2),
                   "e2e_ms": round((time.perf_counter() - t0) * 1000, 1),
                   "output_tokens": out.get("eval_count"), "answer": out.get("response", "")}
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    ollama.unload_all()
    print("[external] done", flush=True)


if __name__ == "__main__":
    main()
