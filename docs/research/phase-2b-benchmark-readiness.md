# AXL — Phase 2B Live Benchmark Readiness Report

> **Branch:** `gemini/phase-2b-benchmarks` (stacked on Phase 1 research commit `a2f98a6` and synchronized with `origin/main` `5b0400d`, which includes Codex Phase 2A `axl` CLI).
> **Guardrails upheld:** Zero real-model LLM generations executed; zero paid API calls; zero modifications to `src/`, `frontend/`, `Cargo.toml`, or core specifications; all Phase 0 and Phase 1 historical measurements preserved intact.

---

## 1. Executive Summary & Readiness Status

The AXL benchmark laboratory is now engineered and verified for scientifically valid, reproducible local-model AI-generation experiments once Codex ships the promoted experimental frontends (`exp04@1`, `exp05@1`, `exp07@1`, `arbol@1`) and confidential holdout tasks are authored outside the public repository.

| Phase 2B Task | Deliverable / Implementation | Verification Status |
|---|---|---|
| **1–2. Local OpenAI-compatible runner (Ollama, llama.cpp, compatible)** | [providers.py](../../tools/benchmark/generation_framework/providers.py) (`LocalOpenAICompatibleAdapter`), [local_runner.py](../../tools/benchmark/generation_framework/local_runner.py) (`LocalBenchmarkRunner`) | **VERIFIED** via in-process loopback HTTP mock servers (Ollama SSE + `/api/show` digest; llama.cpp `/props` + `timings.cache_n`; remote paid URLs blocked via `PaidApiBlockedError`). Zero real LLM runs executed. |
| **3 & 13. Runtime surface discovery & CLI verification** | `discover_axl_capabilities()` in [verifiers.py](../../tools/benchmark/generation_framework/verifiers.py), upgraded [verify_axl_cli.py](../../tools/benchmark/verify_axl_cli.py) | **VERIFIED** against production `origin/main` (`5b0400d`) `axl 0.1.0 infija@1 core@1`: **43/43 tasks**, **214/214 vectors**, **8/8 negative probes**; multi-surface discovery (`infija@1`, `exp04@1`, `exp05@1`, `exp07@1`, `arbol@1`) verified in unit tests. |
| **4. 30+30 private holdout protocol** | [holdout.py](../../tools/benchmark/generation_framework/holdout.py), [holdout-evaluation-protocol.md](../../research/holdout-evaluation-protocol.md), [private_holdout_blueprint.json](../../research/private_holdout_blueprint.json) | **VERIFIED** (`>=30` generation + `>=30` multi-function edit slots across 10/25/50/100 functions; out-of-repo path gate + anti-contamination overlap checker). Zero confidential vectors committed to repo. |
| **5–6. Multi-function edit scaling (10, 25, 50, 100 fns)** | [multifn_edit_lab.py](../../tools/benchmark/multifn_edit_lab.py) -> [multifn_edit_scaling.json](../../benchmarks/phase2b/multifn_edit_scaling.json) | **VERIFIED** (`16/16` AXL v0.1 + Python parity, `8/8` Rust parity across all 4 scales; `o200k_base` + `cl100k_base` matched-context measurements; live metrics strictly `null`). |
| **7–9. Metrics, null discipline, manifests, revisions, CIs** | [schemas.py](../../tools/benchmark/generation_framework/schemas.py) (v3 manifest), [metrics.py](../../tools/benchmark/generation_framework/metrics.py) (Wilson 95% CI + paired bootstrap token/success/latency CIs) | **VERIFIED** (`cached_input_tokens=None` and `reasoning_tokens=None` never coerced to `0`; mixed `execution_status` raises `ValueError`). |
| **10–11. Security & oracle audit + Linux isolation gate** | [security_audit.py](../../tools/benchmark/security_audit.py) -> [security_audit_report.json](../../benchmarks/phase2b/security_audit_report.json) | **VERIFIED** (`21/21` checks passed on Windows including fail-closed gate; `17/17` passed on WSL2 Linux `bwrap+prlimit`; full suite runs in Linux + Windows CI). |
| **12. RTX 5070 Ti Laptop + 16 GB RAM + WSL2 guide** | [wsl2-rtx5070ti-local-inference-guide.md](../../research/wsl2-rtx5070ti-local-inference-guide.md) | **COMPLETE** (12 GB GDDR7 / 10.5 GB usable VRAM envelope, 8 GB `.wslconfig`, Tier 1/2/3 model sizing, exact Ollama & `llama-server` flags, thermal protocol). |

---

## 2. Local OpenAI-Compatible Runner & Surface Discovery Architecture

