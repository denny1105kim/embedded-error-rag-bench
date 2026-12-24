# Data

```
questions/eval50.jsonl        the 50 evaluation questions with their reference fixes
questions/external28.jsonl    28 external questions, used as a reference only
corpus/records.jsonl          the retrieval corpus the benchmark searched: 7,150 case records
corpus/records_checked.jsonl  the corpus after the check by a second model: 6,643 case records
corpus/check_*.jsonl          the outcome of that check for every record, and the judged duplicate pairs
corpus_stats.json             label distribution of corpus/records.jsonl
```

Field descriptions are in [docs/schema.md](../docs/schema.md).

## Evaluation questions

Each question in `eval50.jsonl` is built from one case record: the error message plus a one-line
description of the situation is the question, and the recorded fix is the reference. `id` is the id of
that source case, which is the record removed from the search results in the excluded condition.

| Fix scope \ Error class | Build config | Linking | Memory | API/runtime | Total |
|---|---|---|---|---|---|
| Code change | 5 | 4 | 4 | 5 | 18 |
| Build configuration change | 4 | 4 | 4 | 4 | 16 |
| Environment change | 4 | 4 | 4 | 4 | 16 |
| Total | 13 | 12 | 12 | 13 | 50 |

## External questions

`external28.jsonl` holds 28 questions that do not come from the corpus: 23 from logs of real executions
(`live`) and 5 from reconstructed logs (`replay`). They are published exactly as they were run. In two of
them (`ext_bsp3`, `ext_drv4`) the compiler output echoes a source line with a Korean comment that names
the problem ("this dtsi file does not exist", "this should now be .unlocked_ioctl"), so those two are
easier than their error text alone would be. The external set is reported as a reference only.

## Corpus

`corpus/records.jsonl` is the corpus the benchmark searched: 7,150 case records, each linking one error
to the fix that resolved it, as they came out of the extraction step. All results in `results/` were
measured on this file, and the ids in `retrieved_ids` refer to it.

| Source | Records | Checked |
|---|---|---|
| GitHub issues | 5,529 | 5,126 |
| Stack Overflow | 1,368 | 1,271 |
| GCC Bugzilla | 188 | 184 |
| Other Stack Exchange sites | 65 | 62 |
| Total | 7,150 | 6,643 |

| Error class | Records | | Fix scope | Records |
|---|---|---|---|---|
| Build configuration | 3,564 | | Build configuration change | 3,053 |
| Linking | 2,507 | | Environment change | 2,762 |
| Memory | 558 | | Code change | 1,335 |
| API/runtime | 521 | | | |

The other label distributions of `records.jsonl` are in `corpus_stats.json`.

## Check of the extraction

The records are summaries written by an LLM (Claude Sonnet 5). A second model, OpenAI GPT-6.1 Sol,
checked them in two ways; the procedure is step 4 of [corpus/README.md](../corpus/README.md#4-check).
`corpus/records_checked.jsonl` is `records.jsonl` after this check.

**Agreement with the source.** The root cause and fix of each of the 7,150 records were compared with
the source text the extractor had been given.

| Verdict | Records | Share |
|---|---|---|
| `MATCH`: every action of the fix is in the source | 1,887 | 26.4% |
| `PARTIAL`: the main action is in the source, the record adds detail that is not | 4,595 | 64.3% |
| `MISMATCH`: the main action is not in the source or contradicts it | 668 | 9.3% |

The 668 mismatching records were extracted again under the instruction to keep only what the source
states. For 236 of them the extractor then found no fix in the source, and they were removed. The other
432 were rewritten and judged again: 275 `MATCH`, 138 `PARTIAL`, and 19 still `MISMATCH`, which were
removed as well. `MATCH` and `PARTIAL` records were left as they were. This leaves 6,895 records, 413
of them rewritten.

**Duplicates.** Among these 6,895 records, 3,037 pairs were candidates for being the same case: 2,792
with the same normalized error string and 744 with a cosine similarity of at least 0.92 among the five
nearest neighbours (499 pairs are both). The judge found the same problem with the same fix in 899
pairs, the same problem with a different fix in 138, and different problems in 2,000. The 899 pairs
join 414 records into 152 clusters; keeping one record wherever two were judged the same removed 252.

| | Records |
|---|---|
| `records.jsonl` | 7,150 |
| removed: no fix in the source | 236 |
| removed: still mismatching after re-extraction | 19 |
| removed: duplicate of a record that is kept | 252 |
| `records_checked.jsonl` | 6,643 |
| of which unchanged (`MATCH` 1,824, `PARTIAL` 4,413) | 6,237 |
| of which rewritten (`MATCH` 270, `PARTIAL` 136) | 406 |

Files:

- `corpus/check_outcomes.jsonl`: one row for each of the 7,150 records with its verdict, the verdict
  after re-extraction, what happened to it, and for a removed duplicate the record that was kept.
- `corpus/check_duplicate_pairs.jsonl`: every judgment, 3,455 rows on 3,433 pairs (22 pairs were judged
  in both rounds). Round 1 (3,312 pairs) was
  judged on the records as extracted, round 2 (143 pairs) after the rewriting, for pairs that were new
  or involved a rewritten record. The 3,037 rows marked `used` are the candidate pairs of the 6,895
  records and decided the removal.
- `corpus/check_keep_first.jsonl`: the 80 ids that were preferred when one record of a duplicate
  cluster had to stay. The first 50 are the source cases of the evaluation questions; the other 30 are
  the entries that follow them in the ranked list of question candidates, which the study did not use.

**Which file to use.** To reproduce or extend the published results (replay, `make retrieval-check`),
use `records.jsonl`. As a retrieval base for other work, start from `records_checked.jsonl`. The
repository contains no benchmark results for the checked file.

**What the check does not show.** It was done by a model, and no person reviewed the records one by one.
In the checked file 4,549 of the 6,643 records (68.5%) are `PARTIAL`: their main fix is in the source, but
they carry commands, details or an inferred root cause that the source does not state. Every record
keeps the URL of its source in `evidence.url`; read the source before relying on a record.

Licensing of this data: [DATA_LICENSE.md](../DATA_LICENSE.md).
