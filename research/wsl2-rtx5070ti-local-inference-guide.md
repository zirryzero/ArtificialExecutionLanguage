# GPU-Memory & Model-Size Guidance: Windows Laptop (RTX 5070 Ti Laptop GPU + 16 GB RAM + WSL2)

> **Purpose:** Engineering deployment guide for executing future authorized Phase 2 local-model AXL benchmarks on a Windows 11 laptop with **NVIDIA GeForce RTX 5070 Ti Laptop GPU (12 GB GDDR7, 192-bit, ~672 GB/s)** and **16 GB system RAM** using **WSL2** for approved Linux `bwrap + prlimit` sandboxing. No real-model runs are executed in Phase 2B.

## 1. Hardware & Memory Budget Envelope

| Resource | Physical Spec | Reserved / Overhead | Usable Budget for Benchmarks |
|---|---:|---:|---:|
| **GPU VRAM** (RTX 5070 Ti Laptop, Blackwell) | **12.0 GB GDDR7** (~672 GB/s) | ~1.0–1.5 GB (Windows 11 DWM compositor, display, CUDA runtime) | **~10.0–10.5 GB** strict ceiling for 100% GPU-resident inference |
| **Host System RAM** | **16.0 GB** | ~5.0–6.0 GB (Windows 11 OS + background services) | **8.0 GB** allocated to WSL2 VM (via `.wslconfig`) |
| **WSL2 VM RAM** | Configured **8 GB** (+ 8 GB swap) | ~1.0–1.5 GB (Linux kernel, Python runner, `bwrap` + `rustc` 3 GiB virtual AS) | Leaves comfortable headroom **only if** model weights stay 100% in VRAM (zero CPU offload!) |

### Critical Architecture Rule: Zero CPU Offload on 16 GB System RAM

With 16 GB total host RAM shared between Windows 11 and WSL2, **partial CPU layer offloading is strictly disallowed for benchmark runs**:
1. Offloading even 3–4 GB of model weights to system RAM triggers Windows paging / WSL2 OOM kills during parallel `rustc` compilation.
2. CPU-offloaded tokens drop from ~60–110 tok/s down to ~4–12 tok/s and introduce massive latency jitter that invalidates latency ratios.
3. **Recommended topology:** Run `ollama` or `llama-server` on **Windows native CUDA** (or WSL2 CUDA with single-owner memory) with **100% GPU offload (`--ngl 99`)**, and run `local_runner.py` + `bwrap --unshare-all` + `prlimit` **inside WSL2** connecting via loopback (`http://127.0.0.1:11434/v1` or `http://127.0.0.1:8080/v1` using WSL2 `networkingMode=mirrored`).

## 2. Recommended `.wslconfig` (`%UserProfile%\.wslconfig`)

```ini
[wsl2]
memory=8GB
swap=8GB
processors=8
networkingMode=mirrored
autoMemoryReclaim=gradual
```

After saving, run `wsl --shutdown` from PowerShell before starting a benchmark session so memory and mirrored loopback (`127.0.0.1`) take effect cleanly.

## 3. VRAM Math & Model-Size Tiers (10.5 GB Usable VRAM Ceiling)

Formula: `VRAM_total ≈ Weights_GB + KV_cache_GB(n_ctx, kv_dtype) + Compute_buffers(~0.6–0.8 GB)`.
For 100-function multi-function edit tasks (`~2,200` tokens Rust / `~1,430` tokens `exp05` + system guide + retry history), set **`n_ctx = 8192`** (minimum `4096` for single-function generation; `8192` for 100-function edits with 3 attempts).

