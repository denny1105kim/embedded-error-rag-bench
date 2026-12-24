#!/usr/bin/env python3
"""Rule-based selection of embedded error-fix candidates from the collected posts.

    python corpus/filter.py data/raw/*.jsonl --out data/candidates.jsonl

Two gates are applied in order, without any model:

  Domain gate    Is the post about embedded development? Decided by vocabulary
                 (cross toolchains, SoC architectures, vendor SDKs, kernel/BSP,
                 drivers, Yocto, Buildroot, RTOS, Android NDK, embedded graphics).
  Quality gate   Is the post a complete case? It must contain a real diagnostic
                 string and an accepted answer or patch that reads like a fix.
                 Source-level compile errors that an editor already reports are
                 left out, as are conceptual questions.

Input rows (one JSON object per line, written by corpus/collect/*):
    id, source, url, title, body, tags, answer, answer_score, accepted_answer, score

Output rows are the candidates handed to the LLM extraction step
(corpus/extract/), best first by a simple evidence score.
"""
import argparse
import collections
import hashlib
import json
import os
import re

# ── Domain gate ─────────────────────────────────────────────────────────────
# A single ambiguous token is not enough to call a post "embedded": armv7,
# aarch64 and neon also describe phones and Apple Silicon, --host= is a generic
# autotools option, and devtool is an ordinary English word. Three vocabularies:
#
#   STRONG  rarely seen outside embedded work            -> one match passes
#   WEAK    common in embedded work but also outside it  -> needs two
#   NEG     desktop / mobile-app markers                 -> rejects unless a STRONG term is present
#           (a STRONG term still passes: "building STM32CubeIDE on macOS" only has a macOS host)
STRONG = {
 "toolchain": r"arm-none-eabi|arm-linux-gnueabi(hf)?|aarch64-linux-gnu|aarch64-none|riscv\d*-unknown-(elf|linux)|"
              r"riscv64-linux|xtensa-esp\d*|msp430-(elf|gcc)|avr-(gcc|g\+\+|libc)|mips(el)?-linux|"
              r"crosstool-ng|\bnewlib\b|\bnano\.specs|"
              r"linker script|\.ld\b.{0,40}(section|memory|origin)|arm-zephyr-eabi|gnu arm embedded",
 "soc_arch":  r"cortex-[amr]\d+|\bthumb-?2?\b|\bsnapdragon\b|bcm2\d{3}|\bzynq\b|i\.mx\d|imx[68]\w*|am335x|am57x|"
              r"rockchip|rk3\d{3}|allwinner|sun[4-9]i|\bmediatek\b|mt\d{4}|jetson|tegra|\bmcu\b|\bsoc\b|"
              r"\bfpga\b|nios ?ii|microblaze|\bbare[- ]?metal\b|\bfirmware\b|vectors? table|startup\.s\b|"
              r"\bsvc\b.{0,20}handler|hardfault|memfault|busfault",
 "vendor_sdk":r"esp-idf|idf\.py|esp32|esp8266|stm32|cubemx|cubeide|mcuxpresso|nrf ?connect|nrfx|nrf5\d|"
              r"ti-rtos|code composer|ccs\b.{0,15}ti\b|\bvitis\b|\bvivado\b|\bquartus\b|petalinux|\brenesas\b|"
              r"\bharmony\b.{0,20}microchip|\bsegger\b|\bkeil\b|\biar\b.{0,15}(embedded|workbench|ewarm)|"
              r"openocd|j-?link|st-?link|pico-sdk|rp2040|wiringpi|bcm2835\.h|libgpiod",
 "kernel_bsp":r"kernel module|\binsmod\b|\bmodprobe\b|device[- ]tree|\bdts\b|\bdtb\b|\bdtsi\b|\bdtc\b|"
              r"u-?boot|\bkbuild\b|\bKconfig\b|EXPORT_SYMBOL|\bvmlinux\b|\binitramfs\b|defconfig|"
              r"\bbsp\b|zImage|uImage|\bvmlinuz\b|linux-headers-.{0,30}arm|out-of-tree module",
 "driver":    r"platform_driver|platform_device|module_init|module_exit|MODULE_LICENSE|_probe\(|EPROBE_DEFER|"
              r"of_match_table|i2c_(client|driver|adapter)|spi_(device|driver)|usb_(driver|gadget)|"
              r"pci_(driver|register)|request_irq|\bdevm_|\bregmap\b|gpiod?_(get|set|request)|"
              r"clk_(get|prepare|enable)|dma_(alloc|map)|misc_register|cdev_(add|init)|register_chrdev|"
              r"file_operations|\bioremap\b|copy_(to|from)_user|kernel oops|unable to handle kernel|"
              r"WARNING: CPU:|call trace:|kernel panic|\bsysfs\b|\bioctl\b.{0,30}driver",
 "yocto":     r"\byocto\b|\bbitbake\b|openembedded|\bpoky\b|meta-[a-z0-9-]+|do_(compile|configure|install|fetch|patch|package|rootfs)\b|"
              r"\.bb\b|\.bbappend|oe-core|\bsstate\b|\brecipe\b.{0,30}(bitbake|layer)|IMAGE_INSTALL|\bMACHINE\s*=",
 "buildroot": r"\bbuildroot\b|\bopenwrt\b|\bBR2_\w+|\.ipk\b|\bopkg\b|br2-external|\bmenuconfig\b.{0,40}(buildroot|openwrt|kernel|zephyr)",
 "rtos":      r"\bfreertos\b|\bzephyr\b|\bthreadx\b|rt-thread|\bnuttx\b|mbed[- ]os|\bcontiki\b|riot-os|"
              r"\bwest\b (build|flash|update)|prj\.conf|\bCONFIG_\w+=[yn]\b|xTaskCreate|vTaskDelay|"
              r"configASSERT|k_(sleep|thread|sem|mutex)\b|\bxQueue\w+|\bISR\b|interrupt handler",
 "android_ndk":r"android ndk|ndk-build|\bndk\b|\baosp\b|\bsoong\b|android\.bp|Android\.mk|Application\.mk|"
              r"armeabi|arm64-v8a|\bjni\b.{0,40}(\.so|undefined|native)|libc\+\+_shared|android-\d\d\b",
 # Embedded graphics stack.
 "gpu_graphics": r"opengl ?es|\bgles[23]?\b|\begl[A-Z_]|\begl\b|\bmali\b|\bvivante\b|powervr|\badreno\b|"
              r"\bdrm/kms\b|\bdrm\b.{0,20}(kms|modeset|card0)|/dev/dri|/dev/fb\d|\bfbdev\b|framebuffer|"
              r"\bweston\b|\bwayland\b|\beglfs\b|\bgbm\b|\bvideocore\b|\bvc4\b|\bv3d\b|libmali|"
              r"gl(Get)?Error\b|GL_INVALID_(ENUM|VALUE|OPERATION)|glCheckFramebufferStatus",
}
WEAK = {
 "toolchain": r"\bsysroot\b|cross[- ]?compil|--host=|\btoolchain\b|toolchain\.cmake|cmake_toolchain_file|\bld\.bfd\b|\bgold\b linker",
 "soc_arch":  r"\barmv[5-8]\w*|\baarch64\b|\barm64\b|\bneon\b|\bvfp\w*|\bmips\b|\briscv\b|\bxtensa\b|"
              r"\bendian|\balignment (fault|trap)|\bbus error\b",
 "vendor_sdk":r"\bhal_\w+|\bsdk\b.{0,20}(board|chip|mcu)|\bboard\b.{0,20}(config|support)",
 "kernel_bsp":r"\bkernel\b|/lib/modules|\bmodule\b.{0,20}(load|build)|\bKERNELDIR\b",
 "driver":    r"\birq\b|\bgpio\b|\bi2c\b|\bspi\b|\buart\b|\bpwm\b|\bdma\b|\bmmio\b|\bregister map",
 "yocto":     r"\bdevtool\b|\blayer\b.{0,20}(depend|add|priority)|\bimage\b.{0,20}(recipe|rootfs)",
 "buildroot": r"\bmenuconfig\b|\brootfs\b|\bbusybox\b|\buclibc\b|\bmusl\b",
 "rtos":      r"\brtos\b|\btask\b.{0,20}(stack|priority|overflow)|\bsemaphore\b|\bmutex\b.{0,20}(isr|interrupt)|"
              r"\btick\b|\bscheduler\b",
 "android_ndk":r"\bandroid\b|\bjni\b|\bapk\b",
 "gpu_graphics": r"\bopengl\b|\bglew\b|\bglfw\b|\bglut\b|\bvulkan\b|\bshader\b|\bglsl\b|\bgl[A-Z]\w+\(",
}
# Desktop and mobile-app markers. Only consulted when no STRONG term matched.
NEG = re.compile(
    r"\bxcode\b|\bios\b|\biphone\b|\bipad\b|\bmacos\b|\bos ?x\b|\bdarwin\b|apple silicon|\bm[12] (mac|chip)\b|"
    r"objective-c|\bcocoa\b|\.dylib\b|\bswift\b|\bcocoapods\b|\bxcframework\b|"
    r"visual studio|\bmsvc\b|\bvcxproj\b|\.net\b|\bwpf\b|\bc#\b|\bwinforms\b|\bmfc\b|\bdirectx\b|"
    r"\bunity\b|\bunreal\b|\bue[45]\b|\belectron\b|node-gyp|\bnpm\b|\bpython\b.{0,15}(extension|module|setup\.py)|"
    r"\bx86_64-(apple|pc-windows)|\bi386\b.{0,20}(apple|mach-o)|mach-o|\bhomebrew\b|\bbrew install\b|"
    # mingw / msys / cygwin are cross-compilers, but their target is desktop Windows
    r"\bmingw\w*|\bmsys2?\b|\bcygwin\b|\bninja\b.{0,25}windows|windows.{0,25}\bninja\b|"
    r"\bfreerdp\b|\bduckdb\b|\bglfw\b|\bglew\b|\bglut\b",
    re.I)
