"""
Multi-Surface Production AXL CLI Verification Runner (Phase 2C, wire schema 1).

Discovers ALL supported surfaces advertised by `axl --version` (e.g. `infija@1`,
`exp04@1`, `exp05@1`, `exp07@1`, `arbol@1`), verifies all 43 `executable_v0_1` tasks
(214 public regression vectors) on EVERY discovered surface, compares canonical IR
across all discovered surfaces via `axl ir --surface ...`, keeps the 11 exploratory
tasks explicitly unmeasured (`null`), and executes negative contract probes.

Writes machine-readable results to `--out` (default `benchmarks/phase2c/axl_5surface_cli_verification.json`).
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
P2C_DIR = REPO_ROOT / "benchmarks" / "phase2c"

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
    parser = argparse.ArgumentParser(description="Verify all 43 tasks & 214 vectors across all discovered AXL CLI surfaces.")
    parser.add_argument("--axl-bin", default=os.environ.get("AXL_BIN", ""), help="Path to compiled `axl` executable")
    parser.add_argument("--source-commit", default="unknown", help="Git commit SHA from which AXL_BIN was built")
    parser.add_argument(
        "--out",
        default=str(P2C_DIR / "axl_5surface_cli_verification.json"),
        help="Output JSON path for machine-readable results",
    )
    args = parser.parse_args()

    axl_bin = args.axl_bin
    if not axl_bin or not Path(axl_bin).is_file():
        raise SystemExit(f"AXL_BIN not found: {axl_bin!r}. Build `axl` and pass --axl-bin or set AXL_BIN.")

    os.environ["AXL_BIN"] = str(Path(axl_bin).resolve())
    cfg = SandboxConfig(wall_timeout_s=5.0, cpu_timeout_s=5.0, max_processes=4)
    caps = get_sandbox_capabilities()

    axl_caps = discover_axl_capabilities(os.environ["AXL_BIN"], sandbox_cfg=cfg)
    if not axl_caps["available"]:
        raise SystemExit(f"axl --version discovery failed: {axl_caps}")

    with tempfile.TemporaryDirectory(prefix="axl_cli_probe_") as td:
        help_res = run_isolated_command([os.environ["AXL_BIN"], "--help"], cwd=Path(td), cfg=cfg)

    surface_matrix: dict[str, Any] = {}
    active_variants: list[tuple[str, str]] = []
    for var in TARGET_CORPUS_VARIANTS:
        pin = _resolve_surface_pin(var, axl_caps["surfaces"])
        surface_matrix[var] = {"pinned_surface": pin, "supported": pin is not None}
        if pin is not None:
            active_variants.append((var, pin))

    corpus = json.loads((P1_DIR / "corpus_phase1.json").read_text(encoding="utf-8"))
    executable_tasks = [t for t in corpus["tasks"] if t["status"] == "executable_v0_1"]
    exploratory_tasks = [t for t in corpus["tasks"] if t["status"] != "executable_v0_1"]

    t0 = time.perf_counter()
    per_surface_summary: dict[str, Any] = {}
    canonical_ir_by_task: dict[str, dict[str, str]] = {t["id"]: {} for t in executable_tasks}
    all_failures: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="axl_ir_cmp_") as ir_td:
        ir_td_p = Path(ir_td)
        for var, pin in active_variants:
            passed_tasks = 0
            passed_vectors = 0
            total_vectors = 0
            total_fuel = 0
            surf_failures: list[dict[str, Any]] = []

            for task in executable_tasks:
                n_tot = len(task["public_vectors"]) + len(task["hidden_vectors"])
                total_vectors += n_tot
                src_text = task["source"][var]
                res = verify_axl(src_text, var, task, sandbox_cfg=cfg)
                ok = res.outcome_category == "passed" and res.public_tests_passed is True and res.hidden_tests_passed is True
                if ok:
                    passed_tasks += 1
                    passed_vectors += n_tot
                else:
                    fail = {
                        "surface": pin,
                        "task_id": task["id"],
                        "outcome_category": res.outcome_category,
                        "diagnostic_phase": res.diagnostic_phase,
                        "diagnostic_code": res.diagnostic_code,
                        "public_feedback": res.public_feedback,
                    }
                    surf_failures.append(fail)
                    all_failures.append(fail)
                if res.fuel_used_total is not None:
                    total_fuel += res.fuel_used_total

                # Capture canonical IR for cross-surface bit-exact equivalence check
                f_ir = ir_td_p / f"{task['id']}_{var}.axl"
                f_ir.write_text(src_text, encoding="utf-8", newline="\n")
                ir_res = run_isolated_command([os.environ["AXL_BIN"], "ir", "--surface", pin, str(f_ir)], cwd=ir_td_p, cfg=cfg)
                if ir_res.exit_code == 0:
                    canonical_ir_by_task[task["id"]][pin] = ir_res.stdout.strip()

            per_surface_summary[pin] = {
                "variant_key": var,
                "executable_v0_1_tasks_total": len(executable_tasks),
                "executable_v0_1_tasks_passed": passed_tasks,
                "public_regression_vectors_total": total_vectors,
                "public_regression_vectors_passed": passed_vectors,
                "total_fuel_used": total_fuel,
                "failures_count": len(surf_failures),
            }

    # Check cross-surface canonical IR identity across all discovered surfaces
    ir_equiv_matched = 0
    ir_mismatches: list[str] = []
    for tid, ir_map in canonical_ir_by_task.items():
        if len(ir_map) == len(active_variants) and len(set(ir_map.values())) == 1:
            ir_equiv_matched += 1
        else:
            ir_mismatches.append(tid)

    # Negative & contract separation probes (using genuinely unsupported surface `filas` & real CLI errors)
    task_fact = next(t for t in executable_tasks if t["id"] == "rec_factorial")
    probe_incorrect = verify_axl("fact(n:int):int=720\nmain():unit=print(fact(6))", "infija", task_fact, sandbox_cfg=cfg)
    probe_parse_err = verify_axl("fact(n:int):int=\nmain():unit=print(fact(6))", "infija", task_fact, sandbox_cfg=cfg)
    probe_type_err = verify_axl('fact(n:int):int="bad"\nmain():unit=print(fact(6))', "infija", task_fact, sandbox_cfg=cfg)
    probe_unsup = verify_axl(task_fact["source"]["filas"], "filas", task_fact, sandbox_cfg=cfg)
    probe_implicit_entry = verify_axl(task_fact["source"]["exp01_implicit_entry"], "infija@1", task_fact, sandbox_cfg=cfg)

    with tempfile.TemporaryDirectory(prefix="axl_cli_e4_") as td:
        p = Path(td) / "cand.axl"
        p.write_text(task_fact["source"]["infija"], encoding="utf-8", newline="\n")
        e4_res = run_isolated_command(
            [os.environ["AXL_BIN"], "invoke", "--surface", "infija@1", "--function", "no_such_fn", "--args-json", "[]", str(p)],
            cwd=Path(td),
            cfg=cfg,
        )

    # Exploratory tasks remain explicitly unmeasured (null), NEVER fabricated
    exploratory_records = [
        {
            "task_id": t["id"],
            "status": t["status"],
            "functional_tests_passed": None,
            "reason": "exploratory_future_semantics_not_in_v0_1_core",
        }
        for t in exploratory_tasks
    ]

    negative_probes = {
        "help_rejected_exit_4": {
            "exit_code": help_res.exit_code,
            "passed": help_res.exit_code == 4 and "C_USAGE" in help_res.stderr,
        },
        "incorrect_program": {
            "outcome_category": probe_incorrect.outcome_category,
            "passed": probe_incorrect.outcome_category == "incorrect_program" and probe_incorrect.hidden_tests_passed is False,
        },
        "parse_error_exit_2": {
            "outcome_category": probe_parse_err.outcome_category,
            "diagnostic_code": probe_parse_err.diagnostic_code,
            "passed": probe_parse_err.outcome_category == "syntax_or_semantic_error" and probe_parse_err.syntax_valid is False,
        },
        "type_error_exit_2": {
            "outcome_category": probe_type_err.outcome_category,
            "diagnostic_code": probe_type_err.diagnostic_code,
            "passed": probe_type_err.outcome_category == "syntax_or_semantic_error" and probe_type_err.diagnostic_phase == "type",
        },
        "implicit_entry_on_infija1": {
            "outcome_category": probe_implicit_entry.outcome_category,
            "passed": probe_implicit_entry.outcome_category == "passed" and probe_implicit_entry.hidden_tests_passed is True,
        },
        "unsupported_surface_filas": {
            "outcome_category": probe_unsup.outcome_category,
            "passed": probe_unsup.outcome_category == "unsupported_surface" and probe_unsup.hidden_tests_passed is None,
        },
        "host_or_cli_error_exit_4": {
            "exit_code": e4_res.exit_code,
            "passed": e4_res.exit_code == 4,
        },
    }
    all_neg_ok = all(v["passed"] for v in negative_probes.values())
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    inf_s = per_surface_summary.get("infija@1", {})
    report = {
        "schema_version": "axl-multi-surface-cli-verification-2.0",
        "execution_status": "verified_reference_cli_execution",
        "paid_api_calls_executed": False,
        "surface_pinned": "infija@1",
        "wire_schema": 1,
        "axl_version": {
            "raw": axl_caps["raw_version"],
            "package_version": axl_caps["package_version"],
            "surfaces": axl_caps["surfaces"],
            "core_version": axl_caps["core_version"],
            "supports_invoke": axl_caps["supports_invoke"],
        },
        "discovered_surface_matrix": surface_matrix,
        "axl_source_commit": args.source_commit,
        "host_platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python_version": platform.python_version(),
        },
        "sandbox_capabilities": caps,
        "summary": {
            "surfaces_verified_count": len(active_variants),
            "surfaces_verified": [pin for _, pin in active_variants],
            "executable_v0_1_tasks_total": len(executable_tasks),
            "executable_v0_1_tasks_passed": inf_s.get("executable_v0_1_tasks_passed", 0),
            "public_regression_vectors_total": inf_s.get("public_regression_vectors_total", 0),
            "public_regression_vectors_passed": inf_s.get("public_regression_vectors_passed", 0),
            "total_cross_surface_invocations": sum(s["public_regression_vectors_total"] for s in per_surface_summary.values()),
            "total_cross_surface_invocations_passed": sum(s["public_regression_vectors_passed"] for s in per_surface_summary.values()),
            "canonical_ir_identical_tasks": ir_equiv_matched,
            "canonical_ir_mismatches": ir_mismatches,
            "exploratory_future_tasks_unmeasured": len(exploratory_tasks),
            "total_elapsed_ms": elapsed_ms,
            "all_negative_contract_probes_passed": all_neg_ok,
        },
        "per_surface_summary": per_surface_summary,
        "failures": all_failures,
        "negative_contract_probes": negative_probes,
        "exploratory_unmeasured_tasks": exploratory_records,
    }

    if args.out and args.out != "-":
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    print(
        f"AXL_CLI_MULTI_SURFACE: version={axl_caps['raw_version']!r} "
        f"surfaces={len(active_variants)} "
        f"ir_equiv={ir_equiv_matched}/{len(executable_tasks)} "
        f"invocations={report['summary']['total_cross_surface_invocations_passed']}/{report['summary']['total_cross_surface_invocations']} "
        f"neg_probes={all_neg_ok} elapsed={elapsed_ms}ms"
    )
    if all_failures or ir_mismatches or not all_neg_ok:
        print("FAILURES:", json.dumps(all_failures[:10], indent=2))
        print("IR_MISMATCHES:", ir_mismatches)
        print("NEG_PROBES:", json.dumps(negative_probes, indent=2))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
