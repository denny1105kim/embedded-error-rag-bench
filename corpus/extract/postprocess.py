#!/usr/bin/env python3
"""Turn the extractor's shard outputs into the final corpus of case records.

    python corpus/extract/postprocess.py --candidates data/candidates.jsonl \\
        --shards data/extract/out --out data/corpus.jsonl

For every candidate the extractor returns one JSON line: either a rejection
(accept=false with a reason) or a case record. This step is deterministic:

  1. keep accepted records whose id matches a candidate (first occurrence wins)
  2. enforce the label vocabularies; records with no fix or root cause are dropped
  3. correct error_type / error_class from the diagnostic text where an
     unambiguous signal exists ("undefined reference to" is a link error
     whatever label the extractor chose)
  4. attach the source URL and metadata from the candidate, and build the
     text that is indexed for retrieval
"""
import argparse
import collections
import glob
import json
import re

# Label vocabularies (the same lists the extraction instructions give the model).
ERROR_CLASS = ["memory", "linking", "build_config", "api_runtime"]
ERROR_TYPE = [
    "runtime.null_deref", "runtime.bounds_overflow", "runtime.alloc_failure",
    "runtime.lifetime", "runtime.uninitialized", "runtime.api_misuse",
    "link.undefined_reference", "link.multiple_definition", "link.missing_library",
    "build.make", "build.cmake", "other",
]
CHECK_PATTERN = ["null_check", "bounds_check", "lifetime_guard", "init_required",
                 "alloc_guard", "return_value_check", "none"]
FIX_SCOPE = ["environment", "config", "code_local"]
BUILD_STAGE = ["link", "runtime", "build_config", "dependency"]
TOOLCHAIN_FAMILY = ["gcc", "clang", "msvc", "buildsys", "embedded", "gpu", "unknown"]
PLATFORM = ["linux", "windows", "macos", "embedded", "unknown"]

# Diagnostic phrases that identify the error type on their own.
SIGNALS = [
    (re.compile(r"undefined reference to|undefined symbol|Undefined symbols for architecture",
                re.I), "link.undefined_reference"),
    (re.compile(r"multiple definition of|duplicate symbol", re.I), "link.multiple_definition"),
    (re.compile(r"cannot find -l\S+|ld: library not found|No such file or directory.*\.(so|a)\b|"
                r"could not find (package|library)|Package .* was not found", re.I),
     "link.missing_library"),
    (re.compile(r"CMake Error|CMakeLists\.txt:\d+", re.I), "build.cmake"),
    (re.compile(r"^make(\[\d+\])?:.*(Error|No rule to make target)|Makefile:\d+:", re.I | re.M),
     "build.make"),
    (re.compile(r"null pointer dereference|NULL pointer|Unable to handle kernel NULL", re.I),
     "runtime.null_deref"),
    (re.compile(r"out of bounds|index out of range|buffer overflow|stack smashing detected|"
                r"AddressSanitizer: (heap|stack|global)-buffer-overflow", re.I),
     "runtime.bounds_overflow"),
    (re.compile(r"use[- ]after[- ]free|double free|AddressSanitizer: heap-use-after-free|"
                r"free\(\): invalid pointer", re.I), "runtime.lifetime"),
    (re.compile(r"std::bad_alloc|out of memory|OOM|cannot allocate memory|malloc.*failed", re.I),
     "runtime.alloc_failure"),
    (re.compile(r"uninitialised value|uninitialized value|Conditional jump .* uninitialised", re.I),
     "runtime.uninitialized"),
]
CLASS_OF = {"link": "linking", "build": "build_config", "runtime": "api_runtime"}
MEMORY_TYPES = {"runtime.null_deref", "runtime.bounds_overflow", "runtime.alloc_failure",
                "runtime.lifetime", "runtime.uninitialized"}



def deterministic_fix(rec):
    """Set error_type / error_class from the diagnostic text when a rule matches.

    Returns True if the label was changed. Without a matching signal the
    record is left as the extractor wrote it.
    """
    hay = " ".join([rec.get("error_signature", {}).get("raw_error", ""),
                    rec.get("error_signature", {}).get("normalized_error", "")])
    for pat, et in SIGNALS:
        if pat.search(hay):
            changed = rec.get("error_type") != et
            rec["error_type"] = et
            rec["error_class"] = ("memory" if et in MEMORY_TYPES
                                  else CLASS_OF.get(et.split(".")[0], rec.get("error_class")))
            return changed
    return False


