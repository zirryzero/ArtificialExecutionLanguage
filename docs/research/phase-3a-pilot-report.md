# AXL — Phase 3A: Controlled Local AI Benchmark Pilot Readiness Report

**Branch:** `gemini/phase-3a-local-pilot` (branched from integrated protected `main` commit `d4cbfa1`)  
**Integrated Prerequisites:** PR #3 (`gemini/phase-2c-surfaces` @ `411801d`) and PR #4 (`gemini/phase-2c-benchmarks` @ `edbed54`), both merged into `main` (`d4cbfa1`) via human review.  
**Execution Status:** `unexecuted_pending_approval` — **zero paid API calls, zero large downloads, zero system modifications, zero real-model generation executed.**

---

## 1. Final Readiness Audit (Integrated `main` @ `d4cbfa1`)

### 1.1 Integrated 5-Surface Compiler Verification

Built release CLI directly from integrated `main` (`cargo build --locked --release --bin axl`):

- **CLI Version & Surface Discovery:** `axl 0.1.0 infija@1 exp04@1 exp05@1 exp07@1 arbol@1 core@1`
- **Cross-Surface Verification Artifact:** `benchmarks/phase3a/integrated_5surface_cli_verification.json`
- **Canonical IR Equivalence:** **43 / 43** executable tasks produce identical canonical typed IR across all 5 surfaces (`0` mismatches).
- **Functional Vector Execution:** **214 / 214** public regression vectors × **5** surfaces = **1,070 / 1,070** successful `axl invoke` executions (`0` failures, wire schema 1).
- **Exploratory Future Tasks:** **11 / 11** tasks remain explicitly `null` (`unmeasured`).
- **Negative Contract Probes:** Exit `2` (`P_EXPECT`), exit `3` (`R_DIV_ZERO`), exit `4` (`F_SURFACE` for unapproved surfaces, invalid JSON args) — all passed.

### 1.2 Patch-Handling Fix & Unaffected-Code Preservation

Audited `tools/benchmark/generation_framework/edit_runner.py` and resolved the nested-call `@call` limitation:

1. **Balanced String-Aware Call Rewriter (`_rewrite_paren_calls_add_arg`):** Replaced the single-level `[^)]*` regex with a recursive, string-literal-aware balanced-parenthesis scanner supporting:
   - Arbitrarily nested calls in `infija@1`, `exp04@1`, `exp05@1` (e.g., `scale(helper(x)) + scale(scale(x))` -> `scale(helper(x),5) + scale(scale(x,5),5)`), while skipping string literals (`"scale(1)"`) and partial identifiers (`my_scale(x)`).
   - Arbitrarily nested S-expression calls in `arbol@1` (`(@scale (@helper x))` -> `(@scale (@helper x) 5)`).
   - `exp07@1` maximal-munch space preservation in `@replace` / `@sig` when replacement bodies start with `=`.
2. **Explicit Fail-Closed Exclusion for Unsupported Patch Strategy:** `@call <caller> <callee> +arg <expr>` on parenthesis-free `exp07@1` is explicitly rejected with `PATCH_STRATEGY_UNSUPPORTED_FOR_SURFACE` (no silent mis-segmentation); `@replace` and `localized_fn_replace` remain supported on `exp07@1`.
3. **Mechanical Unaffected-Code Preservation (`verify_unaffected_code_preserved`):** Verified byte-for-byte preservation of all untouched functions and top-level non-function blocks across `localized_fn_replace`, `search_replace_hunk`, `unified_diff_hunk`, and `exp10_structural_patch` in Python, Rust, and AXL (`test_phase3a_suite.py`).

### 1.3 Sandbox & Oracle Integrity Gate

