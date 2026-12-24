#!/usr/bin/env python3
"""Collect C/C++ build/compile/link error incidents from GitHub CLOSED issues.

For each error-signature query, page through the Search API for closed issues,
then for each issue pick the "answer" = the comment with the most +1 reactions
(fallback: longest fix-signal-bearing comment). Verify the repo is C/C++.
Emits the raw schema that corpus/filter.py reads
(title/body/answer/tags/answer_score/accepted_answer/error_message/url).

Auth: reads GITHUB_TOKEN from .env (a token without any scope is enough). Without a token
the GitHub API caps at 60 core / 10 search per hour -> effectively unusable at scale.

Resumable: every emitted issue id is cached; rerun skips seen ids. Rate-limit aware
(sleeps until reset on 403/primary-limit). Checkpoints every record to --out (append).

Usage:
  python corpus/collect/github_issue_search.py \
    --out data/raw/github_issues_cpp.jsonl \
    --cache data/raw/.gh_seen.jsonl --max-per-query 1000
"""
import argparse, json, os, re, sys, time, urllib.parse, urllib.request

API = "https://api.github.com"

# compile/link/build error signatures to search for (quoted phrases = higher precision)
QUERIES = [
    '"undefined reference to"', '"fatal error:" "no such file"', '"error: expected"',
    '"was not declared in this scope"', '"undefined symbol"', '"multiple definition of"',
    '"no matching function for call"', '"incomplete type"', '"undeclared identifier"',
    '"ld returned 1 exit status"', '"error LNK"', '"cannot convert"',
    '"redefinition of"', '"has no member named"', '"expected unqualified-id"',
    '"conflicting declaration"', '"template argument deduction"', '"error: invalid use of"',
    '"relocation truncated"', '"recipe for target" "failed"', '"CMake Error"',
    # --- expansion set ---
    '"implicit declaration of function"', '"error: no member named"',
    '"use of undeclared identifier"', '"undefined reference to vtable"',
    '"error: field has incomplete type"', '"error: use of deleted function"',
    '"error: invalid conversion"', '"error: too few arguments"',
    '"error: too many arguments"', '"symbol(s) not found for architecture"',
    '"collect2: error: ld returned"', '"error: expected primary-expression"',
    '"error: cannot find -l"', '"error: static assertion failed"',
    '"error: no viable"', '"error: expected initializer"',
    '"error: passing" "as this argument"', '"error: request for member"',
    '"error: cannot bind"', '"error: redeclaration of"',
    '"error: within this context"', '"error: expected declaration"',
    '"error: two or more data types"', '"error: control reaches end of non-void"',
    '"error: cannot allocate an object of abstract type"', '"error: no match for operator"',
    # --- MSVC linker (LNK) ---
    '"error LNK2019"', '"error LNK2001"', '"error LNK1120"', '"error LNK2005"',
    '"error LNK1169"', '"fatal error LNK1104"', '"error LNK1181"', '"error LNK1136"',
    # --- MSVC compiler (Cxxxx) ---
    '"error C2065"', '"error C2039"', '"error C2143"', '"error C2664"', '"error C2059"',
    '"error C2440"', '"error C3861"', '"error C2027"', '"error C2504"', '"error C2678"',
    '"error C2011"', '"error C4430"', '"error C2601"', '"error C2668"', '"error C2955"',
    '"error C2079"', '"error C2371"', '"error C2280"', '"error C2352"', '"error C1083"',
    # --- more GCC/clang compile ---
    '"does not name a type"', '"ISO C++ forbids"', '"error: invalid operands"',
    '"error: lvalue required"', '"error: storage size of"', '"error: expected class-name"',
    '"error: expected type-specifier"', '"error: extra qualification"', '"error: no type named"',
    '"error: cannot initialize a variable"', '"error: excess elements in"',
    '"error: no matching constructor"', '"call to deleted constructor"',
    '"error: called object type"', '"error: base operand of"', '"error: no viable conversion"',
    '"error: wrong number of template arguments"', '"error: expected nested-name-specifier"',
    '"error: reference to overloaded function"', '"dereferencing pointer to incomplete type"',
    '"error: non-static data member"', '"error: invalid cast"', '"error: array subscript"',
    '"error: expected member name or"', '"error: variable has incomplete type"',
    # --- GNU ld / linker ---
    '"DSO missing from command line"', '"ld: library not found for"', '"ld: framework not found"',
    '"undefined reference to `main"', '"undefined reference to typeinfo"',
    '"undefined reference to vtable for"', '"skipping incompatible"', '"cannot find crt1"',
    '"error adding symbols"', '"undefined reference to `__"',
    # --- build systems / toolchain ---
    '"No CMAKE_CXX_COMPILER could be found"', '"No rule to make target"', '"ninja: error"',
    '"clang: error: linker command failed"', '"CMake Error at"', '"target_link_libraries"',
    '"arm-none-eabi"', '"error: static_assert failed"',
]

