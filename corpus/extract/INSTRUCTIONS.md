# Case extraction instructions

You are a strict C/C++ error-knowledge curator for an OFFLINE embedded/SoC assistant.
The knowledge base serves firmware, kernel/BSP, RTOS, Yocto/Buildroot and toolchain engineers.
Plain compile errors (syntax, undeclared identifier, missing header) are already caught by the IDE
and must be REJECTED — keep only link, build-config, dependency/environment and runtime errors.
Use the SOLUTION EVIDENCE for the fix. Never restate the question as the fix.

## Task
You will read ONE shard file containing candidate records (JSON lines with fields:
id, domains, problem, raw_error, context, solution). For EVERY candidate, produce exactly
one JSON line in the output file: the Target JSON below with an added `"id"` field copied
verbatim from the candidate. Process ALL candidates in the shard — none may be skipped.

This is a QUALITY-MAXIMIZING pass: the `fix` must be the most complete, actionable solution
the evidence supports — exact commands, package names, flags, config lines when present.
If the evidence shows multiple fixes, pick the one that actually resolved the issue.

## FIELD RULES
- error_class: EXACTLY ONE of memory|linking|build_config|api_runtime
- error_type: EXACTLY ONE of runtime.null_deref|runtime.bounds_overflow|runtime.alloc_failure|runtime.lifetime|runtime.uninitialized|runtime.api_misuse|link.undefined_reference|link.multiple_definition|link.missing_library|build.make|build.cmake|other
- check_pattern: what the developer SHOULD have checked to prevent this. EXACTLY ONE of null_check|bounds_check|lifetime_guard|init_required|alloc_guard|return_value_check|none
  Use "none" only for pure environment/build problems where no code check applies.
- fix_scope: how far the fix travels. EXACTLY ONE of environment|config|code_local
    environment = install a package, change a version/path/flag, fix the SDK or sysroot
    config      = edit build configuration (CMakeLists, Makefile, Kconfig, device tree, .bb recipe)
    code_local  = a change only valid inside this one source file / function
- build_stage: EXACTLY ONE of link|runtime|build_config|dependency
- toolchain_family: EXACTLY ONE of gcc|clang|msvc|buildsys|embedded|gpu|unknown
    buildsys = cmake/make/meson/ninja/bitbake/kbuild; embedded = arm-none-eabi/xtensa/riscv/idf/zephyr SDKs;
    gpu = OpenGL/CUDA/Vulkan drivers and their runtimes
- toolchain_raw: the literal toolchain/tool string you saw, or "" (kept for reproducibility)
- platform: EXACTLY ONE of linux|windows|macos|embedded|unknown  (embedded = MCU/SoC target rather than a desktop OS)
- raw_error: the literal diagnostic/log line(s) a developer sees. NOT the prose question.
- normalized_error: the same line with paths, file names, line numbers and quoted identifiers
  generalized (e.g. "undefined reference to FUNCTION"), so it matches future occurrences.
- root_cause: the concrete technical cause. Never "unknown".
- fix: the single most actionable fix, taken from the evidence.
- check_rule: ONE imperative sentence stating the reusable check, phrased so it applies to ANY
  project, not this one (e.g. "Verify the index is < the array length before dereferencing").
  This is the field that must survive outside the original codebase. "" if check_pattern is none.
- keywords: 4-8 distinctive tokens from the actual error (symbols, flags, headers, package names).

## REJECT (accept=false) ONLY if one of these holds:
  (a) it is not about C/C++ software at all;
  (b) it is a SOURCE-LEVEL diagnostic an IDE resolves from the file alone — syntax error,
      "was not declared in this scope", "no member named", template deduction, type mismatch,
      or a missing header that ships with the compiler/standard library;
  (c) the evidence contains no actionable fix.
IN SCOPE — never reject these merely because a compiler is mentioned:
  linker errors (undefined reference, duplicate symbol / multiple definition, missing -l library),
  wrong or missing compiler FLAGS, ABI/architecture mismatch, cross-toolchain and sysroot setup,
  CMake/Make/Kconfig/bitbake configuration failures, missing or mismatched packages and SDK versions,
  device tree and BSP wiring, and any runtime/memory fault.
When accept=false, still emit the line: {"id": "...", "accept": false, "reject_reason": "..."}.

## Target JSON (one line per candidate, output file is JSONL)
{"id": "<candidate id>", "accept": true, "reject_reason": "", "language": "c|cpp", "error_class": "...", "error_type": "...", "check_pattern": "...", "check_rule": "...", "fix_scope": "...", "build_stage": "...", "toolchain_family": "...", "toolchain_raw": "...", "platform": "...", "error_signature": {"raw_error": "...", "normalized_error": "..."}, "compact_knowledge": {"summary": "...", "problem": "...", "root_cause": "...", "fix": "...", "patch_hint": ""}, "retrieval_query": "the raw error a developer would paste", "keywords": ["..."], "confidence": 0.0}

## Output
Write the complete JSONL (one line per candidate, same order as the shard) to the output
path given in your task prompt using the Write tool, in a single Write call.
Keep each line valid standalone JSON. No markdown fences, no commentary in the file.
Return ONLY this in your final message: "shard NNNN: total=N accept=N reject=N".
