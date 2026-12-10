"""
Automated pytest verification suite for AXL Phase 1 research artifacts and tooling.
"""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from generation_framework.providers import GuardedRemoteProviderAdapter, PaidApiBlockedError
from generation_framework.runner import build_task_prompt

REPO_ROOT = Path(__file__).resolve().parents[2]
P1_DIR = REPO_ROOT / "benchmarks" / "phase1"
RESEARCH_DIR = REPO_ROOT / "research"


def test_phase0_verification_zero_discrepancies() -> None:
    data = json.loads((P1_DIR / "phase0_verification.json").read_text(encoding="utf-8"))
    assert data["observations_checked"] == 126
    assert data["totals_match_recorded"] is True
    assert data["discrepancies_count"] == 0
    claim = data["implicit_entry_point_claim_check"]
    assert claim["measured_explicit_o200k_infija"] == 124
    assert claim["measured_implicit_o200k_infija"] == 100
    assert claim["explicit_matches_claim"] is True
    assert claim["implicit_matches_claim"] is True
    for row in data["baseline_execution_checks"]:
        assert row["python"]["matches_expected"] is True
        assert row["rust"]["matches_expected"] is True


def test_phase1_corpus_requirements() -> None:
    corpus = json.loads((P1_DIR / "corpus_phase1.json").read_text(encoding="utf-8"))
    assert corpus["task_count"] >= 50
    required_categories = {
        "arithmetic",
        "boolean_logic",
        "conditionals",
        "functions",
        "recursion",
        "string_processing",
        "algorithmic_composition",
        "error_handling",
        "collections_and_transformations",
        "semantic_modifications",
    }
    assert set(corpus["category_counts"].keys()) == required_categories
    assert len(corpus["variants"]) == 16  # 5 Phase 0 + 9 Phase 1 full + rust + python
    for task in corpus["tasks"]:
        assert len(task["public_vectors"]) >= 1
        assert len(task["hidden_vectors"]) >= 2
        assert task["status"] in {"executable_v0_1", "exploratory_future"}
        for src in task["source"].values():
            assert "\r" not in src
            assert not src.endswith("\n")


def test_cross_language_parity_verification() -> None:
    ver = json.loads((P1_DIR / "corpus_verification.json").read_text(encoding="utf-8"))
    assert ver["python"]["passed"] == ver["python"]["total"] and ver["python"]["total"] >= 200
    assert ver["rust"]["compiled"] is True
    assert ver["rust"]["passed"] == ver["rust"]["total"] and ver["rust"]["total"] == ver["python"]["total"]
    assert ver["axl_v0_1_evaluator"]["passed"] == ver["axl_v0_1_evaluator"]["total"]


def test_eleven_semantic_primitives_verified() -> None:
    prims = json.loads((RESEARCH_DIR / "semantic_primitives.json").read_text(encoding="utf-8"))
    names = {p["name"] for p in prims["primitives"]}
    expected = {"MAP", "FILTER", "REDUCE", "SORT", "GROUP", "FIND", "MATCH", "RANGE", "ZIP", "AGGREGATE", "ASSERT"}
    assert names == expected
    assert prims["reference_verification"]["python"]["passed"] == prims["reference_verification"]["python"]["total"]
    assert prims["reference_verification"]["rust"]["passed"] == prims["reference_verification"]["rust"]["total"]


def test_tokenization_lab_invariants_and_null_generation_fields() -> None:
    full = json.loads((P1_DIR / "tokenization_results.json").read_text(encoding="utf-8"))
    assert full["provider_count"] >= 8
    assert full["total_source_observations"] == full["corpus_task_count"] * full["variant_count"] * full["provider_count"]
    # Unmeasured generation metrics must be null per AGENTS.md
    for key in ("model", "latency_ms", "first_attempt_correctness", "syntax_validity", "semantic_validity", "functional_test_success"):
        assert full["generation"][key] is None
    # Verify exact roundtrip for OpenAI, Qwen, DeepSeek, StarCoder2, CodeLlama, Anthropic legacy
    for pk in ("openai_p50k_base", "openai_cl100k_base", "openai_o200k_base", "qwen2_5_coder", "deepseek_v3", "starcoder2", "codellama", "anthropic_legacy_claude2"):
        assert full["providers"][pk]["roundtrip_exact_rate"] == 1.0


def test_paid_api_guardrail_blocks_unapproved_calls() -> None:
    adapter = GuardedRemoteProviderAdapter("openai", "gpt-4o", "OPENAI_API_KEY")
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


def test_repair_prompt_never_leaks_hidden_vectors() -> None:
    corpus = json.loads((P1_DIR / "corpus_phase1.json").read_text(encoding="utf-8"))
    task = next(t for t in corpus["tasks"] if t["id"] == "algo_gcd_euclid")
    prompt = build_task_prompt(task, "infija", feedback="mismatch on public example", prev_source="gcd(a:int,b:int):int=a")
    assert "48" in prompt  # public vector
    assert "1071" not in prompt  # hidden vector must NEVER appear


def test_generation_framework_distinguishes_simulated_vs_unexecuted() -> None:
    manifest = json.loads((P1_DIR / "generation_framework" / "phase2_unexecuted_manifest.json").read_text(encoding="utf-8"))
    assert manifest["execution_status"] == "unexecuted_pending_approval"
    assert manifest["paid_api_calls_executed"] is False

    sim = json.loads((P1_DIR / "generation_framework" / "dryrun_simulated_summary.json").read_text(encoding="utf-8"))
    for g in sim["groups"].values():
        assert g["execution_status"] == "simulated_dry_run"
        assert g["latency_median_ms"] is None
        assert g["total_cost_usd"] is None
