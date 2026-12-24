#!/usr/bin/env python3
"""Grade answers 0 / 1 / 2 against the reference fix with Claude Sonnet as the judge.

    python -m bench.judge_answers                 # main benchmark, answers under runs/answers
    python -m bench.judge_answers --external      # the 28 external questions

    2  the answer names the same specific action as the reference fix
    1  the right component or cause but not the reference's action,
       or the right action buried in mostly wrong advice
    0  anything else (restating the error, generic advice, a different fix, ...)

Main benchmark: up to ten answers to the same question go into one call. The
error and the reference are stated once, the answers are shuffled, and the
model and device behind each answer are hidden. External set: one answer per
call with the single-answer form of the same rubric.

The judge is called through the Claude Code CLI in print mode (`claude -p`),
which uses the logged-in account; ANTHROPIC_API_KEY is removed from the child
environment so the call never falls back to API-key billing. The score ledger
is append-only and a rerun only grades what is still missing.
"""
import argparse
import gzip
import json
import os
import random
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from bench.config import ROOT

JUDGE_MODEL = os.environ.get("JUDGE_MODEL", "claude-sonnet-5")
SYSTEM = "You are a strict grader. Follow the user's instructions and output format exactly."
GROUP = 10          # answers per call in the main benchmark
SHUFFLE_SEED = 20261007

RUBRIC = """
  2 = the candidate names the same specific action as the reference.
  1 = the candidate names the correct component/cause but not the reference's actual action,
      OR buries the right action inside mostly-wrong advice.
  0 = anything else.

Score 0, not 1, when the candidate:
  - only restates or explains the error message,
  - gives generic advice ("check your paths", "make sure the library is installed")
    without the reference's specific action,
  - proposes a DIFFERENT fix than the reference, however plausible it sounds,
  - proposes something the ERROR text already says was tried and failed.

Being fluent, confident, or on-topic is NOT worth any points. Only matching the
reference's action is.

ERROR:
{q}

REFERENCE (the fix that worked):
{gold}
"""

BATCH_HEAD = """You grade proposed fixes for an embedded C/C++ error against the reference fix
that actually solved it. Several CANDIDATES are given; grade EACH ONE independently
against the reference — do not compare candidates with each other.

Work in two steps.
STEP 1 — In one short phrase, name the SPECIFIC ACTION the REFERENCE takes
(the flag, package, file, setting, or code change it names).
STEP 2 — For each candidate, score whether it takes that same action.
""" + RUBRIC

BATCH_TAIL = """
Reply with exactly {n} + 1 lines:
ACTION: <the reference's specific action, one phrase>
{lines}"""

SINGLE = """You grade a proposed fix for an embedded C/C++ error against the reference fix
that actually solved it.

Work in two steps.
STEP 1 — In one short phrase, name the SPECIFIC ACTION the REFERENCE takes
(the flag, package, file, setting, or code change it names).
STEP 2 — Score whether the CANDIDATE takes that same action.
""" + RUBRIC + """
CANDIDATE (to be graded):
{cand}

Reply with exactly two lines:
ACTION: <the reference's specific action, one phrase>
SCORE: <0, 1, or 2>"""


def batch_prompt(question, reference, candidates):
    p = BATCH_HEAD.format(q=question[:900], gold=reference[:1100])
    for i, c in enumerate(candidates, 1):
        p += f"\n=== CANDIDATE C{i} ===\n{c[:1400]}\n"
    lines = "\n".join(f"C{i}: <0, 1, or 2>" for i in range(1, len(candidates) + 1))
    return p + BATCH_TAIL.format(n=len(candidates), lines=lines)


def parse_batch(text, n):
    found = {int(m.group(1)): int(m.group(2))
             for m in re.finditer(r"^\s*C(\d+)\s*[:=]\s*([012])\b", text or "", re.M)}
    return [found.get(i) for i in range(1, n + 1)]


def single_prompt(question, reference, candidate):
    return SINGLE.format(q=question[:900], gold=reference[:1100], cand=candidate[:1400])


def parse_single(text):
    m = re.search(r"SCORE:\s*([012])", text)
    if m:
        return int(m.group(1))
    m = re.search(r"\b([012])\b(?!.*\b[012]\b)", text, re.S)
    return int(m.group(1)) if m else 0


def call_judge(prompt, tries=8):
    """One judge call. Returns the reply text, or None after `tries` failures."""
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    cmd = ["claude", "-p", "--model", JUDGE_MODEL, "--output-format", "json", "--system-prompt", SYSTEM,
           "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands",
           "--no-session-persistence"]
    wait = 30
    for attempt in range(tries):
        try:
            p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=600, cwd="/tmp", env=env)
            d = json.loads(p.stdout)
            if not d.get("is_error") and d.get("result") is not None:
                return d["result"]
            err = str(d.get("result") or d.get("subtype"))[:160]
        except Exception as e:  # noqa: BLE001
            err = type(e).__name__
        print(f"  [judge] retry {attempt + 1}/{tries}: {err}; waiting {wait}s", flush=True)
        time.sleep(wait)
        wait = min(wait * 2, 1800)
    return None


