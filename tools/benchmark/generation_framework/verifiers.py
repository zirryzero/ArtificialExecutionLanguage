"""
Hardened language verifiers & trusted parent-side functional oracles (Phase 1B Final Hardening).

Security & oracle integrity guarantees:
1. Python: ZERO in-process `exec()`. Child process receives ONLY input args (NEVER expected outputs),
   runs inside isolated sandbox, and emits raw typed observations verified in the trusted parent.
2. Rust: BOTH compilation (`rustc --edition 2021 -C overflow-checks=on`) AND execution run inside
   the isolated sandbox (clean credential-free env, CPU/memory/process/output/wall-clock limits,
   plus `#![forbid(unsafe_code)]` and compile-time macro pre-filter blocking `include_str!`/`env!`).
   The compiled driver contains ZERO expected outputs and ZERO `"ALL_PASS"` pass/fail logic;
   it emits raw typed JSON observations per vector to stderr while preserving candidate stdout
   separately, and classifies exact Rust trap payloads (`R_ZERO`, `R_OVERFLOW`, `R_ASSERT` vs
   rejected `R_PANIC_OTHER`).
3. AXL: Adopts Codex's authoritative production CLI contract (`docs/benchmark-invocation.md`,
   `infija@1`, wire schema 1):
   - Version-based capability detection via `axl --version` (never `--help`).
   - Surface pinning (`--surface infija@1` for reference `infija`).
   - Tagged return values (`value.type`, `value.value` with exact i64 decimal strings), `output`, `code`, `fuel_used`.
   - Exit code semantics: 0 success, 2 source rejection, 3 runtime trap/resource exhaustion, 4 host/CLI/config error.
   - Strict separation of `passed`, `incorrect_program`, `syntax_or_semantic_error`,
     `unsupported_surface`, `infrastructure_error`, and `unmeasured`.
   NEVER fabricates functional results from `axl check` or reference text matching.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import py_compile
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .sandbox import SandboxConfig, SandboxResult, run_isolated_command, run_isolated_python_vectors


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
    outcome_category: str | None = None
    fuel_used_total: int | None = None


# ---------------------------------------------------------------------------
# Python Verifier (Isolated Compilation + Trusted Parent-Side Oracle)
# ---------------------------------------------------------------------------

def verify_python(
    source: str,
    task: dict[str, Any],
    *,
    sandbox_cfg: SandboxConfig | None = None,
    eval_vectors_override: list[dict[str, Any]] | None = None,
) -> VerificationResult:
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
                outcome_category="syntax_or_semantic_error",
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
            outcome_category="incorrect_program",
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
            outcome_category="incorrect_program",
        )

    all_passed = bool(pub_ok and hid_ok)
    return VerificationResult(
        syntax_valid=True,
        semantic_valid=True,
        public_tests_passed=pub_ok,
        hidden_tests_passed=all_passed,
        validation_ms=elapsed,
        diagnostic_phase=None if pub_ok else "oracle_public",
        diagnostic_code=None if pub_ok else "ORACLE_FAIL",
        public_feedback="" if pub_ok else pub_msg,
        timed_out=False,
        sandbox_backend=hid_sbx.sandbox_backend,
        outcome_category="passed" if all_passed else "incorrect_program",
    )


# ---------------------------------------------------------------------------
# Rust Verifier (Isolated Compilation + Trusted Parent-Side Value Oracle)
# ---------------------------------------------------------------------------

# Pre-filter blocking compile-time host file/env access and crate escapes
_FORBIDDEN_RUST_PATTERNS = [
    (re.compile(r"\binclude_str\s*!"), "include_str!"),
    (re.compile(r"\binclude_bytes\s*!"), "include_bytes!"),
    (re.compile(r"\binclude\s*!"), "include!"),
    (re.compile(r"\boption_env\s*!"), "option_env!"),
    (re.compile(r"\benv\s*!"), "env!"),
    (re.compile(r"#\s*\[?\s*!?\s*\[?\s*path\s*="), "#[path=...]"),
    (re.compile(r"\bextern\s+crate\b"), "extern crate"),
    (re.compile(r"\bunsafe\b"), "unsafe"),
]

_RUSTC_CACHE: tuple[str, tuple[str, ...], tuple[str, ...]] | None = None


def _resolve_rustc_toolchain() -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """Resolve direct toolchain `rustc` path (bypassing rustup proxy so clean env works without $HOME)."""
    global _RUSTC_CACHE
    if _RUSTC_CACHE is not None:
        return _RUSTC_CACHE
    rustc_bin: str | None = None
    rustup = shutil.which("rustup")
    if rustup:
        try:
            proc = subprocess.run([rustup, "which", "rustc"], capture_output=True, text=True, timeout=5, check=False)
            if proc.returncode == 0 and proc.stdout.strip():
                rustc_bin = proc.stdout.strip()
        except Exception:
            pass
    if not rustc_bin:
        rustc_bin = shutil.which("rustc") or "rustc"
    rustc_path = Path(rustc_bin).resolve()
    bin_dir = str(rustc_path.parent)
    toolchain_root = str(rustc_path.parents[1]) if len(rustc_path.parents) >= 2 else bin_dir
    _RUSTC_CACHE = (str(rustc_path), (toolchain_root,), (bin_dir,))
    return _RUSTC_CACHE


def _make_rustc_sandbox_cfg(base_cfg: SandboxConfig | None) -> SandboxConfig:
    _, ro_binds, path_dirs = _resolve_rustc_toolchain()
    req_approved = base_cfg.require_approved_sandbox if base_cfg else False
    return SandboxConfig(
        wall_timeout_s=25.0,
        cpu_timeout_s=20.0,
        memory_limit_bytes=3 * 1024 * 1024 * 1024,  # 3 GiB virtual AS cap for rustc/LLVM + linker
        max_output_bytes=262_144,
        max_processes=16,
        max_file_write_bytes=64 * 1024 * 1024,  # 64 MiB max compiled artifact size
        writable_work_dir=True,
        compiler_mode=True,
        extra_ro_binds=ro_binds,
        extra_path_dirs=path_dirs,
        require_approved_sandbox=req_approved,
    )


def _compile_rust_isolated(
    rs_path: Path,
    out_path: Path,
    *,
    cwd: Path,
    crate_type: str | None = None,
    base_cfg: SandboxConfig | None = None,
) -> SandboxResult:
    """Compile untrusted Rust source INSIDE the isolated sandbox (no secrets, bounded CPU/mem/time)."""
    rustc_bin, _, _ = _resolve_rustc_toolchain()
    cmd = [rustc_bin, "--edition", "2021", "-C", "overflow-checks=on", "-C", "codegen-units=1"]
    if crate_type:
        cmd.extend(["--crate-type", crate_type])
    cmd.extend([str(rs_path), "-o", str(out_path)])
    return run_isolated_command(cmd, cwd=cwd, cfg=_make_rustc_sandbox_cfg(base_cfg))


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


def _strip_candidate_main_if_present(source: str) -> str:
    return re.sub(r"\bfn\s+main\s*\(", "fn __candidate_unused_main(", source)


def _build_rust_observer_driver(candidate_source: str, task: dict[str, Any], vectors: list[dict[str, Any]]) -> str:
    """
    Build a Rust observer driver that contains ZERO expected outputs and ZERO pass/fail checks!
    Invokes ONE vector specified by argv[1], captures exact panic payloads to classify trap codes,
    and writes a single raw typed JSON observation to stderr (keeping candidate stdout cleanly separate).
    """
    clean_cand = _strip_candidate_main_if_present(candidate_source)
    entry = task["entry_fn"]
    ptypes = task["param_types"]
    rtype = task["return_type"]

    # JSON serialization helpers implemented in pure Rust std (no external crates!)
    json_helpers = r'''
trait __AxlJson {
    fn __axl_type(&self) -> &'static str;
    fn __axl_json(&self) -> String;
}
fn __json_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}
impl __AxlJson for i64 {
    fn __axl_type(&self) -> &'static str { "int" }
    fn __axl_json(&self) -> String { self.to_string() }
}
impl __AxlJson for bool {
    fn __axl_type(&self) -> &'static str { "bool" }
    fn __axl_json(&self) -> String { if *self { "true".to_string() } else { "false".to_string() } }
}
impl __AxlJson for &str {
    fn __axl_type(&self) -> &'static str { "str" }
    fn __axl_json(&self) -> String { __json_escape(self) }
}
impl __AxlJson for String {
    fn __axl_type(&self) -> &'static str { "str" }
    fn __axl_json(&self) -> String { __json_escape(self) }
}
impl __AxlJson for () {
    fn __axl_type(&self) -> &'static str { "unit" }
    fn __axl_json(&self) -> String { "null".to_string() }
}
impl __AxlJson for Vec<i64> {
    fn __axl_type(&self) -> &'static str { "list<int>" }
    fn __axl_json(&self) -> String {
        let items: Vec<String> = self.iter().map(|x| x.to_string()).collect();
        format!("[{}]", items.join(","))
    }
}
impl __AxlJson for Vec<(String, i64)> {
    fn __axl_type(&self) -> &'static str { "list<(str,int)>" }
    fn __axl_json(&self) -> String {
        let items: Vec<String> = self.iter().map(|(k, v)| format!("[{},{}]", __json_escape(k), v)).collect();
        format!("[{}]", items.join(","))
    }
}
fn __classify_panic(payload: Box<dyn std::any::Any + Send>) -> (&'static str, String) {
    let msg = if let Some(s) = payload.downcast_ref::<&str>() {
        (*s).to_string()
    } else if let Some(s) = payload.downcast_ref::<String>() {
        s.clone()
    } else {
        String::new()
    };
    let code = if msg.contains("divide by zero") || msg.contains("divisor of zero") {
        "R_ZERO"
    } else if msg.contains("with overflow") {
        "R_OVERFLOW"
    } else if msg == "b_pos" || msg.starts_with("assertion failed") || msg.starts_with("assertion `") {
        "R_ASSERT"
    } else {
        "R_PANIC_OTHER"
    };
    (code, msg)
}
'''

    lines = [
        "#![forbid(unsafe_code)]",
        "#![allow(dead_code, unused_variables, unused_imports, unused_mut)]",
        "use std::panic;",
        "use std::env;",
        clean_cand,
        json_helpers,
        "fn main() {",
        "    let args: Vec<String> = env::args().collect();",
        "    let idx: usize = args.get(1).and_then(|s| s.parse().ok()).unwrap_or(usize::MAX);",
        "    // Suppress default panic stderr banner so stderr carries ONLY the single JSON observation",
        "    panic::set_hook(Box::new(|_| {}));",
        "    match idx {",
    ]
    for idx, vec in enumerate(vectors):
        args_s = ",".join(_rs_lit(a, t) for a, t in zip(vec["args"], ptypes))
        lines.append(f"        {idx} => {{")
        lines.append(f"            match panic::catch_unwind(|| {{ {entry}({args_s}) }}) {{")
        lines.append("                Ok(val) => {")
        lines.append(
            f'                    eprintln!(r#"{{{{"idx":{idx},"status":"ok","type":"{{}}","value":{{}},"trap":null,"trap_msg":null}}}}"#, val.__axl_type(), val.__axl_json());'
        )
        lines.append("                }")
        lines.append("                Err(p) => {")
        lines.append("                    let (code, msg) = __classify_panic(p);")
        lines.append(
            f'                    eprintln!(r#"{{{{"idx":{idx},"status":"trap","type":null,"value":null,"trap":"{{}}","trap_msg":{{}}}}}}"#, code, __json_escape(&msg));'
        )
        lines.append("                }")
        lines.append("            }")
        lines.append("        }")
    lines.append("        _ => std::process::exit(3),")
    lines.append("    }")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _evaluate_rust_vectors_trusted_parent(
    candidate_source: str,
    task: dict[str, Any],
    vectors: list[dict[str, Any]],
    sandbox_cfg: SandboxConfig | None,
) -> tuple[bool, bool, bool, str, bool, str | None]:
    """
    Compile Rust observer binary inside sandbox, run ONE vector per isolated execution,
    and perform ALL oracle checks (exact type, value, stdout, exact trap code) in trusted parent!
    """
    driver_src = _build_rust_observer_driver(candidate_source, task, vectors)
    exec_cfg = sandbox_cfg or SandboxConfig()
    rtype = task["return_type"]

    with tempfile.TemporaryDirectory(prefix="axl_gen_rs_") as tmp:
        tmp_dir = Path(tmp)
        rs_path = tmp_dir / "observer.rs"
        exe_path = tmp_dir / ("observer.exe" if os.name == "nt" else "observer")
        rs_path.write_text(driver_src, encoding="utf-8", newline="\n")

        comp = _compile_rust_isolated(rs_path, exe_path, cwd=tmp_dir, base_cfg=exec_cfg)
        if comp.timed_out:
            return False, False, False, "Rust compilation timed out.", True, comp.sandbox_backend
        if comp.exit_code != 0:
            err = comp.stderr
            is_syntax = ("expected" in err and "found" in err) or "unexpected" in err or "unclosed delimiter" in err
            return False, is_syntax, False, err[:400], False, comp.sandbox_backend

        last_backend = comp.sandbox_backend
        for idx, vec in enumerate(vectors):
            res = run_isolated_command([str(exe_path), str(idx)], cwd=tmp_dir, cfg=exec_cfg)
            last_backend = res.sandbox_backend
            if res.timed_out:
                return True, False, False, f"Rust execution timed out on vector {idx}.", True, res.sandbox_backend
            if res.output_limit_exceeded:
                return True, False, False, f"Rust output limit exceeded on vector {idx}.", False, res.sandbox_backend
            if res.exit_code != 0:
                return True, False, False, f"Rust non-zero exit_code={res.exit_code} on vector {idx}", False, res.sandbox_backend

            # Strict single-line JSON observation on stderr (blocks exit(0) spoofing & multi-line injection!)
            err_lines = [ln for ln in res.stderr.splitlines() if ln.strip()]
            if len(err_lines) != 1:
                return True, False, False, f"missing_or_corrupt_rust_observation:idx={idx}:lines={len(err_lines)}", False, res.sandbox_backend
            try:
                obs = json.loads(err_lines[0])
            except Exception as exc:
                return True, False, False, f"invalid_rust_observation_json:idx={idx}:{exc}", False, res.sandbox_backend

            if obs.get("idx") != idx:
                return True, False, False, f"observation_idx_mismatch:idx={idx}", False, res.sandbox_backend

            exp_trap = vec.get("expected_trap")
            obs_trap = obs.get("trap")

            if rtype == "unit":
                if res.stdout != vec["expected_stdout"]:
                    return True, False, False, f"stdout_mismatch:idx={idx}", False, res.sandbox_backend
                if obs_trap != exp_trap:
                    return True, False, False, f"trap_mismatch:idx={idx}:expected={exp_trap}:got={obs_trap}", False, res.sandbox_backend
                if exp_trap is None and obs.get("type") != "unit":
                    return True, False, False, f"type_mismatch:idx={idx}:expected=unit", False, res.sandbox_backend
            elif exp_trap is not None:
                if obs_trap != exp_trap:
                    return True, False, False, f"trap_mismatch:idx={idx}:expected={exp_trap}:got={obs_trap}", False, res.sandbox_backend
                if vec.get("expected_trap_msg") and obs.get("trap_msg") != vec["expected_trap_msg"]:
                    return True, False, False, f"trap_msg_mismatch:idx={idx}", False, res.sandbox_backend
            else:
                if obs_trap is not None:
                    return True, False, False, f"unexpected_trap:idx={idx}:{obs_trap}", False, res.sandbox_backend
                if res.stdout != "":
                    return True, False, False, f"unexpected_stdout_on_value_fn:idx={idx}", False, res.sandbox_backend
                if obs.get("type") != rtype:
                    return True, False, False, f"type_mismatch:idx={idx}:expected={rtype}:got={obs.get('type')}", False, res.sandbox_backend
                if obs.get("value") != vec["expected"] or type(obs.get("value")) is not type(vec["expected"]):
                    return True, False, False, f"value_mismatch:idx={idx}", False, res.sandbox_backend

        return True, False, True, "", False, last_backend


def verify_rust(
    source: str,
    task: dict[str, Any],
    *,
    sandbox_cfg: SandboxConfig | None = None,
    eval_vectors_override: list[dict[str, Any]] | None = None,
) -> VerificationResult:
    """Verify Rust candidate via isolated compilation + trusted parent-side vector oracle."""
    t0 = time.perf_counter()

    # Pre-filter compile-time file/env macros & unsafe code
    for pat, label in _FORBIDDEN_RUST_PATTERNS:
        if pat.search(source):
            return VerificationResult(
                syntax_valid=True,
                semantic_valid=False,
                public_tests_passed=False,
                hidden_tests_passed=False,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase="sandbox_policy",
                diagnostic_code="RUST_FORBIDDEN_CONSTRUCT",
                public_feedback=f"Disallowed Rust construct in sandboxed benchmark: {label}",
            )

    # Step 1: Isolated syntax & type check of candidate alone (`--crate-type lib`)
    with tempfile.TemporaryDirectory(prefix="axl_gen_rs_chk_") as tmp:
        tmp_dir = Path(tmp)
        rs_lib = tmp_dir / "cand.rs"
        rlib = tmp_dir / "libcand.rlib"
        rs_lib.write_text("#![forbid(unsafe_code)]\n" + source, encoding="utf-8", newline="\n")
        chk = _compile_rust_isolated(rs_lib, rlib, cwd=tmp_dir, crate_type="lib", base_cfg=sandbox_cfg)
        if chk.timed_out:
            return VerificationResult(
                syntax_valid=False,
                semantic_valid=False,
                public_tests_passed=False,
                hidden_tests_passed=False,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase="compile",
                diagnostic_code="RUSTC_TIMEOUT",
                public_feedback="Rust compilation timed out.",
                timed_out=True,
                sandbox_backend=chk.sandbox_backend,
            )
        if chk.exit_code != 0:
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
                sandbox_backend=chk.sandbox_backend,
            )

    # Step 2: Public vectors (isolated compile + isolated execution + trusted parent oracle)
    pub_comp, _syn, pub_ok, pub_fb, pub_to, pub_sbx = _evaluate_rust_vectors_trusted_parent(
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
            timed_out=pub_to,
            sandbox_backend=pub_sbx,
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

    # Step 3: Evaluation vectors (never leaked to repair prompt!)
    hidden_vecs = eval_vectors_override if eval_vectors_override is not None else task["hidden_vectors"]
    hid_comp, _hsyn, hid_ok, _hfb, hid_to, hid_sbx = _evaluate_rust_vectors_trusted_parent(
        source, task, hidden_vecs, sandbox_cfg
    )
    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
    all_passed = bool(pub_ok and hid_comp and hid_ok and not hid_to)
    return VerificationResult(
        syntax_valid=True,
        semantic_valid=True,
        public_tests_passed=pub_ok,
        hidden_tests_passed=all_passed,
        validation_ms=elapsed,
        diagnostic_phase=None if pub_ok else "oracle_public",
        diagnostic_code=("R_TIMEOUT" if hid_to else (None if pub_ok else "ORACLE_FAIL")),
        public_feedback="" if pub_ok else pub_fb,
        timed_out=pub_to or hid_to,
        sandbox_backend=hid_sbx or pub_sbx,
        outcome_category="passed" if all_passed else "incorrect_program",
    )


# ---------------------------------------------------------------------------
# AXL Verifier — Production CLI Contract (`docs/benchmark-invocation.md`, wire schema 1)
# ---------------------------------------------------------------------------

def _parse_axl_stderr_diagnostic(stderr: str) -> dict[str, Any] | None:
    """Parse structured JSON diagnostic emitted on stderr by Codex's `axl` CLI."""
    for line in reversed(stderr.splitlines()):
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
            if isinstance(obj, dict) and "code" in obj:
                return obj
        except Exception:
            continue
    return None


