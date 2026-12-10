"""
Automated Phase 3A Pytest Suite — Final Readiness, Nested-Call Patch Safety,
Frozen 10-Task Pilot Controls, Approval/Sandbox Gates & Section 4 Metrics.

Runs completely offline with ZERO paid API calls and ZERO real-model generation.
"""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from generation_framework.edit_runner import (
    apply_generated_edit,
    verify_unaffected_code_preserved,
)
from generation_framework.metrics import aggregate_attempts
from generation_framework.sandbox import SandboxEnforcementError, get_sandbox_capabilities
from multifn_edit_lab import _build_scenario
from phase3a_pilot import (
    PILOT_TASK_IDS,
    PILOT_VARIANTS,
    build_frozen_pilot_manifest,
    run_pilot_execution,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
P3A_DIR = REPO_ROOT / "benchmarks" / "phase3a"


def test_nested_call_patch_handling_and_exp07_exclusion() -> None:
    # 1. Nested calls + string literal + partial-identifier guard in exp05@1 / infija@1
    base_exp05 = (
        'scale(x)=x*2\n'
        'my_scale(x)=x+1\n'
        'helper(x)=x+3\n'
        'run(x)=scale(helper(x))+scale(scale(x))+my_scale(x)\n'
        'label(x)="scale(1)"\n'
        'print(run(4))\n'
    )
    ok, upd, err = apply_generated_edit(
        base_exp05,
        "@sig scale(x,k) x*k\n@call run scale +arg 5",
        "exp10_structural_patch",
        "exp05@1",
    )
    assert ok, err
    lines = upd.splitlines()
    assert lines[0] == "scale(x,k)=x*k"
    assert lines[3] == "run(x)=scale(helper(x),5)+scale(scale(x,5),5)+my_scale(x)"
    # Unaffected functions (`my_scale`, `helper`, `label`) and entry expression strictly untouched
    preserved, diff = verify_unaffected_code_preserved(
        base_exp05, upd, variant="exp05@1", allowed_modified_functions={"scale", "run"}
    )
    assert preserved, diff

    # 2. Nested S-expression calls in arbol@1
    base_arbol = (
        "scale(x)=(* x 2)\n"
        "helper(x)=(+ x 3)\n"
        "run(x)=(+ (@scale (@helper x)) (@scale (@scale x)))\n"
        "(print (@run 4))\n"
    )
    ok_a, upd_a, err_a = apply_generated_edit(
        base_arbol,
        "@sig scale(x,k) (* x k)\n@call run scale +arg 5",
        "exp10_structural_patch",
        "arbol@1",
    )
    assert ok_a, err_a
    assert upd_a.splitlines()[2] == "run(x)=(+ (@scale (@helper x) 5) (@scale (@scale x 5) 5))"
    preserved_a, diff_a = verify_unaffected_code_preserved(
        base_arbol, upd_a, variant="arbol@1", allowed_modified_functions={"scale", "run"}
    )
    assert preserved_a, diff_a

    # 3. Parenthesis-free exp07@1 MUST explicitly reject `@call +arg` (fail-closed)
    base_exp07 = "scale(x)=* x 2\nrun(x)=scale + x 1\nprint run 4\n"
    ok_7, _, err_7 = apply_generated_edit(
        base_exp07,
        "@call run scale +arg 5",
        "exp10_structural_patch",
        "exp07@1",
    )
    assert not ok_7
    assert "PATCH_STRATEGY_UNSUPPORTED_FOR_SURFACE" in err_7

    # 4. exp07@1 `@replace` preserves space before `==` (avoids maximal-munch `===` / `==`)
    base_eq = "eq(a,b)= == a b\nprint eq 1 1\n"
    ok_eq, upd_eq, err_eq = apply_generated_edit(
        base_eq, "@replace eq == b a", "exp10_structural_patch", "exp07@1"
    )
    assert ok_eq, err_eq
    assert upd_eq.splitlines()[0] == "eq(a,b)= == b a"


def test_all_edit_strategies_preserve_unaffected_code_byte_for_byte() -> None:
    sc = _build_scenario(10, "localized_body_fix")
    target = "target_core"

    # Python: localized_fn_replace, search_replace_hunk, unified_diff_hunk
    base_py = "\n".join(sc["base_sources"]["python"].splitlines()[:-1]) + "\n"
    for strat, payload in [
        ("localized_fn_replace", sc["localized_payloads"]["python"]),
        ("search_replace_hunk", sc["search_replace_payloads"]["python"]),
        ("unified_diff_hunk", sc["unified_diff_payloads"]["python"]),
    ]:
        ok, upd, err = apply_generated_edit(base_py, payload, strat, "python")
        assert ok, f"{strat}: {err}"
        preserved, diff = verify_unaffected_code_preserved(
            base_py, upd, variant="python", allowed_modified_functions={target}
        )
        assert preserved, f"python/{strat} mutated unaffected code: {diff}"

    # Rust: localized_fn_replace, search_replace_hunk, unified_diff_hunk
    base_rs = "\n".join(sc["base_sources"]["rust"].splitlines()[:-1]) + "\n"
    for strat, payload in [
        ("localized_fn_replace", sc["localized_payloads"]["rust"]),
        ("search_replace_hunk", sc["search_replace_payloads"]["rust"]),
        ("unified_diff_hunk", sc["unified_diff_payloads"]["rust"]),
    ]:
        ok, upd, err = apply_generated_edit(base_rs, payload, strat, "rust")
        assert ok, f"{strat}: {err}"
        preserved, diff = verify_unaffected_code_preserved(
            base_rs, upd, variant="rust", allowed_modified_functions={target}
        )
        assert preserved, f"rust/{strat} mutated unaffected code: {diff}"

    # AXL exp05: localized_fn_replace & exp10_structural_patch
    base_axl = sc["base_sources"]["exp05_tokenizer_aware_ops"] + "\n"
    for strat, payload in [
        ("localized_fn_replace", sc["localized_payloads"]["exp05_tokenizer_aware_ops"]),
        ("exp10_structural_patch", sc["patch_exp10"]),
    ]:
        ok, upd, err = apply_generated_edit(base_axl, payload, strat, "exp05@1")
        assert ok, f"{strat}: {err}"
        preserved, diff = verify_unaffected_code_preserved(
            base_axl, upd, variant="exp05@1", allowed_modified_functions={target}
        )
        assert preserved, f"exp05/{strat} mutated unaffected code: {diff}"

    # Negative check: tampering with an unaffected function MUST be detected!
    first_untouched = next(ln for ln in base_axl.splitlines() if "(" in ln and not ln.startswith(f"{target}("))
    tampered = base_axl.replace(first_untouched, first_untouched + "+0", 1)
    preserved_bad, diff_bad = verify_unaffected_code_preserved(
        base_axl, tampered, variant="exp05@1", allowed_modified_functions={target}
    )
    assert not preserved_bad and len(diff_bad) >= 1


def test_phase3a_frozen_manifest_and_integrated_5surface_artifact() -> None:
    manifest = json.loads((P3A_DIR / "pilot_manifest_v1.json").read_text(encoding="utf-8"))
    assert manifest["phase"] == "3A"
    assert manifest["pilot_role"] == "public_exploratory_pilot_NOT_confirmatory"
    assert manifest["execution_status"] == "unexecuted_pending_approval"
    assert manifest["real_model_execution_authorized"] is False
    assert manifest["paid_api_calls_executed"] is False
    assert manifest["variants"] == PILOT_VARIANTS
    assert [t["id"] for t in manifest["tasks"]] == PILOT_TASK_IDS
    assert len({t["category"] for t in manifest["tasks"]}) == 9

    ectrl = manifest["experimental_controls"]
    assert ectrl["total_planned_episodes"] == 10 * 7 * 2 * 3  # 420
    assert ectrl["hidden_vectors_exposed_in_prompts_or_feedback"] is False
    assert ectrl["failed_attempts_and_retry_tokens_counted"] is True
    assert ectrl["model_errors_separated_from_infra_errors"] is True
    assert manifest["sandbox_and_cli_controls"]["require_approved_linux_bwrap_prlimit"] is True

    # All measured metrics MUST be strictly null before director-approved live execution
    mr = manifest["measured_results"]
    assert mr["status"] == "unexecuted_pending_approval"
    for k, v in mr.items():
        if k != "status":
            assert v is None, f"Unmeasured pilot metric {k!r} must be null, got {v!r}"

    # Every variant has a frozen guide with measured token counts
    for var in PILOT_VARIANTS:
        g = manifest["language_guides"][var]
        assert len(g["text"]) > 200
        assert isinstance(g["overhead"]["cl100k_base_tokens"], int)
        assert isinstance(g["overhead"]["o200k_base_tokens"], int)

    # Integrated 5-surface CLI verification artifact (1,070 invocations, 43/43 IR, 11/11 exploratory null)
    cli_art = json.loads((P3A_DIR / "integrated_5surface_cli_verification.json").read_text(encoding="utf-8"))
    s = cli_art["summary"]
    assert s["surfaces_verified_count"] == 5
    assert set(s["surfaces_verified"]) == {"infija@1", "exp04@1", "exp05@1", "exp07@1", "arbol@1"}
    assert s["canonical_ir_identical_tasks"] == 43
    assert s["canonical_ir_mismatches"] == []
    assert s["total_cross_surface_invocations"] == 1070
    assert s["total_cross_surface_invocations_passed"] == 1070
    assert s["exploratory_future_tasks_unmeasured"] == 11
    assert s["all_negative_contract_probes_passed"] is True
    assert cli_art["failures"] == []


def test_pilot_director_approval_and_sandbox_enforcement_gates(tmp_path: Path) -> None:
    manifest = build_frozen_pilot_manifest(replicas=1, context_modes=["cold_context"])

    # 1. Attempting live execution without explicit Project Director approval MUST raise PermissionError
    with pytest.raises(PermissionError):
        run_pilot_execution(
            manifest=manifest,
            axl_bin=None,
            out_dir=tmp_path / "no_approval",
            execute_live=True,
            director_approved=False,
        )

    # 2. Plan-only mode executes cleanly with zero network/model calls
    plan = run_pilot_execution(
        manifest=manifest,
        axl_bin=None,
        out_dir=tmp_path / "plan_only",
        execute_live=False,
        director_approved=False,
    )
    assert plan["plan_only"] is True
    assert Path(plan["manifest_path"]).exists()

    # 3. On non-approved hosts (Windows), live execution even with approval MUST fail closed on sandbox gate
    caps = get_sandbox_capabilities()
    if not caps["approved_for_untrusted_live"]:
        with pytest.raises(SandboxEnforcementError):
            run_pilot_execution(
                manifest=manifest,
                axl_bin=None,
                out_dir=tmp_path / "win_blocked",
                execute_live=True,
                director_approved=True,
            )


def test_section4_metrics_end_to_end_time_null_policy_and_error_separation() -> None:
    def _rec(attempt: int, *, passed: bool, lat: float | None, val: float | None, infra: str | None = None) -> dict:
        return {
            "execution_status": "live_measured",
            "model": "qwen2.5-coder:7b-instruct-q4_K_M",
            "context_mode": "cold_context",
            "variant": "exp05@1",
            "task_id": "rec_factorial",
            "replica": 1,
            "attempt": attempt,
            "input_tokens": 300 if infra is None else None,
            "cached_input_tokens": None,  # Unavailable -> MUST stay null
            "output_tokens": 40 if infra is None else None,
            "reasoning_tokens": None,  # Unavailable -> MUST stay null
            "ttft_ms": 42.5 if attempt == 1 and infra is None else None,
            "latency_ms": lat,
            "validation_ms": val,
            "syntax_valid": None if infra else True,
            "semantic_valid": None if infra else True,
            "public_tests_passed": None if infra else passed,
            "hidden_tests_passed": None if infra else passed,
            "cost_usd": 0.0 if infra is None else None,
            "outcome_category": "infrastructure_error" if infra else ("passed" if passed else "incorrect_program"),
            "infra_error": infra,
        }

    # Episode fails Attempt 1 (model error), succeeds Attempt 2
    agg = aggregate_attempts([
        _rec(1, passed=False, lat=500.0, val=50.0),
        _rec(2, passed=True, lat=400.0, val=50.0),
    ])
    g = next(iter(agg["groups"].values()))
    assert g["first_attempt_correctness"] == 0.0
    assert g["final_functional_success"] == 1.0
    assert g["mean_correction_attempts"] == 1.0
    assert g["model_error_attempts"] == 1
    assert g["infra_error_attempts"] == 0
    assert g["tokens_per_solved"] == 680.0  # (300+40) + (300+40) -> includes failed attempt!
    assert g["end_to_end_ms_per_solved"] == 1000.0  # (500+50) + (400+50)
    assert g["ttft_median_ms"] == 42.5
    assert g["token_breakdown"]["reasoning_tokens_total"] is None
    assert g["token_breakdown"]["cached_input_tokens_total"] is None

    # Infrastructure error separated from model errors & missing latency yields null end_to_end_ms_per_solved
    agg_inf = aggregate_attempts([_rec(1, passed=False, lat=None, val=None, infra="server_unreachable")])
    gi = next(iter(agg_inf["groups"].values()))
    assert gi["infra_error_attempts"] == 1
    assert gi["model_error_attempts"] == 0
    assert gi["end_to_end_ms_per_solved"] is None
    assert gi["tokens_per_solved"] is None