def read_jsonl(path):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def answer_files(directory):
    if not os.path.isdir(directory):
        return []
    return sorted(os.path.join(directory, f) for f in os.listdir(directory)
                  if f.endswith((".jsonl", ".jsonl.gz")))


def graded(path, key):
    if not os.path.exists(path):
        return set()
    return {key(r) for r in read_jsonl(path) if r["score"] is not None}


def judge_main(root, questions, workers):
    out = os.path.join(root, "scores.jsonl")
    key = lambda r: (r["device"], r["condition"], r["model"], r["config"], r["id"])  # noqa: E731
    done = graded(out, key)
    order = [q["id"] for q in questions]
    by_id = {q["id"]: q for q in questions}
    rng = random.Random(SHUFFLE_SEED)
    jobs = []
    # No-RAG first (shared by both conditions), then source-included, then the rest.
    for condition, only in (("exclude", {"none"}), ("include", None), ("exclude", None)):
        per_question = {}
        for device in ("workstation", "laptop"):
            for path in answer_files(os.path.join(root, "answers", device, condition)):
                for r in read_jsonl(path):
                    if r["id"] not in by_id or (only and r["config"] not in only):
                        continue
                    k = (device, condition, r["model"], r["config"], r["id"])
                    if k in done:
                        continue
                    done.add(k)
                    per_question.setdefault(r["id"], []).append((k, r.get("answer") or ""))
        for qid in order:
            items = per_question.get(qid, [])
            rng.shuffle(items)
            jobs += [(qid, items[i:i + GROUP]) for i in range(0, len(items), GROUP)]
    print(f"[judge] {len(jobs)} calls, {sum(len(j[1]) for j in jobs)} answers, {JUDGE_MODEL}", flush=True)

    def work(job):
        qid, items = job
        q = by_id[qid]
        return items, call_judge(batch_prompt(q["question"], q["reference_fix"], [a for _, a in items]))

    with ThreadPoolExecutor(workers) as pool, open(out, "a", encoding="utf-8") as f:
        for n, (items, text) in enumerate(pool.map(work, jobs), 1):
            action = re.search(r"ACTION:\s*(.*)", text or "")
            for (k, _), score in zip(items, parse_batch(text, len(items))):
                f.write(json.dumps({"device": k[0], "condition": k[1], "model": k[2], "config": k[3], "id": k[4],
                                    "score": score, "judge": JUDGE_MODEL, "batch": len(items),
                                    "reference_action": action.group(1)[:200] if action else ""},
                                   ensure_ascii=False) + "\n")
            f.flush()
            if n % 20 == 0:
                print(f"[judge] {n}/{len(jobs)} calls", flush=True)


def judge_external(root, questions, workers):
    out = os.path.join(root, "external", "scores.jsonl")
    key = lambda r: (r["model"], r["config"], r["id"])  # noqa: E731
    done = graded(out, key)
    by_id = {q["id"]: q for q in questions}
    jobs = []
    for path in answer_files(os.path.join(root, "external", "answers")):
        for r in read_jsonl(path):
            k = key(r)
            if k in done or r["id"] not in by_id:
                continue
            done.add(k)
            q = by_id[r["id"]]
            jobs.append((k, single_prompt(q["question"], q["reference_fix"], r.get("answer") or "")))
    print(f"[judge] {len(jobs)} answers, {JUDGE_MODEL}", flush=True)

    def work(job):
        k, prompt = job
        text = call_judge(prompt)
        return k, parse_single(text) if text is not None else None

    with ThreadPoolExecutor(workers) as pool, open(out, "a", encoding="utf-8") as f:
        for n, (k, score) in enumerate(pool.map(work, jobs), 1):
            f.write(json.dumps({"model": k[0], "config": k[1], "id": k[2], "score": score, "judge": JUDGE_MODEL}) + "\n")
            f.flush()
            if n % 100 == 0:
                print(f"[judge] {n}/{len(jobs)}", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=os.path.join(ROOT, "runs"),
                    help="directory holding answers/ (default: runs/); scores are written next to it")
    ap.add_argument("--external", action="store_true", help="grade the external question set instead")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    name = "external28" if args.external else "eval50"
    questions = read_jsonl(os.path.join(ROOT, "data", "questions", name + ".jsonl"))
    (judge_external if args.external else judge_main)(args.root, questions, args.workers)
    print("[judge] done", flush=True)


if __name__ == "__main__":
    main()
