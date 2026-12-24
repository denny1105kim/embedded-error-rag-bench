#!/usr/bin/env python3
"""C/C++ questions with an accepted answer from Stack Overflow, through the Stack Exchange API.

    python corpus/collect/stackoverflow_api.py

For each tag the questions are read in order of votes, then the accepted
answers are fetched. A question is kept when its accepted answer has at least
80 characters of text. Narrowing to embedded build and runtime errors happens
later, in corpus/filter.py.

Loads STACKEXCHANGE_KEY from .env (optional; it raises the daily quota).
Out: data/raw/stackoverflow_api_cpp.jsonl
"""
import argparse, gzip, html, json, os, re, time, urllib.parse, urllib.request

API = "https://api.stackexchange.com/2.3"
TAGS = ["c++", "c", "gcc", "g++", "clang", "cmake", "makefile", "make", "linker",
        "undefined-reference", "segmentation-fault", "ld", "cross-compiling",
        "static-libraries", "shared-libraries", "header-files", "c++11", "c++17",
        "compiler-errors", "linker-error", "g++4.8", "stdc++", "autotools", "pkg-config"]


def load_key():
    p = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
    if os.path.exists(p):
        for l in open(p):
            if l.startswith("STACKEXCHANGE_KEY="):
                return l.split("=", 1)[1].strip()
    return os.getenv("STACKEXCHANGE_KEY")


def _get(path, key, **p):
    p.setdefault("site", "stackoverflow")
    if key:
        p["key"] = key
    url = f"{API}/{path}?" + urllib.parse.urlencode(p)
    raw = urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "embedded-error-collector"}), timeout=45).read()
    try:
        raw = gzip.decompress(raw)
    except Exception:
        pass
    d = json.loads(raw)
    if d.get("backoff"):
        time.sleep(d["backoff"] + 1)
    return d


def strip_html(text):
    """Plain text of a post body; code blocks and inline code are kept."""
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<pre><code>(.*?)</code></pre>", r"\n\1\n", text, flags=re.S | re.I)
    text = re.sub(r"<code>(.*?)</code>", r"`\1`", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def fetch_questions(tag, max_pages, key):
    out = {}
    for page in range(1, max_pages + 1):
        try:
            d = _get("questions", key, tagged=tag, order="desc", sort="votes",
                     filter="withbody", page=page, pagesize=100)
        except Exception as e:
            print(f"  [tag {tag} p{page}] error {str(e)[:60]}", flush=True); break
        for it in d.get("items", []):
            out[it["question_id"]] = it
        if not d.get("has_more"):
            break
        if d.get("quota_remaining", 1) < 20:
            print("  [quota low] stopping", flush=True); break
        time.sleep(0.15)
    return out


def fetch_answers(ids, key):
    answers = {}
    ids = list(ids)
    for i in range(0, len(ids), 100):
        batch = ids[i:i + 100]; page = 1
        while True:
            try:
                d = _get("answers/" + ";".join(map(str, batch)), key, filter="withbody", pagesize=100, page=page)
            except Exception:
                break
            for it in d.get("items", []):
                answers[it["answer_id"]] = it
            if not d.get("has_more"):
                break
            page += 1; time.sleep(0.15)
        time.sleep(0.15)
    return answers


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="data/raw/stackoverflow_api_cpp.jsonl")
    ap.add_argument("--max-pages", type=int, default=120)  # 100 questions per page
    args = ap.parse_args()
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    key = load_key()
    if not key:
        print("[warn] no STACKEXCHANGE_KEY, running unauthenticated (300 requests a day)", flush=True)

    questions = {}
    for tag in TAGS:
        found = fetch_questions(tag, args.max_pages, key)
        questions.update(found)
        print(f"[tag {tag}] +{len(found)} (total {len(questions)})", flush=True)
    accepted = {q["accepted_answer_id"]: qid for qid, q in questions.items() if q.get("accepted_answer_id")}
    print(f"[accepted] {len(accepted)} of {len(questions)} questions", flush=True)
    answers = fetch_answers(accepted.keys(), key)

    rows = []
    for qid, q in questions.items():
        answer = answers.get(q.get("accepted_answer_id")) if q.get("accepted_answer_id") else None
        text = strip_html(answer.get("body")) if answer else ""
        if not text or len(text) < 80:
            continue
        rows.append({"id": f"cpp_so_{qid}", "source": "stackoverflow",
                     "title": strip_html(q.get("title")), "body": strip_html(q.get("body")),
                     "answer": text, "error_message": "", "tags": q.get("tags", []),
                     "score": q.get("score", 0), "answer_score": answer.get("score", 0),
                     "accepted_answer": True, "language": "cpp",
                     "url": q.get("link", f"https://stackoverflow.com/q/{qid}")})
    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"[OK] wrote {len(rows)} -> {args.out}")


if __name__ == "__main__":
    main()
