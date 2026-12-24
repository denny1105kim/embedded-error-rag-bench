#!/usr/bin/env python3
"""Direct-repo GitHub issue crawler (CORE API, 5000 req/h — NOT the 30/min Search API).

The signature-search collector is throttled to 10-30 search req/min, so it barely
moves. This one instead ENUMERATES closed issues from a curated list of large,
active C/C++ projects via GET /repos/{owner}/{repo}/issues (core rate limit,
5000/h), then filters locally for build/compile/link error signatures. Same raw
schema as github_issue_search.py. Resumable per-repo via a 'since' checkpoint
plus a global seen cache.

Out: data/raw/github_repo_issues_cpp.jsonl
"""
import argparse, json, os, re, sys, time

# reuse the battle-tested token loader + rate-limit-aware GET + answer picker
sys.path.insert(0, os.path.dirname(__file__))
from github_issue_search import (  # noqa: E402
    API, load_token, gh_get, pick_answer, FIX_HINT,
)

# Curated large/active C/C++ repos whose issue trackers are full of real
# build/compile/link failures (toolchains, build systems, pkg mgrs, engines,
# heavy libs, embedded). Enumerating these via the core API is ~10-100x the
# throughput of signature search.
REPOS = [
    # build systems / package managers / toolchains
    "microsoft/vcpkg", "conan-io/conan", "Kitware/CMake", "ninja-build/ninja",
    "mesonbuild/meson", "bazelbuild/bazel", "msys2/MINGW-packages", "msys2/MSYS2-packages",
    "llvm/llvm-project", "ericniebler/range-v3", "emscripten-core/emscripten",
    # ML / heavy C++ builds (notorious for build errors)
    "pytorch/pytorch", "tensorflow/tensorflow", "opencv/opencv", "onnx/onnx",
    "microsoft/onnxruntime", "ggml-org/llama.cpp", "ggerganov/whisper.cpp",
    "google/mediapipe", "dmlc/xgboost", "apache/arrow",
    # game engines / graphics
    "godotengine/godot", "o3de/o3de", "OGRECave/ogre", "bkaradzic/bgfx",
    "libsdl-org/SDL", "raysan5/raylib", "ocornut/imgui", "cocos2d/cocos2d-x",
    # networking / infra / databases
    "grpc/grpc", "protocolbuffers/protobuf", "envoyproxy/envoy", "ClickHouse/ClickHouse",
    "redis/redis", "facebook/rocksdb", "google/leveldb", "apache/thrift",
    # popular header/utility libs
    "nlohmann/json", "fmtlib/fmt", "gabime/spdlog", "google/googletest",
    "abseil/abseil-cpp", "catchorg/Catch2", "boostorg/boost", "microsoft/GSL",
    "jbeder/yaml-cpp", "USCiLab/cereal", "Tencent/rapidjson",
    # apps / desktop
    "electron/electron", "nodejs/node", "microsoft/terminal", "obsproject/obs-studio",
    "qbittorrent/qBittorrent", "notepad-plus-plus/notepad-plus-plus", "mpv-player/mpv",
    "FFmpeg/FFmpeg", "curl/curl", "openssl/openssl",
    # embedded / cross-compile (build errors galore)
    "espressif/esp-idf", "zephyrproject-rtos/zephyr", "platformio/platformio-core",
    "arduino/arduino-cli", "micropython/micropython", "raspberrypi/pico-sdk",
    "STMicroelectronics/STM32CubeF4", "wolfSSL/wolfssl",
]

ERR = re.compile(
    r"error:|error [A-Z]?\d|undefined reference|undefined symbol|fatal error|"
    r"cannot open|no such file|unresolved external|multiple definition|"
    r"no matching function|was not declared|does not name a type|"
    r"expected .* before|conflicting declaration|redefinition of|ld returned|"
    r"linker command failed|LNK\d|C\d{4}\b|undeclared identifier|"
    r"incomplete type|no member named|use of undeclared|implicit declaration",
    re.I)


def strip_md(t):
    return re.sub(r"\s+", " ", t or "").strip()