### Local Inference Protocol Support (`providers.py`, `local_runner.py`)

- **Supported servers:** `ollama` (`http://127.0.0.1:11434/v1` + `POST /api/show` for exact model digest, quantization, parameter size, and context length), `llama_cpp` (`http://127.0.0.1:8080/v1` + `GET /props` for build/model path/`n_ctx` + `timings.cache_n` + per-request `cache_prompt`), `vllm`, and generic loopback OpenAI-compatible servers.
- **Safety & zero-paid-API guarantee:** `LocalOpenAICompatibleAdapter` enforces loopback/private URL validation (`allow_non_loopback=False`) and raises `PaidApiBlockedError` on remote endpoints (e.g., `https://api.openai.com/v1`). `local_runner.py` defaults to `--plan-only` unless `--execute-live` is explicitly supplied.
- **Metrics & null discipline:** Streaming SSE (`stream=True`, `stream_options={"include_usage": True}`) captures exact `ttft_ms` and total `latency_ms`. Any field omitted by the server (`cached_tokens`, `reasoning_tokens`) remains `None` (`null`) all the way through `AttemptRecord` and `aggregate_attempts` — never coerced to `0`.
- **Approved Linux isolation gate (Task 11):** `LocalBenchmarkRunner.run(plan_only=False)` fails closed with `SandboxEnforcementError` whenever `require_approved_sandbox=True` and `get_sandbox_capabilities()["approved_for_untrusted_live"]` is `False` (including Windows hosts, even if `AXL_IN_ISOLATED_CONTAINER=1` is set).

### Runtime Surface Discovery (`axl --version`) & Reference Corpus Verification

- `discover_axl_capabilities()` queries `[axl_bin, "--version"]` (never `--help`) and resolves benchmark variant keys to pinned `<surface>@<rev>` tokens (`infija -> infija@1`, `exp04_type_inferred -> exp04@1`, `exp05_tokenizer_aware_ops -> exp05@1`, `exp07_fixed_arity_prefix -> exp07@1`, `arbol -> arbol@1`).
- **Live check against merged `origin/main` (`5b0400d`, `axl 0.1.0 infija@1 core@1`):**
  - `infija@1`: **43/43 `executable_v0_1` tasks**, **214/214 public regression vectors passed**, **20,679** total fuel, **8/8 negative & contract probes passed** ([axl_cli_verification.json](../../benchmarks/phase1/axl_cli_verification.json)).
  - `exp04@1`, `exp05@1`, `exp07@1`, `arbol@1`: cleanly discovered as `supported: false` -> `outcome_category = "unsupported_surface"` (`null` functional flags). Once Codex merges these surfaces, re-running `verify_axl_cli.py` will automatically discover and verify all 214 vectors on each new surface.

---

## 3. Multi-Function Editing Scale Benchmark (10, 25, 50, 100 Functions)

**Dataset status:** `implemented_fixed_corpus` (zero live LLM runs; `live_edit_success_rate: null`, `latency_ms: null`, `reasoning_tokens: null`, `retry_tokens: null`). Full data in [multifn_edit_scaling.json](../../benchmarks/phase2b/multifn_edit_scaling.json).

Sixteen semantically verified multi-function edit scenarios (4 scales $\times$ 4 edit archetypes: `localized_body_fix`, `guard_branch_insert`, `helper_let_refactor`, `signature_and_callsite_update`; **16/16** AXL v0.1 + isolated Python parity, **8/8** isolated Rust parity across all 4 scales) were measured under strictly matched input context (`o200k_base` means across the 4 archetypes):

