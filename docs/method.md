# Method

How the numbers in this repository were produced. Section numbers of the thesis are not repeated here;
table numbers in `results/tables/RESULTS.md` follow the thesis.

## Setup

| | Laptop | Workstation |
|---|---|---|
| CPU | Intel Core Ultra 7 155H | AMD Ryzen 7 9800X3D (8 cores, 16 threads) |
| Memory | 16 GB | 64 GB DDR5-4800 |
| Accelerator | none used (`num_gpu=0`) | NVIDIA RTX 4080 SUPER, 16 GB |
| Inference | CPU | GPU |

Both devices run Ollama 0.34.1 with the same models, the same index, the same retrieval code and the
same generation options. Retrieval (embedding, FAISS, BM25, graph) runs on CPU on both. The benchmark
refuses to continue on the laptop if Ollama reports that a model was placed on a GPU.

The server is started by `bench/serve.sh`: one model in memory, one request at a time, models kept
loaded between requests, llama.cpp prompt cache off.

## Models

All models are the Q4_K_M builds from the Ollama library. Thirteen models, about 52 GB in total.

| Model | Ollama tag | Parameters | Size | Released |
|---|---|---|---|---|
| Ministral 3 8B | `ministral-3:8b-instruct-2512-q4_K_M` | 8.9B | 6.0 GB | 2025-12 |
| Granite 4.2 8B | `granite4.2:8b-q4_K_M` | 8.8B | 5.3 GB | 2026-08 |
| Qwen3 8B | `qwen3:8b` | 8.2B | 5.2 GB | 2025-04 |
| Gemma 3n E4B | `gemma3n:e4b` | 8.0B (effective 4B) | 7.5 GB | 2025-06 |
| EXAONE 3.5 7.8B | `exaone3.5:7.8b` | 7.8B | 4.8 GB | 2024-12 |
| Qwen2.5-Coder 7B | `qwen2.5-coder:7b` | 7.6B | 4.7 GB | 2024-09 |
| Qwen3.5 4B | `qwen3.5:4b` | 4.7B | 3.4 GB | 2026-03 |
| Gemma 3 4B | `gemma3:4b` | 4.3B | 3.3 GB | 2025-03 |
| Qwen3 4B | `qwen3:4b-instruct-2507-q4_K_M` | 4.0B | 2.5 GB | 2025-07 |
| Phi-4-mini 3.8B | `phi4-mini:3.8b` | 3.8B | 2.5 GB | 2025-02 |
| Ministral 3 3B | `ministral-3:3b-instruct-2512-q4_K_M` | 3.8B | 3.0 GB | 2025-12 |
| Granite 4.0 Micro-H 3B | `granite4:micro-h` | 3.2B | 1.9 GB | 2025-10 |
| Qwen2.5-Coder 3B | `qwen2.5-coder:3b` | 3.1B | 1.9 GB | 2024-11 |

Generation options, identical for every model: `temperature 0.1`, `seed 20260902`, `num_ctx 8192`,
`num_predict 600`. Reasoning output is turned off (`think: false`) for `qwen3:8b`, `qwen3.5:4b` and
`qwen3:4b-instruct-2507-q4_K_M`. The list lives in `bench/config.py`.

## Questions and the two conditions

Each of the 50 questions is made from one case record of the corpus: the error message and a one-line
description of the situation form the question, and the recorded fix is the reference used for grading.
The reference is never put into the prompt directly.

Questions are stratified over fix scope (code, build configuration, environment) and error class
(build configuration, linking, memory, API/runtime): four or five cases were drawn at random from each
of the 12 cells, giving 18 / 16 / 16 questions per fix scope and 25 build-time and 25 run-time errors.
The sample is balanced on purpose and does not follow the frequency of errors in practice.

| Condition | Search space | What it measures |
|---|---|---|
| Source case included | the whole corpus | reusing a fix that is already on record |
| Source case excluded | the corpus without the question's own source case | answering from similar cases only |

Only the presence of the source case differs between the two. No-RAG does not search, so it is run once
and serves as the baseline for both conditions. That gives 5 + 4 = 9 runs of 50 questions per model and
device: 13 x 2 x 9 x 50 = 11,700 answers.

## Retrieval

The query is the question text after normalization: file paths become `PATH/`, `:12:5` becomes
`:LINE:COL`, hexadecimal addresses become `0xADDR`. Every case is indexed by one text: its normalized
error followed by the problem, root cause and fix (and the check rule, when there is one).