STRONG_RE = {k: re.compile(v, re.I) for k, v in STRONG.items()}
WEAK_RE   = {k: re.compile(v, re.I) for k, v in WEAK.items()}

def gate_domains(blob):
    """Returns (domains that matched, rejection reason).

    Passes on one STRONG domain, or on two WEAK domains with two distinct tokens.
    With no STRONG term, a desktop marker rejects the post.
    """
    strong = [k for k, rx in STRONG_RE.items() if rx.search(blob)]
    if strong:
        weak_extra = [k for k, rx in WEAK_RE.items() if k not in strong and rx.search(blob)]
        return strong + weak_extra, ""
    if NEG.search(blob):
        return [], "desktop_neg"
    # Weak evidence needs two different domains and two different tokens;
    # the same token repeated (aarch64 three times) counts once.
    weak, toks = [], set()
    for k, rx in WEAK_RE.items():
        ms = [m.group(0).lower() for m in rx.finditer(blob)]
        if ms:
            weak.append(k); toks.update(ms)
    if len(weak) >= 2 and len(toks) >= 2:
        return weak, ""
    return [], "not_domain"

# ── Quality gate ────────────────────────────────────────────────────────────
# Syntax and type errors that an editor already reports from the source file
# alone are out of scope for retrieval-based diagnosis.
COMPILE_ONLY = re.compile(
    r"expected .{0,25}(token|identifier|';'|expression|declaration)|was not declared|"
    r"undeclared (identifier|first use)|no matching (function|constructor|member)|"
    r"redefinition of|conflicting types|invalid conversion|cannot convert|has no member|"
    r"does not name a type|C2\d{3}|syntax error|incomplete type|"
    # further diagnostics an IDE reports on its own
    r"implicit declaration of function|too (many|few) arguments to function|"
    r"passing argument .{0,20}from incompatible|assignment (from|to) incompatible|"
    r"expected .{0,20}before .{0,20}token|stray .{0,10}in program|"
    r"unused (variable|parameter)|control reaches end of non-void", re.I)

