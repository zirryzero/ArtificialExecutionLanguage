# Local-model pilot

[English](../en/live-pilot.md) · [Español](../es/live-pilot.md) · [Documentation](README.md) · [AXL](../../README.md)

Status: the tool is implemented and tested against a mock server. **There are no results from any real model yet.**

The pilot answers one question before a larger study: given a short, equivalent guide, does a real model write correct AXL, and with how many tokens compared with Python?

## Run

Requires Linux or WSL2 with bubblewrap, the [lab environment](../../tools/benchmark/README.md) and a local server (Ollama, llama.cpp or vLLM). The Python virtual environment cannot live inside `/tmp`, because the sandbox hides that directory. There are no paid calls.

~~~sh
cargo build --locked --release --bin axl
export AXL_BIN="$PWD/target/release/axl"
cd tools/benchmark

# Plan only: does not call the model
.venv/bin/python -m generation_framework.pilot --model qwen2.5-coder:7b --out-dir ../../../axl-pilot-plan

# Live run
.venv/bin/python -m generation_framework.pilot --model qwen2.5-coder:7b --out-dir ../../../axl-pilot --execute-live
~~~

There are 14 tasks in three languages (`exp05`, `infija` and Python): between 42 and 126 calls, depending on retries. If interrupted, repeat the command with `--resume`. The result is in `report.md`, and every attempt in `ledger.jsonl`.

## Design

- **Equivalent guides.** All three languages get the same four examples, which are not corpus tasks. The tests compile and run them.
- **Entry point.** AXL rejects a program without an entry (`N_ENTRY`) and Python does not need one. The guide explains it and those tokens count against AXL.
- **Verifier canaries.** Before and after generation, a correct program must pass and an incorrect one must fail in each language. A sandbox failure therefore stops the pilot instead of being counted as a model error.
- **One replica at temperature 0.** Repeating it would duplicate data without adding evidence.
- **Excluded tasks.** `semantic_modifications` describes changes to a program that the generation prompt does not include.

## Reading rule

It is fixed in code before any result exists. It compares with Python, by task, using 95% bootstrap intervals:

| Reading | Condition |
|---|---|
| Incomplete | Tasks or token counts are missing |
| Model too weak | Neither language reaches half the tasks |
| Less correct | The whole success interval is below Python |
| Inconclusive | A success drop of more than 10 points cannot be ruled out |
| Worth a larger study | Similar success and the whole output-token interval below Python |
| No saving shown | Similar success, no clear output-token saving |

## Limits

It uses public tasks, one model and 14 tasks: it is exploratory and does not prove superiority. It measures small functions, not node-level repair or data microtasks. With so few tasks, an inconclusive result is likely. Confirmation needs the [holdout protocol](../../research/holdout-evaluation-protocol.md).
