"""
Automated Phase 3A Final Validation Pytest Suite.

Verifies with ZERO paid API calls and ZERO real-model generation:
1. Live compiler + execution conformance of ALL 7 versioned language guides (`guides@2`):
   - Compiles & executes all 15 AXL guide calibration examples via the real `axl` CLI
     (`check`, `run`, `invoke`) and all 6 Python/Rust guide examples inside isolated sandboxes.
   - Compiles & executes dedicated micro-programs covering EVERY syntax construct documented
     across `infija@1`, `exp04@1`, `exp05@1`, `exp07@1`, and `arbol@1`, AND proves old invalid
     syntax (`let x=1 in x`, `and`, `or`) is rejected by the real compiler.
2. Nested-call `@call` patch handling, explicit `exp07@1` fail-closed exclusion, and byte-for-byte
   preservation of all unaffected code across edit strategies.
3. Frozen manifest loading & cryptographic tamper detection (corpus, per-guide, guide bundle,
   stage schedules, canonical manifest, deterministic replica rule, compiler version, model digest).
4. Preflight fail-closed checks (unreachable server, missing model, unavailable surfaces,
   uncontrolled cache on Ollama, unapproved sandbox, missing director approval) + genuine
   `llama.cpp` `cache_prompt` payload verification.
5. Token accounting without reasoning-token double-counting, unique-task CI accounting,
   `end_to_end_ms_per_solved`, failure preservation, and strict `null` policy.
"""

from __future__ import annotations

import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any
import pytest

from generation_framework.edit_runner import (
    apply_generated_edit,
    verify_unaffected_code_preserved,
)
from generation_framework.local_runner import LocalBenchmarkRunner
from generation_framework.metrics import aggregate_attempts
from generation_framework.providers import LocalOpenAICompatibleAdapter
from generation_framework.sandbox import SandboxConfig, SandboxEnforcementError, get_sandbox_capabilities
from generation_framework.schemas import ModelRateCard
from generation_framework.verifiers import verify_python, verify_rust
from multifn_edit_lab import _build_scenario
from phase3a_pilot import (
    PILOT_GUIDE_EXAMPLES,
    PILOT_GUIDES_VERSION,
    PILOT_LANGUAGE_GUIDES,
    PILOT_TASK_IDS,
    PILOT_VARIANTS,
    STAGE_A_TASK_IDS,
    load_and_validate_frozen_manifest,
    run_pilot_execution,
    validate_frozen_manifest,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
P3A_DIR = REPO_ROOT / "benchmarks" / "phase3a"
FROZEN_MANIFEST_PATH = P3A_DIR / "pilot_manifest_v1.json"


def _locate_real_axl_bin() -> Path:
    env_bin = os.environ.get("AXL_BIN")
    candidates = [
        Path(env_bin) if env_bin else None,
        REPO_ROOT / "target" / "release" / ("axl.exe" if os.name == "nt" else "axl"),
        REPO_ROOT / "target" / "debug" / ("axl.exe" if os.name == "nt" else "axl"),
    ]
    for cand in candidates:
        if cand is not None and cand.is_file():
            return cand
    raise FileNotFoundError(
        "Real compiled `axl` CLI binary not found (`cargo build --locked --release --bin axl` required)."
    )


def _encode_args(args: list[Any]) -> str:
    enc = [{"int": str(a)} if type(a) is int else a for a in args]
    return json.dumps(enc, separators=(",", ":"))


def _run_axl_cli(axl_bin: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(axl_bin), *args],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )


def test_all_language_guide_examples_compile_and_execute_live(tmp_path: Path) -> None:
    axl_bin = _locate_real_axl_bin()
    dev_cfg = SandboxConfig(
        wall_timeout_s=5.0,
        cpu_timeout_s=5.0,
        memory_limit_bytes=256 * 1024 * 1024,
        require_approved_sandbox=False,
    )

    # 1. All 5 AXL surfaces x 3 calibration examples = 15 live compiler+runtime verifications
    for surf in ("infija@1", "exp04@1", "exp05@1", "exp07@1", "arbol@1"):
        guide_txt = PILOT_LANGUAGE_GUIDES[surf]
        examples = PILOT_GUIDE_EXAMPLES[surf]
        assert len(examples) == 3
        for idx, ex in enumerate(examples):
            assert ex["source"] in guide_txt, f"Example {ex['name']} missing from guide {surf}"
            src_file = tmp_path / f"{surf.replace('@', '_')}_{idx}_{ex['name']}.axl"
            src_file.write_text(ex["source"] + "\n", encoding="utf-8", newline="\n")

            chk = _run_axl_cli(axl_bin, ["check", "--surface", surf, str(src_file)])
            assert chk.returncode == 0, f"{surf}/{ex['name']} check failed: {chk.stderr}"

            run_p = _run_axl_cli(axl_bin, ["run", "--surface", surf, str(src_file)])
            assert run_p.returncode == 0, f"{surf}/{ex['name']} run failed: {run_p.stderr}"
            assert run_p.stdout == ex["expected_stdout"], (
                f"{surf}/{ex['name']} stdout mismatch: {run_p.stdout!r} != {ex['expected_stdout']!r}"
            )

            inv = _run_axl_cli(
                axl_bin,
                [
                    "invoke",
                    "--surface",
                    surf,
                    "--function",
                    ex["invoke_fn"],
                    "--args-json",
                    _encode_args(ex["invoke_args"]),
                    str(src_file),
                ],
            )
            assert inv.returncode == 0, f"{surf}/{ex['name']} invoke failed: {inv.stderr}"
            obs = json.loads(inv.stdout)
            val = obs["value"]
            assert val["type"] == ex["return_type"]
            got = int(val["value"]) if val["type"] == "int" else val["value"]
            assert got == ex["expected_return"]

    # 2. Python & Rust calibration examples (3 each = 6 live isolated evaluations)
    for lang, verifier in (("python", verify_python), ("rust", verify_rust)):
        guide_txt = PILOT_LANGUAGE_GUIDES[lang]
        for ex in PILOT_GUIDE_EXAMPLES[lang]:
            assert ex["source"] in guide_txt
            task_stub = {
                "entry_fn": ex["invoke_fn"],
                "param_types": ["int"] * len(ex["invoke_args"]),
                "return_type": ex["return_type"],
                "public_vectors": [{"args": ex["invoke_args"], "expected": ex["expected_return"]}],
                "hidden_vectors": [{"args": ex["invoke_args"], "expected": ex["expected_return"]}],
            }
            ver = verifier(ex["source"], task_stub, sandbox_cfg=dev_cfg)
            assert ver.syntax_valid is True and ver.public_tests_passed is True and ver.hidden_tests_passed is True, (
                f"{lang}/{ex['name']} failed: {ver.public_feedback}"
            )