| Scale ($N$ fns) | Variant & Strategy | Base Module | Output Edit | Cold-Context Total | Repeated Cached (Uncached) |
|---:|---|---:|---:|---:|---:|
| **10** | `exp05` `localized_fn_replace` | 125.0 | **15.8** | **205.0** | 66.0 |
| **10** | `exp05` `exp10_structural_patch` | 125.0 | **14.0** | 226.2 | **64.2** |
| **10** | `exp04` `localized_fn_replace` | 128.0 | 16.5 | 208.8 | 66.8 |
| **10** | `infija` `localized_fn_replace` | 159.0 | 21.2 | 244.5 | 71.5 |
| **10** | `python` `localized_fn_replace` | 154.2 | 24.2 | 242.8 | 74.5 |
| **10** | `python` `search_replace_hunk` | 154.2 | 50.8 | 278.2 | 101.0 |
| **10** | `rust` `localized_fn_replace` | 199.0 | 28.0 | 291.2 | 78.2 |
| **10** | `rust` `search_replace_hunk` | 199.0 | 56.2 | 328.5 | 106.5 |
| **25** | `exp05` `localized_fn_replace` | 329.0 | **15.8** | **409.0** | 66.0 |
| **25** | `exp05` `exp10_structural_patch` | 329.0 | **14.0** | 430.2 | **64.2** |
| **25** | `python` `localized_fn_replace` | 400.2 | 24.2 | 488.8 | 74.5 |
| **25** | `python` `search_replace_hunk` | 400.2 | 50.8 | 524.2 | 101.0 |
| **25** | `rust` `localized_fn_replace` | 514.0 | 28.0 | 606.2 | 78.2 |
| **50** | `exp05` `localized_fn_replace` | 669.0 | **15.8** | **749.0** | 66.0 |
| **50** | `exp05` `exp10_structural_patch` | 669.0 | **14.0** | 770.2 | **64.2** |
| **50** | `python` `localized_fn_replace` | 810.2 | 24.2 | 898.8 | 74.5 |
| **50** | `python` `search_replace_hunk` | 810.2 | 50.8 | 934.2 | 101.0 |
| **50** | `rust` `localized_fn_replace` | 1039.0 | 28.0 | 1131.2 | 78.2 |
| **100** | `exp05` `full_rewrite` (control) | 1349.0 | 1353.8 | 2760.0 | 1404.0 |
| **100** | `exp05` `localized_fn_replace` | **1349.0** | **15.8** | **1429.0** | 66.0 |
| **100** | `exp05` `exp10_structural_patch` | **1349.0** | **14.0** | 1450.2 | **64.2** |
| **100** | `exp04` `localized_fn_replace` | 1388.0 | 16.5 | 1468.8 | 66.8 |
| **100** | `exp07` `localized_fn_replace` | 1600.0 | 17.2 | 1681.5 | 67.5 |
| **100** | `infija` `localized_fn_replace` | 1689.0 | 21.2 | 1774.5 | 71.5 |
| **100** | `arbol` `localized_fn_replace` | 2120.8 | 25.8 | 2210.8 | 76.0 |
| **100** | `python` `localized_fn_replace` | 1630.2 | 24.2 | 1718.8 | 74.5 |
| **100** | `python` `search_replace_hunk` | 1630.2 | 50.8 | 1754.2 | 101.0 |
| **100** | `python` `unified_diff_hunk` | 1630.2 | 100.5 | 1801.0 | 150.8 |
| **100** | `rust` `localized_fn_replace` | 2089.0 | 28.0 | 2181.2 | 78.2 |
| **100** | `rust` `search_replace_hunk` | 2089.0 | 56.2 | 2218.5 | 106.5 |
| **100** | `rust` `unified_diff_hunk` | 2089.0 | 134.8 | 2294.0 | 185.0 |

**Key scaling findings:**
1. **O(1) output tokens vs O(N) full rewrite:** At $N=100$, localized replacement (`15.8` tok) and `exp10` structural patches (`14.0` tok) cut output tokens by **98.8%–99.0%** vs full rewrite (`1,353.8` tok), and by **69%–72%** vs Python `search_replace_hunk` (`50.8` tok).
2. **Input-context advantage compounds linearly with $N$:** At $N=100$, `exp05` `localized_fn_replace` uses **1,429.0** total cold-context tokens — **-16.9%** vs Python `localized_fn_replace` (`1,718.8`), **-18.5%** vs Python `search_replace_hunk` (`1,754.2`), and **-34.5%** vs Rust `localized_fn_replace` (`2,181.2`).
3. **Why type inference matters at scale:** Explicitly typed `infija` (`1,774.5` cold tokens at $N=100$) costs **+3.2%** more than untyped Python (`1,718.8`), whereas type-inferred `exp05` (`1,429.0`) and `exp04` (`1,468.8`) outperform Python across all 4 scales (`10`, `25`, `50`, `100` functions).

---

## 4. Private Holdout Protocol (30 Generation + 30 Multi-Function Edit Tasks)

- Defined in [holdout-evaluation-protocol.md](../../research/holdout-evaluation-protocol.md) and machine-validated by `validate_private_holdout_bundle()` in [holdout.py](../../tools/benchmark/generation_framework/holdout.py).
- [private_holdout_blueprint.json](../../research/private_holdout_blueprint.json) publishes **only the 60-slot schema & stratification blueprint** (`30` generation slots across 8 categories + `30` multi-function edit slots distributed `8 / 8 / 7 / 7` across `10 / 25 / 50 / 100` functions) with **zero confidential prompts or evaluation vectors**.
- Enforcement checks verified in pytest:
  - Rejects any `"private_holdout"` bundle located inside the public Git working tree (`is_path_inside_repo`).
  - Enforces `>=30` generation tasks, `>=30` multi-function edit tasks, all 4 scale tiers (`10, 25, 50, 100`), zero task-ID overlap with `corpus_phase1.json`, and disjoint `public_vectors` vs `hidden_vectors`.

