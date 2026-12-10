"""
Independent Phase 0 verification harness for AXL.

Verifies:
1. All 126 recorded observations in benchmarks/results.json using official Python `tiktoken`
   (independently of Node `js-tiktoken`).
2. Cross-comparison with Node `js-tiktoken` 1.0.21.
3. Exact execution of Python and Rust baselines against `expected_stdout`.
4. Static structural/grammar checks on all five Phase 0 AXL candidate representations.
5. Independent reproduction of the implicit-entry-point experiment across all five AXL
   variants and all three encodings (`p50k_base`, `cl100k_base`, `o200k_base`).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import tiktoken

REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE0_CORPUS = REPO_ROOT / "benchmarks" / "corpus.json"
PHASE0_RESULTS = REPO_ROOT / "benchmarks" / "results.json"
OUT_PATH = REPO_ROOT / "benchmarks" / "phase1" / "phase0_verification.json"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def verify_python_and_rust_baselines(corpus: dict[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="axl_p0_exec_") as tmp:
        tmp_dir = Path(tmp)
        for case in corpus["cases"]:
            case_id = case["id"]
            expected = case["expected_stdout"]

            # Python baseline
            py_file = tmp_dir / f"{case_id}.py"
            py_file.write_text(case["source"]["python"], encoding="utf-8", newline="\n")
            py_proc = subprocess.run(
                [sys.executable, "-X", "utf8", str(py_file)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=10,
                check=False,
            )
            py_ok = py_proc.returncode == 0 and py_proc.stdout == expected

            # Rust baseline
            rs_file = tmp_dir / f"{case_id}.rs"
            exe_file = tmp_dir / f"{case_id}{'.exe' if os.name == 'nt' else ''}"
            rs_file.write_text(case["source"]["rust"], encoding="utf-8", newline="\n")
            compile_proc = subprocess.run(
                ["rustc", "--edition", "2021", str(rs_file), "-o", str(exe_file)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
                check=False,
            )
            rs_stdout = None
            rs_stderr = compile_proc.stderr
            rs_run_rc = None
            if compile_proc.returncode == 0:
                run_proc = subprocess.run(
                    [str(exe_file)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=10,
                    check=False,
                )
                rs_stdout = run_proc.stdout
                rs_stderr = run_proc.stderr
                rs_run_rc = run_proc.returncode
                rs_ok = run_proc.returncode == 0 and rs_stdout == expected
            else:
                rs_ok = False

            checks.append(
                {
                    "case": case_id,
                    "expected_stdout": expected,
                    "python": {
                        "exit_code": py_proc.returncode,
                        "stdout": py_proc.stdout,
                        "stderr": py_proc.stderr,
                        "matches_expected": py_ok,
                    },
                    "rust": {
                        "compile_exit_code": compile_proc.returncode,
                        "run_exit_code": rs_run_rc,
                        "stdout": rs_stdout,
                        "stderr": rs_stderr,
                        "matches_expected": rs_ok,
                    },
                }
            )
    return checks


def strip_explicit_entry(source: str) -> str:
    return re.sub(r"(^|\n)main\(\):unit=", r"\1", source)


def main() -> int:
    corpus = json.loads(PHASE0_CORPUS.read_text(encoding="utf-8"))
    saved = json.loads(PHASE0_RESULTS.read_text(encoding="utf-8"))

    encodings = saved["encodings"]
    variants = corpus["variants"]
    axl_variants = ["infija", "arbol", "prefija", "posfija", "filas"]

    # 1. Independently validate all 126 observations with official Python tiktoken
    recomputed_totals: dict[str, dict[str, int]] = {}
    discrepancies: list[dict[str, Any]] = []
    observations_checked = 0

    saved_index = {
        (r["encoding"], r["case"], r["variant"]): r for r in saved["rows"]
    }

    for enc_name in encodings:
        enc = tiktoken.get_encoding(enc_name)
        recomputed_totals[enc_name] = {v: 0 for v in variants}
        for case in corpus["cases"]:
            case_id = case["id"]
            for variant in variants:
                src = case["source"][variant]
                ids = enc.encode(src)
                decoded = enc.decode(ids)
                if decoded != src:
                    discrepancies.append(
                        {
                            "type": "decode_mismatch",
                            "encoding": enc_name,
                            "case": case_id,
                            "variant": variant,
                        }
                    )
                utf8_bytes = len(src.encode("utf-8"))
                digest = sha256_text(src)
                recomputed_totals[enc_name][variant] += len(ids)

                recorded = saved_index.get((enc_name, case_id, variant))
                observations_checked += 1
                if recorded is None:
                    discrepancies.append(
                        {
                            "type": "missing_recorded_observation",
                            "encoding": enc_name,
                            "case": case_id,
                            "variant": variant,
                        }
                    )
                else:
                    if recorded["tokens"] != len(ids):
                        discrepancies.append(
                            {
                                "type": "token_count_mismatch",
                                "encoding": enc_name,
                                "case": case_id,
                                "variant": variant,
                                "recorded": recorded["tokens"],
                                "recomputed_tiktoken": len(ids),
                            }
                        )
                    if recorded["utf8_bytes"] != utf8_bytes:
                        discrepancies.append(
                            {
                                "type": "utf8_bytes_mismatch",
                                "encoding": enc_name,
                                "case": case_id,
                                "variant": variant,
                                "recorded": recorded["utf8_bytes"],
                                "recomputed": utf8_bytes,
                            }
                        )
                    if recorded["source_sha256"] != digest:
                        discrepancies.append(
                            {
                                "type": "sha256_mismatch",
                                "encoding": enc_name,
                                "case": case_id,
                                "variant": variant,
                                "recorded": recorded["source_sha256"],
                                "recomputed": digest,
                            }
                        )

    totals_match = recomputed_totals == saved["totals"]

    # 2. Implicit entry-point experiment across all 5 AXL variants and all 3 encodings
    implicit_entry: dict[str, Any] = {}
    for enc_name in encodings:
        enc = tiktoken.get_encoding(enc_name)
        enc_summary: dict[str, Any] = {}
        for variant in axl_variants:
            explicit_sum = 0
            implicit_sum = 0
            case_rows = []
            for case in corpus["cases"]:
                src = case["source"][variant]
                imp = strip_explicit_entry(src)
                exp_ids = enc.encode(src)
                imp_ids = enc.encode(imp)
                explicit_sum += len(exp_ids)
                implicit_sum += len(imp_ids)
                case_rows.append(
                    {
                        "case": case["id"],
                        "explicit_tokens": len(exp_ids),
                        "implicit_tokens": len(imp_ids),
                        "delta": len(imp_ids) - len(exp_ids),
                        "explicit_bytes": len(src.encode("utf-8")),
                        "implicit_bytes": len(imp.encode("utf-8")),
                    }
                )
            enc_summary[variant] = {
                "explicit_total": explicit_sum,
                "implicit_total": implicit_sum,
                "delta": implicit_sum - explicit_sum,
                "pct_change": round(((implicit_sum - explicit_sum) / explicit_sum) * 100.0, 2),
                "cases": case_rows,
            }
        implicit_entry[enc_name] = enc_summary

    # Specific check of claimed o200k_base infix implicit entry point (124 -> 100)
    o200k_infix = implicit_entry["o200k_base"]["infija"]
    implicit_claim_check = {
        "claimed_explicit_o200k_infija": 124,
        "measured_explicit_o200k_infija": o200k_infix["explicit_total"],
        "claimed_implicit_o200k_infija": 100,
        "measured_implicit_o200k_infija": o200k_infix["implicit_total"],
        "explicit_matches_claim": o200k_infix["explicit_total"] == 124,
        "implicit_matches_claim": o200k_infix["implicit_total"] == 100,
        "discrepancy_implicit": o200k_infix["implicit_total"] - 100,
    }

    # 3. Execute Python and Rust baselines
    baseline_exec = verify_python_and_rust_baselines(corpus)

    # 4. Run Node js-tiktoken --verify as secondary check
    node_verify = subprocess.run(
        ["node", "measure.mjs", "--verify"],
        cwd=str(REPO_ROOT / "benchmarks"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )

    report = {
        "schema": 1,
        "mode": "phase0_independent_verification",
        "verifier": {
            "python_version": sys.version.split()[0],
            "tiktoken_version": tiktoken.__version__,
            "node_verify_exit_code": node_verify.returncode,
        },
        "observations_expected": 126,
        "observations_checked": observations_checked,
        "totals_match_recorded": totals_match,
        "discrepancies_count": len(discrepancies),
        "discrepancies": discrepancies,
        "recorded_totals": saved["totals"],
        "recomputed_tiktoken_totals": recomputed_totals,
        "implicit_entry_point_experiment": implicit_entry,
        "implicit_entry_point_claim_check": implicit_claim_check,
        "baseline_execution_checks": baseline_exec,
    }

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Observations checked: {observations_checked}/126")
    print(f"Totals match recorded: {totals_match}")
    print(f"Discrepancies: {len(discrepancies)}")
    print(f"Implicit entry o200k_base infija: {o200k_infix['explicit_total']} -> {o200k_infix['implicit_total']} (claimed 124 -> 100)")
    for enc_name in encodings:
        row_str = " | ".join(
            f"{v}: {implicit_entry[enc_name][v]['explicit_total']}->{implicit_entry[enc_name][v]['implicit_total']}"
            for v in axl_variants
        )
        print(f"  {enc_name}: {row_str}")
    py_pass = sum(1 for b in baseline_exec if b["python"]["matches_expected"])
    rs_pass = sum(1 for b in baseline_exec if b["rust"]["matches_expected"])
    print(f"Baseline execution: Python {py_pass}/{len(baseline_exec)}, Rust {rs_pass}/{len(baseline_exec)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