def coerce(rec, cand):
    """Enforce the label vocabularies and fill empty fields. Returns None if the record is unusable."""
    for f, allowed in (("error_class", ERROR_CLASS), ("error_type", ERROR_TYPE),
                       ("check_pattern", CHECK_PATTERN), ("fix_scope", FIX_SCOPE),
                       ("build_stage", BUILD_STAGE), ("toolchain_family", TOOLCHAIN_FAMILY),
                       ("platform", PLATFORM)):
        v = (rec.get(f) or "").strip().lower()
        if v not in allowed:
            # an out-of-vocabulary value falls back to a neutral label instead of dropping the record
            if f == "error_type":
                v = "other"
            elif f == "error_class":
                v = CLASS_OF.get((rec.get("error_type") or "").split(".")[0], "api_runtime")
            elif f in ("toolchain_family", "platform"):
                v = "unknown"
            elif f == "check_pattern":
                v = "none"
            elif f == "build_stage":
                v = "runtime"
            else:
                return None
        rec[f] = v
    ck = rec.setdefault("compact_knowledge", {})
    if not (ck.get("fix") or "").strip() or not (ck.get("root_cause") or "").strip():
        return None
    es = rec.setdefault("error_signature", {})
    if not (es.get("raw_error") or "").strip():
        es["raw_error"] = (cand.get("raw_error_hint") or "")[:2000]
    if not (es.get("normalized_error") or "").strip():
        es["normalized_error"] = es["raw_error"]
    if rec["check_pattern"] == "none":
        rec["check_rule"] = ""
    rec["language"] = "c" if (rec.get("language") or "").lower() == "c" else "cpp"
    return rec


def positive_text(rec):
    """The text that is embedded and indexed for retrieval."""
    ck = rec["compact_knowledge"]
    parts = [rec["error_signature"]["normalized_error"], ck.get("problem", ""),
             ck.get("root_cause", ""), ck.get("fix", "")]
    if rec.get("check_rule"):
        parts.append(rec["check_rule"])
    return " ".join(p.strip() for p in parts if p and p.strip())[:1200]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--candidates", default="data/candidates.jsonl")
    ap.add_argument("--shards", default="data/extract/out", help="directory with the extractor's shard_*.jsonl")
    ap.add_argument("--out", default="data/corpus.jsonl")
    args = ap.parse_args()

    cands = {}
    for line in open(args.candidates, encoding="utf-8"):
        line = line.strip()
        if line:
            c = json.loads(line)
            cands[c["id"]] = c

    stat = collections.Counter()
    seen = set()
    recs = []
    for path in sorted(glob.glob(f"{args.shards}/shard_*.jsonl")):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                stat["parse_fail"] += 1
                continue
            cid = rec.get("id")
            c = cands.get(cid)
            if c is None or cid in seen:
                stat["orphan_or_dup"] += 1
                continue
            seen.add(cid)
            if not rec.get("accept", False):
                stat["reject"] += 1
                continue
            rec = coerce(rec, c)
            if rec is None:
                stat["schema_fail"] += 1
                continue
            if deterministic_fix(rec):
                stat["label_corrected"] += 1
            rec.pop("accept", None)
            rec.pop("reject_reason", None)
            rec["id"] = "dcek_" + cid
            rec["positive_text"] = positive_text(rec)
            rec["evidence"] = {"source_candidate_id": cid, "url": c.get("url", ""),
                               "source": c.get("source", ""),
                               "answer_score": c.get("answer_score"),
                               "accepted": c.get("accepted")}
            rec["domains"] = c.get("domains") or []
            recs.append(rec)
            stat["ok"] += 1

    with open(args.out, "w", encoding="utf-8") as f:
        for rec in recs:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    domains = collections.Counter(d for r in recs for d in r["domains"])
    print(f"[postprocess] {len(seen):,}/{len(cands):,} candidates had an extractor output "
          f"-> {stat['ok']:,} case records -> {args.out}")
    print(dict(stat))
    print(dict(domains.most_common()))


if __name__ == "__main__":
    main()
