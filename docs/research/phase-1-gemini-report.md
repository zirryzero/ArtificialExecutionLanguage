# AXL — Phase 1 & Phase 1B Research & Benchmark Engineering Report (Gemini)

- **Branch:** `gemini/phase-1-research` (independent Git worktree; `main` untouched)
- **Role:** Research, Benchmark, Tooling, and Independent Verification Engineer
- **Ownership compliance:** Zero modifications to `src/`, `Cargo.toml`, `docs/spec.md`, `docs/grammar.ebnf`, `docs/decisions.md`, or Phase 0 files (`benchmarks/corpus.json`, `benchmarks/results.json`, `benchmarks/measure.mjs`, `benchmarks/package*.json`). `.github/workflows/benchmark-tooling.yml` promoted per explicit Phase 1B Final Hardening authorization.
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

## 1B. Phase 1B Final Hardening (Post-`3c3895f` Security & Oracle Audit)

All 12 hardening items from the review of commit `3c3895f` have been implemented and verified:

| # | Requirement | Final Hardening Resolution & Verification |
|---|---|---|
| 1 | Isolate compilation AND execution of untrusted Rust | `_compile_rust_isolated` invokes direct toolchain `rustc --edition 2021 -C overflow-checks=on` inside `run_isolated_command` (clean credential-free env, CPU/memory/process/output/wall-clock limits, `#![forbid(unsafe_code)]`, plus pre-filter blocking `include_str!`/`include_bytes!`/`include!`/`env!`/`option_env!`/`#[path=...]`/`extern crate`). |
| 2 | Enforce all 7 limits in every approved sandbox backend | Approved Linux backend (`linux_bwrap_unshare_all+prlimit+clean_env`) enforces CPU (`--cpu`), memory (`--as`), process (`--unshare-pid` + `--nproc`), filesystem (read-only empty `/tmp` + read-only `/work` + `--fsize=0` for execution), network (`--unshare-all`), output cap (4 KiB streaming kill), and wall-clock deadline. |
| 3 | Fix Bubblewrap mount ordering, runtime paths, env & limits | `/tmp` is mounted **before** `/work` (read-only empty dir for execution, `--tmpfs /tmp` only for compilation), runtime dirs selectively `--ro-bind`-ed (never host `$HOME`), `--clearenv` + explicit `--setenv`, and `prlimit` applied inside the namespace. |
| 4 | Never trust an environment variable as proof of kernel isolation | Removed `AXL_IN_ISOLATED_CONTAINER` completely. `get_sandbox_capabilities()` probes actual `bwrap --unshare-all` + `prlimit` execution; `require_approved_sandbox=True` fails closed otherwise (verified by adversarial test). |
| 5 | Check Windows Job Object assignment & prevent pre-restriction execution | `_run_win32_suspended_in_job` spawns via `CreateProcessW(..., CREATE_SUSPENDED)` -> checked `_assign_win_job_or_abort` (terminates & raises `SandboxEnforcementError` on failure BEFORE resuming) -> `ResumeThread`. Verified by mocked assignment-failure test proving zero code execution. |
| 6 | Separate trusted test oracles from candidate processes | Neither Python nor Rust candidate processes receive expected outputs or emit `"ok"` / `"ALL_PASS"`. Both emit single-line raw typed JSON observations (`status`, `type`, `value`, `stdout`, `trap`, `trap_msg`); ALL pass/fail comparisons execute in the trusted parent. |
| 7 | Validate exact return types, stdout, and trap codes | Python rejects `bool` for `int` (`True != 1`) and `float` for `int` (`720.0 != 720`); Rust inspects exact panic payload (`R_ZERO`, `R_OVERFLOW`, `R_ASSERT`) and classifies arbitrary `panic!()` / out-of-bounds as rejected `R_PANIC_OTHER`. Non-`unit` functions must emit empty `stdout`. |
| 8 | Ensure stdin handling cannot bypass wall-clock deadlines | Stdin is written concurrently in a daemon thread on both Windows and POSIX. Verified with 256 KiB payload to an infinite-looping child that never reads stdin (terminated cleanly in `1.01s` on Linux and `<2s` on Windows). |
| 9 | Adversarial regression tests | Added 9 dedicated adversarial tests in [test_phase1_suite.py](../../tools/benchmark/test_phase1_suite.py) (`22/22` passing on Windows) + live Linux kernel checks in [verify_linux_bwrap.py](../../tools/benchmark/ci/verify_linux_bwrap.py). |
| 10–11 | Least-privilege CI workflow with zero secrets | Promoted [.github/workflows/benchmark-tooling.yml](../../.github/workflows/benchmark-tooling.yml) with `permissions: contents: read`, `persist-credentials: false`, `AXL_ALLOW_PAID_API: "0"`, zero secrets, and dual `ubuntu-latest` + `windows-latest` jobs. |
| 12 | Validate offline benchmarks on Linux and Windows & report backend limitations | Validated locally on **both** Windows (`ci/run_ci.py`, `22/22` pytests) and **WSL2 Ubuntu Linux** (`bwrap 0.11.1` + `prlimit`, `approved_for_untrusted_live=True`, all 7 kernel checks + `344/344` AST round-trips). See backend limitation table below. |

