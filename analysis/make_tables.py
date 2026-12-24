#!/usr/bin/env python3
"""Recompute every result table of the thesis from the raw ledgers in results/.

    python -m analysis.make_tables            # writes results/tables/*.csv and RESULTS.md

Inputs
    results/scores.jsonl                       11,700 graded answers (0/1/2)
    results/answers/<device>/<condition>/      answers with retrieval results and timings
    results/external/                          28 external questions (workstation only)

Aggregation rules
    SR (success rate)    share of answers scored >= 1
    SA (strict accuracy) share of answers scored == 2
    Config averages give every model the same weight (13 models x 50 questions).
    Model averages are taken over the four retrieval configs; No-RAG is left out.
    Rounding is half-up, as in the thesis tables.
"""
import collections
import csv
import decimal
import os

from analysis.common import (CONDITIONS, CONFIG_LABEL, CONFIGS, DEVICE_LABEL, DEVICES, MODEL_LABEL, MODELS,
                    RAG_CONFIGS, RESULTS, competition_rank, configs_for, load_answers,
                    load_questions, load_scores, mean, p95, rate, read_jsonl)

OUT = os.path.join(RESULTS, "tables")
COND_LABEL = {"exclude": "source case excluded", "include": "source case included"}


def rnd(x, nd=1):
    """Half-up rounding on the decimal value actually stored in the float."""
    q = decimal.Decimal(1).scaleb(-nd)
    return float(decimal.Decimal(repr(x)).quantize(q, rounding=decimal.ROUND_HALF_UP))


def fmt(x, nd=1):
    return f"{rnd(x, nd):.{nd}f}"


class Bench:
    def __init__(self):
        self.q = load_questions("eval50")
        self.qids = [r["id"] for r in self.q]
        self.scores = load_scores()
        self.rows = {}
        for dev in DEVICES:
            for cond in CONDITIONS:
                for m in MODELS:
                    for r in load_answers(dev, cond, m):
                        self.rows[(dev, cond, m, r["config"], r["id"])] = r

    # ── accuracy ────────────────────────────────────────────────────────────
    def cell(self, dev, cond, model, config):
        return [self.scores[(dev, cond, model, config, i)] for i in self.qids]

    def sr(self, dev, cond, model, config):
        return rate(self.cell(dev, cond, model, config), 1)

    def sa(self, dev, cond, model, config):
        return rate(self.cell(dev, cond, model, config), 2)

    def config_mean(self, fn, dev, cond, config):
        return mean(fn(dev, cond, m, config) for m in MODELS)

    def model_mean(self, fn, dev, cond, model):
        return mean(fn(dev, cond, model, c) for c in RAG_CONFIGS)

    # ── timing ──────────────────────────────────────────────────────────────
    def field(self, dev, cond, config, name, models=MODELS):
        return [self.rows[(dev, cond, m, config, i)][name] for m in models for i in self.qids]

    def model_time(self, dev, cond, model):
        return mean(self.rows[(dev, cond, model, c, i)]["e2e_ms"] for c in RAG_CONFIGS for i in self.qids) / 1000


# ── tables ──────────────────────────────────────────────────────────────────
def t_strata(b):
    """Table 6: the 50 questions by fix scope x error class."""
    scopes = [("code_local", "Code change"), ("config", "Build configuration change"),
              ("environment", "Environment change")]
    classes = [("build_config", "Build config"), ("linking", "Link"), ("memory", "Memory"),
               ("api_runtime", "API / runtime")]
    n = collections.Counter((r["fix_scope"], r["error_class"]) for r in b.q)
    head = ["Fix scope"] + [c[1] for c in classes] + ["Total"]
    body = [[lab] + [n[(s, c)] for c, _ in classes] + [sum(n[(s, c)] for c, _ in classes)] for s, lab in scopes]
    body.append(["Total"] + [sum(n[(s, c)] for s, _ in scopes) for c, _ in classes] + [len(b.q)])
    return head, body


def t_accuracy(b, cond):
    """Tables 9 and 11: mean SR / SA per retrieval config and device."""
    head = ["Config"] + [f"{DEVICE_LABEL[d]} {k}" for d in DEVICES for k in ("SR", "SA")]
    body = [[CONFIG_LABEL[c]] + [fmt(b.config_mean(fn, d, cond, c)) for d in DEVICES for fn in (b.sr, b.sa)]
            for c in configs_for(cond)]
    return head, body


