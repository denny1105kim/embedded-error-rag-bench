#!/usr/bin/env python3
"""Multi-site StackExchange collection of C/C++ build/compile/link errors.
Queries NON-StackOverflow SE sites that carry real C/C++ error incidents
(arduino, raspberrypi, unix, codereview, electronics, ...) for error questions
with accepted answers, and emits the raw schema that corpus/filter.py reads.

Loads STACKEXCHANGE_KEY from .env. Resumable (seen cache), quota/backoff aware.
Out: data/raw/stackexchange_sites_cpp.jsonl
"""
import argparse, gzip, html, json, os, re, sys, time, urllib.parse, urllib.request

API = "https://api.stackexchange.com/2.3"
SITES = ["arduino", "raspberrypi", "unix", "codereview", "electronics",
         "reverseengineering", "robotics", "gamedev", "softwareengineering",
         "codegolf", "emacs", "askubuntu"]
TAGS = ["c++", "c", "gcc", "g++", "clang", "cmake", "make", "makefile", "linker",
        "compilation", "compiler-errors", "undefined-reference", "segmentation-fault",
        "avr", "arduino-ide", "embedded", "cross-compiling", "g++"]
ERR = re.compile(r"error|undefined reference|fatal|cannot|no such|undeclared|expected|"
                 r"linker|no matching|multiple definition|not declared|conflicting", re.I)


def load_key():
    p = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
    if os.path.exists(p):
        for l in open(p):
            if l.startswith("STACKEXCHANGE_KEY="):
                return l.split("=", 1)[1].strip()
    return os.getenv("STACKEXCHANGE_KEY")


def _get(path, key, **p):
    if key:
        p["key"] = key
    url = f"{API}/{path}?" + urllib.parse.urlencode(p)
    for _ in range(5):
        try:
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
        except Exception:
            time.sleep(6)
    return {}


def strip(t):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t or ""))).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/raw/stackexchange_sites_cpp.jsonl")
    ap.add_argument("--cache", default="data/raw/.se_seen.jsonl")
    ap.add_argument("--max-pages", type=int, default=10)  # 100/page
    args = ap.parse_args()
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    key = load_key()
    if not key:
        print("[warn] no STACKEXCHANGE_KEY — running unauthenticated (300 req/day cap)", flush=True)

    seen = set()
    if os.path.exists(args.cache):
        for l in open(args.cache):
            try:
                seen.add(json.loads(l)["id"])
            except Exception:
                continue
    print(f"[se] resuming: {len(seen)} seen", flush=True)

    out_f = open(args.out, "a"); cache_f = open(args.cache, "a")
    written = 0
    for site in SITES:
        for tag in TAGS:
            q = {}
            for page in range(1, args.max_pages + 1):
                d = _get("questions", key, site=site, tagged=tag, order="desc", sort="votes",
                         filter="withbody", page=page, pagesize=100)
                items = d.get("items", [])
                for it in items:
                    if it.get("accepted_answer_id"):
                        q[it["question_id"]] = it
                if not d.get("has_more"):
                    break
                if d.get("quota_remaining", 99) < 15:
                    print(f"[se] quota low, stop ({site}/{tag})", flush=True); break
                time.sleep(0.2)
            # fetch accepted answers
            acc = {it["accepted_answer_id"]: qid for qid, it in q.items()}
            ans = {}
            ids = list(acc.keys())
            for i in range(0, len(ids), 100):
                batch = ids[i:i + 100]
                d = _get("answers/" + ";".join(map(str, batch)), key, site=site,
                         filter="withbody", pagesize=100)
                for it in d.get("items", []):
                    ans[it["answer_id"]] = it
                time.sleep(0.2)
            for qid, it in q.items():
                sid = f"se_{site}_{qid}"
                if sid in seen:
                    continue
                seen.add(sid)
                a = ans.get(it.get("accepted_answer_id"))
                if not a:
                    cache_f.write(json.dumps({"id": sid}) + "\n"); continue
                title = strip(it.get("title"))
                body = strip(it.get("body"))[:4000]
                if not ERR.search(title + " " + body[:800]):
                    cache_f.write(json.dumps({"id": sid}) + "\n"); continue
                rec = {"id": sid, "source": f"se_{site}", "title": title, "body": body,
                       "tags": it.get("tags", []) + ["c++"], "answer": strip(a.get("body"))[:3500],
                       "answer_score": int(a.get("score", 0) or 0), "accepted_answer": True,
                       "error_message": "", "score": int(it.get("score", 0) or 0),
                       "language": "cpp", "url": it.get("link", "")}
                out_f.write(json.dumps(rec, ensure_ascii=False) + "\n"); out_f.flush()
                cache_f.write(json.dumps({"id": sid}) + "\n"); cache_f.flush()
                written += 1
            print(f"[se] {site}/{tag}: total written={written}", flush=True)
    out_f.close(); cache_f.close()
    print(f"[OK] wrote {written} -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