# time-slice windows to bypass the Search API 1000-result-per-query cap:
# the same signature is queried per year, exposing far more than 1000 total hits.
WINDOWS = [f"created:{y}-01-01..{y}-12-31" for y in range(2011, 2027)]
CPP_LANGS = {"C", "C++", "C/C++", "Cuda", "C#"}  # C# excluded below; kept for lang-map clarity
CPP_OK = {"C", "C++", "Cuda"}
FIX_HINT = re.compile(r"#include|\b-[lLI]\w|\b(g\+\+|gcc|clang|cmake|make|ld)\b|```|::|->|target_link_libraries|find_package|extern|-std=|-pthread", re.I)


def load_token():
    p = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
    if os.path.exists(p):
        for l in open(p):
            l = l.strip()
            if l.startswith("GITHUB_TOKEN=") or l.startswith("GH_TOKEN="):
                return l.split("=", 1)[1].strip()
    return os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""


def gh_get(url, token, params=None, accept="application/vnd.github+json"):
    """Robust GET. Waits out primary AND secondary rate limits and retries
    indefinitely on them (rate-limit waits do NOT consume the transient-error
    budget). Only genuine transient 5xx/network errors are bounded."""
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    headers = {"Accept": accept, "User-Agent": "embedded-error-collector",
               "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    transient = 0
    while True:
        req = urllib.request.Request(url, headers=headers)
        try:
            r = urllib.request.urlopen(req, timeout=60)
            hdr = dict(r.headers)
            _pace(hdr)  # proactively sleep if we're about to run dry
            return json.loads(r.read()), hdr
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                retry_after = e.headers.get("Retry-After")
                reset = e.headers.get("X-RateLimit-Reset")
                remaining = e.headers.get("X-RateLimit-Remaining")
                if retry_after:  # secondary/abuse limit
                    wait = min(max(int(retry_after) + 2, 5), 3700)
                    print(f"[rl] secondary limit; sleeping {wait}s", flush=True)
                    time.sleep(wait); continue
                if remaining == "0" and reset:  # primary limit
                    wait = min(max(int(reset) - int(time.time()) + 3, 5), 3700)
                    print(f"[rl] primary limit; sleeping {wait}s until reset", flush=True)
                    time.sleep(wait); continue
                # unclear 403 -> back off and keep trying (don't give up)
                time.sleep(30); continue
            if e.code == 422:  # query exhausted / page>1000 cap
                return None, {}
            if e.code in (500, 502, 503, 504):
                transient += 1
                if transient > 8:
                    print(f"[err] persistent {e.code}, skipping {url[:100]}", flush=True)
                    return None, {}
                time.sleep(min(10 * transient, 120)); continue
            print(f"[err] {e.code} {url[:120]}", flush=True)
            return None, {}
        except Exception as ex:
            transient += 1
            if transient > 8:
                print(f"[err] persistent net error ({ex}), skipping", flush=True)
                return None, {}
            time.sleep(min(8 * transient, 120))


def _pace(hdr):
    """If the current resource is almost exhausted, sleep until its reset so we
    never trip the hard limit mid-batch."""
    try:
        remaining = int(hdr.get("X-RateLimit-Remaining", "99"))
        reset = int(hdr.get("X-RateLimit-Reset", "0"))
    except (TypeError, ValueError):
        return
    if remaining <= 1 and reset:
        wait = min(max(reset - int(time.time()) + 2, 1), 3700)
        print(f"[rl] proactive: {remaining} left, sleeping {wait}s", flush=True)
        time.sleep(wait)


def repo_is_cpp(full_name, token, cache):
    if full_name in cache:
        return cache[full_name]
    data, _ = gh_get(f"{API}/repos/{full_name}/languages", token)
    ok = False
    if isinstance(data, dict) and data:
        top = max(data, key=data.get)
        ok = top in CPP_OK
    cache[full_name] = ok
    return ok


def pick_answer(owner, repo, number, token):
    """Best resolving comment = most +1 reactions; fallback longest with fix signals."""
    data, _ = gh_get(f"{API}/repos/{owner}/{repo}/issues/{number}/comments",
                     token, params={"per_page": 100},
                     accept="application/vnd.github.squirrel-girl-preview+json")
    if not isinstance(data, list) or not data:
        return "", 0
    best = None; best_up = -1
    for c in data:
        body = c.get("body") or ""
        if len(body) < 60:
            continue
        up = (c.get("reactions") or {}).get("+1", 0)
        has_fix = 1 if FIX_HINT.search(body) else 0
        rank = up * 10 + has_fix * 2 + min(len(body), 2000) / 2000
        if rank > best_up:
            best_up = rank; best = (body, up)
    return best if best else ("", 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/raw/github_issues_cpp.jsonl")
    ap.add_argument("--cache", default="data/raw/.gh_seen.jsonl")
    ap.add_argument("--max-per-query", type=int, default=1000)  # GitHub search caps at 1000
    ap.add_argument("--require-answer", action="store_true", help="skip issues with no usable comment")
    ap.add_argument("--limit", type=int, default=0, help="stop after N new records (0=all)")
    args = ap.parse_args()
    os.makedirs(os.path.dirname(args.out), exist_ok=True)

    token = load_token()
    if not token:
        print("[FATAL] no GITHUB_TOKEN in .env: add GITHUB_TOKEN=ghp_... (no scope needed) and rerun.", flush=True)
        sys.exit(2)

    seen = set()
    if os.path.exists(args.cache):
        for l in open(args.cache):
            try:
                seen.add(json.loads(l)["id"])
            except Exception:
                continue
    print(f"[gh] resuming: {len(seen)} seen issues", flush=True)

    repo_cache = {}
    out_f = open(args.out, "a"); cache_f = open(args.cache, "a")
    written = 0
    combos = [(query, win) for query in QUERIES for win in WINDOWS]
    print(f"[gh] {len(QUERIES)} signatures x {len(WINDOWS)} year-windows = {len(combos)} search combos", flush=True)
    for ci, (query, win) in enumerate(combos):
        q = f'{query} is:issue is:closed {win}'.strip()
        page = 1
        while page <= (args.max_per_query // 100) + 1:
            data, hdr = gh_get(f"{API}/search/issues", token,
                               params={"q": q, "per_page": 100, "page": page,
                                       "sort": "reactions", "order": "desc"})
            if not data or "items" not in data:
                break
            items = data["items"]
            if not items:
                break
            for it in items:
                iid = f"gh_{it['id']}"
                if iid in seen:
                    continue
                seen.add(iid)
                repo_url = it.get("repository_url", "")
                full = "/".join(repo_url.split("/")[-2:]) if repo_url else ""
                if not full or not repo_is_cpp(full, token, repo_cache):
                    cache_f.write(json.dumps({"id": iid}) + "\n")
                    continue
                owner, repo = full.split("/")
                ans, up = pick_answer(owner, repo, it["number"], token)
                if args.require_answer and not ans:
                    cache_f.write(json.dumps({"id": iid}) + "\n"); continue
                body = re.sub(r"\s+", " ", (it.get("body") or ""))[:4000]
                rec = {
                    "id": iid, "source": "github_issues",
                    "title": (it.get("title") or "").strip(),
                    "body": body, "tags": ["c++", "github", "compiler-errors"],
                    "answer": ans[:3500], "answer_score": int(up),
                    "accepted_answer": bool(ans),
                    "error_message": "", "score": int((it.get("reactions") or {}).get("total_count", 0)),
                    "language": "cpp", "url": it.get("html_url", ""),
                }
                out_f.write(json.dumps(rec, ensure_ascii=False) + "\n"); out_f.flush()
                cache_f.write(json.dumps({"id": iid}) + "\n"); cache_f.flush()
                written += 1
                if written % 50 == 0:
                    print(f"[gh] written={written}  (query={query[:30]})", flush=True)
                if args.limit and written >= args.limit:
                    print(f"[gh] hit limit {args.limit}", flush=True)
                    out_f.close(); cache_f.close(); return
            page += 1
        if ci % 20 == 0:
            print(f"[gh] combo {ci+1}/{len(combos)}: {query[:26]} {win[-9:]}  total written={written}", flush=True)
    out_f.close(); cache_f.close()
    print(f"[OK] wrote {written} -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