### Coordinated Codex CLI Contract (`axl invoke`)

- Specification documented at [axl-invoke-contract.md](../../research/axl-invoke-contract.md): `axl invoke --surface <SURFACE> --function <NAME> --args-json <JSON_ARRAY> <FILE.axl>` returning a single-line JSON observation on `stdout` (with candidate `Print` captured inside `"stdout"`).
- Pre-wired in [verifiers.py](../../tools/benchmark/generation_framework/verifiers.py) (`_eval_axl_vectors_via_invoke`) and verified against a mock CLI contract test (`test_coordinated_axl_invoke_adapter_against_mock_contract`). Until Codex ships `axl invoke`, `verify_axl` strictly reports `public_tests_passed = None` and `hidden_tests_passed = None` (zero fabricated results).

### Sandbox Backend Matrix & Limitations (Linux vs Windows)

| Platform / Backend | Approved for Live Untrusted Code? | Enforced Limits | Documented Limitations |
|---|---|---|---|
| **Linux (`bwrap` + `prlimit`)** | **Yes** (`approved_for_untrusted_live = True`) | Kernel user/mount/pid/net/ipc namespaces (`--unshare-all`), RO `/tmp` + RO `/work` (exec), `--clearenv`, `prlimit` (`--cpu`, `--as`, `--fsize`, `--nofile`, `--nproc`), 4 KiB bounded output, threaded stdin, wall timeout. | Requires unprivileged user namespaces enabled on host kernel; `RLIMIT_NPROC` counts per real UID so ceiling is computed above active UID processes. Validated live on WSL2 Ubuntu (`bwrap 0.11.1`). |
| **Windows (`CreateProcessW(CREATE_SUSPENDED)` + Win32 Job Object)** | **No** (`dev_partial_isolation`, `approved_for_untrusted_live = False`) | Pre-start suspended Job Object (`CPU`, `Memory`, `ActiveProcessLimit`, `KillOnJobClose`), clean env, threaded stdin, 4 KiB output cap, wall timeout, plus Python `sys.addaudithook` + safe `__import__` + removed `open`/`eval`/`exec`. | Native compiled binaries on Windows lack kernel network/filesystem namespace isolation without AppContainer/Hyper-V/Docker. Live Phase 2 runs enforce `require_approved_sandbox=True` on Linux. |
| **Linux without `bwrap` (`rlimit` only)** | **No** (`approved_for_untrusted_live = False`) | `RLIMIT_CPU`, `RLIMIT_AS`, `RLIMIT_FSIZE`, `RLIMIT_NOFILE`, clean env, wall/output caps. | Lacks kernel network/mount namespace isolation; rejected when `require_approved_sandbox=True`. |

---

## 2. Actual Commands & Test Evidence Executed

All verification commands executed inside worktree `ArtificialExecutionLanguage-gemini-phase-1`:

