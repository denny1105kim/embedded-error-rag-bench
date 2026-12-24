# embedded-error-rag-bench

A benchmark of **13 local LLMs (3B–8B) × 4 RAG retrieval methods** for diagnosing embedded C/C++ build and
runtime errors, measured on a **CPU-only laptop** and a **GPU workstation**.

Teams that cannot send source code or build logs outside their network have to run diagnosis support on
their own machines: small models, limited compute, and no access to hosted inference. This repository
measures what that setup can do. It holds the code, the questions, every model answer, every score, and
the scripts that turn them into the tables of the accompanying master's thesis.

| | |
|---|---|
| Models | 13 open-weight models, nominal 3B–8B, all Q4_K_M, served by Ollama |
| Retrieval | No-RAG baseline, Dense, Hybrid (Dense + BM25 with RRF), Graph, Vector+Graph |
| Corpus | 7,150 error-resolution case records structured from public posts, included in `data/corpus/` together with a version checked by a second model (6,643 records) |
| Questions | 50, stratified by fix scope and error class |
| Devices | Laptop (Core Ultra 7 155H, CPU inference) and workstation (RTX 4080 SUPER) |
| Grading | Claude Sonnet 5 scores each answer 0 / 1 / 2 against the fix that worked |
| Volume | 234 combinations of model, device, retrieval config and condition; **11,700 graded answers** |

## Why this matters

A team that cannot use hosted models has to decide three things with little evidence: which small model
to run, which retrieval method to put in front of it, and what hardware is enough. General coding
benchmarks say little about embedded build and runtime failures, where the fix is often not in the
source file: 32 of the 50 questions here are resolved by changing the build configuration or the
environment. This repository puts numbers on those decisions.

- **Whether the fix is on record matters more than which model answers.** When the fix for an error is
  already in the corpus, Hybrid retrieval reaches a mean success rate of 89–90%, 66–67 points above no
  retrieval, and every one of the 13 models reaches at least 80%. The seven models under 5B parameters
  average 89% there, the six models of 7.6B and above 90–91%. With the source case excluded, the same
  retrieval adds about 10 points. In this benchmark, whether the fix was on record mattered far more
  than the size of the model.
- **A RAG evaluation has to say whether the answer was in the corpus.** The same system scores about 90%
  or 32–34% depending on that one fact. Each question is therefore run both ways, and the two results
  are never blended into one score.
- **Results that went the wrong way are kept.** A graph-based fusion rule dropped the right case for
  about three of four questions after dense search had found it, and one model got worse with every
  retrieval method. Both are published with the data needed to check them.
- **The hardware question gets a number.** A CPU-only laptop needs 24 to 167 seconds per answer depending
  on the model; one consumer GPU needs 0.6 to 5.7 seconds. The tables show what the slower models buy in
  accuracy.
- **Every number can be traced.** All 11,700 answers, the cases each model was shown, the scores and the
  judge's reading of each reference fix are in the repository, and the tests fail if a table stops
  matching them.
