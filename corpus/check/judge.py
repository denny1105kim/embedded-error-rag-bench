#!/usr/bin/env python3
"""Check extracted records with a second model.

    python corpus/check/judge.py source --records data/corpus.jsonl --shards data/extract/shards \\
        --out data/check/source.jsonl
    python corpus/check/judge.py duplicates --records data/check/merged.jsonl --pairs data/check/pairs.jsonl \\
        --out data/check/pair_verdicts.jsonl

source      compares the root cause and fix of each record with the text the
            extractor was given for it (its row in the extraction shards):
            MATCH, PARTIAL or MISMATCH
duplicates  decides for each candidate pair (pairs.py) whether the two records
            describe the same case: SAME_FIX, SAME_PROBLEM_DIFFERENT_FIX or
            DIFFERENT_PROBLEM

The judge is OpenAI GPT-6.1 Sol (gpt-6.1-sol, reasoning effort medium) called
through the Codex CLI, so that the check does not rely on the model that wrote
the records. Several items go into one call (5 records or 10 pairs) and the
answer for each item is a block that starts with "### <key>". An item without
a parsable verdict is sent again with its batch, three attempts in all; if it
still has none, the row is written with a null verdict and the error of the
call is printed. A run can be stopped and resumed: keys that already have a
verdict are skipped, so running the command again retries the null rows.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

MODEL = "gpt-6.1-sol"
EFFORT = "medium"

# The instructions are the ones used for the published check, word for word.
DUPLICATE_INSTRUCTIONS = """Each item has two entries from a knowledge base of embedded C/C++ build/link/runtime errors and their fixes.
Decide whether they are the same case.
Definitions:
- Same problem = the same error arising from the same technical root cause (not merely the same error text).
- Same fix = the same concrete action (the same flag, package, file, setting, or code change).
Answer lines:
VERDICT: SAME_FIX | SAME_PROBLEM_DIFFERENT_FIX | DIFFERENT_PROBLEM
REASON: <1-2 sentences in Korean>"""

DUPLICATE_ITEM = """ENTRY A
Error: {ea}
Problem: {pa}
Root cause: {ra}
Fix: {fa}

ENTRY B
Error: {eb}
Problem: {pb}
Root cause: {rb}
Fix: {fb}"""

SOURCE_INSTRUCTIONS = """Each item is a knowledge-base record that another model extracted from an online post.
SOURCE is exactly what the extracting model was given. EXTRACTED is what it wrote.
Check whether the EXTRACTED root cause and fix are supported by the SOURCE (mainly the SOLUTION EVIDENCE).
Verdicts:
- MATCH: every concrete action in FIX (commands, packages, flags, config lines, code changes) appears in or is directly stated by the SOURCE, and ROOT CAUSE is stated or directly supported by the SOURCE.
- PARTIAL: the main action of FIX is in the SOURCE, but FIX adds commands/details/alternatives not found in the SOURCE, or ROOT CAUSE is a plausible inference the SOURCE does not state.
- MISMATCH: the main action of FIX is not in the SOURCE or contradicts it, or ROOT CAUSE contradicts the SOURCE.
Answer lines:
VERDICT: MATCH | PARTIAL | MISMATCH
UNSUPPORTED: <the part of FIX or ROOT CAUSE not supported by the SOURCE, or "none">
REASON: <1-2 sentences in Korean>"""

SOURCE_ITEM = """=== SOURCE ===
PROBLEM: {problem}
RAW ERROR: {raw_error}
CONTEXT: {context}
SOLUTION EVIDENCE: {solution}

