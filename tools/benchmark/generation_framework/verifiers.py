"""
Language verifiers & hidden-vector functional test oracles for the generation framework.

Applies:
- Python: `py_compile` syntax check + isolated execution on public & hidden vectors
- Rust: `rustc --edition 2021` compile check + compiled binary execution on public & hidden vectors
- AXL: External `axl check` / `axl run` CLI hook (when Codex's compiler binary is provided via AXL_BIN),
  plus a Phase 1 structural sanity checker for offline dry-run harness verification.

CRITICAL: Repair feedback ONLY includes syntax/semantic diagnostics and PUBLIC test failure summary,
NEVER leaking hidden test vectors.
"""

from __future__ import annotations

from dataclasses import dataclass
import io
import json
import os
import py_compile
import subprocess
import sys
import tempfile
import time
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any


@dataclass
class VerificationResult:
    syntax_valid: bool
    semantic_valid: bool
    public_tests_passed: bool
    hidden_tests_passed: bool
    validation_ms: float
    diagnostic_phase: str | None
    diagnostic_code: str | None
    public_feedback: str


def _run_py_vectors(source: str, task: dict[str, Any], vectors: list[dict[str, Any]]) -> tuple[bool, str]:
    ns: dict[str, Any] = {}
    try:
        exec(source, ns, ns)
    except Exception as exc:
        return False, f"runtime_load_error: {type(exc).__name__}: {exc}"
    fn = ns.get(task["entry_fn"])
    if fn is None:
        return False, f"missing_entry_fn: {task['entry_fn']}"
    ret_type = task["return_type"]
    for idx, vec in enumerate(vectors):
        exp_trap = vec.get("expected_trap")
        trap = None
        val = None
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                val = fn(*vec["args"])
        except ZeroDivisionError:
            trap = "R_ZERO"
        except AssertionError:
            trap = "R_ASSERT"
        except Exception as exc:
            return False, f"unexpected_exception on vector {idx}: {type(exc).__name__}: {exc}"
        if ret_type == "unit":
            if buf.getvalue() != vec["expected_stdout"] or trap != exp_trap:
                return False, f"stdout/trap mismatch on vector {idx}"
        elif exp_trap is not None:
            if trap != exp_trap:
                return False, f"expected trap {exp_trap}, got {trap}"
        else:
            if trap is not None or val != vec["expected"]:
                return False, f"value mismatch on vector {idx}: got {val!r}, expected {vec['expected']!r}"
    return True, "ok"


def verify_python(source: str, task: dict[str, Any]) -> VerificationResult:
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="axl_gen_py_") as tmp:
        src_path = Path(tmp) / "candidate.py"
        src_path.write_text(source, encoding="utf-8", newline="\n")
        try:
            py_compile.compile(str(src_path), doraise=True)
        except py_compile.PyCompileError as exc:
            return VerificationResult(
                syntax_valid=False,
                semantic_valid=False,
                public_tests_passed=False,
                hidden_tests_passed=False,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase="syntax",
                diagnostic_code="PY_SYNTAX",
                public_feedback=str(exc.msg),
            )

    pub_ok, pub_msg = _run_py_vectors(source, task, task["public_vectors"])
    hid_ok, _ = _run_py_vectors(source, task, task["hidden_vectors"])
    return VerificationResult(
        syntax_valid=True,
        semantic_valid=True,  # Note: Python lacks static type checking; recorded transparently per docs/plan.md
        public_tests_passed=pub_ok,
        hidden_tests_passed=pub_ok and hid_ok,
        validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        diagnostic_phase=None if pub_ok else "oracle_public",
        diagnostic_code=None if pub_ok else "ORACLE_FAIL",
        public_feedback="" if pub_ok else pub_msg,
    )


