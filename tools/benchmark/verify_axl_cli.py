"""
Real Codex AXL CLI Verification Runner (`infija@1`, wire schema 1).

Executes all 214 supported public regression vectors (43 `executable_v0_1` tasks)
through the real compiled `axl` executable (`AXL_BIN`) using the hardened isolated
sandbox and Codex's authoritative `docs/benchmark-invocation.md` contract.

Also executes negative contract verification probes proving strict distinction between:
  - passed
  - incorrect_program
  - syntax_or_semantic_error (parse vs type)
  - unsupported_surface
  - infrastructure_error (exit 4)

Writes machine-readable results to `benchmarks/phase1/axl_cli_verification.json`.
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

if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

from generation_framework.sandbox import SandboxConfig, get_sandbox_capabilities, run_isolated_command
from generation_framework.verifiers import _resolve_surface_pin, discover_axl_capabilities, verify_axl

TARGET_CORPUS_VARIANTS = (
    "infija",
    "exp04_type_inferred",
    "exp05_tokenizer_aware_ops",
    "exp07_fixed_arity_prefix",
    "arbol",
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify all 214 supported AXL vectors via real `axl invoke`.")
    parser.add_argument("--axl-bin", default=os.environ.get("AXL_BIN", ""), help="Path to compiled `axl` executable")
    parser.add_argument("--source-commit", default="unknown", help="Git commit SHA from which AXL_BIN was built")
    parser.add_argument(
        "--out",
        default=str(P1_DIR / "axl_cli_verification.json"),
        help="Output JSON path for machine-readable results",
    )
    args = parser.parse_args()

    axl_bin = args.axl_bin
    if not axl_bin or not Path(axl_bin).is_file():
        raise SystemExit(f"AXL_BIN not found: {axl_bin!r}. Build Codex `axl` and pass --axl-bin or set AXL_BIN.")

    os.environ["AXL_BIN"] = str(Path(axl_bin).resolve())
    cfg = SandboxConfig(wall_timeout_s=5.0, cpu_timeout_s=5.0, max_processes=4)
    caps = get_sandbox_capabilities()

    axl_caps = discover_axl_capabilities(os.environ["AXL_BIN"], sandbox_cfg=cfg)
    if not axl_caps["available"]:
        raise SystemExit(f"axl --version discovery failed: {axl_caps}")
    v_info = {
        "raw": axl_caps["raw_version"],
        "package_version": axl_caps["package_version"],
        "surfaces": axl_caps["surfaces"],
        "core_version": axl_caps["core_version"],
        "supports_invoke": axl_caps["supports_invoke"],
    }
    with tempfile.TemporaryDirectory(prefix="axl_cli_probe_") as td:
        # Also verify `--help` returns exit 4 C_USAGE (confirming version-based detection is required)
        help_res = run_isolated_command([os.environ["AXL_BIN"], "--help"], cwd=Path(td), cfg=cfg)

    surface_matrix: dict[str, Any] = {}
    for var in TARGET_CORPUS_VARIANTS:
        pin = _resolve_surface_pin(var, axl_caps["surfaces"])
        surface_matrix[var] = {"pinned_surface": pin, "supported": pin is not None}

    corpus = json.loads((P1_DIR / "corpus_phase1.json").read_text(encoding="utf-8"))
    executable_tasks = [t for t in corpus["tasks"] if t["status"] == "executable_v0_1"]
    exploratory_tasks = [t for t in corpus["tasks"] if t["status"] != "executable_v0_1"]

    t0 = time.perf_counter()
    task_rows: list[dict[str, Any]] = []
    total_vectors = 0
    passed_vectors = 0
    passed_tasks = 0
    total_fuel = 0
    failures: list[dict[str, Any]] = []

    for task in executable_tasks:
        n_pub = len(task["public_vectors"])
        n_hid = len(task["hidden_vectors"])
        n_tot = n_pub + n_hid
        total_vectors += n_tot

        res = verify_axl(task["source"]["infija"], "infija", task, sandbox_cfg=cfg)
        ok = res.outcome_category == "passed" and res.public_tests_passed is True and res.hidden_tests_passed is True
        if ok:
            passed_tasks += 1
            passed_vectors += n_tot
        else:
            failures.append(
                {
                    "task_id": task["id"],
                    "outcome_category": res.outcome_category,
                    "diagnostic_phase": res.diagnostic_phase,
                    "diagnostic_code": res.diagnostic_code,
                    "public_feedback": res.public_feedback,
                }
            )
        if res.fuel_used_total is not None:
            total_fuel += res.fuel_used_total

        task_rows.append(
            {
                "task_id": task["id"],
                "category": task["category"],
                "entry_fn": task["entry_fn"],
                "return_type": task["return_type"],
                "public_vector_count": n_pub,
                "eval_vector_count": n_hid,
                "total_vector_count": n_tot,
                "syntax_valid": res.syntax_valid,
                "semantic_valid": res.semantic_valid,
                "public_tests_passed": res.public_tests_passed,
                "hidden_tests_passed": res.hidden_tests_passed,
                "outcome_category": res.outcome_category,
                "diagnostic_phase": res.diagnostic_phase,
                "diagnostic_code": res.diagnostic_code,
                "fuel_used_total": res.fuel_used_total,
                "validation_ms": res.validation_ms,
            }
        )

    # Negative & contract separation probes against the REAL `axl` executable
    task_fact = next(t for t in executable_tasks if t["id"] == "rec_factorial")
    probe_incorrect = verify_axl("fact(n:int):int=720\nmain():unit=print(fact(6))", "infija", task_fact, sandbox_cfg=cfg)
    probe_parse_err = verify_axl("fact(n:int):int=\nmain():unit=print(fact(6))", "infija", task_fact, sandbox_cfg=cfg)
    probe_type_err = verify_axl('fact(n:int):int="bad"\nmain():unit=print(fact(6))', "infija", task_fact, sandbox_cfg=cfg)
    probe_unsup = verify_axl(task_fact["source"]["exp05_tokenizer_aware_ops"], "exp05_tokenizer_aware_ops", task_fact, sandbox_cfg=cfg)
    probe_implicit_entry = verify_axl(task_fact["source"]["exp01_implicit_entry"], "infija@1", task_fact, sandbox_cfg=cfg)
    # Infrastructure / exit 4 probe: invoke non-existent function directly via real CLI
    with tempfile.TemporaryDirectory(prefix="axl_cli_e4_") as td:
        p = Path(td) / "cand.axl"
        p.write_text(task_fact["source"]["infija"], encoding="utf-8", newline="\n")
        e4_res = run_isolated_command(
            [os.environ["AXL_BIN"], "invoke", "--surface", "infija@1", "--function", "no_such_fn", "--args-json", "[]", str(p)],
            cwd=Path(td),
            cfg=cfg,
        )
    # Also verify an exploratory task with unsupported surface
    exp_task = exploratory_tasks[0]
    probe_exp_surface = verify_axl(exp_task["source"]["exp05_tokenizer_aware_ops"], "exp05_tokenizer_aware_ops", exp_task, sandbox_cfg=cfg)

    negative_probes = {
        "help_rejected_exit_4": {
            "exit_code": help_res.exit_code,
            "stderr": help_res.stderr.strip(),
            "passed": help_res.exit_code == 4 and "C_USAGE" in help_res.stderr,
        },
        "incorrect_program": {
            "outcome_category": probe_incorrect.outcome_category,
            "public_tests_passed": probe_incorrect.public_tests_passed,
            "hidden_tests_passed": probe_incorrect.hidden_tests_passed,
            "passed": (
                probe_incorrect.outcome_category == "incorrect_program"
                and probe_incorrect.public_tests_passed is True
                and probe_incorrect.hidden_tests_passed is False
            ),
        },
        "parse_error_exit_2": {
            "outcome_category": probe_parse_err.outcome_category,
            "syntax_valid": probe_parse_err.syntax_valid,
            "semantic_valid": probe_parse_err.semantic_valid,
            "diagnostic_phase": probe_parse_err.diagnostic_phase,
            "diagnostic_code": probe_parse_err.diagnostic_code,
            "passed": (
                probe_parse_err.outcome_category == "syntax_or_semantic_error"
                and probe_parse_err.syntax_valid is False
                and probe_parse_err.semantic_valid is False
            ),
        },
        "type_error_exit_2": {
            "outcome_category": probe_type_err.outcome_category,
            "syntax_valid": probe_type_err.syntax_valid,
            "semantic_valid": probe_type_err.semantic_valid,
            "diagnostic_phase": probe_type_err.diagnostic_phase,
            "diagnostic_code": probe_type_err.diagnostic_code,
            "passed": (
                probe_type_err.outcome_category == "syntax_or_semantic_error"
                and probe_type_err.syntax_valid is True
                and probe_type_err.semantic_valid is False
                and probe_type_err.diagnostic_phase == "type"
            ),
        },
        "implicit_entry_on_infija1": {
            "outcome_category": probe_implicit_entry.outcome_category,
            "public_tests_passed": probe_implicit_entry.public_tests_passed,
            "hidden_tests_passed": probe_implicit_entry.hidden_tests_passed,
            "passed": probe_implicit_entry.outcome_category == "passed" and probe_implicit_entry.hidden_tests_passed is True,
        },
        "unsupported_surface": {
            "variant": "exp05_tokenizer_aware_ops",
            "outcome_category": probe_unsup.outcome_category,
            "syntax_valid": probe_unsup.syntax_valid,
            "public_tests_passed": probe_unsup.public_tests_passed,
            "hidden_tests_passed": probe_unsup.hidden_tests_passed,
            "diagnostic_code": probe_unsup.diagnostic_code,
            "passed": (
                probe_unsup.outcome_category == "unsupported_surface"
                and probe_unsup.syntax_valid is None
                and probe_unsup.public_tests_passed is None
                and probe_unsup.hidden_tests_passed is None
            ),
        },
        "exploratory_unsupported_surface": {
            "task_id": exp_task["id"],
            "outcome_category": probe_exp_surface.outcome_category,
            "passed": probe_exp_surface.outcome_category == "unsupported_surface" and probe_exp_surface.hidden_tests_passed is None,
        },
        "host_or_cli_error_exit_4": {
            "exit_code": e4_res.exit_code,
            "stderr": e4_res.stderr.strip(),
            "passed": e4_res.exit_code == 4,
        },
    }

    all_neg_passed = all(v["passed"] for v in negative_probes.values())
    elapsed_total_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    report = {
        "schema_version": "axl-cli-verification-1.0",
        "execution_status": "verified_reference_cli_execution",
        "paid_api_calls_executed": False,
        "surface_pinned": "infija@1",
        "discovered_surface_matrix": surface_matrix,
        "wire_schema": 1,
        "axl_version": v_info,
        "axl_source_commit": args.source_commit,
        "host_platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python_version": platform.python_version(),
        },
        "sandbox_capabilities": caps,
        "summary": {
            "executable_v0_1_tasks_total": len(executable_tasks),
            "executable_v0_1_tasks_passed": passed_tasks,
            "exploratory_future_tasks_skipped_unsupported": len(exploratory_tasks),
            "public_regression_vectors_total": total_vectors,
            "public_regression_vectors_passed": passed_vectors,
            "total_fuel_used": total_fuel,
            "total_elapsed_ms": elapsed_total_ms,
            "all_negative_contract_probes_passed": all_neg_passed,
        },
        "failures": failures,
        "negative_contract_probes": negative_probes,
        "per_task_results": task_rows,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    print(
        f"AXL_CLI_VERIFY: version={v_info['raw']!r} "
        f"tasks={passed_tasks}/{len(executable_tasks)} "
        f"vectors={passed_vectors}/{total_vectors} "
        f"fuel={total_fuel} neg_probes={all_neg_passed} "
        f"elapsed={elapsed_total_ms}ms"
    )
    if failures or not all_neg_passed:
        print("FAILURES:", json.dumps(failures, indent=2))
        print("NEG_PROBES:", json.dumps(negative_probes, indent=2))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