=== EXTRACTED ===
ROOT CAUSE: {root_cause}
FIX: {fix}"""

HEAD = """You will judge {n} independent items. Do not use any tools; judge only from the text given.
For EACH item, output a block that starts with the line '### <KEY>' (the item's key, copied exactly) followed by the answer lines requested in the instructions. Output nothing else.

INSTRUCTIONS (apply to every item):
{inst}
"""


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def source_item(source, record):
    ck = record["compact_knowledge"]
    return SOURCE_ITEM.format(problem=source.get("problem", ""), raw_error=source.get("raw_error", ""),
                              context=source.get("context", ""), solution=source.get("solution", ""),
                              root_cause=ck.get("root_cause", ""), fix=ck.get("fix", ""))


def duplicate_item(a, b):
    def entry(r):
        ck = r["compact_knowledge"]
        return r["error_signature"]["normalized_error"], ck.get("problem", ""), ck.get("root_cause", ""), ck.get("fix", "")
    ea, pa, ra, fa = entry(a)
    eb, pb, rb, fb = entry(b)
    return DUPLICATE_ITEM.format(ea=ea, pa=pa, ra=ra, fa=fa, eb=eb, pb=pb, rb=rb, fb=fb)


def batch_prompt(instructions, items):
    """items: [(key, text)]"""
    return HEAD.format(n=len(items), inst=instructions) + "".join(
        f"\n\n=============== ITEM {k} ===============\nKEY: {key}\n" + text for k, (key, text) in enumerate(items, 1))


def codex(prompt, workdir):
    """One call of the judge. API keys are kept out of the call so that the CLI uses its own login."""
    with tempfile.NamedTemporaryFile("r", dir=workdir, suffix=".txt", delete=False) as tf:
        out = tf.name
    start = time.time()
    env = {k: v for k, v in os.environ.items() if k not in ("OPENAI_API_KEY", "CODEX_API_KEY")}
    p = subprocess.run(["codex", "exec", "-m", MODEL, "-c", f'model_reasoning_effort="{EFFORT}"', "-s", "read-only",
                        "--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "--ignore-rules",
                        "-C", workdir, "-o", out, "-"],
                       input=prompt, text=True, capture_output=True, timeout=1800, env=env)
    with open(out, encoding="utf-8") as f:
        text = f.read()
    os.unlink(out)
    tokens = re.search(r"tokens used\s*\n\s*([\d,]+)", p.stdout + p.stderr)
    return {"raw": text, "tokens": int(tokens.group(1).replace(",", "")) if tokens else None,
            "ms": round((time.time() - start) * 1000),
            "error": "" if p.returncode == 0 else f"codex exited with {p.returncode}: {p.stderr.strip()[-300:]}"}


def split_blocks(text):
    blocks, key, buf = {}, None, []
    for line in (text or "").splitlines():
        m = re.match(r"\s*###\s*(\S+)", line)
        if m:
            if key:
                blocks[key] = "\n".join(buf)
            key, buf = m.group(1), []
        elif key:
            buf.append(line)
    if key:
        blocks[key] = "\n".join(buf)
    return blocks


def parse_block(text, labels):
    m = re.search(r"VERDICT:\s*\**\s*(" + "|".join(labels) + r")\b", text or "")

    def field(name):
        f = re.search(name + r":[ \t]*(.*)", text or "")
        return f.group(1).strip() if f else ""
    return (m.group(1) if m else None), field("REASON"), field("UNSUPPORTED")


def run(items, instructions, labels, path, batch_size, workers):
    """items: [{"key", "meta", "text"}]. Appends one row per item to path."""
    done = {r["key"] for r in read_jsonl(path) if r.get("verdict")} if os.path.exists(path) else set()
    todo = [it for it in items if it["key"] not in done]
    print(f"[{os.path.basename(path)}] {len(items)} items, {len(done)} done, {len(todo)} to judge", flush=True)
    batches = [todo[i:i + batch_size] for i in range(0, len(todo), batch_size)]
    workdir = tempfile.mkdtemp(prefix="judge_")

    def work(batch):
        prompt = batch_prompt(instructions, [(it["key"], it["text"]) for it in batch])
        found, call = {}, {}
        for attempt in range(3):
            if attempt:
                time.sleep(10 * attempt)
            try:
                call = codex(prompt, workdir)
            except Exception as e:  # noqa: BLE001 - a failed call is tried again like an unparsable answer
                call = {"raw": "", "error": repr(e)}
            blocks = split_blocks(call.get("raw"))
            for it in batch:
                if it["key"] in found:
                    continue
                verdict, reason, unsupported = parse_block(blocks.get(it["key"], ""), labels)
                if verdict:
                    found[it["key"]] = {"verdict": verdict, "reason": reason, "unsupported": unsupported,
                                        "attempt": attempt + 1, "block": blocks.get(it["key"], "")}
            if len(found) == len(batch):
                break
        if len(found) < len(batch):
            print(f"  no verdict for {len(batch) - len(found)} of {len(batch)} items: "
                  f"{call.get('error') or 'answer could not be parsed'}", flush=True)
        batch_id = hashlib.sha1(prompt.encode()).hexdigest()[:12]
        return [{**it["meta"], "key": it["key"], "model": MODEL, "effort": EFFORT, "batch": batch_id,
                 "batch_size": len(batch), "batch_ms": call.get("ms"), "batch_tokens": call.get("tokens"),
                 **found.get(it["key"], {"verdict": None, "raw_batch": call.get("raw", "")[:4000]})} for it in batch]

    n = 0
    with open(path, "a", encoding="utf-8") as f, ThreadPoolExecutor(workers) as pool:
        for rows in pool.map(work, batches):
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            n += len(rows)
            print(f"  {n}/{len(todo)}", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("source")
    s.add_argument("--records", required=True)
    s.add_argument("--shards", required=True, help="folder of the extraction shards (make_shards.py)")
    d = sub.add_parser("duplicates")
    d.add_argument("--records", required=True)
    d.add_argument("--pairs", required=True)
    for p in (s, d):
        p.add_argument("--out", required=True)
        p.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    records = read_jsonl(args.records)

    if args.cmd == "source":
        sources = {}
        for path in sorted(glob.glob(os.path.join(args.shards, "shard_*.jsonl"))):
            for row in read_jsonl(path):
                sources.setdefault(row["id"], row)
        items = [{"key": r["id"], "meta": {"id": r["id"]},
                  "text": source_item(sources[r["evidence"]["source_candidate_id"]], r)} for r in records]
        run(items, SOURCE_INSTRUCTIONS, ["MISMATCH", "PARTIAL", "MATCH"], args.out, 5, args.workers)
    else:
        by_id = {r["id"]: r for r in records}
        items = [{"key": p["a"] + "|" + p["b"], "meta": p, "text": duplicate_item(by_id[p["a"]], by_id[p["b"]])}
                 for p in read_jsonl(args.pairs)]
        run(items, DUPLICATE_INSTRUCTIONS, ["SAME_PROBLEM_DIFFERENT_FIX", "SAME_FIX", "DIFFERENT_PROBLEM"],
            args.out, 10, args.workers)


if __name__ == "__main__":
    main()