# The stage at which the error shows up is inferred from the diagnostic text.
# A post whose stage cannot be inferred carries no usable diagnostic and is dropped.
STAGE_RULES = [
    # Every phrase below was observed in real posts; nothing was added by guesswork.
    ("link",    r"undefined reference|unresolved external|LNK2\d{3}|LNK1\d{3}|cannot find -l|"
                r"ld: cannot find|multiple definition|duplicate symbol|collect2:|ld returned|"
                r"library not found|symbol\(s\) not found|relocation .{0,20}against|"
                # linker scripts and memory regions, very common in embedded builds
                r"will not fit in region|region `?\w+'? overflowed|section .{0,20}(overflow|exceeds)|"
                r"no memory region specified|undefined symbol|__aeabi_|multiply defined"),
    ("runtime", r"segmentation fault|core dumped|segfault|access violation|bus error|"
                r"double free|invalid pointer|memory corruption|free\(\):|malloc\(\):|"
                r"stack smashing|assertion .{0,20}failed|abort\(\)|kernel panic|oops:|"
                # embedded runtime failures
                r"EXCEPTION_ACCESS_VIOLATION|guru meditation|hard ?fault|bus ?fault|mem ?manage fault|"
                r"watchdog (reset|timeout|triggered)|brownout|boot ?loop|reset ?loop|"
                r"stack overflow|heap corrupt|unable to handle kernel|call trace:|WARNING: CPU:|"
                r"hang(s|ing)?\b|freeze(s|ing)?\b|crash(es|ing|ed)?\b|deadlock|"
                r"data abort|prefetch abort|undefined instruction|illegal instruction"),
    ("build",   r"make: \*\*\*|no rule to make target|missing separator|recipe for target|"
                r"cmake error|cmakelists|could not find package|find_package|bitbake|"
                r"do_compile|do_configure|do_install|ERROR: Task|configure: error|"
                # build-tool failures: ninja, west, idf.py, gradle, ...
                r"ninja: build stopped|^FAILED:|error while executing process|failed for task|"
                r"build_error|sanity-?out|west build.{0,20}fail|idf\.py.{0,20}(fail|error)|"
                r"cannot build .{0,30}(application|target|project)|"
                r"make\[\d+\]: \*\*\*|Error \d+$|gradle.{0,20}(fail|error)|"
                r"fatal error: .{0,40}: no such file or directory|"   # header / include path
                r"no such file or directory.{0,25}#include|compilation terminated"),
    ("deploy",  r"cannot open shared object|no such file or directory.*\.so|glibc_|"
                r"version .{0,15}not found|exec format error|illegal instruction|"
                # flashing and debugging
                r"failed to (talk to|connect to|communicate with) (the )?(bootloader|target|device)|"
                r"esptool|dfu-util|openocd.{0,20}(error|fail)|jtag.{0,20}(error|fail)|"
                r"(flash|programming|verify|erase) (failed|error|timeout)|"
                r"target not (halted|responding)|unable to (flash|program|connect)|"
                r"could not (open|find) (jlink|st-link|cmsis-dap|probe)|"
                r"permission denied.{0,20}/dev/tty|device or resource busy"),
]
STAGE_RE = [(s, re.compile(p, re.I)) for s, p in STAGE_RULES]

