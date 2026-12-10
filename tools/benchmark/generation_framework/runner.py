"""
CLI Runner for AXL Provider-Independent Generation Benchmark Framework.

Modes:
  --plan-only   : Writes frozen unexecuted Phase 2 experiment manifest for GPT, Gemini, Claude & local models.
  --dry-run-sim : Executes a zero-cost deterministic `simulated_dry_run` pass on a subset of tasks to verify
                  prompting, retry loop (without leaking hidden vectors), verifiers, JSONL ledger, and
                  paired bootstrap 95% CI aggregation end-to-end.

STRICT GUARDRAIL: Never makes paid API calls without explicit human approval.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import random
import sys
from pathlib import Path
from typing import Any

import tiktoken

# Allow running both as module and script
THIS_DIR = Path(__file__).resolve().parent
BENCH_TOOLS_DIR = THIS_DIR.parent
if str(BENCH_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_TOOLS_DIR))

from generation_framework.metrics import aggregate_attempts
from generation_framework.providers import SimulatedDryRunAdapter, create_default_registry
from generation_framework.schemas import (
    AttemptRecord,
    ContextMode,
    ExecutionStatus,
    ExperimentManifest,
    FamiliarityCondition,
)
from generation_framework.verifiers import verify_candidate
from tokenization_lab import SPEC_GUIDES

REPO_ROOT = Path(__file__).resolve().parents[3]
CORPUS_PATH = REPO_ROOT / "benchmarks" / "phase1" / "corpus_phase1.json"
OUT_DIR = REPO_ROOT / "benchmarks" / "phase1" / "generation_framework"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_task_prompt(task: dict[str, Any], variant: str, feedback: str | None = None, prev_source: str | None = None) -> str:
    base = (
        f"Implement function `{task['entry_fn']}` in `{variant}`.\n"
        f"Specification: {task['description']}\n"
        f"Signature params: {task['param_types']} -> {task['return_type']}\n"
        f"Public example: {json.dumps(task['public_vectors'][0], ensure_ascii=False)}\n"
        "Output ONLY valid source code with no markdown fences."
    )
    if feedback is None:
        return base
    # Repair prompt deliberately omits hidden test vectors per docs/plan.md Section 3
    return (
        f"{base}\n\n"
        f"Previous attempt:\n{prev_source}\n\n"
        f"Verification/public test diagnostic:\n{feedback}\n\n"
        "Fix the error and output ONLY valid source code."
    )


def write_unexecuted_phase2_plan(corpus: dict[str, Any]) -> Path:
    corpus_sha = sha256_text(json.dumps(corpus, separators=(",", ":"), ensure_ascii=False))
    registry = create_default_registry()
    manifest = ExperimentManifest(
        experiment_id="axl-phase2-generation-plan-v1",
        execution_status=ExecutionStatus.UNEXECUTED_PENDING_APPROVAL.value,
        created_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        corpus_path="benchmarks/phase1/corpus_phase1.json",
        corpus_sha256=corpus_sha,
        partition="eval_heldout",
        variants=["infija", "arbol", "prefija", "posfija", "exp01_implicit_entry", "exp04_type_inferred", "exp05_tokenizer_aware_ops", "exp09_context_dependent", "rust", "python"],
        models=[
            {"registry_key": k, "provider": v.provider_name, "model_id": v.model_id, "requires_paid_approval": v.requires_paid_approval}
            for k, v in registry.items()
        ],
        context_modes=[ContextMode.COLD_CONTEXT.value, ContextMode.REPEATED_CONTEXT.value],
        familiarity_condition=FamiliarityCondition.C1_FEWSHOT_CALIBRATED.value,
        replicas=5,
        max_attempts=3,
        temperature=0.0,
        top_p=1.0,
        max_output_tokens=1024,
        random_seed=20260101,
        paid_api_calls_executed=False,
        notes=(
            "UNEXECUTED Phase 2 experiment plan. Requires Codex's `axl check`/`axl run` CLI and explicit "
            "human budget approval before enabling remote GPT/Gemini/Claude adapters. Local models may run "
            "at zero API cost once an OpenAI-compatible local server is started."
        ),
    )
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / "phase2_unexecuted_manifest.json"
    out_path.write_text(json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out_path


def run_simulated_dry_run(corpus: dict[str, Any], limit_tasks: int = 12) -> tuple[Path, Path]:
    """Run a zero-cost deterministic simulated dry-run strictly tagged `simulated_dry_run`."""
    enc = tiktoken.get_encoding("o200k_base")
    tok_count = lambda s: len(enc.encode(s))

    exec_tasks = [t for t in corpus["tasks"] if t["status"] == "executable_v0_1"][:limit_tasks]
    variants = ["infija", "exp01_implicit_entry", "exp04_type_inferred", "exp05_tokenizer_aware_ops", "exp09_context_dependent", "rust", "python"]
    context_modes = [ContextMode.COLD_CONTEXT.value, ContextMode.REPEATED_CONTEXT.value]

    ref_map = {(t["id"], v): t["fn_only"][v] for t in exec_tasks for v in variants}
    adapter = SimulatedDryRunAdapter(ref_map, tok_count)
    exp_id = "axl-phase1-harness-dryrun-sim"

    rng = random.Random(20260101)
    ledger_records: list[dict[str, Any]] = []

    for ctx_mode in context_modes:
        for task in exec_tasks:
            order = list(variants)
            rng.shuffle(order)
            for variant in order:
                sys_prompt = SPEC_GUIDES[variant]
                feedback: str | None = None
                prev_src: str | None = None
                for attempt in range(1, 4):
                    user_prompt = build_task_prompt(task, variant, feedback=feedback, prev_source=prev_src)
                    resp = adapter.generate(
                        system_prompt=sys_prompt,
                        user_prompt=user_prompt,
                        temperature=0.0,
                        top_p=1.0,
                        max_output_tokens=1024,
                        context_mode=ctx_mode,
                        paid_approved=False,
                        metadata={"task_id": task["id"], "variant": variant, "attempt": attempt},
                    )
                    ver = verify_candidate(resp.text or "", variant, task)
                    rec = AttemptRecord(
                        experiment_id=exp_id,
                        execution_status=ExecutionStatus.SIMULATED_DRY_RUN.value,
                        provider=adapter.provider_name,
                        model=adapter.model_id,
                        task_id=task["id"],
                        category=task["category"],
                        variant=variant,
                        context_mode=ctx_mode,
                        familiarity_condition=FamiliarityCondition.C0_NATURAL_BASELINE.value,
                        replica=1,
                        attempt=attempt,
                        prompt_sha256=sha256_text(sys_prompt + "\n" + user_prompt),
                        response_sha256=sha256_text(resp.text) if resp.text is not None else None,
                        extracted_source=resp.text,
                        input_tokens=resp.input_tokens,
                        cached_input_tokens=resp.cached_input_tokens,
                        output_tokens=resp.output_tokens,
                        ttft_ms=resp.ttft_ms,
                        latency_ms=resp.latency_ms,
                        validation_ms=ver.validation_ms,
                        syntax_valid=ver.syntax_valid,
                        semantic_valid=ver.semantic_valid,
                        public_tests_passed=ver.public_tests_passed,
                        hidden_tests_passed=ver.hidden_tests_passed,
                        diagnostic_phase=ver.diagnostic_phase,
                        diagnostic_code=ver.diagnostic_code,
                        cost_usd=adapter.rate_card.compute_cost_usd(resp.input_tokens, resp.cached_input_tokens, resp.output_tokens),
                        truncated=resp.truncated,
                        timed_out=resp.timed_out,
                        infra_error=resp.infra_error,
                    )
                    ledger_records.append(rec.to_dict())
                    if ver.public_tests_passed and ver.syntax_valid and ver.semantic_valid:
                        break
                    prev_src = resp.text
                    feedback = f"[{ver.diagnostic_phase}:{ver.diagnostic_code}] {ver.public_feedback}"

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ledger_path = OUT_DIR / "dryrun_simulated_ledger.jsonl"
    ledger_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in ledger_records) + "\n", encoding="utf-8")

    summary = aggregate_attempts(ledger_records)
    summary["warning"] = (
        "SIMULATED_DRY_RUN ONLY: Generated by deterministic SimulatedDryRunAdapter to validate the "
        "benchmark pipeline, retry loop, verifiers, and paired bootstrap CI math. NOT real LLM evidence."
    )
    summary_path = OUT_DIR / "dryrun_simulated_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return ledger_path, summary_path


def main() -> int:
    parser = argparse.ArgumentParser(description="AXL Provider-Independent Generation Benchmark Runner")
    parser.add_argument("--plan-only", action="store_true", help="Write frozen unexecuted Phase 2 experiment manifest")
    parser.add_argument("--dry-run-sim", action="store_true", help="Run zero-cost simulated dry-run harness check")
    args = parser.parse_args()

    corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    if not args.plan_only and not args.dry_run_sim:
        args.plan_only = True
        args.dry_run_sim = True

    if args.plan_only:
        p = write_unexecuted_phase2_plan(corpus)
        print(f"Wrote unexecuted Phase 2 manifest: {p}")
    if args.dry_run_sim:
        lp, sp = run_simulated_dry_run(corpus)
        summary = json.loads(sp.read_text(encoding="utf-8"))
        print(f"Wrote simulated dry-run ledger: {lp}")
        print(f"Wrote simulated dry-run summary: {sp} ({len(summary['groups'])} variant-context groups)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
