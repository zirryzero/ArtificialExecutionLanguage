# AXL — Phase 1 & Phase 1B Research & Benchmark Engineering Report (Gemini)

- **Branch:** `gemini/phase-1-research` (independent Git worktree; `main` untouched)
- **Role:** Research, Benchmark, Tooling, and Independent Verification Engineer
- **Ownership compliance:** Zero modifications to `src/`, `Cargo.toml`, `docs/spec.md`, `docs/grammar.ebnf`, `docs/decisions.md`, or Phase 0 files (`benchmarks/corpus.json`, `benchmarks/results.json`, `benchmarks/measure.mjs`, `benchmarks/package*.json`).
- **Paid API calls executed:** `0` (`generation.* = null` in all empirical datasets; live LLM experiments remain `unexecuted_pending_approval`).
- **No definitive syntax selected:** Final selection awaits Phase 2 live model generation trials.

---

## 1. Phase 1B Lead Architect Review Fixes (Audit Checklist)

All 14 items from the Lead Architect's review of commit `370ff13` have been addressed:

| # | Priority | Issue | Phase 1B Resolution & Evidence |
|---|---|---|---|
| 1 | **P0** | Replace in-process Python `exec()` with isolated execution | Removed **all** in-process `exec()` across `verifiers.py`, `corpus_builder.py`, and `primitives_lab.py`. Implemented [sandbox.py](../../tools/benchmark/generation_framework/sandbox.py) enforcing stripped credentials, Win32 Job Objects (memory/CPU/active-process/tree-kill) / Linux `bwrap`+`rlimit`, `sys.addaudithook` + safe `__import__` + removed `open`/`eval`/`exec`, bounded output caps, and wall-clock timeouts. Added `require_os_container=True` fail-closed guard for Phase 2 live untrusted code. |
| 2 | **P0** | Implement actual Rust functional evaluation via task-specific drivers (no text equality) | Replaced reference string matching in [verifiers.py](../../tools/benchmark/generation_framework/verifiers.py) with generated task-specific Rust drivers compiled via `rustc --edition 2021 -C overflow-checks=on` and executed inside the sandbox separately for public & evaluation vectors. |
| 3 | **P0** | Remove AXL functional pass flags derived from `axl check` | `verify_axl` now sets ONLY `syntax_valid` / `semantic_valid` when `AXL_BIN` runs `axl check`, and leaves `public_tests_passed = None`, `hidden_tests_passed = None` until a verified AXL runtime executes all applicable vectors. `metrics.py` preserves `None` (`null`) rather than coercing to `False`/`0`. |
| 4 | **P0** | Add regression tests for wrong programs, alternative implementations, and infinite loops | Added 13 automated tests in [test_phase1_suite.py](../../tools/benchmark/test_phase1_suite.py) verifying both Python and Rust verifiers reject hardcoded/wrong code, accept alternative iterative implementations, safely kill infinite loops (`timed_out=True`), and block FS/network/credential/output abuse. |
| 5 | **P0** | Strictly separate simulated, unexecuted, and live-measured results | Partitioned `benchmarks/phase1/generation_framework/` into `unexecuted/`, `simulated/`, and `live/` (empty in Phase 1B); removed old flat files; `aggregate_attempts()` now raises `ValueError` on mixed `execution_status` inputs. |
| 6 | **P1** | Replace float division `int(a/b)` in Python with exact truncation; add `i64` boundary & overflow vectors | Replaced all `int(.../...)` with exact integer `tdiv(a,b)` in [corpus_builder.py](../../tools/benchmark/corpus_builder.py); added $>2^{53}$, `i64::MAX`, `i64::MIN`, and `R_OVERFLOW` (`i64::MIN / -1`) vectors verified across Python, Rust (`-C overflow-checks=on`), and AXL evaluator (`260/260` Python, `260/260` Rust, `214/214` AXL). |
| 7 | **P1** | Validate experimental representations via parse/lower round-trips | Built independent 8-surface parser validator [roundtrip_validator.py](../../tools/benchmark/roundtrip_validator.py) (`infija`, `arbol`, `prefija`, `posfija`, `filas`, `exp04`, `exp05`, `exp07`). Caught and fixed 15 right-associativity mismatches in 3 tasks; now **`43 × 8 = 344` parses with `0` AST mismatches** ([roundtrip_validation.json](../../benchmarks/phase1/roundtrip_validation.json)). Production Rust frontend round-trips remain gated on Codex. |
| 8 | **P1** | Define independent held-out evaluation corpus | Reclassified committed `test_vectors.json` as `public_repository_regression_not_confidential_holdout`; added out-of-repo private holdout loader + seeded procedural boundary generator ([holdout.py](../../tools/benchmark/generation_framework/holdout.py), [holdout-evaluation-protocol.md](../../research/holdout-evaluation-protocol.md)). |
| 9 | **P1** | Report output-token savings separately from input, reasoning, retry, and solved-task costs | Added `separated_cost_o200k` in `tokenization_summary.json` and `token_breakdown` (`output_code`, `attempt1_output`, `input_uncached`, `input_cached`, `reasoning`, `retry_input`, `retry_output`) in `metrics.py`. |
| 10 | **P1** | Compare structural patches against localized textual edits under equivalent context | Added `matched_context_edit_comparison` in `tokenization_lab.py` comparing `full_fn_rewrite`, `localized_fn_replace`, `search_replace_hunk`, `unified_diff_hunk`, and `exp10_structural_patch` under identical base+instruction context and format guides. |
| 11 | **P1** | Pin Python dependencies & reproducible setup | Added [requirements.lock.txt](../../tools/benchmark/requirements.lock.txt) (exact `==` pins) and [tools/benchmark/README.md](../../tools/benchmark/README.md). |
| 12 | **P1** | Add automated benchmark-tooling CI in coordination with Lead Architect | Added local CI entrypoint [run_ci.py](../../tools/benchmark/ci/run_ci.py) and ready-to-adopt workflow template [proposed-github-workflow.yml](../../tools/benchmark/ci/proposed-github-workflow.yml) (placed inside `tools/benchmark/ci/` to stay strictly within ownership boundaries until Lead Architect promotes it to `.github/workflows/`). |
| 13 | **P1** | Verify existing tokenization results & preserve previous artifacts | Preserved Phase 0 untouched (`node benchmarks/measure.mjs --verify` passes) and archived Phase 1A summary at [phase1a_tokenization_summary.json](../../benchmarks/phase1/archive/phase1a_tokenization_summary.json) with explicit `phase1a_vs_phase1b_delta`. |
| 14 | **P1** | Document unfinished provider SDK integrations & block paid calls | Marked OpenAI (`openai`), Gemini (`google-genai`), and Anthropic (`anthropic`) adapters `unfinished_sdk_stub_phase2`; verified `PaidApiBlockedError` without dual opt-in and `NotImplementedError` even with dual opt-in until Phase 2. |

