#!/usr/bin/env python3
"""Draw the result figures from the raw ledgers in results/.

    python -m analysis.make_figures            # writes docs/figures/*.png

    accuracy_by_config.png           mean SR per retrieval config, both conditions and devices
    sr_by_model_source_excluded.png    SR of every model x config cell, source case excluded
    sr_by_model_source_included.png    same, source case included
    response_time_by_model.png       mean end-to-end response time per model
    accuracy_vs_time.png             SR against response time, one point per model
"""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

from analysis.common import (CONFIG_LABEL, CONFIGS, DEVICE_LABEL, DEVICES, MODEL_LABEL, MODELS,  # noqa: E402
                             RAG_CONFIGS, ROOT)
from analysis.make_tables import Bench, rnd  # noqa: E402

OUT = os.path.join(ROOT, "docs", "figures")

INK, MUTED, GRID = "#1f2933", "#52606d", "#d9dee5"
DEVICE_COLOR = {"laptop": "#0072B2", "workstation": "#E69F00"}        # fixed per device
CONDITION_COLOR = {"exclude": "#0072B2", "include": "#9bbfe0"}
HEAT = LinearSegmentedColormap.from_list("heat", ["#f4f8fb", "#bcd7ea", "#5b9bc8", "#1f5f96", "#0b3558"])

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 9, "text.color": INK,
    "axes.edgecolor": GRID, "axes.labelcolor": MUTED, "axes.titlesize": 10, "axes.titleweight": "bold",
    "axes.spines.top": False, "axes.spines.right": False,
    "xtick.color": MUTED, "ytick.color": MUTED, "xtick.labelcolor": INK, "ytick.labelcolor": INK,
    "legend.frameon": False, "figure.dpi": 100, "savefig.dpi": 200, "savefig.bbox": "tight",
    "savefig.facecolor": "white",
})


def save(fig, name):
    os.makedirs(OUT, exist_ok=True)
    fig.savefig(os.path.join(OUT, name))
    plt.close(fig)
    print("wrote", os.path.join("docs", "figures", name))


def accuracy_by_config(b):
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 3.5), sharey=True, gridspec_kw={"width_ratios": [5, 4]})
    panels = [("exclude", CONFIGS, "Source case excluded: only similar cases can be retrieved"),
              ("include", RAG_CONFIGS, "Source case included: the recorded fix can be retrieved")]
    width = 0.38
    for ax, (cond, cfgs, title) in zip(axes, panels):
        for k, dev in enumerate(DEVICES):
            values = [b.config_mean(b.sr, dev, cond, c) for c in cfgs]
            xs = [i + (k - 0.5) * (width + 0.03) for i in range(len(cfgs))]
            ax.bar(xs, values, width, color=DEVICE_COLOR[dev], label=DEVICE_LABEL[dev])
            for x, v in zip(xs, values):
                ax.text(x, v + 1.5, f"{rnd(v):.1f}", ha="center", va="bottom", fontsize=7.5, color=INK)
        ax.set_xticks(range(len(cfgs)))
        ax.set_xticklabels([CONFIG_LABEL[c] for c in cfgs])
        ax.set_title(title, loc="left")
        ax.set_ylim(0, 100)
        ax.yaxis.grid(True, color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0)
    axes[0].set_ylabel("Success rate, mean of 13 models (%)")
    axes[0].legend(loc="upper left")
    fig.tight_layout()
    save(fig, "accuracy_by_config.png")


