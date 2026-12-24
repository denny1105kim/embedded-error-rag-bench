#!/usr/bin/env python3
"""Build-error questions and their answers from the official Stack Overflow data dump.

    python corpus/collect/stackoverflow_dump_errors.py --xml stackoverflow.com-Posts.xml

Reads Posts.xml twice with a streaming parser. The first pass keeps answered
questions whose text names a build step and a language or tool. The second pass
takes, for each of them, the accepted answer and every other answer with a
score of at least --min-answer-score, and keeps a question and answer pair
when it contains a build-error phrase. One row is written for each answer, so
`accepted_answer` can be false here. Narrowing to embedded build and runtime
errors happens later, in corpus/filter.py.
Out: data/raw/stackoverflow_dump_errors.jsonl
"""
import argparse, hashlib, html, json, os, re
import xml.etree.ElementTree as ET

BUILD_TERMS = ["compile", "compiler", "build", "cmake", "make", "ninja", "gradle", "maven", "linker",
               "undefined reference", "fatal error", "no such file or directory", "not declared",
               "ci", "jenkins", "github actions"]
TAG_TERMS = ["c++", "c", "cmake", "makefile", "gcc", "g++", "clang", "java", "maven", "gradle",
             "android", "python", "rust", "go", "linux"]
ERROR_PHRASES = ["build failed", "build failure", "ci failed", "github actions failed", "jenkins failed",
                 "compile error", "compilation error", "compiler error", "linker error",
                 "undefined reference", "fatal error", "no such file or directory",
                 "not declared in this scope", "cannot find -l", "cmake error", "make error",
                 "ninja failed", "gradle failed", "maven failed", "pytest failed", "test failed",
                 "segmentation fault"]
ERROR_LINE_MARKS = ["fatal error", "undefined reference", "error:", "error ", "cannot find", "not declared",
                    "no such file", "failed"]
LANGUAGE_OF_TAG = {"c++": "cpp", "cpp": "cpp", "c": "c", "cmake": "cmake", "makefile": "make",
                   "java": "java", "python": "python", "rust": "rust", "go": "go",
                   "javascript": "javascript", "typescript": "typescript", "android": "java", "linux": "cpp"}


def strip_html(text):
    """Plain text of a post body; code blocks and inline code are kept."""
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<pre><code>(.*?)</code></pre>", r"\n\1\n", text, flags=re.S | re.I)
    text = re.sub(r"<code>(.*?)</code>", r"`\1`", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def to_int(value):
    try:
        return int(value)
    except Exception:
        return 0


def tags_of(s):
    if not s:
        return []
    return [t.strip() for t in s.replace("><", "|").replace("<", "").replace(">", "").split("|") if t.strip()]


def language_of(tags):
    if not tags:
        return "unknown"
    text = tags.lower().replace("><", " ").replace("<", " ").replace(">", " ")
    for tag, language in LANGUAGE_OF_TAG.items():
        if tag in text:
            return language
    return "unknown"


def is_build_question(title, body, tags):
    text = f"{title}\n{body}\n{tags}".lower()
    return any(t in text for t in BUILD_TERMS) and any(t in text for t in TAG_TERMS)


def error_line(text):
    """The line that looks most like the diagnostic, at most 500 characters."""
    if not text:
        return ""
    lines = re.split(r"[\r\n]+", text)
    for mark in ERROR_LINE_MARKS:
        for line in lines:
            if mark in line.lower():
                return line.strip()[:500]
    return text.strip()[:500]


def collect_questions(xml, max_questions):
    questions = {}
    for _, e in ET.iterparse(xml, events=("end",)):
        if e.tag != "row":
            e.clear(); continue
        a = e.attrib
        if a.get("PostTypeId") != "1":
            e.clear(); continue
        qid = a.get("Id")
        title, body, tags = strip_html(a.get("Title", "")), strip_html(a.get("Body", "")), a.get("Tags", "")
        if not is_build_question(title, body, tags) or to_int(a.get("AnswerCount")) <= 0:
            e.clear(); continue
        questions[qid] = {"title": title, "body": body, "tags": tags_of(tags), "score": to_int(a.get("Score")),
                          "accepted_answer_id": a.get("AcceptedAnswerId"), "creation_date": a.get("CreationDate"),
                          "language": language_of(tags), "url": f"https://stackoverflow.com/questions/{qid}"}
        e.clear()
        if len(questions) % 50000 == 0:
            print(f"[pass1] questions={len(questions)}", flush=True)
        if len(questions) >= max_questions:
            break
    return questions


def attach_answers(xml, questions, min_answer_score, max_rows):
    rows = []
    for _, e in ET.iterparse(xml, events=("end",)):
        if e.tag != "row":
            e.clear(); continue
        a = e.attrib
        if a.get("PostTypeId") != "2" or a.get("ParentId") not in questions:
            e.clear(); continue
        qid, q = a.get("ParentId"), questions[a.get("ParentId")]
        answer_score = to_int(a.get("Score"))
        accepted = a.get("Id") == q.get("accepted_answer_id")
        if not accepted and answer_score < min_answer_score:
            e.clear(); continue
        answer = strip_html(a.get("Body", ""))
        text = f"{q['title']}\n{q['body']}\n{answer}"
        if not any(p in text.lower() for p in ERROR_PHRASES):
            e.clear(); continue
        rows.append({"id": f"stackoverflow_{qid}_{a.get('Id')}", "source": "stackoverflow",
                     "title": q["title"], "body": q["body"], "answer": answer,
                     "error_message": error_line(text), "tags": q["tags"], "score": q["score"],
                     "answer_score": answer_score, "accepted_answer": accepted, "language": q["language"],
                     "url": q["url"], "creation_date": q["creation_date"]})
        e.clear()
        if len(rows) % 50000 == 0:
            print(f"[pass2] rows={len(rows)}", flush=True)
        if len(rows) >= max_rows:
            break
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--xml", default="data/stackexchange/stackoverflow.com-Posts.xml")
    ap.add_argument("--out", default="data/raw/stackoverflow_dump_errors.jsonl")
    ap.add_argument("--max-questions", type=int, default=800000)
    ap.add_argument("--max", type=int, default=150000, help="most rows to write")
    ap.add_argument("--min-answer-score", type=int, default=1)
    args = ap.parse_args()
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)

    questions = collect_questions(args.xml, args.max_questions)
    print(f"[pass1 done] questions={len(questions)}", flush=True)
    rows = attach_answers(args.xml, questions, args.min_answer_score, args.max)

    seen, written = set(), 0
    with open(args.out, "w", encoding="utf-8") as f:
        for row in rows:
            text = row["title"] + row["error_message"] + row["answer"][:500]
            key = hashlib.sha1(text.encode("utf-8", errors="ignore")).hexdigest()
            if key in seen:
                continue
            seen.add(key)
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            written += 1
    print(f"[OK] wrote {written} -> {args.out}")


if __name__ == "__main__":
    main()