```powershell
# Windows: single automated CI command (Phase 0 + Phase 1B parity + 8-surface round-trip + 22 pytests + Cargo)
Set-Location tools\benchmark
.\.venv\Scripts\python.exe ci\run_ci.py

# Linux (WSL2 Ubuntu): live Bubblewrap + prlimit kernel sandbox & 8-surface round-trip validation
wsl -e bash -lc "cd /mnt/c/Users/harol/OneDrive/Documents/Code/ArtificialExecutionLanguage-gemini-phase-1/tools/benchmark && python3 ci/verify_linux_bwrap.py && python3 roundtrip_validator.py"
```

### Observed Verification Results

- **Phase 0 Node `--verify`:** Exit `0` (`126/126` identical to `benchmarks/results.json`).
- **Phase 0 independent Python `tiktoken 0.14.0`:** `126/126` checked, `0` discrepancies; Python `6/6` and Rust `6/6` match `expected_stdout`; `o200k_base` `infija` implicit entry confirmed `124 -> 100`.
- **Phase 1B 54-task corpus parity (isolated sandbox, `-C overflow-checks=on`):** Python **`260/260`**, Rust **`260/260`**, AXL v0.1 evaluator **`214/214`**.
- **11 semantic primitive references (isolated sandbox):** Python **`23/23`**, Rust **`23/23`**.
- **8-surface independent AST round-trip parser (Windows & Linux WSL2):** **`344/344` parses (`43` executable tasks × `8` surfaces), `0` mismatches**.
- **Linux WSL2 Ubuntu (`bwrap 0.11.1` + `prlimit`, `require_approved_sandbox=True`):** `approved_for_untrusted_live=True`, Python vector eval passed, `--clearenv` stripped secret (`None`), RO `/work` rejected write (`Errno 30`), RO `/tmp` + `--fsize=0` rejected write, `--unshare-all` blocked outbound socket, `--as=256MiB` killed 512 MiB allocation, 256 KiB stdin deadlock terminated in `1.01s`.
- **Windows pytest regression & adversarial suite (`test_phase1_suite.py`):** **`22/22` passed** (including Rust/Python oracle spoofing, arbitrary Rust panic rejection, exact Python types, Rust compile-time `env!`/`include_str!`/`unsafe` blocking, 256 KiB stdin deadlock termination, env-var spoofing rejection, Win32 Job assignment failure aborting before execution, `bwrap` mount order + `prlimit`, and mock `axl invoke` contract).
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

## 4B. Benchmark CI Fixes & Real Codex CLI Integration (`infija@1`, Wire Schema 1)

Synchronized `gemini/phase-1-research` with approved `origin/main` (`a2060e8`, merge commit `ffd9441`) and resolved all four P0 CI failures from GitHub Actions run `48460653663` (Windows job `148859883480`, Linux job `148859883837`) without weakening sandbox restrictions or removing tests:

| Failure from Run `48460653663` | Root Cause | Implemented Fix | Verification Evidence |
|---|---|---|---|
| **Missing `cc` linker inside Bubblewrap (Linux)** | Ubuntu `/usr/bin/cc` symlinks via `/etc/alternatives/cc` -> `/usr/bin/gcc`, which was outside the RO bind list; `TMPDIR=/tmp` was also absent from clean Linux env. | Added `/etc/alternatives` to read-only mounts, set `TMPDIR=/tmp` and `MALLOC_ARENA_MAX=1` in Linux clean env, added `-C codegen-units=1` for `rustc` inside `bwrap`, and counted per-UID kernel threads across `/proc/<pid>/task` for `RLIMIT_NPROC`. | Verified compiling and linking native C binary via `/usr/bin/cc` inside `bwrap+prlimit` (`require_approved_sandbox=True`) on WSL2 Ubuntu + full Rust driver tests on GitHub Actions `ubuntu-latest`. |
| **Missing mock / external `AXL_BIN` inside sandbox namespaces (Linux)** | Mock CLI scripts lived in `/tmp/pytest-...` (masked by execution-mode empty RO `/tmp`) and referenced a second file; real `AXL_BIN` binaries outside `/usr` and `cwd` faced the same issue. | `_build_bwrap_command` mounts only the single executable file `cmd[0]` read-only at neutral `/tool/<basename>` when outside `/work` and already-bound RO prefixes (never exposing parent directories); mock CLI test scripts are self-contained single executables. | Verified in `ci/verify_linux_bwrap.py` (`LINUX_EXT_TOOL: rc=0 out='TOOL_MOUNT_OK'`) and Linux `test_coordinated_axl_invoke_adapter_against_mock_contract`. |
| **Output-flood test hitting `MemoryError` before output limit (Windows & Linux)** | `_PY_OBSERVE_HARNESS` captured candidate `print()` in an unbounded `io.StringIO()`, exhausting the 128 MiB memory limit before writing to the bounded OS pipe or hitting wall timeout. | Replaced `io.StringIO()` with `_BoundedStringIO(max_output_bytes)` raising `_OutputLimitExceeded(BaseException)` -> structured `output_limit_exceeded` (`res.output_limit_exceeded=True`), and classified `MemoryError` independently (`res.memory_or_resource_killed=True`). Also fixed a Windows venv security gap where `venvlauncher.exe` on AppX Python could spawn outside the Win32 Job Object by launching `sys._base_executable` directly in `-I -S` mode. | Independent assertions pass on both Windows and Linux for buffered output flood (`output_limit_exceeded=True, memory_or_resource_killed=False`), raw OS stdout pipe flood, and 512 MiB memory bomb (`memory_or_resource_killed=True, output_limit_exceeded=False`). |
| **Python alternative/infinite-loop verifier regression on Linux** | `SandboxConfig(wall_timeout_s=1.5, cpu_timeout_s=1.5)` truncated `cpu_timeout_s` via `int(1.5)=1`, causing `prlimit --cpu=1` to deliver `SIGKILL` (`rc=137`) at 1.0s before `wall_timeout_s=1.5`, leaving `timed_out=False`. | Switched to `prlimit --cpu={cpu_soft}:{cpu_hard}` with `cpu_soft=ceil(cpu_timeout_s)` so `RLIMIT_CPU` delivers unambiguous `SIGXCPU` (`rc=152`/`-24`), classified as `cpu_limit_exceeded=True` and `timed_out=True`; refined resource-kill detection so normal CLI exit codes (`2`, `3`, `4`) are never misclassified as OOM/signal kills. | Verified `LINUX_CPU_LIMIT: rc=152 timed_out=True cpu_exc=True` and all 18 Linux-applicable suite tests in WSL2 Ubuntu + full Windows & Linux CI. |

### Production Codex CLI Verification (`origin/codex/phase-2-frontend`, commit `1470756`)

Updated [verifiers.py](../../tools/benchmark/generation_framework/verifiers.py) to match Codex's authoritative contract (`docs/benchmark-invocation.md`, wire schema 1, `--surface infija@1`):

- Capability discovery via `axl --version` (`axl 0.1.0 infija@1 core@1`), never `--help` (verified exit `4` `C_USAGE`).
- Portable exact `i64` argument encoding (`{"int": "<decimal>"}`) and strict tagged return decoding (`value.type`, `value.value` canonical decimal string, `output`, `code`, `fuel_used`).
- Strict outcome separation (`passed`, `incorrect_program`, `syntax_or_semantic_error`, `unsupported_surface`, `infrastructure_error`, `unmeasured`).

Built Codex's real `axl` binary (`cargo build --locked --release --bin axl` at commit `1470756f995f7fab600c1f3db85da715879e14d5`) and executed all **214** supported public regression vectors via [verify_axl_cli.py](../../tools/benchmark/verify_axl_cli.py) (recorded in [axl_cli_verification.json](../../benchmarks/phase1/axl_cli_verification.json)):

