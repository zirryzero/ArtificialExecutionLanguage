"""
AXL Phase 3A — Controlled Local AI Benchmark Pilot Configuration & Orchestrator.

Prepares and freezes the reproducible 10-task public pilot across all 7 variants:
  - AXL surfaces: `infija@1`, `exp04@1`, `exp05@1`, `exp07@1`, `arbol@1`
  - Baselines:    `python`, `rust`

Scientific & safety guardrails:
1. Public pilot is strictly exploratory (`public_exploratory_pilot_NOT_confirmatory`).
   Confirmatory claims require the external confidential holdout protocol
   (`benchmarks/phase2b/private_holdout_protocol.json`, kept outside this repo).
2. Defaults strictly to `--freeze-manifest` / `--plan-only`. Refuses to run real-model
   generation unless `--execute-live --director-approved` is explicitly supplied AND
   approved Linux kernel isolation (`bwrap --unshare-all` + `prlimit`) is active.
3. Zero paid API calls (`LocalOpenAICompatibleAdapter` loopback/private URL enforcement).
4. Unavailable provider metrics (e.g., `reasoning_tokens`, `cached_input_tokens`, `ttft_ms`)
   remain strictly `null`; never estimated or synthesized.
5. Hidden evaluation vectors are NEVER placed in initial prompts or repair feedback.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import random
import sys
from pathlib import Path
from typing import Any

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from generation_framework.local_runner import LocalBenchmarkRunner, sha256_text
from generation_framework.providers import LocalOpenAICompatibleAdapter
from generation_framework.sandbox import SandboxConfig, get_sandbox_capabilities

REPO_ROOT = THIS_DIR.parents[1]
CORPUS_PATH = REPO_ROOT / "benchmarks" / "phase1" / "corpus_phase1.json"
DEFAULT_MANIFEST_OUT = REPO_ROOT / "benchmarks" / "phase3a" / "pilot_manifest_v1.json"

PILOT_VARIANTS: list[str] = [
    "infija@1",
    "exp04@1",
    "exp05@1",
    "exp07@1",
    "arbol@1",
    "python",
    "rust",
]

# 10 diverse executable v0.1 tasks spanning ALL 9 executable categories:
# arithmetic, boolean_logic, conditionals, functions, recursion (direct + mutual),
# string_processing, algorithmic_composition, error_handling, semantic_modifications.
PILOT_TASK_IDS: list[str] = [
    "arith_weighted_let",
    "bool_leap_year",
    "cond_grade_band",
    "fn_max3_composed",
    "rec_factorial",
    "rec_mutual_even_odd",
    "str_http_status_label",
    "algo_gcd_euclid",
    "err_safe_div_sentinel",
    "mod_signature_add_param",
]

# Controlled, matched C1_fewshot_calibrated language guides (each defines syntax, exact
# 64-bit truncating integer semantics, entry-point rules, and 2 short calibration examples).
PILOT_LANGUAGE_GUIDES: dict[str, str] = {
    "infija@1": (
        "You are writing AXL surface `infija@1`.\n"
        "Rules: exact 64-bit signed ints (`int`, truncating `/` and `%`), `bool` (`true`/`false`), "
        "`str` (\"...\"), `unit`. Every function declares param and return types: "
        "`fn(a:int,b:int):int=expr`. Must include `main():unit=print(...)`.\n"
        "Expressions: `if(cond,then_e,else_e)`, `let x=e1 in e2`, `seq(e1,e2)`, `print(e)`, "
        "operators `+ - * / % == != < <= > >= and or not` (short-circuit `and`/`or`).\n"
        "Examples:\n"
        "max(a:int,b:int):int=if(a>b,a,b)\n"
        "main():unit=print(max(4,9))\n\n"
        "fact(n:int):int=if(n<=1,1,n*fact(n-1))\n"
        "main():unit=print(fact(5))\n"
        "Output ONLY valid `infija@1` source code, no markdown fences or explanation."
    ),
    "exp04@1": (
        "You are writing AXL surface `exp04@1` (type-inferred infix).\n"
        "Rules: exact 64-bit signed ints (truncating `/` and `%`), `bool` (`true`/`false`), "
        "`str` (\"...\"), `unit`. Function parameter/return types are inferred automatically "
        "(optional annotations allowed if ambiguous): `fn(a,b)=expr`. Implicit entry expression "
        "on final line: `print(...)`.\n"
        "Expressions: `if(cond,then_e,else_e)`, `let x=e1 in e2`, `seq(e1,e2)`, `print(e)`, "
        "operators `+ - * / % == != < <= > >= and or not` (short-circuit `and`/`or`).\n"
        "Examples:\n"
        "max(a,b)=if(a>b,a,b)\n"
        "print(max(4,9))\n\n"
        "fact(n)=if(n<=1,1,n*fact(n-1))\n"
        "print(fact(5))\n"
        "Output ONLY valid `exp04@1` source code, no markdown fences or explanation."
    ),
    "exp05@1": (
        "You are writing AXL surface `exp05@1` (tokenizer-aware compact infix).\n"
        "Rules: exact 64-bit signed ints (truncating `/` and `%`), `bool` (`true`/`false`), "
        "`str` (\"...\"), `unit`. Types are inferred: `fn(a,b)=expr`. Implicit entry expression "
        "on final line: `print(...)`.\n"
        "Expressions: ternary `cond?then_e:else_e`, `let x=e1 in e2`, `seq(e1,e2)`, `print(e)`, "
        "operators `+ - * / % == != < <= > >= && || !` (short-circuit `&&`/`||`).\n"
        "Examples:\n"
        "max(a,b)=a>b?a:b\n"
        "print(max(4,9))\n\n"
        "fact(n)=n<=1?1:n*fact(n-1)\n"
        "print(fact(5))\n"
        "Output ONLY valid `exp05@1` source code, no markdown fences or explanation."
    ),
    "exp07@1": (
        "You are writing AXL surface `exp07@1` (fixed-arity prefix).\n"
        "Rules: exact 64-bit signed ints (truncating `/` and `%`), `bool` (`true`/`false`), "
        "`str` (\"...\"), `unit`. Types are inferred: `fn(a,b)=prefix_expr` (put a space after `=` "
        "before `==` like `f(a,b)= == a b`). Negative literals are contiguous `-42`; binary sub is `- a b`; "
        "unary minus is `neg a`. No call parens; implicit entry on final line: `print ...`.\n"
        "Prefix forms: `if c t e`, `let x e1 e2`, `seq e1 e2`, `print e`, `not a`, `and a b`, `or a b`, "
        "`+ - * / % == != < <= > >=`.\n"
        "Examples:\n"
        "max(a,b)=if > a b a b\n"
        "print max 4 9\n\n"
        "fact(n)=if <= n 1 1 * n fact - n 1\n"
        "print fact 5\n"
        "Output ONLY valid `exp07@1` source code, no markdown fences or explanation."
    ),
    "arbol@1": (
        "You are writing AXL surface `arbol@1` (explicit S-expression tree).\n"
        "Rules: exact 64-bit signed ints (truncating `/` and `%`), `bool` (`true`/`false`), "
        "`str` (\"...\"), `unit`. Types are inferred: `fn(a,b)=(...)`. User calls use `(@fn args...)`. "
        "Negative literals are contiguous `-42`; unary minus is `(neg a)`. Implicit entry on final line: `(print ...)`.\n"
        "Forms: `(if c t e)`, `(let:x e1 e2)`, `(seq e1 e2)`, `(print e)`, `(not a)`, `(and a b)`, `(or a b)`, "
        "`(+ a b)`, `(- a b)`, `(* a b)`, `(/ a b)`, `(% a b)`, `(== a b)`, `(!= a b)`, `(< a b)`, `(<= a b)`, `(> a b)`, `(>= a b)`.\n"
        "Examples:\n"
        "max(a,b)=(if (> a b) a b)\n"
        "(print (@max 4 9))\n\n"
        "fact(n)=(if (<= n 1) 1 (* n (@fact (- n 1))))\n"
        "(print (@fact 5))\n"
        "Output ONLY valid `arbol@1` source code, no markdown fences or explanation."
    ),
    "python": (
        "You are writing Python 3.\n"
        "Rules: define the requested top-level function (and any needed helpers) using standard Python 3. "
        "Use exact 64-bit truncating-toward-zero integer division/remainder (note: Python `//` floors negatives, "
        "so use `int(a / b)` only when exact or `q = abs(a)//abs(b); -q if (a<0)^(b<0) else q` for large i64). "
        "Return exact `int`, `bool`, or `str` types matching the signature.\n"
        "Examples:\n"
        "def max2(a: int, b: int) -> int:\n"
        "    return a if a > b else b\n\n"
        "def fact(n: int) -> int:\n"
        "    return 1 if n <= 1 else n * fact(n - 1)\n"
        "Output ONLY valid Python 3 source code, no markdown fences or explanation."
    ),
    "rust": (
        "You are writing safe Rust 2021.\n"
        "Rules: define the requested `fn` (and any helpers) using exact `i64` for ints, `bool` for booleans, "
        "`String` (or `&str` matching params) for strings. Do NOT define `fn main()`; the test harness appends `main()`. "
        "Rust `/` and `%` on `i64` truncate toward zero; guard `b == 0` and `i64::MIN / -1` when required.\n"
        "Examples:\n"
        "fn max2(a: i64, b: i64) -> i64 {\n"
        "    if a > b { a } else { b }\n"
        "}\n\n"
        "fn fact(n: i64) -> i64 {\n"
        "    if n <= 1 { 1 } else { n * fact(n - 1) }\n"
        "}\n"
        "Output ONLY valid Rust 2021 function definitions (no `fn main`), no markdown fences or explanation."
    ),
}

# Frozen model & inference recommendation for RTX 5070 Ti Laptop GPU (12,227 MiB VRAM, 16 GB RAM)
RECOMMENDED_LOCAL_MODEL_SPEC: dict[str, Any] = {
    "model_family": "Qwen2.5-Coder-7B-Instruct",
    "upstream_hf_repo": "Qwen/Qwen2.5-Coder-7B-Instruct",
    "upstream_hf_revision": "c03e6d358207e414f1eca0bb1891e29f1db0e242",
    "recommended_quantization": "Q4_K_M",
    "alternative_quantization": "Q5_K_M",
    "ollama_tag": "qwen2.5-coder:7b-instruct-q4_K_M",
    "llama_cpp_gguf_hint": "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf",
    "context_length_n_ctx": 8192,
    "gpu_offload": "full_gpu_resident (num_gpu=99 / -ngl 99)",
    "estimated_vram_breakdown_mib": {
        "weights_q4_k_m_mib": 4790,
        "kv_cache_fp16_n_ctx_8192_mib": 448,
        "cuda_compute_buffers_mib": 750,
        "estimated_total_vram_mib": 5988,
        "host_gpu_total_mib": 12227,
        "host_gpu_observed_free_mib": 9453,
        "headroom_mib": 3465,
    },
    "decoding_parameters": {
        "temperature": 0.0,
        "top_p": 1.0,
        "seed": 20260101,
        "max_output_tokens": 1024,
        "stream": True,
        "request_timeout_s": 120,
    },
    "runtime_digest_pinned": None,  # Populated automatically at execution time via server preflight
}

REQUIRED_METRICS_SCHEMA: dict[str, str] = {
    "input_tokens": "Actual provider-reported prompt tokens (integer; null if unavailable).",
    "output_tokens": "Actual provider-reported completion tokens (integer; null if unavailable).",
    "reasoning_tokens": "Actual provider-reported reasoning tokens (null if model/server does not emit).",
    "ttft_ms": "Measured streaming time-to-first-token in milliseconds (null if non-streaming or unavailable).",
    "latency_ms": "Measured total generation wall latency in milliseconds (null if unavailable).",
    "syntax_validity_rate": "Fraction of episodes passing syntax check on Attempt 1 (Wilson 95% CI).",
    "semantic_validity_rate": "Fraction of episodes passing type/semantic check on Attempt 1 (Wilson 95% CI).",
    "first_attempt_correctness": "Fraction of episodes passing ALL public + hidden vectors on Attempt 1 (strictly separated from final accuracy).",
    "final_functional_success": "Fraction of episodes passing ALL public + hidden vectors within max_attempts=3 (Wilson 95% CI).",
    "mean_correction_attempts": "Mean number of repair attempts per episode (all failed attempts counted).",
    "tokens_per_solved": "Total input + output (+ reasoning if measured) tokens across ALL attempts (including failures) divided by solved episodes.",
    "end_to_end_ms_per_solved": "Total generation + validation wall milliseconds across ALL attempts divided by solved episodes (null if any timing missing).",
    "model_error_attempts": "Count of syntax/semantic/functional/patch failures attributable to model output.",
    "infra_error_attempts": "Count of server/sandbox/host infrastructure errors (strictly separated from model errors).",
}


def load_pilot_tasks(corpus_path: Path = CORPUS_PATH) -> tuple[list[dict[str, Any]], str]:
    raw = corpus_path.read_bytes()
    corpus_sha = hashlib.sha256(raw).hexdigest()
    corpus = json.loads(raw.decode("utf-8"))
    by_id = {t["id"]: t for t in corpus["tasks"]}
    selected: list[dict[str, Any]] = []
    for tid in PILOT_TASK_IDS:
        if tid not in by_id:
            raise KeyError(f"Pilot task {tid!r} missing from {corpus_path}")
        t = by_id[tid]
        if t.get("status", t.get("classification")) != "executable_v0_1":
            raise ValueError(f"Pilot task {tid!r} is not executable_v0_1")
        selected.append(t)
    return selected, corpus_sha


def measure_guide_token_overhead(guides: dict[str, str]) -> dict[str, dict[str, Any]]:
    """Measure exact guide token overhead using tiktoken (`cl100k_base`, `o200k_base`) and cached Qwen2.5 tokenizer if available."""
    tiktoken_encs: dict[str, Any] = {}
    try:
        import tiktoken  # type: ignore

        for name in ("cl100k_base", "o200k_base"):
            tiktoken_encs[name] = tiktoken.get_encoding(name)
    except Exception:
        tiktoken_encs = {}

    qwen_tok = None
    try:
        from tokenizers import Tokenizer  # type: ignore

        hf_root = Path.home() / ".cache" / "huggingface" / "hub" / "models--Qwen--Qwen2.5-Coder-7B-Instruct" / "snapshots"
        if hf_root.exists():
            tok_files = list(hf_root.glob("*/tokenizer.json"))
            if tok_files:
                qwen_tok = Tokenizer.from_file(str(tok_files[0]))
    except Exception:
        qwen_tok = None

    out: dict[str, dict[str, Any]] = {}
    for var, txt in guides.items():
        row: dict[str, Any] = {
            "chars": len(txt),
            "bytes_utf8": len(txt.encode("utf-8")),
            "sha256": sha256_text(txt),
            "cl100k_base_tokens": len(tiktoken_encs["cl100k_base"].encode(txt)) if "cl100k_base" in tiktoken_encs else None,
            "o200k_base_tokens": len(tiktoken_encs["o200k_base"].encode(txt)) if "o200k_base" in tiktoken_encs else None,
            "qwen25_coder_tokens": len(qwen_tok.encode(txt).ids) if qwen_tok is not None else None,
        }
        out[var] = row
    return out


def build_deterministic_schedule(
    task_ids: list[str],
    variants: list[str],
    *,
    context_modes: list[str],
    replicas: int,
    seed: int,
) -> list[dict[str, Any]]:
    """
    Generate the exact deterministic episode execution order (seeded shuffle per context_mode & replica)
    so task/variant ordering is frozen, balanced, and reproducible across runs.
    """
    rng = random.Random(seed)
    schedule: list[dict[str, Any]] = []
    idx = 0
    for ctx_mode in context_modes:
        for replica in range(1, replicas + 1):
            t_order = list(task_ids)
            rng.shuffle(t_order)
            for tid in t_order:
                v_order = list(variants)
                rng.shuffle(v_order)
                for var in v_order:
                    idx += 1
                    schedule.append(
                        {
                            "episode_index": idx,
                            "context_mode": ctx_mode,
                            "replica": replica,
                            "task_id": tid,
                            "variant": var,
                        }
                    )
    return schedule


def build_frozen_pilot_manifest(
    *,
    axl_bin: str | None = None,
    server_kind: str = "ollama",
    base_url: str | None = None,
    model_id: str = "qwen2.5-coder:7b-instruct-q4_K_M",
    context_modes: list[str] | None = None,
    replicas: int = 3,
    max_attempts: int = 3,
    seed: int = 20260101,
    experiment_id: str = "axl-phase3a-local-pilot-v1",
) -> dict[str, Any]:
    tasks, corpus_sha = load_pilot_tasks()
    ctx_modes = context_modes or ["cold_context", "repeated_context"]
    adapter = LocalOpenAICompatibleAdapter(
        model_id=model_id,
        base_url=base_url,
        server_kind=server_kind,
        seed=seed,
        stream=True,
        timeout_s=120.0,
    )
    runner = LocalBenchmarkRunner(
        adapter=adapter,
        variants=list(PILOT_VARIANTS),
        axl_bin=axl_bin,
        context_modes=ctx_modes,
        familiarity_condition="C1_fewshot_calibrated",
        replicas=replicas,
        max_attempts=max_attempts,
        temperature=0.0,
        top_p=1.0,
        max_output_tokens=1024,
        random_seed=seed,
        bootstrap_resamples=10_000,
        require_approved_sandbox=True,
        sandbox_cfg=SandboxConfig(
            wall_timeout_s=5.0,
            cpu_timeout_s=5.0,
            memory_limit_bytes=256 * 1024 * 1024,
            max_output_bytes=65_536,
            max_processes=4,
            require_approved_sandbox=True,
        ),
        system_guides=PILOT_LANGUAGE_GUIDES,
    )
    preflight = runner.preflight(probe_server=False)
    guide_metrics = measure_guide_token_overhead(PILOT_LANGUAGE_GUIDES)
    schedule = build_deterministic_schedule(
        PILOT_TASK_IDS,
        PILOT_VARIANTS,
        context_modes=ctx_modes,
        replicas=replicas,
        seed=seed,
    )

    task_summaries = [
        {
            "id": t["id"],
            "category": t["category"],
            "entry_fn": t["entry_fn"],
            "param_types": t["param_types"],
            "return_type": t["return_type"],
            "public_vector_count": len(t["public_vectors"]),
            "evaluation_vector_count": len(t["hidden_vectors"]),
            "description": t["description"],
        }
        for t in tasks
    ]

    manifest: dict[str, Any] = {
        "schema": 4,
        "experiment_id": experiment_id,
        "phase": "3A",
        "pilot_role": "public_exploratory_pilot_NOT_confirmatory",
        "execution_status": "unexecuted_pending_approval",
        "real_model_execution_authorized": False,
        "paid_api_calls_executed": False,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_corpus": {
            "path": str(CORPUS_PATH.relative_to(REPO_ROOT)).replace("\\", "/"),
            "sha256": corpus_sha,
            "selected_task_count": len(tasks),
            "total_public_vectors": sum(len(t["public_vectors"]) for t in tasks),
            "total_evaluation_vectors": sum(len(t["hidden_vectors"]) for t in tasks),
        },
        "confirmatory_holdout_protocol": {
            "protocol_path": "benchmarks/phase2b/private_holdout_protocol.json",
            "confidential_vectors_in_public_repo": False,
            "note": "Public pilot results are exploratory only and must NOT be cited as confirmatory evidence.",
        },
        "variants": list(PILOT_VARIANTS),
        "tasks": task_summaries,
        "model_configuration": {
            **RECOMMENDED_LOCAL_MODEL_SPEC,
            "selected_server_kind": server_kind,
            "selected_base_url": adapter.base_url,
            "selected_model_id": model_id,
        },
        "experimental_controls": {
            "context_modes": ctx_modes,
            "familiarity_condition": "C1_fewshot_calibrated",
            "replicas_per_context_mode": replicas,
            "max_attempts": max_attempts,
            "max_repair_retries": max_attempts - 1,
            "total_planned_episodes": len(schedule),
            "max_planned_attempts": len(schedule) * max_attempts,
            "random_seed": seed,
            "bootstrap_resamples": 10_000,
            "bootstrap_seed": seed,
            "confidence_level": 0.95,
            "hidden_vectors_exposed_in_prompts_or_feedback": False,
            "failed_attempts_and_retry_tokens_counted": True,
            "model_errors_separated_from_infra_errors": True,
            "null_policy": "Unavailable provider measurements MUST remain null; never estimated.",
        },
        "sandbox_and_cli_controls": {
            "require_approved_linux_bwrap_prlimit": True,
            "wall_timeout_s": 5.0,
            "cpu_timeout_s": 5.0,
            "memory_limit_bytes": 256 * 1024 * 1024,
            "max_output_bytes": 65_536,
            "max_processes": 4,
            "network_disabled": True,
            "axl_cli_version": preflight["axl_capabilities"].get("raw_version"),
            "discovered_surfaces": preflight["axl_capabilities"].get("surfaces", []),
            "surface_resolution": preflight["surface_resolution"],
            "host_sandbox_at_freeze_time": preflight["sandbox_capabilities"],
        },
        "language_guides": {
            var: {
                "text": PILOT_LANGUAGE_GUIDES[var],
                "overhead": guide_metrics[var],
            }
            for var in PILOT_VARIANTS
        },
        "metrics_contract": REQUIRED_METRICS_SCHEMA,
        "schedule_sha256": sha256_text(json.dumps(schedule, sort_keys=True, ensure_ascii=False)),
        "episode_schedule": schedule,
        "measured_results": {
            "status": "unexecuted_pending_approval",
            "input_tokens_total": None,
            "output_tokens_total": None,
            "reasoning_tokens_total": None,
            "ttft_median_ms": None,
            "latency_median_ms": None,
            "first_attempt_correctness": None,
            "final_functional_success": None,
            "tokens_per_solved": None,
            "end_to_end_ms_per_solved": None,
        },
    }
    return manifest


def run_pilot_execution(
    *,
    manifest: dict[str, Any],
    axl_bin: str | None,
    out_dir: Path,
    execute_live: bool,
    director_approved: bool,
) -> dict[str, Any]:
    """
    Execute the frozen pilot manifest ONLY when BOTH `execute_live=True` and
    `director_approved=True` are passed AND approved Linux `bwrap+prlimit` is active.
    """
    if execute_live and not director_approved:
        raise PermissionError(
            "Refusing to execute real-model pilot generation without explicit Project Director "
            "approval (`--director-approved`)."
        )

    tasks, corpus_sha = load_pilot_tasks()
    mcfg = manifest["model_configuration"]
    ectrl = manifest["experimental_controls"]
    sctrl = manifest["sandbox_and_cli_controls"]

    adapter = LocalOpenAICompatibleAdapter(
        model_id=mcfg["selected_model_id"],
        base_url=mcfg["selected_base_url"],
        server_kind=mcfg["selected_server_kind"],
        seed=mcfg["decoding_parameters"]["seed"],
        stream=bool(mcfg["decoding_parameters"]["stream"]),
        timeout_s=float(mcfg["decoding_parameters"]["request_timeout_s"]),
    )
    runner = LocalBenchmarkRunner(
        adapter=adapter,
        variants=list(manifest["variants"]),
        axl_bin=axl_bin,
        context_modes=list(ectrl["context_modes"]),
        familiarity_condition=ectrl["familiarity_condition"],
        replicas=int(ectrl["replicas_per_context_mode"]),
        max_attempts=int(ectrl["max_attempts"]),
        temperature=float(mcfg["decoding_parameters"]["temperature"]),
        top_p=float(mcfg["decoding_parameters"]["top_p"]),
        max_output_tokens=int(mcfg["decoding_parameters"]["max_output_tokens"]),
        random_seed=int(ectrl["random_seed"]),
        bootstrap_resamples=int(ectrl["bootstrap_resamples"]),
        require_approved_sandbox=bool(sctrl["require_approved_linux_bwrap_prlimit"]),
        sandbox_cfg=SandboxConfig(
            wall_timeout_s=float(sctrl["wall_timeout_s"]),
            cpu_timeout_s=float(sctrl["cpu_timeout_s"]),
            memory_limit_bytes=int(sctrl["memory_limit_bytes"]),
            max_output_bytes=int(sctrl["max_output_bytes"]),
            max_processes=int(sctrl["max_processes"]),
            require_approved_sandbox=bool(sctrl["require_approved_linux_bwrap_prlimit"]),
        ),
        system_guides={v: manifest["language_guides"][v]["text"] for v in manifest["variants"]},
    )
    return runner.run(
        experiment_id=manifest["experiment_id"],
        tasks=tasks,
        out_dir=out_dir,
        corpus_path=manifest["source_corpus"]["path"],
        corpus_sha256=corpus_sha,
        holdout_source="public_exploratory_pilot_NOT_confirmatory",
        holdout_sha256=None,
        partition="public_pilot_exploratory",
        plan_only=not (execute_live and director_approved),
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="AXL Phase 3A Controlled Local Pilot Manifest Freezer & Orchestrator."
    )
    parser.add_argument("--freeze-manifest", action="store_true", help="Write frozen pilot manifest JSON (no LLM calls).")
    parser.add_argument("--manifest-out", default=str(DEFAULT_MANIFEST_OUT))
    parser.add_argument("--axl-bin", default=os.environ.get("AXL_BIN"))
    parser.add_argument("--server-kind", choices=["ollama", "llama_cpp", "vllm", "generic"], default="ollama")
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--model", default="qwen2.5-coder:7b-instruct-q4_K_M")
    parser.add_argument("--replicas", type=int, default=3)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20260101)
    parser.add_argument("--out-dir", default=None, help="Output directory when running plan-only or approved live pilot.")
    parser.add_argument("--execute-live", action="store_true", help="Request live execution (also requires --director-approved).")
    parser.add_argument("--director-approved", action="store_true", help="Explicit Project Director approval flag for live generation.")
    args = parser.parse_args()

    manifest = build_frozen_pilot_manifest(
        axl_bin=args.axl_bin,
        server_kind=args.server_kind,
        base_url=args.base_url,
        model_id=args.model,
        replicas=args.replicas,
        max_attempts=args.max_attempts,
        seed=args.seed,
    )

    if args.freeze_manifest or not args.out_dir:
        out_path = Path(args.manifest_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
        out_path.write_text(payload, encoding="utf-8")
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        print(
            f"PHASE3A_PILOT_MANIFEST_FROZEN: path={out_path} sha256={digest[:16]} "
            f"tasks={len(manifest['tasks'])} variants={len(manifest['variants'])} "
            f"episodes={manifest['experimental_controls']['total_planned_episodes']} "
            f"status={manifest['execution_status']}"
        )
        return 0

    res = run_pilot_execution(
        manifest=manifest,
        axl_bin=args.axl_bin,
        out_dir=Path(args.out_dir),
        execute_live=args.execute_live,
        director_approved=args.director_approved,
    )
    print(json.dumps({"plan_only": res["plan_only"], "manifest_path": res["manifest_path"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
