#!/usr/bin/env python3
"""Check that the score ledger is complete and consistent before aggregating.

    python -m analysis.check_ledger

13 models x 2 devices x 9 conditions (5 configs with the source case excluded,
4 with it included) x 50 questions = 11,700 graded answers. Every cell must
appear exactly once, hold a score of 0, 1 or 2, and have a matching answer row.
"""
import collections
import os
import sys

from analysis.common import (CONDITIONS, DEVICES, MODELS, RESULTS, configs_for, load_answers,
                             load_questions, read_jsonl)


def check():
    problems = []
    qids = [q["id"] for q in load_questions("eval50")]
    expected = {(d, c, m, cfg, i) for d in DEVICES for c in CONDITIONS for m in MODELS
                for cfg in configs_for(c) for i in qids}
    rows = read_jsonl(os.path.join(RESULTS, "scores.jsonl"))
    keys = collections.Counter((r["device"], r["condition"], r["model"], r["config"], r["id"]) for r in rows)
    duplicated = [k for k, n in keys.items() if n > 1]
    missing, unexpected = expected - set(keys), set(keys) - expected
    bad_score = [r for r in rows if r["score"] not in (0, 1, 2)]
    for name, items in (("duplicated", duplicated), ("missing", missing), ("unexpected", unexpected),
                        ("out-of-range score", bad_score)):
        if items:
            problems.append(f"{len(items)} {name} score rows")

    answers = set()
    for d in DEVICES:
        for c in CONDITIONS:
            for m in MODELS:
                for r in load_answers(d, c, m):
                    answers.add((d, c, m, r["config"], r["id"]))
    if answers != expected:
        problems.append(f"answers and expected cells differ by {len(answers ^ expected)}")

    per_condition = collections.Counter(k[1] for k in keys)
    print(f"score rows: {len(rows):,} (expected {len(expected):,}); "
          f"source case excluded {per_condition['exclude']:,}, included {per_condition['include']:,}")
    print(f"answer rows: {len(answers):,}")
    print("judge:", ", ".join(sorted({r['judge'] for r in rows})))
    print("OK" if not problems else "PROBLEMS: " + "; ".join(problems))
    return problems


if __name__ == "__main__":
    sys.exit(1 if check() else 0)