### Architectural Decisions Recorded

- **Promoted experimental frontend candidates:** `exp05_tokenizer_aware_ops`, `exp04_type_inferred`, and `exp07_fixed_arity_prefix` (for Phase 2 live trials alongside Phase 0 `infija` and `arbol`).
- **Approved frontend feature:** Implicit entry points (normalized in frontend without altering semantic IR).
- **Not adopted as mandatory syntax:** Numeric or sigil-based identifiers (`$0`, `f0`, `_0`).
- **Kept as future primitive candidates:** `ASSERT` and `MATCH` (collection primitives deferred pending `list<T>` / `Option<T>` design).
- **Semantic core untouched:** Zero edits to `src/`, `Cargo.toml`, or core specifications.

---

## 2. Actual Commands & Test Evidence Executed

All verification commands executed inside worktree `ArtificialExecutionLanguage-gemini-phase-1`:

```powershell
# Single automated CI command covering Phase 0, Phase 1B parity, 8-surface round-trip, pytest & Cargo:
Set-Location tools\benchmark
.\.venv\Scripts\python.exe ci\run_ci.py

# Multi-provider tokenization lab & generation framework planner/dry-run:
.\.venv\Scripts\python.exe tokenization_lab.py
.\.venv\Scripts\python.exe generation_framework\runner.py --plan-only --dry-run-sim
```

### Observed Verification Results

- **Phase 0 Node `--verify`:** Exit `0` (`126/126` identical to `benchmarks/results.json`).
- **Phase 0 independent Python `tiktoken 0.14.0`:** `126/126` checked, `0` discrepancies; Python `6/6` and Rust `6/6` match `expected_stdout`; `o200k_base` `infija` implicit entry confirmed `124 -> 100` (`-24`, `-19.35%`; `posfija` `124 -> 101`, `filas` `299 -> 281` due to BPE `=root` / `="` boundary merges).
- **Phase 1B 54-task corpus parity (isolated sandbox, `-C overflow-checks=on`):** Python **`260/260`**, Rust **`260/260`**, AXL v0.1 evaluator **`214/214`**.
- **11 semantic primitive references (isolated sandbox):** Python **`23/23`**, Rust **`23/23`**.
- **8-surface independent AST round-trip parser:** **`344/344` parses (`43` executable tasks × `8` surfaces), `0` mismatches**.
- **Pytest regression & sandbox suite (`test_phase1_suite.py`):** **`13/13` passed** (verifying wrong/hardcoded rejection, alternative iterative pass, infinite-loop kill in both Python and Rust, FS/network/credential/output-flood blocking, AXL `None` functional flags even with mock `axl check`, mixed-status rejection, and dual paid-API block).
- **Rust workspace checks:** `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test` all **passed**.

