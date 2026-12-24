#!/usr/bin/env python3
"""Run the benchmark: retrieve -> build prompt -> generate, one request at a time.

    python -m bench.run_bench --device workstation --condition exclude
    python -m bench.run_bench --device laptop --condition include qwen3:8b
    python -m bench.run_bench --device workstation --replay my-model:tag

For every model x retrieval config x question the runner records the answer,
the retrieved case ids and the timings. The same code runs on both devices;
`--device laptop` forces CPU inference (num_gpu=0) and asserts that nothing was
loaded on a GPU. Grading is a separate step (bench/judge_answers.py).

Conditions
    exclude   the case a question was built from is removed from the search results
    include   it is left in (No-RAG is skipped: it does not depend on the corpus)

Replay
    --replay  skip the search and give the model the cases that the published
              runs retrieved for the same question, config and condition. No
              index is needed, and a model that was not part of the study
              sees exactly the published prompts.

The ledger <out>/answers/<device>/<condition>/<model>.jsonl is append-only, so
an interrupted run resumes where it stopped. New runs go to runs/ by default
and never touch the published ledgers in results/.
"""
import argparse
import json
import os
import subprocess
import time
import urllib.request

from bench.config import (DEFAULT_OLLAMA_URL, GENERATION_OPTIONS, MODELS, ROOT, configs_for, model_tag,
                          stay_offline)
from retrieval.engine import Retriever, build_prompt, ollama_generate


class Ollama:
    def __init__(self, url):
        self.url = url

    def get(self, path):
        with urllib.request.urlopen(self.url + path, timeout=30) as r:
            return json.loads(r.read())

    def generate(self, model, prompt, options, think):
        return ollama_generate(self.url, model, prompt, options, think)

    def unload_all(self):
        for m in self.get("/api/ps").get("models", []):
            body = json.dumps({"model": m["name"], "keep_alive": 0}).encode()
            request = urllib.request.Request(self.url + "/api/generate", data=body,
                                             headers={"Content-Type": "application/json"})
            urllib.request.urlopen(request, timeout=1800).read()
        time.sleep(3)