def _probe_axl_version(axl_bin: str, cwd: Path, cfg: SandboxConfig | None) -> tuple[bool, dict[str, Any], SandboxResult]:
    """
    Version-based capability detection via `axl --version` (per `docs/benchmark-invocation.md`).
    Never relies on unsupported `--help` (which returns exit 4 `C_USAGE`).
    Expected output: `axl <pkg_ver> <surface@rev...> core@<core_ver>` (exit 0).
    """
    probe = run_isolated_command([axl_bin, "--version"], cwd=cwd, cfg=cfg)
    if probe.timed_out:
        return False, {"error": "axl --version timed out", "code": "R_TIMEOUT"}, probe
    if probe.exit_code != 0:
        diag = _parse_axl_stderr_diagnostic(probe.stderr)
        return (
            False,
            {
                "error": f"axl --version failed rc={probe.exit_code}: {probe.stderr[:200]}",
                "code": (diag.get("code") if diag else "AXL_VERSION_PROBE_FAILED"),
            },
            probe,
        )
    lines = [ln.strip() for ln in probe.stdout.splitlines() if ln.strip()]
    if len(lines) != 1:
        return False, {"error": f"axl --version unexpected stdout lines={len(lines)}", "code": "AXL_VERSION_MALFORMED"}, probe
    parts = lines[0].split()
    if len(parts) < 3 or parts[0] != "axl":
        return False, {"error": f"axl --version unparseable: {lines[0]!r}", "code": "AXL_VERSION_MALFORMED"}, probe

    pkg_version = parts[1]
    surfaces: set[str] = set()
    core_version: str | None = None
    flags: set[str] = set()
    for tok in parts[2:]:
        if tok.startswith("core@"):
            core_version = tok
        elif "@" in tok:
            surfaces.add(tok)
        else:
            flags.add(tok)

    if not surfaces or core_version is None:
        return False, {"error": f"axl --version missing surface/core revision: {lines[0]!r}", "code": "AXL_VERSION_MALFORMED"}, probe

    return (
        True,
        {
            "raw": lines[0],
            "package_version": pkg_version,
            "surfaces": sorted(surfaces),
            "core_version": core_version,
            "supports_invoke": "check-only" not in flags,
        },
        probe,
    )


