# AXL Phase 1 — Provider-Independent Generation Benchmark Framework Design

## Overview

Tokenization counts on a fixed corpus measure only one dimension of AI-first language design. To test whether AI agents actually **generate, verify, and repair correct software with less total computational effort** in AXL than in Python or Rust, Phase 1 delivers a complete provider-independent generation benchmark framework under [tools/benchmark/generation_framework/](../tools/benchmark/generation_framework/).

**Strict execution transparency:**

| Experiment Class | Status in Phase 1 | Artifacts |
|---|---|---|
| Fixed-corpus multi-provider tokenization (`7,776` observations) | **Implemented & Measured** | [tokenization_results.json](../benchmarks/phase1/tokenization_results.json), [tokenization_summary.json](../benchmarks/phase1/tokenization_summary.json) |
| Cross-language reference execution parity (`250` Python, `250` Rust, `206` AXL v0.1 vectors) | **Implemented & Measured** | [corpus_verification.json](../benchmarks/phase1/corpus_verification.json), [test_vectors.json](../benchmarks/phase1/test_vectors.json) |
| End-to-end generation harness validation (`SimulatedDryRunAdapter`, 12 tasks × 7 variants × 2 context modes) | **Simulated Dry-Run ONLY** (zero real LLM calls; `latency_ms = null`, `cost_usd = null`) | [dryrun_simulated_ledger.jsonl](../benchmarks/phase1/generation_framework/dryrun_simulated_ledger.jsonl), [dryrun_simulated_summary.json](../benchmarks/phase1/generation_framework/dryrun_simulated_summary.json) |
| Live GPT / Gemini / Claude / local model benchmark | **Unexecuted (Pending Approval & Codex `axl` CLI)** | [phase2_unexecuted_manifest.json](../benchmarks/phase1/generation_framework/phase2_unexecuted_manifest.json) |

No paid API calls were executed during Phase 1. All remote adapters (`OpenAI`, `Gemini`, `Anthropic`) enforce a dual guardrail (`--approve-paid-api` CLI flag **and** `AXL_ALLOW_PAID_API=1` environment variable), raising `PaidApiBlockedError` otherwise (verified by automated pytest).

## Architecture

- [schemas.py](../tools/benchmark/generation_framework/schemas.py): Frozen `ExperimentManifest`, per-attempt JSONL `AttemptRecord` (aligned with `docs/plan.md` Section 4), `ModelRateCard` with dated pricing and cached-input pricing, `ExecutionStatus`, `ContextMode`, and `FamiliarityCondition`. Every unmeasured field serializes as JSON `null`.
- [providers.py](../tools/benchmark/generation_framework/providers.py): Abstract `ModelProviderAdapter` with guarded stubs for GPT (`openai:gpt-4o`), Gemini (`google:gemini-2.5-pro`), Claude (`anthropic:claude-sonnet`), a zero-cost `LocalOpenAICompatibleAdapter` (Ollama / vLLM / llama.cpp), and `SimulatedDryRunAdapter` for deterministic CI verification.
- [verifiers.py](../tools/benchmark/generation_framework/verifiers.py): Pluggable language verifiers:
  - Python: `py_compile` syntax gate + isolated execution on public & hidden test vectors.
  - Rust: `rustc --edition 2021` syntax + borrow/type verification + binary oracle.
  - AXL: External `AXL_BIN` hook invoking Codex's `axl check` / `axl run` once ready, with offline structural sanity checking for Phase 1 dry-runs.
  - **Information isolation:** Repair feedback passes ONLY syntax/semantic diagnostics and the public test failure; hidden test vectors are strictly excluded from repair prompts (verified by pytest).
- [metrics.py](../tools/benchmark/generation_framework/metrics.py): Computes all 8 Section 7 metrics + paired task-level bootstrap 95% confidence intervals (`10,000` resamples, fixed seed `20260101`, matching `docs/plan.md` Section 7).
- [runner.py](../tools/benchmark/generation_framework/runner.py): Randomized variant ordering per task, 1 initial attempt + up to 2 repair attempts (`max_attempts = 3`), JSONL ledger output, and manifest freezing.

## Eight Measured Metrics