def sr_heatmap(b, cond, vmax, name):
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 4.6), sharey=True)
    for ax, dev in zip(axes, DEVICES):
        grid = [[b.sr(dev, "exclude" if c == "none" else cond, m, c) for c in CONFIGS] for m in MODELS]
        ax.imshow(grid, cmap=HEAT, vmin=0, vmax=vmax, aspect="auto")
        for i, row in enumerate(grid):
            best = max(row[1:]) if cond == "include" else max(row)
            for j, v in enumerate(row):
                ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=8,
                        color="white" if v > 0.55 * vmax else INK,
                        fontweight="bold" if v == best else "normal")
        ax.set_xticks(range(len(CONFIGS)))
        ax.set_xticklabels([CONFIG_LABEL[c] for c in CONFIGS])
        ax.set_yticks(range(len(MODELS)))
        ax.set_yticklabels([MODEL_LABEL[m] for m in MODELS])
        ax.set_title(DEVICE_LABEL[dev], loc="left")
        ax.tick_params(length=0)
        for side in ax.spines.values():
            side.set_visible(False)
        ax.set_xticks([x - 0.5 for x in range(1, len(CONFIGS))], minor=True)
        ax.set_yticks([y - 0.5 for y in range(1, len(MODELS))], minor=True)
        ax.grid(which="minor", color="white", linewidth=2)
        ax.tick_params(which="minor", length=0)
    label = "source case excluded" if cond == "exclude" else "source case included"
    fig.suptitle(f"Success rate (%) per model and retrieval config, {label}. 50 questions per cell; "
                 "bold = best config of the model.", x=0.01, ha="left", fontsize=9, color=MUTED)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    save(fig, name)


def response_time_by_model(b):
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 4.6), sharey=True)
    order = sorted(MODELS, key=lambda m: b.model_time("laptop", "exclude", m))
    height = 0.38
    for ax, dev in zip(axes, DEVICES):
        for k, cond in enumerate(("exclude", "include")):
            values = [b.model_time(dev, cond, m) for m in order]
            ys = [i + (k - 0.5) * (height + 0.03) for i in range(len(order))]
            ax.barh(ys, values, height, color=CONDITION_COLOR[cond],
                    label="Source case excluded" if cond == "exclude" else "Source case included")
            if cond == "exclude":
                for y, v in zip(ys, values):
                    label = f"{rnd(v, 1):.1f}" if v >= 10 else f"{rnd(v, 2):.2f}"
                    ax.text(v, y, " " + label, va="center", fontsize=7.5, color=INK)
        ax.set_yticks(range(len(order)))
        ax.set_yticklabels([MODEL_LABEL[m] for m in order])
        ax.invert_yaxis()
        ax.set_xlabel("Mean response time (s), 4 retrieval configs x 50 questions")
        ax.set_title(DEVICE_LABEL[dev], loc="left")
        ax.xaxis.grid(True, color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0)
        ax.margins(x=0.12)
    axes[1].legend(loc="lower right")
    fig.tight_layout()
    save(fig, "response_time_by_model.png")


def accuracy_vs_time(b):
    """One numbered point per model; the key on the right avoids overlapping labels."""
    fig, axes = plt.subplots(1, 3, figsize=(9.6, 4.0), gridspec_kw={"width_ratios": [4, 4, 2.1]})
    for ax, dev in zip(axes, DEVICES):
        for n, m in enumerate(MODELS, 1):
            x, y = b.model_time(dev, "exclude", m), b.model_mean(b.sr, dev, "exclude", m)
            ax.scatter([x], [y], s=150, color=DEVICE_COLOR[dev], edgecolor="white", linewidth=1.2, zorder=3)
            ax.text(x, y, str(n), ha="center", va="center", fontsize=6.5, fontweight="bold",
                    color="white" if dev == "laptop" else INK, zorder=4)
        ax.set_xlabel("Mean response time (s)")
        ax.set_title(DEVICE_LABEL[dev], loc="left")
        ax.set_ylim(8, 48)
        ax.grid(True, color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0)
        ax.margins(x=0.08)
    axes[1].set_yticklabels([])
    axes[0].set_ylabel("Success rate, source case excluded (%)\nmean of four retrieval configs")
    key = axes[2]
    key.axis("off")
    for n, m in enumerate(MODELS, 1):
        key.text(0.0, 1 - (n - 0.5) / len(MODELS), f"{n:>2}  {MODEL_LABEL[m]}", transform=key.transAxes,
                 va="center", fontsize=7.5, color=INK, family="DejaVu Sans Mono")
    fig.tight_layout()
    save(fig, "accuracy_vs_time.png")


def main():
    b = Bench()
    accuracy_by_config(b)
    sr_heatmap(b, "exclude", 60, "sr_by_model_source_excluded.png")
    sr_heatmap(b, "include", 100, "sr_by_model_source_included.png")
    response_time_by_model(b)
    accuracy_vs_time(b)


if __name__ == "__main__":
    main()