def t_source_retrieval(b):
    """Table 10: how often the source case is retrieved when it is left in the corpus."""
    body = []
    for c in RAG_CONFIGS:
        per_device = set()
        for dev in DEVICES:
            for m in MODELS:
                top3 = sum(i in b.rows[(dev, "include", m, c, i)]["retrieved_ids"][:3] for i in b.qids)
                top5 = sum(i in b.rows[(dev, "include", m, c, i)]["retrieved_ids"] for i in b.qids)
                per_device.add((top3, top5))
        assert len(per_device) == 1, "retrieval must not depend on device or model"
        top3, top5 = per_device.pop()
        n = len(b.qids)
        body.append([CONFIG_LABEL[c], f"{top3}/{n} ({100 * top3 // n}%)", f"{top5}/{n} ({100 * top5 // n}%)"])
    return ["Config", "Source case in top 3", "Source case in top 5"], body


def t_external(b):
    """Table 13: 28 external questions, workstation, same grading rubric."""
    q = [r["id"] for r in load_questions("external28")]
    if not os.path.exists(os.path.join(RESULTS, "external", "scores.jsonl")):
        return ["Config", "Mean SR", "Mean SA"], []      # external set not run in this ledger
    s = {(r["model"], r["config"], r["id"]): r["score"]
         for r in read_jsonl(os.path.join(RESULTS, "external", "scores.jsonl"))}
    assert len(s) == len(MODELS) * len(CONFIGS) * len(q)
    body = []
    for c in CONFIGS:
        sr = mean(rate([s[(m, c, i)] for i in q], 1) for m in MODELS)
        sa = mean(rate([s[(m, c, i)] for i in q], 2) for m in MODELS)
        body.append([CONFIG_LABEL[c], fmt(sr), fmt(sa)])
    return ["Config", "Mean SR", "Mean SA"], body


def t_retrieval_latency(b):
    """Table 14: retrieval latency, mean / p95 in ms over 650 requests per cell."""
    cols = [(d, c) for d in DEVICES for c in ("include", "exclude")]
    head = ["Config"] + [f"{DEVICE_LABEL[d]}, {COND_LABEL[c]}" for d, c in cols]
    body = []
    for cfg in RAG_CONFIGS:
        row = [CONFIG_LABEL[cfg]]
        for d, c in cols:
            v = b.field(d, c, cfg, "retrieval_ms")
            row.append(f"{fmt(mean(v), 2)} / {fmt(p95(v), 2)}")
        body.append(row)
    return head, body


def t_response_time(b):
    """Table 15: mean end-to-end response time per retrieval config, seconds."""
    cols = [(d, c) for d in DEVICES for c in ("include", "exclude")]
    head = ["Config"] + [f"{DEVICE_LABEL[d]}, {COND_LABEL[c]}" for d, c in cols]
    body = [[CONFIG_LABEL[cfg]] + [fmt(mean(b.field(d, c, cfg, "e2e_ms")) / 1000, 2) for d, c in cols]
            for cfg in RAG_CONFIGS]
    return head, body


def t_model_rank(b, fn, name):
    """Tables 16 and 17: models ranked by mean SR / SA over the four retrieval configs."""
    head, cols = [], []
    for d in DEVICES:
        ex = {m: b.model_mean(fn, d, "exclude", m) for m in MODELS}
        inc = {m: b.model_mean(fn, d, "include", m) for m in MODELS}
        rank = competition_rank({m: rnd(v) for m, v in ex.items()})
        order = sorted(MODELS, key=lambda m: (rank[m], MODEL_LABEL[m]))
        head += ["Rank", f"{DEVICE_LABEL[d]} model", f"{name} excluded / included"]
        cols.append([[rank[m], MODEL_LABEL[m], f"{fmt(ex[m])} / {fmt(inc[m])}"] for m in order])
    return head, [a + c for a, c in zip(*cols)]