---

## 5. Independent Sandbox & Oracle Integrity Audit

Executed via [security_audit.py](../../tools/benchmark/security_audit.py) across all 4 adversarial classes:
- **Windows host (`windows_suspended_job_object+clean_env`, `approved_for_untrusted_live=False`):** **21/21 passed** (saved in [security_audit_report.json](../../benchmarks/phase2b/security_audit_report.json)) — including Rust compile-time attacks (`include_str!`, `env!`, `#[path]`, `extern crate`, `unsafe`), Python import-time `open`/`os`/output-flood and recursive `_io.FileIO` `__subclasses__()` escape attempts, stdout/stderr protocol spoofing, non-canonical AXL wire int rejection, resource exhaustion (output flood, 512 MiB memory bomb, infinite loop, 256 KiB stdin deadlock), remote paid URL block, unreachable local server `infra_error`, and fail-closed `SandboxEnforcementError` on `LocalBenchmarkRunner` even with `AXL_IN_ISOLATED_CONTAINER=1` spoofed.
- **Linux WSL2 (`linux_bwrap_unshare_all+prlimit+clean_env`, `approved_for_untrusted_live=True`):** **17/17 passed** (plus full Rust + Linux `bwrap+prlimit` checks on GitHub Actions `ubuntu-latest`), verifying kernel `--unshare-all` network block, RO `/work` + `/tmp`, `RLIMIT_CPU` `SIGXCPU` (`rc=152`), and recursive `__subclasses__()` audit-hook defense.

---

## 6. Local GPU Hardware Guidance (RTX 5070 Ti Laptop + 16 GB RAM + WSL2)

Full launch commands and `.wslconfig` template are in [wsl2-rtx5070ti-local-inference-guide.md](../../research/wsl2-rtx5070ti-local-inference-guide.md):
- **Envelope:** 12 GB GDDR7 VRAM (~672 GB/s) -> **~10.0–10.5 GB usable VRAM** after Windows 11 DWM compositor; 16 GB host RAM -> configure `.wslconfig` `memory=8GB`, `swap=8GB`, `networkingMode=mirrored`.
- **Zero CPU offload rule:** Run `llama-server` or `ollama` with `--ngl 99` (100% GPU-resident) while executing `local_runner.py` + `bwrap+prlimit` inside WSL2 over `127.0.0.1`.
- **Recommended tiers:**
  - **Tier 1 (Primary):** 7B–9B dense coder (`Qwen2.5-Coder-7B-Instruct`, `Qwen3-8B`) at Q4_K_M / Q6_K / Q8_0 (5.7–9.3 GB total VRAM @ `n_ctx=8192`, `q8_0` KV cache).
  - **Tier 2 (Ceiling):** 14B dense coder (`Qwen2.5-Coder-14B-Instruct`, `Qwen3-14B`) at Q4_K_M / IQ4_XS (~9.8–10.5 GB total VRAM with FlashAttention + `q8_0`/`q4_0` KV cache, `--parallel 1`, `n_ctx <= 8192`).
  - **Tier 3 (Disallowed):** 22B–32B dense models exceed 12 GB VRAM and starve 16 GB RAM + WSL2.

---

## 7. Remaining Blockers Before Authorized Live Local-Model Execution

1. **Codex Phase 2B surfaces (`exp04@1`, `exp05@1`, `exp07@1`, `arbol@1`):** Currently only `infija@1` is shipped on `main` (`5b0400d`). Multi-surface comparative generation trials require Codex's additional frontends (auto-discovered by `discover_axl_capabilities()` upon availability).
2. **Confidential 30+30 holdout authoring (out-of-repo):** Actual confidential task descriptions, reference implementations, and evaluation vectors matching [private_holdout_blueprint.json](../../research/private_holdout_blueprint.json) must be authored in a private repository/archive outside this public repo and supplied via `AXL_HOLDOUT_PATH`.
3. **Phase 1 Research PR integration:** `gemini/phase-1-research` (`a2f98a6`) awaits human PR creation & integration into `main` (unauthenticated `gh` CLI on local host); `gemini/phase-2b-benchmarks` is cleanly stacked on top of `a2f98a6` + `origin/main` (`5b0400d`).
4. **Explicit live-execution authorization:** Live local-model execution (`--execute-live` inside WSL2 `bwrap+prlimit`) remains held until Lead Architect sign-off.
