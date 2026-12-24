# Data schema

All data files are JSON Lines (one JSON object per line), UTF-8. Files ending in `.gz` are gzip-compressed.

## Case record: `data/corpus/records.jsonl`

One error and the fix that resolved it.

| Field | Type | Description |
|---|---|---|
| `id` | string | record id |
| `language` | `c` \| `cpp` | |
| `error_class` | enum | `build_config`, `linking`, `memory`, `api_runtime` |
| `error_type` | enum | `link.undefined_reference`, `link.multiple_definition`, `link.missing_library`, `build.make`, `build.cmake`, `runtime.null_deref`, `runtime.bounds_overflow`, `runtime.alloc_failure`, `runtime.lifetime`, `runtime.uninitialized`, `runtime.api_misuse`, `other` |
| `fix_scope` | enum | `environment` (package, version, path, SDK), `config` (build configuration files), `code_local` (source change) |
| `build_stage` | enum | `build_config`, `dependency`, `link`, `runtime` |
| `toolchain_family` | enum | `gcc`, `clang`, `msvc`, `buildsys`, `embedded`, `gpu`, `unknown` |
| `toolchain_raw` | string | toolchain as written in the source |
| `platform` | enum | `embedded`, `linux`, `windows`, `macos`, `unknown` |
| `domains` | list | embedded domains matched by the rule-based gate: `toolchain`, `soc_arch`, `vendor_sdk`, `kernel_bsp`, `rtos`, `driver`, `yocto`, `buildroot`, `android_ndk`, `gpu_graphics` |
| `error_signature.raw_error` | string | the diagnostic as it appeared |
| `error_signature.normalized_error` | string | the diagnostic with paths, line numbers and addresses replaced by placeholders |
| `compact_knowledge.summary` | string | one-sentence summary |
| `compact_knowledge.problem` | string | the situation in which the error occurred |
| `compact_knowledge.root_cause` | string | why it occurred |
| `compact_knowledge.fix` | string | the action that resolved it |
| `compact_knowledge.patch_hint` | string | short code or config fragment, when the source has one |
| `check_pattern` | enum | check that would have prevented it: `null_check`, `bounds_check`, `lifetime_guard`, `init_required`, `alloc_guard`, `return_value_check`, `none` |
| `check_rule` | string | that check in one sentence, empty when `check_pattern` is `none` |
| `keywords` | list | identifiers, flags and tool names; these become the keyword nodes of the graph |
| `retrieval_query` | string | short search phrase for the case |
| `positive_text` | string | the text that is embedded and indexed |
| `confidence` | number | the extractor's own confidence, 0 to 1 |
| `evidence.url` | string | source post |
| `evidence.source` | string | where the post comes from: `stackoverflow`, `se_<site>`, `github_issues`, `gh_repo/<owner>/<repo>`, `bugzilla/gcc` |
| `evidence.answer_score`, `evidence.accepted` | number, bool | score of the answer used as evidence and whether it was the accepted answer; always true for GitHub issues and GCC bug reports, which have no accepted answer |
| `evidence.source_candidate_id` | string | id of the candidate the record was extracted from |

`data/corpus_stats.json` gives the distribution of these labels over the 7,150 records.

## Corpus check: `data/corpus/check_*.jsonl`

`records_checked.jsonl` has the same fields as `records.jsonl`.

`check_outcomes.jsonl`, one row for each record of `records.jsonl`:

| Field | Meaning |
|---|---|
| `id` | id of the record |
| `source_check` | verdict of the judge on the record as extracted: `MATCH`, `PARTIAL` or `MISMATCH` |
| `recheck` | verdict on the re-extracted version, for the `MISMATCH` records that were rewritten; otherwise null |
| `outcome` | `kept` (unchanged in the checked corpus), `rewritten` (replaced by its re-extracted version), `removed_no_fix`, `removed_mismatch` or `removed_duplicate` |
| `duplicate_of` | for `removed_duplicate`, the id of the kept record it was judged to duplicate; otherwise null |

