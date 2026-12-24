# Data license and attribution

The code in this repository is under the MIT license (see `LICENSE`). The data is covered by the terms below.

## Results

`results/` (model answers, timings, scores, tables) and `docs/figures/` are released under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), with the two exceptions below. They follow
from the licenses of the models that produced the answers.

**EXAONE 3.5 7.8B** (LG AI Research, EXAONE AI Model License Agreement 1.1 - NC). Under this license the
output of the model remains the property of the licensor and may be used and distributed for research
purposes only. The answers in `results/answers/*/*/exaone3.5_7.8b.jsonl.gz` and
`results/external/answers/exaone3.5_7.8b.jsonl.gz` are therefore not covered by CC BY 4.0. They are
provided for research use under the terms of that license: no commercial use, and no use to develop or
improve other models.

**Qwen2.5-Coder 3B** (Alibaba Cloud, Qwen Research License Agreement). The model is licensed for
non-commercial use, meaning research or evaluation. Its license also asks anyone who uses its outputs to
train or improve a model that is distributed to display "Built with Qwen". Keep that in mind when
reusing the answers in `qwen2.5-coder_3b.jsonl.gz`.

### Model licenses

As distributed in the Ollama library at the time of the runs. The weights are not part of this repository.

| Model | License |
|---|---|
| Ministral 3 8B, Ministral 3 3B | Apache 2.0 |
| Granite 4.2 8B, Granite 4.0 Micro-H 3B | Apache 2.0 |
| Qwen3 8B, Qwen3 4B, Qwen3.5 4B, Qwen2.5-Coder 7B | Apache 2.0 |
| Phi-4-mini 3.8B | MIT |
| Gemma 3n E4B, Gemma 3 4B | Gemma Terms of Use |
| EXAONE 3.5 7.8B | EXAONE AI Model License Agreement 1.1 - NC (research only) |
| Qwen2.5-Coder 3B | Qwen Research License Agreement (non-commercial) |

## Case records and questions derived from public posts

`data/corpus/records.jsonl`, `data/corpus/records_checked.jsonl` and `data/questions/eval50.jsonl` are
derived from public posts. A record is a
structured summary of one post (situation, root cause, fix) together with the quoted diagnostic and a
link to the source in `evidence.url`; a question carries the link in `source_url`.

**Stack Overflow and other Stack Exchange sites.** User contributions are licensed under CC BY-SA
(version 2.5, 3.0 or 4.0 depending on the date of the post). Records and questions derived from them
are adaptations and are shared under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
Attribution is given by the source URL of each record, which leads to the original question, its
authors and its license notice.

**GitHub issues and GCC Bugzilla.** These posts are public but carry no uniform open license. The
records contain a summary and short quoted diagnostics, with a link to the original issue or bug
report, and are provided for research and reference. The original text belongs to its authors.

The files of the corpus check (`data/corpus/check_*.jsonl`) hold record ids and verdicts only and are
released under CC BY 4.0.

`data/questions/external28.jsonl` does not come from public posts. Its questions were written for this
study from build and run logs and are released under CC BY 4.0.

If you are the author of a source post and want the record derived from it removed, please open an issue.

## Thesis

`docs/thesis.pdf` is copyrighted by its author. It is included for reading and is not covered by the
licenses above.

## Not included

The raw collected posts and the model weights are not part of this repository.
