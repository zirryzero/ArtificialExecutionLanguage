# AXL — Phase 3A: Controlled Local AI Benchmark Pilot Readiness Report (Final Validation)

**Branch:** `gemini/phase-3a-local-pilot` (branched from integrated protected `main` commit `d4cbfa1`)  
**Integrated Prerequisites:** PR #3 (`gemini/phase-2c-surfaces` @ `411801d`) and PR #4 (`gemini/phase-2c-benchmarks` @ `edbed54`), merged into `main` (`d4cbfa1`).  
**Guides Version:** `guides@2` (every calibration example and documented syntax construct compiled & executed against the real `axl` CLI, Python, and Rust).  
**Execution Status:** `unexecuted_pending_approval` — **zero paid API calls, zero model downloads, zero system installations, zero real-model generation executed.**

---

## 1. P0 Fixes Applied After Lead Architect Review (`3c10ac5`)

### 1.1 Production-Verified Language Guides (`guides@2`)

Audited every surface against `docs/grammar.ebnf`, `frontend/src/lex.rs`, and `frontend/src/parse.rs` and corrected every syntax inaccuracy:

| Surface | Corrected Production Syntax Documented & Tested |
|---|---|
| `infija@1` | `let(x,e1,e2)`, `if(c,t,e)`, `seq(e1,e2)`, `&&`, `||`, `!`, unary `-`, explicit typed signatures `fn(a:int):int=expr`, implicit final entry OR `main():unit=...` (never both) |
| `exp04@1` | `let(x,e1,e2)`, `&&`, `||`, `!`, unary `-`, monomorphic type inference, explicit annotation `fn(x:int):int=x` to resolve `T_AMBIGUOUS`, forward refs & mutual recursion, implicit entry OR `main():unit=...` |
| `exp05@1` | Compact binding `x=e1;e2`, compact ternary `c?t:e`, compact sequencing `a;b` (and `(c?a:b);d` after ternary), plus `let`/`if`/`seq`, `&&`/`||`/`!`, monomorphic inference + ambiguity annotations |
| `exp07@1` | `let:x e1 e2`, `if c t e`, `seq e1 e2`, `&& a b`, `|| a b`, `not a`, `neg a`, contiguous `-42` vs binary `- a b`, space after `=` before `==` (`eq(a,b)= == a b`), two-pass arity discovery, ambiguity annotations |
| `arbol@1` | `(let:x e1 e2)`, `(if c t e)`, `(seq e1 e2)`, `(&& a b)`, `(|| a b)`, `(not a)`, `(neg a)`, `(@fn args...)`, contiguous `-42` vs `(- a b)`, inference + ambiguity annotations |
| `python` | Equivalent 3 calibration examples, exact 64-bit truncating integer division/remainder warning, no `main` driver |
| `rust` | Equivalent 3 calibration examples, exact `i64` truncating arithmetic & overflow guards, no `fn main()` |

**Automated Live Conformance (`test_phase3a_suite.py`):**
- Compiled, ran (`axl run`), and invoked (`axl invoke`) all **15** AXL guide calibration examples (3 × 5 surfaces) against the real compiled `axl` CLI, plus all **6** Python & Rust guide examples in isolated sandboxes (**21/21** live pass).
- Compiled and executed dedicated syntax-construct conformance programs covering every documented operator, binding, sequencing, recursion, and ambiguity-resolution form across all 5 surfaces.
- Verified old invalid syntax (`let x=1 in x`, `and`, `or`, `let x 1 x`, unconstrained `id(x)=x`) is rejected with exit code `2`.

**Measured `guides@2` Token Overheads:**

| Variant | Chars | `cl100k_base` | `o200k_base` | `Qwen2.5-Coder-7B` (`c03e6d35`) | SHA-256 (prefix) |
|---|---:|---:|---:|---:|---|
| `infija@1` | 1065 | 340 | 342 | 347 | `694bc8be6567` |
| `exp04@1` | 1120 | 352 | 354 | 361 | `10e92b09dadd` |
| `exp05@1` | 1195 | 381 | 382 | 390 | `26dffc44cb81` |
| `exp07@1` | 1281 | 397 | 401 | 407 | `c11114baeee6` |
| `arbol@1` | 1350 | 444 | 449 | 452 | `ba09bbe43353` |
| `python` | 1108 | 322 | 323 | 327 | `b845de669938` |
| `rust` | 1059 | 334 | 335 | 354 | `1d69665af6ad` |

### 1.2 Experimental Integrity Controls (All 8 P0 Items)

