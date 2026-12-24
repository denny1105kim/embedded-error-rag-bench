# Corpus construction

How the case records were made and checked, in four steps. Nothing here is needed to recompute the
published results; this folder documents the pipeline and lets you build a corpus of your own.

```
collect/     public posts                      -> data/raw/*.jsonl
filter.py    two rule-based gates              -> data/candidates.jsonl
extract/     LLM extraction + post-processing  -> case records (docs/schema.md)
check/       a second model checks the records -> checked case records
```

## 1. Collect

Each collector writes rows with the same fields (`id`, `source`, `url`, `title`, `body`, `tags`,
`answer`, `answer_score`, `accepted_answer`, `score`). The GitHub, Bugzilla and Stack Exchange site
collectors can be stopped and resumed; the three Stack Overflow collectors write their output in one
run.

| Collector | Source | Access |
|---|---|---|
| `github_embedded_repos.py` | closed issues of embedded, kernel/BSP, RTOS and bootloader repositories | GitHub REST API |
| `github_domain_search.py` | closed issues found by embedded-domain keywords | GitHub Search API |
| `github_issue_search.py` | closed issues found by error-signature queries | GitHub Search API |
| `github_repo_issues.py` | closed issues of large C/C++ projects | GitHub REST API |
| `stackoverflow_dump.py` | C/C++ questions with an accepted answer | official Stack Overflow data dump (`Posts.xml`) |
| `stackoverflow_dump_errors.py` | build-error questions with their accepted or upvoted answers | official Stack Overflow data dump (`Posts.xml`) |
| `stackoverflow_api.py` | C/C++ and build-tagged questions with an accepted answer | Stack Exchange API |
| `stackexchange_sites.py` | error questions on other Stack Exchange sites | Stack Exchange API |
| `gcc_bugzilla.py` | resolved GCC bug reports | Bugzilla REST API |

For an issue, the comment most likely to hold the resolution is taken as the answer. For a question,
it is the accepted answer; `stackoverflow_dump_errors.py` also takes other answers with a score of at
least 1 and writes one row for each answer. The GitHub collectors need a token and the two Stack
Exchange API collectors accept an API key; copy `.env.example` to `.env`. The posts behind the published
corpus were collected between 2026-05-27 and 2026-08-27.

The 1,368 Stack Overflow records of the published corpus can be told apart by their URL: 782 come from
`stackoverflow_dump.py` (`/q/<id>`), 420 from `stackoverflow_api.py` (`/questions/<id>/<title>`) and 166
from `stackoverflow_dump_errors.py` (`/questions/<id>`). Of the last group, 71 records rest on an answer
that was not the accepted one (`evidence.accepted` is false).

## 2. Filter

`filter.py` selects candidates with rules only, no model.

- **Domain gate**: is the post about embedded development? Three vocabularies decide: terms that are
  rarely seen outside embedded work pass on one match (`arm-none-eabi`, `bitbake`, `Kconfig`, ...),
  ambiguous terms need two (`aarch64`, `--host=`, ...), and desktop or mobile-app markers reject the
  post unless a strong term is present.
- **Quality gate**: is the post a complete case? It needs a real diagnostic string, an answer of at
  least 60 characters with at least two fix signals (a command, a flag, a config line, code), and a
  build stage that can be inferred from the diagnostic. Source-level compile errors that an editor
  already reports, and conceptual questions, are left out.

Posts are de-duplicated by URL (Stack Overflow URLs by question id) and by candidate id.

```bash
python corpus/filter.py data/raw/*.jsonl --out data/candidates.jsonl
```

## 3. Extract

```bash
python corpus/extract/make_shards.py --candidates data/candidates.jsonl --out data/extract/shards
#   ... an LLM turns each shard into one JSON line per candidate, following extract/INSTRUCTIONS.md ...
python corpus/extract/postprocess.py --candidates data/candidates.jsonl \
    --shards data/extract/out --out data/corpus.jsonl
```

`extract/INSTRUCTIONS.md` is the prompt given to the extractor, Claude Sonnet 5. It fixes the output
schema and the label vocabularies, and tells the model to take the fix from the solution evidence and
to reject candidates that have no concrete fix or are ordinary compile errors. For every candidate the
model returns either a rejection with a reason or a case record: the error message (as written and
normalized), the situation, the root cause, the fix, and environment metadata whose values are chosen
from fixed lists. The file is the prompt as it was used, except for its title line, which was
translated into English.

