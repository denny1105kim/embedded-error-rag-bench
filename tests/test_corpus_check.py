"""The published corpus check: the files agree with each other and the duplicate selection can be rerun."""
import collections
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from analysis.common import load_questions  # noqa: E402
from corpus.check import apply  # noqa: E402
from corpus.check.apply import read_jsonl, select_duplicates, write_jsonl  # noqa: E402


def lines(name):
    with open(os.path.join(ROOT, "data/corpus", name), encoding="utf-8") as f:
        return [line for line in f if line.strip()]


@pytest.fixture(scope="module")
def check():
    corpus = collections.OrderedDict((json.loads(line)["id"], line) for line in lines("records.jsonl"))
    checked = collections.OrderedDict((json.loads(line)["id"], line) for line in lines("records_checked.jsonl"))
    outcomes = [json.loads(line) for line in lines("check_outcomes.jsonl")]
    pairs = [json.loads(line) for line in lines("check_duplicate_pairs.jsonl")]
    return corpus, checked, outcomes, pairs


def count(rows, field):
    return dict(collections.Counter(r[field] for r in rows if r[field] is not None))


def test_every_record_has_an_outcome(check):
    corpus, _, outcomes, _ = check
    assert [o["id"] for o in outcomes] == list(corpus)
    assert count(outcomes, "source_check") == {"MATCH": 1887, "PARTIAL": 4595, "MISMATCH": 668}
    assert count(outcomes, "recheck") == {"MATCH": 275, "PARTIAL": 138, "MISMATCH": 19}
    assert count(outcomes, "outcome") == {"kept": 6237, "rewritten": 406, "removed_no_fix": 236,
                                          "removed_mismatch": 19, "removed_duplicate": 252}
    for o in outcomes:
        if o["source_check"] != "MISMATCH":
            assert o["recheck"] is None and o["outcome"] in ("kept", "removed_duplicate")
        elif o["recheck"] is None:
            assert o["outcome"] == "removed_no_fix"
        elif o["recheck"] == "MISMATCH":
            assert o["outcome"] == "removed_mismatch"
        else:
            assert o["outcome"] in ("rewritten", "removed_duplicate")


def test_checked_corpus_follows_the_outcomes(check):
    corpus, checked, outcomes, _ = check
    outcome = {o["id"]: o["outcome"] for o in outcomes}
    assert list(checked) == [i for i in corpus if outcome[i] in ("kept", "rewritten")]
    assert len(checked) == 6643
    for rid, line in checked.items():
        assert (line == corpus[rid]) == (outcome[rid] == "kept")
    urls = [json.loads(line)["evidence"]["url"] for line in checked.values()]
    assert len(set(urls)) == len(urls)


def test_pair_verdicts(check):
    _, _, outcomes, pairs = check
    assert len(pairs) == 3455
    assert dict(collections.Counter(p["round"] for p in pairs)) == {1: 3312, 2: 143}
    used = [p for p in pairs if p["used"]]
    assert len(used) == len({(p["a"], p["b"]) for p in used}) == 3037
    assert count(used, "verdict") == {"SAME_FIX": 899, "SAME_PROBLEM_DIFFERENT_FIX": 138, "DIFFERENT_PROBLEM": 2000}
    after_rewriting = {o["id"] for o in outcomes if o["outcome"] in ("kept", "rewritten", "removed_duplicate")}
    assert len(after_rewriting) == 6895
    assert all(p["a"] in after_rewriting and p["b"] in after_rewriting and p["a"] < p["b"] for p in used)


def test_duplicate_removal_can_be_rerun(check):
    corpus, checked, outcomes, pairs = check
    merged = {o["id"]: o["recheck"] or o["source_check"] for o in outcomes
              if o["outcome"] in ("kept", "rewritten", "removed_duplicate")}
    evidence = {rid: json.loads(corpus[rid])["evidence"] for rid in merged}
    same = [(p["a"], p["b"]) for p in pairs if p["used"] and p["verdict"] == "SAME_FIX"]
    first = [json.loads(line)["id"] for line in lines("check_keep_first.jsonl")]
    removed, clusters = select_duplicates(evidence, merged, same, first)
    assert removed == {o["id"]: o["duplicate_of"] for o in outcomes if o["outcome"] == "removed_duplicate"}
    assert len(clusters) == 152 and sum(len(c) for c in clusters) == 414
    judged_same = set(same)
    for rid, kept in removed.items():               # removed only against a record that stays
        assert kept in checked and tuple(sorted((rid, kept))) in judged_same


def test_dedup_command_replaces_an_earlier_run(check, tmp_path, monkeypatch):
    corpus, checked, outcomes, pairs = check
    path = {name: str(tmp_path / (name + ".jsonl")) for name in ("merged", "verdicts", "outcomes", "none", "out")}
    write_jsonl(path["merged"], [{"id": o["id"], "evidence": json.loads(corpus[o["id"]])["evidence"]}
                                 for o in outcomes if o["outcome"] in ("kept", "rewritten", "removed_duplicate")])
    write_jsonl(path["verdicts"], [p for p in pairs if p["used"]])
    write_jsonl(path["outcomes"], outcomes)
    write_jsonl(path["none"], [])

    def dedup(keep_first):
        monkeypatch.setattr(sys, "argv", ["apply.py", "dedup", "--records", path["merged"], "--verdicts",
                                          path["verdicts"], "--outcomes", path["outcomes"],
                                          "--keep-first", keep_first, "--out", path["out"]])
        apply.main()
        return read_jsonl(path["outcomes"]), {r["id"] for r in read_jsonl(path["out"])}

    other, kept = dedup(path["none"])                # no preference list: a different choice in some clusters
    assert other != outcomes and len(kept) == len(checked)
    again, kept = dedup(os.path.join(ROOT, "data/corpus/check_keep_first.jsonl"))
    assert again == outcomes and kept == set(checked)


def test_keep_first_starts_with_the_evaluation_questions():
    first = [json.loads(line)["id"] for line in lines("check_keep_first.jsonl")]
    assert first[:50] == [q["id"] for q in load_questions("eval50")] and len(first) == 80
