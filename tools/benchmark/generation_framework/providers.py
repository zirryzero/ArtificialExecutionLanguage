"""
Provider-independent model adapters with strict paid-API safety guardrails.

Supports:
- OpenAI (GPT family) — guarded; refuses paid API calls without explicit opt-in
- Google Gemini — guarded; refuses paid API calls without explicit opt-in
- Anthropic Claude — guarded; refuses paid API calls without explicit opt-in
- Local OpenAI-compatible HTTP endpoint (Ollama, vLLM, llama.cpp) — zero API cost
- SimulatedDryRunAdapter — deterministic pipeline verification tagged `simulated_dry_run`
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from typing import Any

from .schemas import ExecutionStatus, ModelRateCard


class PaidApiBlockedError(RuntimeError):
    """Raised whenever a paid API call is attempted without explicit approval."""


@dataclass
class GenerationResponse:
    text: str | None
    input_tokens: int | None
    cached_input_tokens: int | None
    output_tokens: int | None
    ttft_ms: float | None
    latency_ms: float | None
    truncated: bool | None
    timed_out: bool | None
    infra_error: str | None
    execution_status: str


class ModelProviderAdapter:
    provider_name: str = "abstract"
    requires_paid_approval: bool = True

    def __init__(self, model_id: str, rate_card: ModelRateCard | None = None) -> None:
        self.model_id = model_id
        self.rate_card = rate_card or ModelRateCard(
            provider=self.provider_name,
            model_id=model_id,
            pricing_date=None,
            input_usd_per_1m=None,
            cached_input_usd_per_1m=None,
            output_usd_per_1m=None,
        )

    def _assert_paid_approved(self, paid_approved: bool) -> None:
        if self.requires_paid_approval:
            env_ok = os.environ.get("AXL_ALLOW_PAID_API") == "1"
            if not (paid_approved and env_ok):
                raise PaidApiBlockedError(
                    f"Blocked paid API call to {self.provider_name}/{self.model_id}. "
                    "Paid calls require BOTH explicit CLI approval and AXL_ALLOW_PAID_API=1."
                )

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        top_p: float,
        max_output_tokens: int,
        context_mode: str,
        paid_approved: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> GenerationResponse:
        raise NotImplementedError


class GuardedRemoteProviderAdapter(ModelProviderAdapter):
    """Base adapter for GPT, Gemini, and Claude remote APIs (unexecuted without explicit approval)."""

    requires_paid_approval = True

    def __init__(self, provider_name: str, model_id: str, env_key: str, rate_card: ModelRateCard | None = None) -> None:
        self.provider_name = provider_name
        self.env_key = env_key
        super().__init__(model_id=model_id, rate_card=rate_card)

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        top_p: float,
        max_output_tokens: int,
        context_mode: str,
        paid_approved: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> GenerationResponse:
        self._assert_paid_approved(paid_approved)
        api_key = os.environ.get(self.env_key)
        if not api_key:
            return GenerationResponse(
                text=None,
                input_tokens=None,
                cached_input_tokens=None,
                output_tokens=None,
                ttft_ms=None,
                latency_ms=None,
                truncated=None,
                timed_out=None,
                infra_error=f"Missing environment variable {self.env_key}",
                execution_status=ExecutionStatus.UNEXECUTED_PENDING_APPROVAL.value,
            )
        # Provider SDK call intentionally omitted from Phase 1 offline research commit;
        # Phase 2 runner binds official SDKs (openai / google-genai / anthropic) here after budget approval.
        return GenerationResponse(
            text=None,
            input_tokens=None,
            cached_input_tokens=None,
            output_tokens=None,
            ttft_ms=None,
            latency_ms=None,
            truncated=None,
            timed_out=None,
            infra_error="Remote SDK execution deferred until Phase 2 budget sign-off.",
            execution_status=ExecutionStatus.UNEXECUTED_PENDING_APPROVAL.value,
        )


class LocalOpenAICompatibleAdapter(ModelProviderAdapter):
    """Zero-API-cost adapter for local inference servers (Ollama, vLLM, llama.cpp)."""

    provider_name = "local_openai_compat"
    requires_paid_approval = False

    def __init__(self, model_id: str, base_url: str = "http://127.0.0.1:11434/v1") -> None:
        self.base_url = base_url.rstrip("/")
        super().__init__(
            model_id=model_id,
            rate_card=ModelRateCard(
                provider=self.provider_name,
                model_id=model_id,
                pricing_date=None,
                input_usd_per_1m=0.0,
                cached_input_usd_per_1m=0.0,
                output_usd_per_1m=0.0,
            ),
        )

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        top_p: float,
        max_output_tokens: int,
        context_mode: str,
        paid_approved: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> GenerationResponse:
        import json
        import time
        import urllib.request

        body = json.dumps(
            {
                "model": self.model_id,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": temperature,
                "top_p": top_p,
                "max_tokens": max_output_tokens,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            choice = data["choices"][0]
            usage = data.get("usage") or {}
            return GenerationResponse(
                text=choice["message"]["content"],
                input_tokens=usage.get("prompt_tokens"),
                cached_input_tokens=None,
                output_tokens=usage.get("completion_tokens"),
                ttft_ms=None,
                latency_ms=round(elapsed_ms, 2),
                truncated=choice.get("finish_reason") == "length",
                timed_out=False,
                infra_error=None,
                execution_status=ExecutionStatus.LIVE_MEASURED.value,
            )
        except Exception as exc:
            return GenerationResponse(
                text=None,
                input_tokens=None,
                cached_input_tokens=None,
                output_tokens=None,
                ttft_ms=None,
                latency_ms=None,
                truncated=None,
                timed_out=False,
                infra_error=f"Local server unreachable: {exc}",
                execution_status=ExecutionStatus.UNEXECUTED_PENDING_APPROVAL.value,
            )


class SimulatedDryRunAdapter(ModelProviderAdapter):
    """
    Deterministic zero-cost harness verification adapter.

    ALWAYS tags outputs as `simulated_dry_run`. Simulates realistic retry paths
    (including intentional attempt-1 syntax/semantic faults on a deterministic subset)
    solely to test the benchmark harness, verifier loop, JSONL ledger, and bootstrap CI math.
    NEVER used as evidence of real LLM performance.
    """

    provider_name = "simulated_dry_run"
    requires_paid_approval = False

    def __init__(self, reference_sources: dict[tuple[str, str], str], token_counter: Any) -> None:
        super().__init__(
            model_id="sim-harness-verifier-v1",
            rate_card=ModelRateCard(
                provider=self.provider_name,
                model_id="sim-harness-verifier-v1",
                pricing_date=None,
                input_usd_per_1m=None,
                cached_input_usd_per_1m=None,
                output_usd_per_1m=None,
            ),
        )
        self.reference_sources = reference_sources
        self.token_counter = token_counter

    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        top_p: float,
        max_output_tokens: int,
        context_mode: str,
        paid_approved: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> GenerationResponse:
        meta = metadata or {}
        task_id = meta["task_id"]
        variant = meta["variant"]
        attempt = meta["attempt"]
        ref_src = self.reference_sources[(task_id, variant)]

        # Deterministic hash injects a synthetic syntax error on ~20% of attempt 1 calls to exercise repair loop
        h = int(hashlib.sha256(f"{task_id}:{variant}".encode("utf-8")).hexdigest()[:8], 16)
        if attempt == 1 and (h % 5 == 0):
            if variant == "python":
                emitted = "def broken(:"
            elif variant == "rust":
                emitted = "fn broken( { }"
            else:
                emitted = "broken(="
        else:
            emitted = ref_src

        sys_tok = self.token_counter(system_prompt)
        usr_tok = self.token_counter(user_prompt)
        out_tok = self.token_counter(emitted)
        cached = sys_tok if context_mode == "repeated_context" else 0
        return GenerationResponse(
            text=emitted,
            input_tokens=sys_tok + usr_tok,
            cached_input_tokens=cached,
            output_tokens=out_tok,
            ttft_ms=None,  # Explicitly null: simulated dry-run does not measure real model latency!
            latency_ms=None,
            truncated=False,
            timed_out=False,
            infra_error=None,
            execution_status=ExecutionStatus.SIMULATED_DRY_RUN.value,
        )


def create_default_registry() -> dict[str, ModelProviderAdapter]:
    """Registry of planned Phase 2 provider adapters (none execute paid calls without explicit approval)."""
    return {
        "openai:gpt-4o": GuardedRemoteProviderAdapter("openai", "gpt-4o", "OPENAI_API_KEY"),
        "google:gemini-2.5-pro": GuardedRemoteProviderAdapter("google", "gemini-2.5-pro", "GEMINI_API_KEY"),
        "anthropic:claude-sonnet": GuardedRemoteProviderAdapter("anthropic", "claude-sonnet", "ANTHROPIC_API_KEY"),
        "local:qwen2.5-coder": LocalOpenAICompatibleAdapter("qwen2.5-coder:7b"),
    }
