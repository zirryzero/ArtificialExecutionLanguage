"""
Small exploratory live pilot: AXL (`exp05`, `infija`) against Python on a local model.

It answers one question before a larger study is worth paying for: given a short, equal guide,
does a real model write correct AXL, and with how many tokens compared with Python?

Differences from calling `local_runner.py` directly:
- Every language gets the same four worked examples, none of them a benchmark task. AXL also needs an
  entry line that Python does not; its tokens count against AXL, because a real agent would pay them.
- Canaries run before and after generation. A known-good program must pass and a known-bad one must
  fail in every language, so a broken sandbox stops the run instead of looking like model errors.
- One deterministic replica (temperature 0). Repeating it would duplicate data, not add evidence.
- Interrupted runs continue with `--resume`.
- The reading rule is fixed here, before any result exists.

Plan-only unless `--execute-live` is given. Only loopback/private servers; no paid API.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

BENCH_TOOLS_DIR = Path(__file__).resolve().parent.parent
if str(BENCH_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_TOOLS_DIR))

from generation_framework.local_runner import CORPUS_PATH, REPO_ROOT, LocalBenchmarkRunner
from generation_framework.metrics import paired_task_bootstrap_diff_ci, paired_task_bootstrap_ratio_ci
from generation_framework.providers import LocalOpenAICompatibleAdapter
from generation_framework.verifiers import verify_candidate

EXP05 = "exp05_tokenizer_aware_ops"
VARIANTS = [EXP05, "infija", "python"]
BASELINE = "python"
MAX_ATTEMPTS = 3

# Two per category where possible. `semantic_modifications` is excluded: those descriptions refer to
# an original program that the generation prompt does not include.
PILOT_TASK_IDS = [
    "arith_midpoint_trunc", "arith_weighted_let",
    "bool_majority3", "bool_leap_year",
    "cond_median3", "cond_triangle_kind",
    "fn_multi_print_trace", "fn_rect_metrics",
    "rec_digit_sum", "rec_mutual_even_odd",
    "str_http_status_label",
    "algo_fast_pow", "algo_int_sqrt",
    "err_safe_div_sentinel",
]

# Reading rule (exploratory; it decides the next step, it does not prove superiority).
SUCCESS_MARGIN = 0.10

# The same four programs in each language. Tests execute all of them.
GUIDE_EXAMPLES: dict[str, list[str]] = {
    EXP05: [
        "twice_even(n)=n>0&&n%2==0?n*2:n",
        "fee(x)=v=x*3;v/7+v",
        "times(a,b)=b<=0?0:a+times(a,b-1)",
        'say(ok)=print("start");ok?print("yes"):print("no")',
        "say(true)",
    ],
    "infija": [
        "twice_even(n:int):int=if(n>0&&n%2==0,n*2,n)",
        "fee(x:int):int=let(v,x*3,v/7+v)",
        "times(a:int,b:int):int=if(b<=0,0,a+times(a,b-1))",
        'say(ok:bool):unit=seq(print("start"),if(ok,print("yes"),print("no")))',
        "say(true)",
    ],
    "python": [
        "def twice_even(n): return n*2 if n>0 and n%2==0 else n",
        "def fee(x):\n    v=x*3\n    return (abs(v)//7 if v>=0 else -(abs(v)//7))+v",
        "def times(a,b): return 0 if b<=0 else a+times(a,b-1)",
        'def say(ok):\n    print("start")\n    print("yes" if ok else "no")',
    ],
}

_AXL_SHARED = (
    "Types: int (checked 64-bit), bool (true/false), str (\"...\"), unit. "
    "Operators: + - * / % == != < <= > >= && || and unary - !. "
    "/ truncates toward zero and % follows it. Call functions as name(a,b); print(x) returns unit. "
    "There are no loops, assignment or return keyword: use recursion. One function per line, each body a "
    "single expression. Helper functions are allowed. Names must be unique within a function. "
    "The last line must be the entry point: one unit expression that is not a function, such as "
    "print(name(1)), or name(1) when name itself returns unit.\n"
)

GUIDE_RULES: dict[str, str] = {
    EXP05: (
        "Write AXL, a small expression language. Function: name(p1,p2)=expr, types are inferred. "
        "Conditional: c?a:b. Local binding: x=value;body. Sequence: first;second, where first is unit. "
        + _AXL_SHARED
    ),
    "infija": (
        "Write AXL, a small expression language. Function: name(p1:type,p2:type):type=expr. "
        "Conditional: if(c,a,b). Local binding: let(x,value,body). Sequence: seq(first,second), where first is unit. "
        + _AXL_SHARED
    ),
    "python": (
        "Write Python 3. Integers are 64-bit and division truncates toward zero, unlike Python's //. "
        "Helper functions are allowed. Do not call the function.\n"
    ),
}

PILOT_GUIDES = {v: GUIDE_RULES[v] + "Examples:\n" + "\n".join(GUIDE_EXAMPLES[v]) for v in VARIANTS}

BAD_CANARY = {
    EXP05: "calc(a,b,c)=a+b+c\nprint(calc(1,2,3))",
    "infija": "calc(a:int,b:int,c:int):int=a+b+c\nprint(calc(1,2,3))",
    "python": "def calc(a,b,c): return a+b+c",
}
CANARY_TASK_ID = "arith_precedence_linear"  # not a pilot task


class PilotError(RuntimeError):
    """The pilot cannot produce trustworthy evidence in this environment."""


def load_corpus() -> dict[str, dict[str, Any]]:
    return {t["id"]: t for t in json.loads(CORPUS_PATH.read_text(encoding="utf-8"))["tasks"]}


def reference_source(task: dict[str, Any], variant: str) -> str:
    """Corpus solution in the form that the guide asks for: AXL carries an entry point."""
    return task["fn_only" if variant == BASELINE else "source"][variant]


def run_canaries(runner: LocalBenchmarkRunner, corpus: dict[str, dict[str, Any]]) -> None:
    task = corpus[CANARY_TASK_ID]
    previous = os.environ.get("AXL_BIN")
    if runner.axl_bin:
        os.environ["AXL_BIN"] = runner.axl_bin
    try:
        for variant in runner.variants:
            for source, expected in ((reference_source(task, variant), True), (BAD_CANARY[variant], False)):
                got = verify_candidate(source, variant, task, sandbox_cfg=runner.sandbox_cfg)
                rejected = got.public_tests_passed is False or got.hidden_tests_passed is False
                if (got.hidden_tests_passed is not True) if expected else (not rejected):
                    raise PilotError(
                        f"canary failed for {variant}: expected pass={expected}, "
                        f"got {got.outcome_category} ({got.public_feedback})"
                    )
    finally:
        if previous is None:
            os.environ.pop("AXL_BIN", None)
        else:
            os.environ["AXL_BIN"] = previous


def config_fingerprint(runner: LocalBenchmarkRunner, tasks: list[dict[str, Any]], server: dict[str, Any]) -> str:
    """Everything that must match for two partial runs to be one experiment."""
    axl_sha = hashlib.sha256(Path(runner.axl_bin).read_bytes()).hexdigest() if runner.axl_bin else None
    payload = {
        "model": runner.adapter.model_id,
        "server_kind": runner.adapter.server_kind,
        "base_url": runner.adapter.base_url,
        "model_digest": server.get("model_digest"),
        "seed": runner.adapter.seed,
        "variants": runner.variants,
        "guides": runner.guides,
        "max_attempts": runner.max_attempts,
        "temperature": runner.temperature,
        "max_output_tokens": runner.max_output_tokens,
        "tasks": tasks,
        "axl_sha256": axl_sha,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def read_resumable(ledger: Path) -> list[dict[str, Any]]:
    """Finished episodes only: a torn last line or an infrastructure failure is generated again."""
    records = []
    for line in ledger.read_text(encoding="utf-8").splitlines():
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    episodes: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for r in records:
        episodes.setdefault((r["context_mode"], r["replica"], r["task_id"], r["variant"]), []).append(r)
    kept = []
    for rows in episodes.values():
        last = rows[-1]
        finished = last["public_tests_passed"] is True or last["attempt"] >= MAX_ATTEMPTS
        if finished and not any(r["outcome_category"] == "infrastructure_error" for r in rows):
            kept.extend(rows)
    return kept


def analyse(records: list[dict[str, Any]], expected_tasks: int) -> dict[str, Any]:
    per: dict[str, dict[str, dict[str, Any]]] = {}
    for r in records:
        t = per.setdefault(r["variant"], {}).setdefault(
            r["task_id"], {"solved": 0.0, "first": 0.0, "out": 0, "total": 0, "measured": True}
        )
        if r["outcome_category"] in {"infrastructure_error", "unsupported_surface", "unmeasured"}:
            t["measured"] = False
        if r["hidden_tests_passed"] is True:
            t["solved"] = 1.0
            if r["attempt"] == 1:
                t["first"] = 1.0
        if r["output_tokens"] is None or r["input_tokens"] is None:
            t["out"] = t["total"] = None
        elif t["out"] is not None:
            out = r["output_tokens"]
            t["out"] += out
            t["total"] += out + r["input_tokens"]

    variants: dict[str, Any] = {}
    for v, tasks in per.items():
        ok = {k: t for k, t in tasks.items() if t["measured"]}
        solved = sum(t["solved"] for t in ok.values())
        have = bool(ok) and all(t["out"] is not None for t in ok.values())
        variants[v] = {
            "tasks_measured": len(ok),
            "solved": int(solved),
            "solved_first_attempt": int(sum(t["first"] for t in ok.values())),
            "output_tokens": sum(t["out"] for t in ok.values()) if have else None,
            "total_tokens": sum(t["total"] for t in ok.values()) if have else None,
        }

    comparisons: dict[str, Any] = {}
    base = per.get(BASELINE, {})
    for v in per:
        if v == BASELINE:
            continue
        both = [k for k, t in per[v].items() if t["measured"] and base.get(k, {}).get("measured")]
        diff = paired_task_bootstrap_diff_ci({k: per[v][k]["solved"] for k in both}, {k: base[k]["solved"] for k in both})
        tok = [k for k in both if per[v][k]["out"] is not None and base[k]["out"] is not None]
        ratio = lambda f: paired_task_bootstrap_ratio_ci({k: per[v][k][f] for k in tok}, {k: base[k][f] for k in tok})
        out_ratio, total_ratio = ratio("out"), ratio("total")
        if len(tok) < expected_tasks:
            verdict = "incomplete"
        elif max(variants[v]["solved"], variants[BASELINE]["solved"]) * 2 < expected_tasks:
            verdict = "model_too_weak"
        elif diff["ci95_high"] < 0:
            verdict = "less_correct"
        elif diff["ci95_low"] < -SUCCESS_MARGIN:
            verdict = "inconclusive"
        elif out_ratio["ci95_high"] is not None and out_ratio["ci95_high"] < 1:
            verdict = "worth_larger_study"
        else:
            verdict = "no_token_saving_shown"
        comparisons[v] = {
            "success_diff_vs_python": diff,
            "output_token_ratio_vs_python": out_ratio,
            "total_token_ratio_vs_python": total_ratio,
            "verdict": verdict,
        }
    return {"expected_tasks": expected_tasks, "variants": variants, "comparisons": comparisons}


VERDICT_TEXT = {
    "incomplete": "Incomplete: not every task was measured with token counts.",
    "model_too_weak": "The model solves under half the tasks in both languages: use a stronger model.",
    "less_correct": "Less correct than Python on these tasks.",
    "inconclusive": f"Inconclusive: a success drop of more than {SUCCESS_MARGIN:.0%} cannot be ruled out.",
    "worth_larger_study": "Similar success and fewer output tokens: worth a larger study.",
    "no_token_saving_shown": "Similar success, but no output-token saving shown.",
}


def render_report(analysis: dict[str, Any], *, model: str, complete: bool) -> str:
    def show(x: Any) -> str:
        return "n/a" if x is None else str(x)

    def ci(d: dict[str, Any], point: str) -> str:
        return "n/a" if d[point] is None else f"{d[point]:.2f} [{d['ci95_low']:.2f}, {d['ci95_high']:.2f}]"

    lines = [
        f"# AXL live pilot: {model}", "",
        "Exploratory. Public tasks, one replica, one model. Not evidence of general superiority.", "",
    ]
    if not complete:
        lines += ["**This run is incomplete.** Continue it with `--resume`.", ""]
    lines += [
        "| Language | Solved | First attempt | Output tokens | Total tokens |",
        "|---|---:|---:|---:|---:|",
    ]
    for v, d in sorted(analysis["variants"].items()):
        lines.append(
            f"| {v} | {d['solved']}/{d['tasks_measured']} | {d['solved_first_attempt']}/{d['tasks_measured']} "
            f"| {show(d['output_tokens'])} | {show(d['total_tokens'])} |"
        )
    lines += ["", "Compared with Python, paired by task, bootstrap 95% interval:", "",
              "| Language | Success difference | Output token ratio | Total token ratio | Reading |", "|---|---:|---:|---:|---|"]
    for v, c in sorted(analysis["comparisons"].items()):
        lines.append(
            f"| {v} | {ci(c['success_diff_vs_python'], 'point_diff')} | {ci(c['output_token_ratio_vs_python'], 'point_ratio')} "
            f"| {ci(c['total_token_ratio_vs_python'], 'point_ratio')} | {VERDICT_TEXT[c['verdict']]} |"
        )
    lines += ["", "Token counts include retries. Total tokens also include the guide and the prompt.", ""]
    return "\n".join(lines)


def run_pilot(
    adapter: LocalOpenAICompatibleAdapter,
    out_dir: Path,
    *,
    axl_bin: str | None = None,
    execute_live: bool = False,
    resume: bool = False,
    task_ids: list[str] | None = None,
) -> dict[str, Any]:
    corpus = load_corpus()
    tasks = [corpus[i] for i in (task_ids or PILOT_TASK_IDS)]
    runner = LocalBenchmarkRunner(
        adapter=adapter,
        variants=VARIANTS,
        axl_bin=axl_bin,
        context_modes=["cold_context"],
        replicas=1,
        max_attempts=MAX_ATTEMPTS,
        temperature=0.0,
        guides=PILOT_GUIDES,
        max_consecutive_infra_errors=3,
    )
    common = dict(
        experiment_id="axl-live-pilot",
        tasks=tasks,
        out_dir=out_dir,
        corpus_path=str(CORPUS_PATH.relative_to(REPO_ROOT)),
        holdout_source="public_regression_only_not_confidential_holdout",
        partition="public_regression",
    )
    ledger, state = out_dir / "ledger.jsonl", out_dir / "pilot.json"
    if state.exists() and not resume:
        raise PilotError(f"{out_dir} already holds a pilot run; use --resume or another --out-dir")

    if not execute_live:
        runner.run(**common, plan_only=True)
        episodes = len(tasks) * len(VARIANTS)
        return {"plan_only": True, "min_calls": episodes, "max_calls": episodes * MAX_ATTEMPTS}

    pre = runner.preflight(probe_server=True)
    if pre["blockers"]:
        raise PilotError("not ready: " + "; ".join(pre["blockers"]))
    run_canaries(runner, corpus)
    fingerprint = config_fingerprint(runner, tasks, pre["server_metadata"])
    kept: list[dict[str, Any]] = []
    if resume:
        if not (state.exists() and ledger.exists()):
            raise PilotError(f"nothing to resume in {out_dir}")
        if json.loads(state.read_text(encoding="utf-8"))["fingerprint"] != fingerprint:
            raise PilotError("cannot resume: model, guides, tasks, settings or AXL binary changed")
        kept = read_resumable(ledger)
    out_dir.mkdir(parents=True, exist_ok=True)
    state.write_text(json.dumps({"fingerprint": fingerprint}, indent=2) + "\n", encoding="utf-8")

    result = runner.run(**common, resume_records=kept)
    run_canaries(runner, corpus)
    records = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()]
    analysis = analyse(records, len(tasks))
    analysis["aborted_reason"] = result["summary"]["aborted_reason"]
    complete = analysis["aborted_reason"] is None and all(
        analysis["variants"].get(v, {}).get("tasks_measured") == len(tasks) for v in VARIANTS
    )
    (out_dir / "analysis.json").write_text(json.dumps(analysis, indent=2) + "\n", encoding="utf-8")
    report = out_dir / "report.md"
    report.write_text(render_report(analysis, model=adapter.model_id, complete=complete), encoding="utf-8")
    return {"plan_only": False, "complete": complete, "report": str(report), "analysis": analysis}


def main() -> int:
    parser = argparse.ArgumentParser(description="Exploratory AXL vs Python pilot on a local model.")
    parser.add_argument("--model", required=True, help="e.g. qwen2.5-coder:7b")
    parser.add_argument("--server-kind", choices=["ollama", "llama_cpp", "vllm", "generic"], default="ollama")
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--axl-bin", default=os.environ.get("AXL_BIN"))
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--execute-live", action="store_true", help="Generate with the model (default: plan only)")
    parser.add_argument("--resume", action="store_true", help="Continue an interrupted run in --out-dir")
    args = parser.parse_args()
    adapter = LocalOpenAICompatibleAdapter(
        model_id=args.model, base_url=args.base_url, server_kind=args.server_kind, seed=20260101
    )
    try:
        result = run_pilot(
            adapter, args.out_dir, axl_bin=args.axl_bin, execute_live=args.execute_live, resume=args.resume
        )
    except PilotError as exc:
        print(f"pilot stopped: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({k: v for k, v in result.items() if k != "analysis"}, indent=2))
    return 0 if result["plan_only"] or result["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
