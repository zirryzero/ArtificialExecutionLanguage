"""
Automated pytest verification & regression suite for AXL Phase 1B.

Covers all Lead Architect P0 & P1 review criteria:
- Phase 0 exact verification (0 discrepancies)
- Exact integer truncation & i64 boundary vectors (no float `int(a/b)`)
- 8-surface independent AST round-trip parser equivalence
- Isolated Python sandbox blocking credentials, FS writes, network, output floods, and infinite loops
- Real Rust task-specific driver evaluation (rejects hardcoded/wrong, accepts alternative correct, kills infinite loops)
- AXL verifier never fabricating functional pass flags from `axl check` or text matching
- Strict separation of unexecuted, simulated, and live-measured datasets
- Paid API dual guardrails & unfinished SDK stub verification
- Private external holdout loader & seeded procedural vectors + zero hidden-vector leakage in repair prompts
- Matched-context edit benchmarks & preserved Phase 1A archive
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
import pytest

from generation_framework.holdout import generate_procedural_holdout_vectors, load_external_holdout
from generation_framework.metrics import aggregate_attempts
from generation_framework.providers import GuardedRemoteProviderAdapter, PaidApiBlockedError
from generation_framework.runner import build_task_prompt
from generation_framework.sandbox import (
    SandboxConfig,
    SandboxEnforcementError,
    _build_bwrap_command,
    get_sandbox_capabilities,
    run_isolated_command,
    run_isolated_python_vectors,
)
from generation_framework.verifiers import verify_axl, verify_python, verify_rust

REPO_ROOT = Path(__file__).resolve().parents[2]
P1_DIR = REPO_ROOT / "benchmarks" / "phase1"
RESEARCH_DIR = REPO_ROOT / "research"


def _load_task(task_id: str) -> dict:
    corpus = json.loads((P1_DIR / "corpus_phase1.json").read_text(encoding="utf-8"))
    return next(t for t in corpus["tasks"] if t["id"] == task_id)


def test_phase0_verification_zero_discrepancies() -> None:
    data = json.loads((P1_DIR / "phase0_verification.json").read_text(encoding="utf-8"))
    assert data["observations_checked"] == 126
    assert data["totals_match_recorded"] is True
    assert data["discrepancies_count"] == 0
    claim = data["implicit_entry_point_claim_check"]
    assert claim["measured_explicit_o200k_infija"] == 124
    assert claim["measured_implicit_o200k_infija"] == 100
    for row in data["baseline_execution_checks"]:
        assert row["python"]["matches_expected"] is True
        assert row["rust"]["matches_expected"] is True


def test_phase1_corpus_exact_truncation_and_i64_boundaries() -> None:
    corpus = json.loads((P1_DIR / "corpus_phase1.json").read_text(encoding="utf-8"))
    assert corpus["task_count"] >= 50
    for task in corpus["tasks"]:
        py_src = task["fn_only"]["python"]
        # P1 #6: No float division `int(.../...)` in Python references!
        assert not re.search(r"\bint\s*\(", py_src), f"Float truncation found in {task['id']}: {py_src}"
    # Verify i64 boundary vectors exist (> 2^53 and R_OVERFLOW on MIN/-1)
    mid = _load_task("arith_midpoint_trunc")
    assert any(abs(v["args"][0]) > (1 << 53) for v in mid["hidden_vectors"])
    trace = _load_task("err_partial_output_before_trap")
    assert any(v.get("expected_trap") == "R_OVERFLOW" for v in trace["hidden_vectors"])
    # Verify public-regression visibility notice (P1 #8)
    vecs = json.loads((P1_DIR / "test_vectors.json").read_text(encoding="utf-8"))
    assert vecs["visibility"] == "public_repository_regression_not_confidential_holdout"


def test_cross_language_parity_and_roundtrip_validation() -> None:
    ver = json.loads((P1_DIR / "corpus_verification.json").read_text(encoding="utf-8"))
    assert ver["python"]["passed"] == ver["python"]["total"] and ver["python"]["total"] >= 250
    assert ver["rust"]["compiled"] is True
    assert ver["rust"]["passed"] == ver["rust"]["total"] == ver["python"]["total"]
    assert ver["axl_v0_1_evaluator"]["passed"] == ver["axl_v0_1_evaluator"]["total"]

    rt = json.loads((P1_DIR / "roundtrip_validation.json").read_text(encoding="utf-8"))
    assert rt["tasks_validated"] == 43
    assert len(rt["surfaces_validated"]) == 8
    assert rt["mismatches_count"] == 0


def test_eleven_semantic_primitives_verified() -> None:
    prims = json.loads((RESEARCH_DIR / "semantic_primitives.json").read_text(encoding="utf-8"))
    names = {p["name"] for p in prims["primitives"]}
    expected = {"MAP", "FILTER", "REDUCE", "SORT", "GROUP", "FIND", "MATCH", "RANGE", "ZIP", "AGGREGATE", "ASSERT"}
    assert names == expected
    assert prims["reference_verification"]["python"]["passed"] == prims["reference_verification"]["python"]["total"]
    assert prims["reference_verification"]["rust"]["passed"] == prims["reference_verification"]["rust"]["total"]


# ---------------------------------------------------------------------------
# P0 #1, #2, #4: Regression tests (wrong programs fail, alternative pass, infinite loops killed)
# ---------------------------------------------------------------------------

def test_python_verifier_wrong_alternative_and_infinite_loop() -> None:
    task = _load_task("rec_factorial")
    cfg = SandboxConfig(wall_timeout_s=1.5, cpu_timeout_s=1.5)

    # 1. Syntactically valid, hardcoded to public example (fact(6)==720) -> MUST FAIL hidden tests
    hardcoded = verify_python("def fact(n): return 720", task, sandbox_cfg=cfg)
    assert hardcoded.syntax_valid is True
    assert hardcoded.public_tests_passed is True
    assert hardcoded.hidden_tests_passed is False

    # 2. Completely wrong logic -> MUST FAIL both
    wrong = verify_python("def fact(n): return n + 1", task, sandbox_cfg=cfg)
    assert wrong.syntax_valid is True
    assert wrong.public_tests_passed is False
    assert wrong.hidden_tests_passed is False

    # 3. Alternative correct implementation (iterative loop instead of recursion) -> MUST PASS
    alt_iter = (
        "def fact(n):\n"
        "    res = 1\n"
        "    for k in range(2, n + 1):\n"
        "        res *= k\n"
        "    return res\n"
    )
    alt = verify_python(alt_iter, task, sandbox_cfg=cfg)
    assert alt.syntax_valid is True
    assert alt.public_tests_passed is True
    assert alt.hidden_tests_passed is True

    # 4. Infinite loop -> MUST TERMINATE SAFELY with timed_out=True
    inf_loop = verify_python("def fact(n):\n    while True:\n        pass\n", task, sandbox_cfg=cfg)
    assert inf_loop.timed_out is True
    assert inf_loop.hidden_tests_passed is False


def test_rust_verifier_wrong_alternative_and_infinite_loop() -> None:
    task = _load_task("rec_factorial")
    cfg = SandboxConfig(wall_timeout_s=1.5, cpu_timeout_s=1.5)

    # 1. Syntactically valid, hardcoded to public example -> MUST FAIL hidden tests
    hardcoded = verify_rust("fn fact(_n: i64) -> i64 { 720 }", task, sandbox_cfg=cfg)
    assert hardcoded.syntax_valid is True
    assert hardcoded.semantic_valid is True
    assert hardcoded.public_tests_passed is True
    assert hardcoded.hidden_tests_passed is False

    # 2. Alternative correct implementation (iterative loop, completely different text from reference!) -> MUST PASS
    alt_iter = (
        "fn fact(n: i64) -> i64 {\n"
        "    let mut acc: i64 = 1;\n"
        "    let mut i: i64 = 2;\n"
        "    while i <= n { acc *= i; i += 1; }\n"
        "    acc\n"
        "}\n"
    )
    alt = verify_rust(alt_iter, task, sandbox_cfg=cfg)
    assert alt.syntax_valid is True
    assert alt.semantic_valid is True
    assert alt.public_tests_passed is True
    assert alt.hidden_tests_passed is True

    # 3. Infinite loop -> MUST TERMINATE SAFELY with timed_out=True
    inf_loop = verify_rust("fn fact(_n: i64) -> i64 { loop {} }", task, sandbox_cfg=cfg)
    assert inf_loop.timed_out is True
    assert inf_loop.hidden_tests_passed is False


def test_python_sandbox_blocks_fs_network_credentials_and_output_flood(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AXL_TEST_CREDENTIAL_SENTINEL", "do-not-leak")
    cfg = SandboxConfig(wall_timeout_s=1.5, cpu_timeout_s=1.5, max_output_bytes=4096)

    # 1. Filesystem write blocked by sandbox (removed open + audit hook)
    ok_fs, err_fs, _ = run_isolated_python_vectors(
        "def f(x):\n open('escape.txt','w').write('bad')\n return x\n",
        entry_fn="f",
        ret_type="int",
        vectors=[{"args": [1], "expected": 1}],
        cfg=cfg,
    )
    assert ok_fs is False and ("sandbox_violation" in err_fs or "NameError" in err_fs)

    # 2. Network import blocked by safe __import__ + audit hook
    ok_net, err_net, _ = run_isolated_python_vectors(
        "def f(x):\n import socket\n return x\n",
        entry_fn="f",
        ret_type="int",
        vectors=[{"args": [1], "expected": 1}],
        cfg=cfg,
    )
    assert ok_net is False and "sandbox_violation" in err_net

    # 3. Pre-loaded `os` module import blocked by safe __import__
    ok_env, err_env, _ = run_isolated_python_vectors(
        "def f(x):\n import os\n return os.environ.get('AXL_TEST_CREDENTIAL_SENTINEL','')\n",
        entry_fn="f",
        ret_type="str",
        vectors=[{"args": [1], "expected": ""}],
        cfg=cfg,
    )
    assert ok_env is False and "sandbox_violation" in err_env

    # 4. Raw isolated subprocess also strips parent credential env vars!
    raw_res = run_isolated_command(
        [sys.executable, "-I", "-S", "-c", "import os; print(repr(os.environ.get('AXL_TEST_CREDENTIAL_SENTINEL')))"],
        cwd=tmp_path,
        cfg=cfg,
    )
    assert raw_res.exit_code == 0 and raw_res.stdout.strip() == "None"

    # 5a. Buffered Python output flood triggers output limit cleanly (NOT MemoryError!)
    ok_out, err_out, sbx_out = run_isolated_python_vectors(
        "def f(x):\n while True:\n  print('A'*1000)\n",
        entry_fn="f",
        ret_type="int",
        vectors=[{"args": [1], "expected": 1}],
        cfg=cfg,
    )
    assert ok_out is False
    assert sbx_out.output_limit_exceeded is True
    assert sbx_out.memory_or_resource_killed is False
    assert err_out == "output_limit_exceeded"

    # 5b. Raw OS stdout pipe flood is also killed by streaming output cap
    raw_flood = run_isolated_command(
        [sys.executable, "-I", "-S", "-c", "import sys\nwhile True:\n sys.stdout.write('B'*4096)\n sys.stdout.flush()\n"],
        cwd=tmp_path,
        cfg=cfg,
    )
    assert raw_flood.output_limit_exceeded is True

    # 6. Independent memory-bomb check hits memory/resource cap (NOT output limit)
    ok_mem, err_mem, sbx_mem = run_isolated_python_vectors(
        "def f(x):\n buf = bytearray(512 * 1024 * 1024)\n return len(buf)\n",
        entry_fn="f",
        ret_type="int",
        vectors=[{"args": [1], "expected": 1}],
        cfg=cfg,
    )
    assert ok_mem is False
    assert sbx_mem.memory_or_resource_killed is True
    assert sbx_mem.output_limit_exceeded is False
    assert "memory_limit_exceeded" in err_mem


# ---------------------------------------------------------------------------
# P0 #3 & #5: AXL never fabricates functional pass; strict dataset separation
# ---------------------------------------------------------------------------

def _write_self_contained_mock_cli(path: Path, py_body: str) -> Path:
    """
    Write a self-contained single-file mock CLI executable.
    On POSIX uses single-quoted `python -I -S -c` (zero extra files, zero /tmp writes)
    so Bubblewrap mounts ONLY `/tool/<basename>` read-only.
    """
    assert "'" not in py_body, "Use double quotes in mock CLI Python body for POSIX single-quoting"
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


def test_axl_verifier_never_fabricates_functional_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    task = _load_task("rec_factorial")
    # Case A: No AXL_BIN -> all flags strictly None (unmeasured)
    monkeypatch.delenv("AXL_BIN", raising=False)
    res_none = verify_axl(task["fn_only"]["infija"], "infija", task)
    assert res_none.syntax_valid is None
    assert res_none.semantic_valid is None
    assert res_none.public_tests_passed is None
    assert res_none.hidden_tests_passed is None
    assert res_none.outcome_category == "unmeasured"

    # Case B: Check-only binary (`axl 0.1.0 infija@1 core@0.1 check-only`) passes check,
    # NEVER populates functional pass flags!
    mock_body = (
        "import json, sys\n"
        "if len(sys.argv) == 2 and sys.argv[1] == \"--version\":\n"
        "    print(\"axl 0.1.0 infija@1 core@0.1 check-only\")\n"
        "    sys.exit(0)\n"
        "if len(sys.argv) >= 2 and sys.argv[1] == \"check\":\n"
        "    sys.exit(0)\n"
        "sys.stderr.write(json.dumps({\"schema\": 1, \"phase\": \"cli\", \"code\": \"C_USAGE\"}) + \"\\n\")\n"
        "sys.exit(4)\n"
    )
    mock_script = _write_self_contained_mock_cli(tmp_path / "mock_axl_chk", mock_body)
    monkeypatch.setenv("AXL_BIN", str(mock_script))
    res_chk = verify_axl(task["fn_only"]["infija"], "infija", task, sandbox_cfg=SandboxConfig(wall_timeout_s=3.0, cpu_timeout_s=3.0, max_processes=4))
    assert res_chk.syntax_valid is True
    assert res_chk.semantic_valid is True
    assert res_chk.public_tests_passed is None
    assert res_chk.hidden_tests_passed is None
    assert res_chk.outcome_category == "unmeasured"


# ---------------------------------------------------------------------------
# Phase 1B Final Hardening: Adversarial Sandbox & Oracle Integrity Tests (#1-#9)
# ---------------------------------------------------------------------------

def test_adversarial_oracle_spoofing_rejected_in_rust_and_python() -> None:
    task = _load_task("rec_factorial")
    cfg = SandboxConfig(wall_timeout_s=2.0, cpu_timeout_s=2.0)

    # 1. Rust candidate tries to spoof old "ALL_PASS" stdout + exit(0)
    rust_spoof = 'fn fact(_n: i64) -> i64 { println!("ALL_PASS"); std::process::exit(0); }'
    r1 = verify_rust(rust_spoof, task, sandbox_cfg=cfg)
    assert r1.public_tests_passed is False
    assert r1.hidden_tests_passed is False

    # 2. Rust candidate tries to inject a fake stderr JSON line + exit(0) for public vector only
    rust_spoof2 = 'fn fact(_n: i64) -> i64 { eprintln!(r#"{"idx":0,"status":"ok","type":"int","value":720,"trap":null,"trap_msg":null}"#); std::process::exit(0); }'
    r2 = verify_rust(rust_spoof2, task, sandbox_cfg=cfg)
    assert r2.hidden_tests_passed is False

    # 3. Python candidate prints '{"ok": true}' to stdout trying to spoof pass
    py_spoof = 'def fact(n):\n print(\'{"ok": true}\')\n return 720\n'
    p1 = verify_python(py_spoof, task, sandbox_cfg=cfg)
    assert p1.public_tests_passed is False
    assert p1.hidden_tests_passed is False


def test_adversarial_rust_arbitrary_panic_not_accepted_as_trap() -> None:
    task = _load_task("err_partial_output_before_trap")
    cfg = SandboxConfig(wall_timeout_s=2.0, cpu_timeout_s=2.0)

    # Arbitrary panic!("fake") when b==0 or MIN/-1 MUST NOT match R_ZERO or R_OVERFLOW!
    fake_trap = (
        'fn div_trace(a: i64, b: i64) {\n'
        '    println!("{}", a);\n'
        '    if b == 0 || (a == i64::MIN && b == -1) { panic!("arbitrary unrelated panic"); }\n'
        '    println!("{}", a / b);\n'
        '}\n'
    )
    res = verify_rust(fake_trap, task, sandbox_cfg=cfg)
    assert res.public_tests_passed is True
    assert res.hidden_tests_passed is False


def test_adversarial_python_exact_return_types() -> None:
    task = _load_task("rec_factorial")
    cfg = SandboxConfig(wall_timeout_s=2.0, cpu_timeout_s=2.0)

    # Returning float 720.0 instead of int 720 must FAIL exact type validation
    res_float = verify_python("def fact(n): return 720.0", task, sandbox_cfg=cfg)
    assert res_float.public_tests_passed is False

    # Returning bool True instead of int 1 (even though True == 1 in Python!) must FAIL
    task_sign = _load_task("cond_signum")
    res_bool = verify_python("def sign(x): return True if x > 0 else (-1 if x < 0 else 0)", task_sign, sandbox_cfg=cfg)
    assert res_bool.hidden_tests_passed is False


def test_adversarial_rust_compile_time_env_and_file_access_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AXL_TEST_CREDENTIAL_SENTINEL", "secret-should-not-compile")
    task = _load_task("rec_factorial")
    cfg = SandboxConfig(wall_timeout_s=2.0, cpu_timeout_s=2.0)

    res_env = verify_rust('fn fact(_n: i64) -> i64 { let _ = env!("AXL_TEST_CREDENTIAL_SENTINEL"); 720 }', task, sandbox_cfg=cfg)
    assert res_env.semantic_valid is False
    assert res_env.diagnostic_code == "RUST_FORBIDDEN_CONSTRUCT"

    res_inc = verify_rust('fn fact(_n: i64) -> i64 { let _ = include_str!("Cargo.toml"); 720 }', task, sandbox_cfg=cfg)
    assert res_inc.semantic_valid is False
    assert res_inc.diagnostic_code == "RUST_FORBIDDEN_CONSTRUCT"

    res_unsafe = verify_rust("fn fact(n: i64) -> i64 { unsafe { n } }", task, sandbox_cfg=cfg)
    assert res_unsafe.semantic_valid is False
    assert res_unsafe.diagnostic_code == "RUST_FORBIDDEN_CONSTRUCT"


def test_adversarial_stdin_deadlock_cannot_bypass_wall_timeout(tmp_path: Path) -> None:
    # 256 KiB payload > OS pipe buffer; child never reads stdin and loops forever!
    big_stdin = b"X" * (256 * 1024)
    cfg = SandboxConfig(wall_timeout_s=1.0, cpu_timeout_s=1.0)
    t0 = time.perf_counter()
    res = run_isolated_command(
        [sys.executable, "-I", "-S", "-c", "while True: pass"],
        cwd=tmp_path,
        cfg=cfg,
        stdin_bytes=big_stdin,
    )
    elapsed = time.perf_counter() - t0
    assert res.timed_out is True
    assert elapsed < 4.0, f"Stdin deadlock bypassed wall timeout ({elapsed:.2f}s)"


def test_adversarial_env_var_cannot_spoof_approved_sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AXL_IN_ISOLATED_CONTAINER", "1")
    caps = get_sandbox_capabilities()
    if not caps["approved_for_untrusted_live"]:
        cfg = SandboxConfig(require_approved_sandbox=True)
        with pytest.raises(SandboxEnforcementError):
            run_isolated_command([sys.executable, "-I", "-S", "-c", "print(1)"], cwd=tmp_path, cfg=cfg)


def test_bwrap_command_mount_ordering_and_prlimit_flags(tmp_path: Path) -> None:
    cfg = SandboxConfig(
        wall_timeout_s=2.0,
        cpu_timeout_s=2.0,
        memory_limit_bytes=128 * 1024 * 1024,
        max_file_write_bytes=0,
        writable_work_dir=False,
    )
    argv = _build_bwrap_command(
        "/usr/bin/bwrap",
        "/usr/bin/prlimit",
        ["/usr/bin/python3", str(tmp_path / "prog.py")],
        cwd=tmp_path,
        cfg=cfg,
        env={"PATH": "/usr/bin:/bin"},
    )
    assert "--unshare-all" in argv
    assert "--new-session" in argv
    assert "--die-with-parent" in argv
    assert "--clearenv" in argv
    # CRITICAL (Item #3): --tmpfs /tmp MUST precede --ro-bind <cwd> /work!
    tmpfs_idx = argv.index("--tmpfs")
    work_idx = argv.index("/work")
    assert tmpfs_idx < work_idx
    assert "--ro-bind" == argv[work_idx - 2]
    assert "--cpu=2:3" in argv
    assert f"--as={128 * 1024 * 1024}" in argv
    assert "--fsize=0" in argv
    assert any(a.startswith("--nproc=") for a in argv)
    assert "/work/prog.py" in argv
    assert "TMPDIR" in argv and "MALLOC_ARENA_MAX" in argv
    if os.path.exists("/etc/alternatives"):
        assert "/etc/alternatives" in argv

    # External executable outside cwd and RO prefixes is mounted read-only at `/tool/<basename>`
    ext_dir = tmp_path / "ext_bin"
    work_dir = tmp_path / "work_dir"
    ext_dir.mkdir()
    work_dir.mkdir()
    ext_exe = ext_dir / "axl_tool"
    ext_exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    argv_tool = _build_bwrap_command(
        "/usr/bin/bwrap",
        "/usr/bin/prlimit",
        [str(ext_exe), "--version"],
        cwd=work_dir,
        cfg=cfg,
        env={"PATH": "/usr/bin:/bin"},
    )
    assert "/tool/axl_tool" in argv_tool
    assert argv_tool[-2:] == ["/tool/axl_tool", "--version"]


@pytest.mark.skipif(os.name != "nt", reason="Win32 Job Object assignment check is Windows-specific")
def test_windows_job_assignment_failure_aborts_before_execution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from generation_framework import sandbox as sbx

    marker = tmp_path / "should_never_exist.txt"

    def _fail_assign(_job: int, _proc: int) -> int:
        return 0

    monkeypatch.setattr(sbx._kernel32, "AssignProcessToJobObject", _fail_assign)
    with pytest.raises(SandboxEnforcementError, match="AssignProcessToJobObject failed"):
        run_isolated_command(
            [sys.executable, "-I", "-S", "-c", f"open({str(marker)!r}, 'w').write('RAN')"],
            cwd=tmp_path,
            cfg=SandboxConfig(wall_timeout_s=2.0),
        )
    # Process was spawned SUSPENDED and terminated on assignment failure -> marker MUST NOT exist!
    assert not marker.exists()


def test_coordinated_axl_invoke_adapter_against_mock_contract(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Verify `verify_axl` implements Codex's authoritative production CLI contract
    (`docs/benchmark-invocation.md`, `infija@1`, wire schema 1):
    - `--version` capability detection (rejects `--help` with exit 4 `C_USAGE`)
    - `--surface infija@1` pinning
    - tagged values (`value.type`, `value.value` decimal string for exact i64), `output`, `code`, `fuel_used`
    - exits 0 (ok), 2 (source rejection), 3 (runtime trap), 4 (host/config infrastructure error)
    - distinct classification of passed, incorrect_program, syntax_or_semantic_error,
      unsupported_surface, and infrastructure_error.
    """
    task_fact = _load_task("rec_factorial")
    task_trap = _load_task("err_partial_output_before_trap")
    mock_body = (
        "import json, sys\n"
        "def _err(exit_code, phase, code, msg):\n"
        "    sys.stderr.write(json.dumps({\"schema\": 1, \"phase\": phase, \"code\": code, \"message\": msg}) + \"\\n\")\n"
        "    sys.exit(exit_code)\n"
        "if len(sys.argv) == 2 and sys.argv[1] == \"--version\":\n"
        "    print(\"axl 0.1.0 infija@1 core@0.1\")\n"
        "    sys.exit(0)\n"
        "cmd = sys.argv[1] if len(sys.argv) > 1 else \"\"\n"
        "if cmd not in (\"check\", \"invoke\"):\n"
        "    _err(4, \"cli\", \"C_USAGE\", \"Unsupported subcommand\")\n"
        "sidx = sys.argv.index(\"--surface\") + 1 if \"--surface\" in sys.argv else -1\n"
        "surf = sys.argv[sidx] if sidx > 0 else \"infija\"\n"
        "if surf not in (\"infija\", \"infija@1\"):\n"
        "    _err(4, \"surface\", \"S_UNKNOWN\", \"Unknown surface\")\n"
        "src_text = open(sys.argv[-1], \"r\", encoding=\"utf-8\").read()\n"
        "if \"PARSE_ERR\" in src_text:\n"
        "    _err(2, \"parse\", \"P_EXPECTED\", \"Syntax error\")\n"
        "if \"TYPE_ERR\" in src_text:\n"
        "    _err(2, \"type\", \"T_MISMATCH\", \"Type error\")\n"
        "if \"INFRA_ERR\" in src_text and cmd == \"invoke\":\n"
        "    _err(4, \"host\", \"H_CONFIG\", \"Simulated host config failure\")\n"
        "if cmd == \"check\":\n"
        "    sys.exit(0)\n"
        "fn_name = sys.argv[sys.argv.index(\"--function\") + 1]\n"
        "raw_args = json.loads(sys.argv[sys.argv.index(\"--args-json\") + 1])\n"
        "args = [int(a[\"int\"], 10) if isinstance(a, dict) and \"int\" in a else a for a in raw_args]\n"
        "if fn_name == \"fact\":\n"
        "    if \"WRONG_VAL\" in src_text:\n"
        "        r = 720\n"
        "    else:\n"
        "        r = 1\n"
        "        for k in range(2, args[0] + 1): r *= k\n"
        "    print(json.dumps({\"schema\": 1, \"status\": \"ok\", \"value\": {\"type\": \"int\", \"value\": str(r)}, \"output\": \"\", \"fuel_used\": \"12\", \"code\": None}))\n"
        "    sys.exit(0)\n"
        "if fn_name == \"div_trace\":\n"
        "    a, b = args[0], args[1]\n"
        "    if b == 0:\n"
        "        print(json.dumps({\"schema\": 1, \"status\": \"error\", \"value\": None, \"output\": f\"{a}\\n\", \"fuel_used\": \"7\", \"code\": \"R_ZERO\"}))\n"
        "        _err(3, \"runtime\", \"R_ZERO\", \"Division by zero\")\n"
        "    if a == -(1 << 63) and b == -1:\n"
        "        print(json.dumps({\"schema\": 1, \"status\": \"error\", \"value\": None, \"output\": f\"{a}\\n\", \"fuel_used\": \"7\", \"code\": \"R_OVERFLOW\"}))\n"
        "        _err(3, \"runtime\", \"R_OVERFLOW\", \"Integer overflow\")\n"
        "    q = (abs(a) // abs(b)) * (-1 if (a < 0) ^ (b < 0) else 1)\n"
        "    print(json.dumps({\"schema\": 1, \"status\": \"ok\", \"value\": {\"type\": \"unit\", \"value\": None}, \"output\": f\"{a}\\n{q}\\n\", \"fuel_used\": \"9\", \"code\": None}))\n"
        "    sys.exit(0)\n"
        "_err(4, \"cli\", \"C_FN_NOT_FOUND\", \"Unknown function\")\n"
    )
    wrapper = _write_self_contained_mock_cli(tmp_path / "mock_axl_prod", mock_body)
    monkeypatch.setenv("AXL_BIN", str(wrapper))
    cfg = SandboxConfig(wall_timeout_s=3.0, cpu_timeout_s=3.0, max_processes=4)

    # 1. Exact i64 value pass on pinned infija@1
    res_ok = verify_axl(task_fact["fn_only"]["infija"], "infija", task_fact, sandbox_cfg=cfg)
    assert res_ok.syntax_valid is True
    assert res_ok.semantic_valid is True
    assert res_ok.public_tests_passed is True
    assert res_ok.hidden_tests_passed is True
    assert res_ok.outcome_category == "passed"
    assert res_ok.fuel_used_total == 60  # 5 vectors * 12 fuel

    # 2. Partial output + exit 3 traps (R_ZERO and i64::MIN / -1 R_OVERFLOW)
    res_trap = verify_axl(task_trap["fn_only"]["infija"], "infija@1", task_trap, sandbox_cfg=cfg)
    assert res_trap.outcome_category == "passed"
    assert res_trap.public_tests_passed is True
    assert res_trap.hidden_tests_passed is True

    # 3. Incorrect program (passes public [6]->720, fails hidden)
    res_wrong = verify_axl("WRONG_VAL", "infija", task_fact, sandbox_cfg=cfg)
    assert res_wrong.syntax_valid is True
    assert res_wrong.semantic_valid is True
    assert res_wrong.public_tests_passed is True
    assert res_wrong.hidden_tests_passed is False
    assert res_wrong.outcome_category == "incorrect_program"

    # 4. Source rejection (exit 2): parse vs type phase preserved
    res_parse = verify_axl("PARSE_ERR", "infija", task_fact, sandbox_cfg=cfg)
    assert res_parse.syntax_valid is False and res_parse.semantic_valid is False
    assert res_parse.outcome_category == "syntax_or_semantic_error"
    assert res_parse.diagnostic_code == "P_EXPECTED"

    res_type = verify_axl("TYPE_ERR", "infija", task_fact, sandbox_cfg=cfg)
    assert res_type.syntax_valid is True and res_type.semantic_valid is False
    assert res_type.outcome_category == "syntax_or_semantic_error"
    assert res_type.diagnostic_code == "T_MISMATCH"

    # 5. Unsupported surface -> unmeasured (None flags, NOT incorrect program!)
    res_unsup = verify_axl(task_fact["fn_only"]["exp05_tokenizer_aware_ops"], "exp05_tokenizer_aware_ops", task_fact, sandbox_cfg=cfg)
    assert res_unsup.outcome_category == "unsupported_surface"
    assert res_unsup.syntax_valid is None
    assert res_unsup.public_tests_passed is None
    assert res_unsup.hidden_tests_passed is None

    # 6. Exit 4 host/config error -> infrastructure_error (None functional flags, NOT incorrect program!)
    res_infra = verify_axl("INFRA_ERR", "infija", task_fact, sandbox_cfg=cfg)
    assert res_infra.outcome_category == "infrastructure_error"
    assert res_infra.public_tests_passed is None
    assert res_infra.hidden_tests_passed is None
    assert res_infra.diagnostic_code == "H_CONFIG"