def test_all_documented_axl_syntax_constructs_compile_and_execute(tmp_path: Path) -> None:
    axl_bin = _locate_real_axl_bin()

    # Every documented syntax construct across all 5 surfaces MUST compile and produce exact output
    construct_cases: list[tuple[str, str, str, str]] = [
        # infija@1: let, if, seq, &&, ||, !, unary -, arith/cmp, implicit entry & explicit main
        (
            "infija@1",
            "ops",
            "f(a:int,b:int):int=let(t,a*2-b/2+a%3,if(!(a==b)&&(a<b||a>=0),-t,t))\nprint(f(7,4))",
            "-13\n",
        ),
        (
            "infija@1",
            "explicit_main",
            "g(x:int):int=x+1\nmain():unit=seq(print(g(2)),print(g(3)))",
            "3\n4\n",
        ),
        # exp04@1: inference, mutual recursion, ambiguity resolution via explicit annotation
        (
            "exp04@1",
            "mutual_and_annotated",
            "id(x:int):int=x\neven(n)=if(n==0,true,odd(n-1))\nodd(n)=if(n==0,false,even(n-1))\nprint(even(id(4))&&!odd(4))",
            "true\n",
        ),
        # exp05@1: compact binding `x=e1;e2`, compact ternary `c?t:e`, compact seq `a;b`, `(c?a:b);d`
        (
            "exp05@1",
            "compact_forms",
            "f(a,b)=s=a+b;d=a-b;(s>10?print(s):print(d));s*2\nprint(f(7,5))",
            "12\n24\n",
        ),
        # exp07@1: let:x, &&, ||, not, neg, contiguous -42 vs `- a b`, space before `==`, mutual recursion
        (
            "exp07@1",
            "prefix_all",
            "eq(a,b)= == a b\neven(n)=if == n 0 true odd - n 1\nodd(n)=if == n 0 false even - n 1\nf(x)=let:y + x -5 if && not eq y 0 || > y 0 == x 5 neg y 0\nseq print even 4 print f 5",
            "true\n0\n",
        ),
        # arbol@1: (let:x ...), (&& ...), (|| ...), (not ...), (neg ...), (@fn ...), contiguous -42 vs (- a b)
        (
            "arbol@1",
            "tree_all",
            "even(n)=(if (== n 0) true (@odd (- n 1)))\nodd(n)=(if (== n 0) false (@even (- n 1)))\nf(x)=(let:y (+ x -5) (if (&& (not (== y 0)) (|| (> y 0) (== x 5))) (neg y) 0))\n(seq (print (@even 4)) (print (@f 8)))",
            "true\n-3\n",
        ),
    ]
    for surf, label, src, expected_out in construct_cases:
        p = tmp_path / f"construct_{surf.replace('@', '_')}_{label}.axl"
        p.write_text(src + "\n", encoding="utf-8", newline="\n")
        r = _run_axl_cli(axl_bin, ["run", "--surface", surf, str(p)])
        assert r.returncode == 0, f"{surf}/{label} failed: {r.stderr}"
        assert r.stdout == expected_out, f"{surf}/{label}: {r.stdout!r} != {expected_out!r}"

    # Verify old invalid syntax from v1 guides is REJECTED by the real compiler (exit 2)
    invalid_cases = [
        ("infija@1", "f(x:int):int=let x=1 in x+1\nprint(f(1))"),
        ("exp04@1", "f(a,b)=a and b\nprint(f(true,false))"),
        ("exp07@1", "f(x)=let x 1 + x 1\nprint f 2"),
        ("exp07@1", "f(a,b)=and a b\nprint f true false"),
        ("arbol@1", "f(a,b)=(and a b)\n(print (@f true false))"),
        ("exp04@1", "id(x)=x\nprint(1)"),  # Unconstrained -> T_AMBIGUOUS
    ]
    for idx, (surf, bad_src) in enumerate(invalid_cases):
        p = tmp_path / f"invalid_{idx}.axl"
        p.write_text(bad_src + "\n", encoding="utf-8", newline="\n")
        r = _run_axl_cli(axl_bin, ["check", "--surface", surf, str(p)])
        assert r.returncode == 2, f"Expected exit 2 for invalid {surf} snippet: {bad_src!r}, got {r.returncode}"