| Tier | Model Class & Examples | Quantization | Est. Weights | KV Cache (`n_ctx=8192`, `q8_0` KV + FA) | Total Est. VRAM | Verdict for RTX 5070 Ti Laptop + 16 GB RAM |
|---|---|---|---:|---:|---:|---|
| **Tier 1 (Primary Sweet Spot)** | **7B–9B dense coder** (`Qwen2.5-Coder-7B-Instruct`, `Qwen3-8B`, `DeepSeek-Coder-6.7B-Instruct`, `CodeGemma-7B`) | **Q4_K_M / Q6_K / Q8_0** | 4.7–8.1 GB | ~0.25–0.45 GB (GQA) | **5.7–9.3 GB** | **RECOMMENDED.** 100% GPU-resident, zero swap risk, ~65–115 tok/s, ample VRAM headroom for `n_ctx=8192–16384`. |
| **Tier 2 (High-Quality Ceiling)** | **14B dense coder** (`Qwen2.5-Coder-14B-Instruct`, `Qwen3-14B`) | **Q4_K_M** (or **IQ4_XS**) | ~8.5–9.0 GB | ~0.55–0.85 GB (`q8_0`/`q4_0` KV + FA) | **~9.8–10.5 GB** | **VIABLE WITH CARE.** Close browser/GPU apps; require `flash_attn=on`, `kv_cache=q8_0` (or `q4_0`), `num_parallel=1`, `n_ctx <= 8192`. Verify 0% CPU offload before running. |
| **Tier 2B (Compact MoE)** | **16B total / 2.4B active MoE** (`DeepSeek-Coder-V2-Lite-Instruct`) | **IQ4_XS / Q4_K_M** | ~9.0–10.4 GB | ~0.35 GB (MLA) | **~10.0–11.2 GB** | **BORDERLINE.** Use `IQ4_XS` (~9.0 GB) only; `Q4_K_M` risks spilling into host RAM under Windows DWM. |
| **Tier 3 (Do Not Run)** | **22B–32B dense** (`Qwen2.5-Coder-32B`, `Codestral-22B`, `Mistral-Small-24B`) | Q4_K_M | 13.5–19.8 GB | 1.0–1.8 GB | **15.0–22.0+ GB** | **UNSAFE / DISALLOWED.** Exceeds 12 GB VRAM and starves 16 GB host RAM + WSL2; causes severe thrashing and invalidates latency measurements. |

## 4. Exact Reproducible Server Launch Commands

### Option A: `llama.cpp` (`llama-server`, recommended for exact KV cache & `timings.cache_n` reporting)

```powershell
# Launch on Windows (or WSL2 CUDA) with 100% GPU offload, FlashAttention, Q8_0 KV cache, 1 slot
llama-server.exe `
  -m C:\models\qwen2.5-coder-7b-instruct-q6_k.gguf `
  --ngl 99 `
  --ctx-size 8192 `
  --parallel 1 `
  --flash-attn on `
  --cache-type-k q8_0 --cache-type-v q8_0 `
  --cache-reuse 256 `
  --host 127.0.0.1 --port 8080
```

Why `llama-server` is preferred for confirmatory local benchmarks:
- Reports exact `timings.cache_n` (cached prompt tokens) and `props.build_info` / `n_ctx` consumed directly by `LocalOpenAICompatibleAdapter(server_kind="llama_cpp")`.
- Supports per-request `cache_prompt: false` (`cold_context`) vs `cache_prompt: true` (`repeated_context`) cleanly.

### Option B: Ollama (simplest setup)

```powershell
$env:OLLAMA_HOST = "127.0.0.1:11434"
$env:OLLAMA_NUM_PARALLEL = "1"
$env:OLLAMA_MAX_LOADED_MODELS = "1"
$env:OLLAMA_FLASH_ATTENTION = "1"
$env:OLLAMA_KV_CACHE_TYPE = "q8_0"
ollama serve
```

Verify zero CPU offload before any run with `ollama ps` (`100% GPU`) and `nvidia-smi` (VRAM usage `< 10.8 GB`).

## 5. Laptop Thermal & Variance Control Protocol

1. **AC Power & Performance Mode:** Always plug into AC power and lock a single Windows/OEM fan profile for the entire experiment.
2. **Warm-up Discard:** Run 2 untimed warm-up prompts before starting timed benchmark episodes so weights/CUDA kernels are hot.
3. **Interleaved Variant Randomization:** `LocalBenchmarkRunner` shuffles variant order per `(task, replica)` with a fixed `--seed` so laptop thermal drift affects AXL, Python, and Rust symmetrically rather than biasing one language.
4. **Sequential Execution (`--parallel 1`):** Never run concurrent inference slots or background Rust builds during timed LLM generation; run `local_runner.py` single-threaded so GPU inference and `bwrap` verification never compete for CPU/RAM.