# Canonical mapping from Phase 1/2 benchmark variant keys to Codex CLI surface family names
_VARIANT_TO_SURFACE_BASE: dict[str, str] = {
    "infija": "infija",
    "arbol": "arbol",
    "prefija": "prefija",
    "posfija": "posfija",
    "filas": "filas",
    "exp04_type_inferred": "exp04",
    "exp05_tokenizer_aware_ops": "exp05",
    "exp07_fixed_arity_prefix": "exp07",
    "exp04": "exp04",
    "exp05": "exp05",
    "exp07": "exp07",
}


def discover_axl_capabilities(
    axl_bin: str | None = None,
    *,
    sandbox_cfg: SandboxConfig | None = None,
) -> dict[str, Any]:
    """
    Runtime surface & capability discovery via Codex's authoritative `axl --version` contract.
    Never relies on unsupported `--help`. Returns machine-readable discovery info including
    available pinned surfaces (e.g. `infija@1`, `exp04@1`, `exp05@1`, `exp07@1`, `arbol@1`).
    """
    target = axl_bin or os.environ.get("AXL_BIN")
    if not target or not Path(target).is_file():
        return {
            "available": False,
            "axl_bin": target,
            "raw_version": None,
            "package_version": None,
            "core_version": None,
            "surfaces": [],
            "supports_invoke": False,
            "error": "AXL_BIN not configured or executable not found",
        }
    with tempfile.TemporaryDirectory(prefix="axl_discover_") as td:
        v_ok, v_info, _sbx = _probe_axl_version(target, Path(td), sandbox_cfg)
    if not v_ok:
        return {
            "available": False,
            "axl_bin": str(Path(target).resolve()),
            "raw_version": None,
            "package_version": None,
            "core_version": None,
            "surfaces": [],
            "supports_invoke": False,
            "error": v_info.get("error"),
        }
    return {
        "available": True,
        "axl_bin": str(Path(target).resolve()),
        "raw_version": v_info["raw"],
        "package_version": v_info["package_version"],
        "core_version": v_info["core_version"],
        "surfaces": v_info["surfaces"],
        "supports_invoke": v_info["supports_invoke"],
        "error": None,
    }


