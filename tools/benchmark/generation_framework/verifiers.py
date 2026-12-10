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
3. AXL: Supports Codex's future `axl invoke --surface <S> --function <NAME> --args-json <JSON> <file.axl>`
   contract via trusted parent-side oracle comparison when `AXL_BIN` implements `invoke`.
   NEVER fabricates functional results from `axl check` or reference text matching; leaves
   `public_tests_passed = None` and `hidden_tests_passed = None` until verified runtime exists.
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
        semantic_valid=True,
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
        memory_limit_bytes=2 * 1024 * 1024 * 1024,  # 2 GiB virtual AS cap for rustc/LLVM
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
    cmd = [rustc_bin, "--edition", "2021", "-C", "overflow-checks=on"]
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


# ---------------------------------------------------------------------------
# AXL Verifier & Coordinated `axl invoke` Adapter (NEVER fabricates results!)
# ---------------------------------------------------------------------------

def _axl_bin_supports_invoke(axl_bin: str, cwd: Path, cfg: SandboxConfig | None) -> bool:
    """Probe `[axl_bin, '--help']` in sandbox to verify `invoke` subcommand exists."""
    probe = run_isolated_command([axl_bin, "--help"], cwd=cwd, cfg=cfg)
    if probe.exit_code != 0 or probe.timed_out:
        return False
    return bool(re.search(r"\binvoke\b", probe.stdout + "\n" + probe.stderr))