def t_config_rank(b, fn, name, with_retrieval):
    """Tables 18 and 19: retrieval configs ranked by mean SR / SA in the exclude condition."""
    found = {r[0]: (r[1], r[2]) for r in t_source_retrieval(b)[1]}
    head = ["Device", "Rank", "Config", f"{name}, source case excluded", f"{name}, source case included"]
    if with_retrieval:
        head.append("Source case retrieved, top 3 / top 5")
    body = []
    for d in DEVICES:
        ex = {c: b.config_mean(fn, d, "exclude", c) for c in RAG_CONFIGS}
        rank = competition_rank({c: rnd(v) for c, v in ex.items()})
        for c in sorted(RAG_CONFIGS, key=lambda c: (rank[c], -ex[c])):
            row = [DEVICE_LABEL[d], rank[c], CONFIG_LABEL[c], fmt(ex[c]), fmt(b.config_mean(fn, d, "include", c))]
            if with_retrieval:
                row.append(" / ".join(x.split("(")[1].rstrip(")") for x in found[CONFIG_LABEL[c]]))
            body.append(row)
    return head, body


def t_model_time(b):
    """Table 20: models ranked by mean response time (4 retrieval configs x 50 questions)."""
    head, cols = [], []
    for d in DEVICES:
        ex = {m: b.model_time(d, "exclude", m) for m in MODELS}
        inc = {m: b.model_time(d, "include", m) for m in MODELS}
        order = sorted(MODELS, key=lambda m: ex[m])
        head += ["Rank", f"{DEVICE_LABEL[d]} model", "Seconds, excluded / included"]
        cols.append([[n, MODEL_LABEL[m], f"{fmt(ex[m], 2)} / {fmt(inc[m], 2)}"] for n, m in enumerate(order, 1)])
    return head, [a + c for a, c in zip(*cols)]


def t_top3(b):
    """Table 21: how often each model places in the top 3 (ties share a rank).

    Five accuracy indicators: mean SR and SA in both conditions, plus the best
    model x config SR cells of the exclude condition (a model counts once there).
    One time indicator: mean response time in the exclude condition.
    """
    count = {}
    for d in DEVICES:
        perf, speed = collections.Counter(), collections.Counter()
        for fn in (b.sr, b.sa):
            for cond in CONDITIONS:
                rank = competition_rank({m: rnd(b.model_mean(fn, d, cond, m)) for m in MODELS})
                perf.update(m for m in MODELS if rank[m] <= 3)
        cells = {(m, c): b.sr(d, "exclude", m, c) for m in MODELS for c in RAG_CONFIGS}
        rank = competition_rank(cells)
        perf.update({m for (m, c) in cells if rank[(m, c)] <= 3})
        rank = competition_rank({m: b.model_time(d, "exclude", m) for m in MODELS}, reverse=False)
        speed.update(m for m in MODELS if rank[m] <= 3)
        count[d] = (perf, speed)
    total = {m: sum(count[d][0][m] + count[d][1][m] for d in DEVICES) for m in MODELS}
    order = sorted((m for m in MODELS if total[m]),
                   key=lambda m: (-(count["laptop"][0][m] + count["laptop"][1][m]),
                                  -(count["workstation"][0][m] + count["workstation"][1][m]), MODEL_LABEL[m]))
    head = ["Model"] + [f"{DEVICE_LABEL[d]} {k}" for d in DEVICES for k in ("accuracy", "time", "total")]
    body = [[MODEL_LABEL[m]] + [x for d in DEVICES
                                for x in (count[d][0][m], count[d][1][m], count[d][0][m] + count[d][1][m])]
            for m in order]
    return head, body


def t_selected(b):
    """Section 3.3: the configuration selected for each device, with the alternative it was weighed against."""
    picks = [("laptop", "qwen3:8b", "selected"), ("laptop", "ministral-3:8b-instruct-2512-q4_K_M", "alternative"),
             ("laptop", "granite4:micro-h", "faster alternative"),
             ("workstation", "ministral-3:8b-instruct-2512-q4_K_M", "selected"), ("workstation", "qwen3:8b", "alternative")]
    head = ["Device", "Model + Hybrid", "Role", "SR / SA excluded", "SR / SA included", "Seconds, excluded / included"]
    body = []
    for dev, m, role in picks:
        t = {c: mean(b.rows[(dev, c, m, "hybrid", i)]["e2e_ms"] for i in b.qids) / 1000 for c in CONDITIONS}
        body.append([DEVICE_LABEL[dev], MODEL_LABEL[m], role,
                     f"{fmt(b.sr(dev, 'exclude', m, 'hybrid'), 0)} / {fmt(b.sa(dev, 'exclude', m, 'hybrid'), 0)}",
                     f"{fmt(b.sr(dev, 'include', m, 'hybrid'), 0)} / {fmt(b.sa(dev, 'include', m, 'hybrid'), 0)}",
                     f"{fmt(t['exclude'], 2)} / {fmt(t['include'], 2)}"])
    return head, body