def _resolve_surface_pin(variant: str, supported_surfaces: list[str]) -> str | None:
    """
    Resolve a benchmark variant name to a pinned surface revision advertised by `axl --version`.
    Supports exact pins (`infija@1`, `exp05@1`) as well as benchmark corpus keys
    (`infija`, `arbol`, `exp04_type_inferred`, `exp05_tokenizer_aware_ops`, `exp07_fixed_arity_prefix`).
    """
    supported = set(supported_surfaces)
    if variant in supported:
        return variant
    base = _VARIANT_TO_SURFACE_BASE.get(variant, variant)
    if f"{base}@1" in supported:
        return f"{base}@1"
    # Fall back to highest advertised integer revision for the exact base surface name
    matching: list[tuple[int, str]] = []
    prefix = f"{base}@"
    for s in supported_surfaces:
        if s.startswith(prefix):
            rev_str = s[len(prefix):]
            if rev_str.isdigit():
                matching.append((int(rev_str), s))
    if matching:
        matching.sort(reverse=True)
        return matching[0][1]
    return None


def _encode_axl_args_json(args: list[Any]) -> str:
    """
    Encode AXL v0.1 scalar arguments using Codex's portable wire representation:
    - integers use exact canonical decimal strings `{"int": "..."}` (zero float64 precision loss)
    - bool/str/None map directly to JSON booleans/strings/null
    """
    encoded: list[Any] = []
    for val in args:
        if type(val) is bool:
            encoded.append(val)
        elif type(val) is int:
            encoded.append({"int": str(val)})
        elif type(val) is str:
            encoded.append(val)
        elif val is None:
            encoded.append(None)
        else:
            raise ValueError(f"Unsupported AXL v0.1 scalar argument type: {type(val).__name__}")
    return json.dumps(encoded, ensure_ascii=False, separators=(",", ":"))