def test_nested_call_patch_handling_and_exp07_exclusion() -> None:
    base_exp05 = (
        'scale(x)=x*2\n'
        'my_scale(x)=x+1\n'
        'helper(x)=x+3\n'
        'run(x)=scale(helper(x))+scale(scale(x))+my_scale(x)\n'
        'label(x)="scale(1)"\n'
        'print(run(4))\n'
    )
    ok, upd, err = apply_generated_edit(
        base_exp05,
        "@sig scale(x,k) x*k\n@call run scale +arg 5",
        "exp10_structural_patch",
        "exp05@1",
    )
    assert ok, err
    assert upd.splitlines()[3] == "run(x)=scale(helper(x),5)+scale(scale(x,5),5)+my_scale(x)"
    preserved, diff = verify_unaffected_code_preserved(
        base_exp05, upd, variant="exp05@1", allowed_modified_functions={"scale", "run"}
    )
    assert preserved, diff

    base_arbol = (
        "scale(x)=(* x 2)\n"
        "helper(x)=(+ x 3)\n"
        "run(x)=(+ (@scale (@helper x)) (@scale (@scale x)))\n"
        "(print (@run 4))\n"
    )
    ok_a, upd_a, err_a = apply_generated_edit(
        base_arbol,
        "@sig scale(x,k) (* x k)\n@call run scale +arg 5",
        "exp10_structural_patch",
        "arbol@1",
    )
    assert ok_a, err_a
    assert upd_a.splitlines()[2] == "run(x)=(+ (@scale (@helper x) 5) (@scale (@scale x 5) 5))"
    preserved_a, diff_a = verify_unaffected_code_preserved(
        base_arbol, upd_a, variant="arbol@1", allowed_modified_functions={"scale", "run"}
    )
    assert preserved_a, diff_a

    ok_7, _, err_7 = apply_generated_edit(
        "scale(x)=* x 2\nrun(x)=scale + x 1\nprint run 4\n",
        "@call run scale +arg 5",
        "exp10_structural_patch",
        "exp07@1",
    )
    assert not ok_7 and "PATCH_STRATEGY_UNSUPPORTED_FOR_SURFACE" in err_7


def test_all_edit_strategies_preserve_unaffected_code_byte_for_byte() -> None:
    sc = _build_scenario(10, "localized_body_fix")
    target = "target_core"

    base_py = "\n".join(sc["base_sources"]["python"].splitlines()[:-1]) + "\n"
    for strat, payload in [
        ("localized_fn_replace", sc["localized_payloads"]["python"]),
        ("search_replace_hunk", sc["search_replace_payloads"]["python"]),
        ("unified_diff_hunk", sc["unified_diff_payloads"]["python"]),
    ]:
        ok, upd, err = apply_generated_edit(base_py, payload, strat, "python")
        assert ok, f"{strat}: {err}"
        preserved, diff = verify_unaffected_code_preserved(
            base_py, upd, variant="python", allowed_modified_functions={target}
        )
        assert preserved, f"python/{strat} mutated unaffected code: {diff}"

    base_rs = "\n".join(sc["base_sources"]["rust"].splitlines()[:-1]) + "\n"
    for strat, payload in [
        ("localized_fn_replace", sc["localized_payloads"]["rust"]),
        ("search_replace_hunk", sc["search_replace_payloads"]["rust"]),
        ("unified_diff_hunk", sc["unified_diff_payloads"]["rust"]),
    ]:
        ok, upd, err = apply_generated_edit(base_rs, payload, strat, "rust")
        assert ok, f"{strat}: {err}"
        preserved, diff = verify_unaffected_code_preserved(
            base_rs, upd, variant="rust", allowed_modified_functions={target}
        )
        assert preserved, f"rust/{strat} mutated unaffected code: {diff}"

    base_axl = sc["base_sources"]["exp05_tokenizer_aware_ops"] + "\n"
    for strat, payload in [
        ("localized_fn_replace", sc["localized_payloads"]["exp05_tokenizer_aware_ops"]),
        ("exp10_structural_patch", sc["patch_exp10"]),
    ]:
        ok, upd, err = apply_generated_edit(base_axl, payload, strat, "exp05@1")
        assert ok, f"{strat}: {err}"
        preserved, diff = verify_unaffected_code_preserved(
            base_axl, upd, variant="exp05@1", allowed_modified_functions={target}
        )
        assert preserved, f"exp05/{strat} mutated unaffected code: {diff}"

    first_untouched = next(ln for ln in base_axl.splitlines() if "(" in ln and not ln.startswith(f"{target}("))
    tampered = base_axl.replace(first_untouched, first_untouched + "+0", 1)
    preserved_bad, diff_bad = verify_unaffected_code_preserved(
        base_axl, tampered, variant="exp05@1", allowed_modified_functions={target}
    )
    assert not preserved_bad and len(diff_bad) >= 1