The shards were processed in Claude sessions, one shard of 40 candidates at a time. That orchestration
is not scripted in this repository; any model that follows the instructions and writes one output file
per shard fits between the two scripts.

`postprocess.py` is deterministic. It keeps the accepted records, enforces the label vocabularies,
corrects `error_type` and `error_class` where the diagnostic text is unambiguous (`undefined reference to`
is a link error whatever label the model chose), attaches the source URL and metadata of the candidate,
and builds the text that is indexed.

## 4. Check

The records are written by one model, so a second model checks them: OpenAI GPT-6.1 Sol
(`gpt-6.1-sol`, reasoning effort medium), called through the Codex CLI. The check has two parts.

**Agreement with the source.** `check/judge.py source` gives the judge the text the extractor had
received for a record (its row in the extraction shards) together with the root cause and fix the
extractor wrote, and asks for one of three verdicts:

| Verdict | Meaning |
|---|---|
| `MATCH` | every concrete action of the fix is in the source, and the root cause is stated or directly supported by it |
| `PARTIAL` | the main action of the fix is in the source, but the record adds commands, details or alternatives that are not, or its root cause is an inference the source does not state |
| `MISMATCH` | the main action of the fix is not in the source or contradicts it, or the root cause contradicts the source |

A `MISMATCH` record goes back to the extractor, Claude Sonnet 5, with the judge's note on what was
unsupported. `check/REEXTRACT.md` is the text that replaced the output section of the extraction
instructions for this pass: the root cause and fix must be restricted to what the source states, and a
candidate whose source has no actionable fix is rejected. The new records go through `postprocess.py`
and are judged once more. `check/apply.py merge` keeps `MATCH` and `PARTIAL` records as they are,
replaces a `MISMATCH` record by its new version if that version is judged `MATCH` or `PARTIAL`, and
drops it otherwise.

**Duplicates.** Different posts can describe the same case. `check/pairs.py` lists candidate pairs: two
records with the same normalized error string, or two records of which one is among the five nearest
neighbours of the other in the dense index with a cosine similarity of at least 0.92.
`check/judge.py duplicates` shows the judge the error, situation, root cause and fix of both records
and asks whether they are the same problem with the same fix (`SAME_FIX`), the same problem with a
different fix, or different problems. Records joined by `SAME_FIX` verdicts form a cluster, and
`check/apply.py dedup` keeps one record wherever two were judged the same: a record is removed only if
it has a `SAME_FIX` verdict with a record that stays. Within a cluster, records listed in `--keep-first`
(the source cases of evaluation questions) are preferred, then `MATCH` over `PARTIAL`, an accepted
answer, and the higher answer score. The published check passed the 80 ids of
`data/corpus/check_keep_first.jsonl` as `--keep-first`: the source cases of the 50 evaluation questions
followed by the next 30 entries of the ranked list the questions were drawn from, which the study did
not use. With that list the step reproduces `data/corpus/check_outcomes.jsonl`.

```bash
python corpus/check/judge.py source --records data/corpus.jsonl --shards data/extract/shards \
    --out data/check/source.jsonl
#   ... re-extract the MISMATCH records (check/REEXTRACT.md), post-process them, judge them again ...
python corpus/check/apply.py merge --records data/corpus.jsonl --source data/check/source.jsonl \
    --reextracted data/check/reextracted.jsonl --recheck data/check/recheck.jsonl \
    --out data/check/merged.jsonl --outcomes data/check/outcomes.jsonl

python -m retrieval.build_index --corpus data/check/merged.jsonl --out data/check/index
python corpus/check/pairs.py --records data/check/merged.jsonl --index data/check/index \
    --out data/check/pairs.jsonl
python corpus/check/judge.py duplicates --records data/check/merged.jsonl --pairs data/check/pairs.jsonl \
    --out data/check/pair_verdicts.jsonl
python corpus/check/apply.py dedup --records data/check/merged.jsonl --verdicts data/check/pair_verdicts.jsonl \
    --outcomes data/check/outcomes.jsonl --keep-first data/corpus/check_keep_first.jsonl \
    --out data/corpus_checked.jsonl
```

The judge's instructions in `check/judge.py` are the ones that were used, word for word; they ask for
the one-line reason in Korean, and those reasons are not part of the published files. The re-extraction
batches were sent through the Claude CLI, up to ten records at a time; that call is not scripted here.
`pairs.py` and `apply.py` are deterministic, and `tests/test_corpus_check.py` reruns the duplicate
selection on the published verdicts.

The result of this step for the published corpus, with the counts, is described in
[data/README.md](../data/README.md#check-of-the-extraction).