| Check | Result |
|---|---|
| `axl --version` | `axl 0.1.0 infija@1 core@1` |
| `executable_v0_1` tasks (`--surface infija@1`) | **43 / 43 passed** |
| Supported public regression vectors (`axl invoke`) | **214 / 214 passed** (**20,679** total fuel, **9,948.89 ms** total elapsed) |
| Exploratory future tasks (`exploratory_future`) | **11 / 11** classified `unsupported_surface` (`null` flags, unmeasured) |
| Implicit entry point on `infija@1` (`exp01_implicit_entry`) | **PASSED** (`rec_factorial` with `print(fact(6))`) |
| Incorrect program (`fact(n:int):int=720`) | `incorrect_program` (`public=True`, `hidden=False`) |
| Syntax error (exit `2`, `P_EOF`) vs Type error (exit `2`, `T_MISMATCH`) | `syntax_or_semantic_error` (`syntax=False` vs `syntax=True, semantic=False`) |
| Unsupported surface (`exp05_tokenizer_aware_ops`) | `unsupported_surface` (`syntax=null`, `public=null`, `hidden=null`) |
| Host / CLI error (exit `4`: `--help` `C_USAGE`, missing fn `H_FUNCTION`) | `infrastructure_error` (`null` functional flags) |

---

## 5. Limitations & Remaining Blockers Before Phase 2 Live Trials

1. **Experimental frontend runtime blocker (Codex Phase 2B+ dependency):** `infija@1` (`axl 0.1.0 infija@1 core@1`) is now verified across all `43/43` `executable_v0_1` tasks (`214/214` public regression vectors). Promoted experimental frontends (`exp05`, `exp04`, `exp07`) and `arbol` remain unsupported by the Phase 2A binary and are cleanly reported as `unsupported_surface` (`null` functional metrics) until Codex implements them.
2. **Production round-trip equivalence blocker (experimental frontends):** Our `344`-parse round-trip validation runs in Python research tooling; production compiler round-trip proof (`parse -> lower -> type-check -> verify -> canonical IR`) is now verified for `infija@1` and awaits Codex's Rust frontends for `exp05`/`exp04`/`exp07`/`arbol`.
3. **Linux approved-sandbox execution requirement for live runs:** Live untrusted Phase 2 evaluations must run on Linux (`bwrap` + `prlimit`, `require_approved_sandbox=True`) rather than a Windows host, because Windows native binaries lack kernel network/FS namespace isolation.
4. **Private holdout authoring blocker:** Public repository vectors (`214` supported `v0.1` + `46` exploratory = `260` total) are regression checks only. Before running confirmatory Phase 2 evaluations, an external private holdout bundle (`>=30` generation + `>=30` multi-function edit tasks) must be authored outside the public repository and loaded via `AXL_HOLDOUT_PATH`.
5. **Unfinished remote provider SDKs & proprietary tokenizers:** `openai`, `google-genai`, and `anthropic` SDK transports are intentionally stubbed until Phase 2 budget sign-off; local tokenizers for Claude 3+ and Gemini 1.5/2.0/2.5 remain proprietary (`anthropic_legacy_claude2` covers Claude 1/2 only; `google_flan_t5_sp` is an open 32k Unigram baseline with `20.89%` round-trip fidelity).
6. **Live execution gate:** No paid API calls or real-model execution are permitted until explicitly approved by the Lead Architect.

---

## 6. Files Created / Updated on `gemini/phase-1-research`

All files remain strictly inside `benchmarks/`, `research/`, `docs/research/`, `tools/benchmark/`, and explicitly authorized `.github/workflows/benchmark-tooling.yml`:

- **CI Workflow (authorized):**
  - `.github/workflows/benchmark-tooling.yml`
- **Benchmarks:**
  - `benchmarks/phase1/phase0_verification.json`
  - `benchmarks/phase1/corpus_phase1.json`
  - `benchmarks/phase1/test_vectors.json`
  - `benchmarks/phase1/corpus_verification.json`
  - `benchmarks/phase1/axl_cli_verification.json`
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
  - `research/axl-invoke-contract.md`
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
  - `tools/benchmark/verify_axl_cli.py`
  - `tools/benchmark/test_phase1_suite.py`
  - `tools/benchmark/ci/run_ci.py`
  - `tools/benchmark/ci/verify_linux_bwrap.py`
  - `tools/benchmark/generation_framework/{__init__,schemas,sandbox,providers,verifiers,holdout,metrics,runner}.py`