def _decode_axl_tagged_value(val_obj: Any, expected_type: str) -> tuple[bool, Any, str]:
    """Decode and strictly type-check Codex wire schema 1 tagged value `{type, value}`."""
    if not isinstance(val_obj, dict) or "type" not in val_obj or "value" not in val_obj:
        return False, None, "malformed_tagged_value"
    vtype = val_obj["type"]
    raw_val = val_obj["value"]
    if vtype != expected_type:
        return False, None, f"type_mismatch:expected={expected_type}:got={vtype}"
    if vtype == "int":
        if type(raw_val) is not str:
            return False, None, f"int_not_decimal_string:got={type(raw_val).__name__}"
        try:
            parsed = int(raw_val, 10)
        except ValueError:
            return False, None, f"invalid_int_decimal_string:{raw_val!r}"
        if str(parsed) != raw_val:
            return False, None, f"non_canonical_int_string:{raw_val!r}"
        return True, parsed, ""
    if vtype == "bool":
        if type(raw_val) is not bool:
            return False, None, f"bool_type_error:got={type(raw_val).__name__}"
        return True, raw_val, ""
    if vtype == "str":
        if type(raw_val) is not str:
            return False, None, f"str_type_error:got={type(raw_val).__name__}"
        return True, raw_val, ""
    if vtype == "unit":
        if raw_val is not None:
            return False, None, f"unit_value_not_null:got={raw_val!r}"
        return True, None, ""
    return False, None, f"unsupported_return_type:{vtype}"