1. **Load & Validate Frozen Manifest (No Silent Rebuilds):** `run_pilot_execution(manifest_path=...)` strictly loads `benchmarks/phase3a/pilot_manifest_v1.json` from disk and runs `load_and_validate_frozen_manifest(...)`.
2. **Cryptographic Hash Verification:** Verifies `corpus_sha256`, every per-guide SHA-256, `guides_bundle_sha256`, `stage_a_schedule_sha256`, `stage_b_schedule_sha256`, `canonical_manifest_sha256`, and live `axl --version` + surface set compatibility.
3. **Actual Model Digest, Quantization & Settings:** `LocalOpenAICompatibleAdapter.probe_server_metadata()` captures live `model_digest`, `quantization`, `context_length`, `gpu_layers`, `server_build`, and `model_available`; `validate_frozen_manifest` rejects mismatched quantization/digest/model.
4. **Genuine Cache Control (`llama.cpp` Primary / Ollama Explicit `uncontrolled_cache`):**
   - **`llama.cpp` (`llama-server`) is the primary server**: genuinely enforces per-request `cache_prompt: false` (`cold_context`) vs `cache_prompt: true` (`repeated_context`) and reports exact `timings.cache_n`.
   - **Ollama** cannot guarantee per-request KV-cache clearing over `/v1/chat/completions`: preflight explicitly blocks running claimed `cold_context` + `repeated_context` splits on Ollama and requires explicit `uncontrolled_cache` mode.
5. **Statistical Independence (No Fake Deterministic Replicas):** Deterministic greedy runs (`temperature=0.0`, fixed seed) enforce `replicas=1` (`validate_frozen_manifest` rejects `replicas > 1` at `temperature=0.0`). `metrics.py` also reports `unique_tasks` and `unique_task_functional_success` Wilson 95% CIs so repetitions never inflate statistical `N`.
6. **Fail-Closed Preflight:** `LocalBenchmarkRunner.run(..., plan_only=False)` aborts before generation on unapproved sandbox (`SandboxEnforcementError`), unreachable server, missing requested model, unavailable/incompatible `axl` CLI, missing AXL surfaces, or invalid cache control mode (`PREFLIGHT_FAILED`).
7. **Provider Token Accounting (No Reasoning Double-Counting):** Fixed double-counting in `metrics.py` and `schemas.py`: `output_tokens` (`usage.completion_tokens`) includes `reasoning_tokens` per OpenAI spec (`visible_output_tokens_total = output_tokens - reasoning_tokens`); `_parse_usage_and_timings` also checks `usage.total_tokens` so non-OpenAI servers excluding reasoning tokens from `completion_tokens` normalize once at ingestion.
8. **Failure & Infrastructure Preservation:** Every failed attempt, timeout, patch failure, and infrastructure error is persisted to `ledger.jsonl`, separated into `model_error_attempts` vs `infra_error_attempts`, and broken down by `failure_breakdown`.

### 1.3 Integrated Compiler & Patch Readiness

- **5-Surface CLI (`d4cbfa1`):** `axl 0.1.0 infija@1 exp04@1 exp05@1 exp07@1 arbol@1 core@1` — **43/43** canonical IR matches, **1,070/1,070** `axl invoke` executions, **11/11** exploratory tasks `null` (`benchmarks/phase3a/integrated_5surface_cli_verification.json`).
- **Nested-Call Patching & Unaffected-Code Preservation:** Balanced string-aware `_rewrite_paren_calls_add_arg` supports nested `infija@1`/`exp04@1`/`exp05@1` and `arbol@1` calls, explicitly excludes `exp07@1` `@call +arg` (`PATCH_STRATEGY_UNSUPPORTED_FOR_SURFACE`), and `verify_unaffected_code_preserved` proves untouched functions remain byte-for-byte identical.

---

## 2. Staged Pilot Execution Plan

Frozen in `benchmarks/phase3a/pilot_manifest_v1.json` (`canonical_manifest_sha256: ba1fb03538d6c323...`):

| Stage | Scope | Context Mode (`llama.cpp`) | Replicas (`temp=0.0`) | Episodes (Max Attempts) | Gate / Purpose |
|---|---|---|---:|---:|---|
| **Stage A (`stage_a_smoke`)** | `1` task (`rec_factorial`) × `7` variants | `cold_context` (`cache_prompt: false`) | 1 | **7** (21) | Instrumentation smoke test (TTFT, usage, `bwrap+prlimit`, `axl invoke`) |
| **Stage B (`stage_b_exploratory`)** | `10` public tasks (all 9 categories) × `7` variants | `cold_context` (`cache_prompt: false`) | 1 | **70** (210) | First exploratory comparison (**NOT confirmatory**); requires Stage A pass + Lead Architect review |
| **Stage C (`stage_c_preregistered`)** | External confidential holdout (`30` gen + `30` edit tasks outside repo) | `cold_context` + `repeated_context` (`llama.cpp` required) | 1 (or stochastic `temp>0`) | Confirmatory | Strictly gated on Stage B review & Director authorization |

Each stage writes to its own isolated output subdirectory (`stage_a_smoke/`, `stage_b_exploratory/`, `stage_c_preregistered/`) with separate `experiment_id`, `manifest.json`, `ledger.jsonl`, and `summary.json`.

---

## 3. Inspected Hardware & Exact Approval-Gated WSL2 Setup Commands

