#!/usr/bin/env python3
"""SR and SA of every graded cell in a score ledger, complete or not.

    python -m analysis.summarize            # the published ledger in results/
    python -m analysis.summarize runs       # your own run

Unlike make_tables, this does not need the full grid of 13 models and two
devices: it reports whatever scores.jsonl holds, one line per device,
condition, model and retrieval config. Use it to set a new model against the
published numbers.
"""
import collections
import os
import sys

from analysis.common import CONFIG_LABEL, CONFIGS, RESULTS, ROOT, read_jsonl


def summarize(root=RESULTS):
    """Returns {(device, condition, model, config): (n, SR, SA)}."""
    cells = collections.defaultdict(list)
    for r in read_jsonl(os.path.join(root, "scores.jsonl")):
        if r.get("score") is not None:
            cells[(r["device"], r["condition"], r["model"], r["config"])].append(r["score"])
    return {k: (len(v), 100.0 * sum(s >= 1 for s in v) / len(v), 100.0 * sum(s == 2 for s in v) / len(v))
            for k, v in cells.items()}


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else RESULTS
    if not os.path.isabs(root) and not os.path.exists(root):
        root = os.path.join(ROOT, root)
    table = summarize(root)
    order = {c: i for i, c in enumerate(CONFIGS)}
    print(f"{'device':<12}{'condition':<10}{'model':<38}{'config':<14}{'n':>4}{'SR':>7}{'SA':>7}")
    for (device, condition, model, config), (n, sr, sa) in sorted(
            table.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2], order.get(kv[0][3], 99))):
        print(f"{device:<12}{condition:<10}{model:<38}{CONFIG_LABEL.get(config, config):<14}{n:>4}{sr:>7.1f}{sa:>7.1f}")


if __name__ == "__main__":
    main()
