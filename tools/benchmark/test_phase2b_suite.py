"""
Automated Phase 2B Readiness Pytest Suite (Tasks 1–14).

Tests all Phase 2B components with ZERO paid API calls and ZERO real LLM execution:
  1. Real HTTP wire-protocol tests against in-process loopback mock Ollama & llama.cpp servers
     (streaming SSE TTFT, non-streaming JSON, `/api/show` digest, `/props` metadata,
     `timings.cache_n`, null discipline for unavailable reasoning/cached tokens, retry loop).
  2. Runtime surface discovery via `axl --version` across multi-surface binaries
     (`infija@1`, `exp04@1`, `exp05@1`, `exp07@1`, `arbol@1`).
  3. 30+30 private holdout protocol validator (out-of-repo path gate, minimum 30+30 counts,
     10/25/50/100 scale tier coverage, anti-contamination overlap rejection).
  4. Multi-function editing scaling artifact (10/25/50/100 functions, 16/16 semantic parity).
  5. Wilson score 95% CIs, paired bootstrap token-ratio / success-diff / latency CIs, and
     strict null preservation (`cached_input_tokens=None` never coerced to `0`).
  6. Independent adversarial security audit & approved Linux sandbox enforcement gate.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any
import pytest

from generation_framework.holdout import (
    load_external_holdout,
    validate_private_holdout_bundle,
)
from generation_framework.local_runner import LocalBenchmarkRunner, extract_code_from_response
from generation_framework.metrics import (
    aggregate_attempts,
    paired_task_bootstrap_diff_ci,
    wilson_proportion_ci,
)
from generation_framework.providers import LocalOpenAICompatibleAdapter, PaidApiBlockedError
from generation_framework.sandbox import SandboxConfig, SandboxEnforcementError, get_sandbox_capabilities
from generation_framework.verifiers import _resolve_surface_pin, discover_axl_capabilities

REPO_ROOT = Path(__file__).resolve().parents[2]
P1_DIR = REPO_ROOT / "benchmarks" / "phase1"
P2B_DIR = REPO_ROOT / "benchmarks" / "phase2b"
RESEARCH_DIR = REPO_ROOT / "research"


def _load_task(task_id: str) -> dict[str, Any]:
    corpus = json.loads((P1_DIR / "corpus_phase1.json").read_text(encoding="utf-8"))
    return next(t for t in corpus["tasks"] if t["id"] == task_id)


def _start_mock_llm_server(mode: str, replies: list[str]) -> tuple[ThreadingHTTPServer, str, list[dict[str, Any]]]:
    """Start an in-process loopback OpenAI-compatible mock server (Ollama or llama.cpp)."""
    call_log: list[dict[str, Any]] = []
    idx_box = [0]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/v1/models":
                payload = {"object": "list", "data": [{"id": "qwen2.5-coder:7b", "owned_by": mode}]}
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if self.path == "/props" and mode == "llama_cpp":
                payload = {
                    "build_info": "b4900-mock",
                    "model_path": "/models/qwen2.5-coder-7b-q4_k_m.gguf",
                    "default_generation_settings": {"n_ctx": 8192},
                }
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            if self.path == "/api/show" and mode == "ollama":
                payload = {
                    "digest": "sha256:mockollama123456",
                    "details": {"quantization_level": "Q4_K_M", "parameter_size": "7.6B"},
                    "model_info": {"qwen2.context_length": 32768},
                }
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            if self.path == "/v1/chat/completions":
                call_log.append(body)
                reply = replies[min(idx_box[0], len(replies) - 1)]
                idx_box[0] += 1
                if body.get("stream"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    mid = max(1, len(reply) // 2)
                    chunks = [
                        {"choices": [{"delta": {"content": reply[:mid]}, "finish_reason": None}]},
                        {"choices": [{"delta": {"content": reply[mid:]}, "finish_reason": "stop"}]},
                        {
                            "choices": [],
                            "usage": {
                                "prompt_tokens": 120,
                                "completion_tokens": 18,
                                # Intentionally omit cached_tokens & reasoning_tokens to verify null discipline
                            },
                        },
                    ]
                    for ch in chunks:
                        self.wfile.write(f"data: {json.dumps(ch)}\n\n".encode("utf-8"))
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                    return

                payload = {
                    "choices": [{"message": {"content": reply}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 110, "completion_tokens": 16},
                    "timings": {"cache_n": 64 if body.get("cache_prompt") else 0, "prompt_n": 46, "predicted_n": 16},
                }
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            self.send_response(404)
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}/v1", call_log


def test_local_adapter_ollama_sse_and_llamacpp_cache_protocols() -> None:
    # 1. Remote paid endpoint rejected cleanly
    with pytest.raises(PaidApiBlockedError):
        LocalOpenAICompatibleAdapter("gpt-4o", base_url="https://api.openai.com/v1")

    # 2. Ollama SSE streaming + /api/show revision probe + null discipline
    srv_ol, url_ol, calls_ol = _start_mock_llm_server("ollama", ["```python\ndef fact(n): return 1 if n<=1 else n*fact(n-1)\n```"])
    try:
        ad_ol = LocalOpenAICompatibleAdapter("qwen2.5-coder:7b", base_url=url_ol, server_kind="ollama", stream=True)
        meta = ad_ol.probe_server_metadata()
        assert meta["reachable"] is True
        assert meta["model_digest"] == "sha256:mockollama123456"
        assert meta["quantization"] == "Q4_K_M"
        assert meta["context_length"] == 32768

        resp = ad_ol.generate(
            system_prompt="sys",
            user_prompt="usr",
            temperature=0.0,
            top_p=1.0,
            max_output_tokens=128,
            context_mode="cold_context",
        )
        assert resp.infra_error is None
        assert resp.input_tokens == 120
        assert resp.output_tokens == 18
        assert resp.cached_input_tokens is None  # unavailable -> strictly None!
        assert resp.reasoning_tokens is None     # unavailable -> strictly None!
        assert resp.ttft_ms is not None and resp.latency_ms is not None
        assert extract_code_from_response(resp.text) == "def fact(n): return 1 if n<=1 else n*fact(n-1)"
        assert len(calls_ol) == 1
    finally:
        srv_ol.shutdown()
        srv_ol.server_close()

    # 3. llama.cpp /props revision probe + `timings.cache_n` repeated-context caching
    srv_lc, url_lc, calls_lc = _start_mock_llm_server("llama_cpp", ["def fact(n): return 1 if n<=1 else n*fact(n-1)"])
    try:
        ad_lc = LocalOpenAICompatibleAdapter("qwen2.5-coder:7b", base_url=url_lc, server_kind="llama_cpp", stream=False)
        meta_lc = ad_lc.probe_server_metadata()
        assert meta_lc["reachable"] is True
        assert meta_lc["server_build"] == "b4900-mock"
        assert meta_lc["context_length"] == 8192

        resp_lc = ad_lc.generate(
            system_prompt="sys",
            user_prompt="usr",
            temperature=0.0,
            top_p=1.0,
            max_output_tokens=128,
            context_mode="repeated_context",
        )
        assert resp_lc.cached_input_tokens == 64
        assert resp_lc.reasoning_tokens is None
        assert calls_lc[0]["cache_prompt"] is True
    finally:
        srv_lc.shutdown()
        srv_lc.server_close()


def test_local_benchmark_runner_retry_loop_manifest_and_linux_gate(tmp_path: Path) -> None:
    task = _load_task("rec_factorial")
    # Attempt 1 emits wrong code (`return 720`); Attempt 2 repairs to exact factorial!
    replies = [
        "def fact(n): return n + 1",
        "def fact(n):\n r = 1\n for k in range(2, n + 1): r *= k\n return r",
    ]
    srv, url, _calls = _start_mock_llm_server("ollama", replies)
    try:
        adapter = LocalOpenAICompatibleAdapter("qwen2.5-coder:7b", base_url=url, server_kind="ollama", stream=True)
        caps = get_sandbox_capabilities()

        # 1. Approved Linux sandbox gate MUST fail closed on non-approved hosts (e.g. Windows)
        if not caps["approved_for_untrusted_live"]:
            strict_runner = LocalBenchmarkRunner(
                adapter=adapter,
                variants=["python"],
                context_modes=["cold_context"],
                replicas=1,
                max_attempts=2,
                require_approved_sandbox=True,
            )
            with pytest.raises(SandboxEnforcementError):
                strict_runner.run(experiment_id="gate-check", tasks=[task], out_dir=tmp_path / "gate", plan_only=False)

        # 2. Plan-only mode works on any host and writes schema-v3 manifest with zero LLM calls
        plan_runner = LocalBenchmarkRunner(
            adapter=adapter,
            variants=["infija", "python"],
            context_modes=["cold_context"],
            replicas=1,
            max_attempts=2,
            require_approved_sandbox=True,
        )
        plan_res = plan_runner.run(experiment_id="plan-check", tasks=[task], out_dir=tmp_path / "plan", plan_only=True)
        assert plan_res["plan_only"] is True
        manifest = json.loads(Path(plan_res["manifest_path"]).read_text(encoding="utf-8"))
        assert manifest["schema"] == 3
        assert manifest["paid_api_calls_executed"] is False
        assert manifest["require_os_container_sandbox"] is True

        # 3. End-to-end harness execution against loopback mock server (dev-test override on Windows; approved on Linux)
        run_out = tmp_path / "e2e"
        harness_runner = LocalBenchmarkRunner(
            adapter=adapter,
            variants=["python"],
            context_modes=["cold_context"],
            replicas=1,
            max_attempts=2,
            require_approved_sandbox=caps["approved_for_untrusted_live"],
        )
        res = harness_runner.run(experiment_id="e2e-mock-test", tasks=[task], out_dir=run_out, plan_only=False)
        summary = res["summary"]
        assert summary["schema"] == 3
        grp = next(iter(summary["groups"].values()))
        assert grp["first_attempt_correctness"] == 0.0
        assert grp["functional_test_success"] == 1.0
        assert grp["mean_correction_attempts"] == 1.0
        assert grp["token_breakdown"]["cached_input_tokens_total"] is None  # strict null discipline!
        assert grp["token_breakdown"]["reasoning_tokens_total"] is None
        assert grp["confidence_intervals_95"]["functional_test_success"]["rate"] == 1.0
        assert grp["latency_median_ms"] is not None
    finally:
        srv.shutdown()
        srv.server_close()


def test_runtime_surface_discovery_all_promoted_surfaces(tmp_path: Path) -> None:
    py_body = (
        "import sys\n"
        "if len(sys.argv) == 2 and sys.argv[1] == \"--version\":\n"
        "    print(\"axl 0.2.0 infija@1 exp04@1 exp05@1 exp07@1 arbol@1 core@1\")\n"
        "    sys.exit(0)\n"
        "sys.exit(4)\n"
    )
    if os.name == "nt":
        py_f = tmp_path / "mock_surf.py"
        py_f.write_text(py_body, encoding="utf-8")
        cli = tmp_path / "mock_surf.cmd"
        cli.write_text(f'@"{sys.executable}" -I -S "{py_f}" %*\n', encoding="utf-8")
    else:
        cli = tmp_path / "mock_surf.sh"
        cli.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I -S -c \'{py_body}\' "$@"\n', encoding="utf-8")
        cli.chmod(0o755)

    caps = discover_axl_capabilities(str(cli), sandbox_cfg=SandboxConfig(wall_timeout_s=3.0, cpu_timeout_s=3.0, max_processes=4))
    assert caps["available"] is True
    assert caps["core_version"] == "core@1"
    assert _resolve_surface_pin("infija", caps["surfaces"]) == "infija@1"
    assert _resolve_surface_pin("exp04_type_inferred", caps["surfaces"]) == "exp04@1"
    assert _resolve_surface_pin("exp05_tokenizer_aware_ops", caps["surfaces"]) == "exp05@1"
    assert _resolve_surface_pin("exp07_fixed_arity_prefix", caps["surfaces"]) == "exp07@1"
    assert _resolve_surface_pin("arbol", caps["surfaces"]) == "arbol@1"
    assert _resolve_surface_pin("exp08_semantic_graph", caps["surfaces"]) is None


def test_private_holdout_30_plus_30_protocol_validator_and_anti_contamination(tmp_path: Path) -> None:
    # Verify public blueprint defines 30 + 30 slots with zero confidential vectors
    bp = json.loads((RESEARCH_DIR / "private_holdout_blueprint.json").read_text(encoding="utf-8"))
    assert bp["visibility"] == "public_schema_blueprint_only_zero_confidential_vectors"
    assert len(bp["generation_task_slots"]) == 30
    assert len(bp["multifn_edit_task_slots"]) == 30
    assert {s["function_count"] for s in bp["multifn_edit_task_slots"]} == {10, 25, 50, 100}

    # Build a synthetic private bundle OUTSIDE repo in tmp_path to validate the schema checker
    gen_tasks = [
        {
            "id": f"priv_gen_{i:02d}",
            "category": "arithmetic",
            "entry_fn": f"g_{i:02d}",
            "param_types": ["int"],
            "return_type": "int",
            "public_vectors": [{"args": [1], "expected": 2}],
            "hidden_vectors": [{"args": [k], "expected": k + 1} for k in (2, 3, 4, 5)],
        }
        for i in range(30)
    ]
    scales = [10] * 8 + [25] * 8 + [50] * 7 + [100] * 7
    edit_tasks = [
        {
            "id": f"priv_edit_{i:02d}",
            "category": "semantic_modifications",
            "function_count": scales[i],
            "edit_archetype": "localized_body_bugfix",
            "entry_fn": "pipeline_entry",
            "param_types": ["int", "int"],
            "return_type": "int",
            "public_vectors": [{"args": [1, 2], "expected": 3}],
            "hidden_vectors": [{"args": [k, k + 1], "expected": 2 * k + 1} for k in (2, 3, 4, 5)],
        }
        for i in range(30)
    ]
    valid_bundle = {"visibility": "private_holdout", "generation_tasks": gen_tasks, "multifn_edit_tasks": edit_tasks}
    h_file = tmp_path / "external_holdout.json"
    h_file.write_text(json.dumps(valid_bundle), encoding="utf-8")

    # 1. Valid external 30+30 bundle passes strict validation
    loaded, sha = load_external_holdout(
        h_file, validate_full_protocol=True, repo_root=REPO_ROOT, public_corpus_path=P1_DIR / "corpus_phase1.json"
    )
    assert loaded is not None and sha is not None and len(sha) == 64

    # 2. Bundle located INSIDE public repo is rejected!
    in_repo_chk = validate_private_holdout_bundle(
        valid_bundle, source_path=REPO_ROOT / "benchmarks" / "leaked.json", repo_root=REPO_ROOT
    )
    assert in_repo_chk["valid"] is False
    assert any("OUTSIDE the public repository" in e for e in in_repo_chk["errors"])

    # 3. Public corpus ID contamination is rejected!
    contaminated = {
        **valid_bundle,
        "generation_tasks": [{**gen_tasks[0], "id": "rec_factorial"}, *gen_tasks[1:]],
    }
    cont_chk = validate_private_holdout_bundle(contaminated, public_corpus_path=P1_DIR / "corpus_phase1.json")
    assert cont_chk["valid"] is False
    assert cont_chk["public_corpus_overlap_count"] == 1


def test_multifn_edit_scaling_and_security_audit_artifacts() -> None:
    # Validate 10/25/50/100-function edit scaling artifact
    mf = json.loads((P2B_DIR / "multifn_edit_scaling.json").read_text(encoding="utf-8"))
    assert mf["execution_status"] == "implemented_fixed_corpus"
    assert mf["paid_api_calls_executed"] is False
    assert mf["scales_tested"] == [10, 25, 50, 100]
    par = mf["semantic_parity_verification"]
    assert par["axl_v0_1_passed"] == par["scenarios_total"] == 16
    assert par["python_isolated_passed"] == 16
    assert par["rust_isolated_passed"] == par["rust_isolated_tested"] == 8

    # Verify O(1) output token advantage vs full rewrite at N=100 and null live metrics
    o200k_100 = mf["measurements_by_tokenizer_and_scale"]["openai_o200k_base"]["100"]
    e5_loc = o200k_100["exp05_tokenizer_aware_ops"]["localized_fn_replace"]
    e5_full = o200k_100["exp05_tokenizer_aware_ops"]["full_rewrite"]
    py_loc = o200k_100["python"]["localized_fn_replace"]
    rs_loc = o200k_100["rust"]["localized_fn_replace"]
    assert e5_loc["mean_output_tokens"] < e5_full["mean_output_tokens"] * 0.05
    assert e5_loc["mean_cold_context_total_tokens"] < py_loc["mean_cold_context_total_tokens"] < rs_loc["mean_cold_context_total_tokens"]
    assert e5_loc["live_edit_success_rate"] is None
    assert e5_loc["latency_ms"] is None

    # Validate independent security audit artifact
    aud = json.loads((P2B_DIR / "security_audit_report.json").read_text(encoding="utf-8"))
    assert aud["paid_api_calls_executed"] is False
    assert aud["real_llm_calls_executed"] is False
    assert aud["summary"]["all_passed"] is True
    assert aud["summary"]["failed_checks"] == 0


def test_wilson_ci_and_paired_bootstrap_diff_math() -> None:
    ci = wilson_proportion_ci(24, 30)
    assert ci["rate"] == 0.8
    assert 0.60 < ci["ci95_low"] < 0.80 < ci["ci95_high"] < 0.95
    assert wilson_proportion_ci(0, 0)["rate"] is None

    diff = paired_task_bootstrap_diff_ci(
        {f"t{i}": 1.0 for i in range(10)},
        {f"t{i}": 0.5 for i in range(10)},
        resamples=1000,
    )
    assert diff["point_diff"] == 0.5 and diff["ci95_low"] == 0.5 and diff["ci95_high"] == 0.5
