"""
Metrics aggregation & paired task-level bootstrap 95% confidence intervals (10,000 resamples).

Phase 1B scientific validity & safety guarantees:
1. Strictly forbids mixing `simulated_dry_run`, `unexecuted_pending_approval`, and `live_measured`
   records in the same aggregation call (`ValueError`).
2. Preserves `None` (`null`) for any unmeasured verification/execution metric (e.g., AXL functional
   tests before `axl run` exists), never coercing `None` to `False` or `0.0`.
3. Separates output code tokens, input tokens (uncached vs cached), reasoning tokens, retry tokens,
   and total tokens per solved task-replica.
"""

from __future__ import annotations

import math
import random
import statistics
from typing import Any


def _percentile(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    idx = (len(s) - 1) * (p / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(s[lo], 2)
    return round(s[lo] + (s[hi] - s[lo]) * (idx - lo), 2)


def paired_task_bootstrap_ratio_ci(
    task_costs_a: dict[str, float],
    task_costs_b: dict[str, float],
    *,
    resamples: int = 10_000,
    seed: int = 20260101,
) -> dict[str, float | None]:
    """Paired task-level bootstrap 95% CI for ratio sum(A) / sum(B) per docs/plan.md Section 7."""
    common_tasks = sorted(set(task_costs_a.keys()) & set(task_costs_b.keys()))
    if not common_tasks:
        return {"point_ratio": None, "ci95_low": None, "ci95_high": None, "n_tasks": 0}
    sum_a = sum(task_costs_a[t] for t in common_tasks)
    sum_b = sum(task_costs_b[t] for t in common_tasks)
    if sum_b == 0:
        return {"point_ratio": None, "ci95_low": None, "ci95_high": None, "n_tasks": len(common_tasks)}

    rng = random.Random(seed)
    n = len(common_tasks)
    ratios: list[float] = []
    pairs = [(task_costs_a[t], task_costs_b[t]) for t in common_tasks]
    for _ in range(resamples):
        sa = 0.0
        sb = 0.0
        for _i in range(n):
            a, b = pairs[rng.randrange(n)]
            sa += a
            sb += b
        if sb > 0:
            ratios.append(sa / sb)
    ratios.sort()
    return {
        "point_ratio": round(sum_a / sum_b, 4),
        "ci95_low": round(ratios[int(0.025 * len(ratios))], 4) if ratios else None,
        "ci95_high": round(ratios[int(0.975 * len(ratios))], 4) if ratios else None,
        "n_tasks": n,
        "resamples": resamples,
        "seed": seed,
    }


def wilson_proportion_ci(successes: int, total: int, *, z: float = 1.959963984540054) -> dict[str, float | int | None]:
    """Wilson score 95% confidence interval for a binomial proportion (exact small-sample behavior)."""
    if total <= 0:
        return {"rate": None, "ci95_low": None, "ci95_high": None, "successes": 0, "total": 0}
    p = successes / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)) / denom
    return {
        "rate": round(p, 4),
        "ci95_low": round(max(0.0, center - margin), 4),
        "ci95_high": round(min(1.0, center + margin), 4),
        "successes": successes,
        "total": total,
    }


def paired_task_bootstrap_diff_ci(
    task_vals_a: dict[str, float],
    task_vals_b: dict[str, float],
    *,
    resamples: int = 10_000,
    seed: int = 20260101,
) -> dict[str, float | int | None]:
    """Paired task-level bootstrap 95% CI for mean difference mean(A) - mean(B)."""
    common_tasks = sorted(set(task_vals_a.keys()) & set(task_vals_b.keys()))
    if not common_tasks:
        return {"point_diff": None, "ci95_low": None, "ci95_high": None, "n_tasks": 0}
    n = len(common_tasks)
    diffs_raw = [task_vals_a[t] - task_vals_b[t] for t in common_tasks]
    point = sum(diffs_raw) / n
    rng = random.Random(seed)
    boot: list[float] = []
    for _ in range(resamples):
        acc = 0.0
        for _i in range(n):
            acc += diffs_raw[rng.randrange(n)]
        boot.append(acc / n)
    boot.sort()
    return {
        "point_diff": round(point, 4),
        "ci95_low": round(boot[int(0.025 * len(boot))], 4),
        "ci95_high": round(boot[int(0.975 * len(boot))], 4),
        "n_tasks": n,
        "resamples": resamples,
        "seed": seed,
    }