def t_sr_matrix(b, cond):
    """Figures 5-7 as numbers: SR of every model x config cell."""
    cfgs = configs_for(cond) if cond == "exclude" else CONFIGS
    head = ["Model"] + [f"{DEVICE_LABEL[d]} {CONFIG_LABEL[c]}" for d in DEVICES for c in cfgs]
    body = []
    for m in MODELS:
        row = [MODEL_LABEL[m]]
        for d in DEVICES:
            # No-RAG is shared between conditions (it never sees the corpus).
            row += [fmt(b.sr(d, "exclude" if c == "none" else cond, m, c), 0) for c in cfgs]
        body.append(row)
    return head, body


def build(b):
    return [
        ("table06_question_strata", "Table 6. The 50 evaluation questions by fix scope and error class", t_strata(b)),
        ("table09_accuracy_source_included", "Table 9. Mean SR / SA (%) by retrieval config, source case included",
         t_accuracy(b, "include")),
        ("table10_source_case_retrieval", "Table 10. Source-case retrieval rate, source case included", t_source_retrieval(b)),
        ("table11_accuracy_source_excluded", "Table 11. Mean SR / SA (%) by retrieval config, source case excluded",
         t_accuracy(b, "exclude")),
        ("table13_external_questions", "Table 13. Mean SR / SA (%) on 28 external questions (workstation, reference only)",
         t_external(b)),
        ("table14_retrieval_latency", "Table 14. Retrieval latency by config: mean / p95 (ms)", t_retrieval_latency(b)),
        ("table15_response_time_by_config", "Table 15. Mean end-to-end response time by config (s)", t_response_time(b)),
        ("table16_model_rank_sr", "Table 16. Models ranked by SR (%), mean of four retrieval configs",
         t_model_rank(b, b.sr, "SR")),
        ("table17_model_rank_sa", "Table 17. Models ranked by SA (%), mean of four retrieval configs",
         t_model_rank(b, b.sa, "SA")),
        ("table18_config_rank_sr", "Table 18. Retrieval configs ranked by SR (%)", t_config_rank(b, b.sr, "SR", True)),
        ("table19_config_rank_sa", "Table 19. Retrieval configs ranked by SA (%)", t_config_rank(b, b.sa, "SA", False)),
        ("table20_model_rank_time", "Table 20. Models ranked by mean response time (s)", t_model_time(b)),
        ("table21_top3_counts", "Table 21. Top-3 placements per model", t_top3(b)),
        ("selected_configurations", "Selected configuration per device (model + Hybrid), SR / SA in % (Section 3.3)",
         t_selected(b)),
        ("sr_by_model_source_excluded", "SR (%) of every model x config cell, source case excluded (Figures 5 and 7)",
         t_sr_matrix(b, "exclude")),
        ("sr_by_model_source_included", "SR (%) of every model x config cell, source case included (Figure 6)",
         t_sr_matrix(b, "include")),
    ]


def markdown(head, body):
    lines = ["| " + " | ".join(map(str, head)) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(map(str, r)) + " |" for r in body]
    return "\n".join(lines)


def main():
    os.makedirs(OUT, exist_ok=True)
    tables = build(Bench())
    md = ["# Result tables", "",
          "Generated by `python -m analysis.make_tables` from `results/scores.jsonl` and `results/answers/`.",
          "Table numbers follow the thesis. SR = share of answers scored 1 or 2, SA = share scored 2.", ""]
    for name, title, (head, body) in tables:
        with open(os.path.join(OUT, name + ".csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(head)
            w.writerows(body)
        md += [f"## {title}", "", markdown(head, body), ""]
    with open(os.path.join(OUT, "RESULTS.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    print(f"wrote {len(tables)} tables to {os.path.relpath(OUT)}")


if __name__ == "__main__":
    main()
