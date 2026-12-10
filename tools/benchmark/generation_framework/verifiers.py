"""
Language verifiers & isolated functional test oracles for the generation framework.

Phase 1B P0 fixes implemented:
1. Python: ZERO in-process `exec()`. Syntax check via `py_compile`, functional execution
   in isolated child process (`sandbox.run_isolated_python_vectors`) with clean env,
   Win32 Job Object / Linux bwrap+rlimit resource limits, `sys.addaudithook` FS/network
   blocking, bounded output cap, and wall-clock timeout.
2. Rust: REAL functional evaluation via task-specific compiled Rust drivers (`rustc --edition 2021
   -C overflow-checks=on`) executed inside `sandbox.run_isolated_command`. NEVER compares
   candidate text against reference solutions.
3. AXL: NEVER derives functional pass flags from `axl check` or text matching. `axl check`
   may only populate `syntax_valid` / `semantic_valid`; `public_tests_passed` and
   `hidden_tests_passed` remain `None` (unmeasured) until a verified AXL runtime executes
   all applicable vectors.
4. Repair prompt isolation: `public_feedback` only describes syntax/semantic diagnostics or
   public vector failures — hidden vectors are never exposed.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import py_compile
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .sandbox import SandboxConfig, run_isolated_command, run_isolated_python_vectors


@dataclass
class VerificationResult:
    syntax_valid: bool | None
    semantic_valid: bool | None
    public_tests_passed: bool | None
    hidden_tests_passed: bool | None
    validation_ms: float
    diagnostic_phase: str | None
    diagnostic_code: str | None
    public_feedback: str
    timed_out: bool = False
    sandbox_backend: str | None = None


def verify_python(
    source: str,
    task: dict[str, Any],
    *,
    sandbox_cfg: SandboxConfig | None = None,
    eval_vectors_override: list[dict[str, Any]] | None = None,
) -> VerificationResult:
    """Verify Python candidate via py_compile + isolated sandbox execution (zero in-process exec)."""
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

    pub_ok, pub_msg, pub_sbx = run_isolated_python_vectors(
        source,
        entry_fn=task["entry_fn"],
        ret_type=task["return_type"],
        vectors=task["public_vectors"],
        cfg=sandbox_cfg,
    )
    if pub_sbx.timed_out:
        return VerificationResult(
            syntax_valid=True,
            semantic_valid=True,
            public_tests_passed=False,
            hidden_tests_passed=False,
            validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            diagnostic_phase="runtime",
            diagnostic_code="R_TIMEOUT",
            public_feedback="Public test execution timed out.",
            timed_out=True,
            sandbox_backend=pub_sbx.sandbox_backend,
        )

    hidden_vecs = eval_vectors_override if eval_vectors_override is not None else task["hidden_vectors"]
    hid_ok, _hid_msg, hid_sbx = run_isolated_python_vectors(
        source,
        entry_fn=task["entry_fn"],
        ret_type=task["return_type"],
        vectors=hidden_vecs,
        cfg=sandbox_cfg,
    )
    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
    any_timeout = pub_sbx.timed_out or hid_sbx.timed_out
    if any_timeout:
        return VerificationResult(
            syntax_valid=True,
            semantic_valid=True,
            public_tests_passed=pub_ok,
            hidden_tests_passed=False,
            validation_ms=elapsed,
            diagnostic_phase="runtime",
            diagnostic_code="R_TIMEOUT",
            public_feedback="Execution timed out." if not pub_ok else "",
            timed_out=True,
            sandbox_backend=hid_sbx.sandbox_backend,
        )

    return VerificationResult(
        syntax_valid=True,
        semantic_valid=True,  # Python lacks static type checking; noted transparently per docs/plan.md
        public_tests_passed=pub_ok,
        hidden_tests_passed=bool(pub_ok and hid_ok),
        validation_ms=elapsed,
        diagnostic_phase=None if pub_ok else "oracle_public",
        diagnostic_code=None if pub_ok else "ORACLE_FAIL",
        public_feedback="" if pub_ok else pub_msg,
        timed_out=False,
        sandbox_backend=hid_sbx.sandbox_backend,
    )


# ---------------------------------------------------------------------------
# Rust task-specific driver generator + isolated execution (NO text matching!)
# ---------------------------------------------------------------------------

def _rs_lit(val: Any, typ: str) -> str:
    if typ == "int":
        return "i64::MIN" if val == -(1 << 63) else f"{val}i64"
    if typ == "bool":
        return "true" if val else "false"
    if typ == "str":
        return json.dumps(val, ensure_ascii=False)
    if typ == "list<int>":
        return "&[" + ",".join(_rs_lit(x, "int") for x in val) + "]"
    if typ == "list<(str,int)>":
        return "&[" + ",".join(f"({json.dumps(k, ensure_ascii=False)},{_rs_lit(v, 'int')})" for k, v in val) + "]"
    raise ValueError(f"Unsupported Rust literal type: {typ}")


def _rs_expected_expr(val: Any, ret_type: str) -> str:
    if ret_type == "int":
        return _rs_lit(val, "int")
    if ret_type == "bool":
        return "true" if val else "false"
    if ret_type == "str":
        return json.dumps(val, ensure_ascii=False)
    if ret_type == "list<int>":
        return "vec![" + ",".join(_rs_lit(x, "int") for x in val) + "]"
    if ret_type == "list<(str,int)>":
        return "vec![" + ",".join(f"({json.dumps(k, ensure_ascii=False)}.to_string(),{_rs_lit(v, 'int')})" for k, v in val) + "]"
    raise ValueError(f"Unsupported Rust return type: {ret_type}")


def _strip_candidate_main_if_present(source: str) -> str:
    """If a full-program Rust candidate includes `fn main()`, rename it so the harness driver can own `main()`."""
    return re.sub(r"\bfn\s+main\s*\(", "fn __candidate_unused_main(", source)


def _build_rust_driver_source(candidate_source: str, task: dict[str, Any], vectors: list[dict[str, Any]]) -> str:
    """Build a standalone Rust test driver calling `task['entry_fn']` directly (no reference text comparison)."""
    clean_cand = _strip_candidate_main_if_present(candidate_source)
    entry = task["entry_fn"]
    ptypes = task["param_types"]
    rtype = task["return_type"]

    lines = [
        "#![allow(dead_code, unused_variables, unused_imports, unused_mut)]",
        "use std::panic;",
        "use std::env;",
        clean_cand,
        "fn main() {",
    ]
    if rtype == "unit":
        # Unit-returning functions print to stdout; harness selects one vector index via argv[1]
        lines.append("    let args: Vec<String> = env::args().collect();")
        lines.append("    let idx: usize = args.get(1).and_then(|s| s.parse().ok()).unwrap_or(0);")
        lines.append("    match idx {")
        for idx, vec in enumerate(vectors):
            args_s = ",".join(_rs_lit(a, t) for a, t in zip(vec["args"], ptypes))
            exp_trap = vec.get("expected_trap")
            if exp_trap is not None:
                lines.append(
                    f"        {idx} => {{ if panic::catch_unwind(|| {{ {entry}({args_s}); }}).is_err() {{ std::process::exit(0); }} else {{ std::process::exit(2); }} }}"
                )
            else:
                lines.append(f"        {idx} => {{ {entry}({args_s}); }}")
        lines.append("        _ => std::process::exit(3),")
        lines.append("    }")
        lines.append("}")
    else:
        for idx, vec in enumerate(vectors):
            args_s = ",".join(_rs_lit(a, t) for a, t in zip(vec["args"], ptypes))
            exp_trap = vec.get("expected_trap")
            if exp_trap is not None:
                lines.append(
                    f"    if panic::catch_unwind(|| {{ let _ = {entry}({args_s}); }}).is_ok() {{ eprintln!(\"FAIL_TRAP:{idx}\"); std::process::exit(1); }}"
                )
            else:
                exp_rs = _rs_expected_expr(vec["expected"], rtype)
                if rtype == "str":
                    lines.append(
                        f"    let got_{idx} = {entry}({args_s}); if AsRef::<str>::as_ref(&got_{idx}) != {exp_rs} {{ eprintln!(\"FAIL_VAL:{idx}\"); std::process::exit(1); }}"
                    )
                else:
                    lines.append(
                        f"    let got_{idx} = {entry}({args_s}); if got_{idx} != {exp_rs} {{ eprintln!(\"FAIL_VAL:{idx}\"); std::process::exit(1); }}"
                    )
        lines.append('    println!("ALL_PASS");')
        lines.append("}")
    return "\n".join(lines) + "\n"


def _compile_and_run_rust_vectors(
    candidate_source: str,
    task: dict[str, Any],
    vectors: list[dict[str, Any]],
    sandbox_cfg: SandboxConfig | None,
) -> tuple[bool, bool, bool, str, bool, str | None]:
    """
    Returns (compiled_ok, is_syntax_err, vectors_passed, feedback, timed_out, sandbox_backend).
    """
    driver_src = _build_rust_driver_source(candidate_source, task, vectors)
    with tempfile.TemporaryDirectory(prefix="axl_gen_rs_") as tmp:
        tmp_dir = Path(tmp)
        rs_path = tmp_dir / "driver.rs"
        exe_path = tmp_dir / ("driver.exe" if os.name == "nt" else "driver")
        rs_path.write_text(driver_src, encoding="utf-8", newline="\n")
        comp = subprocess.run(
            ["rustc", "--edition", "2021", "-C", "overflow-checks=on", str(rs_path), "-o", str(exe_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        if comp.returncode != 0:
            err = comp.stderr
            is_syntax = ("expected" in err and "found" in err) or "unexpected" in err or "unclosed delimiter" in err
            return False, is_syntax, False, err[:400], False, None

        if task["return_type"] == "unit":
            last_backend = None
            for idx, vec in enumerate(vectors):
                res = run_isolated_command([str(exe_path), str(idx)], cwd=tmp_dir, cfg=sandbox_cfg)
                last_backend = res.sandbox_backend
                if res.timed_out:
                    return True, False, False, "Rust driver timed out.", True, res.sandbox_backend
                if res.output_limit_exceeded:
                    return True, False, False, "Rust driver exceeded output limit.", False, res.sandbox_backend
                if res.exit_code != 0:
                    return True, False, False, f"Rust unit vector {idx} exit_code={res.exit_code}", False, res.sandbox_backend
                if res.stdout != vec["expected_stdout"]:
                    return True, False, False, f"Rust stdout mismatch on vector {idx}", False, res.sandbox_backend
            return True, False, True, "", False, last_backend

        res = run_isolated_command([str(exe_path)], cwd=tmp_dir, cfg=sandbox_cfg)
        if res.timed_out:
            return True, False, False, "Rust driver timed out.", True, res.sandbox_backend
        if res.output_limit_exceeded:
            return True, False, False, "Rust driver exceeded output limit.", False, res.sandbox_backend
        ok = res.exit_code == 0 and "ALL_PASS" in res.stdout
        fb = "" if ok else (res.stderr.strip()[:300] or f"exit_code={res.exit_code}")
        return True, False, ok, fb, False, res.sandbox_backend


def verify_rust(
    source: str,
    task: dict[str, Any],
    *,
    sandbox_cfg: SandboxConfig | None = None,
    eval_vectors_override: list[dict[str, Any]] | None = None,
) -> VerificationResult:
    """Verify Rust candidate by compiling & executing task-specific public and hidden drivers in isolation."""
    t0 = time.perf_counter()

    # Step 1: compile candidate alone as a library to cleanly separate syntax vs type errors in candidate itself
    with tempfile.TemporaryDirectory(prefix="axl_gen_rs_chk_") as tmp:
        rs_lib = Path(tmp) / "cand.rs"
        rlib = Path(tmp) / "libcand.rlib"
        rs_lib.write_text(source, encoding="utf-8", newline="\n")
        chk = subprocess.run(
            ["rustc", "--edition", "2021", "--crate-type", "lib", "-C", "overflow-checks=on", str(rs_lib), "-o", str(rlib)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        if chk.returncode != 0:
            err = chk.stderr
            is_syntax = (
                "unexpected" in err
                or "unclosed delimiter" in err
                or "expected one of" in err
                or "expected identifier" in err
                or "expected `,`" in err
                or "expected `(`" in err
            )
            return VerificationResult(
                syntax_valid=not is_syntax,
                semantic_valid=False,
                public_tests_passed=False,
                hidden_tests_passed=False,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase="syntax" if is_syntax else "type",
                diagnostic_code="RUSTC_SYNTAX" if is_syntax else "RUSTC_SEMANTIC",
                public_feedback=err[:400],
            )

    # Step 2: compile & run PUBLIC driver in sandbox
    pub_comp, _syn, pub_ok, pub_fb, pub_to, pub_sbx = _compile_and_run_rust_vectors(
        source, task, task["public_vectors"], sandbox_cfg
    )
    if not pub_comp:
        return VerificationResult(
            syntax_valid=True,
            semantic_valid=False,
            public_tests_passed=False,
            hidden_tests_passed=False,
            validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            diagnostic_phase="type",
            diagnostic_code="RUSTC_DRIVER_SIG_MISMATCH",
            public_feedback=pub_fb,
        )
    if pub_to:
        return VerificationResult(
            syntax_valid=True,
            semantic_valid=True,
            public_tests_passed=False,
            hidden_tests_passed=False,
            validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            diagnostic_phase="runtime",
            diagnostic_code="R_TIMEOUT",
            public_feedback="Public driver timed out.",
            timed_out=True,
            sandbox_backend=pub_sbx,
        )

    # Step 3: compile & run HIDDEN driver in sandbox (feedback never returned to model!)
    hidden_vecs = eval_vectors_override if eval_vectors_override is not None else task["hidden_vectors"]
    hid_comp, _hsyn, hid_ok, _hfb, hid_to, hid_sbx = _compile_and_run_rust_vectors(
        source, task, hidden_vecs, sandbox_cfg
    )
    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
    return VerificationResult(
        syntax_valid=True,
        semantic_valid=True,
        public_tests_passed=pub_ok,
        hidden_tests_passed=bool(pub_ok and hid_comp and hid_ok and not hid_to),
        validation_ms=elapsed,
        diagnostic_phase=None if pub_ok else "oracle_public",
        diagnostic_code=("R_TIMEOUT" if hid_to else (None if pub_ok else "ORACLE_FAIL")),
        public_feedback="" if pub_ok else pub_fb,
        timed_out=pub_to or hid_to,
        sandbox_backend=hid_sbx or pub_sbx,
    )


def verify_axl(
    source: str,
    variant: str,
    task: dict[str, Any],
    *,
    sandbox_cfg: SandboxConfig | None = None,
) -> VerificationResult:
    """
    Verify AXL candidate strictly without fabricating functional pass flags.

    - If `AXL_BIN` points to Codex's verified `axl` executable, `axl check` populates ONLY
      `syntax_valid` and `semantic_valid`.
    - Functional correctness (`public_tests_passed`, `hidden_tests_passed`) requires running
      all applicable vectors through a verified `axl run` driver. Until Codex's `axl run`
      supports parameterized vector execution for the surface, those fields MUST remain `None`
      (unmeasured) and are NEVER inferred from `axl check` or textual reference matching.
    """
    t0 = time.perf_counter()
    axl_bin = os.environ.get("AXL_BIN")
    if axl_bin and Path(axl_bin).exists():
        with tempfile.TemporaryDirectory(prefix="axl_gen_bin_") as tmp:
            tmp_dir = Path(tmp)
            p = tmp_dir / "cand.axl"
            p.write_text(source, encoding="utf-8", newline="\n")
            res = run_isolated_command([axl_bin, "check", "--surface", variant, str(p)], cwd=tmp_dir, cfg=sandbox_cfg)
            check_ok = (res.exit_code == 0) and (not res.timed_out)
            return VerificationResult(
                syntax_valid=check_ok,
                semantic_valid=check_ok,
                # CRITICAL P0 #3: `axl check` does NOT prove functional correctness!
                public_tests_passed=None,
                hidden_tests_passed=None,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase=None if check_ok else "axl_check",
                diagnostic_code=None if check_ok else "AXL_CHECK_ERR",
                public_feedback="" if check_ok else (res.stderr[:400] or "axl check failed"),
                timed_out=res.timed_out,
                sandbox_backend=res.sandbox_backend,
            )

    # No verified AXL compiler/runtime available: mark all execution/verification metrics unmeasured (`None`)!
    return VerificationResult(
        syntax_valid=None,
        semantic_valid=None,
        public_tests_passed=None,
        hidden_tests_passed=None,
        validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        diagnostic_phase="unexecuted",
        diagnostic_code="AXL_RUNTIME_UNAVAILABLE",
        public_feedback="Verified AXL frontend/runtime (`AXL_BIN`) not available; metrics marked unmeasured.",
        timed_out=False,
        sandbox_backend=None,
    )


def verify_candidate(
    source: str,
    variant: str,
    task: dict[str, Any],
    *,
    sandbox_cfg: SandboxConfig | None = None,
    eval_vectors_override: list[dict[str, Any]] | None = None,
) -> VerificationResult:
    if variant == "python":
        return verify_python(source, task, sandbox_cfg=sandbox_cfg, eval_vectors_override=eval_vectors_override)
    if variant == "rust":
        return verify_rust(source, task, sandbox_cfg=sandbox_cfg, eval_vectors_override=eval_vectors_override)
    return verify_axl(source, variant, task, sandbox_cfg=sandbox_cfg)