def _rate_or_none(measured: int, successes: int) -> float | None:
    if measured == 0:
        return None
    return round(successes / measured, 4)


def aggregate_attempts(records: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Aggregate JSONL attempt records grouped by (execution_status, model, context_mode, variant).
    Raises ValueError if records contain mixed `execution_status` values.
    """
    statuses = {r["execution_status"] for r in records}
    if len(statuses) > 1:
        raise ValueError(
            f"Refusing to aggregate mixed execution_status values {sorted(statuses)}. "
            "Keep simulated, unexecuted, and live-measured datasets strictly separated."
        )
    overall_status = next(iter(statuses)) if statuses else "empty"

    groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for rec in records:
        key = (rec["execution_status"], rec["model"], rec["context_mode"], rec["variant"])
        groups.setdefault(key, []).append(rec)

    summary_rows: dict[str, Any] = {}
    per_variant_task_tokens: dict[tuple[str, str, str], dict[str, dict[str, float]]] = {}

    for (exec_status, model, ctx_mode, variant), rows in sorted(groups.items()):
        episodes: dict[tuple[str, int], list[dict[str, Any]]] = {}
        for r in rows:
            episodes.setdefault((r["task_id"], r["replica"]), []).append(r)

        n_episodes = len(episodes)
        syntax_measured = 0
        syntax_ok = 0
        semantic_measured = 0
        semantic_ok = 0
        first_func_measured = 0
        first_func_ok = 0
        any_func_measured = 0
        any_func_ok = 0
        total_retries = 0

        # Separated token buckets (P1 #9 & Phase 2B null-discipline Task 8)
        total_in = 0
        total_cached = 0
        total_out = 0
        attempt1_out = 0
        retry_in = 0
        retry_out = 0
        total_reasoning = 0
        have_tokens = True
        have_cached = True
        have_reasoning = True

        total_cost = 0.0
        have_cost = True
        total_gen_ms = 0.0
        total_val_ms = 0.0
        have_e2e_ms = True
        episode_latencies: list[float] = []
        episode_ttfts: list[float] = []
        episode_val_ms: list[float] = []
        episode_e2e_ms: list[float] = []
        task_tokens: dict[str, float] = {}
        task_solved_rates: dict[str, list[float]] = {}
        task_latencies: dict[str, list[float]] = {}
        unique_task_ids: set[str] = set()
        infra_error_count = 0
        model_error_count = 0
        failure_breakdown: dict[str, int] = {}

        for (task_id, _rep), ep_rows in episodes.items():
            unique_task_ids.add(task_id)
            ep_rows.sort(key=lambda x: x["attempt"])
            first = ep_rows[0]

            if first["syntax_valid"] is not None:
                syntax_measured += 1
                if first["syntax_valid"] is True:
                    syntax_ok += 1
            if first["semantic_valid"] is not None:
                semantic_measured += 1
                if first["semantic_valid"] is True:
                    semantic_ok += 1
            if first["hidden_tests_passed"] is not None:
                first_func_measured += 1
                if first["hidden_tests_passed"] is True:
                    first_func_ok += 1

            ep_func_vals = [r["hidden_tests_passed"] for r in ep_rows if r["hidden_tests_passed"] is not None]
            if ep_func_vals:
                any_func_measured += 1
                solved_ep = any(v is True for v in ep_func_vals)
                if solved_ep:
                    any_func_ok += 1
                task_solved_rates.setdefault(task_id, []).append(1.0 if solved_ep else 0.0)

            total_retries += max(0, len(ep_rows) - 1)

            ep_tok = 0
            ep_lat = 0.0
            ep_has_lat = True
            ep_val = 0.0
            ep_has_val = True
            for r in ep_rows:
                oc = r.get("outcome_category")
                if oc and oc != "passed":
                    failure_breakdown[oc] = failure_breakdown.get(oc, 0) + 1
                if r.get("infra_error") or oc == "infrastructure_error":
                    infra_error_count += 1
                elif oc in {
                    "syntax_or_semantic_error",
                    "incorrect_program",
                    "patch_apply_failed",
                }:
                    model_error_count += 1
                if r["input_tokens"] is None or r["output_tokens"] is None:
                    have_tokens = False
                else:
                    total_in += r["input_tokens"]
                    total_out += r["output_tokens"]
                    if r["attempt"] == 1:
                        attempt1_out += r["output_tokens"]
                    else:
                        retry_in += r["input_tokens"]
                        retry_out += r["output_tokens"]
                    # `output_tokens` already includes `reasoning_tokens` (OpenAI spec);
                    # never add `reasoning_tokens` again to avoid double-counting.
                    ep_tok += r["input_tokens"] + r["output_tokens"]

                if r.get("cached_input_tokens") is None:
                    have_cached = False
                else:
                    total_cached += r["cached_input_tokens"]

                if r.get("reasoning_tokens") is None:
                    have_reasoning = False
                else:
                    total_reasoning += r["reasoning_tokens"]

                if r["cost_usd"] is None:
                    have_cost = False
                else:
                    total_cost += r["cost_usd"]
                if r["latency_ms"] is None:
                    ep_has_lat = False
                    have_e2e_ms = False
                else:
                    ep_lat += r["latency_ms"]
                    total_gen_ms += r["latency_ms"]
                if r.get("ttft_ms") is not None:
                    episode_ttfts.append(r["ttft_ms"])
                if r["validation_ms"] is None:
                    ep_has_val = False
                    have_e2e_ms = False
                else:
                    ep_val += r["validation_ms"]
                    total_val_ms += r["validation_ms"]

            if ep_has_lat:
                episode_latencies.append(ep_lat)
                task_latencies.setdefault(task_id, []).append(ep_lat)
            if ep_has_val:
                episode_val_ms.append(ep_val)
            if ep_has_lat and ep_has_val:
                episode_e2e_ms.append(ep_lat + ep_val)
            task_tokens[task_id] = task_tokens.get(task_id, 0.0) + ep_tok

        solved_measured = any_func_measured > 0
        solved_count = any_func_ok if solved_measured else None

        # `total_out` already includes `total_reasoning` when reported (no double-counting).
        visible_out_total = (
            max(0, total_out - total_reasoning)
            if (have_tokens and have_reasoning)
            else (total_out if have_tokens else None)
        )
        tokens_per_solved = (
            round((total_in + total_out) / any_func_ok, 2)
            if (have_tokens and solved_measured and any_func_ok > 0)
            else None
        )
        uncached_plus_out_per_solved = (
            round(((total_in - total_cached) + total_out) / any_func_ok, 2)
            if (have_tokens and have_cached and solved_measured and any_func_ok > 0)
            else None
        )
        output_tokens_per_solved = (
            round(total_out / any_func_ok, 2)
            if (have_tokens and solved_measured and any_func_ok > 0)
            else None
        )
        end_to_end_ms_per_solved = (
            round((total_gen_ms + total_val_ms) / any_func_ok, 2)
            if (have_e2e_ms and solved_measured and any_func_ok > 0)
            else None
        )
        n_unique_tasks = len(unique_task_ids)
        replicas_per_task = round(n_episodes / n_unique_tasks, 2) if n_unique_tasks > 0 else 0.0
        # Task-level success count (each unique task counted once; prevents deterministic repetitions
        # from artificially inflating statistical sample size N).
        task_level_measured = len(task_solved_rates)
        task_level_solved = sum(1 for vs in task_solved_rates.values() if (sum(vs) / len(vs)) >= 0.5)

        gkey = f"{exec_status}|{model}|{ctx_mode}|{variant}"
        summary_rows[gkey] = {
            "execution_status": exec_status,
            "model": model,
            "context_mode": ctx_mode,
            "variant": variant,
            "episodes": n_episodes,
            "unique_tasks": n_unique_tasks,
            "replicas_per_task": replicas_per_task,
            "total_attempts": len(rows),
            "model_error_attempts": model_error_count,
            "infra_error_attempts": infra_error_count,
            "failure_breakdown": dict(sorted(failure_breakdown.items())),
            "functional_episodes_measured": any_func_measured,
            "solved_episodes": solved_count,
            "syntax_validity_rate": _rate_or_none(syntax_measured, syntax_ok),
            "semantic_validity_rate": _rate_or_none(semantic_measured, semantic_ok),
            "first_attempt_correctness": _rate_or_none(first_func_measured, first_func_ok),
            "functional_test_success": _rate_or_none(any_func_measured, any_func_ok),
            "final_functional_success": _rate_or_none(any_func_measured, any_func_ok),
            "confidence_intervals_95": {
                "syntax_validity": wilson_proportion_ci(syntax_ok, syntax_measured),
                "semantic_validity": wilson_proportion_ci(semantic_ok, semantic_measured),
                "first_attempt_correctness": wilson_proportion_ci(first_func_ok, first_func_measured),
                "functional_test_success": wilson_proportion_ci(any_func_ok, any_func_measured),
                "unique_task_functional_success": wilson_proportion_ci(task_level_solved, task_level_measured),
            },
            "mean_correction_attempts": round(total_retries / n_episodes, 4),
            "token_breakdown": {
                "output_code_tokens_total": total_out if have_tokens else None,
                "visible_output_tokens_total": visible_out_total,
                "attempt1_output_tokens_total": attempt1_out if have_tokens else None,
                "input_tokens_total": total_in if have_tokens else None,
                "input_uncached_tokens_total": (total_in - total_cached) if (have_tokens and have_cached) else None,
                "cached_input_tokens_total": total_cached if have_cached else None,
                "reasoning_tokens_total": total_reasoning if have_reasoning else None,
                "reasoning_included_in_output_tokens": True,
                "retry_input_tokens_total": retry_in if have_tokens else None,
                "retry_output_tokens_total": retry_out if have_tokens else None,
            },
            "tokens_per_solved": tokens_per_solved,
            "uncached_plus_output_per_solved": uncached_plus_out_per_solved,
            "output_tokens_per_solved": output_tokens_per_solved,
            "ttft_median_ms": round(statistics.median(episode_ttfts), 2) if episode_ttfts else None,
            "latency_median_ms": round(statistics.median(episode_latencies), 2) if episode_latencies else None,
            "latency_p95_ms": _percentile(episode_latencies, 95.0),
            "validation_median_ms": round(statistics.median(episode_val_ms), 2) if episode_val_ms else None,
            "end_to_end_median_ms": round(statistics.median(episode_e2e_ms), 2) if episode_e2e_ms else None,
            "end_to_end_ms_per_solved": end_to_end_ms_per_solved,
            "total_cost_usd": round(total_cost, 6) if have_cost else None,
            "cost_per_solved_usd": round(total_cost / any_func_ok, 6) if (have_cost and solved_measured and any_func_ok > 0) else None,
        }
        if solved_measured:
            per_variant_task_tokens.setdefault((exec_status, model, ctx_mode), {})[variant] = {
                "tokens": task_tokens,
                "solved": {tid: sum(vs) / len(vs) for tid, vs in task_solved_rates.items()},
                "latency": {tid: statistics.median(vs) for tid, vs in task_latencies.items() if vs},
            }

    paired_comparisons: dict[str, Any] = {}
    for (exec_status, model, ctx_mode), var_map in per_variant_task_tokens.items():
        if "python" in var_map or "rust" in var_map:
            comp_key = f"{exec_status}|{model}|{ctx_mode}"
            paired_comparisons[comp_key] = {}
            for var, bundles in var_map.items():
                if var in {"python", "rust"}:
                    continue
                entry: dict[str, Any] = {}
                for base in ("python", "rust"):
                    if base in var_map:
                        b_data = var_map[base]
                        comp: dict[str, Any] = {
                            "token_ratio": paired_task_bootstrap_ratio_ci(bundles["tokens"], b_data["tokens"]),
                            "success_rate_diff": paired_task_bootstrap_diff_ci(bundles["solved"], b_data["solved"]),
                            "latency_ratio": (
                                paired_task_bootstrap_ratio_ci(bundles["latency"], b_data["latency"])
                                if (bundles["latency"] and b_data["latency"])
                                else None
                            ),
                        }
                        entry[f"vs_{base}"] = comp
                paired_comparisons[comp_key][var] = entry

    return {
        "schema": 3,
        "execution_status": overall_status,
        "groups": summary_rows,
        "paired_bootstrap_comparisons": paired_comparisons,
    }