---

## 3. Separated Token Cost Measurements (Fixed Corpus, `o200k_base`)

Per **P1 #9**, fixed-corpus **source output tokens** are strictly separated from input guide/prompt tokens, while unmeasured live metrics remain `null`.

| Variant | Status | Source Output Total (54) | Source Output Avg | Input Guide | Avg Task Prompt | Reasoning | Retry | Total / Solved |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **`exp05_tokenizer_aware_ops`** | **Promoted** | **1,691** | **31.31** | 43 | 38.13 | `null` | `null` | `null` |
| **`exp04_type_inferred`** | **Promoted** | **1,775** | **32.87** | 55 | 38.13 | `null` | `null` | `null` |
| **`exp07_fixed_arity_prefix`** | **Promoted** | **1,824** | **33.78** | 42 | 38.13 | `null` | `null` | `null` |
| `exp01_implicit_entry` | Approved feature | 2,036 | 37.70 | 94 | 38.13 | `null` | `null` | `null` |
| `infija` | Phase 0 control | 2,252 | 41.70 | 97 | 38.13 | `null` | `null` | `null` |
| `arbol` | Phase 0 control | 2,723 | 50.43 | 92 | 38.13 | `null` | `null` | `null` |
| `python` (Phase 1B exact `tdiv`) | Baseline | 2,288 | 42.37 | 29 | 38.13 | `null` | `null` | `null` |
| `python` (Phase 1A approx `int(a/b)`) | Archived baseline | 2,012 | 37.26 | 29 | 38.13 | `null` | `null` | `null` |
| `rust` | Baseline | 2,897 | 53.65 | 29 | 38.13 | `null` | `null` | `null` |

- **Source-output savings (`exp05` on `o200k_base`):** `-26.1%` vs. Phase 1B exact-truncation Python (`2,288`), `-16.0%` vs. archived Phase 1A approximate Python (`2,012`), `-41.6%` vs. Rust (`2,897`).
- **Multi-provider split (9 tokenizers, `7,776` observations):** `exp05` ranks #1 on all 4 modern 100k–200k BPE tokenizers (`o200k_base`, `cl100k_base`, `Qwen2.5-Coder`, `DeepSeek-V3`), while `exp07` ranks #1 on all 4 smaller 32k–65k tokenizers (`p50k_base`, `StarCoder2`, `CodeLlama`, `Anthropic legacy v2`). `565` bytes-vs-tokens non-monotonic pairs confirm shorter UTF-8 (`exp09` `3,074 B`) can cost more tokens (`1,881`) than `exp05` (`3,695 B`, `1,691` tokens).

---

## 4. Matched-Context Edit Comparison (P1 #10, 5 Edit Tasks, `o200k_base`)

Under identical `base_fn_only` + edit-instruction input context, **localized nominal-ID function replacement** outperforms both `exp10_structural_patch` and textual diff hunks on 1–2 function modules:

| Base Language | Strategy | Input (Base+Instr) | Format Guide | Output Tokens | Cold Total (5) | Repeated-Cached Total |
|---|---|---:|---:|---:|---:|---:|
| **`exp05`** | **`localized_fn_replace`** | **160** | **15** | **70** | **305** | **245** |
| `exp04` | `localized_fn_replace` | 161 | 15 | 75 | 311 | 251 |
| `exp07` | `localized_fn_replace` | 170 | 15 | 81 | 326 | 266 |
| `infija` | `localized_fn_replace` | 183 | 15 | 95 | 353 | 293 |
| `exp05` | `exp10_structural_patch` | 160 | 60 | 85 | 545 | 305 |
| `infija` | `exp10_structural_patch` | 183 | 60 | 85 | 568 | 328 |
| `python` | `localized_fn_replace` | 213 | 15 | 105 | 393 | 333 |
| `rust` | `localized_fn_replace` | 214 | 15 | 122 | 411 | 351 |
| `exp05` | `search_replace_hunk` | 160 | 27 | 150 | 445 | 337 |
| `python` | `search_replace_hunk` | 213 | 27 | 189 | 537 | 429 |
| `rust` | `search_replace_hunk` | 214 | 27 | 245 | 594 | 486 |
| `exp05` | `unified_diff_hunk` | 160 | 26 | 176 | 466 | 362 |
| `python` | `unified_diff_hunk` | 213 | 26 | 213 | 556 | 452 |
| `rust` | `unified_diff_hunk` | 214 | 26 | 275 | 619 | 515 |

