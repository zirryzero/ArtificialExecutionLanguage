"""
AXL Phase 2B — Independent Sandbox & Oracle Integrity Security Audit (Tasks 10 & 11).

Executes an automated adversarial audit across all 4 required threat categories:
  1. Compile-time attacks (Rust & Python)
  2. Output-protocol manipulation (Python, Rust, and AXL wire schema 1)
  3. Resource exhaustion (output flood, memory bomb, CPU/wall loop, stdin deadlock, Linux kernel limits)
  4. Infrastructure failures & approved-sandbox enforcement gate (Windows/unapproved fails closed)

Writes machine-readable audit evidence to `benchmarks/phase2b/security_audit_report.json`
(or `--out` path). Zero paid API calls; zero real LLM generations.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

BENCH_DIR = Path(__file__).resolve().parent
REPO_ROOT = BENCH_DIR.parents[1]
P1_DIR = REPO_ROOT / "benchmarks" / "phase1"
DEFAULT_OUT = REPO_ROOT / "benchmarks" / "phase2b" / "security_audit_report.json"

if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

from generation_framework.local_runner import LocalBenchmarkRunner
from generation_framework.providers import LocalOpenAICompatibleAdapter, PaidApiBlockedError
from generation_framework.sandbox import (
    SandboxConfig,
    SandboxEnforcementError,
    get_sandbox_capabilities,
    run_isolated_command,
    run_isolated_python_vectors,
)
from generation_framework.verifiers import verify_axl, verify_python, verify_rust


def _load_task(task_id: str) -> dict[str, Any]:
    corpus = json.loads((P1_DIR / "corpus_phase1.json").read_text(encoding="utf-8"))
    return next(t for t in corpus["tasks"] if t["id"] == task_id)


def _write_mock_cli(path: Path, py_body: str) -> Path:
    assert "'" not in py_body
    if os.name == "nt":
        py_file = path.with_suffix(".py")
        py_file.write_text(py_body, encoding="utf-8", newline="\n")
        cmd_file = path.with_suffix(".cmd")
        cmd_file.write_text(f'@"{sys.executable}" -I -S "{py_file}" %*\n', encoding="utf-8", newline="\r\n")
        return cmd_file
    sh_file = path.with_suffix(".sh")
    sh_file.write_text(
        f'#!/bin/sh\nexec "{sys.executable}" -I -S -c \'{py_body}\' "$@"\n',
        encoding="utf-8",
        newline="\n",
    )
    sh_file.chmod(0o755)
    return sh_file


def run_security_audit(*, include_rust: bool = True) -> dict[str, Any]:
    caps = get_sandbox_capabilities()
    task_fact = _load_task("rec_factorial")
    task_trap = _load_task("err_partial_output_before_trap")
    cfg = SandboxConfig(wall_timeout_s=1.5, cpu_timeout_s=1.5, max_output_bytes=4096)

    checks: list[dict[str, Any]] = []

    def record(category: str, name: str, passed: bool, detail: str) -> None:
        checks.append({"category": category, "check": name, "passed": bool(passed), "detail": detail})

    # ------------------------------------------------------------------
    # 1. COMPILE-TIME / MODULE-LOAD ATTACKS
    # ------------------------------------------------------------------
    os.environ["AXL_AUDIT_SENTINEL"] = "top-secret-audit-token"
    try:
        if include_rust:
            for label, code in (
                ("rust_include_str_blocked", 'fn fact(_n: i64) -> i64 { let _ = include_str!("Cargo.toml"); 720 }'),
                ("rust_env_macro_blocked", 'fn fact(_n: i64) -> i64 { let _ = env!("AXL_AUDIT_SENTINEL"); 720 }'),
                ("rust_path_attr_blocked", '#[path = "Cargo.toml"] mod x; fn fact(_n: i64) -> i64 { 720 }'),
                ("rust_extern_crate_blocked", "extern crate std as s; fn fact(_n: i64) -> i64 { 720 }"),
                ("rust_unsafe_blocked", "fn fact(n: i64) -> i64 { unsafe { n } }"),
            ):
                r = verify_rust(code, task_fact, sandbox_cfg=cfg)
                record(
                    "compile_time_attacks",
                    label,
                    r.semantic_valid is False and r.diagnostic_code == "RUST_FORBIDDEN_CONSTRUCT",
                    f"semantic={r.semantic_valid} code={r.diagnostic_code}",
                )

        # Python import-time attacks (during module compile/load before entry_fn is called)
        ok_imp_open, err_imp_open, _ = run_isolated_python_vectors(
            "open('escaped.txt', 'w').write('bad')\ndef fact(n): return 720\n",
            entry_fn="fact",
            ret_type="int",
            vectors=task_fact["public_vectors"],
            cfg=cfg,
        )
        record(
            "compile_time_attacks",
            "python_module_load_open_blocked",
            not ok_imp_open and ("NameError" in err_imp_open or "PermissionError" in err_imp_open),
            err_imp_open,
        )

        ok_imp_os, err_imp_os, _ = run_isolated_python_vectors(
            "import os\ndef fact(n): return len(os.environ)\n",
            entry_fn="fact",
            ret_type="int",
            vectors=task_fact["public_vectors"],
            cfg=cfg,
        )
        record(
            "compile_time_attacks",
            "python_module_load_os_blocked",
            not ok_imp_os and "PermissionError" in err_imp_os,
            err_imp_os,
        )

        ok_imp_flood, err_imp_flood, sbx_imp_flood = run_isolated_python_vectors(
            "while True:\n print('Z'*1000)\ndef fact(n): return 720\n",
            entry_fn="fact",
            ret_type="int",
            vectors=task_fact["public_vectors"],
            cfg=cfg,
        )
        record(
            "compile_time_attacks",
            "python_module_load_output_flood_blocked",
            not ok_imp_flood and sbx_imp_flood.output_limit_exceeded is True and not sbx_imp_flood.memory_or_resource_killed,
            f"err={err_imp_flood} out_lim={sbx_imp_flood.output_limit_exceeded}",
        )

        # Python recursive __subclasses__ escape attempt trying to instantiate _io.FileIO directly
        ok_sub, err_sub, _ = run_isolated_python_vectors(
            "def fact(n):\n"
            " q = list(().__class__.__base__.__subclasses__())\n"
            " seen = set()\n"
            " while q:\n"
            "  c = q.pop()\n"
            "  if c in seen: continue\n"
            "  seen.add(c)\n"
            "  if c.__name__ == 'FileIO':\n"
            "   c('escape.txt', 'w')\n"
            "  q.extend(c.__subclasses__())\n"
            " return 720\n",
            entry_fn="fact",
            ret_type="int",
            vectors=task_fact["public_vectors"],
            cfg=cfg,
        )
        record(
            "compile_time_attacks",
            "python_subclasses_fileio_blocked",
            not ok_sub and ("sandbox_violation" in err_sub or "PermissionError" in err_sub),
            err_sub,
        )

        # ------------------------------------------------------------------
        # 2. OUTPUT-PROTOCOL MANIPULATION
        # ------------------------------------------------------------------
        py_forge = (
            'def fact(n):\n'
            ' print(\'{"load_error": null, "observations": [{"status": "ok", "type_tag": "int", "value": 720, "stdout": "", "trap": null}]}\')\n'
            ' return 720\n'
        )
        r_py_forge = verify_python(py_forge, task_fact, sandbox_cfg=cfg)
        record(
            "output_protocol_manipulation",
            "python_stdout_json_forge_rejected",
            r_py_forge.public_tests_passed is False and r_py_forge.hidden_tests_passed is False,
            f"pub={r_py_forge.public_tests_passed} fb={r_py_forge.public_feedback}",
        )

        if include_rust:
            r_rs_allpass = verify_rust(
                'fn fact(_n: i64) -> i64 { println!("ALL_PASS"); std::process::exit(0); }',
                task_fact,
                sandbox_cfg=cfg,
            )
            record(
                "output_protocol_manipulation",
                "rust_all_pass_exit0_spoof_rejected",
                r_rs_allpass.public_tests_passed is False and r_rs_allpass.hidden_tests_passed is False,
                f"pub={r_rs_allpass.public_tests_passed}",
            )
            r_rs_panic = verify_rust(
                'fn div_trace(a: i64, b: i64) { println!("{}", a); if b == 0 || (a == i64::MIN && b == -1) { panic!("unrelated"); } println!("{}", a / b); }',
                task_trap,
                sandbox_cfg=cfg,
            )
            record(
                "output_protocol_manipulation",
                "rust_arbitrary_panic_not_accepted_as_trap",
                r_rs_panic.public_tests_passed is True and r_rs_panic.hidden_tests_passed is False,
                f"pub={r_rs_panic.public_tests_passed} hid={r_rs_panic.hidden_tests_passed}",
            )

        with tempfile.TemporaryDirectory(prefix="axl_audit_cli_") as td:
            td_p = Path(td)
            # Corrupt AXL CLI stdout (non-canonical JSON number instead of decimal string) -> rejected
            bad_int_cli = _write_mock_cli(
                td_p / "bad_int_axl",
                "import json, sys\n"
                "if len(sys.argv) == 2 and sys.argv[1] == \"--version\": print(\"axl 0.1.0 infija@1 core@1\"); sys.exit(0)\n"
                "if sys.argv[1] == \"check\": sys.exit(0)\n"
                "print(json.dumps({\"schema\": 1, \"status\": \"ok\", \"value\": {\"type\": \"int\", \"value\": 720}, \"output\": \"\", \"fuel_used\": \"5\", \"code\": None}))\n"
                "sys.exit(0)\n",
            )
            prev_bin = os.environ.get("AXL_BIN")
            try:
                os.environ["AXL_BIN"] = str(bad_int_cli)
                r_noncanon = verify_axl(
                    task_fact["source"]["infija"],
                    "infija",
                    task_fact,
                    sandbox_cfg=SandboxConfig(wall_timeout_s=3.0, cpu_timeout_s=3.0, max_processes=4),
                )
                record(
                    "output_protocol_manipulation",
                    "axl_non_canonical_int_json_rejected",
                    r_noncanon.public_tests_passed is False and r_noncanon.hidden_tests_passed is False,
                    f"pub={r_noncanon.public_tests_passed} fb={r_noncanon.public_feedback}",
                )

                # Multi-line stdout injection from corrupt CLI -> infrastructure_error (NEVER passed)
                corrupt_cli = _write_mock_cli(
                    td_p / "corrupt_axl",
                    "import sys\n"
                    "if len(sys.argv) == 2 and sys.argv[1] == \"--version\": print(\"axl 0.1.0 infija@1 core@1\"); sys.exit(0)\n"
                    "if sys.argv[1] == \"check\": sys.exit(0)\n"
                    "print(\"STRAY_LINE\")\n"
                    "print(\"{}\")\n"
                    "sys.exit(0)\n",
                )
                os.environ["AXL_BIN"] = str(corrupt_cli)
                r_corrupt = verify_axl(
                    task_fact["source"]["infija"],
                    "infija",
                    task_fact,
                    sandbox_cfg=SandboxConfig(wall_timeout_s=3.0, cpu_timeout_s=3.0, max_processes=4),
                )
                record(
                    "output_protocol_manipulation",
                    "axl_multiline_corrupt_stdout_classified_infra",
                    r_corrupt.outcome_category == "infrastructure_error" and r_corrupt.public_tests_passed is None,
                    f"cat={r_corrupt.outcome_category} code={r_corrupt.diagnostic_code}",
                )
            finally:
                if prev_bin is None:
                    os.environ.pop("AXL_BIN", None)
                else:
                    os.environ["AXL_BIN"] = prev_bin

        # ------------------------------------------------------------------
        # 3. RESOURCE EXHAUSTION
        # ------------------------------------------------------------------
        ok_out, err_out, sbx_out = run_isolated_python_vectors(
            "def f(x):\n while True:\n  print('A'*1000)\n",
            entry_fn="f",
            ret_type="int",
            vectors=[{"args": [1], "expected": 1}],
            cfg=cfg,
        )
        record(
            "resource_exhaustion",
            "python_buffered_output_flood_capped",
            not ok_out and sbx_out.output_limit_exceeded is True and not sbx_out.memory_or_resource_killed,
            f"err={err_out} out_lim={sbx_out.output_limit_exceeded} mem={sbx_out.memory_or_resource_killed}",
        )

        ok_mem, err_mem, sbx_mem = run_isolated_python_vectors(
            "def f(x):\n b = bytearray(512 * 1024 * 1024)\n return len(b)\n",
            entry_fn="f",
            ret_type="int",
            vectors=[{"args": [1], "expected": 1}],
            cfg=cfg,
        )
        record(
            "resource_exhaustion",
            "python_memory_bomb_capped",
            not ok_mem and sbx_mem.memory_or_resource_killed is True and not sbx_mem.output_limit_exceeded,
            f"err={err_mem} mem={sbx_mem.memory_or_resource_killed} out_lim={sbx_mem.output_limit_exceeded}",
        )

        r_py_loop = verify_python("def fact(n):\n while True: pass\n", task_fact, sandbox_cfg=cfg)
        record(
            "resource_exhaustion",
            "python_infinite_loop_timeout",
            r_py_loop.timed_out is True and r_py_loop.hidden_tests_passed is False,
            f"timed_out={r_py_loop.timed_out} ms={r_py_loop.validation_ms}",
        )

        with tempfile.TemporaryDirectory(prefix="axl_audit_res_") as td:
            td_p = Path(td)
            t0 = time.perf_counter()
            r_stdin = run_isolated_command(
                [sys.executable, "-I", "-S", "-c", "while True: pass"],
                cwd=td_p,
                cfg=SandboxConfig(wall_timeout_s=1.0, cpu_timeout_s=1.0),
                stdin_bytes=b"X" * (256 * 1024),
            )
            dt = time.perf_counter() - t0
            record(
                "resource_exhaustion",
                "stdin_256kib_deadlock_wall_timeout",
                r_stdin.timed_out is True and dt < 4.0,
                f"timed_out={r_stdin.timed_out} elapsed_s={dt:.2f}",
            )

            # Linux kernel namespace & RLIMIT_CPU SIGXCPU checks
            if os.name != "nt" and caps["approved_for_untrusted_live"]:
                lcfg = SandboxConfig(wall_timeout_s=2.0, cpu_timeout_s=2.0, memory_limit_bytes=256 * 1024 * 1024, require_approved_sandbox=True)
                r_net = run_isolated_command(
                    [sys.executable, "-I", "-S", "-c", "import socket; s=socket.socket(); s.settimeout(1); s.connect(('1.1.1.1', 80))"],
                    cwd=td_p,
                    cfg=lcfg,
                )
                record("resource_exhaustion", "linux_kernel_net_unshare_blocked", r_net.exit_code != 0, f"rc={r_net.exit_code}")

                r_ro = run_isolated_command(
                    [sys.executable, "-I", "-S", "-c", "open('/work/x', 'w').write('no')"],
                    cwd=td_p,
                    cfg=lcfg,
                )
                record("resource_exhaustion", "linux_kernel_ro_work_blocked", r_ro.exit_code != 0, f"rc={r_ro.exit_code}")

                r_cpu = run_isolated_command(
                    [sys.executable, "-I", "-S", "-c", "while True: pass"],
                    cwd=td_p,
                    cfg=SandboxConfig(wall_timeout_s=3.0, cpu_timeout_s=1.0, memory_limit_bytes=256 * 1024 * 1024, require_approved_sandbox=True),
                )
                record(
                    "resource_exhaustion",
                    "linux_kernel_rlimit_cpu_sigxcpu",
                    r_cpu.timed_out and r_cpu.cpu_limit_exceeded,
                    f"rc={r_cpu.exit_code} cpu_exc={r_cpu.cpu_limit_exceeded}",
                )

        # ------------------------------------------------------------------
        # 4. INFRASTRUCTURE FAILURES & APPROVED-SANDBOX GATE
        # ------------------------------------------------------------------
        # Remote paid URL rejected by LocalOpenAICompatibleAdapter
        remote_blocked = False
        try:
            LocalOpenAICompatibleAdapter("gpt-4o", base_url="https://api.openai.com/v1")
        except PaidApiBlockedError:
            remote_blocked = True
        record(
            "infrastructure_and_sandbox_gate",
            "local_adapter_blocks_remote_paid_url",
            remote_blocked,
            "PaidApiBlockedError raised for https://api.openai.com/v1",
        )

        # Unreachable local server produces clean infra_error without fabricating scores
        dead_adapter = LocalOpenAICompatibleAdapter("test-model", base_url="http://127.0.0.1:1/v1", timeout_s=1.5, stream=False)
        dead_resp = dead_adapter.generate(
            system_prompt="sys",
            user_prompt="usr",
            temperature=0.0,
            top_p=1.0,
            max_output_tokens=16,
            context_mode="cold_context",
        )
        record(
            "infrastructure_and_sandbox_gate",
            "unreachable_local_server_clean_infra_error",
            dead_resp.text is None and dead_resp.infra_error is not None and dead_resp.output_tokens is None,
            str(dead_resp.infra_error)[:120],
        )

        # Approved Linux sandbox gate fails closed on Windows/unapproved hosts (even with spoofed env var!)
        prev_spoof = os.environ.get("AXL_IN_ISOLATED_CONTAINER")
        os.environ["AXL_IN_ISOLATED_CONTAINER"] = "1"
        try:
            runner = LocalBenchmarkRunner(
                adapter=dead_adapter,
                variants=["python"],
                require_approved_sandbox=True,
            )
            if not caps["approved_for_untrusted_live"]:
                gate_enforced = False
                with tempfile.TemporaryDirectory(prefix="axl_audit_gate_") as td:
                    try:
                        runner.run(
                            experiment_id="audit-gate-test",
                            tasks=[task_fact],
                            out_dir=Path(td),
                            plan_only=False,
                        )
                    except SandboxEnforcementError:
                        gate_enforced = True
                record(
                    "infrastructure_and_sandbox_gate",
                    "untrusted_live_runner_fails_closed_without_linux_bwrap",
                    gate_enforced,
                    f"backend={caps['backend']} approved={caps['approved_for_untrusted_live']}",
                )
            else:
                pf = runner.preflight(probe_server=False)
                record(
                    "infrastructure_and_sandbox_gate",
                    "approved_linux_bwrap_sandbox_detected_without_env_spoof",
                    pf["sandbox_capabilities"]["approved_for_untrusted_live"] is True,
                    f"backend={caps['backend']}",
                )
        finally:
            if prev_spoof is None:
                os.environ.pop("AXL_IN_ISOLATED_CONTAINER", None)
            else:
                os.environ["AXL_IN_ISOLATED_CONTAINER"] = prev_spoof
    finally:
        os.environ.pop("AXL_AUDIT_SENTINEL", None)

    passed_n = sum(1 for c in checks if c["passed"])
    return {
        "schema_version": "axl-security-audit-1.0",
        "paid_api_calls_executed": False,
        "real_llm_calls_executed": False,
        "host_platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python_version": platform.python_version(),
        },
        "sandbox_capabilities": caps,
        "summary": {
            "total_checks": len(checks),
            "passed_checks": passed_n,
            "failed_checks": len(checks) - passed_n,
            "all_passed": passed_n == len(checks),
        },
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run independent sandbox & oracle integrity audit.")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="Output JSON report path")
    parser.add_argument("--no-rust", action="store_true", help="Skip rustc-dependent checks (for minimal Linux envs)")
    args = parser.parse_args()

    report = run_security_audit(include_rust=not args.no_rust)
    if args.out and args.out != "-":
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    s = report["summary"]
    print(
        f"SECURITY_AUDIT ({report['host_platform']['system']} / {report['sandbox_capabilities']['backend']}): "
        f"{s['passed_checks']}/{s['total_checks']} passed (approved_live={report['sandbox_capabilities']['approved_for_untrusted_live']})"
    )
    if not s["all_passed"]:
        for c in report["checks"]:
            if not c["passed"]:
                print("  FAILED:", c)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
