# AXL Phase 1B — Independent Held-Out Evaluation Protocol

## Why Public Repository Vectors Are NOT Confidential Holdout Data

Any task prompts or test vectors committed to the public GitHub repository (`benchmarks/phase1/corpus_phase1.json`, `benchmarks/phase1/test_vectors.json`) are visible to:
1. Future LLM pretraining / web crawls (risk of data contamination).
2. Coding agents or researchers inspecting the repository during development.

Therefore, Phase 1B explicitly reclassifies all committed Phase 1 vectors as **public development & regression vectors** (`"visibility": "public_repository_regression_not_confidential_holdout"`), and defines a two-tier independent holdout protocol for Phase 2 live model evaluations.

## Partitioning Hygiene

| Partition | Location | Visibility | Purpose |
|---|---|---|---|
| `phase0_published` (6 tasks) | `benchmarks/corpus.json` | Public | Continuity & Phase 0 reproducibility only; **excluded** from Phase 2 decision metrics (`docs/plan.md`). |
| `phase1_dev` (12 tasks) | `benchmarks/phase1/corpus_phase1.json` (first 12 tasks / `dev` subset) | Public | Prompt engineering, few-shot calibration (`C1`), and harness debugging. |
| `phase1_public_regression` (42 tasks) | `benchmarks/phase1/corpus_phase1.json` | Public | Deterministic CI parity checks, tokenization lab, and regression testing. |
| `phase2_private_holdout` (≥30 generation + ≥30 edit tasks) | External private repository or encrypted archive loaded at runtime via `AXL_HOLDOUT_PATH` | **Private (never committed to public repo)** | Confirmatory Phase 2 decision benchmark for syntax promotion. |

## Runtime Mechanisms Implemented in Phase 1B

1. **Out-of-Repo Private Holdout Loader ([holdout.py](../tools/benchmark/generation_framework/holdout.py)):**
   - `load_external_holdout(path)` reads a private JSON bundle from `AXL_HOLDOUT_PATH` (or `--holdout-file`), verifies `"visibility": "private_holdout"`, and records only its `SHA-256` digest in `ExperimentManifest.holdout_sha256` without ever logging private test cases into public artifacts.
2. **Seeded Procedural Vector Generation (`generate_procedural_holdout_vectors`):**
   - Given a private evaluation-run seed (`AXL_EVAL_SEED`), deterministically synthesizes unseen random + `i64` boundary inputs (including values $> 2^{53}$ and `i64::MIN / -1`) at evaluation time, preventing hardcoded-constant gaming even on known task specifications.
3. **Repair Prompt Isolation:**
   - Verified by automated pytest (`test_repair_prompt_never_leaks_hidden_vectors`): repair feedback only exposes syntax/semantic diagnostics and the single public example failure, never revealing extended or private holdout vectors.
