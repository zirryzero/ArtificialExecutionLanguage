"""
Production Local-Model Benchmark Runner (Phase 2B — Tasks 1, 2, 3, 7, 8, 9, 11).

Connects to OpenAI-compatible local inference endpoints (Ollama, llama.cpp `llama-server`,
vLLM, LM Studio, or compatible loopback servers) and evaluates generated code against
hardened isolated sandboxes and Codex's authoritative `axl` CLI contract.

Safety & scientific guarantees:
1. Requires APPROVED Linux kernel sandbox (`bwrap --unshare-all` + `prlimit`) by default
   (`require_approved_sandbox=True`) whenever running untrusted live generated code.
   Refuses to execute untrusted live generations on Windows host or unapproved Linux.
2. Runtime surface discovery via `axl --version` (`infija@1`, `exp04@1`, `exp05@1`,
   `exp07@1`, `arbol@1`); unsupported surfaces are marked unmeasured (`None`), never
   misclassified as incorrect programs.
3. Zero paid API calls: `LocalOpenAICompatibleAdapter` enforces loopback/private URLs.
4. Full reproducible manifest: model digest/quantization/n_ctx, `axl --version`, discovered
   surfaces, corpus SHA-256, private holdout SHA-256, random seed, bootstrap seed/resamples.
5. Preserves `None` (`null`) for every unavailable metric (reasoning tokens, cached tokens,
   latency, cost, unmeasured surfaces).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import random
import re
import sys
from pathlib import Path
from typing import Any

THIS_DIR = Path(__file__).resolve().parent
BENCH_TOOLS_DIR = THIS_DIR.parent
if str(BENCH_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_TOOLS_DIR))

from generation_framework.holdout import (
    generate_procedural_holdout_vectors,
    load_external_holdout,
)
from generation_framework.metrics import aggregate_attempts
from generation_framework.providers import LocalOpenAICompatibleAdapter
from generation_framework.sandbox import (
    SandboxConfig,
    SandboxEnforcementError,
    get_sandbox_capabilities,
)
from generation_framework.schemas import (
    AttemptRecord,
    ContextMode,
    ExecutionStatus,
    ExperimentManifest,
    FamiliarityCondition,
)
from generation_framework.verifiers import (
    _resolve_surface_pin,
    discover_axl_capabilities,
    verify_candidate,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
CORPUS_PATH = REPO_ROOT / "benchmarks" / "phase1" / "corpus_phase1.json"

_FENCE_RE = re.compile(r"```(?:[a-zA-Z0-9_+-]+)?\s*\n(.*?)```", re.DOTALL)

# Concise fallback system guides when tokenization_lab is not imported
DEFAULT_SYSTEM_GUIDES: dict[str, str] = {
    "python": "Write clean Python 3 code implementing the requested function. Output ONLY valid source code.",
    "rust": "Write safe Rust 2021 code implementing the requested function with exact i64 types. Output ONLY valid source code.",
    "infija": "Write valid AXL infija@1 code including the requested function and `main():unit=...`. Output ONLY valid source code.",
    "infija@1": "Write valid AXL infija@1 code including the requested function and `main():unit=...`. Output ONLY valid source code.",
    "arbol": "Write valid AXL arbol@1 S-expression code including the requested function and `main():unit=...`. Output ONLY valid source code.",
    "arbol@1": "Write valid AXL arbol@1 S-expression code including the requested function and `main():unit=...`. Output ONLY valid source code.",
    "exp04_type_inferred": "Write valid AXL exp04@1 type-inferred code including the requested function and entry expression. Output ONLY valid source code.",
    "exp04@1": "Write valid AXL exp04@1 type-inferred code including the requested function and entry expression. Output ONLY valid source code.",
    "exp05_tokenizer_aware_ops": "Write valid AXL exp05@1 tokenizer-aware code (`?:`, `&&`, `||`) including the requested function and entry expression. Output ONLY valid source code.",
    "exp05@1": "Write valid AXL exp05@1 tokenizer-aware code (`?:`, `&&`, `||`) including the requested function and entry expression. Output ONLY valid source code.",
    "exp07_fixed_arity_prefix": "Write valid AXL exp07@1 fixed-arity prefix code including the requested function and entry expression. Output ONLY valid source code.",
    "exp07@1": "Write valid AXL exp07@1 fixed-arity prefix code including the requested function and entry expression. Output ONLY valid source code.",
}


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
    return (
        f"{base}\n\n"
        f"Previous attempt:\n{prev_source}\n\n"
        f"Verification/public test diagnostic:\n{feedback}\n\n"
        "Fix the error and output ONLY valid source code."
    )


def extract_code_from_response(raw_text: str | None) -> str | None:
    """Extract raw candidate source code from a model reply (stripping optional markdown fences)."""
    if raw_text is None:
        return None
    stripped = raw_text.strip()
    if not stripped:
        return ""
    m = _FENCE_RE.search(stripped)
    if m:
        return m.group(1).strip()
    return stripped


def _load_system_guides() -> dict[str, str]:
    try:
        from tokenization_lab import SPEC_GUIDES

        return {**DEFAULT_SYSTEM_GUIDES, **SPEC_GUIDES}
    except Exception:
        return dict(DEFAULT_SYSTEM_GUIDES)


class LocalBenchmarkRunner:
    """
    Reproducible local-model benchmark orchestrator (Ollama / llama.cpp / OpenAI-compatible).

    Enforces:
    - Approved Linux kernel sandbox (`require_approved_sandbox=True`) for untrusted generated code.
    - Runtime AXL surface discovery via `axl --version`.
    - Strict out-of-repo private holdout support (never logs secret vectors into manifests/ledgers).
    - Full provenance manifest + JSONL attempt ledger + Wilson & paired bootstrap 95% CIs.
    """

    def __init__(
        self,
        *,
        adapter: LocalOpenAICompatibleAdapter,
        variants: list[str],
        axl_bin: str | None = None,
        context_modes: list[str] | None = None,
        familiarity_condition: str = FamiliarityCondition.C1_FEWSHOT_CALIBRATED.value,
        replicas: int = 3,
        max_attempts: int = 3,
        temperature: float = 0.0,
        top_p: float = 1.0,
        max_output_tokens: int = 1024,
        random_seed: int = 20260101,
        bootstrap_resamples: int = 10_000,
        eval_seed: int | None = None,
        require_approved_sandbox: bool = True,
        sandbox_cfg: SandboxConfig | None = None,
        system_guides: dict[str, str] | None = None,
    ) -> None:
        self.adapter = adapter
        self.variants = list(variants)
        self.axl_bin = axl_bin or os.environ.get("AXL_BIN")
        self.context_modes = context_modes or [ContextMode.COLD_CONTEXT.value, ContextMode.REPEATED_CONTEXT.value]
        self.familiarity_condition = familiarity_condition
        self.replicas = replicas
        self.max_attempts = max_attempts
        self.temperature = temperature
        self.top_p = top_p
        self.max_output_tokens = max_output_tokens
        self.random_seed = random_seed
        self.bootstrap_resamples = bootstrap_resamples
        self.eval_seed = eval_seed
        self.require_approved_sandbox = require_approved_sandbox
        self.system_guides = dict(system_guides) if system_guides is not None else None
        self.sandbox_cfg = sandbox_cfg or SandboxConfig(
            wall_timeout_s=3.0,
            cpu_timeout_s=3.0,
            memory_limit_bytes=256 * 1024 * 1024,
            max_output_bytes=65_536,
            max_processes=4,
            require_approved_sandbox=require_approved_sandbox,
        )

    def preflight(self, *, probe_server: bool = True) -> dict[str, Any]:
        """
        Inspect sandbox readiness, AXL CLI capabilities/surfaces, and local inference server metadata
        WITHOUT running any LLM generations.
        """
        sbx_caps = get_sandbox_capabilities()
        # Use non-strict probe cfg solely for discovering `--version` of the trusted `axl` binary
        probe_cfg = SandboxConfig(wall_timeout_s=5.0, cpu_timeout_s=5.0, max_processes=4, require_approved_sandbox=False)
        axl_caps = discover_axl_capabilities(self.axl_bin, sandbox_cfg=probe_cfg)
        server_meta = self.adapter.probe_server_metadata() if probe_server else {"probed": False}

        surface_resolution: dict[str, str | None] = {}
        for v in self.variants:
            if v in {"python", "rust"}:
                surface_resolution[v] = v
            else:
                surface_resolution[v] = (
                    _resolve_surface_pin(v, axl_caps["surfaces"]) if axl_caps["available"] else None
                )

        blockers: list[str] = []
        if self.require_approved_sandbox and not sbx_caps["approved_for_untrusted_live"]:
            blockers.append(f"unapproved_sandbox_backend:{sbx_caps['backend']}")
        if probe_server:
            if not server_meta.get("reachable"):
                blockers.append(f"local_server_unreachable:{server_meta.get('probe_error')}")
            elif server_meta.get("available_models") and not server_meta.get("model_available", True):
                blockers.append(
                    f"requested_model_unavailable:{self.adapter.model_id} not in {server_meta.get('available_models')}"
                )
        axl_variants = [v for v in self.variants if v not in {"python", "rust"}]
        if axl_variants:
            if not axl_caps.get("available"):
                blockers.append(f"axl_runtime_unavailable:{axl_caps.get('error')}")
            elif not axl_caps.get("supports_invoke"):
                blockers.append("axl_runtime_incompatible:missing_invoke_capability")
            unsupported_axl = [v for v in axl_variants if surface_resolution.get(v) is None]
            if unsupported_axl:
                blockers.append(f"unsupported_axl_surfaces:{','.join(unsupported_axl)}")
        # Cache-control honesty check: Ollama/generic cannot guarantee per-request cold/repeated KV cache clearing
        if (
            self.adapter.server_kind != "llama_cpp"
            and "cold_context" in self.context_modes
            and "repeated_context" in self.context_modes
        ):
            blockers.append(
                f"uncontrolled_cache_mode:{self.adapter.server_kind} cannot enforce per-request cold_context vs "
                "repeated_context cache clearing; use llama_cpp (`cache_prompt`) or single `uncontrolled_cache` mode."
            )

        return {
            "ready_for_untrusted_live": len(blockers) == 0,
            "blockers": blockers,
            "sandbox_capabilities": sbx_caps,
            "axl_capabilities": axl_caps,
            "surface_resolution": surface_resolution,
            "server_metadata": server_meta,
        }

    def build_manifest(
        self,
        *,
        experiment_id: str,
        tasks: list[dict[str, Any]],
        corpus_path: str,
        corpus_sha256: str,
        holdout_source: str,
        holdout_sha256: str | None,
        partition: str,
        preflight_info: dict[str, Any],
        execution_status: str,
        notes: str = "",
    ) -> ExperimentManifest:
        axl_caps = preflight_info["axl_capabilities"]
        srv_meta = preflight_info["server_metadata"]
        return ExperimentManifest(
            experiment_id=experiment_id,
            schema=3,
            execution_status=execution_status,
            created_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            corpus_path=corpus_path,
            corpus_sha256=corpus_sha256,
            holdout_source=holdout_source,
            holdout_sha256=holdout_sha256,
            partition=partition,
            variants=list(self.variants),
            models=[
                {
                    "provider": self.adapter.provider_name,
                    "server_kind": self.adapter.server_kind,
                    "base_url": self.adapter.base_url,
                    "model_id": self.adapter.model_id,
                    "requires_paid_approval": False,
                }
            ],
            model_revisions={self.adapter.model_id: srv_meta},
            axl_cli_version=axl_caps.get("raw_version"),
            discovered_surfaces=axl_caps.get("surfaces", []),
            sandbox_capabilities=preflight_info["sandbox_capabilities"],
            context_modes=list(self.context_modes),
            familiarity_condition=self.familiarity_condition,
            replicas=self.replicas,
            max_attempts=self.max_attempts,
            temperature=self.temperature,
            top_p=self.top_p,
            max_output_tokens=self.max_output_tokens,
            random_seed=self.random_seed,
            bootstrap_resamples=self.bootstrap_resamples,
            bootstrap_seed=self.random_seed,
            confidence_level=0.95,
            timeout_seconds=int(self.adapter.timeout_s),
            require_os_container_sandbox=self.require_approved_sandbox,
            paid_api_calls_executed=False,
            notes=notes or f"Local OpenAI-compatible benchmark manifest ({len(tasks)} tasks).",
        )

    def run(
        self,
        *,
        experiment_id: str,
        tasks: list[dict[str, Any]],
        out_dir: Path,
        corpus_path: str = "external_or_in_memory",
        corpus_sha256: str = "",
        holdout_source: str = "public_regression_only",
        holdout_sha256: str | None = None,
        partition: str = "eval_private_holdout",
        plan_only: bool = False,
    ) -> dict[str, Any]:
        """
        Execute (or emit plan-only manifest for) a local-model benchmark experiment.
        FAILS CLOSED via `SandboxEnforcementError` if `require_approved_sandbox=True` and
        the host does not provide approved Linux kernel isolation (`bwrap+prlimit`).
        """
        preflight_info = self.preflight(probe_server=not plan_only)
        sbx_caps = preflight_info["sandbox_capabilities"]

        if not plan_only and self.require_approved_sandbox and not sbx_caps["approved_for_untrusted_live"]:
            raise SandboxEnforcementError(
                "Refusing to execute untrusted generated code without approved Linux kernel isolation "
                f"(detected backend={sbx_caps['backend']!r}; {sbx_caps['limitations']}). "
                "Run inside Linux/WSL2 with bubblewrap (`bwrap --unshare-all`) + `prlimit`."
            )
        if not plan_only and preflight_info["blockers"]:
            raise RuntimeError(
                "PREFLIGHT_FAILED: refusing live execution with unresolved blockers: "
                + "; ".join(preflight_info["blockers"])
            )

        out_dir.mkdir(parents=True, exist_ok=True)
        manifest = self.build_manifest(
            experiment_id=experiment_id,
            tasks=tasks,
            corpus_path=corpus_path,
            corpus_sha256=corpus_sha256 or sha256_text(json.dumps(tasks, sort_keys=True, ensure_ascii=False)),
            holdout_source=holdout_source,
            holdout_sha256=holdout_sha256,
            partition=partition,
            preflight_info=preflight_info,
            execution_status=(
                ExecutionStatus.UNEXECUTED_PENDING_APPROVAL.value
                if plan_only
                else ExecutionStatus.LIVE_MEASURED.value
            ),
        )
        manifest_path = out_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        if plan_only:
            return {
                "plan_only": True,
                "manifest_path": str(manifest_path),
                "preflight": preflight_info,
                "summary": None,
            }

        prev_axl_env = os.environ.get("AXL_BIN")
        if self.axl_bin:
            os.environ["AXL_BIN"] = self.axl_bin

        guides = self.system_guides if self.system_guides is not None else _load_system_guides()
        rng = random.Random(self.random_seed)
        records: list[dict[str, Any]] = []
        srv_digest = (preflight_info["server_metadata"] or {}).get("model_digest")

        try:
            for ctx_mode in self.context_modes:
                for replica in range(1, self.replicas + 1):
                    task_order = list(tasks)
                    rng.shuffle(task_order)
                    for task in task_order:
                        eval_override = None
                        if self.eval_seed is not None:
                            proc_vecs = generate_procedural_holdout_vectors(task["id"], seed=self.eval_seed, count=8)
                            if proc_vecs:
                                eval_override = proc_vecs

                        variant_order = list(self.variants)
                        rng.shuffle(variant_order)
                        for variant in variant_order:
                            sys_prompt = guides.get(variant, DEFAULT_SYSTEM_GUIDES["infija"])
                            feedback: str | None = None
                            prev_src: str | None = None
                            for attempt in range(1, self.max_attempts + 1):
                                user_prompt = build_task_prompt(
                                    task, variant, feedback=feedback, prev_source=prev_src
                                )
                                resp = self.adapter.generate(
                                    system_prompt=sys_prompt,
                                    user_prompt=user_prompt,
                                    temperature=self.temperature,
                                    top_p=self.top_p,
                                    max_output_tokens=self.max_output_tokens,
                                    context_mode=ctx_mode,
                                    paid_approved=False,
                                    metadata={
                                        "task_id": task["id"],
                                        "variant": variant,
                                        "replica": replica,
                                        "attempt": attempt,
                                    },
                                )
                                extracted = extract_code_from_response(resp.text)
                                if resp.infra_error or extracted is None:
                                    rec = AttemptRecord(
                                        experiment_id=experiment_id,
                                        execution_status=ExecutionStatus.LIVE_MEASURED.value,
                                        provider=f"{self.adapter.provider_name}:{self.adapter.server_kind}",
                                        model=self.adapter.model_id,
                                        task_id=task["id"],
                                        category=task["category"],
                                        variant=variant,
                                        context_mode=ctx_mode,
                                        familiarity_condition=self.familiarity_condition,
                                        replica=replica,
                                        attempt=attempt,
                                        prompt_sha256=sha256_text(sys_prompt + "\n" + user_prompt),
                                        response_sha256=None,
                                        extracted_source=None,
                                        input_tokens=resp.input_tokens,
                                        cached_input_tokens=resp.cached_input_tokens,
                                        output_tokens=resp.output_tokens,
                                        reasoning_tokens=resp.reasoning_tokens,
                                        ttft_ms=resp.ttft_ms,
                                        latency_ms=resp.latency_ms,
                                        validation_ms=None,
                                        syntax_valid=None,
                                        semantic_valid=None,
                                        public_tests_passed=None,
                                        hidden_tests_passed=None,
                                        diagnostic_phase="infrastructure",
                                        diagnostic_code="LLM_INFRA_ERROR",
                                        cost_usd=None,
                                        sandbox_backend=sbx_caps["backend"],
                                        outcome_category="infrastructure_error",
                                        fuel_used_total=None,
                                        model_revision=str(srv_digest) if srv_digest else None,
                                        truncated=resp.truncated,
                                        timed_out=resp.timed_out,
                                        infra_error=resp.infra_error,
                                    )
                                    records.append(rec.to_dict())
                                    break

                                ver = verify_candidate(
                                    extracted,
                                    variant,
                                    task,
                                    sandbox_cfg=self.sandbox_cfg,
                                    eval_vectors_override=eval_override,
                                )
                                cost = self.adapter.rate_card.compute_cost_usd(
                                    resp.input_tokens,
                                    resp.cached_input_tokens,
                                    resp.output_tokens,
                                    resp.reasoning_tokens,
                                )
                                rec = AttemptRecord(
                                    experiment_id=experiment_id,
                                    execution_status=ExecutionStatus.LIVE_MEASURED.value,
                                    provider=f"{self.adapter.provider_name}:{self.adapter.server_kind}",
                                    model=self.adapter.model_id,
                                    task_id=task["id"],
                                    category=task["category"],
                                    variant=variant,
                                    context_mode=ctx_mode,
                                    familiarity_condition=self.familiarity_condition,
                                    replica=replica,
                                    attempt=attempt,
                                    prompt_sha256=sha256_text(sys_prompt + "\n" + user_prompt),
                                    response_sha256=sha256_text(resp.text or ""),
                                    extracted_source=extracted,
                                    input_tokens=resp.input_tokens,
                                    cached_input_tokens=resp.cached_input_tokens,
                                    output_tokens=resp.output_tokens,
                                    reasoning_tokens=resp.reasoning_tokens,
                                    ttft_ms=resp.ttft_ms,
                                    latency_ms=resp.latency_ms,
                                    validation_ms=ver.validation_ms,
                                    syntax_valid=ver.syntax_valid,
                                    semantic_valid=ver.semantic_valid,
                                    public_tests_passed=ver.public_tests_passed,
                                    hidden_tests_passed=ver.hidden_tests_passed,
                                    diagnostic_phase=ver.diagnostic_phase,
                                    diagnostic_code=ver.diagnostic_code,
                                    cost_usd=cost,
                                    sandbox_backend=ver.sandbox_backend,
                                    outcome_category=ver.outcome_category,
                                    fuel_used_total=ver.fuel_used_total,
                                    model_revision=str(srv_digest) if srv_digest else None,
                                    truncated=resp.truncated,
                                    timed_out=bool(resp.timed_out or ver.timed_out),
                                    infra_error=(
                                        (ver.public_feedback or ver.diagnostic_code or "verifier_infrastructure_error")
                                        if ver.outcome_category == "infrastructure_error"
                                        else None
                                    ),
                                )
                                records.append(rec.to_dict())

                                # Stop retrying on pass, unsupported surface, or infrastructure failure
                                if ver.public_tests_passed is True or ver.outcome_category in {
                                    "unsupported_surface",
                                    "infrastructure_error",
                                    "unmeasured",
                                }:
                                    break
                                feedback = ver.public_feedback or f"{ver.diagnostic_phase}:{ver.diagnostic_code}"
                                prev_src = extracted
        finally:
            if prev_axl_env is None:
                os.environ.pop("AXL_BIN", None)
            else:
                os.environ["AXL_BIN"] = prev_axl_env

        ledger_path = out_dir / "ledger.jsonl"
        ledger_path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + ("\n" if records else ""),
            encoding="utf-8",
        )
        summary = aggregate_attempts(records)
        summary["experiment_id"] = experiment_id
        summary["manifest_sha256"] = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        summary_path = out_dir / "summary.json"
        summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return {
            "plan_only": False,
            "manifest_path": str(manifest_path),
            "ledger_path": str(ledger_path),
            "summary_path": str(summary_path),
            "preflight": preflight_info,
            "summary": summary,
        }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="AXL Phase 2B Local OpenAI-Compatible Benchmark Runner (Ollama / llama.cpp)."
    )
    parser.add_argument("--server-kind", choices=["ollama", "llama_cpp", "vllm", "generic"], default="ollama")
    parser.add_argument("--base-url", default=None, help="Local OpenAI-compatible base URL (default per server-kind)")
    parser.add_argument("--model", required=True, help="Local model identifier (e.g. qwen2.5-coder:7b)")
    parser.add_argument("--variants", nargs="+", default=["infija", "exp04_type_inferred", "exp05_tokenizer_aware_ops", "exp07_fixed_arity_prefix", "arbol", "python", "rust"])
    parser.add_argument("--holdout-file", default=None, help="External private holdout JSON path (outside public repo)")
    parser.add_argument("--eval-seed", type=int, default=None, help="Optional private procedural vector seed")
    parser.add_argument("--replicas", type=int, default=3)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20260101)
    parser.add_argument("--experiment-id", default="axl-phase2b-local-plan")
    parser.add_argument("--out-dir", required=True, help="Directory for manifest.json, ledger.jsonl, summary.json")
    parser.add_argument("--preflight-only", action="store_true", help="Probe sandbox, AXL CLI surfaces, and server metadata only")
    parser.add_argument("--execute-live", action="store_true", help="Explicitly authorize live local-model execution (default: plan-only)")
    args = parser.parse_args()

    adapter = LocalOpenAICompatibleAdapter(
        model_id=args.model,
        base_url=args.base_url,
        server_kind=args.server_kind,
        seed=args.seed,
    )
    runner = LocalBenchmarkRunner(
        adapter=adapter,
        variants=args.variants,
        replicas=args.replicas,
        max_attempts=args.max_attempts,
        random_seed=args.seed,
        eval_seed=args.eval_seed,
        require_approved_sandbox=True,
    )
    if args.preflight_only:
        print(json.dumps(runner.preflight(probe_server=True), indent=2, ensure_ascii=False))
        return 0

    holdout_bundle, holdout_sha = load_external_holdout(args.holdout_file)
    if holdout_bundle is not None:
        tasks = holdout_bundle.get("generation_tasks", holdout_bundle.get("tasks", []))
        holdout_src = "external_private_holdout"
        partition = "eval_private_holdout"
    else:
        corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
        tasks = [t for t in corpus["tasks"] if t["status"] == "executable_v0_1"]
        holdout_src = "public_regression_only_not_confidential_holdout"
        partition = "public_regression"

    result = runner.run(
        experiment_id=args.experiment_id,
        tasks=tasks,
        out_dir=Path(args.out_dir),
        corpus_path=str(CORPUS_PATH.relative_to(REPO_ROOT)),
        holdout_source=holdout_src,
        holdout_sha256=holdout_sha,
        partition=partition,
        plan_only=not args.execute_live,
    )
    print(json.dumps({"plan_only": result["plan_only"], "manifest_path": result["manifest_path"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
