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

        # Separated token buckets (P1 #9)
        total_in = 0
        total_cached = 0
        total_out = 0
        attempt1_out = 0
        retry_in = 0
        retry_out = 0
        total_reasoning = 0
        have_tokens = True
        have_reasoning = True

        total_cost = 0.0
        have_cost = True
        episode_latencies: list[float] = []
        episode_val_ms: list[float] = []
        task_tokens: dict[str, float] = {}

        for (task_id, _rep), ep_rows in episodes.items():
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
                if any(v is True for v in ep_func_vals):
                    any_func_ok += 1

            total_retries += max(0, len(ep_rows) - 1)

            ep_tok = 0
            ep_lat = 0.0
            ep_has_lat = True
            ep_val = 0.0
            for r in ep_rows:
                if r["input_tokens"] is None or r["output_tokens"] is None:
                    have_tokens = False
                else:
                    total_in += r["input_tokens"]
                    total_cached += r["cached_input_tokens"] or 0
                    total_out += r["output_tokens"]
                    if r["attempt"] == 1:
                        attempt1_out += r["output_tokens"]
                    else:
                        retry_in += r["input_tokens"]
                        retry_out += r["output_tokens"]
                    ep_tok += r["input_tokens"] + r["output_tokens"]

                if r.get("reasoning_tokens") is None:
                    have_reasoning = False
                else:
                    total_reasoning += r["reasoning_tokens"]
                    ep_tok += r["reasoning_tokens"]

                if r["cost_usd"] is None:
                    have_cost = False
                else:
                    total_cost += r["cost_usd"]
                if r["latency_ms"] is None:
                    ep_has_lat = False
                else:
                    ep_lat += r["latency_ms"]
                if r["validation_ms"] is not None:
                    ep_val += r["validation_ms"]

            if ep_has_lat:
                episode_latencies.append(ep_lat)
            episode_val_ms.append(ep_val)
            task_tokens[task_id] = task_tokens.get(task_id, 0.0) + ep_tok

        solved_measured = any_func_measured > 0
        solved_count = any_func_ok if solved_measured else None

        tokens_per_solved = (
            round((total_in + total_out + (total_reasoning if have_reasoning else 0)) / any_func_ok, 2)
            if (have_tokens and solved_measured and any_func_ok > 0)
            else None
        )
        uncached_plus_out_per_solved = (
            round(((total_in - total_cached) + total_out + (total_reasoning if have_reasoning else 0)) / any_func_ok, 2)
            if (have_tokens and solved_measured and any_func_ok > 0)
            else None
        )
        output_tokens_per_solved = (
            round(total_out / any_func_ok, 2)
            if (have_tokens and solved_measured and any_func_ok > 0)
            else None
        )

        gkey = f"{exec_status}|{model}|{ctx_mode}|{variant}"
        summary_rows[gkey] = {
            "execution_status": exec_status,
            "model": model,
            "context_mode": ctx_mode,
            "variant": variant,
            "episodes": n_episodes,
            "total_attempts": len(rows),
            "functional_episodes_measured": any_func_measured,
            "solved_episodes": solved_count,
            "syntax_validity_rate": _rate_or_none(syntax_measured, syntax_ok),
            "semantic_validity_rate": _rate_or_none(semantic_measured, semantic_ok),
            "first_attempt_correctness": _rate_or_none(first_func_measured, first_func_ok),
            "functional_test_success": _rate_or_none(any_func_measured, any_func_ok),
            "mean_correction_attempts": round(total_retries / n_episodes, 4),
            "token_breakdown": {
                "output_code_tokens_total": total_out if have_tokens else None,
                "attempt1_output_tokens_total": attempt1_out if have_tokens else None,
                "input_tokens_total": total_in if have_tokens else None,
                "input_uncached_tokens_total": (total_in - total_cached) if have_tokens else None,
                "cached_input_tokens_total": total_cached if have_tokens else None,
                "reasoning_tokens_total": total_reasoning if have_reasoning else None,
                "retry_input_tokens_total": retry_in if have_tokens else None,
                "retry_output_tokens_total": retry_out if have_tokens else None,
            },
            "tokens_per_solved": tokens_per_solved,
            "uncached_plus_output_per_solved": uncached_plus_out_per_solved,
            "output_tokens_per_solved": output_tokens_per_solved,
            "latency_median_ms": round(statistics.median(episode_latencies), 2) if episode_latencies else None,
            "latency_p95_ms": _percentile(episode_latencies, 95.0),
            "validation_median_ms": round(statistics.median(episode_val_ms), 2) if episode_val_ms else None,
            "total_cost_usd": round(total_cost, 6) if have_cost else None,
            "cost_per_solved_usd": round(total_cost / any_func_ok, 6) if (have_cost and solved_measured and any_func_ok > 0) else None,
        }
        if solved_measured:
            per_variant_task_tokens.setdefault((exec_status, model, ctx_mode), {})[variant] = task_tokens

    paired_comparisons: dict[str, Any] = {}
    for (exec_status, model, ctx_mode), var_map in per_variant_task_tokens.items():
        if "python" in var_map or "rust" in var_map:
            comp_key = f"{exec_status}|{model}|{ctx_mode}"
            paired_comparisons[comp_key] = {}
            for var, costs in var_map.items():
                if var in {"python", "rust"}:
                    continue
                entry: dict[str, Any] = {}
                if "python" in var_map:
                    entry["vs_python"] = paired_task_bootstrap_ratio_ci(costs, var_map["python"])
                if "rust" in var_map:
                    entry["vs_rust"] = paired_task_bootstrap_ratio_ci(costs, var_map["rust"])
                paired_comparisons[comp_key][var] = entry

    return {
        "schema": 2,
        "execution_status": overall_status,
        "groups": summary_rows,
        "paired_bootstrap_comparisons": paired_comparisons,
    }
