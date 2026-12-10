# AXL Phase 1B — Provider-Independent Generation Benchmark Framework Design

## Overview

Tokenization counts on a fixed corpus measure only source length, not total agentic effort. To measure whether AI agents **generate, verify, and repair correct software with less total computational effort** in AXL than in Python or Rust, Phase 1B delivers a hardened provider-independent generation benchmark framework under [tools/benchmark/generation_framework/](../tools/benchmark/generation_framework/).

### Strict Dataset & Execution-Status Separation (P0 #5)

All artifacts live in physically separated directories, and `aggregate_attempts()` raises `ValueError` if records with differing `execution_status` values are mixed:

| Artifact Directory | `execution_status` | Phase 1B State |
|---|---|---|
| `benchmarks/phase1/generation_framework/unexecuted/` | `unexecuted_pending_approval` | Frozen Phase 2 manifest ([phase2_unexecuted_manifest.json](../benchmarks/phase1/generation_framework/unexecuted/phase2_unexecuted_manifest.json)) |
| `benchmarks/phase1/generation_framework/simulated/` | `simulated_dry_run` | Zero-cost pipeline verification ([dryrun_simulated_summary.json](../benchmarks/phase1/generation_framework/simulated/dryrun_simulated_summary.json)); `latency_ms = null`, `reasoning_tokens = null`, `cost_usd = null`; AXL functional flags = `null` |
| `benchmarks/phase1/generation_framework/live/` | `live_measured` | **Empty** ([README.md](../benchmarks/phase1/generation_framework/live/README.md)) pending Codex `axl run`, private holdout, OS container sandbox, and budget sign-off |

## Architecture & Security Sandbox (P0 #1–#3)

- [sandbox.py](../tools/benchmark/generation_framework/sandbox.py):
  - **Zero in-process `exec()`** anywhere in `tools/benchmark/`.
  - **Credential stripping:** Wipes environment variables (`OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `USERPROFILE`, etc.) before spawning isolated child processes. Never trusts any environment variable as proof of kernel isolation.
  - **OS resource limits:**
    - **Linux approved backend (`bwrap` + `prlimit`):** `bwrap --unshare-all --new-session --die-with-parent` with read-only empty `/tmp` (mounted **before** `/work`) and read-only `/work` for execution (`--tmpfs /tmp` + `--bind /work` only for compilation), selective `--ro-bind` runtime paths, `--clearenv`, and `prlimit` (`--cpu`, `--as`, `--fsize`, `--nofile`, `--nproc`).
    - **Windows dev host (`dev_partial_isolation`, `approved_for_untrusted_live = False`):** Win32 `CreateProcessW(..., CREATE_SUSPENDED)` -> checked `AssignProcessToJobObject` (terminating on failure before first instruction) -> `ResumeThread`, enforcing CPU, memory, active-process limit, and kill-on-close, plus Python `sys.addaudithook` + safe `__import__` + removed `open`/`eval`/`exec`.
  - **Bounded I/O, threaded stdin, & wall-clock timeouts:** Concurrent daemon stdin writer prevents full-pipe deadlocks from bypassing `wall_timeout_s`; 4 KiB streaming readers kill runaway output immediately.
  - **Honest security boundary:** Native Rust binaries on Windows lack kernel network/FS namespaces; live Phase 2 untrusted runs enforce `SandboxConfig(require_approved_sandbox=True)` on Linux (`bwrap` + `prlimit`).
- [verifiers.py](../tools/benchmark/generation_framework/verifiers.py):
  - **Trusted parent-side oracle separation:** Candidate processes NEVER receive expected outputs and NEVER emit pass/fail verdicts (`"ok"`/`"ALL_PASS"`). Both Python and Rust emit raw typed JSON observations compared exclusively in the trusted parent.
  - **Python:** `py_compile` + isolated sandboxed observation + exact parent-side type, stdout, and trap validation.
  - **Rust:** BOTH compilation (`rustc --edition 2021 -C overflow-checks=on`, `#![forbid(unsafe_code)]`, compile-time macro pre-filter) AND execution run inside the isolated sandbox; parent validates exact return type, empty/exact stdout, and exact panic-payload trap classification (`R_ZERO`, `R_OVERFLOW`, `R_ASSERT` vs rejected `R_PANIC_OTHER`).
  - **AXL:** Pre-wired for Codex's coordinated `axl invoke` contract ([axl-invoke-contract.md](axl-invoke-contract.md)). Never fabricates functional pass flags from `axl check` or text matching; leaves `public_tests_passed = None` and `hidden_tests_passed = None` until verified runtime exists.
- [holdout.py](../tools/benchmark/generation_framework/holdout.py):
  - Loads external private holdout bundles outside this public repo (`AXL_HOLDOUT_PATH`) and provides seeded procedural vector generation (`AXL_EVAL_SEED`) including $>2^{53}$ and `i64::MIN / -1` boundary cases. See [holdout-evaluation-protocol.md](holdout-evaluation-protocol.md).
- [providers.py](../tools/benchmark/generation_framework/providers.py):
  - **Unfinished SDK disclosure (P1 #14):** `openai:gpt-4o` (`openai`), `google:gemini-2.5-pro` (`google-genai`), and `anthropic:claude-sonnet` (`anthropic`) are explicitly marked `sdk_integration_status = "unfinished_sdk_stub_phase2"`. They raise `PaidApiBlockedError` without BOTH `--approve-paid-api` AND `AXL_ALLOW_PAID_API=1`, and `NotImplementedError` even if approved until Phase 2 binds official SDKs.
  - `local:qwen2.5-coder` implements a zero-cost OpenAI-compatible HTTP client for local Ollama/vLLM/llama.cpp servers.
- [metrics.py](../tools/benchmark/generation_framework/metrics.py):
  - Strictly separates `output_code_tokens_total`, `attempt1_output_tokens_total`, `input_uncached_tokens_total`, `cached_input_tokens_total`, `reasoning_tokens_total`, `retry_input_tokens_total`, `retry_output_tokens_total`, and `tokens_per_solved` (plus paired task-level bootstrap 95% CIs over `10,000` resamples).

## Accounting for Python & Rust Training Familiarity Advantage

Four explicit manifest conditions (`FamiliarityCondition`) separate pretraining familiarity from intrinsic representation efficiency:
- `C0_natural_baseline`: Minimal syntax guide (1-shot) vs standard Python/Rust prompt.
- `C1_fewshot_calibrated`: Equal-budget few-shot examples from the `dev` split across all languages.
- `C2_repeated_cached`: Multi-task cached-prefix session amortizing guide tokens.
- `C3_familiarity_controlled`: Equal LoRA adaptation on a local open-weight model OR obfuscated/renamed control syntax.
