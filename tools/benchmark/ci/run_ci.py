"""
Automated Benchmark-Tooling CI Entrypoint (P1 #12).

Runs all offline-reproducible verification stages (zero paid API calls):
1. Phase 0 Node benchmark verification (`node benchmarks/measure.mjs --verify`)
2. Phase 0 independent Python `tiktoken` verification (`verify_phase0.py`)
3. Phase 1B 54-task corpus & cross-language isolated parity (`corpus_builder.py`)
4. Phase 1B 11 semantic primitives isolated parity (`primitives_lab.py`)
5. Independent 8-surface AST round-trip parser validation (`roundtrip_validator.py`)
6. Full pytest regression & sandbox safety suite (`pytest -v test_phase1_suite.py`)
7. Rust workspace integrity (`cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test`)
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOLS_DIR = REPO_ROOT / "tools" / "benchmark"


def run_step(label: str, cmd: list[str], cwd: Path) -> None:
    print(f"\n=== [CI] {label} ===")
    proc = subprocess.run(cmd, cwd=str(cwd), check=False)
    if proc.returncode != 0:
        raise SystemExit(f"CI step failed ({proc.returncode}): {label}")


def main() -> int:
    py = sys.executable
    run_step("Phase 0 Node --verify", ["node", "measure.mjs", "--verify"], REPO_ROOT / "benchmarks")
    run_step("Phase 0 Python tiktoken verification", [py, "verify_phase0.py"], TOOLS_DIR)
    run_step("Phase 1B corpus parity (isolated sandbox)", [py, "corpus_builder.py"], TOOLS_DIR)
    run_step("Phase 1B 11 primitives parity", [py, "primitives_lab.py"], TOOLS_DIR)
    run_step("8-surface AST round-trip validation", [py, "roundtrip_validator.py"], TOOLS_DIR)
    run_step("Linux bwrap+prlimit verification (Linux only)", [py, "ci/verify_linux_bwrap.py"], TOOLS_DIR)
    run_step("Independent sandbox & oracle security audit", [py, "security_audit.py", "--out", "-"], TOOLS_DIR)
    run_step("Pytest Phase 1B, Phase 2B, Phase 2C & Phase 3A suites", [py, "-m", "pytest", "-v", "test_phase1_suite.py", "test_phase2b_suite.py", "test_phase2c_suite.py", "test_phase3a_suite.py"], TOOLS_DIR)
    run_step("Cargo fmt --check", ["cargo", "fmt", "--check"], REPO_ROOT)
    run_step("Cargo clippy", ["cargo", "clippy", "--all-targets", "--", "-D", "warnings"], REPO_ROOT)
    run_step("Cargo test", ["cargo", "test"], REPO_ROOT)
    print("\n[CI] ALL BENCHMARK TOOLING & WORKSPACE CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