def _eval_axl_vectors_via_invoke(
    axl_bin: str,
    src_path: Path,
    surface_pin: str,
    task: dict[str, Any],
    vectors: list[dict[str, Any]],
    cwd: Path,
    cfg: SandboxConfig | None,
) -> dict[str, Any]:
    """
    Execute ALL vectors of a split via Codex's authoritative CLI contract:
      axl invoke --surface <surface_pin> --function <entry_fn> --args-json <JSON> <file.axl>

    Wire schema 1 exit codes:
      0 -> ok observation on stdout (`value.type`, `value.value`, `output`, `fuel_used`, `code: null`)
      2 -> source rejection (stderr only)
      3 -> runtime trap or interpreter resource exhaustion (observation on stdout + diagnostic on stderr)
      4 -> host / CLI / configuration / arg-decoding error (infrastructure failure, NOT wrong candidate)
    """
    rtype = task["return_type"]
    last_backend: str | None = None
    fuel_total = 0
    passed_count = 0
    first_failure_msg = ""
    first_failure_code: str | None = None
    any_timeout = False

    for idx, vec in enumerate(vectors):
        try:
            args_json = _encode_axl_args_json(vec["args"])
        except ValueError as exc:
            return {
                "status": "unsupported_surface",
                "passed": None,
                "passed_count": passed_count,
                "total": len(vectors),
                "feedback": str(exc),
                "code": "AXL_UNSUPPORTED_ARG_TYPE",
                "timed_out": False,
                "sandbox_backend": last_backend,
                "fuel_used_total": None,
            }

        res = run_isolated_command(
            [
                axl_bin,
                "invoke",
                "--surface",
                surface_pin,
                "--function",
                task["entry_fn"],
                "--args-json",
                args_json,
                str(src_path),
            ],
            cwd=cwd,
            cfg=cfg,
        )
        last_backend = res.sandbox_backend

        if res.timed_out:
            any_timeout = True
            return {
                "status": "incorrect_program",
                "passed": False,
                "passed_count": passed_count,
                "total": len(vectors),
                "feedback": f"axl invoke timed out on vector {idx}",
                "code": "R_TIMEOUT",
                "timed_out": True,
                "sandbox_backend": last_backend,
                "fuel_used_total": fuel_total,
            }
        if res.output_limit_exceeded:
            if not first_failure_msg:
                first_failure_msg = f"axl invoke exceeded OS output limit on vector {idx}"
                first_failure_code = "R_OUTPUT"
            continue

        # Exit 4: CLI / host / configuration / argument decoding error -> infrastructure failure
        if res.exit_code == 4:
            diag = _parse_axl_stderr_diagnostic(res.stderr)
            d_code = diag.get("code") if diag else "AXL_CLI_ERROR"
            if d_code == "C_USAGE":
                return {
                    "status": "unmeasured",
                    "passed": None,
                    "passed_count": passed_count,
                    "total": len(vectors),
                    "feedback": "axl binary rejected `invoke` subcommand with C_USAGE; functional metrics unmeasured.",
                    "code": "AXL_INVOKE_UNAVAILABLE",
                    "timed_out": False,
                    "sandbox_backend": last_backend,
                    "fuel_used_total": None,
                }
            return {
                "status": "infrastructure_error",
                "passed": None,
                "passed_count": passed_count,
                "total": len(vectors),
                "feedback": f"axl invoke host/config error (exit 4) on vector {idx}: {res.stderr[:240]}",
                "code": str(d_code),
                "timed_out": False,
                "sandbox_backend": last_backend,
                "fuel_used_total": None,
            }

        # Exit 2: source rejection
        if res.exit_code == 2:
            diag = _parse_axl_stderr_diagnostic(res.stderr)
            return {
                "status": "syntax_or_semantic_error",
                "passed": False,
                "passed_count": passed_count,
                "total": len(vectors),
                "feedback": f"axl invoke source rejection (exit 2) on vector {idx}: {res.stderr[:240]}",
                "code": str(diag.get("code")) if diag else "AXL_SOURCE_REJECTED",
                "timed_out": False,
                "sandbox_backend": last_backend,
                "fuel_used_total": None,
            }

        if res.exit_code not in (0, 3):
            return {
                "status": "infrastructure_error",
                "passed": None,
                "passed_count": passed_count,
                "total": len(vectors),
                "feedback": f"axl invoke unexpected exit_code={res.exit_code} on vector {idx}: {res.stderr[:200]}",
                "code": "AXL_UNEXPECTED_EXIT",
                "timed_out": False,
                "sandbox_backend": last_backend,
                "fuel_used_total": None,
            }

        raw_lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
        if len(raw_lines) != 1:
            return {
                "status": "infrastructure_error",
                "passed": None,
                "passed_count": passed_count,
                "total": len(vectors),
                "feedback": f"axl invoke protocol error on vector {idx}: expected 1 JSON line, got {len(raw_lines)}",
                "code": "AXL_PROTOCOL_ERROR",
                "timed_out": False,
                "sandbox_backend": last_backend,
                "fuel_used_total": None,
            }
        try:
            obs = json.loads(raw_lines[0])
        except Exception as exc:
            return {
                "status": "infrastructure_error",
                "passed": None,
                "passed_count": passed_count,
                "total": len(vectors),
                "feedback": f"axl invoke invalid JSON on vector {idx}: {exc}",
                "code": "AXL_PROTOCOL_ERROR",
                "timed_out": False,
                "sandbox_backend": last_backend,
                "fuel_used_total": None,
            }

        if not isinstance(obs, dict) or obs.get("schema") != 1:
            return {
                "status": "infrastructure_error",
                "passed": None,
                "passed_count": passed_count,
                "total": len(vectors),
                "feedback": f"axl invoke unsupported wire schema on vector {idx}: {obs.get('schema') if isinstance(obs, dict) else None!r}",
                "code": "AXL_SCHEMA_MISMATCH",
                "timed_out": False,
                "sandbox_backend": last_backend,
                "fuel_used_total": None,
            }

        fuel_raw = obs.get("fuel_used")
        if isinstance(fuel_raw, str) and fuel_raw.isdigit():
            fuel_total += int(fuel_raw, 10)
        elif type(fuel_raw) is int and fuel_raw >= 0:
            fuel_total += fuel_raw

        obs_status = obs.get("status")
        obs_code = obs.get("code")
        obs_output = obs.get("output")
        if type(obs_output) is not str:
            return {
                "status": "infrastructure_error",
                "passed": None,
                "passed_count": passed_count,
                "total": len(vectors),
                "feedback": f"axl invoke missing string `output` field on vector {idx}",
                "code": "AXL_PROTOCOL_ERROR",
                "timed_out": False,
                "sandbox_backend": last_backend,
                "fuel_used_total": None,
            }

        exp_trap = vec.get("expected_trap")
        exp_stdout = vec.get("expected_stdout", "")

        vec_err = ""
        vec_code = "ORACLE_FAIL"
        if res.exit_code == 0:
            if obs_status != "ok" or obs_code is not None:
                return {
                    "status": "infrastructure_error",
                    "passed": None,
                    "passed_count": passed_count,
                    "total": len(vectors),
                    "feedback": f"axl invoke exit 0 inconsistent observation on vector {idx}: status={obs_status!r} code={obs_code!r}",
                    "code": "AXL_PROTOCOL_ERROR",
                    "timed_out": False,
                    "sandbox_backend": last_backend,
                    "fuel_used_total": None,
                }
            if exp_trap is not None:
                vec_err = f"axl trap_mismatch on vector {idx}: expected={exp_trap} got=None"
            elif obs_output != exp_stdout:
                vec_err = f"axl output_mismatch on vector {idx}: expected={exp_stdout!r} got={obs_output!r}"
            else:
                dec_ok, dec_val, dec_err = _decode_axl_tagged_value(obs.get("value"), rtype)
                if not dec_ok:
                    vec_err = f"axl value_decode_fail on vector {idx}: {dec_err}"
                elif rtype != "unit" and (dec_val != vec["expected"] or type(dec_val) is not type(vec["expected"])):
                    vec_err = f"axl value_mismatch on vector {idx}: expected={vec['expected']!r} got={dec_val!r}"
        else:
            # res.exit_code == 3: runtime trap or interpreter resource exhaustion
            if obs_status != "error" or obs.get("value") is not None or not isinstance(obs_code, str):
                return {
                    "status": "infrastructure_error",
                    "passed": None,
                    "passed_count": passed_count,
                    "total": len(vectors),
                    "feedback": f"axl invoke exit 3 inconsistent observation on vector {idx}: status={obs_status!r} code={obs_code!r}",
                    "code": "AXL_PROTOCOL_ERROR",
                    "timed_out": False,
                    "sandbox_backend": last_backend,
                    "fuel_used_total": None,
                }
            if exp_trap is None:
                vec_err = f"axl unexpected_trap on vector {idx}: got={obs_code}"
                vec_code = obs_code
            elif obs_code != exp_trap:
                vec_err = f"axl trap_mismatch on vector {idx}: expected={exp_trap} got={obs_code}"
                vec_code = obs_code
            elif obs_output != exp_stdout:
                vec_err = f"axl output_mismatch_before_trap on vector {idx}: expected={exp_stdout!r} got={obs_output!r}"

        if vec_err:
            if not first_failure_msg:
                first_failure_msg = vec_err
                first_failure_code = vec_code
        else:
            passed_count += 1

    all_ok = passed_count == len(vectors)
    return {
        "status": "passed" if all_ok else "incorrect_program",
        "passed": all_ok,
        "passed_count": passed_count,
        "total": len(vectors),
        "feedback": "" if all_ok else first_failure_msg,
        "code": None if all_ok else first_failure_code,
        "timed_out": any_timeout,
        "sandbox_backend": last_backend,
        "fuel_used_total": fuel_total,
    }


