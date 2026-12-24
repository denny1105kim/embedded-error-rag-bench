#!/usr/bin/env python3
"""Apply the judge's verdicts: replace or drop mismatching records, then remove duplicates.

    python corpus/check/apply.py merge --records data/corpus.jsonl --source data/check/source.jsonl \\
        --reextracted data/check/reextracted.jsonl --recheck data/check/recheck.jsonl \\
        --out data/check/merged.jsonl --outcomes data/check/outcomes.jsonl

    python corpus/check/apply.py dedup --records data/check/merged.jsonl --verdicts data/check/pair_verdicts.jsonl \\
        --outcomes data/check/outcomes.jsonl --keep-first data/corpus/check_keep_first.jsonl \\
        --out data/corpus_checked.jsonl

merge   A record whose root cause and fix agree with its source (MATCH or PARTIAL)
        is kept as it is. A MISMATCH record is replaced by its re-extracted
        version if the judge accepts that version, and dropped otherwise.
dedup   Records joined by SAME_FIX verdicts form a cluster. Within a cluster the
        records are visited in order of preference and a record is removed when
        it has a SAME_FIX verdict with a record that is already kept, so every
        removed record was judged directly against the record that replaces it.

Both steps are deterministic. The outcome of every record is written to the
outcomes file (docs/schema.md).
"""
import argparse
import collections
import json

KEEP = ("MATCH", "PARTIAL")


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def verdicts_by(rows, key):
    return {row[key]: row["verdict"] for row in rows if row.get("verdict")}


def merge(records, source, reextracted, recheck):
    """Returns (records after the source correction, one outcome row per input record)."""
    new = {r["id"]: r for r in reextracted}
    unjudged = [r["id"] for r in records if r["id"] not in source] + [rid for rid in new if rid not in recheck]
    if unjudged:
        raise SystemExit(f"{len(unjudged)} records have no verdict yet (first: {unjudged[0]}); rerun judge.py")
    kept, outcomes = [], []
    for r in records:
        rid = r["id"]
        row = {"id": rid, "source_check": source[rid], "recheck": None, "outcome": "kept", "duplicate_of": None}
        if source[rid] in KEEP:
            kept.append(r)
        elif rid in new:
            row["recheck"] = recheck[rid]
            if recheck[rid] in KEEP:
                row["outcome"] = "rewritten"
                kept.append(new[rid])
            else:
                row["outcome"] = "removed_mismatch"
        else:
            row["outcome"] = "removed_no_fix"      # the extractor found no fix in the source
        outcomes.append(row)
    return kept, outcomes


def select_duplicates(evidence, verdict_of, same_fix_pairs, keep_first=()):
    """Choose the records to remove. Returns {removed id: id of the kept record it duplicates}.

    evidence     {id: evidence dict of the record}
    verdict_of   {id: MATCH or PARTIAL}, the verdict of the text the record has now
    keep_first   ids that are preferred in this order (source cases of the evaluation questions)
    """
    rank = {rid: i for i, rid in enumerate(keep_first)}

    def preference(rid):
        ev = evidence[rid]
        return (rank.get(rid, len(rank)), KEEP.index(verdict_of[rid]), 0 if ev.get("accepted") else 1,
                -(ev.get("answer_score") or 0), rid)

    parent, linked = {}, collections.defaultdict(set)

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in same_fix_pairs:
        linked[a].add(b)
        linked[b].add(a)
        parent[find(a)] = find(b)
    clusters = collections.defaultdict(list)
    for x in list(parent):
        clusters[find(x)].append(x)

    removed, kept = {}, set()
    for members in clusters.values():
        for x in sorted(members, key=preference):
            judged_same = linked[x] & kept
            if judged_same:
                removed[x] = sorted(judged_same, key=preference)[0]
            else:
                kept.add(x)
    return removed, list(clusters.values())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("merge")
    m.add_argument("--records", required=True)
    m.add_argument("--source", required=True, help="verdicts of judge.py source")
    m.add_argument("--reextracted", required=True, help="post-processed records of the correction pass")
    m.add_argument("--recheck", required=True, help="verdicts of judge.py source on the re-extracted records")
    m.add_argument("--out", required=True)
    m.add_argument("--outcomes", required=True)
    d = sub.add_parser("dedup")
    d.add_argument("--records", required=True, help="output of the merge step")
    d.add_argument("--verdicts", required=True, help="verdicts of judge.py duplicates")
    d.add_argument("--outcomes", required=True, help="outcomes file of the merge step, updated in place")
    d.add_argument("--keep-first", help="JSONL file whose ids are kept in preference to other records")
    d.add_argument("--out", required=True)
    args = ap.parse_args()

    if args.cmd == "merge":
        kept, outcomes = merge(read_jsonl(args.records), verdicts_by(read_jsonl(args.source), "id"),
                               read_jsonl(args.reextracted), verdicts_by(read_jsonl(args.recheck), "id"))
        write_jsonl(args.out, kept)
        write_jsonl(args.outcomes, outcomes)
        print(len(kept), "records;", dict(collections.Counter(o["outcome"] for o in outcomes)))
        return

    records = read_jsonl(args.records)
    ids = {r["id"] for r in records}
    outcomes = read_jsonl(args.outcomes)
    unjudged = [v["a"] + "|" + v["b"] for v in read_jsonl(args.verdicts) if not v.get("verdict")]
    if unjudged:
        raise SystemExit(f"{len(unjudged)} pairs have no verdict yet (first: {unjudged[0]}); rerun judge.py")
    now = {o["id"]: o["recheck"] or o["source_check"] for o in outcomes}
    pairs = [(v["a"], v["b"]) for v in read_jsonl(args.verdicts)
             if v.get("verdict") == "SAME_FIX" and v["a"] in ids and v["b"] in ids]
    first = [q["id"] for q in read_jsonl(args.keep_first)] if args.keep_first else []
    removed, clusters = select_duplicates({r["id"]: r["evidence"] for r in records}, now, pairs, first)
    for o in outcomes:
        if o["outcome"] == "removed_duplicate":        # left by an earlier run of this step
            o["outcome"], o["duplicate_of"] = ("rewritten" if o["recheck"] else "kept"), None
        if o["id"] in removed:
            o["outcome"], o["duplicate_of"] = "removed_duplicate", removed[o["id"]]
    write_jsonl(args.out, [r for r in records if r["id"] not in removed])
    write_jsonl(args.outcomes, outcomes)
    print(f"{len(clusters)} clusters, {len(removed)} duplicates removed, {len(records) - len(removed)} records")


if __name__ == "__main__":
    main()
