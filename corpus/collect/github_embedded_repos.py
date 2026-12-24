#!/usr/bin/env python3
"""
Collect closed issues from embedded, kernel/BSP, RTOS and bootloader repositories on GitHub.

    python corpus/collect/github_embedded_repos.py --out data/raw/github_embedded_issues.jsonl

Unit of collection: a closed issue that mentions an error, plus its comments.
The comment most likely to hold the resolution becomes the `answer`: comments
that contain fix signals (flags, commands, config lines, code) come first,
reactions break ties.

Resumable: issues already listed in the cache file are skipped.
Needs a GitHub token (GITHUB_TOKEN in the environment or in .env).
"""
import argparse, json, os, re, sys, time, urllib.request, urllib.error

API = "https://api.github.com"
REPOS = [
    # RTOS / firmware
    "zephyrproject-rtos/zephyr", "espressif/esp-idf", "apache/nuttx",
    "RIOT-OS/RIOT", "rt-thread/rt-thread", "ARMmbed/mbed-os",
    "micropython/micropython", "espressif/arduino-esp32",
    # kernel / BSP / bootloader
    "openwrt/openwrt", "raspberrypi/linux", "armbian/build",
    "beagleboard/linux", "raspberrypi/pico-sdk",
    # Yocto / build systems
    "openembedded/meta-openembedded", "yoctoproject/meta-raspberrypi",
    # toolchains / platforms
    "platformio/platform-espressif32", "riscv-collab/riscv-gnu-toolchain",
    "zephyrproject-rtos/hal_espressif", "STMicroelectronics/STM32CubeF4",

    # RTOS / kernels
    "FreeRTOS/FreeRTOS", "FreeRTOS/FreeRTOS-Kernel", "ChibiOS/ChibiOS",
    "contiki-ng/contiki-ng", "eclipse-threadx/threadx", "eclipse-threadx/netxduo",
    "zephyrproject-rtos/west", "zephyrproject-rtos/sdk-ng",
    "apache/mynewt-core", "littlefs-project/littlefs", "lvgl/lvgl",
    # vendor SDKs
    "nrfconnect/sdk-nrf", "nrfconnect/sdk-zephyr", "NordicSemiconductor/nrfx",
    "STMicroelectronics/STM32CubeF1", "STMicroelectronics/STM32CubeF7",
    "STMicroelectronics/STM32CubeH7", "STMicroelectronics/STM32CubeL4",
    "STMicroelectronics/stm32ai-modelzoo", "nxp-mcuxpresso/mcux-sdk",
    "Infineon/psoc6hal", "espressif/esp32-camera", "espressif/esp-adf",
    "espressif/esp-matter", "espressif/esptool", "espressif/esp-mqtt",
    "raspberrypi/picotool", "raspberrypi/pico-examples",
    "adafruit/circuitpython", "adafruit/Adafruit_nRF52_Arduino",
    "arduino/ArduinoCore-avr", "arduino/ArduinoCore-samd", "arduino/arduino-cli",
    "earlephilhower/arduino-pico", "stm32duino/Arduino_Core_STM32",
    "sifive/freedom-e-sdk", "SEGGERMicro/RTT",
    # Yocto / OpenEmbedded layers
    "openembedded/openembedded-core", "openembedded/bitbake",
    "yoctoproject/poky", "yoctoproject/meta-yocto",
    "Freescale/meta-freescale", "TexasInstruments/meta-ti",
    "intel/meta-intel", "rockchip-linux/meta-rockchip",
    "agherzan/meta-raspberrypi", "riscv/meta-riscv",
    # Buildroot / OpenWrt
    "buildroot/buildroot", "openwrt/packages", "openwrt/luci",
    # kernels / BSPs / boards
    "torvalds/linux", "radxa/kernel", "orangepi-xunlong/orangepi-build",
    "hardkernel/linux", "friendlyarm/linux", "rockchip-linux/kernel",
    "u-boot/u-boot", "ARM-software/arm-trusted-firmware",
    "raspberrypi/firmware", "raspberrypi/userland",
    # drivers / graphics / embedded GPU
    "raspberrypi/rpi-eeprom",
    "anholt/mesa", "mesa3d/mesa", "KhronosGroup/OpenGL-Registry",
    "libsdl-org/SDL", "google/skia",
    # toolchains / debug probes
    "openocd-org/openocd", "probe-rs/probe-rs", "pyocd/pyOCD",
    "raspberrypi/openocd", "ARM-software/CMSIS_5", "ARM-software/CMSIS-DSP",
    "crosstool-ng/crosstool-ng", "riscv-software-src/riscv-tools",
    "espressif/crosstool-NG", "llvm/llvm-project",
    # platforms / build
    "platformio/platformio-core", "platformio/platform-ststm32",
    "platformio/platform-atmelavr", "platformio/platform-nordicnrf52",
    "zephyrproject-rtos/zephyr-testing", "Mbed-TLS/mbedtls",
    "eclipse/paho.mqtt.embedded-c", "ARMmbed/mbed-cli",
]
ERR = re.compile(r"error|fail|undefined reference|cannot find|no such file|fatal|"
                 r"segmentation|panic|not compil|won't build|does not build|unresolved", re.I)