def verify_axl(
    source: str,
    variant: str,
    task: dict[str, Any],
    *,
    sandbox_cfg: SandboxConfig | None = None,
    eval_vectors_override: list[dict[str, Any]] | None = None,
) -> VerificationResult:
    """
    Verify AXL candidate strictly against Codex's production CLI contract (`docs/benchmark-invocation.md`):
    - Missing `AXL_BIN` -> `outcome_category="unmeasured"`, all boolean flags `None`.
    - Version probe via `axl --version` (never `--help`); probe failure -> `infrastructure_error` (`None` flags).
    - Unsupported surface -> `unsupported_surface` (`None` flags; never misclassified as incorrect program!).
    - `axl check --surface <pin>` -> exit 0 valid, exit 2 `syntax_or_semantic_error`, exit 4 `infrastructure_error`.
    - `axl invoke --surface <pin> --function <entry_fn> --args-json <JSON>` -> trusted parent-side oracle
      evaluating wire schema 1 (`value.type`, `value.value` decimal string, `output`, `code`, `fuel_used`).
    """
    t0 = time.perf_counter()
    axl_bin = os.environ.get("AXL_BIN")
    if not axl_bin or not Path(axl_bin).exists():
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
            outcome_category="unmeasured",
        )

    with tempfile.TemporaryDirectory(prefix="axl_gen_bin_") as tmp:
        tmp_dir = Path(tmp)
        p = tmp_dir / "cand.axl"
        p.write_text(source, encoding="utf-8", newline="\n")

        # Step 1: Version-based capability & surface discovery via `axl --version`
        v_ok, v_info, v_sbx = _probe_axl_version(axl_bin, tmp_dir, sandbox_cfg)
        if not v_ok:
            return VerificationResult(
                syntax_valid=None,
                semantic_valid=None,
                public_tests_passed=None,
                hidden_tests_passed=None,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase="infrastructure",
                diagnostic_code=v_info.get("code", "AXL_VERSION_PROBE_FAILED"),
                public_feedback=v_info.get("error", "axl --version failed"),
                timed_out=v_sbx.timed_out,
                sandbox_backend=v_sbx.sandbox_backend,
                outcome_category="infrastructure_error",
            )

        surface_pin = _resolve_surface_pin(variant, v_info["surfaces"])
        if surface_pin is None:
            return VerificationResult(
                syntax_valid=None,
                semantic_valid=None,
                public_tests_passed=None,
                hidden_tests_passed=None,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase="surface",
                diagnostic_code="AXL_SURFACE_UNSUPPORTED",
                public_feedback=(
                    f"Surface {variant!r} is not supported by {v_info['raw']!r} "
                    f"(supported: {v_info['surfaces']}); metrics marked unmeasured."
                ),
                timed_out=False,
                sandbox_backend=v_sbx.sandbox_backend,
                outcome_category="unsupported_surface",
            )

        # Step 2: `axl check --surface <pin> <file.axl>`
        chk = run_isolated_command([axl_bin, "check", "--surface", surface_pin, str(p)], cwd=tmp_dir, cfg=sandbox_cfg)
        if chk.timed_out:
            return VerificationResult(
                syntax_valid=None,
                semantic_valid=None,
                public_tests_passed=None,
                hidden_tests_passed=None,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase="infrastructure",
                diagnostic_code="R_TIMEOUT",
                public_feedback="axl check timed out.",
                timed_out=True,
                sandbox_backend=chk.sandbox_backend,
                outcome_category="infrastructure_error",
            )
        if chk.exit_code == 4:
            diag = _parse_axl_stderr_diagnostic(chk.stderr)
            return VerificationResult(
                syntax_valid=None,
                semantic_valid=None,
                public_tests_passed=None,
                hidden_tests_passed=None,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase="infrastructure",
                diagnostic_code=str(diag.get("code")) if diag else "AXL_CLI_ERROR",
                public_feedback=chk.stderr[:400] or "axl check host/config error (exit 4)",
                timed_out=False,
                sandbox_backend=chk.sandbox_backend,
                outcome_category="infrastructure_error",
            )
        if chk.exit_code == 2:
            diag = _parse_axl_stderr_diagnostic(chk.stderr)
            phase = str(diag.get("phase")) if diag and diag.get("phase") else "axl_check"
            code = str(diag.get("code")) if diag and diag.get("code") else "AXL_CHECK_ERR"
            is_syntax = phase in {"lex", "parse"}
            return VerificationResult(
                syntax_valid=not is_syntax,
                semantic_valid=False,
                public_tests_passed=False,
                hidden_tests_passed=False,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase=phase,
                diagnostic_code=code,
                public_feedback=chk.stderr[:400] or "axl check rejected source",
                timed_out=False,
                sandbox_backend=chk.sandbox_backend,
                outcome_category="syntax_or_semantic_error",
            )
        if chk.exit_code != 0:
            return VerificationResult(
                syntax_valid=None,
                semantic_valid=None,
                public_tests_passed=None,
                hidden_tests_passed=None,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase="infrastructure",
                diagnostic_code="AXL_UNEXPECTED_EXIT",
                public_feedback=f"axl check unexpected exit_code={chk.exit_code}: {chk.stderr[:300]}",
                timed_out=False,
                sandbox_backend=chk.sandbox_backend,
                outcome_category="infrastructure_error",
            )

        if not v_info["supports_invoke"]:
            return VerificationResult(
                syntax_valid=True,
                semantic_valid=True,
                # CRITICAL: `axl check` alone NEVER populates functional correctness!
                public_tests_passed=None,
                hidden_tests_passed=None,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase="unexecuted",
                diagnostic_code="AXL_INVOKE_UNAVAILABLE",
                public_feedback="axl check passed, but binary advertises check-only; functional metrics unmeasured.",
                timed_out=False,
                sandbox_backend=chk.sandbox_backend,
                outcome_category="unmeasured",
            )

        # Step 3: Public vectors via `axl invoke`
        pub = _eval_axl_vectors_via_invoke(
            axl_bin, p, surface_pin, task, task["public_vectors"], tmp_dir, sandbox_cfg
        )
        if pub["status"] in {"infrastructure_error", "unsupported_surface", "unmeasured"}:
            return VerificationResult(
                syntax_valid=True,
                semantic_valid=True,
                public_tests_passed=None,
                hidden_tests_passed=None,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase=pub["status"],
                diagnostic_code=pub["code"],
                public_feedback=pub["feedback"],
                timed_out=pub["timed_out"],
                sandbox_backend=pub["sandbox_backend"],
                outcome_category=pub["status"],
            )
        if pub["timed_out"]:
            return VerificationResult(
                syntax_valid=True,
                semantic_valid=True,
                public_tests_passed=False,
                hidden_tests_passed=False,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase="runtime",
                diagnostic_code="R_TIMEOUT",
                public_feedback=pub["feedback"],
                timed_out=True,
                sandbox_backend=pub["sandbox_backend"],
                outcome_category="incorrect_program",
                fuel_used_total=pub["fuel_used_total"],
            )

        # Step 4: Evaluation / public-regression split via `axl invoke`
        hidden_vecs = eval_vectors_override if eval_vectors_override is not None else task["hidden_vectors"]
        hid = _eval_axl_vectors_via_invoke(
            axl_bin, p, surface_pin, task, hidden_vecs, tmp_dir, sandbox_cfg
        )
        if hid["status"] in {"infrastructure_error", "unsupported_surface", "unmeasured"}:
            return VerificationResult(
                syntax_valid=True,
                semantic_valid=True,
                public_tests_passed=pub["passed"],
                hidden_tests_passed=None,
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase=hid["status"],
                diagnostic_code=hid["code"],
                public_feedback=hid["feedback"],
                timed_out=hid["timed_out"],
                sandbox_backend=hid["sandbox_backend"] or pub["sandbox_backend"],
                outcome_category=hid["status"],
            )

        pub_ok = bool(pub["passed"])
        hid_ok = bool(hid["passed"]) and not hid["timed_out"]
        all_passed = pub_ok and hid_ok
        total_fuel = (
            (pub["fuel_used_total"] or 0) + (hid["fuel_used_total"] or 0)
            if pub["fuel_used_total"] is not None and hid["fuel_used_total"] is not None
            else None
        )
        return VerificationResult(
            syntax_valid=True,
            semantic_valid=True,
            public_tests_passed=pub_ok,
            hidden_tests_passed=all_passed,
            validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            diagnostic_phase=None if all_passed else ("oracle_public" if not pub_ok else "oracle_eval"),
            diagnostic_code=(
                "R_TIMEOUT"
                if hid["timed_out"]
                else (None if all_passed else (pub["code"] if not pub_ok else hid["code"]))
            ),
            public_feedback="" if pub_ok else pub["feedback"],
            timed_out=pub["timed_out"] or hid["timed_out"],
            sandbox_backend=hid["sandbox_backend"] or pub["sandbox_backend"],
            outcome_category="passed" if all_passed else "incorrect_program",
            fuel_used_total=total_fuel,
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
    return verify_axl(source, variant, task, sandbox_cfg=sandbox_cfg, eval_vectors_override=eval_vectors_override)
