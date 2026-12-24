"""Smoke test of the retrieval layer.

Indexing all 7,150 records takes a few minutes on a CPU, so the test builds a
small index from the records that the published runs retrieved (they include
the 50 source cases). Downloads bge-small-en-v1.5 on the first run, about 130 MB.
"""
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from analysis.common import MODELS, load_answers, load_questions  # noqa: E402
from retrieval.engine import Retriever, build_prompt, normalize_error  # noqa: E402


def write_small_corpus(path):
    wanted = {q["id"] for q in load_questions("eval50")}
    for condition in ("exclude", "include"):
        for row in load_answers("workstation", condition, MODELS[0]):
            wanted.update(row["retrieved_ids"])
    n = 0
    with open(os.path.join(ROOT, "data/corpus/records.jsonl"), encoding="utf-8") as src, \
            open(path, "w", encoding="utf-8") as dst:
        for line in src:
            if json.loads(line)["id"] in wanted:
                dst.write(line)
                n += 1
    return n


@pytest.fixture(scope="module")
def retriever(tmp_path_factory):
    out = tmp_path_factory.mktemp("index")
    corpus = str(out / "records.jsonl")
    n = write_small_corpus(corpus)
    build = subprocess.run([sys.executable, "-m", "retrieval.build_index", "--corpus", corpus, "--out", str(out)],
                           cwd=ROOT, capture_output=True, text=True)
    assert build.returncode == 0, build.stderr[-2000:]      # e.g. the embedding model could not be downloaded
    with open(out / "meta.json") as f:
        assert json.load(f)["docs"] == n
    return Retriever(str(out))


def test_normalize_error():
    text = "/home/alice/build/main.c:42:7: error: undefined reference to `foo' at 0x1f"
    assert normalize_error(text) == "PATH/main.c:LINE:COL: error: undefined reference to `foo' at 0xADDR"


def test_every_config_returns_at_most_five_cases(retriever):
    q = load_questions("eval50")[0]
    for config in Retriever.CONFIGS:
        hits, ms, timings = retriever.search(config, q["question"])
        assert 0 < len(hits) <= 5 and ms > 0 and timings


def test_source_case_is_found_when_included_and_never_when_excluded(retriever):
    found = 0
    for q in load_questions("eval50"):
        included, _, _ = retriever.search("dense", q["question"])
        found += q["id"] in [h["id"] for h in included]
        for config in Retriever.CONFIGS:
            excluded, _, _ = retriever.search(config, q["question"], exclude_ids=[q["id"]])
            assert q["id"] not in [h["id"] for h in excluded]
    assert found == 50


def test_prompt_uses_the_retrieved_fix(retriever):
    q = load_questions("eval50")[0]
    hits, _, _ = retriever.search("hybrid", q["question"])
    prompt = build_prompt(q["question"], hits)
    assert "Reference solutions to similar errors:" in prompt and "[1] (" in prompt
    assert "Reference solutions" not in build_prompt(q["question"], [])
