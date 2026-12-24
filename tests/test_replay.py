"""Replay mode must hand a model exactly the cases the published runs retrieved."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from analysis.common import MODELS, RAG_CONFIGS, load_answers, load_questions  # noqa: E402
from bench.run_bench import Replay  # noqa: E402
from retrieval.engine import build_prompt  # noqa: E402


def test_replay_returns_the_published_cases():
    questions = load_questions("eval50")
    for condition in ("exclude", "include"):
        replay = Replay(condition)
        for model in (MODELS[0], MODELS[-1]):                 # same for every model of the study
            for r in load_answers("laptop", condition, model):
                if r["config"] == "none":
                    continue
                assert [d["id"] for d in replay.hits(r["config"], r["id"])] == r["retrieved_ids"]
        for q in questions:
            for config in RAG_CONFIGS:
                ids = [d["id"] for d in replay.hits(config, q["id"])]
                assert len(ids) <= 5
                if condition == "exclude":
                    assert q["id"] not in ids


def test_replayed_prompt_carries_the_retrieved_fix():
    q = load_questions("eval50")[0]
    hits = Replay("include").hits("dense", q["id"])
    prompt = build_prompt(q["question"], hits)
    assert "Reference solutions to similar errors:" in prompt
    assert hits[0]["fix"][:60] in " ".join(prompt.split())