BOT = re.compile(r"\[bot\]|github-actions|stale|codecov|dependabot", re.I)


def gh(url, token, params=None, retries=5):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    for a in range(retries):
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "User-Agent": "embedded-error-collector"})
        try:
            with urllib.request.urlopen(req, timeout=45) as r:
                rem = r.headers.get("X-RateLimit-Remaining")
                # The Search API allows 30 requests a minute, so only wait
                # when the budget is actually about to run out.
                if rem is not None and int(rem) <= 2:
                    reset = int(r.headers.get("X-RateLimit-Reset", time.time() + 60))
                    w = max(5, reset - int(time.time()) + 5)
                    print(f"    [rate] {rem} left, waiting {w}s", flush=True)
                    time.sleep(w)
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                w = min(300, 30 * (a + 1))
                print(f"    [{e.code}] waiting {w}s", flush=True); time.sleep(w); continue
            if e.code == 404:
                return None
            # Print the error body: a silent retry hides errors such as 422.
            try:
                detail = e.read().decode("utf-8", "replace")[:300]
            except Exception:
                detail = ""
            print(f"    [HTTP {e.code}] {detail}", flush=True)
            time.sleep(5 * (a + 1))
        except Exception as e:
            # Never swallow this: after the retries it would look like "0 results".
            print(f"    [err] {type(e).__name__}: {e}", flush=True)
            time.sleep(5 * (a + 1))
    return None


# Signals that a comment contains an actual fix. Same idea as FIX_SIGNALS in
# corpus/filter.py, applied early so that a popular "thanks, fixed in #1234"
# comment is not picked over the comment that holds the resolution.
FIXSIG = [re.compile(p, re.I) for p in [
    r"#include", r"(?<![\w-])-[lLIDWf]\w", r"\b(gcc|g\+\+|clang|cmake|make|ld|bitbake|west|"
    r"idf\.py|menuconfig|devtool|dtc|insmod|modprobe)\b", r"```", r"\n\s{4}\S",
    r"\b(add|install|link|set|export|enable|disable|configure|rebuild|update|apply|revert)\b",
    r"\.(c|cpp|h|hpp|o|a|so|elf|bin|hex|dts|dtsi|bb|bbappend|cmake|mk|conf)\b",
    r"CONFIG_\w+", r"[;{}()]|::|->"]]