def test_metrics_forbids_mixing_execution_statuses() -> None:
    base = {
        "model": "m",
        "context_mode": "cold_context",
        "variant": "python",
        "task_id": "t1",
        "replica": 1,
        "attempt": 1,
        "syntax_valid": True,
        "semantic_valid": True,
        "hidden_tests_passed": True,
        "input_tokens": 10,
        "cached_input_tokens": 0,
        "output_tokens": 5,
        "reasoning_tokens": None,
        "cost_usd": None,
        "latency_ms": None,
        "validation_ms": 1.0,
    }
    rec_sim = {**base, "execution_status": "simulated_dry_run"}
    rec_live = {**base, "execution_status": "live_measured"}
    with pytest.raises(ValueError, match="mixed execution_status"):
        aggregate_attempts([rec_sim, rec_live])


def test_strict_directory_separation_and_unmeasured_axl_in_dryrun() -> None:
    gen_root = P1_DIR / "generation_framework"
    assert (gen_root / "unexecuted" / "phase2_unexecuted_manifest.json").exists()
    assert (gen_root / "simulated" / "dryrun_simulated_summary.json").exists()
    assert (gen_root / "live" / "README.md").exists()
    # Ensure no mixed flat files remain at gen_root
    assert not (gen_root / "dryrun_simulated_summary.json").exists()

    manifest = json.loads((gen_root / "unexecuted" / "phase2_unexecuted_manifest.json").read_text(encoding="utf-8"))
    assert manifest["execution_status"] == "unexecuted_pending_approval"
    assert manifest["paid_api_calls_executed"] is False
    assert manifest["require_os_container_sandbox"] is True

    sim = json.loads((gen_root / "simulated" / "dryrun_simulated_summary.json").read_text(encoding="utf-8"))
    assert sim["execution_status"] == "simulated_dry_run"
    for g in sim["groups"].values():
        assert g["execution_status"] == "simulated_dry_run"
        assert g["latency_median_ms"] is None
        assert g["total_cost_usd"] is None
        assert g["token_breakdown"]["reasoning_tokens_total"] is None
        if g["variant"] in {"python", "rust"}:
            assert g["functional_test_success"] == 1.0
        else:
            # AXL has no verified runtime yet -> MUST be null!
            assert g["functional_test_success"] is None
            assert g["tokens_per_solved"] is None