`check_duplicate_pairs.jsonl`, one row for each judgment (3,455 rows on 3,433 pairs; 22 pairs were
judged in both rounds):

| Field | Meaning |
|---|---|
| `a`, `b` | ids of the two records, `a` < `b` |
| `candidate` | list saying why the pair was judged: `same_error` (same normalized error string), `embedding` (nearest neighbours with cosine similarity of at least 0.92), or both |
| `cos` | cosine similarity for `embedding` pairs, otherwise null |
| `round` | 1: judged on the records as extracted; 2: judged after the rewriting |
| `verdict` | `SAME_FIX`, `SAME_PROBLEM_DIFFERENT_FIX` or `DIFFERENT_PROBLEM` |
| `used` | true for the 3,037 candidate pairs of the records after rewriting, whose verdicts decided the duplicate removal |

`check_keep_first.jsonl` lists, in order of preference, the ids kept first within a duplicate cluster.

## Questions

`data/questions/eval50.jsonl`

| Field | Description |
|---|---|
| `no` | 1 to 50 |
| `id` | id of the source case in the corpus |
| `question` | error message and a one-line description of the situation |
| `reference_fix` | the recorded fix; used for grading only |
| `fix_scope`, `error_class`, `error_type`, `domains` | labels of the source case |
| `source_url` | source post |

`data/questions/external28.jsonl`: `id`, `domain`, `source` (`live`: log from a real execution,
`replay`: reconstructed log; unrelated to the `--replay` mode of the runner), `question`,
`reference_fix`.

## Answers: `results/answers/<device>/<condition>/<model>.jsonl.gz`

One row per answer. `<model>` is the Ollama tag with `:` and `/` replaced by `_`.

| Field | Description |
|---|---|
| `device` | `laptop` \| `workstation` |
| `condition` | `exclude` \| `include` (source case excluded or included) |
| `model` | Ollama tag |
| `config` | `none`, `dense`, `hybrid`, `graph`, `vecgraph` |
| `id` | question id |
| `retrieved_ids` | ids of the cases put into the prompt, in rank order |
| `retrieval_ms`, `generation_ms`, `e2e_ms` | times in milliseconds, see [method.md](method.md#timing) |
| `timings` | per-stage retrieval times in ms (`embedding_ms`, `dense_ms`, `sparse_ms`, `fusion_ms`, `graph_ms`, `graph_expand_ms`) |
| `prompt_tokens`, `output_tokens` | token counts reported by Ollama |
| `prompt_eval_s`, `eval_s` | prompt processing and generation time reported by Ollama, seconds |
| `prompt_tps`, `gen_tps` | tokens per second for the two phases |
| `ollama_rss_mb`, `bench_rss_mb` | resident memory of the Ollama processes and of the benchmark process |
| `gpu_used_mb` | GPU memory in use (workstation) |
| `avail_mb`, `swap_used_mb` | available system memory and swap in use |
| `answer` | the model's answer |
| `replayed` | present and `true` only for runs made with `--replay` (retrieval results taken from the published runs) |

Each ledger has a `<model>.meta.json` with the generation options, the model digest, load time and the
memory footprint after warm-up.

`results/external/answers/<model>.jsonl.gz` holds the external-question answers with a reduced set of
fields: `model`, `config`, `id`, `retrieved_ids`, `retrieval_ms`, `e2e_ms`, `output_tokens`, `answer`.

## Scores

`results/scores.jsonl`, 11,700 rows:

| Field | Description |
|---|---|
| `device`, `condition`, `model`, `config`, `id` | the answer being scored |
| `score` | 0, 1 or 2 |
| `judge` | `claude-sonnet-5` |
| `batch` | number of answers graded in the same call |
| `reference_action` | the specific action the judge read from the reference fix |

`results/external/scores.jsonl`, 1,820 rows: `model`, `config`, `id`, `score`, `judge`.
