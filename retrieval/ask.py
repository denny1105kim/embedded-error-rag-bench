#!/usr/bin/env python3
"""Diagnose one build or runtime error from the command line.

    python -m retrieval.ask "undefined reference to `pthread_create'"
    make 2>&1 | python -m retrieval.ask --stdin --config dense
    python -m retrieval.ask --file error.txt --no-llm        # show the retrieved cases only

Prints the cases retrieved from the local index and, unless --no-llm is given,
the answer of a local model served by Ollama. Nothing leaves the machine.
"""
import argparse
import os
import sys

from retrieval.engine import Retriever, build_prompt, ollama_generate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OPTIONS = {"temperature": 0.1, "num_ctx": 8192, "seed": 20260902, "num_predict": 600}
NON_REASONING = ("qwen3:8b", "qwen3.5:4b", "qwen3:4b-instruct-2507-q4_K_M")  # run with think=False
RULE = "-" * 72


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("error", nargs="*", help="error text")
    ap.add_argument("--stdin", action="store_true", help="read the error from stdin")
    ap.add_argument("--file", help="read the error from a file")
    ap.add_argument("--index", default=os.path.join(ROOT, "index"))
    ap.add_argument("--config", default="hybrid", choices=["none", *Retriever.CONFIGS])
    ap.add_argument("--model", default="qwen3:8b", help="Ollama tag of the generator")
    ap.add_argument("--ollama-url", default=os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"),
                    help="Ollama address (default: its standard port; bench/serve.sh listens on 11435)")
    ap.add_argument("--no-llm", action="store_true", help="retrieval only, no generation")
    args = ap.parse_args()

    if args.stdin:
        query = sys.stdin.read()
    elif args.file:
        with open(args.file, encoding="utf-8", errors="replace") as f:
            query = f.read()
    else:
        query = " ".join(args.error)
    query = query.strip()
    if not query:
        ap.error("no error text given; pass it as an argument or use --stdin / --file")

    hits = []
    if args.config != "none":
        retriever = Retriever(args.index)
        hits, ms, _ = retriever.search(args.config, query)
        print(f"{RULE}\n{args.config}: {len(hits)} cases from {retriever.vectors.meta['docs']:,} "
              f"records in {ms:.1f} ms\n{RULE}")
        for n, d in enumerate(hits, 1):
            print(f"[{n}] ({d.get('error_type', '')}) {d.get('summary', '')[:100]}")
            print(f"    fix: {' '.join(d.get('fix', '').split())[:160]}")
            if d.get("url"):
                print(f"    {d['url']}")
    if args.no_llm:
        return

    think = False if args.model in NON_REASONING else None
    out = ollama_generate(args.ollama_url, args.model, build_prompt(query, hits), OPTIONS, think)
    seconds = out.get("total_duration", 0) / 1e9
    print(f"{RULE}\n{args.model}: {out.get('prompt_eval_count', 0)} prompt tokens, "
          f"{out.get('eval_count', 0)} output tokens, {seconds:.1f} s\n{RULE}")
    print(out.get("response", "").strip())


if __name__ == "__main__":
    main()