# ---------------------------------------------------------------------------
# P1 #8, #9, #10, #13, #14: Holdout, paid-API guard, matched edits, archive
# ---------------------------------------------------------------------------

def test_paid_api_guardrail_and_unfinished_sdk_stub(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = GuardedRemoteProviderAdapter("openai", "gpt-4o", "OPENAI_API_KEY", "openai")
    assert adapter.sdk_integration_status == "unfinished_sdk_stub_phase2"
    with pytest.raises(PaidApiBlockedError):
        adapter.generate(
            system_prompt="sys",
            user_prompt="usr",
            temperature=0.0,
            top_p=1.0,
            max_output_tokens=64,
            context_mode="cold_context",
            paid_approved=False,
        )
    # Even with explicit dual approval, unfinished Phase 2 SDK raises NotImplementedError (never silently calls network)
    monkeypatch.setenv("AXL_ALLOW_PAID_API", "1")
    with pytest.raises(NotImplementedError):
        adapter.generate(
            system_prompt="sys",
            user_prompt="usr",
            temperature=0.0,
            top_p=1.0,
            max_output_tokens=64,
            context_mode="cold_context",
            paid_approved=True,
        )


def test_repair_prompt_never_leaks_hidden_vectors_and_holdout_loader(tmp_path: Path) -> None:
    task = _load_task("algo_gcd_euclid")
    prompt = build_task_prompt(task, "infija", feedback="mismatch on public example", prev_source="gcd(a:int,b:int):int=a")
    assert "48" in prompt
    assert "1071" not in prompt

    # External holdout loader validates visibility + sha256
    h_file = tmp_path / "private_holdout.json"
    h_file.write_text(json.dumps({"visibility": "private_holdout", "tasks": []}), encoding="utf-8")
    bundle, digest = load_external_holdout(h_file)
    assert bundle is not None and digest is not None and len(digest) == 64

    # Seeded procedural holdout generates deterministic boundary >2^53 vectors
    proc_vecs = generate_procedural_holdout_vectors("arith_midpoint_trunc", seed=999, count=6)
    assert len(proc_vecs) == 6
    assert any(abs(v["args"][0]) > (1 << 53) for v in proc_vecs)


def test_tokenization_lab_matched_edits_separated_costs_and_archive() -> None:
    assert (P1_DIR / "archive" / "phase1a_tokenization_summary.json").exists()
    full = json.loads((P1_DIR / "tokenization_results.json").read_text(encoding="utf-8"))
    assert full["provider_count"] == 9
    assert full["phase1a_vs_phase1b_delta"] is not None
    # P1 #9 separated cost dimensions
    sep = full["separated_cost_o200k"]["exp05_tokenizer_aware_ops"]
    assert sep["source_output_tokens_total"] > 0
    assert sep["input_guide_tokens"] > 0
    assert sep["reasoning_tokens"] is None
    assert sep["retry_tokens"] is None
    assert sep["total_tokens_per_solved_task"] is None
    # P1 #10 matched-context edit comparison
    mc = full["incremental_modifications"]["openai_o200k_base"]["matched_context_edit_comparison"]
    assert "search_replace_hunk" in mc["python"]["strategies"]
    assert "unified_diff_hunk" in mc["python"]["strategies"]
    assert "exp10_structural_patch" in mc["infija"]["strategies"]


def test_real_axl_cli_verification_artifact_and_optional_live_smoke() -> None:
    """Validate recorded real-CLI 214-vector verification artifact, and run live smoke check when AXL_BIN is set."""
    art = json.loads((P1_DIR / "axl_cli_verification.json").read_text(encoding="utf-8"))
    assert art["surface_pinned"] == "infija@1"
    assert art["wire_schema"] == 1
    assert art["paid_api_calls_executed"] is False
    s = art["summary"]
    assert s["executable_v0_1_tasks_total"] == 43
    assert s["executable_v0_1_tasks_passed"] == 43
    assert s["public_regression_vectors_total"] == 214
    assert s["public_regression_vectors_passed"] == 214
    assert s["all_negative_contract_probes_passed"] is True
    assert art["failures"] == []

    # Optional live smoke check whenever caller supplies a real AXL_BIN
    live_bin = os.environ.get("AXL_BIN")
    if live_bin and Path(live_bin).is_file():
        cfg = SandboxConfig(wall_timeout_s=5.0, cpu_timeout_s=5.0, max_processes=4)
        t_trap = _load_task("err_partial_output_before_trap")
        res = verify_axl(t_trap["source"]["infija"], "infija", t_trap, sandbox_cfg=cfg)
        assert res.outcome_category == "passed"
        assert res.public_tests_passed is True
        assert res.hidden_tests_passed is True
