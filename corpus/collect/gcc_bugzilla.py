#!/usr/bin/env python3
"""GCC Bugzilla crawler -> real compile/build/link error incidents with resolutions.

GCC's Bugzilla is a deep well of build/compile errors that even strong models
miss: ICEs, rejects-valid, error-message wording bugs, link failures — each with
a reproducer and an expert resolution comment. Uses the standard Bugzilla 5 REST
API (no auth, generous limits), so it runs in parallel with the GitHub crawlers
without touching their rate budget. Same raw schema as the GitHub collectors.
Resumable via an id-offset checkpoint.

Out: data/raw/gcc_bugzilla.jsonl
"""
import argparse, gzip, html, json, os, re, time, urllib.parse, urllib.request

BASES = [
    ("gcc", "https://gcc.gnu.org/bugzilla/rest"),
]
# Bugzilla components that carry user-facing build/compile/link errors
COMPONENTS = ["c++", "c", "preprocessor", "driver", "middle-end", "libstdc++",
              "target", "inline-asm", "lto"]
ERR = re.compile(
    r"error:|internal compiler error|ICE|undefined reference|cannot|no such|"
    r"rejects|expected|not declared|no matching|multiple definition|"
    r"undeclared|conflicting|incomplete type|does not name|fatal", re.I)


def strip(t):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t or ""))).strip()


def get(url):
    for _ in range(5):
        try:
            raw = urllib.request.urlopen(
                urllib.request.Request(url, headers={"User-Agent": "embedded-error-collector"}),
                timeout=60).read()
            try:
                raw = gzip.decompress(raw)
            except Exception:
                pass
            return json.loads(raw)
        except Exception:
            time.sleep(5)
    return {}


def load_offset(path):
    off = {}
    if os.path.exists(path):
        for l in open(path):
            try:
                r = json.loads(l); off[r["key"]] = r["last_id"]
            except Exception:
                continue
    return off


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/raw/gcc_bugzilla.jsonl")
    ap.add_argument("--cache", default="data/raw/.bugzilla_seen.jsonl")
    ap.add_argument("--offset-file", default="data/raw/.bugzilla_offset.jsonl")
    ap.add_argument("--batch", type=int, default=200)   # bugs per API page
    args = ap.parse_args()
    os.makedirs(os.path.dirname(args.out), exist_ok=True)

    seen = set()
    if os.path.exists(args.cache):
        for l in open(args.cache):
            try:
                seen.add(json.loads(l)["id"])
            except Exception:
                continue
    offset = load_offset(args.offset_file)
    print(f"[bz] resuming: {len(seen)} seen, offsets={offset}", flush=True)

    out_f = open(args.out, "a"); cache_f = open(args.cache, "a")
    off_f = open(args.offset_file, "a")
    written = 0

    while True:
        progressed = False
        for prod, base in BASES:
            for comp in COMPONENTS:
                key = f"{prod}/{comp}"
                last_id = offset.get(key, 0)
                # RESOLVED/CLOSED bugs with id > last_id, oldest-first so checkpoint advances
                q = {
                    "product": prod, "component": comp,
                    "resolution": "FIXED",
                    "limit": args.batch,
                    "order": "bug_id",
                    "include_fields": "id,summary,resolution,status,creation_time",
                    "f1": "bug_id", "o1": "greaterthan", "v1": last_id,
                }
                url = f"{base}/bug?" + urllib.parse.urlencode(q, doseq=True)
                d = get(url)
                bugs = d.get("bugs", []) if isinstance(d, dict) else []
                if not bugs:
                    continue
                max_id = last_id
                ids = [b["id"] for b in bugs]
                # fetch comments for these bugs (first comment = report w/ error+testcase)
                for b in bugs:
                    bid = b["id"]
                    max_id = max(max_id, bid)
                    sid = f"bz_{prod}_{bid}"
                    if sid in seen:
                        continue
                    seen.add(sid)
                    summary = strip(b.get("summary"))
                    cd = get(f"{base}/bug/{bid}/comment")
                    clist = (((cd.get("bugs") or {}).get(str(bid)) or {}).get("comments")
                             or []) if isinstance(cd, dict) else []
                    if not clist:
                        cache_f.write(json.dumps({"id": sid}) + "\n"); continue
                    report = strip(clist[0].get("text"))[:6000]
                    if not ERR.search(summary + " " + report[:1200]):
                        cache_f.write(json.dumps({"id": sid}) + "\n"); continue
                    # answer = the resolving discussion (concatenate later expert comments)
                    tail = [strip(c.get("text")) for c in clist[1:8] if len(strip(c.get("text"))) > 40]
                    answer = " \n".join(tail)[:4000]
                    rec = {
                        "id": sid, "source": f"bugzilla/{prod}",
                        "title": summary, "body": report,
                        "tags": [comp, "gcc", "c++"],
                        "answer": answer, "answer_score": 0,
                        "accepted_answer": bool(answer),
                        "error_message": "", "score": 0,
                        "language": "cpp",
                        "url": f"https://gcc.gnu.org/bugzilla/show_bug.cgi?id={bid}",
                    }
                    out_f.write(json.dumps(rec, ensure_ascii=False) + "\n"); out_f.flush()
                    cache_f.write(json.dumps({"id": sid}) + "\n"); cache_f.flush()
                    written += 1
                    time.sleep(0.1)
                if max_id > last_id:
                    offset[key] = max_id
                    off_f.write(json.dumps({"key": key, "last_id": max_id}) + "\n")
                    off_f.flush(); progressed = True
                print(f"[bz] {key}: up to id {max_id}, total written={written}", flush=True)
        if not progressed:
            print(f"[bz] no new bugs across all components; done. written={written}", flush=True)
            break
    out_f.close(); cache_f.close()
    print(f"[OK] bugzilla wrote {written} -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
