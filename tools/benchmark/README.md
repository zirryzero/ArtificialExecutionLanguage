# AXL Phase 1B — Reproducible Benchmark Tooling Setup

This directory contains all Phase 1 / Phase 1B research, tokenization, isolated verification, and generation benchmark tooling. All dependencies are pinned for reproducible execution with **zero paid API calls**.

## Requirements

- **Node.js:** `v22.20.0` (matches Phase 0 lockfile)
- **Python:** `3.13.x`
- **Rust:** stable `rustc` & `cargo` (edition 2021)
- **Linux Phase 2 live runs:** `bubblewrap` (`bwrap`) + `prlimit` (`util-linux`), enforced fail-closed via `SandboxConfig(require_approved_sandbox=True)` (never trusting environment variables)

## Reproducible Setup

### Windows (PowerShell)

```powershell
# 1. Phase 0 benchmark dependencies
Set-Location benchmarks
cmd /c "npm ci --ignore-scripts"

# 2. Phase 1B benchmark tooling dependencies (Node + pinned Python venv)
Set-Location ..\tools\benchmark
cmd /c "npm ci --ignore-scripts"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-deps -r requirements.lock.txt
```

### Linux / macOS

```bash
(cd benchmarks && npm ci --ignore-scripts)
(cd tools/benchmark && npm ci --ignore-scripts && python3 -m venv .venv && .venv/bin/pip install --no-deps -r requirements.lock.txt)
```

## Verification & Re-Run Commands

```powershell
# Run full automated CI verification suite (Phase 0 + Phase 1B parity + 8-surface round-trip + sandbox pytest + Cargo)
.\.venv\Scripts\python.exe ci\run_ci.py

# Re-run 9-provider tokenization lab (requires network only on first HF tokenizer cache fetch)
.\.venv\Scripts\python.exe tokenization_lab.py

# Re-run unexecuted Phase 2 manifest planner & isolated simulated dry-run
.\.venv\Scripts\python.exe generation_framework\runner.py --plan-only --dry-run-sim
```

## Security & Cost Guardrails

- **No in-process `exec()`:** All Python and Rust candidate execution runs in isolated child processes ([generation_framework/sandbox.py](generation_framework/sandbox.py)).
- **No paid API calls:** Remote GPT/Gemini/Claude adapters are unfinished Phase 2 stubs blocked by dual opt-in (`--approve-paid-api` + `AXL_ALLOW_PAID_API=1`).
- **Dataset separation:** Artifacts are strictly partitioned into `unexecuted/`, `simulated/`, and `live/` under `benchmarks/phase1/generation_framework/`.
