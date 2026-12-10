"""
Provider-independent model adapters with strict paid-API safety guardrails.

SDK INTEGRATION STATUS (Phase 1B disclosure):
- `openai:gpt-4o`:           UNFINISHED SDK STUB (requires `openai` SDK binding in Phase 2 + explicit budget approval).
- `google:gemini-2.5-pro`:   UNFINISHED SDK STUB (requires `google-genai` SDK binding in Phase 2 + explicit budget approval).
- `anthropic:claude-sonnet`: UNFINISHED SDK STUB (requires `anthropic` SDK binding in Phase 2 + explicit budget approval).
- `local:qwen2.5-coder`:     IMPLEMENTED HTTP client for local OpenAI-compatible servers (Ollama/vLLM/llama.cpp; zero API cost).
- `simulated_dry_run`:       IMPLEMENTED deterministic pipeline tester (NEVER live LLM evidence).

Paid calls are strictly blocked unless BOTH CLI `--approve-paid-api` AND env `AXL_ALLOW_PAID_API=1` are set.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from typing import Any

from .schemas import ExecutionStatus, ModelRateCard


class PaidApiBlockedError(RuntimeError):
    """Raised whenever a paid API call is attempted without explicit human approval."""


@dataclass
class GenerationResponse:
    text: str | None
    input_tokens: int | None
    cached_input_tokens: int | None
    output_tokens: int | None
    reasoning_tokens: int | None
    ttft_ms: float | None
    latency_ms: float | None
    truncated: bool | None
    timed_out: bool | None
    infra_error: str | None
    execution_status: str


class ModelProviderAdapter:
    provider_name: str = "abstract"
    requires_paid_approval: bool = True
    sdk_integration_status: str = "abstract"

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
                    "Paid calls require BOTH explicit CLI approval (--approve-paid-api) AND AXL_ALLOW_PAID_API=1."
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
    """
    Guarded stub adapter for GPT, Gemini, and Claude remote APIs.
    Intentionally unimplemented SDK transport in Phase 1B: raises PaidApiBlockedError without
    dual approval, and NotImplementedError even if approved until Phase 2 binds official SDKs.
    """

    requires_paid_approval = True
    sdk_integration_status = "unfinished_sdk_stub_phase2"

    def __init__(
        self,
        provider_name: str,
        model_id: str,
        env_key: str,
        planned_sdk_package: str,
        rate_card: ModelRateCard | None = None,
    ) -> None:
        self.provider_name = provider_name
        self.env_key = env_key
        self.planned_sdk_package = planned_sdk_package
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
        raise NotImplementedError(
            f"Remote SDK adapter for {self.provider_name}/{self.model_id} (planned package `{self.planned_sdk_package}`) "
            "is intentionally unfinished in Phase 1B and deferred until Phase 2 budget sign-off and Codex `axl run` readiness."
        )


class LocalOpenAICompatibleAdapter(ModelProviderAdapter):
    """Zero-API-cost HTTP adapter for local inference servers (Ollama, vLLM, llama.cpp)."""

    provider_name = "local_openai_compat"
    requires_paid_approval = False
    sdk_integration_status = "implemented_local_http"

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
            comp_details = usage.get("completion_tokens_details") or {}
            return GenerationResponse(
                text=choice["message"]["content"],
                input_tokens=usage.get("prompt_tokens"),
                cached_input_tokens=(usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
                output_tokens=usage.get("completion_tokens"),
                reasoning_tokens=comp_details.get("reasoning_tokens"),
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
                reasoning_tokens=None,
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

    ALWAYS tags outputs as `simulated_dry_run` and leaves latency, reasoning_tokens, and cost_usd as `None`.
    NEVER used as evidence of real LLM performance.
    """

    provider_name = "simulated_dry_run"
    requires_paid_approval = False
    sdk_integration_status = "implemented_deterministic_simulator"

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
            reasoning_tokens=None,
            ttft_ms=None,
            latency_ms=None,
            truncated=False,
            timed_out=False,
            infra_error=None,
            execution_status=ExecutionStatus.SIMULATED_DRY_RUN.value,
        )


def create_default_registry() -> dict[str, ModelProviderAdapter]:
    """Registry of planned Phase 2 provider adapters with explicit SDK integration status."""
    return {
        "openai:gpt-4o": GuardedRemoteProviderAdapter("openai", "gpt-4o", "OPENAI_API_KEY", "openai"),
        "google:gemini-2.5-pro": GuardedRemoteProviderAdapter("google", "gemini-2.5-pro", "GEMINI_API_KEY", "google-genai"),
        "anthropic:claude-sonnet": GuardedRemoteProviderAdapter("anthropic", "claude-sonnet", "ANTHROPIC_API_KEY", "anthropic"),
        "local:qwen2.5-coder": LocalOpenAICompatibleAdapter("qwen2.5-coder:7b"),
    }