# ── memory probes (Linux) ───────────────────────────────────────────────────
def rss_self_mb():
    with open("/proc/self/status") as f:
        return next(int(line.split()[1]) // 1024 for line in f if line.startswith("VmRSS"))


def rss_ollama_mb():
    out = subprocess.run(["ps", "-eo", "rss,args"], capture_output=True, text=True).stdout
    return round(sum(int(line.split()[0]) for line in out.splitlines()[1:]
                     if "ollama" in line and ("serve" in line or "llama-server" in line or "runner" in line)) / 1024)


def gpu_used_mb():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
        return int(out.split()[0])
    except Exception:  # no GPU or no nvidia-smi
        return None


def meminfo():
    with open("/proc/meminfo") as f:
        d = {k: int(v.split()[0]) // 1024 for k, v in (line.split(":") for line in f)}
    return {"avail_mb": d["MemAvailable"], "swap_used_mb": d["SwapTotal"] - d["SwapFree"]}


class Replay:
    """Serves the retrieval results of the published runs instead of searching.

    Retrieval is deterministic: for a given question, config and condition every
    published run retrieved the same cases, so they can be looked up in
    data/corpus by id. Retrieval time is not measured in this mode.
    """
    load_s = 0.0

    def __init__(self, condition):
        from analysis.common import MODELS as PUBLISHED, load_answers
        from retrieval.build_index import retrieval_text, slim_doc
        self.docs = {}
        with open(os.path.join(ROOT, "data/corpus/records.jsonl"), encoding="utf-8") as f:
            for line in f:
                record = json.loads(line)
                self.docs[record["id"]] = slim_doc(record, retrieval_text(record))
        self.ids = {(r["config"], r["id"]): r["retrieved_ids"]
                    for r in load_answers("workstation", condition, PUBLISHED[0])}

    def hits(self, config, question_id):
        return [self.docs[i] for i in self.ids[(config, question_id)]]


def ledger(path):
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as f:
        return {(r["config"], r["id"]) for r in map(json.loads, f)}


def load_questions(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def main():
    stay_offline()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("models", nargs="*", help="Ollama tags to run (default: all 13)")
    ap.add_argument("--device", choices=["laptop", "workstation"], required=True)
    ap.add_argument("--condition", choices=["exclude", "include"], default="exclude")
    ap.add_argument("--index", default=os.path.join(ROOT, "index"))
    ap.add_argument("--questions", default=os.path.join(ROOT, "data/questions/eval50.jsonl"))
    ap.add_argument("--out", default=os.path.join(ROOT, "runs"), help="output root (default: runs/)")
    ap.add_argument("--ollama-url", default=os.environ.get("OLLAMA_URL", DEFAULT_OLLAMA_URL))
    ap.add_argument("--replay", action="store_true",
                    help="use the retrieved cases of the published runs instead of searching (no index needed)")
    ap.add_argument("--no-think", action="store_true",
                    help="turn reasoning output off for tags that are not listed in bench/config.py")
    args = ap.parse_args()

    options = dict(GENERATION_OPTIONS)
    if args.device == "laptop":
        options["num_gpu"] = 0
    out_dir = os.path.join(args.out, "answers", args.device, args.condition)
    os.makedirs(out_dir, exist_ok=True)
    questions = load_questions(args.questions)
    configs = configs_for(args.condition)
    ollama = Ollama(args.ollama_url)
    retriever = Replay(args.condition) if args.replay else Retriever(args.index)
    print(f"[bench] {args.device} / {args.condition}: "
          + ("replaying published retrieval results" if args.replay
             else f"retrieval layer loaded in {retriever.load_s}s") + f", RSS {rss_self_mb()} MB", flush=True)

    # Tags given on the command line may be models outside the study.
    known = dict(MODELS)
    run_list = [(m, known.get(m, False if args.no_think else None)) for m in args.models] if args.models else MODELS
    available = {m["name"] for m in ollama.get("/api/tags")["models"]}
    for model, think in run_list:
        if model not in available:
            print(f"[bench] not pulled, skipping: {model}", flush=True)
            continue
        path = os.path.join(out_dir, model_tag(model) + ".jsonl")
        done = ledger(path)
        todo = [(c, q) for c in configs for q in questions if (c, q["id"]) not in done]
        if not todo:
            print(f"[bench] already complete: {model}", flush=True)
            continue

        # Load the model once and record its footprint before timing anything.
        ollama.unload_all()
        gpu_before, mem_before = gpu_used_mb(), meminfo()
        t0 = time.perf_counter()
        warm = ollama.generate(model, "ok", options, think)
        cold_ms = (time.perf_counter() - t0) * 1000
        time.sleep(2)
        loaded = ollama.get("/api/ps")["models"]
        meta = {"device": args.device, "condition": args.condition, "model": model, "think": think,
                "gen_options": options,
                "digest": loaded[0].get("digest", "")[:12] if loaded else None,
                "cold_first_response_ms": round(cold_ms),
                "load_ms": round(warm.get("load_duration", 0) / 1e6),
                "ollama_ps_size_mb": round(loaded[0]["size"] / 1048576) if loaded else None,
                "size_vram_mb": round(loaded[0].get("size_vram", 0) / 1048576) if loaded else None,
                "gpu_used_before_mb": gpu_before, "gpu_used_after_warmup_mb": gpu_used_mb(),
                "ollama_rss_after_warmup_mb": rss_ollama_mb(), "bench_rss_mb": rss_self_mb(),
                "mem_before": mem_before, "mem_after_warmup": meminfo(),
                "retrieval_load_s": retriever.load_s, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
        with open(os.path.join(out_dir, model_tag(model) + ".meta.json"), "w") as f:
            json.dump(meta, f, indent=1)
        print(f"[bench] -- {model}: load {meta['load_ms']} ms, VRAM {meta['size_vram_mb']} MB, "
              f"{len(todo)} requests to go", flush=True)
        if args.device == "laptop":
            assert not meta["size_vram_mb"], "model was loaded on a GPU; the laptop condition is CPU-only"

        for n, (config, q) in enumerate(todo):
            t_e2e = time.perf_counter()
            if config == "none":
                hits, retrieval_ms, timings = [], 0.0, {}
            elif args.replay:
                hits, retrieval_ms, timings = retriever.hits(config, q["id"]), 0.0, {}
            else:
                exclude = [q["id"]] if args.condition == "exclude" else []
                hits, retrieval_ms, timings = retriever.search(config, q["question"], exclude_ids=exclude)
            prompt = build_prompt(q["question"], hits)
            try:
                t0 = time.perf_counter()
                out = ollama.generate(model, prompt, options, think)
                generation_ms = (time.perf_counter() - t0) * 1000
            except Exception as e:  # leave the cell out of the ledger; the next run retries it
                print(f"[bench] failed {q['id']}: {type(e).__name__}", flush=True)
                time.sleep(5)
                continue
            e2e_ms = (time.perf_counter() - t_e2e) * 1000
            prompt_s, eval_s = out.get("prompt_eval_duration", 0) / 1e9, out.get("eval_duration", 0) / 1e9
            row = {"device": args.device, "condition": args.condition, "model": model, "config": config,
                   "id": q["id"], "retrieval_ms": round(retrieval_ms, 2),
                   "timings": {k: round(v, 2) for k, v in timings.items()},
                   "retrieved_ids": [h["id"] for h in hits],
                   "generation_ms": round(generation_ms, 1), "e2e_ms": round(e2e_ms, 1),
                   "prompt_tokens": out.get("prompt_eval_count"), "output_tokens": out.get("eval_count"),
                   "prompt_eval_s": round(prompt_s, 3), "eval_s": round(eval_s, 3),
                   "prompt_tps": round(out.get("prompt_eval_count", 0) / prompt_s, 1) if prompt_s else None,
                   "gen_tps": round(out.get("eval_count", 0) / eval_s, 2) if eval_s else None,
                   "ollama_rss_mb": rss_ollama_mb(), "bench_rss_mb": rss_self_mb(), "gpu_used_mb": gpu_used_mb(),
                   **meminfo(), "answer": out.get("response", "")}
            if args.replay:
                row["replayed"] = True
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            if n % 10 == 0:
                print(f"[bench] {model} {n + 1}/{len(todo)} {config} {e2e_ms / 1000:.1f}s, "
                      f"{row['gen_tps']} tok/s", flush=True)
    ollama.unload_all()
    print("[bench] done", flush=True)


if __name__ == "__main__":
    main()
