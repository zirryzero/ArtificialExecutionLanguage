"""
Automated Phase 2C Pytest Suite — Private Editing-Task Runner & 5-Surface CLI Integration.

Verifies with ZERO paid API calls and ZERO real LLM execution:
  1. Actual edit application for all 5 strategies (`full_rewrite`, `localized_fn_replace`,
     `search_replace_hunk`, `unified_diff_hunk`, `exp10_structural_patch`) onto real
     10-function modules across Python, Rust, and AXL.
  2. Functional oracle verification of applied edits (correct edits pass public & hidden
     vectors; buggy edits fail hidden vectors; malformed/mismatched/ambiguous patches fail
     closed as `patch_apply_failed` without ever passing!).
  3. End-to-end `PrivateEditBenchmarkRunner` against an in-process loopback mock LLM server:
     - Enforces approved Linux kernel isolation gate (`SandboxEnforcementError` on Windows/unapproved)
     - Enforces retry repair loop (Attempt 1 broken patch -> Attempt 2 valid patch -> solved!)
     - Never leaks hidden evaluation vectors into edit prompts or repair prompts
     - Marks unsupported surfaces cleanly (`null`)
  4. Validates the recorded 5-surface live CLI verification artifact
     (`benchmarks/phase2c/axl_5surface_cli_verification.json`): 5/5 surfaces, 43/43 5-way
     canonical IR equality, 1,070/1,070 invocations passed, 11/11 exploratory tasks strictly `null`.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from pathlib import Path
from typing import Any
import pytest

from generation_framework.edit_runner import (
    PrivateEditBenchmarkRunner,
    apply_generated_edit,
    build_edit_prompt,
    evaluate_edit_attempt,
)
from generation_framework.providers import LocalOpenAICompatibleAdapter
from generation_framework.sandbox import SandboxConfig, SandboxEnforcementError, get_sandbox_capabilities
from multifn_edit_lab import _build_scenario

REPO_ROOT = Path(__file__).resolve().parents[2]
P2C_DIR = REPO_ROOT / "benchmarks" / "phase2c"


def _make_edit_task(scale: int = 10, archetype: str = "localized_body_fix") -> tuple[dict[str, Any], dict[str, Any]]:
    sc = _build_scenario(scale, archetype)
    task = {
        "id": f"priv_edit_{scale}_{archetype}",
        "function_count": scale,
        "edit_archetype": archetype,
        "instruction": sc["instruction"],
        "entry_fn": sc["task_spec"]["entry_fn"],
        "param_types": sc["task_spec"]["param_types"],
        "return_type": sc["task_spec"]["return_type"],
        "public_vectors": sc["task_spec"]["public_vectors"],
        "hidden_vectors": sc["task_spec"]["hidden_vectors"],
        "base_sources": {
            **sc["base_sources"],
            "python": "\n".join(sc["base_sources"]["python"].splitlines()[:-1]),
            "rust": "\n".join(sc["base_sources"]["rust"].splitlines()[:-1]),
        },
    }
    return sc, task


def test_edit_application_and_independent_functional_verification_python_and_rust() -> None:
    sc, task = _make_edit_task(10, "localized_body_fix")
    cfg = SandboxConfig(wall_timeout_s=3.0, cpu_timeout_s=3.0, max_processes=4)

    # 1. Python localized_fn_replace, search_replace_hunk, and unified_diff_hunk all apply and PASS hidden tests!
    for strat, payload in (
        ("localized_fn_replace", sc["localized_payloads"]["python"]),
        ("search_replace_hunk", sc["search_replace_payloads"]["python"]),
        ("unified_diff_hunk", sc["unified_diff_payloads"]["python"]),
    ):
        applied, updated, ver = evaluate_edit_attempt(
            task["base_sources"]["python"], payload, strategy=strat, variant="python", task=task, sandbox_cfg=cfg
        )
        assert applied is True and updated is not None, f"Python {strat} failed to apply"
        assert ver.outcome_category == "passed"
        assert ver.public_tests_passed is True and ver.hidden_tests_passed is True

    # 2. Rust localized_fn_replace and search_replace_hunk apply, compile in sandbox, and PASS hidden tests!
    for strat, payload in (
        ("localized_fn_replace", sc["localized_payloads"]["rust"]),
        ("search_replace_hunk", sc["search_replace_payloads"]["rust"]),
    ):
        applied, updated, ver = evaluate_edit_attempt(
            task["base_sources"]["rust"], payload, strategy=strat, variant="rust", task=task, sandbox_cfg=cfg
        )
        assert applied is True and updated is not None, f"Rust {strat} failed to apply"
        assert ver.outcome_category == "passed"
        assert ver.public_tests_passed is True and ver.hidden_tests_passed is True

    # 3. Syntactically valid but semantically WRONG edit applies cleanly and FAILS functional oracle!
    bad_edit = "def target_core(a,b): return 27"  # hardcoded to public example (4+5)*3 == 27
    applied, _upd, ver_bad = evaluate_edit_attempt(
        task["base_sources"]["python"], bad_edit, strategy="localized_fn_replace", variant="python", task=task, sandbox_cfg=cfg
    )
    assert applied is True
    assert ver_bad.public_tests_passed is True
    assert ver_bad.hidden_tests_passed is False
    assert ver_bad.outcome_category == "incorrect_program"

    # 4. Malformed / mismatched / unknown-target patches FAIL CLOSED (`patch_apply_failed`)!
    for strat, bad_payload, expected_code in (
        ("localized_fn_replace", "def nonexistent(a,b): return a+b", "PATCH_TARGET_NOT_FOUND"),
        ("search_replace_hunk", "<<<SEARCH\nnot_in_file()\n===\nx()\n>>>", "PATCH_SEARCH_MISMATCH"),
        ("unified_diff_hunk", "@@ -1,1 +1,1 @@\n-wrong_context\n+new_line", "PATCH_DIFF_CONTEXT_MISMATCH"),
        ("exp10_structural_patch", "@replace no_such_fn a+b", "PATCH_TARGET_NOT_FOUND"),
    ):
        ap, _u, v_err = evaluate_edit_attempt(
            task["base_sources"]["python"], bad_payload, strategy=strat, variant="python", task=task, sandbox_cfg=cfg
        )
        assert ap is False
        assert v_err.outcome_category == "patch_apply_failed"
        assert v_err.diagnostic_code == expected_code
        assert v_err.hidden_tests_passed is False


def test_exp10_structural_patch_applies_to_single_and_two_function_axl_edits() -> None:
    sc1, _ = _make_edit_task(10, "localized_body_fix")
    ok1, out1, err1 = apply_generated_edit(
        sc1["base_sources"]["exp05_tokenizer_aware_ops"],
        sc1["patch_exp10"],
        "exp10_structural_patch",
        "exp05_tokenizer_aware_ops",
    )
    assert ok1, err1
    assert "target_core(a,b)=(a+b)*3" in out1

    sc2, _ = _make_edit_task(10, "signature_and_callsite_update")
    ok2, out2, err2 = apply_generated_edit(
        sc2["base_sources"]["exp05_tokenizer_aware_ops"],
        sc2["patch_exp10"],
        "exp10_structural_patch",
        "exp05_tokenizer_aware_ops",
    )
    assert ok2, err2
    assert "target_core(a,b,k)=(a+b)*k" in out2
    assert "target_core(a,b,5)" in out2


def test_private_edit_runner_retry_gate_and_no_hidden_leak(tmp_path: Path) -> None:
    sc, task = _make_edit_task(10, "localized_body_fix")

    # Verify edit prompt NEVER leaks hidden vector values (e.g. args=[100, 25])!
    prompt = build_edit_prompt(task, "python", "localized_fn_replace", feedback="PATCH_TARGET_NOT_FOUND", prev_edit="def bad(): pass")
    assert "100" not in prompt
    assert "4" in prompt and "5" in prompt

    # Spin up local loopback mock server: Attempt 1 sends broken patch, Attempt 2 sends correct patch!
    replies = [
        "def nonexistent(a,b): return a+b",
        sc["localized_payloads"]["python"],
    ]
    idx_box = [0]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            raw = json.dumps({"object": "list", "data": [{"id": "mock-coder"}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self) -> None:
            n = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(n)
            reply = replies[min(idx_box[0], len(replies) - 1)]
            idx_box[0] += 1
            raw = json.dumps({
                "choices": [{"message": {"content": reply}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 250, "completion_tokens": 20},
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        adapter = LocalOpenAICompatibleAdapter("mock-coder", base_url=f"http://127.0.0.1:{port}/v1", server_kind="generic", stream=False)
        caps = get_sandbox_capabilities()

        # Approved Linux sandbox gate MUST fail closed on non-approved hosts (Windows)
        if not caps["approved_for_untrusted_live"]:
            strict_runner = PrivateEditBenchmarkRunner(
                adapter=adapter,
                variants=["python"],
                strategies_by_variant={"python": ["localized_fn_replace"]},
                require_approved_sandbox=True,
            )
            with pytest.raises(SandboxEnforcementError):
                strict_runner.run_edit_suite(
                    experiment_id="edit-gate",
                    edit_tasks=[task],
                    out_dir=tmp_path / "gate",
                    holdout_source="external_private_holdout",
                    holdout_sha256="a" * 64,
                    plan_only=False,
                )

        # End-to-end retry verification (dev override on Windows, approved bwrap on Linux)
        runner = PrivateEditBenchmarkRunner(
            adapter=adapter,
            variants=["python"],
            strategies_by_variant={"python": ["localized_fn_replace"]},
            max_attempts=2,
            require_approved_sandbox=caps["approved_for_untrusted_live"],
        )
        res = runner.run_edit_suite(
            experiment_id="edit-e2e",
            edit_tasks=[task],
            out_dir=tmp_path / "e2e",
            holdout_source="external_private_holdout",
            holdout_sha256="b" * 64,
            plan_only=False,
        )
        grp = next(iter(res["summary"]["groups"].values()))
        assert grp["first_attempt_correctness"] == 0.0
        assert grp["functional_test_success"] == 1.0
        assert grp["mean_correction_attempts"] == 1.0
    finally:
        srv.shutdown()
        srv.server_close()


def test_five_surface_cli_verification_artifact() -> None:
    art = json.loads((P2C_DIR / "axl_5surface_cli_verification.json").read_text(encoding="utf-8"))
    assert art["paid_api_calls_executed"] is False
    assert art["wire_schema"] == 1
    s = art["summary"]
    assert s["surfaces_verified_count"] == 5
    assert set(s["surfaces_verified"]) == {"infija@1", "exp04@1", "exp05@1", "exp07@1", "arbol@1"}
    assert s["canonical_ir_identical_tasks"] == 43
    assert s["canonical_ir_mismatches"] == []
    assert s["total_cross_surface_invocations"] == 1070
    assert s["total_cross_surface_invocations_passed"] == 1070
    assert s["exploratory_future_tasks_unmeasured"] == 11
    assert s["all_negative_contract_probes_passed"] is True
    assert art["failures"] == []
    for row in art["exploratory_unmeasured_tasks"]:
        assert row["functional_tests_passed"] is None