---

## 5. Limitations & Remaining Blockers Before Phase 2 Live Trials

1. **AXL runtime blocker (Codex dependency):** `verify_axl` cannot measure `public_tests_passed` or `hidden_tests_passed` until Codex delivers verified `axl check` + `axl run` support for `infija`, `arbol`, and promoted experimental frontends (`exp05`, `exp04`, `exp07`) with parameterized vector execution.
2. **Production round-trip equivalence blocker:** Our `344`-parse round-trip validation runs in Python research tooling; production compiler round-trip proof (`parse -> lower -> type-check -> verify -> canonical IR`) awaits Codex's Rust frontends.
3. **OS container sandbox requirement for live untrusted LLM code:** On a Windows dev host, Win32 Job Objects enforce memory/CPU/process/tree-kill limits and Python audit hooks block FS/network/credentials for Python, but native Rust binaries lack kernel network/FS namespaces without a Linux `bwrap` or `--network=none --read-only` container. Phase 2 live runs enforce `require_os_container=True` on Linux/container runners.
4. **Private holdout authoring blocker:** Public repository vectors are regression checks only. Before running confirmatory Phase 2 evaluations, an external private holdout bundle (`>=30` generation + `>=30` multi-function edit tasks) must be authored outside the public repository and loaded via `AXL_HOLDOUT_PATH`.
5. **Unfinished remote provider SDKs & proprietary tokenizers:** `openai`, `google-genai`, and `anthropic` SDK transports are intentionally stubbed until Phase 2 budget sign-off; local tokenizers for Claude 3+ and Gemini 1.5/2.0/2.5 remain proprietary (`anthropic_legacy_claude2` covers Claude 1/2 only; `google_flan_t5_sp` is an open 32k Unigram baseline with `20.89%` round-trip fidelity).
6. **CI workflow promotion (coordination with Lead Architect):** [proposed-github-workflow.yml](../../tools/benchmark/ci/proposed-github-workflow.yml) is ready for promotion into `.github/workflows/benchmark-tooling.yml` upon Lead Architect approval (not placed in `.github/` directly to respect Phase 1 ownership boundaries).

---

## 6. Files Created / Updated on `gemini/phase-1-research`

All files remain strictly inside `benchmarks/`, `research/`, `docs/research/`, and `tools/benchmark/`:

- **Benchmarks:**
  - `benchmarks/phase1/phase0_verification.json`
  - `benchmarks/phase1/corpus_phase1.json`
  - `benchmarks/phase1/test_vectors.json`
  - `benchmarks/phase1/corpus_verification.json`
  - `benchmarks/phase1/roundtrip_validation.json`
  - `benchmarks/phase1/tokenization_results.json`
  - `benchmarks/phase1/tokenization_summary.json`
  - `benchmarks/phase1/archive/phase1a_tokenization_summary.json`
  - `benchmarks/phase1/generation_framework/unexecuted/phase2_unexecuted_manifest.json`
  - `benchmarks/phase1/generation_framework/simulated/dryrun_simulated_ledger.jsonl`
  - `benchmarks/phase1/generation_framework/simulated/dryrun_simulated_summary.json`
  - `benchmarks/phase1/generation_framework/live/README.md`
- **Research & Report:**
  - `docs/research/phase-1-gemini-report.md`
  - `research/experimental-representations.md`
  - `research/semantic-primitives-proposals.md`
  - `research/semantic_primitives.json`
  - `research/generation-benchmark-design.md`
  - `research/holdout-evaluation-protocol.md`
- **Benchmark Tooling & CI:**
  - `tools/benchmark/README.md`
  - `tools/benchmark/requirements.lock.txt`
  - `tools/benchmark/.gitignore`
  - `tools/benchmark/package.json` & `tools/benchmark/package-lock.json`
  - `tools/benchmark/anthropic_worker.mjs`
  - `tools/benchmark/verify_phase0.py`
  - `tools/benchmark/axl_ir.py`
  - `tools/benchmark/corpus_builder.py`
  - `tools/benchmark/primitives_lab.py`
  - `tools/benchmark/roundtrip_validator.py`
  - `tools/benchmark/tokenization_lab.py`
  - `tools/benchmark/test_phase1_suite.py`
  - `tools/benchmark/ci/run_ci.py`
  - `tools/benchmark/ci/proposed-github-workflow.yml`
  - `tools/benchmark/generation_framework/{__init__,schemas,sandbox,providers,verifiers,holdout,metrics,runner}.py`