- **It can be reused.** Questions, prompt, rubric and retrieved cases are fixed, so a model that was not
  part of the study can be run against exactly the same prompts
  ([Evaluate another model](#evaluate-another-model)). The corpus itself is included: 7,150 structured
  error-resolution cases with links to their sources, usable as a retrieval base for other work on
  embedded build and runtime errors.
- **The LLM-written corpus comes with its check.** A second model compared every record with its source
  and judged 3,433 pairs of possible duplicates. Its verdict on each record, the rewritten records and
  the resulting 6,643-record version are published next to the corpus
  ([data/README.md](data/README.md#check-of-the-extraction)).

## Key results

Every question is built from one case in the corpus, so each question is asked twice:

- **Source case included**: the case stays in the corpus. This is an error whose fix is already on record.
- **Source case excluded**: the case is removed from the search results. The model has to answer from
  similar cases alone.

**SR** (success rate) counts answers scored 1 or 2. **SA** (strict accuracy) counts answers scored 2,
meaning the answer names the same specific action as the reference fix. Values are the mean of 13 models.

| Retrieval | Excluded, laptop SR / SA | Excluded, workstation SR / SA | Included, laptop SR / SA | Included, workstation SR / SA |
|---|---|---|---|---|
| No-RAG | 23.4 / 7.7 | 22.9 / 8.0 | (same as excluded) | (same as excluded) |
| Dense | 30.5 / 13.8 | 28.9 / 12.2 | 89.2 / 76.2 | 90.8 / 77.1 |
| **Hybrid** | **34.0** / 14.3 | **32.3** / 13.2 | 89.2 / 77.2 | 90.2 / 76.8 |
| Graph | 25.7 / 9.1 | 26.8 / 8.8 | 81.4 / 68.5 | 82.2 / 68.5 |
| Vector+Graph | 30.6 / 13.2 | 31.8 / 13.2 | 31.1 / 18.8 | 32.3 / 18.9 |

![Mean success rate per retrieval config](docs/figures/accuracy_by_config.png)

What the numbers say:

1. **When the fix is on record, small models are enough.** With the source case retrievable, Dense and
   Hybrid reach about 90% SR on both devices. Model size matters little here: Qwen2.5-Coder 3B scores 92%
   on the laptop with either method.
2. **Without it, retrieval helps far less.** Hybrid lifts mean SR from about 23% without retrieval to
   32–34%. Strict accuracy stays at 13–14%, so more than half of those successes are partial answers.
   Reporting one blended score would hide this gap.
3. **Retrieval does not help every model.** On both devices 12 of 13 models improve with at least one
   retrieval method. Granite 4.2 8B gets worse with every method (laptop: 22% without retrieval, 14% at
   best with it).
4. **A fusion rule can throw away what dense search found.** Vector+Graph keeps the source case in its
   final five results for only 26% of questions (Dense: 100%), so it stays near 31–32% SR even when
   the fix is in the corpus. Its attribute weights are added to the dense rank score without rescaling
   and dominate the final order.
5. **Retrieval time is small.** Mean retrieval time is 1.3–55 ms depending on the method: on average
   less than 0.1% of the response time on the laptop and less than 3% on the workstation, and at most
   8.2% for the fastest model on the workstation with Hybrid. Response time is decided by the model and
   the device: the laptop is about 32 times slower.
6. **Accuracy and speed pull apart.** By success rate, the three most accurate models and the three
   fastest models do not overlap on either device. By strict accuracy in the included condition, one of
   the three fastest models is also in the top three (Gemma 3 4B on the laptop, Qwen2.5-Coder 3B on the
   workstation).
7. **On questions from outside the corpus, retrieval made little difference.** For the 28 external
   questions (workstation), mean SR is 68.1% without retrieval, 69.5% with Dense, 69.0% with Hybrid and
   64.6% with Graph and with Vector+Graph.

### Selected configurations

| Device | Configuration | SR excluded / included | SA excluded / included | Mean response time |
|---|---|---|---|---|
| Laptop (CPU) | **Qwen3 8B + Hybrid** | 44% / 94% | 18% / 84% | 68 s |
| Workstation (GPU) | **Ministral 3 8B + Hybrid** | 50% / 96% | 18% / 80% | 4.0 s |

On the workstation, Ministral 3 8B + Hybrid has the highest SR of all 65 model and config combinations
in both conditions and answers within seconds. On the laptop it also leads the excluded condition (52%)
but needs 141 s per answer. Qwen3 8B + Hybrid gives up 8 points there (44%), answers in less than half
the time, and scores higher in the included condition (94% vs 92%).

All tables are in [results/tables/RESULTS.md](results/tables/RESULTS.md).

## How it works

```mermaid
flowchart LR
  A["Public posts<br/>GitHub issues, Stack Overflow,<br/>Stack Exchange, GCC Bugzilla"] --> B["Rule-based gates<br/>domain + quality"]
  B --> C["LLM extraction<br/>Claude Sonnet 5"]
  C --> D[("7,150 case records")]
  D -.-> K["Check by a second model<br/>GPT-6.1 Sol"]
  K -.-> V[("6,643 checked records")]
  D --> E["Index<br/>FAISS, BM25, metadata graph"]
  Q["50 questions"] --> R{"Retrieval config"}
  E --> R
  R --> P["Prompt with up to 5 cases"]
  P --> L["Local LLM on Ollama<br/>13 models, 2 devices"]
  L --> J["Judge: Claude Sonnet 5<br/>score 0 / 1 / 2"]
  J --> M["SR, SA, response time"]
```

**Corpus.** Each record links one error to the fix that resolved it: the error message (raw and
normalized), the situation, the root cause, the fix, and environment metadata such as error type, build
stage, toolchain and platform. Posts are selected by two rule-based gates (is it embedded development,
and is it a complete case with a real diagnostic and an accepted answer or patch), then structured by
Claude Sonnet 5 from a prompt that fixes the schema and the label vocabularies. A second model, GPT-6.1
Sol, then compared each record with its source post and judged possible duplicates; mismatching records
were extracted again and duplicates removed, which gives a checked version of 6,643 records. The
benchmark ran on the 7,150 records. See [corpus/](corpus/) and [data/README.md](data/README.md).

**Retrieval.** All methods return at most five cases and run on CPU on both devices.

| Config | How it retrieves |
|---|---|
| No-RAG | No retrieval; the model answers from the error text alone |
| Dense | `bge-small-en-v1.5` embeddings, exact inner-product search (FAISS) |
| Hybrid | Dense and BM25 rankings fused with Reciprocal Rank Fusion |
| Graph | Keyword nodes that occur verbatim in the query, then the cases linked to them |
| Vector+Graph | Dense top five expanded through shared metadata attributes and re-ranked |

The graph is not a separately curated knowledge graph. Its nodes are the keywords and environment labels
already present in each record, so building it needs no model. See [retrieval/](retrieval/).

**Generation.** One answer per question at temperature 0.1 with a fixed seed, 8,192-token context and at
most 600 output tokens. Qwen3 8B, Qwen3.5 4B and Qwen3 4B run with `think` set to false; the other
models are sent no `think` field. The prompt asks for a
one-sentence cause and an exact fix, and tells the model to prefer what a retrieved case names unless
every case is about a different component.

**Grading.** The judge first names the specific action the reference fix takes, then scores each answer:
2 for the same action, 1 for the right component or cause without that action, 0 otherwise. Restating
the error, generic advice, and a different but plausible fix all score 0. Up to ten answers to the same
question are graded in one call, shuffled, with the model and device hidden. See
[bench/judge_answers.py](bench/judge_answers.py).

**Timing.** Requests run one at a time against a preloaded model with the prompt cache off. Response time
covers retrieval, prompt construction and generation; grading is not included.

More detail: [docs/method.md](docs/method.md).

## Results in detail

Success rate of every model and retrieval config when the source case is excluded:

![SR per model, source case excluded](docs/figures/sr_by_model_source_excluded.png)

Accuracy against response time, source case excluded. The numbers identify the models; on the laptop,
models 6 and 11 nearly coincide:

![Accuracy versus response time](docs/figures/accuracy_vs_time.png)

Mean response time per model:

![Response time per model](docs/figures/response_time_by_model.png)

The figure for the included condition is [docs/figures/sr_by_model_source_included.png](docs/figures/sr_by_model_source_included.png).

## Repository layout

```
corpus/       collect public posts, select candidates with rule-based gates, structure them with an LLM,
              check the records with a second model
retrieval/    index builder and the four retrieval methods; ask.py is a command-line demo
bench/        benchmark runner (Ollama), external-question runner, LLM judge
analysis/     ledger check, tables, figures and a per-cell summary, all computed from the raw results
data/         the corpus (7,150 case records), its checked version and the check records, 50 evaluation
              questions, 28 external questions
results/      11,700 answers with timings, the score ledger, and the generated tables
docs/         thesis (PDF, Korean), method, data schema, reproduction guide, figures
tests/        the published ledgers must reproduce the thesis numbers; corpus check files; retrieval smoke test
```

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate    # Python 3.12 or newer
pip install -r requirements.txt
```

**Recompute the tables and figures** from the raw ledgers (no model or GPU needed):

```bash
make check      # 11,700 score rows, one per cell, all in 0..2
make tables     # results/tables/*.csv and RESULTS.md
make figures    # docs/figures/*.png
make test       # the retrieval test builds a small index; first run downloads the embedding model (130 MB)
```

**Try the retrieval layer** on the corpus (7,150 records; indexing takes a few minutes on a CPU):

```bash
make index
make retrieval-check    # the index returns the retrieval results of the published runs
python -m retrieval.ask "undefined reference to \`pthread_create'" --no-llm
python -m retrieval.ask --file build.log --config hybrid --model qwen3:8b   # needs Ollama on port 11434, or pass --ollama-url
```

**Run the benchmark yourself** (needs Ollama, the 13 models and the index from `make index`):

```bash
bench/serve.sh &                 # Ollama: one model, one request at a time, prompt cache off
bench/pull_models.sh             # about 52 GB
python -m bench.run_bench --device workstation --condition exclude
python -m bench.run_bench --device workstation --condition include
python -m bench.judge_answers    # needs the Claude Code CLI, logged in
```

New runs are written to `runs/` and leave the published ledgers in `results/` untouched.
Step-by-step instructions: [docs/reproduce.md](docs/reproduce.md).

## Evaluate another model

Retrieval in the study was deterministic: for a given question, retrieval config and condition, every
run retrieved the same cases. With `--replay` the runner skips the search and hands a model those
cases, looked up in `data/corpus/` by id, so a model outside the study gets exactly the prompts the 13
models got. No index is needed.

```bash
bench/serve.sh &
OLLAMA_HOST=127.0.0.1:11435 ollama pull my-model:tag
python -m bench.run_bench --replay --device workstation --condition exclude my-model:tag
python -m bench.run_bench --replay --device workstation --condition include my-model:tag
python -m bench.judge_answers            # same rubric and judge as the study
python -m analysis.summarize runs        # SR and SA per retrieval config
python -m analysis.summarize             # the same view of the published ledger
```

Accuracy is then comparable with the published tables, with one difference in grading: the judge gets
at most four answers of one model per call instead of up to ten answers from different models.
Response time is comparable only on the same hardware, and in replay mode it does not include retrieval
(on average under 3% of the response time in the study).

## Data and licensing

- Code: MIT, see [LICENSE](LICENSE).
- Corpus: all 7,150 case records are in `data/corpus/records.jsonl`, each with the URL of its source
  post, and the version after the check by a second model is in `data/corpus/records_checked.jsonl`
  (6,643 records). They are derived from Stack Overflow and Stack Exchange content (CC BY-SA) and from
  public GitHub issues and GCC Bugzilla reports. Read [data/README.md](data/README.md) before reusing them.
- Results: CC BY 4.0, apart from conditions that the licenses of two models place on their output
  (EXAONE 3.5 7.8B and Qwen2.5-Coder 3B).
- Raw collected posts and model weights are not included. The collectors in `corpus/collect/` and
  `bench/pull_models.sh` fetch them.

Details: [DATA_LICENSE.md](DATA_LICENSE.md).

## Limitations

- 50 questions. One question is 2 percentage points for a single model, so small gaps between retrieval
  methods should not be over-read. The same questions are reused across all cells; the 11,700 answers are
  not independent samples.
- The questions are drawn from the corpus itself and stratified evenly, so they do not reflect how often
  each kind of error occurs in practice. A set of 28 external questions is reported separately as a reference.
- Scores come from a single LLM judge. Agreement with human raters was not measured.
- An answer is graded against the recorded fix. Whether it would actually repair the build was not tested.
- The Vector+Graph result is specific to the fusion rule used here. A rule that keeps the dense results and
  only adds graph neighbours was not evaluated.
- Two machines, one quantization level, one generation per question.
- The benchmark searched the corpus as it came out of the extraction step. The check by a second model
  found 668 of its 7,150 records (9.3%) whose fix is not supported by the source post, and 252
  duplicates. The repository has no results for the checked corpus.

## Thesis

The full text is in [docs/thesis.pdf](docs/thesis.pdf) (Korean, with an English abstract at the end).

| Thesis | Repository |
|---|---|
| Section 2.1: collection, rule-based selection, LLM extraction | `corpus/collect/`, `corpus/filter.py`, `corpus/extract/`, `data/corpus/records.jsonl` |
| Section 2.1: comparison with the source and duplicate check by GPT-6.1 Sol | `corpus/check/`, `data/corpus/check_*.jsonl`, `data/corpus/records_checked.jsonl` |
| Sections 2.2 to 2.4: models, devices, retrieval, questions, grading | `bench/`, `retrieval/`, `data/questions/`, [docs/method.md](docs/method.md) |
| Tables 6, 9 to 11, 13 to 21 and the selection in Section 3.3 | `results/tables/`, regenerated by `make tables` and checked by `make test` |

Table 2 and Table 12 are not regenerated here.

## Citation

If you use this benchmark, the corpus or the code, please cite the thesis:

```bibtex
@mastersthesis{kim2027localllmrag,
  author = {Kim, Jaehyeon},
  title  = {Comparative Performance Analysis of Combinations of Local {LLM}s and {RAG} Retrieval Methods
            in a Closed-Network Environment: Focusing on the Diagnosis of Build and Runtime Errors
            in Embedded Software},
  school = {Graduate School of Information and Communication Technology, Ajou University},
  year   = {2027},
  month  = feb,
  type   = {Master's thesis},
  url    = {https://github.com/denny1105kim/embedded-error-rag-bench}
}
```
