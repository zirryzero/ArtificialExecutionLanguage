"""
Data schemas for AXL provider-independent generation benchmark experiments.

Follows docs/plan.md experimental protocol, Phase 1B Lead Architect review, and AGENTS.md rules:
- Explicitly separates fixed-corpus, simulated dry-runs, unexecuted plans, and live model generations.
- Separates output code tokens, input tokens (cached/uncached), reasoning tokens, and retry tokens.
- Uses JSON `null` (`None`) for every unmeasured metric.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class ExecutionStatus(str, Enum):
    IMPLEMENTED_FIXED_CORPUS = "implemented_fixed_corpus"
    SIMULATED_DRY_RUN = "simulated_dry_run"
    LIVE_MEASURED = "live_measured"
    UNEXECUTED_PENDING_APPROVAL = "unexecuted_pending_approval"


class ContextMode(str, Enum):
    COLD_CONTEXT = "cold_context"
    REPEATED_CONTEXT = "repeated_context"
    UNCONTROLLED_CACHE = "uncontrolled_cache"


class FamiliarityCondition(str, Enum):
    C0_NATURAL_BASELINE = "C0_natural_baseline"
    C1_FEWSHOT_CALIBRATED = "C1_fewshot_calibrated"
    C2_REPEATED_CACHED = "C2_repeated_cached"
    C3_FAMILIARITY_CONTROLLED = "C3_familiarity_controlled"


@dataclass(frozen=True)
class ModelRateCard:
    """Dated pricing (USD per 1M tokens) for cost estimation; null/None when local or unknown."""
    provider: str
    model_id: str
    pricing_date: str | None
    input_usd_per_1m: float | None
    cached_input_usd_per_1m: float | None
    output_usd_per_1m: float | None

    def compute_cost_usd(
        self,
        input_tokens: int | None,
        cached_input_tokens: int | None,
        output_tokens: int | None,
        reasoning_tokens: int | None = None,
    ) -> float | None:
        if (
            self.input_usd_per_1m is None
            or self.output_usd_per_1m is None
            or input_tokens is None
            or output_tokens is None
        ):
            return None
        cached = cached_input_tokens or 0
        uncached = max(0, input_tokens - cached)
        cached_rate = self.cached_input_usd_per_1m if self.cached_input_usd_per_1m is not None else self.input_usd_per_1m
        # OpenAI-compatible `output_tokens` (`completion_tokens`) ALREADY includes
        # `completion_tokens_details.reasoning_tokens` — never add reasoning_tokens twice.
        billed_out = output_tokens
        return (
            (uncached / 1_000_000.0) * self.input_usd_per_1m
            + (cached / 1_000_000.0) * cached_rate
            + (billed_out / 1_000_000.0) * self.output_usd_per_1m
        )


@dataclass
class ExperimentManifest:
    experiment_id: str
    schema: int = 3
    execution_status: str = ExecutionStatus.UNEXECUTED_PENDING_APPROVAL.value
    created_utc: str = ""
    corpus_path: str = "benchmarks/phase1/corpus_phase1.json"
    corpus_sha256: str = ""
    holdout_source: str = "external_private_holdout_required"
    holdout_sha256: str | None = None
    partition: str = "eval_private_holdout"
    variants: list[str] = field(default_factory=list)
    models: list[dict[str, Any]] = field(default_factory=list)
    model_revisions: dict[str, Any] = field(default_factory=dict)
    axl_cli_version: str | None = None
    discovered_surfaces: list[str] = field(default_factory=list)
    sandbox_capabilities: dict[str, Any] = field(default_factory=dict)
    context_modes: list[str] = field(default_factory=lambda: [ContextMode.COLD_CONTEXT.value, ContextMode.REPEATED_CONTEXT.value])
    familiarity_condition: str = FamiliarityCondition.C0_NATURAL_BASELINE.value
    replicas: int = 5
    max_attempts: int = 3
    temperature: float = 0.0
    top_p: float = 1.0
    max_output_tokens: int = 1024
    random_seed: int = 20260101
    bootstrap_resamples: int = 10_000
    bootstrap_seed: int = 20260101
    confidence_level: float = 0.95
    timeout_seconds: int = 60
    require_os_container_sandbox: bool = True
    paid_api_calls_executed: bool = False
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AttemptRecord:
    """Single JSONL attempt record separating output, input, cached, reasoning, and retry costs."""
    experiment_id: str
    execution_status: str
    provider: str
    model: str
    task_id: str
    category: str
    variant: str
    context_mode: str
    familiarity_condition: str
    replica: int
    attempt: int
    prompt_sha256: str
    response_sha256: str | None
    extracted_source: str | None
    input_tokens: int | None
    cached_input_tokens: int | None
    output_tokens: int | None
    reasoning_tokens: int | None
    ttft_ms: float | None
    latency_ms: float | None
    validation_ms: float | None
    syntax_valid: bool | None
    semantic_valid: bool | None
    public_tests_passed: bool | None
    hidden_tests_passed: bool | None
    diagnostic_phase: str | None
    diagnostic_code: str | None
    cost_usd: float | None
    sandbox_backend: str | None = None
    outcome_category: str | None = None
    fuel_used_total: int | None = None
    model_revision: str | None = None
    truncated: bool | None = None
    timed_out: bool | None = None
    infra_error: str | None = None
    base_revision: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