ERR = re.compile(r"error|undefined reference|fatal|cannot|no such|segmentation|linker|"
                 r"unresolved|multiple definition|ld returned|failed|panic", re.I)
ERRLINE = re.compile(r"([^\n]*(?:error[: ]|undefined reference|fatal error|no such file|"
                     r"segmentation fault|cannot find|ld returned|make: \*\*\*)[^\n]*)", re.I)
DROP_TAGS = {"c#", "java", "python", "php", "javascript", "typescript", ".net", "swift",
             "ruby", "go", "rust", "kotlin", "scala", "asp.net", "wpf", "django", "node.js"}
CONCEPT = re.compile(r"^(what (is|are|does)|difference between|why (can|does|is)|"
                     r"how (to|do|can|does|should)|is it possible|best way)", re.I)
FIX_SIGNALS = [re.compile(p) for p in [
    r"#include", r"\b-[lLIDW]\w", r"\b(gcc|g\+\+|clang|cmake|make|ld|bitbake|west|idf\.py)\b",
    r"```|\n    \w", r"\b(add|install|link|set|export|enable|configure|rebuild|update)\b",
    r"\.(c|cpp|h|hpp|o|a|so|elf|bin|hex|dts|bb|cmake|mk)\b", r"CONFIG_\w+", r"[;{}()]|::|->"]]

def norm(s, n):
    return " ".join((s or "").split())[:n]

def sid(*parts):
    return "emb_" + hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:16]

def infer_stage(text):
    for s, rx in STAGE_RE:
        if rx.search(text):
            return s
    return "unknown"