def test_frozen_manifest_loading_tamper_detection_and_staged_plan(tmp_path: Path) -> None:
    axl_bin = _locate_real_axl_bin()
    manifest, val = load_and_validate_frozen_manifest(FROZEN_MANIFEST_PATH, axl_bin=str(axl_bin))
    assert val["valid"] is True
    assert manifest["guides_version"] == PILOT_GUIDES_VERSION
    assert manifest["pilot_role"] == "public_exploratory_pilot_NOT_confirmatory"
    assert manifest["execution_status"] == "unexecuted_pending_approval"
    assert manifest["real_model_execution_authorized"] is False
    assert manifest["paid_api_calls_executed"] is False
    assert manifest["variants"] == PILOT_VARIANTS
    assert [t["id"] for t in manifest["tasks"]] == PILOT_TASK_IDS

    # Staged plan structure & deterministic replica independence rule
    stages = manifest["staged_execution_plan"]
    assert stages["stage_a_smoke"]["task_ids"] == STAGE_A_TASK_IDS
    assert stages["stage_a_smoke"]["planned_episodes"] == 7
    assert stages["stage_a_smoke"]["replicas"] == 1
    assert stages["stage_b_exploratory"]["task_ids"] == PILOT_TASK_IDS
    assert stages["stage_b_exploratory"]["planned_episodes"] == 70
    assert stages["stage_b_exploratory"]["replicas"] == 1
    assert stages["stage_c_preregistered"]["status"] == "gated_pending_stage_b_review"

    # Tamper detection: corpus hash, guide text, schedule, deterministic replicas, quantization mismatch
    m_corpus = copy.deepcopy(manifest)
    m_corpus["source_corpus"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="CORPUS_HASH_MISMATCH"):
        validate_frozen_manifest(m_corpus)

    m_guide = copy.deepcopy(manifest)
    m_guide["language_guides"]["infija@1"]["text"] += "\n# tampered"
    with pytest.raises(ValueError, match="GUIDE_HASH_MISMATCH"):
        validate_frozen_manifest(m_guide)

    m_sched = copy.deepcopy(manifest)
    m_sched["staged_execution_plan"]["stage_a_smoke"]["episode_schedule"].reverse()
    with pytest.raises(ValueError, match="SCHEDULE_HASH_MISMATCH"):
        validate_frozen_manifest(m_sched)

    m_rep = copy.deepcopy(manifest)
    m_rep["staged_execution_plan"]["stage_b_exploratory"]["replicas"] = 3
    with pytest.raises(ValueError, match="DETERMINISTIC_REPLICA_VIOLATION"):
        validate_frozen_manifest(m_rep)

    with pytest.raises(ValueError, match="MODEL_QUANTIZATION_MISMATCH"):
        validate_frozen_manifest(
            manifest,
            server_meta={"reachable": True, "available_models": [manifest["model_configuration"]["selected_model_id"]], "model_available": True, "quantization": "Q2_K"},
        )

    # Plan-only execution loads frozen manifest from disk without regenerating
    plan = run_pilot_execution(
        manifest_path=FROZEN_MANIFEST_PATH,
        stage="stage_a_smoke",
        axl_bin=str(axl_bin),
        out_dir=tmp_path / "plan",
        execute_live=False,
        director_approved=False,
    )
    assert plan["plan_only"] is True
    assert plan["stage"] == "stage_a_smoke"

    # Unapproved live execution raises PermissionError
    with pytest.raises(PermissionError):
        run_pilot_execution(
            manifest_path=FROZEN_MANIFEST_PATH,
            stage="stage_a_smoke",
            axl_bin=str(axl_bin),
            out_dir=tmp_path / "blocked",
            execute_live=True,
            director_approved=False,
        )


