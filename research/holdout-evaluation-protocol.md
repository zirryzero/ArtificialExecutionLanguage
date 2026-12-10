# AXL Phase 2B — Independent Private Holdout Protocol (30 Generation + 30 Multi-Function Editing Tasks)

## 1. Contamination Rule: Zero Confidential Vectors in the Public Repository

Any task prompt, reference solution, or test vector committed to the public GitHub repository (`benchmarks/phase1/corpus_phase1.json`, `benchmarks/phase1/test_vectors.json`, `benchmarks/phase2b/multifn_edit_scaling.json`) is classified strictly as **public development / regression / fixed-corpus data** and **MUST NEVER** be treated as confidential holdout evidence.

## 2. Partitioning Hygiene

| Partition | Location | Visibility | Purpose |
|---|---|---|---|
| `phase0_published` (6 tasks) | `benchmarks/corpus.json` | Public | Continuity & Phase 0 reproducibility only; excluded from Phase 2 decision metrics. |
| `phase1_dev` (12 tasks) | `benchmarks/phase1/corpus_phase1.json` (dev subset) | Public | Prompt calibration (`C1`), few-shot tuning, harness debugging. |
| `phase1_public_regression` (43 `v0.1` + 11 exploratory) | `benchmarks/phase1/corpus_phase1.json` | Public | Deterministic CI parity checks (`214` `v0.1` vectors), tokenization lab, regression testing. |
| `phase2b_private_holdout` (**30 generation + 30 multi-function editing tasks**) | External private Git repo / encrypted archive loaded ONLY via `AXL_HOLDOUT_PATH` or `--holdout-file` | **Private (rejected if inside public repo)** | Confirmatory Phase 2 live model evaluation & syntax promotion decision. |

## 3. Private Holdout Bundle Schema (`axl-private-holdout-v2`)

The public blueprint [private_holdout_blueprint.json](private_holdout_blueprint.json) defines the **60-slot specification** (metadata and type/scale strata only — zero confidential prompts or vectors):

- **30 Generation Task Slots (`ph2_gen_01`..`ph2_gen_30`):**
  - `arithmetic` (5), `boolean_logic` (4), `conditionals` (4), `functions` (4), `recursion` (5), `string_processing` (3), `algorithmic_composition` (3), `error_handling` (2).
  - Every `int` task includes `i64` boundary vectors (`|x| > 2^53`, truncation toward zero on negative operands, and `R_ZERO` / `R_OVERFLOW` trap invariants where applicable).
- **30 Multi-Function Editing Task Slots (`ph2_edit_01`..`ph2_edit_30`):**
  - Distributed across module sizes: **10 functions** (8 tasks), **25 functions** (8 tasks), **50 functions** (7 tasks), and **100 functions** (7 tasks).
  - Covers 5 edit archetypes: `localized_body_bugfix`, `guard_branch_insertion`, `helper_call_reroute`, `signature_and_callsite_update`, and `overflow_or_trap_guard`.
  - Every task specifies base module, target edit instruction, `>=1` public regression example, and `>=4` disjoint confidential evaluation vectors (never exposed in repair prompts).

## 4. Automated Enforcement (`holdout.py`)

`validate_private_holdout_bundle()` and `load_external_holdout(..., validate_full_protocol=True)` in [holdout.py](../tools/benchmark/generation_framework/holdout.py) enforce:

1. `"visibility": "private_holdout"` required.
2. **Out-of-repo path gate (`is_path_inside_repo`):** refuses to load any private holdout file located inside the public Git repository directory tree.
3. **Minimum cardinality & scale coverage:** enforces `>=30` generation tasks, `>=30` multi-function edit tasks, and presence of all 4 scale tiers (`10`, `25`, `50`, `100` functions).
4. **Anti-contamination check:** verifies zero task-ID overlap with `benchmarks/phase1/corpus_phase1.json` and zero input overlap between `public_vectors` and `hidden_vectors`.
5. **Provenance without leakage:** `ExperimentManifest.holdout_sha256` records only the bundle's `SHA-256` digest; secret prompts and vectors are never written to `manifest.json`, `ledger.jsonl`, or `summary.json`.
6. **Seeded procedural vector synthesis:** `generate_procedural_holdout_vectors(task_id, seed)` adds fresh unseen inputs per run when `--eval-seed` is supplied.