def pick_answer(comments):
    """Pick the comment that holds the resolution.

    Ranking by reactions alone favours "thanks!" replies over the real fix at
    the end of a thread, so fix signals rank first and reactions second.
    """
    best, best_key, best_score = "", (-1, -1), 0
    for c in comments or []:
        body = (c.get("body") or "").strip()
        user = (c.get("user") or {}).get("login", "")
        if len(body) < 60 or BOT.search(user):
            continue
        fix = sum(1 for rx in FIXSIG if rx.search(body))
        r = c.get("reactions") or {}
        react = (r.get("+1", 0) * 3 + r.get("heart", 0) * 2 + r.get("hooray", 0) * 2
                 + min(len(body) // 200, 3))
        key = (fix, react)
        if key > best_key:
            best, best_key, best_score = body, key, react
    return best, best_score


def pick_token():
    """Pick a token that actually works.

    A revoked token left in the shell environment would otherwise shadow a
    valid one in .env, and every search would fail with 401 hidden behind the
    retry ladder. Candidates are collected and verified against /user. The
    token value is never printed.
    """
    pat = re.compile(r"(gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})")
    cands = []
    env = os.environ.get("GITHUB_TOKEN")
    if env:
        cands.append(("GITHUB_TOKEN from the environment", env.strip()))
    for envf in (".env",):
        if not os.path.exists(envf):
            continue
        for line in open(envf, encoding="utf-8", errors="replace"):
            m = pat.search(line)
            if m:
                cands.append((envf, m.group(1)))
                break
    for label, tok in cands:
        try:
            req = urllib.request.Request(f"{API}/user", headers={
                "Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json",
                "User-Agent": "embedded-error-collector"})
            with urllib.request.urlopen(req, timeout=20) as r:
                r.read()
            print(f"[token] using {label}", flush=True)
            return tok
        except Exception as e:
            code = getattr(e, "code", type(e).__name__)
            print(f"[token] {label} rejected ({code}), trying the next one", flush=True)
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/raw/github_embedded_issues.jsonl")
    ap.add_argument("--cache", default="data/raw/.seen_issues.jsonl")
    ap.add_argument("--per-repo", type=int, default=1200)
    ap.add_argument("--repos", default="")
    args = ap.parse_args()

    token = pick_token()
    if not token:
        print("no working GitHub token: set GITHUB_TOKEN or put it in .env", file=sys.stderr)
        sys.exit(1)

    repos = [r.strip() for r in args.repos.split(",") if r.strip()] or REPOS
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    seen = set()
    if os.path.exists(args.cache):
        for line in open(args.cache, encoding="utf-8"):
            line = line.strip()
            if line:
                seen.add(line)
    print(f"[collect] {len(repos)} repositories, {len(seen):,} issues already seen", flush=True)

    out = open(args.out, "a", encoding="utf-8")
    cache = open(args.cache, "a", encoding="utf-8")
    total = 0
    # The /issues endpoint mixes in pull requests, and with sort=comments they
    # come first, so issues are selected server-side with is:issue in the
    # Search API. A search returns at most 1,000 results, hence one query per year.
    years = [f"{y}-01-01..{y}-12-31" for y in range(2015, 2027)]
    for repo in repos:
        got = 0
        print(f"\n[{repo}] start", flush=True)
        for yr in years:
            if got >= args.per_repo:
                break
            for page in range(1, 11):          # 100 x 10 = 1,000, the search cap
                q = f"repo:{repo} is:issue is:closed error created:{yr}"
                res = gh(f"{API}/search/issues", token,
                         {"q": q, "per_page": 100, "page": page,
                          "sort": "comments", "order": "desc"})
                items = (res or {}).get("items") or []
                if page == 1:
                    print(f"    {yr[:4]}: {(res or {}).get('total_count', 0)} results", flush=True)
                if not items:
                    break
                for it in items:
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
                        "id": f"ghemb_{repo.replace('/','_')}_{it['number']}",
                        "source": "github_issues",
                        "title": title, "body": body[:8000],
                        "answer": answer[:6000], "answer_score": score,
                        "accepted_answer": True,
                        "error_message": "", "language": "cpp",
                        "tags": ["c++", "c", "embedded", repo.split("/")[0].lower()],
                        "score": (it.get("reactions") or {}).get("total_count", 0),
                        "url": it.get("html_url", ""), "repo": repo,
                    }, ensure_ascii=False) + "\n")
                    got += 1; total += 1
                    if got % 25 == 0:
                        out.flush(); cache.flush()
                        print(f"    {repo}: {got} kept ({total:,} in total)", flush=True)
                    if got >= args.per_repo:
                        break
                out.flush(); cache.flush()
                time.sleep(2.5)                # Search API: 30 requests a minute
                if got >= args.per_repo:
                    break
        out.flush(); cache.flush()
        print(f"[{repo}] done, {got} kept", flush=True)
    out.close(); cache.close()
    print(f"\n[collect] {total:,} issues -> {args.out}", flush=True)


if __name__ == "__main__":
    import urllib.parse
    main()