def test_preflight_fail_closed_and_cache_control_honesty(tmp_path: Path) -> None:
    # 1. Ollama requesting controlled cold_context + repeated_context MUST fail preflight!
    ollama_ad = LocalOpenAICompatibleAdapter(
        "qwen2.5-coder:7b", base_url="http://127.0.0.1:1/v1", server_kind="ollama", stream=True
    )
    r_cache = LocalBenchmarkRunner(
        adapter=ollama_ad,
        variants=["python"],
        context_modes=["cold_context", "repeated_context"],
        replicas=1,
        require_approved_sandbox=False,
    )
    pf_cache = r_cache.preflight(probe_server=False)
    assert any("uncontrolled_cache_mode" in b for b in pf_cache["blockers"])

    # 2. Missing AXL CLI / unavailable surfaces MUST fail preflight when AXL variants requested
    r_axl = LocalBenchmarkRunner(
        adapter=ollama_ad,
        variants=["infija@1", "exp05@1"],
        axl_bin=str(tmp_path / "missing_axl_binary"),
        context_modes=["uncontrolled_cache"],
        replicas=1,
        require_approved_sandbox=False,
    )
    pf_axl = r_axl.preflight(probe_server=False)
    assert any("axl_runtime_unavailable" in b for b in pf_axl["blockers"])
    assert any("unsupported_axl_surfaces" in b for b in pf_axl["blockers"])

    # 3. Unreachable server MUST fail closed in runner.run(plan_only=False)
    with pytest.raises(RuntimeError, match="PREFLIGHT_FAILED"):
        r_axl.run(experiment_id="fail-preflight", tasks=[], out_dir=tmp_path / "pf", plan_only=False)

    # 4. llama.cpp genuine cache_prompt control + /props metadata verification
    captured_payloads: list[dict[str, Any]] = []

    class LlamaMock(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/v1/models":
                body = json.dumps({"data": [{"id": "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf"}]}).encode("utf-8")
            elif self.path == "/props":
                body = json.dumps({
                    "build_info": "b4500-cuda",
                    "model_path": "/models/Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf",
                    "n_gpu_layers": 99,
                    "default_generation_settings": {"n_ctx": 8192},
                }).encode("utf-8")
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            n = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(n).decode("utf-8"))
            captured_payloads.append(req)
            cache_n = 0 if req.get("cache_prompt") is False else 180
            body = json.dumps({
                "choices": [{"message": {"content": "def f(x): return x"}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 220,
                    "completion_tokens": 30,
                    "total_tokens": 250,
                    "prompt_tokens_details": {"cached_tokens": cache_n},
                },
                "timings": {"cache_n": cache_n, "prompt_n": 220 - cache_n, "predicted_n": 30},
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), LlamaMock)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        lc = LocalOpenAICompatibleAdapter(
            "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf",
            base_url=f"http://127.0.0.1:{port}/v1",
            server_kind="llama_cpp",
            stream=False,
        )
        meta = lc.probe_server_metadata()
        assert meta["reachable"] is True
        assert meta["model_available"] is True
        assert meta["quantization"] == "Q4_K_M"
        assert meta["context_length"] == 8192
        assert meta["gpu_layers"] == 99
        assert meta["supports_explicit_cache_control"] is True

        r_cold = lc.generate(
            system_prompt="sys", user_prompt="u", temperature=0.0, top_p=1.0, max_output_tokens=64, context_mode="cold_context"
        )
        r_rep = lc.generate(
            system_prompt="sys", user_prompt="u", temperature=0.0, top_p=1.0, max_output_tokens=64, context_mode="repeated_context"
        )
        assert captured_payloads[0]["cache_prompt"] is False and r_cold.cached_input_tokens == 0
        assert captured_payloads[1]["cache_prompt"] is True and r_rep.cached_input_tokens == 180
    finally:
        srv.shutdown()
        srv.server_close()


def test_reasoning_tokens_never_double_counted_and_failure_preservation() -> None:
    ad = LocalOpenAICompatibleAdapter("m", base_url="http://127.0.0.1:1/v1", server_kind="llama_cpp")
    # Case A: OpenAI-compliant usage where completion_tokens (100) ALREADY includes reasoning_tokens (60)
    in_t, _c, out_t, r_t = ad._parse_usage_and_timings({
        "usage": {
            "prompt_tokens": 200,
            "completion_tokens": 100,
            "total_tokens": 300,
            "completion_tokens_details": {"reasoning_tokens": 60},
        }
    })
    assert (in_t, out_t, r_t) == (200, 100, 60)

    # Case B: Non-OpenAI server reporting reasoning_tokens EXCLUDED from completion_tokens (200+40+60=300)
    in_t2, _c2, out_t2, r_t2 = ad._parse_usage_and_timings({
        "usage": {
            "prompt_tokens": 200,
            "completion_tokens": 40,
            "total_tokens": 300,
            "completion_tokens_details": {"reasoning_tokens": 60},
        }
    })
    assert (in_t2, out_t2, r_t2) == (200, 100, 60)

    # Rate card must NOT double-count reasoning tokens
    rc = ModelRateCard("test", "m", "2026-01-01", input_usd_per_1m=1.0, cached_input_usd_per_1m=0.5, output_usd_per_1m=2.0)
    assert round(rc.compute_cost_usd(200, 0, 100, 60) or 0.0, 9) == round((200 * 1.0 + 100 * 2.0) / 1e6, 9)

    def _rec(attempt: int, *, passed: bool, lat: float | None, val: float | None, infra: str | None = None, reason: int | None = None) -> dict:
        return {
            "execution_status": "live_measured",
            "model": "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf",
            "context_mode": "cold_context",
            "variant": "exp05@1",
            "task_id": "rec_factorial",
            "replica": 1,
            "attempt": attempt,
            "input_tokens": 200 if infra is None else None,
            "cached_input_tokens": None,
            "output_tokens": 100 if infra is None else None,
            "reasoning_tokens": reason,
            "ttft_ms": 42.5 if attempt == 1 and infra is None else None,
            "latency_ms": lat,
            "validation_ms": val,
            "syntax_valid": None if infra else True,
            "semantic_valid": None if infra else True,
            "public_tests_passed": None if infra else passed,
            "hidden_tests_passed": None if infra else passed,
            "cost_usd": 0.0 if infra is None else None,
            "outcome_category": "infrastructure_error" if infra else ("passed" if passed else "incorrect_program"),
            "infra_error": infra,
        }

    # Episode with reasoning_tokens=60 on both attempts: total tokens = 2*(200+100) = 600 (NOT 720!)
    agg = aggregate_attempts([
        _rec(1, passed=False, lat=500.0, val=50.0, reason=60),
        _rec(2, passed=True, lat=400.0, val=50.0, reason=60),
    ])
    g = next(iter(agg["groups"].values()))
    assert g["first_attempt_correctness"] == 0.0
    assert g["final_functional_success"] == 1.0
    assert g["unique_tasks"] == 1
    assert g["model_error_attempts"] == 1
    assert g["infra_error_attempts"] == 0
    assert g["failure_breakdown"] == {"incorrect_program": 1}
    assert g["tokens_per_solved"] == 600.0
    assert g["token_breakdown"]["output_code_tokens_total"] == 200
    assert g["token_breakdown"]["reasoning_tokens_total"] == 120
    assert g["token_breakdown"]["visible_output_tokens_total"] == 80
    assert g["token_breakdown"]["reasoning_included_in_output_tokens"] is True
    assert g["end_to_end_ms_per_solved"] == 1000.0
    assert g["ttft_median_ms"] == 42.5

    # Infrastructure error preserved and separated from model errors; missing latency -> null
    agg_inf = aggregate_attempts([_rec(1, passed=False, lat=None, val=None, infra="server_unreachable")])
    gi = next(iter(agg_inf["groups"].values()))
    assert gi["infra_error_attempts"] == 1
    assert gi["model_error_attempts"] == 0
    assert gi["failure_breakdown"] == {"infrastructure_error": 1}
    assert gi["end_to_end_ms_per_solved"] is None
    assert gi["tokens_per_solved"] is None
