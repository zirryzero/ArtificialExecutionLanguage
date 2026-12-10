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
from pathlib import Path
import pytest

from generation_framework.holdout import generate_procedural_holdout_vectors, load_external_holdout
from generation_framework.metrics import aggregate_attempts
from generation_framework.providers import GuardedRemoteProviderAdapter, PaidApiBlockedError
from generation_framework.runner import build_task_prompt
from generation_framework.sandbox import SandboxConfig, run_isolated_command, run_isolated_python_vectors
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

    # 5. Output flood killed safely
    ok_out, err_out, sbx_out = run_isolated_python_vectors(
        "def f(x):\n while True:\n  print('A'*1000)\n",
        entry_fn="f",
        ret_type="int",
        vectors=[{"args": [1], "expected": 1}],
        cfg=cfg,
    )
    assert ok_out is False
    assert sbx_out.timed_out or sbx_out.output_limit_exceeded or "timeout" in err_out


# ---------------------------------------------------------------------------
# P0 #3 & #5: AXL never fabricates functional pass; strict dataset separation
# ---------------------------------------------------------------------------

def test_axl_verifier_never_fabricates_functional_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    task = _load_task("rec_factorial")
    # Case A: No AXL_BIN -> all flags strictly None (unmeasured)
    monkeypatch.delenv("AXL_BIN", raising=False)
    res_none = verify_axl(task["fn_only"]["infija"], "infija", task)
    assert res_none.syntax_valid is None
    assert res_none.semantic_valid is None
    assert res_none.public_tests_passed is None
    assert res_none.hidden_tests_passed is None

    # Case B: Even with a mock `axl check` exiting 0, functional test flags MUST remain None!
    mock_script = tmp_path / ("mock_axl.cmd" if os.name == "nt" else "mock_axl.sh")
    mock_script.write_text("@exit /b 0\n" if os.name == "nt" else "#!/bin/sh\nexit 0\n", encoding="utf-8")
    if os.name != "nt":
        mock_script.chmod(0o755)
    monkeypatch.setenv("AXL_BIN", str(mock_script))
    res_chk = verify_axl(task["fn_only"]["infija"], "infija", task)
    assert res_chk.syntax_valid is True
    assert res_chk.semantic_valid is True
    assert res_chk.public_tests_passed is None
    assert res_chk.hidden_tests_passed is None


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
