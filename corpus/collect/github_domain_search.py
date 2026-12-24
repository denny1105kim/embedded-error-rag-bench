#!/usr/bin/env python3
"""Collect closed GitHub issues by domain keyword instead of by repository.

    python corpus/collect/github_domain_search.py --domains yocto,driver

Covers the domains that the repository crawl leaves thin (Yocto, Buildroot,
drivers, kernel/BSP, RTOS, Android NDK, embedded graphics). It writes the same
row schema to the same raw file as github_embedded_repos.py and shares its
seen-cache (key: owner/repo#number), so the two crawls never duplicate an issue.
The 1,000-result search cap is worked around with one query per year.
"""
import argparse, json, os, sys, time, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from github_embedded_repos import API, ERR, gh, pick_answer, pick_token

# Search queries per domain, aligned with the STRONG vocabulary of corpus/filter.py.
DOMAIN_QUERIES = {
    "yocto": [
        'bitbake error in:title,body is:issue is:closed',
        '"do_compile" failed is:issue is:closed',
        '"do_rootfs" failed OR "do_fetch" failed is:issue is:closed',
        'openembedded recipe error is:issue is:closed',
        'yocto build error is:issue is:closed',
    ],
    "buildroot": [
        'buildroot build error is:issue is:closed',
        'buildroot toolchain error is:issue is:closed',
        '"BR2_" error is:issue is:closed',
    ],
    "gpu_graphics": [
        '"opengl es" error is:issue is:closed',
        'eglCreateContext OR eglGetDisplay error is:issue is:closed',
        'mali gpu error is:issue is:closed',
        'drm framebuffer error is:issue is:closed',
        'glGetError shader compile error is:issue is:closed',
    ],
    "android_ndk": [
        'ndk-build error is:issue is:closed',
        '"android ndk" build error is:issue is:closed',
        'android toolchain cmake error is:issue is:closed',
    ],
    "driver": [
        '"EPROBE_DEFER" is:issue is:closed',
        'driver "probe failed" is:issue is:closed',
        'insmod "unknown symbol" is:issue is:closed',
        '"request_irq" failed is:issue is:closed',
        'kernel module build error is:issue is:closed',
    ],
    "kernel_bsp": [
        '"device tree" error boot is:issue is:closed',
        'dtb overlay error is:issue is:closed',
        '"kernel panic" arm boot is:issue is:closed',
        'u-boot boot fail is:issue is:closed',
    ],
    "rtos": [
        'freertos hardfault is:issue is:closed',
        'freertos "stack overflow" is:issue is:closed',
        'zephyr build error is:issue is:closed',
        '"xTaskCreate" error is:issue is:closed',
        'cortex "hard fault" debug is:issue is:closed',
    ],
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/raw/github_embedded_issues.jsonl")
    ap.add_argument("--cache", default="data/raw/.seen_issues.jsonl")
    ap.add_argument("--per-query", type=int, default=2000)
    ap.add_argument("--domains", default="", help="comma-separated; empty = all")
    args = ap.parse_args()

    token = pick_token()
    if not token:
        print("no working GitHub token: set GITHUB_TOKEN or put it in .env", file=sys.stderr)
        sys.exit(1)

    doms = [d.strip() for d in args.domains.split(",") if d.strip()] or list(DOMAIN_QUERIES)
    seen = set()
    if os.path.exists(args.cache):
        for line in open(args.cache, encoding="utf-8"):
            line = line.strip()
            if line:
                seen.add(line)
    print(f"[search] {len(doms)} domains, {len(seen):,} issues already seen", flush=True)

    out = open(args.out, "a", encoding="utf-8")
    cache = open(args.cache, "a", encoding="utf-8")
    years = [f"{y}-01-01..{y}-12-31" for y in range(2015, 2027)]
    total = 0
    for dom in doms:
        for q0 in DOMAIN_QUERIES[dom]:
            got = 0
            print(f"\n[{dom}] {q0}", flush=True)
            for yr in years:
                if got >= args.per_query:
                    break
                for page in range(1, 11):
                    q = f"{q0} created:{yr}"
                    res = gh(f"{API}/search/issues", token,
                             {"q": q, "per_page": 100, "page": page,
                              "sort": "comments", "order": "desc"})
                    items = (res or {}).get("items") or []
                    if page == 1:
                        print(f"    {yr[:4]}: {(res or {}).get('total_count', 0)} results", flush=True)
                    if not items:
                        break
                    for it in items:
                        # repository_url: .../repos/{owner}/{repo}
                        repo = "/".join((it.get("repository_url") or "").split("/")[-2:])
                        key = f"{repo}#{it['number']}"
                        if key in seen:
                            continue
                        title = (it.get("title") or "").strip()
                        body = (it.get("body") or "").strip()
                        seen.add(key); cache.write(key + "\n")
                        if not ERR.search(title + " " + body[:1500]):
                            continue
                        if (it.get("comments") or 0) == 0:
                            continue
                        cs = gh(f"{API}/repos/{repo}/issues/{it['number']}/comments",
                                token, {"per_page": 100})
                        answer, score = pick_answer(cs)
                        if not answer:
                            continue
                        out.write(json.dumps({
                            "id": f"ghemb_{repo.replace('/', '_')}_{it['number']}",
                            "source": "github_issues",
                            "title": title, "body": body[:8000],
                            "answer": answer[:6000], "answer_score": score,
                            "accepted_answer": True,
                            "error_message": "", "language": "cpp",
                            "tags": ["c++", "c", "embedded", dom],
                            "score": (it.get("reactions") or {}).get("total_count", 0),
                            "url": it.get("html_url", ""), "repo": repo,
                        }, ensure_ascii=False) + "\n")
                        got += 1; total += 1
                        if got % 25 == 0:
                            out.flush(); cache.flush()
                            print(f"    {dom}: {got} kept ({total:,} in total)", flush=True)
                        if got >= args.per_query:
                            break
                    out.flush(); cache.flush()
                    time.sleep(2.5)
                    if got >= args.per_query:
                        break
            print(f"[{dom}] query done, {got} kept", flush=True)
    out.close(); cache.close()
    print(f"\n[search] {total:,} issues -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
