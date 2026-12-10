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
  - **Credential stripping:** Wipes environment variables (`OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `USERPROFILE`, etc.) before spawning isolated child processes.
  - **OS resource limits:**
    - Linux: `bubblewrap` (`bwrap --unshare-all --die-with-parent --ro-bind ... --tmpfs /tmp --clearenv`) or `resource.setrlimit` (`RLIMIT_AS`, `RLIMIT_CPU`, `RLIMIT_FSIZE=0`, `RLIMIT_NOFILE=32`).
    - Windows dev host: Win32 Job Objects (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, `JOB_OBJECT_LIMIT_ACTIVE_PROCESS=1`, `JOB_OBJECT_LIMIT_PROCESS_MEMORY`, `JOB_OBJECT_LIMIT_JOB_MEMORY`, `JOB_OBJECT_LIMIT_JOB_TIME`) + Python `sys.addaudithook` blocking `open()`, `socket.*`, `subprocess.*`, `os.*`, `ctypes.*`, and non-allowlisted imports.
  - **Bounded I/O & wall-clock timeouts:** Incremental 4 KiB readers terminate processes exceeding `max_output_bytes` or `wall_timeout_s`.
  - **Honest security boundary:** Native Rust binaries on Windows lack kernel network/FS namespaces without a container/VM; therefore `SandboxConfig(require_os_container=True)` is enforced in the Phase 2 manifest to fail closed unless Linux `bwrap` or a `--network=none --read-only` container is active.
- [verifiers.py](../tools/benchmark/generation_framework/verifiers.py):
  - **Python:** `py_compile` + isolated sandboxed execution on public and evaluation vectors.
  - **Rust:** Compiles candidate via `rustc --edition 2021 -C overflow-checks=on`, generates task-specific Rust drivers calling `entry_fn` directly, and executes public & evaluation drivers inside the sandbox. **Zero textual equality comparison against reference solutions.**
  - **AXL:** Never derives `public_tests_passed` or `hidden_tests_passed` from `axl check` or text comparison. `axl check` may only populate `syntax_valid` / `semantic_valid`; functional test flags remain `None` (`null`) until Codex's verified `axl run` executes all applicable vectors.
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