def extract_err(text):
    m = ERRLINE.search(text or "")
    return norm(m.group(1), 600) if m else ""

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("raw", nargs="+", help="raw JSONL files written by the collectors")
    ap.add_argument("--out", default="data/candidates.jsonl")
    ap.add_argument("--min-answer-len", type=int, default=60)
    ap.add_argument("--min-fix-signals", type=int, default=2)
    args = ap.parse_args()

    seen, rows = set(), []
    drop = collections.Counter()
    dom_cnt, stage_cnt = collections.Counter(), collections.Counter()
    n = 0
    for p in args.raw:
        if not os.path.exists(p):
            print(f"  [skip] missing input: {p}", flush=True)
            continue
        print(f"  [read] {p}", flush=True)
        for line in open(p, encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            n += 1
            key = d.get("url") or d.get("id")
            # Stack Overflow URLs come as /q/123 and /questions/123/slug; key them by question id.
            m = re.search(r"stackoverflow\.com/(?:questions|q)/(\d+)", key or "")
            if m:
                key = "so:" + m.group(1)
            if not key or key in seen:
                drop["dup"] += 1; continue
            seen.add(key)

            tags = [str(t).lower() for t in (d.get("tags") or [])]
            if set(tags) & DROP_TAGS:
                drop["other_lang"] += 1; continue

            title = norm(d.get("title"), 300)
            body = norm(d.get("body"), 4000)
            blob = f"{title} {body} {' '.join(tags)}"
            if not ERR.search(blob[:1500]):
                drop["no_error"] += 1; continue

            doms, why = gate_domains(blob)
            if not doms:
                drop[why] += 1; continue

            raw_err = extract_err(body) or extract_err(title)
            diag_blob = raw_err + " " + blob[:1200]
            if COMPILE_ONLY.search(diag_blob):
                drop["compile_only"] += 1; continue

            answer = norm(d.get("answer") or "", 3500)
            if len(answer) < args.min_answer_len:
                drop["short_answer"] += 1; continue
            fsig = sum(1 for rx in FIX_SIGNALS if rx.search(answer))
            if fsig < args.min_fix_signals:
                drop["weak_fix"] += 1; continue
            if CONCEPT.search(title.strip()):
                drop["conceptual"] += 1; continue

            stage = infer_stage(diag_blob)
            if stage == "unknown":
                drop["stage_unknown"] += 1; continue

            ascore = int(d.get("answer_score", 0) or 0)
            accepted = bool(d.get("accepted_answer"))
            lang = "cpp" if ("c++" in tags or "cpp" in tags) else ("c" if "c" in tags else "cpp")
            q = ascore + (5 if accepted else 0) + 2 * fsig + 0.3 * int(d.get("score", 0) or 0) \
                + 8 * len(doms)
            rows.append({
                "id": sid(d.get("source", "?"), d.get("id", ""), title),
                "source": d.get("source", "?"),
                "domains": doms, "language_hint": lang,
                "build_stage_hint": stage,
                "problem_hint": title,
                "raw_error_hint": raw_err or title,
                "normalized_error_hint": raw_err or title,
                "context": norm(title + "\n" + body, 4000),
                "solution_evidence": answer, "patch_evidence": "",
                "url": d.get("url", ""), "original_id": d.get("id", ""),
                "answer_score": ascore, "accepted": accepted, "fix_signals": fsig,
                "quality_score": round(q, 1),
            })
            for k in doms:
                dom_cnt[k] += 1
            stage_cnt[stage] += 1

    # The same question can arrive from two source files under different URLs;
    # it then gets the same id. Keep the better-scored copy, otherwise the index
    # would spend top-k slots on one case twice.
    rows.sort(key=lambda r: -r["quality_score"])
    seen_id, uniq = set(), []
    for r in rows:
        if r["id"] in seen_id:
            drop["dup_id"] += 1
            continue
        seen_id.add(r["id"]); uniq.append(r)
    rows = uniq
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    print(f"read {n:,} -> kept {len(rows):,}\n")
    print("[dropped, by reason]")
    for k, v in drop.most_common():
        print(f"  {k:16s} {v:8,}")
    print("\n[domains] (a post can match several)")
    for k, v in dom_cnt.most_common():
        print(f"  {k:16s} {v:8,}")
    print("\n[inferred stage]")
    for k, v in stage_cnt.most_common():
        print(f"  {k:16s} {v:8,}  ({v / max(len(rows), 1) * 100:.1f}%)")
    print(f"\n-> {args.out}")


if __name__ == "__main__":
    main()
