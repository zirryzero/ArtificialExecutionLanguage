"""
Metrics aggregation & paired task-level bootstrap 95% confidence intervals (10,000 resamples).

Computes all Section 7 & docs/plan.md metrics:
- Generation latency (median & p95; null when simulated/unmeasured)
- Input, cached input, and output tokens (plus tokens per solved task-replica)
- First-attempt correctness (pass@1 on hidden tests)
- Syntax validity rate
- Semantic validity rate
- Functional test success (within max_attempts, pass@k)
- Mean correction attempts per initiated task-replica
- Total task completion cost (tokens & USD; null when unpriced)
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
    """
    Paired task-level bootstrap 95% CI for ratio sum(A) / sum(B) per docs/plan.md Section 7.
    """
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


def aggregate_attempts(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate JSONL attempt records grouped by (execution_status, model, context_mode, variant)."""
    groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for rec in records:
        key = (rec["execution_status"], rec["model"], rec["context_mode"], rec["variant"])
        groups.setdefault(key, []).append(rec)

    summary_rows: dict[str, Any] = {}
    per_variant_task_tokens: dict[tuple[str, str, str], dict[str, dict[str, float]]] = {}

    for (exec_status, model, ctx_mode, variant), rows in sorted(groups.items()):
        # Group into task-replicas
        episodes: dict[tuple[str, int], list[dict[str, Any]]] = {}
        for r in rows:
            episodes.setdefault((r["task_id"], r["replica"]), []).append(r)

        n_episodes = len(episodes)
        solved_first = 0
        solved_any = 0
        attempt1_syntax_ok = 0
        attempt1_semantic_ok = 0
        total_retries = 0
        total_in = 0
        total_cached = 0
        total_out = 0
        have_tokens = True
        total_cost = 0.0
        have_cost = True
        episode_latencies: list[float] = []
        episode_val_ms: list[float] = []
        task_tokens: dict[str, float] = {}

        for (task_id, _rep), ep_rows in episodes.items():
            ep_rows.sort(key=lambda x: x["attempt"])
            first = ep_rows[0]
            if first["syntax_valid"] is True:
                attempt1_syntax_ok += 1
            if first["semantic_valid"] is True:
                attempt1_semantic_ok += 1
            if first["hidden_tests_passed"] is True:
                solved_first += 1
            if any(r["hidden_tests_passed"] is True for r in ep_rows):
                solved_any += 1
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
                    ep_tok += r["input_tokens"] + r["output_tokens"]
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

        tokens_per_solved = (
            round((total_in + total_out) / solved_any, 2) if (have_tokens and solved_any > 0) else None
        )
        out_tokens_per_solved = (
            round(total_out / solved_any, 2) if (have_tokens and solved_any > 0) else None
        )
        uncached_in_plus_out_per_solved = (
            round(((total_in - total_cached) + total_out) / solved_any, 2) if (have_tokens and solved_any > 0) else None
        )

        gkey = f"{exec_status}|{model}|{ctx_mode}|{variant}"
        summary_rows[gkey] = {
            "execution_status": exec_status,
            "model": model,
            "context_mode": ctx_mode,
            "variant": variant,
            "episodes": n_episodes,
            "total_attempts": len(rows),
            "syntax_validity_rate": round(attempt1_syntax_ok / n_episodes, 4),
            "semantic_validity_rate": round(attempt1_semantic_ok / n_episodes, 4),
            "first_attempt_correctness": round(solved_first / n_episodes, 4),
            "functional_test_success": round(solved_any / n_episodes, 4),
            "mean_correction_attempts": round(total_retries / n_episodes, 4),
            "input_tokens_total": total_in if have_tokens else None,
            "cached_input_tokens_total": total_cached if have_tokens else None,
            "output_tokens_total": total_out if have_tokens else None,
            "tokens_per_solved": tokens_per_solved,
            "uncached_plus_output_per_solved": uncached_in_plus_out_per_solved,
            "output_tokens_per_solved": out_tokens_per_solved,
            "latency_median_ms": round(statistics.median(episode_latencies), 2) if episode_latencies else None,
            "latency_p95_ms": _percentile(episode_latencies, 95.0),
            "validation_median_ms": round(statistics.median(episode_val_ms), 2) if episode_val_ms else None,
            "total_cost_usd": round(total_cost, 6) if have_cost else None,
            "cost_per_solved_usd": round(total_cost / solved_any, 6) if (have_cost and solved_any > 0) else None,
        }
        per_variant_task_tokens.setdefault((exec_status, model, ctx_mode), {})[variant] = task_tokens

    # Paired bootstrap ratios vs Python & Rust baselines within each (status, model, ctx_mode)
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
        "schema": 1,
        "groups": summary_rows,
        "paired_bootstrap_comparisons": paired_comparisons,
    }