**Dense.** `BAAI/bge-small-en-v1.5`, normalized embeddings, exact inner-product search
(`faiss.IndexFlatIP`). The top five are returned.

**Hybrid.** The top 30 of the dense ranking and the top 30 of a BM25 ranking (`rank_bm25`, lowercase
tokens matching `[A-Za-z0-9_+#.]+`) are fused with Reciprocal Rank Fusion, `score = sum of 1 / (60 + rank)`.
Ranks are fused rather than scores because inner products and BM25 scores are not on a common scale.

**Graph.** A NetworkX graph links each case to attribute nodes taken from its own fields: error type,
toolchain family, platform, language, domains and keywords. An attribute node weighs `1 / log(1 + degree)`,
so a keyword shared by few cases counts more than one shared by many. For a query, the keyword nodes that
occur in the query text as whole words are looked up, and every case linked to them is scored by the sum
of the matched keyword weights. There is no embedding and no model call. A query that matches no keyword
returns nothing, and the model then answers without context.

**Vector+Graph.** The dense top five are the seeds. Every case that shares an attribute node with a seed
receives the sum of the weights of the shared attributes; a seed additionally receives `1 / (60 + rank)`
and gets no credit for attributes that only it carries. The five best of the combined list are returned.
The seed bonus is at most 1/61 while the attribute sums are much larger, so neighbours that share many
attributes outrank the seeds, including the source case. This is why Vector+Graph loses the source case
that Dense had found (Table 10).

In the excluded condition the source case is removed after ranking and before the cut to five, so the
number of cases returned does not drop (Graph can return fewer than five when few cases are linked to
the query). The retrieved case ids of every answer are stored in the answer ledger.

## Prompt

Without retrieval the prompt is the error and the answer format. With retrieval it also lists the
retrieved cases, each as error type, normalized error, cause, fix and check rule, with every field clipped
to 420 characters:

```
Fix this embedded C/C++ error.

Reference solutions to similar errors:
[1] (link.undefined_reference) <normalized error>
    Cause: <root cause>
    Fix: <fix>
...

Error:
<question>

Prefer the exact flag, package, path, or setting a reference names. Only if every
reference is about a different component, answer from your own knowledge instead.

Cause: <one sentence>
Fix: <the exact command, flag, config line, or code>
```

## Grading

Every answer is scored by Claude Sonnet 5 (`claude-sonnet-5`), called through the Claude Code CLI.

| Score | Meaning |
|---|---|
| 2 | names the same specific action as the reference fix |
| 1 | names the correct component or cause but not the reference's action, or buries the right action in mostly wrong advice |
| 0 | anything else: restating the error, generic advice, a different fix however plausible, or something the error text says was already tried |

The judge first states the reference's specific action in one phrase, then scores the answers against
it. Up to ten answers to the same question are graded in one call, in shuffled order (fixed seed) and
labelled only `C1`, `C2`, ...; the judge sees neither the model nor the device nor the retrieval config.
Each answer is graded independently against the reference, not against the other answers. The stated
action is kept in the score ledger as `reference_action`.

- **SR**, success rate: share of answers scored 1 or 2.
- **SA**, strict accuracy: share of answers scored 2.
- **Source-case retrieval rate**: share of questions whose source case is among the retrieved cases
  (included condition only).

Means over models give every model the same weight; means over retrieval configs give every config the
same weight. The same 50 questions are used in every cell, so the 11,700 answers are not treated as
independent samples and no significance test is reported.

## Timing

For each model the runner unloads everything, loads the model, sends one warm-up request, and then sends
the requests one after another. Per request it records:

| Field | Meaning |
|---|---|
| `retrieval_ms` | query embedding, search, fusion (0 for No-RAG) |
| `generation_ms` | the Ollama call, wall clock |
| `e2e_ms` | retrieval + prompt construction + generation |
| `prompt_eval_s`, `eval_s` | prompt processing and token generation time reported by Ollama |
| `prompt_tokens`, `output_tokens` | token counts reported by Ollama |

Model loading and grading are not part of the response time. p95 is the value at position
`ceil(0.95 N)` of the sorted sample.

## External questions

As a reference, 28 questions that do not come from the corpus were run on the workstation with the same
models, configs, prompt and rubric (1,820 answers): 23 based on logs from real executions and 5 on
reconstructed logs. Their difficulty and origin differ from the main set, so the two are not compared
number to number.