1. **Generation latency:** Median and p95 end-to-end wall-clock time (including retries and verification), plus per-attempt `ttft_ms` and `latency_ms` when exposed by the provider (`null` when unmeasured).
2. **Input and output tokens:** Prompt tokens, cached input tokens, and output tokens summed across all attempts (including failures), plus `tokens_per_solved` and `uncached_plus_output_per_solved`.
3. **First-attempt correctness:** Fraction of task-replicas passing 100% of hidden tests on attempt 1 (`pass@1`).
4. **Syntax validity:** Fraction of attempt-1 generations passing parser / `py_compile` / `rustc` syntax stage.
5. **Semantic validity:** Fraction of attempt-1 generations passing static type/scope/borrow verification (noting Python's lack of static typing transparently).
6. **Functional test success:** Fraction passing 100% of hidden tests within `max_attempts = 3` (`pass@3`).
7. **Correction attempts:** Mean repair retries per initiated task-replica (`(total_attempts - episodes) / episodes`), plus exhaustion rate.
8. **Total task completion cost:** Tokens per solved task-replica and dated USD cost per solved task-replica (`null` for local models or unpriced runs).

## Accounting for Python & Rust Training Familiarity Advantage

Frontier LLMs have been pretrained on hundreds of billions of Python and Rust tokens and **zero** AXL tokens. A naive zero-shot comparison conflates *syntax/representation efficiency* with *pretraining memorization*. The framework controls for this via four explicit manifest conditions (`FamiliarityCondition`):

| Condition | Description | What It Measures |
|---|---|---|
| `C0_natural_baseline` | Minimal syntax guide (1-shot example) for AXL vs standard prompt for Python/Rust | Practical out-of-the-box cost today without adaptation |
| `C1_fewshot_calibrated` | Equal-budget few-shot examples (3–5 `dev`-split tasks) provided across AXL, Python, and Rust | Short-context in-context learning gap |
| `C2_repeated_cached` | Multi-task session with prompt caching (`repeated_context`), amortizing the AXL guide across $N$ tasks | Steady-state agentic coding workflow cost |
| `C3_familiarity_controlled` | Controlled familiarity comparison: (a) local open-weight model LoRA-adapted equally on AXL/Python/Rust `dev` pairs, OR (b) syntax-renamed Python/Rust control | Isolates intrinsic language representation efficiency from pretraining exposure |

## Cold-Context vs Repeated-Context Break-Even Analysis (Measured from Fixed Corpus, `o200k_base`)

Because AXL requires an explicit syntax guide in cold-context prompts (`41–97` tokens) while Python/Rust need only a brief task framing (`29` tokens), AXL loses on single cold-context tasks unless the output savings exceed the extra guide tokens:

| Variant | Guide Tokens | Avg Output / Task | Cold Total / Task | Repeated (54-task Amortized) / Task | Break-Even Tasks vs Python | Break-Even Tasks vs Rust |
|---|---:|---:|---:|---:|---:|---:|
| `infija` (Phase 0) | 97 | 41.70 | 176.83 | 81.63 | Never (output > Python) | 5.7 tasks |
| `exp01_implicit_entry` | 94 | 37.70 | 169.83 | 77.57 | Never (output +0.44 > Python) | 4.1 tasks |
| `exp04_type_inferred` | 55 | 32.87 | 126.00 | 72.02 | **5.9 tasks** | **1.3 tasks** |
| **`exp05_tokenizer_aware_ops`** | **43** | **31.31** | **112.44** | **70.24** | **2.4 tasks** | **0.6 tasks** |
| `exp07_fixed_arity_prefix` | 42 | 33.78 | 113.91 | 72.69 | **3.7 tasks** | **0.7 tasks** |
| `exp09_context_dependent` | 58 | 34.83 | 130.96 | 74.04 | 12.0 tasks | 1.5 tasks |
| `python` (baseline) | 29 | 37.26 | 104.39 | 75.93 | — | 0.0 tasks |
| `rust` (baseline) | 29 | 53.65 | 120.78 | 92.31 | Never | — |

**Key takeaway:** Under `exp05_tokenizer_aware_ops`, the extra 14 guide tokens vs Python are repaid in just **2.4 tasks** (and vs Rust in **<1 task** even in cold context!), assuming equal retry rates. Phase 2 live generation tests will determine whether real retry rates preserve or erode that margin.