def load_since(path):
    d = {}
    if os.path.exists(path):
        for l in open(path):
            try:
                r = json.loads(l)
                d[r["repo"]] = r["since"]
            except Exception:
                continue
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/raw/github_repo_issues_cpp.jsonl")
    ap.add_argument("--cache", default="data/raw/.gh_repo_seen.jsonl")
    ap.add_argument("--since-file", default="data/raw/.gh_repo_since.jsonl")
    ap.add_argument("--max-pages", type=int, default=40)   # 100/page => up to 4000 issues/repo/pass
    ap.add_argument("--require-answer", action="store_true")
    args = ap.parse_args()
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    token = load_token()
    if not token:
        print("[fatal] no GITHUB_TOKEN in .env", flush=True); sys.exit(1)

    seen = set()
    if os.path.exists(args.cache):
        for l in open(args.cache):
            try:
                seen.add(json.loads(l)["id"])
            except Exception:
                continue
    since = load_since(args.since_file)
    print(f"[ghrepo] resuming: {len(seen)} seen, {len(since)} repo checkpoints", flush=True)

    out_f = open(args.out, "a")
    cache_f = open(args.cache, "a")
    since_f = open(args.since_file, "a")
    written = 0

    while True:  # keep sweeping repos; newest-updated issues surface each pass
        for full in REPOS:
            owner, repo = full.split("/")
            newest_seen = since.get(full)
            page_max = None  # newest updated ts this pass, to advance checkpoint
            for page in range(1, args.max_pages + 1):
                params = {"state": "closed", "per_page": 100, "page": page,
                          "sort": "updated", "direction": "desc"}
                data, hdr = gh_get(f"{API}/repos/{owner}/{repo}/issues",
                                   token, params=params)
                if not data:
                    break
                items = data if isinstance(data, list) else []
                if not items:
                    break
                stop = False
                for it in items:
                    if "pull_request" in it:  # skip PRs, we want issues
                        continue
                    updated = it.get("updated_at", "")
                    if page_max is None:
                        page_max = updated
                    # incremental: once we reach issues we've already passed, stop this repo
                    if newest_seen and updated <= newest_seen:
                        stop = True
                        break
                    num = it.get("number")
                    sid = f"ghr_{owner}_{repo}_{num}"
                    if sid in seen:
                        continue
                    seen.add(sid)
                    title = strip_md(it.get("title"))
                    body = strip_md(it.get("body"))[:6000]
                    blob = title + " " + body
                    if not ERR.search(blob):
                        cache_f.write(json.dumps({"id": sid}) + "\n")
                        continue
                    ans, ascore = pick_answer(owner, repo, num, token)
                    if args.require_answer and not ans:
                        cache_f.write(json.dumps({"id": sid}) + "\n")
                        continue
                    rec = {
                        "id": sid, "source": f"gh_repo/{full}",
                        "title": title, "body": body,
                        "tags": [l["name"] for l in it.get("labels", [])] + ["c++"],
                        "answer": strip_md(ans)[:4000] if ans else "",
                        "answer_score": int(ascore or 0), "accepted_answer": bool(ans),
                        "error_message": "",
                        "score": int(it.get("reactions", {}).get("total_count", 0) or 0),
                        "language": "cpp", "url": it.get("html_url", ""),
                    }
                    out_f.write(json.dumps(rec, ensure_ascii=False) + "\n"); out_f.flush()
                    cache_f.write(json.dumps({"id": sid}) + "\n"); cache_f.flush()
                    written += 1
                if stop:
                    break
            # advance this repo's checkpoint to the newest issue seen this pass
            if page_max:
                since[full] = page_max
                since_f.write(json.dumps({"repo": full, "since": page_max}) + "\n")
                since_f.flush()
            print(f"[ghrepo] {full}: total written={written}", flush=True)
        # a full sweep done; loop again to pick up newly-closed issues (incremental)
        print(f"[ghrepo] full sweep done, written={written}; sleeping 1800s then re-sweep", flush=True)
        time.sleep(1800)


if __name__ == "__main__":
    main()