**Observed Host Hardware (Read-Only Inspection):**
- Windows 11, 15.2 GiB RAM, `C:\` 134 GB free.
- **NVIDIA GeForce RTX 5070 Ti Laptop GPU**, Driver `621.01`, **12,227 MiB VRAM total** (~9,453 MiB free).
- **WSL2 Ubuntu 26.04 LTS** (`6.18.33.2-microsoft-standard-WSL2`), `/` 951 GB free, 7.4 GiB RAM + 2.0 GiB swap; working WSL2 `nvidia-smi` + `/usr/lib/wsl/lib/libcuda.so.1.1`; installed `bubblewrap 0.11.1`, `prlimit`, `gcc`, `python3 3.14.4`.
- **VRAM Budget (`Qwen2.5-Coder-7B-Instruct` `Q4_K_M`, `n_ctx=8192`, 100% GPU-resident `-ngl 99`):** ~4,790 MiB weights + 448 MiB FP16 KV cache + ~750 MiB CUDA scratch ≈ **~5,988 MiB total VRAM** (~3,465 MiB headroom inside 9,453 MiB free VRAM; zero CPU offload).

### Exact WSL2 Setup Commands (DO NOT RUN WITHOUT HUMAN APPROVAL)

#### Option A (Recommended Primary): `llama.cpp` (`llama-server`) with Genuine `cache_prompt` Control

```bash
# 1. Install WSL2 build/Python/Rust prerequisites (~1.2 GB)
sudo apt-get update && sudo apt-get install -y curl git cmake build-essential python3-venv python3-pip
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain stable
source "$HOME/.cargo/env"

# 2. Build Linux release AXL CLI inside WSL2 (for bwrap+prlimit execution)
cd /mnt/c/Users/harol/OneDrive/Documents/Code/ArtificialExecutionLanguage-gemini-phase-3a-pilot
cargo build --locked --release --bin axl
./target/release/axl --version

# 3. Create isolated WSL2 Python venv with pinned benchmark dependencies (~150 MB)
python3 -m venv "$HOME/axl-bench-venv"
"$HOME/axl-bench-venv/bin/pip" install --no-deps -r tools/benchmark/requirements.lock.txt

# 4. Install llama.cpp (prebuilt Ubuntu CUDA binary or CUDA source build) & download Q4_K_M GGUF (~4.7 GB)
mkdir -p "$HOME/llama-cpp" "$HOME/models"
# After downloading Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf into "$HOME/models/":
sha256sum "$HOME/models/Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf"

# 5. Start 100% GPU-resident llama-server on loopback only (verify via nvidia-smi & /props)
"$HOME/llama-cpp/llama-server" \
  --model "$HOME/models/Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf" \
  --host 127.0.0.1 --port 8080 \
  --ctx-size 8192 --n-gpu-layers 99 --slots --metrics

# 6. Verify GPU residency, /props metadata, and WSL2 bwrap+prlimit sandbox BEFORE Stage A
nvidia-smi --query-gpu=memory.used,memory.free --format=csv
curl -s http://127.0.0.1:8080/props | python3 -m json.tool
"$HOME/axl-bench-venv/bin/python" tools/benchmark/ci/verify_linux_bwrap.py
"$HOME/axl-bench-venv/bin/python" tools/benchmark/phase3a_pilot.py \
  --validate-manifest --axl-bin "$PWD/target/release/axl"
```

#### Option B (Secondary, Stage A/B Only — `uncontrolled_cache`): Ollama in WSL2

```bash
# Install Ollama (~1.5 GB) and pull Q4_K_M (~4.7 GB) — NOTE: Ollama cannot guarantee per-request
# cold vs repeated KV-cache clearing, so runs must use `--server-kind ollama` (`uncontrolled_cache`).
curl -fsSL https://ollama.com/install.sh | sh
OLLAMA_HOST=127.0.0.1:11434 ollama serve &
ollama pull qwen2.5-coder:7b-instruct-q4_K_M
ollama show qwen2.5-coder:7b-instruct-q4_K_M --modelfile
```

#### Staged Execution Commands (Only After Explicit Project Director Approval)

```bash
# Stage A: 1 task x 7 variants = 7 episodes (instrumentation smoke test)
"$HOME/axl-bench-venv/bin/python" tools/benchmark/phase3a_pilot.py \
  --manifest benchmarks/phase3a/pilot_manifest_v1.json \
  --stage stage_a_smoke \
  --axl-bin "$PWD/target/release/axl" \
  --out-dir "$HOME/axl_pilot_runs" \
  --execute-live --director-approved

# Stage B (only after Stage A review): 10 tasks x 7 variants = 70 episodes (exploratory)
"$HOME/axl-bench-venv/bin/python" tools/benchmark/phase3a_pilot.py \
  --manifest benchmarks/phase3a/pilot_manifest_v1.json \
  --stage stage_b_exploratory \
  --axl-bin "$PWD/target/release/axl" \
  --out-dir "$HOME/axl_pilot_runs" \
  --execute-live --director-approved
```

---

## 4. Awaiting Human Approval

No model weights have been downloaded, no system packages installed, and no live generation executed. Requesting Project Director approval to:
1. Execute the WSL2 setup commands (Option A `llama.cpp` recommended, or Option B `ollama` under `uncontrolled_cache`) + WSL2 Rust stable + Python venv.
2. Run **Stage A** (`7` episodes smoke test) first, followed by Stage A telemetry review before **Stage B** (`70` episodes exploratory pilot).
