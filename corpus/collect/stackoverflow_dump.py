#!/usr/bin/env python3
"""C/C++ questions with an accepted answer from the official Stack Overflow data dump.

    python corpus/collect/stackoverflow_dump.py --xml stackoverflow.com-Posts.xml

Reads Posts.xml with a streaming parser (constant memory) and keeps every
C/C++-tagged question that has an accepted answer, together with the answer
text, its score and the question tags. Narrowing to embedded build and runtime
errors happens later, in corpus/filter.py.
Out: data/raw/stackoverflow_dump_cpp.jsonl
"""
import argparse, html, json, os, re
import xml.etree.ElementTree as ET

CPP_TAGS = {"c++", "c", "gcc", "g++", "clang", "cmake", "makefile", "make", "linker",
            "c++11", "c++14", "c++17", "c++20", "stl", "boost", "pointers", "g++4.8",
            "undefined-reference", "segmentation-fault", "ld", "cross-compiling",
            "static-libraries", "shared-libraries", "header-files", "compiler-errors"}
ERR = re.compile(r"error|undefined reference|fatal|cannot|no such|segmentation|linker|expected|undeclared|not declared|no matching", re.I)


def tags_of(s):
    if not s: return []
    return [t for t in s.replace("><", "|").replace("<", "").replace(">", "").split("|") if t]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--xml", default="data/stackexchange/stackoverflow.com-Posts.xml")
    ap.add_argument("--out", default="data/raw/stackoverflow_dump_cpp.jsonl")
    ap.add_argument("--max", type=int, default=300000)
    ap.add_argument("--require-error", action="store_true", help="also require an error keyword (stricter/harder)")
    args = ap.parse_args()
    os.makedirs(os.path.dirname(args.out), exist_ok=True)

    # pass 1: questions
    q = {}        # qid -> dict
    acc2q = {}    # accepted_answer_id -> qid
    n = 0
    for _, e in ET.iterparse(args.xml, events=("end",)):
        if e.tag != "row": continue
        a = e.attrib
        if a.get("PostTypeId") == "1":
            tg = tags_of(a.get("Tags", ""))
            if not (set(tg) & CPP_TAGS):
                e.clear(); continue
            aid = a.get("AcceptedAnswerId")
            if not aid:
                e.clear(); continue
            title = html.unescape(a.get("Title", "") or "")
            body = html.unescape(re.sub(r"<[^>]+>", " ", a.get("Body", "") or ""))
            if args.require_error and not ERR.search(title + " " + body[:600]):
                e.clear(); continue
            qid = a.get("Id")
            q[qid] = {"id": f"cpp_so_{qid}", "source": "stackoverflow", "title": title.strip(),
                      "body": re.sub(r"\s+", " ", body).strip()[:4000], "tags": tg,
                      "score": int(a.get("Score", 0) or 0), "accepted_answer_id": aid,
                      "url": f"https://stackoverflow.com/q/{qid}", "language": "cpp"}
            acc2q[aid] = qid
            if len(q) % 50000 == 0:
                print(f"[pass1] questions={len(q)}", flush=True)
            if len(q) >= args.max:
                e.clear(); break
        e.clear()
    print(f"[pass1 done] questions={len(q)}", flush=True)

    # pass 2: accepted answers
    written = 0
    fout = open(args.out, "w")
    for _, e in ET.iterparse(args.xml, events=("end",)):
        if e.tag != "row": e.clear(); continue
        a = e.attrib
        if a.get("PostTypeId") == "2" and a.get("Id") in acc2q:
            qid = acc2q[a["Id"]]
            rec = q.get(qid)
            if rec:
                body = html.unescape(re.sub(r"<[^>]+>", " ", a.get("Body", "") or ""))
                ans = re.sub(r"\s+", " ", body).strip()
                if len(ans) >= 80:
                    rec = dict(rec); rec.pop("accepted_answer_id", None)
                    rec["answer"] = ans[:3500]; rec["answer_score"] = int(a.get("Score", 0) or 0)
                    rec["accepted_answer"] = True; rec["error_message"] = ""
                    fout.write(json.dumps(rec, ensure_ascii=False) + "\n"); written += 1
                    if written % 50000 == 0: print(f"[pass2] written={written}", flush=True)
        e.clear()
    fout.close()
    print(f"[OK] wrote {written} -> {args.out}")


if __name__ == "__main__":
    main()