def _eval_axl_vectors_via_invoke(
    axl_bin: str,
    src_path: Path,
    variant: str,
    task: dict[str, Any],
    vectors: list[dict[str, Any]],
    cwd: Path,
    cfg: SandboxConfig | None,
) -> tuple[bool, str, bool, str | None]:
    """
    Execute vectors via Codex's coordinated CLI contract:
      axl invoke --surface <variant> --function <entry_fn> --args-json <JSON> <file.axl>
    Evaluates exact return_type, value, stdout, and trap code in the trusted parent.
    """
    rtype = task["return_type"]
    last_backend = None
    for idx, vec in enumerate(vectors):
        args_json = json.dumps(vec["args"], ensure_ascii=False)
        res = run_isolated_command(
            [
                axl_bin,
                "invoke",
                "--surface",
                variant,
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
            return False, f"axl invoke timed out on vector {idx}", True, res.sandbox_backend
        if res.output_limit_exceeded:
            return False, f"axl invoke exceeded output limit on vector {idx}", False, res.sandbox_backend
        if res.exit_code != 0:
            return False, f"axl invoke failed rc={res.exit_code}: {res.stderr[:200]}", False, res.sandbox_backend
        raw_lines = [ln for ln in res.stdout.splitlines() if ln.strip()]
        if len(raw_lines) != 1:
            return False, f"axl invoke protocol error: expected 1 JSON line, got {len(raw_lines)}", False, res.sandbox_backend
        try:
            obs = json.loads(raw_lines[0])
        except Exception as exc:
            return False, f"axl invoke invalid JSON: {exc}", False, res.sandbox_backend

        exp_trap = vec.get("expected_trap")
        obs_trap = obs.get("trap")
        obs_stdout = obs.get("stdout", "")

        if rtype == "unit":
            if obs_stdout != vec["expected_stdout"] or obs_trap != exp_trap:
                return False, f"axl unit mismatch on vector {idx}", False, res.sandbox_backend
        elif exp_trap is not None:
            if obs_trap != exp_trap:
                return False, f"axl trap mismatch on vector {idx}: expected={exp_trap} got={obs_trap}", False, res.sandbox_backend
        else:
            if obs_trap is not None or obs_stdout != "":
                return False, f"axl unexpected trap/stdout on vector {idx}", False, res.sandbox_backend
            if obs.get("return_type") != rtype:
                return False, f"axl type mismatch on vector {idx}", False, res.sandbox_backend
            if obs.get("value") != vec["expected"] or type(obs.get("value")) is not type(vec["expected"]):
                return False, f"axl value mismatch on vector {idx}", False, res.sandbox_backend
    return True, "", False, last_backend


def verify_axl(
    source: str,
    variant: str,
    task: dict[str, Any],
    *,
    sandbox_cfg: SandboxConfig | None = None,
    eval_vectors_override: list[dict[str, Any]] | None = None,
) -> VerificationResult:
    """
    Verify AXL candidate strictly without fabricating results.
    - If `AXL_BIN` is missing: all metrics remain `None` (unmeasured).
    - If `AXL_BIN` has `check` only: `syntax_valid`/`semantic_valid` populated; functional flags remain `None`.
    - If `AXL_BIN` also implements `axl invoke`: runs trusted parent-side oracle across public & eval vectors.
    """
    t0 = time.perf_counter()
    axl_bin = os.environ.get("AXL_BIN")
    if axl_bin and Path(axl_bin).exists():
        with tempfile.TemporaryDirectory(prefix="axl_gen_bin_") as tmp:
            tmp_dir = Path(tmp)
            p = tmp_dir / "cand.axl"
            p.write_text(source, encoding="utf-8", newline="\n")
            chk = run_isolated_command([axl_bin, "check", "--surface", variant, str(p)], cwd=tmp_dir, cfg=sandbox_cfg)
            check_ok = (chk.exit_code == 0) and (not chk.timed_out)
            if not check_ok:
                return VerificationResult(
                    syntax_valid=False,
                    semantic_valid=False,
                    public_tests_passed=False,
                    hidden_tests_passed=False,
                    validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    diagnostic_phase="axl_check",
                    diagnostic_code="R_TIMEOUT" if chk.timed_out else "AXL_CHECK_ERR",
                    public_feedback=chk.stderr[:400] or "axl check failed",
                    timed_out=chk.timed_out,
                    sandbox_backend=chk.sandbox_backend,
                )

            if not _axl_bin_supports_invoke(axl_bin, tmp_dir, sandbox_cfg):
                return VerificationResult(
                    syntax_valid=True,
                    semantic_valid=True,
                    # CRITICAL: `axl check` alone NEVER populates functional correctness!
                    public_tests_passed=None,
                    hidden_tests_passed=None,
                    validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    diagnostic_phase="unexecuted",
                    diagnostic_code="AXL_INVOKE_UNAVAILABLE",
                    public_feedback="axl check passed, but `axl invoke` runtime is not yet available; functional metrics unmeasured.",
                    timed_out=False,
                    sandbox_backend=chk.sandbox_backend,
                )

            pub_ok, pub_fb, pub_to, pub_sbx = _eval_axl_vectors_via_invoke(
                axl_bin, p, variant, task, task["public_vectors"], tmp_dir, sandbox_cfg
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
                    public_feedback=pub_fb,
                    timed_out=True,
                    sandbox_backend=pub_sbx,
                )
            hidden_vecs = eval_vectors_override if eval_vectors_override is not None else task["hidden_vectors"]
            hid_ok, _hfb, hid_to, hid_sbx = _eval_axl_vectors_via_invoke(
                axl_bin, p, variant, task, hidden_vecs, tmp_dir, sandbox_cfg
            )
            return VerificationResult(
                syntax_valid=True,
                semantic_valid=True,
                public_tests_passed=pub_ok,
                hidden_tests_passed=bool(pub_ok and hid_ok and not hid_to),
                validation_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                diagnostic_phase=None if pub_ok else "oracle_public",
                diagnostic_code=("R_TIMEOUT" if hid_to else (None if pub_ok else "ORACLE_FAIL")),
                public_feedback="" if pub_ok else pub_fb,
                timed_out=pub_to or hid_to,
                sandbox_backend=hid_sbx or pub_sbx,
            )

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
    return verify_axl(source, variant, task, sandbox_cfg=sandbox_cfg, eval_vectors_override=eval_vectors_override)
