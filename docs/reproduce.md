# Reproducing the results

There are four ways to use the repository, from a few seconds to several days.

## 1. Recompute the tables and figures

Needs Python 3.12 or newer and the packages in `requirements.txt`. No LLM and no GPU. Only `make test`
uses the network, once, to download the embedding model for its small index.

```bash
make check      # the score ledger is complete: 11,700 rows, one per cell, scores in 0..2
make tables     # results/tables/*.csv and results/tables/RESULTS.md
make figures    # docs/figures/*.png
make test       # asserts the thesis numbers; the retrieval test builds a small index
```

`tests/test_results.py` fails if a regenerated table differs from the values reported in the thesis or
from the files in `results/tables/`.
The first run of `tests/test_retrieval.py` downloads `BAAI/bge-small-en-v1.5` (about 130 MB).

## 2. Run the retrieval layer

```bash
make index             # builds index/ from data/corpus/records.jsonl (7,150 records, a few minutes on a CPU)
make demo              # retrieval only
make retrieval-check   # compares the index with the retrieval results of the published runs

python -m retrieval.ask "arm-none-eabi-ld: region \`FLASH' overflowed by 1024 bytes" --config graph --no-llm
python -m retrieval.ask --file build.log --model qwen3:8b      # generation through a local Ollama
```

To try the retrieval on the checked corpus instead, build a second index:
`make index CORPUS=data/corpus/records_checked.jsonl INDEX=index_checked`, then pass `--index index_checked`
to `retrieval.ask`. The published results and `make retrieval-check` refer to `records.jsonl`.

`make retrieval-check` searches the 50 questions with the four retrieval configs in both conditions and
compares the retrieved case ids with those stored in `results/answers/`. On the machine used for the
study the rebuilt dense vectors and BM25 index are byte-identical to the ones the benchmark used, and all
400 results match. On other hardware, floating-point differences in the embeddings can reorder cases
whose scores are nearly equal.

## 3. Evaluate another model on the published prompts

For a given question, retrieval config and condition, every run of the study retrieved the same cases.
Replay mode uses those stored results instead of searching and looks the cases up in `data/corpus/`,
so the prompts are identical to the published ones (`tests/test_replay.py` checks the case ids).

```bash
bench/serve.sh &
OLLAMA_HOST=127.0.0.1:11435 ollama pull my-model:tag
python -m bench.run_bench --replay --device workstation --condition exclude my-model:tag
python -m bench.run_bench --replay --device workstation --condition include my-model:tag
python -m bench.judge_answers
python -m analysis.summarize runs
```

`--device laptop` forces CPU inference. Add `--no-think` for a model with a reasoning mode, to match
the setting used in the study. Rows written in this mode carry `"replayed": true` and a retrieval time
of 0.

## 4. Run the full benchmark

You need Ollama, the 13 models (about 52 GB) and the index from `make index`. To benchmark over a
different corpus, any JSONL file that follows [schema.md](schema.md) can be indexed; `corpus/` holds the
pipeline that built this one:

```bash
python -m retrieval.build_index --corpus path/to/records.jsonl --out index
```

Then:

```bash
bench/serve.sh &                 # Ollama on 127.0.0.1:11435
bench/pull_models.sh

# one device, both conditions; pass --device laptop on a machine without a GPU
python -m bench.run_bench --device workstation --condition exclude
python -m bench.run_bench --device workstation --condition include
python -m bench.run_external     # optional: the 28 external questions

python -m bench.judge_answers            # grades runs/answers/ into runs/scores.jsonl
python -m bench.judge_answers --external
```

- Runs are resumable. Every finished answer is appended to its ledger, and a restart continues where it
  stopped. Pass model tags as arguments to run a subset: `python -m bench.run_bench --device laptop qwen3:8b`.
- Output goes to `runs/`, never to `results/`.
- The judge calls the Claude Code CLI (`claude -p --model claude-sonnet-5`), which must be installed and
  logged in. It removes `ANTHROPIC_API_KEY` from the environment of the call so that the CLI login is used.
- Once both devices and both conditions are complete, `BENCH_RESULTS=runs python -m analysis.make_tables`
  builds the same tables from your run.

Time taken by the published runs, generation only:

| Run | Requests | Time |
|---|---|---|
| Workstation, both conditions | 5,850 | 3.2 hours |
| Laptop, both conditions | 5,850 | 99 hours |
| External questions, workstation | 1,820 | 1.0 hour |

### What to expect when you rerun

Scores will not match to the last digit. The models run at temperature 0.1 with a fixed seed, but token
sampling still depends on the hardware and on the llama.cpp build, and the judge is an LLM. The
retrieval results themselves are deterministic; `make retrieval-check` verifies them against the
published workstation run for all 400 combinations of question, retrieval config and condition.