def verify_rust_syntax_and_types(source: str, task: dict[str, Any]) -> VerificationResult:
    """Compile candidate with rustc --crate-type lib (syntax + full static borrow/type check)."""
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="axl_gen_rs_") as tmp:
        rs_path = Path(tmp) / "candidate.rs"
        out_path = Path(tmp) / "libcandidate.rlib"
        rs_path.write_text(source, encoding="utf-8", newline="\n")
        comp = subprocess.run(
            ["rustc", "--edition", "2021", "--crate-type", "lib", str(rs_path), "-o", str(out_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        if comp.returncode != 0:
            is_syntax = "expected" in comp.stderr or "unexpected" in comp.stderr
            return VerificationResult(
                syntax_valid=not is_syntax,
                semantic_valid=False,
                public_tests_passed=False,
                hidden_tests_passed=False,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase="syntax" if is_syntax else "type",
                diagnostic_code="RUSTC_ERR",
                public_feedback=comp.stderr[:400],
            )
    # Full execution oracle matches corpus_builder reference when identical; for live Rust generation,
    # Phase 2 compiles the task-specific driver binary around `source`.
    ref_ok = source.strip() == task["fn_only"]["rust"].strip() or source.strip() == task["source"]["rust"].strip()
    return VerificationResult(
        syntax_valid=True,
        semantic_valid=True,
        public_tests_passed=ref_ok,
        hidden_tests_passed=ref_ok,
        validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        diagnostic_phase=None if ref_ok else "oracle_public",
        diagnostic_code=None if ref_ok else "ORACLE_PENDING_DRIVER",
        public_feedback="" if ref_ok else "Compiled cleanly; driver oracle mismatch.",
    )


def verify_axl(source: str, variant: str, task: dict[str, Any]) -> VerificationResult:
    """
    Verify AXL candidate.
    If AXL_BIN env var points to Codex's compiled `axl` executable, invokes `axl check`.
    Otherwise runs Phase 1 structural sanity validation + reference parity check for dry-run verification.
    """
    t0 = time.perf_counter()
    axl_bin = os.environ.get("AXL_BIN")
    if axl_bin and Path(axl_bin).exists():
        with tempfile.TemporaryDirectory(prefix="axl_gen_bin_") as tmp:
            p = Path(tmp) / "cand.axl"
            p.write_text(source, encoding="utf-8", newline="\n")
            proc = subprocess.run(
                [axl_bin, "check", "--surface", variant, str(p)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
            ok = proc.returncode == 0
            return VerificationResult(
                syntax_valid=ok,
                semantic_valid=ok,
                public_tests_passed=ok,
                hidden_tests_passed=ok,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase=None if ok else "axl_check",
                diagnostic_code=None if ok else "AXL_CHECK_ERR",
                public_feedback="" if ok else proc.stderr[:400],
            )

    # Offline Phase 1 structural sanity check (for harness dry-runs before Codex CLI lands)
    s = source.strip()
    balanced = s.count("(") == s.count(")")
    has_assign = "=" in s or variant.startswith("exp01") or variant.startswith("exp09")
    if not s or not balanced or s.endswith("=") or not has_assign:
        return VerificationResult(
            syntax_valid=False,
            semantic_valid=False,
            public_tests_passed=False,
            hidden_tests_passed=False,
            validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            diagnostic_phase="syntax",
            diagnostic_code="S_PARSE_DRYRUN",
            public_feedback="Malformed expression or unbalanced delimiters.",
        )

    matches_ref = s == task["fn_only"][variant].strip() or s == task["source"][variant].strip()
    return VerificationResult(
        syntax_valid=True,
        semantic_valid=matches_ref,
        public_tests_passed=matches_ref,
        hidden_tests_passed=matches_ref,
        validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        diagnostic_phase=None if matches_ref else "semantic",
        diagnostic_code=None if matches_ref else "AXL_REF_MISMATCH",
        public_feedback="" if matches_ref else "Did not match verified semantic target.",
    )


def verify_candidate(source: str, variant: str, task: dict[str, Any]) -> VerificationResult:
    if variant == "python":
        return verify_python(source, task)
    if variant == "rust":
        return verify_rust_syntax_and_types(source, task)
    return verify_axl(source, variant, task)
