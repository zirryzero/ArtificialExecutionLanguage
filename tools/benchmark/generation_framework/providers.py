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
    """
    Zero-API-cost HTTP adapter for local OpenAI-compatible inference servers:
    - Ollama (`http://127.0.0.1:11434/v1` + `/api/show` revision/digest probe)
    - llama.cpp `llama-server` (`http://127.0.0.1:8080/v1` + `/props` metadata & `timings.cache_n`)
    - Generic OpenAI-compatible local servers (vLLM, LM Studio, LiteLLM local proxy)

    Safety guardrails:
    - Enforces loopback/private local URL check by default (`allow_non_loopback=False`) so a
      local benchmark run can NEVER accidentally hit a remote paid API endpoint!
    - Supports both streaming SSE (measuring real `ttft_ms`) and non-streaming JSON.
    - Leaves every unavailable metric strictly `None` (`null`), never fabricating cached/reasoning counts.
    """

    provider_name = "local_openai_compat"
    requires_paid_approval = False
    sdk_integration_status = "implemented_local_http"

    DEFAULT_ENDPOINTS: dict[str, str] = {
        "ollama": "http://127.0.0.1:11434/v1",
        "llama_cpp": "http://127.0.0.1:8080/v1",
        "vllm": "http://127.0.0.1:8000/v1",
        "generic": "http://127.0.0.1:8080/v1",
    }

    def __init__(
        self,
        model_id: str,
        base_url: str | None = None,
        *,
        server_kind: str = "ollama",
        timeout_s: float = 120.0,
        stream: bool = True,
        seed: int | None = 20260101,
        extra_body: dict[str, Any] | None = None,
        allow_non_loopback: bool = False,
    ) -> None:
        self.server_kind = server_kind
        resolved_url = (base_url or self.DEFAULT_ENDPOINTS.get(server_kind, "http://127.0.0.1:11434/v1")).rstrip("/")
        if not allow_non_loopback and not self._is_local_url(resolved_url):
            raise PaidApiBlockedError(
                f"Refusing non-loopback endpoint {resolved_url!r} in LocalOpenAICompatibleAdapter. "
                "Local runner is restricted to loopback/WSL-host local inference endpoints."
            )
        self.base_url = resolved_url
        self.timeout_s = timeout_s
        self.stream = stream
        self.seed = seed
        self.extra_body = dict(extra_body or {})
        self.model_revision: dict[str, Any] | None = None
        super().__init__(
            model_id=model_id,
            rate_card=ModelRateCard(
                provider=f"{self.provider_name}:{server_kind}",
                model_id=model_id,
                pricing_date=None,
                input_usd_per_1m=0.0,
                cached_input_usd_per_1m=0.0,
                output_usd_per_1m=0.0,
            ),
        )

    @staticmethod
    def _is_local_url(url: str) -> bool:
        import ipaddress
        import urllib.parse

        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            return False
        host = (parsed.hostname or "").lower()
        if host in {"localhost", "host.docker.internal"}:
            return True
        try:
            ip = ipaddress.ip_address(host)
            return ip.is_loopback or ip.is_private
        except ValueError:
            return False

    def _root_url(self) -> str:
        return self.base_url[:-3] if self.base_url.endswith("/v1") else self.base_url

    def probe_server_metadata(self, timeout_s: float = 5.0) -> dict[str, Any]:
        """
        Inspect live local server health and exact model revision metadata (digest, quantization,
        parameter count, context window, server build) without running any generation.
        """
        import json
        import urllib.request

        meta: dict[str, Any] = {
            "server_kind": self.server_kind,
            "base_url": self.base_url,
            "model_id": self.model_id,
            "reachable": False,
            "available_models": [],
            "model_digest": None,
            "quantization": None,
            "parameter_size": None,
            "context_length": None,
            "gpu_layers": None,
            "server_build": None,
            "model_available": False,
            "supports_explicit_cache_control": self.server_kind == "llama_cpp",
            "cache_control_mode": (
                "explicit_per_request_cache_prompt"
                if self.server_kind == "llama_cpp"
                else "uncontrolled_server_managed"
            ),
            "probe_error": None,
        }
        try:
            req = urllib.request.Request(f"{self.base_url}/models", method="GET")
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            meta["reachable"] = True
            models = data.get("data") or []
            meta["available_models"] = [m.get("id") for m in models if isinstance(m, dict) and m.get("id")]
            meta["model_available"] = self.model_id in meta["available_models"]
            for m in models:
                if isinstance(m, dict) and m.get("id") == self.model_id:
                    if m.get("meta") and isinstance(m["meta"], dict):
                        meta["context_length"] = m["meta"].get("n_ctx_train")
                    if m.get("created") is not None:
                        meta["server_build"] = str(m.get("owned_by") or self.server_kind)
        except Exception as exc:
            meta["probe_error"] = f"GET /models failed: {exc}"
            self.model_revision = meta
            return meta

        root = self._root_url()
        # Ollama-specific exact digest & GGUF quantization metadata via POST /api/show
        if self.server_kind == "ollama":
            try:
                body = json.dumps({"name": self.model_id}).encode("utf-8")
                req = urllib.request.Request(
                    f"{root}/api/show",
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                    info = json.loads(resp.read().decode("utf-8"))
                details = info.get("details") or {}
                meta["quantization"] = details.get("quantization_level")
                meta["parameter_size"] = details.get("parameter_size")
                meta["model_digest"] = info.get("digest") or info.get("model_info", {}).get("general.file_type")
                mod_info = info.get("model_info") or {}
                for k, v in mod_info.items():
                    if k.endswith(".context_length") and isinstance(v, int):
                        meta["context_length"] = v
                        break
                if info.get("parameters"):
                    meta["server_parameters"] = str(info["parameters"])
            except Exception as exc:
                meta["probe_error"] = f"POST /api/show failed: {exc}"
        # llama.cpp server-specific metadata via GET /props (genuine cache_prompt & GGUF metadata)
        elif self.server_kind == "llama_cpp":
            try:
                req = urllib.request.Request(f"{root}/props", method="GET")
                with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                    props = json.loads(resp.read().decode("utf-8"))
                meta["server_build"] = props.get("build_info")
                gen_set = props.get("default_generation_settings") or {}
                meta["context_length"] = gen_set.get("n_ctx") or props.get("n_ctx")
                if props.get("n_gpu_layers") is not None:
                    meta["gpu_layers"] = props.get("n_gpu_layers")
                model_path_str = props.get("model_path")
                if model_path_str:
                    meta["model_path"] = str(model_path_str)
                    # Extract quantization tag from GGUF filename if present (e.g., Q4_K_M, Q5_K_M, Q8_0)
                    import re as _re
                    qm = _re.search(r"(Q\d+_[A-Z0-9_]+|F16|BF16|IQ\d+_[A-Z]+)", str(model_path_str), _re.IGNORECASE)
                    if qm:
                        meta["quantization"] = qm.group(1).upper()
                    # Prefer explicit server digest if exposed; otherwise keep path identity
                    meta["model_digest"] = props.get("model_sha256") or str(model_path_str)
                if not meta["available_models"] and model_path_str:
                    meta["model_available"] = True
            except Exception as exc:
                meta["probe_error"] = f"GET /props failed: {exc}"

        self.model_revision = meta
        return meta

    def _parse_usage_and_timings(self, payload: dict[str, Any]) -> tuple[int | None, int | None, int | None, int | None]:
        """
        Parse provider-reported token counts without ever estimating missing values or
        double-counting `reasoning_tokens`.

        Invariant: returned `out_tok` ALWAYS represents total completion tokens (including
        `reason_tok` when reported), verified against `usage.total_tokens` when present.
        """
        usage = payload.get("usage") or {}
        timings = payload.get("timings") or {}
        in_tok = usage.get("prompt_tokens")
        out_tok = usage.get("completion_tokens")
        total_tok = usage.get("total_tokens")
        prompt_details = usage.get("prompt_tokens_details") or {}
        cached_tok = prompt_details.get("cached_tokens")
        if cached_tok is None and isinstance(timings.get("cache_n"), int):
            cached_tok = timings["cache_n"]
        comp_details = usage.get("completion_tokens_details") or {}
        reason_tok = comp_details.get("reasoning_tokens")
        if in_tok is None and isinstance(timings.get("prompt_n"), int):
            in_tok = timings["prompt_n"] + (timings.get("cache_n") or 0)
        if out_tok is None and isinstance(timings.get("predicted_n"), int):
            out_tok = timings["predicted_n"]
        # Verify against total_tokens: if a non-OpenAI server reports reasoning_tokens
        # EXCLUDED from completion_tokens (`prompt + completion + reasoning == total`),
        # normalize `out_tok` once at ingestion so downstream metrics never double-count.
        if (
            isinstance(in_tok, int)
            and isinstance(out_tok, int)
            and isinstance(reason_tok, int)
            and isinstance(total_tok, int)
            and total_tok == in_tok + out_tok + reason_tok
            and reason_tok > 0
        ):
            out_tok = out_tok + reason_tok
        return in_tok, cached_tok, out_tok, reason_tok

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
        import socket
        import time
        import urllib.error
        import urllib.request

        req_payload: dict[str, Any] = {
            "model": self.model_id,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_output_tokens,
            **self.extra_body,
        }
        if self.seed is not None:
            req_payload["seed"] = self.seed
        if self.server_kind == "llama_cpp" and context_mode == "repeated_context":
            req_payload.setdefault("cache_prompt", True)
        elif self.server_kind == "llama_cpp" and context_mode == "cold_context":
            req_payload.setdefault("cache_prompt", False)
        if self.stream:
            req_payload["stream"] = True
            req_payload["stream_options"] = {"include_usage": True}

        body = json.dumps(req_payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if self.stream and "text/event-stream" in ctype:
                    chunks: list[str] = []
                    ttft_ms: float | None = None
                    finish_reason: str | None = None
                    last_payload: dict[str, Any] = {}
                    for raw_line in resp:
                        line = raw_line.decode("utf-8", errors="replace").strip()
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        evt = json.loads(data_str)
                        last_payload = evt
                        choices = evt.get("choices") or []
                        if choices:
                            c0 = choices[0]
                            delta = c0.get("delta") or {}
                            piece = delta.get("content")
                            if piece:
                                if ttft_ms is None:
                                    ttft_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                                chunks.append(piece)
                            if c0.get("finish_reason") is not None:
                                finish_reason = c0["finish_reason"]
                    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    in_tok, cached_tok, out_tok, reason_tok = self._parse_usage_and_timings(last_payload)
                    return GenerationResponse(
                        text="".join(chunks),
                        input_tokens=in_tok,
                        cached_input_tokens=cached_tok,
                        output_tokens=out_tok,
                        reasoning_tokens=reason_tok,
                        ttft_ms=ttft_ms,
                        latency_ms=elapsed_ms,
                        truncated=(finish_reason == "length") if finish_reason is not None else None,
                        timed_out=False,
                        infra_error=None,
                        execution_status=ExecutionStatus.LIVE_MEASURED.value,
                    )

                data = json.loads(resp.read().decode("utf-8"))
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                choice = data["choices"][0]
                in_tok, cached_tok, out_tok, reason_tok = self._parse_usage_and_timings(data)
                return GenerationResponse(
                    text=choice["message"]["content"],
                    input_tokens=in_tok,
                    cached_input_tokens=cached_tok,
                    output_tokens=out_tok,
                    reasoning_tokens=reason_tok,
                    ttft_ms=None,
                    latency_ms=elapsed_ms,
                    truncated=choice.get("finish_reason") == "length",
                    timed_out=False,
                    infra_error=None,
                    execution_status=ExecutionStatus.LIVE_MEASURED.value,
                )
        except (TimeoutError, socket.timeout) as exc:
            return GenerationResponse(
                text=None,
                input_tokens=None,
                cached_input_tokens=None,
                output_tokens=None,
                reasoning_tokens=None,
                ttft_ms=None,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                truncated=None,
                timed_out=True,
                infra_error=f"Local server timeout: {exc}",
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
                infra_error=f"Local server error: {exc}",
                execution_status=ExecutionStatus.LIVE_MEASURED.value,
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
