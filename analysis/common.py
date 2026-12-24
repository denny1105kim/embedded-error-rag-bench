"""Shared loaders and constants for the analysis scripts."""
import gzip
import json
import math
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# BENCH_RESULTS points the analysis at another ledger with the same layout, e.g. your own runs/.
RESULTS = os.environ.get("BENCH_RESULTS") or os.path.join(ROOT, "results")

DEVICES = ["laptop", "workstation"]
DEVICE_LABEL = {"laptop": "Laptop (CPU)", "workstation": "Workstation (GPU)"}
CONDITIONS = ["exclude", "include"]
CONFIGS = ["none", "dense", "hybrid", "graph", "vecgraph"]
RAG_CONFIGS = CONFIGS[1:]
CONFIG_LABEL = {"none": "No-RAG", "dense": "Dense", "hybrid": "Hybrid",
                "graph": "Graph", "vecgraph": "Vector+Graph"}

# Ollama tag -> display name, in the order of the model table (largest first).
MODEL_LABEL = {
    "ministral-3:8b-instruct-2512-q4_K_M": "Ministral 3 8B",
    "granite4.2:8b-q4_K_M": "Granite 4.2 8B",
    "qwen3:8b": "Qwen3 8B",
    "gemma3n:e4b": "Gemma 3n E4B",
    "exaone3.5:7.8b": "EXAONE 3.5 7.8B",
    "qwen2.5-coder:7b": "Qwen2.5-Coder 7B",
    "qwen3.5:4b": "Qwen3.5 4B",
    "gemma3:4b": "Gemma 3 4B",
    "qwen3:4b-instruct-2507-q4_K_M": "Qwen3 4B",
    "phi4-mini:3.8b": "Phi-4-mini 3.8B",
    "ministral-3:3b-instruct-2512-q4_K_M": "Ministral 3 3B",
    "granite4:micro-h": "Granite 4.0 Micro-H 3B",
    "qwen2.5-coder:3b": "Qwen2.5-Coder 3B",
}
MODELS = list(MODEL_LABEL)


def model_tag(model):
    """File-name form of an Ollama tag."""
    return model.replace(":", "_").replace("/", "_")


def read_jsonl(path):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def load_questions(name="eval50"):
    return read_jsonl(os.path.join(ROOT, "data", "questions", f"{name}.jsonl"))


def load_scores():
    """{(device, condition, model, config, question id): 0|1|2} for the main benchmark."""
    rows = read_jsonl(os.path.join(RESULTS, "scores.jsonl"))
    return {(r["device"], r["condition"], r["model"], r["config"], r["id"]): r["score"] for r in rows}


def load_answers(device, condition, model):
    """Answer/timing rows of one model in one device x condition cell."""
    base = os.path.join(RESULTS, "answers", device, condition, model_tag(model))
    for ext in (".jsonl.gz", ".jsonl"):
        if os.path.exists(base + ext):
            return read_jsonl(base + ext)
    raise FileNotFoundError(base + ".jsonl[.gz]")


def configs_for(condition):
    """No-RAG does not depend on the source case, so it is only run in the exclude condition."""
    return CONFIGS if condition == "exclude" else RAG_CONFIGS


def rate(values, threshold):
    return 100.0 * sum(v >= threshold for v in values) / len(values)


def mean(values):
    values = list(values)
    return sum(values) / len(values)


def p95(values):
    """The ceil(0.95 N)-th smallest observation."""
    values = sorted(values)
    return values[math.ceil(0.95 * len(values)) - 1]


def competition_rank(values, reverse=True):
    """Rank with ties sharing a rank (1, 2, 2, 4). `values` is {key: number}."""
    better = (lambda a, b: a > b) if reverse else (lambda a, b: a < b)
    return {k: 1 + sum(better(o, v) for o in values.values()) for k, v in values.items()}