- **Approved Untrusted Live Execution Backend:** `linux_bwrap_unshare_all+prlimit+clean_env` (`bubblewrap 0.11.1` + `prlimit` + `--unshare-all` + `--unshare-net` + clean env + parent-side trusted oracle).
- **Fail-Closed Enforcement:** Both `LocalBenchmarkRunner` and `PrivateEditBenchmarkRunner` raise `SandboxEnforcementError` on Windows host or unapproved Linux when `require_approved_sandbox=True`.
- **Project Director Approval Gate:** `phase3a_pilot.py` requires **both** `--execute-live` and `--director-approved` to initiate real-model generation; otherwise it exits cleanly in `plan_only` / `unexecuted_pending_approval` mode.
- **Holdout Isolation:** Confidential holdout generation and editing tasks remain strictly outside this public repository (`benchmarks/phase2b/private_holdout_protocol.json`).

---

## 2. Local Inference Hardware & Environment Inspection (Read-Only)

Inspected target host on 2026-12-10 without installing packages, downloading weights, or changing system configuration:

| Component | Observed State | Status |
|---|---|---|
| **Host OS** | Windows 11 (`16,334,499,840` bytes ≈ 15.2 GiB RAM; `C:\` 134 GB free) | Ready |
| **GPU** | NVIDIA GeForce RTX 5070 Ti Laptop GPU, Driver `621.01`, **12,227 MiB VRAM total** (~9,453 MiB free at inspection) | Ready |
| **WSL2 Distro** | Ubuntu 26.04 LTS (`6.18.33.2-microsoft-standard-WSL2`), `/` 951 GB free, default 7.4 GiB RAM + 2.0 GiB swap (no `.wslconfig`) | Ready |
| **WSL2 CUDA Passthrough** | `nvidia-smi` works inside WSL2 (12,227 MiB / 9,453 MiB free); `/usr/lib/wsl/lib/libcuda.so.1.1` present | Ready |
| **WSL2 Kernel Sandbox** | `/usr/bin/bwrap` (`bubblewrap 0.11.1`), `/usr/bin/prlimit`, `/usr/bin/gcc`, `/usr/bin/python3` (`3.14.4`) | Ready |
| **HF Tokenizer Cache (Windows)** | `Qwen/Qwen2.5-Coder-7B-Instruct` snapshot `c03e6d358207e414f1eca0bb1891e29f1db0e242` (`tokenizer.json`, 7.0 MB only — no weights) | Tokenizer only |
| **Ollama / `llama.cpp`** | Not installed on Windows or WSL2 | **Pending human approval** |
| **Model Weights (`Qwen2.5-Coder-7B-Instruct`)** | Not downloaded (`~4.7 GB` Q4_K_M or `~5.4 GB` Q5_K_M) | **Pending human approval** |
| **WSL2 Rust (`rustc`/`cargo`) & Python venv** | Missing inside WSL2 (needed inside WSL2 for isolated Linux `bwrap` Rust builds & `axl` Linux binary) | **Pending human approval** |

### 2.1 Recommended Model & Inference Configuration (100% GPU-Resident)

- **Model:** `Qwen2.5-Coder-7B-Instruct`
- **Upstream Hugging Face Revision:** `Qwen/Qwen2.5-Coder-7B-Instruct` @ `c03e6d358207e414f1eca0bb1891e29f1db0e242`
- **Primary Quantization:** **`Q4_K_M`** (`qwen2.5-coder:7b-instruct-q4_K_M` or `Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf`)
  - Alternative: `Q5_K_M` (~5.44 GiB weights) also fits if Windows desktop VRAM stays `< 3.5 GiB`.
- **Context Length (`n_ctx`):** `8192`
- **VRAM Budget (RTX 5070 Ti Laptop GPU, 12,227 MiB total / ~9,453 MiB free):**
  - `Q4_K_M` weights: ~4,790 MiB
  - FP16 KV cache at `n_ctx=8192` (Qwen2.5-7B GQA: `28 layers × 4 KV heads × 128 dim × 2 (K,V) × 2 B × 8192`): **448 MiB**
  - CUDA compute / graph scratchpad: ~750 MiB
  - **Estimated total VRAM:** **~5,988 MiB** (~3,465 MiB headroom inside observed 9,453 MiB free VRAM; **0 CPU offload**, `num_gpu=99` / `-ngl 99`).
- **Decoding Controls:** `temperature=0.0`, `top_p=1.0`, `seed=20260101`, `max_output_tokens=1024`, `stream=true` (for true TTFT capture), `timeout=120s`.
- **Runtime Digest Pinning:** Once installed and approved, `LocalBenchmarkRunner` queries `/api/show` (Ollama) or `/props` (`llama-server`) and pins the exact runtime SHA-256 digest into the execution manifest.

### 2.2 Approval-Gated Setup Steps (NOT YET EXECUTED)

Requires explicit Project Director approval before running:

1. **Install local inference engine (Option A — Ollama in WSL2, recommended for simplest OpenAI-compatible + digest pinning; or Option B — `llama.cpp` CUDA `llama-server`):**
   - Option A (WSL2): install `ollama` + `ollama pull qwen2.5-coder:7b-instruct-q4_K_M` (~4.7 GB download).
   - Option B (WSL2): build/download CUDA `llama-server` + fetch `Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf` (~4.7 GB).
2. **Install WSL2 verification toolchain (so untrusted candidate compilation & execution stays 100% inside WSL2 `bwrap+prlimit`):**
   - `rustup` stable toolchain (`rustc`/`cargo`) inside WSL2 (~1.0 GB) to build the Linux `target/release/axl` binary and compile untrusted Rust candidates inside `bwrap`.
   - `python3-venv` + pinned `tools/benchmark/requirements.lock.txt` inside WSL2 (~150 MB).
3. **Optional `.wslconfig` check:** Current default 7.4 GiB WSL2 RAM is sufficient for 100% GPU-resident 7B inference + 256 MiB sandboxed candidates (only raise to `10GB` if loading larger models later).

---

## 3. Frozen 10-Task Public Pilot Specification

**Frozen Manifest:** `benchmarks/phase3a/pilot_manifest_v1.json` (generated by `tools/benchmark/phase3a_pilot.py --freeze-manifest`)  
**Scientific Classification:** **Public Exploratory Pilot — NOT Confirmatory Evidence.**

### 3.1 Selected 10 Supported Tasks (Spanning All 9 Executable v0.1 Categories)

| # | Task ID | Category | Entry Fn | Public / Eval Vectors | Semantic Stress Tested |
|---|---|---|---|---|---|
| 1 | `arith_weighted_let` | `arithmetic` | `weighted` | 1 / 4 | `let` binding, multi-term i64 arithmetic |
| 2 | `bool_leap_year` | `boolean_logic` | `is_leap` | 1 / 4 | Compound `and`/`or`/`not` + modulo precedence |
| 3 | `cond_grade_band` | `conditionals` | `grade` | 1 / 5 | Multi-branch conditional returning `str` |
| 4 | `fn_max3_composed` | `functions` | `max3` | 1 / 3 | Multi-function helper composition |
| 5 | `rec_factorial` | `recursion` | `fact` | 1 / 4 | Direct recursion + base case |
| 6 | `rec_mutual_even_odd` | `recursion` | `is_even` | 1 / 4 | Mutual recursion + forward references + inference |
| 7 | `str_http_status_label` | `string_processing` | `status_label` | 1 / 4 | Integer-to-UTF-8 string dispatch |
| 8 | `algo_gcd_euclid` | `algorithmic_composition` | `gcd` | 1 / 4 | Euclidean recursion with `%` and `==` |
| 9 | `err_safe_div_sentinel` | `error_handling` | `safe_div` | 1 / 5 | Guarding `b == 0` and `i64::MIN / -1` trap |
| 10 | `mod_signature_add_param` | `semantic_modifications` | `run` | 1 / 3 | Multi-function call-site + signature coordination |

Total: **10 public example vectors + 40 independent evaluation vectors = 50 vectors**, all verified across all 7 variants.

### 3.2 Controlled Language Guides & Measured Documentation Overhead

All 7 variants use matched `C1_fewshot_calibrated` guides (exact grammar rules + exact i64 truncating semantics + 2 identical calibration tasks: `max` and `fact`):

| Variant | Guide Chars | `cl100k_base` | `o200k_base` | `Qwen2.5-Coder-7B` (`c03e6d35`) |
|---|---:|---:|---:|---:|
| `infija@1` | 642 | 218 | 218 | 219 |
| `exp04@1` | 671 | 212 | 214 | 215 |
| `exp05@1` | 589 | 199 | 202 | 202 |
| `exp07@1` | 707 | 241 | 243 | 245 |
| `arbol@1` | 776 | 283 | 288 | 285 |
| `python` | 612 | 178 | 179 | 180 |
| `rust` | 589 | 192 | 193 | 204 |

### 3.3 Experimental Controls & Metrics Contract

- **Episode Grid:** `10 tasks × 7 variants × 2 context modes (cold_context, repeated_context) × 3 replicas = 420 episodes` (max `1,260` attempts at `max_attempts=3`, 1 initial + up to 2 repairs).
- **Ordering:** Seeded deterministic shuffle (`seed=20260101`) of both tasks and variants per replica, frozen in `pilot_manifest_v1.json` (`schedule_sha256`).
- **Zero Leakage:** Repair prompts receive ONLY syntax/type diagnostics and public-vector failures; evaluation (`hidden_vectors`) are never exposed and passing public tests halts retries immediately.
- **Metrics (`metrics.py`):**
  - Actual `input_tokens`, `output_tokens`, `reasoning_tokens` (`null` when unavailable), `cached_input_tokens` (`null` when unavailable).
  - Streaming `ttft_ms` (`null` if unavailable), total generation `latency_ms`, `validation_ms`, and **`end_to_end_ms_per_solved`** (generation + validation wall time across all attempts divided by solved episodes).
  - `syntax_validity_rate`, `semantic_validity_rate`, `first_attempt_correctness` (strictly separated from `final_functional_success`), `mean_correction_attempts`, `tokens_per_solved` (counting all failed & retry attempts).
  - Strict separation of `model_error_attempts` vs `infra_error_attempts`, plus Wilson 95% CIs and paired task-level bootstrap 95% CIs (`10,000` resamples).

---

## 4. Scientific Limitations & Confirmatory Protocol Boundary

1. **Pretraining Familiarity Asymmetry:** `Qwen2.5-Coder-7B-Instruct` has massive Python/Rust pretraining exposure and zero AXL pretraining exposure. The `C1_fewshot_calibrated` guides partially mitigate syntax unfamiliarity, and documentation-token overhead is accounted for separately in `cold_context` vs `repeated_context`.
2. **Public Pilot Is Exploratory Only:** Because the 10 pilot tasks live in the public repository, pilot outcomes must be used only for instrumentation validation, variance estimation, and failure-mode diagnosis — never as confirmatory proof.
3. **Confirmatory Follow-Up:** Subsequent confirmatory generation and multi-function editing evaluations MUST use the external confidential holdout protocol (`benchmarks/phase2b/private_holdout_protocol.json`, 30 generation + 30 editing tasks stored outside this repository).
4. **7B Single-Model Scope:** Findings from a single quantized 7B local model do not generalize automatically to frontier or larger models without multi-model replication.

---

## 5. Approval Request Before Execution

Awaiting explicit Project Director approval for:

1. Downloading `Qwen2.5-Coder-7B-Instruct` (`Q4_K_M`, ~4.7 GB) and installing Ollama (or `llama.cpp`) + WSL2 `rustc`/`cargo` + WSL2 Python venv.
2. Authorizing live execution of the frozen 10-task public pilot (`benchmarks/phase3a/pilot_manifest_v1.json`) inside WSL2 `bwrap+prlimit` via `--execute-live --director-approved`.
