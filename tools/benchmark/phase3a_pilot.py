"""
AXL Phase 3A — Controlled Local AI Benchmark Pilot Configuration & Orchestrator.

Prepares, freezes, validates, and orchestrates the staged public pilot across all 7 variants:
  - AXL surfaces: `infija@1`, `exp04@1`, `exp05@1`, `exp07@1`, `arbol@1`
  - Baselines:    `python`, `rust`

P0 Scientific & Safety Guardrails (Phase 3A Final Validation):
1. All 7 language guides (`guides@2`) strictly match the production grammar (`docs/grammar.ebnf`)
   and parser (`frontend/src/parse.rs`, `frontend/src/lex.rs`), with 3 equivalent calibration
   examples per language verified live against the real `axl` CLI, Python, and Rust.
2. Execution ALWAYS loads and cryptographically validates the frozen manifest from disk
   (`load_and_validate_frozen_manifest`) — never silently rebuilding it.
3. Genuine KV-cache control: `llama.cpp` (`llama-server`) is primary (`cache_prompt: false/true`
   + `timings.cache_n`). Servers without per-request cache clearing (e.g., Ollama) MUST use
   explicit `uncontrolled_cache` mode and are blocked from claiming controlled cold/repeated splits.
4. Deterministic greedy runs (`temperature=0.0`) use `replicas=1` so identical deterministic
   repetitions are NEVER treated as independent statistical samples.
5. Staged execution:
   - `stage_a_smoke`:         1 task x 7 variants (7 episodes, instrumentation smoke test)
   - `stage_b_exploratory`:  10 tasks x 7 variants (70 episodes, exploratory public comparison)
   - `stage_c_preregistered`: external confidential holdout (30+30 tasks), gated on Stage B review
6. Fail-closed preflight on unavailable surfaces, incompatible runtime, unreachable server,
   missing model, invalid cache mode, unapproved sandbox, or missing Project Director approval.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import random
import subprocess
import sys
from pathlib import Path
from typing import Any

THIS_DIR = Path(__file__).resolve().parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from generation_framework.local_runner import LocalBenchmarkRunner, sha256_text
from generation_framework.providers import LocalOpenAICompatibleAdapter
from generation_framework.sandbox import SandboxConfig, get_sandbox_capabilities
from generation_framework.verifiers import discover_axl_capabilities

REPO_ROOT = THIS_DIR.parents[1]
CORPUS_PATH = REPO_ROOT / "benchmarks" / "phase1" / "corpus_phase1.json"
DEFAULT_MANIFEST_OUT = REPO_ROOT / "benchmarks" / "phase3a" / "pilot_manifest_v1.json"

PILOT_GUIDES_VERSION = "guides@2"

PILOT_VARIANTS: list[str] = [
    "infija@1",
    "exp04@1",
    "exp05@1",
    "exp07@1",
    "arbol@1",
    "python",
    "rust",
]

# Stage A (smoke): 1 representative recursive task across all 7 variants
STAGE_A_TASK_IDS: list[str] = ["rec_factorial"]

# Stage B (exploratory public pilot): 10 diverse executable v0.1 tasks spanning ALL 9 categories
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

# Equivalent 3-example calibration set per language (tested live by test_phase3a_suite.py!)
# Ex 1: local binding (`let` / `= ;`) + arithmetic + conditional
# Ex 2: recursion + boolean `&&`, `||`, `!`/`not` + negative literal
# Ex 3: sequencing (`seq` / `;`) + `print` + unary minus (`-`/`neg`) + explicit ambiguity annotation
PILOT_GUIDE_EXAMPLES: dict[str, list[dict[str, Any]]] = {
    "infija@1": [
        {
            "name": "clamped_add",
            "source": "clamped_add(a:int,b:int):int=let(s,a+b,if(s>100,100,s))\nprint(clamped_add(60,50))",
            "expected_stdout": "100\n",
            "invoke_fn": "clamped_add",
            "invoke_args": [60, 50],
            "expected_return": 100,
            "return_type": "int",
        },
        {
            "name": "fact_and_bool",
            "source": "fact(n:int):int=if(n<=1,1,n*fact(n-1))\nvalid_pos(x:int):bool=!(x==0)&&(x>0||x==-1)\nprint(fact(5))",
            "expected_stdout": "120\n",
            "invoke_fn": "valid_pos",
            "invoke_args": [-1],
            "expected_return": True,
            "return_type": "bool",
        },
        {
            "name": "seq_and_explicit_main",
            "source": "id_int(x:int):int=x\nemit(x:int):unit=seq(print(x),print(-x))\nmain():unit=emit(id_int(4))",
            "expected_stdout": "4\n-4\n",
            "invoke_fn": "id_int",
            "invoke_args": [4],
            "expected_return": 4,
            "return_type": "int",
        },
    ],
    "exp04@1": [
        {
            "name": "clamped_add",
            "source": "clamped_add(a,b)=let(s,a+b,if(s>100,100,s))\nprint(clamped_add(60,50))",
            "expected_stdout": "100\n",
            "invoke_fn": "clamped_add",
            "invoke_args": [60, 50],
            "expected_return": 100,
            "return_type": "int",
        },
        {
            "name": "fact_and_bool",
            "source": "fact(n)=if(n<=1,1,n*fact(n-1))\nvalid_pos(x)=!(x==0)&&(x>0||x==-1)\nprint(fact(5))",
            "expected_stdout": "120\n",
            "invoke_fn": "valid_pos",
            "invoke_args": [-1],
            "expected_return": True,
            "return_type": "bool",
        },
        {
            "name": "seq_and_annotation",
            "source": "id_int(x:int):int=x\nemit(x)=seq(print(x),print(-x))\nemit(id_int(4))",
            "expected_stdout": "4\n-4\n",
            "invoke_fn": "id_int",
            "invoke_args": [4],
            "expected_return": 4,
            "return_type": "int",
        },
    ],
    "exp05@1": [
        {
            "name": "clamped_add",
            "source": "clamped_add(a,b)=s=a+b;s>100?100:s\nprint(clamped_add(60,50))",
            "expected_stdout": "100\n",
            "invoke_fn": "clamped_add",
            "invoke_args": [60, 50],
            "expected_return": 100,
            "return_type": "int",
        },
        {
            "name": "fact_and_bool",
            "source": "fact(n)=n<=1?1:n*fact(n-1)\nvalid_pos(x)=!(x==0)&&(x>0||x==-1)\nprint(fact(5))",
            "expected_stdout": "120\n",
            "invoke_fn": "valid_pos",
            "invoke_args": [-1],
            "expected_return": True,
            "return_type": "bool",
        },
        {
            "name": "seq_and_annotation",
            "source": "id_int(x:int):int=x\nemit(x)=print(x);print(-x)\nemit(id_int(4))",
            "expected_stdout": "4\n-4\n",
            "invoke_fn": "id_int",
            "invoke_args": [4],
            "expected_return": 4,
            "return_type": "int",
        },
    ],
    "exp07@1": [
        {
            "name": "clamped_add",
            "source": "clamped_add(a,b)=let:s + a b if > s 100 100 s\nprint clamped_add 60 50",
            "expected_stdout": "100\n",
            "invoke_fn": "clamped_add",
            "invoke_args": [60, 50],
            "expected_return": 100,
            "return_type": "int",
        },
        {
            "name": "fact_and_bool",
            "source": "fact(n)=if <= n 1 1 * n fact - n 1\nvalid_pos(x)=&& not == x 0 || > x 0 == x -1\nprint fact 5",
            "expected_stdout": "120\n",
            "invoke_fn": "valid_pos",
            "invoke_args": [-1],
            "expected_return": True,
            "return_type": "bool",
        },
        {
            "name": "seq_and_annotation",
            "source": "id_int(x:int):int=x\nemit(x)=seq print x print neg x\nemit id_int 4",
            "expected_stdout": "4\n-4\n",
            "invoke_fn": "id_int",
            "invoke_args": [4],
            "expected_return": 4,
            "return_type": "int",
        },
    ],
    "arbol@1": [
        {
            "name": "clamped_add",
            "source": "clamped_add(a,b)=(let:s (+ a b) (if (> s 100) 100 s))\n(print (@clamped_add 60 50))",
            "expected_stdout": "100\n",
            "invoke_fn": "clamped_add",
            "invoke_args": [60, 50],
            "expected_return": 100,
            "return_type": "int",
        },
        {
            "name": "fact_and_bool",
            "source": "fact(n)=(if (<= n 1) 1 (* n (@fact (- n 1))))\nvalid_pos(x)=(&& (not (== x 0)) (|| (> x 0) (== x -1)))\n(print (@fact 5))",
            "expected_stdout": "120\n",
            "invoke_fn": "valid_pos",
            "invoke_args": [-1],
            "expected_return": True,
            "return_type": "bool",
        },
        {
            "name": "seq_and_annotation",
            "source": "id_int(x:int):int=x\nemit(x)=(seq (print x) (print (neg x)))\n(@emit (@id_int 4))",
            "expected_stdout": "4\n-4\n",
            "invoke_fn": "id_int",
            "invoke_args": [4],
            "expected_return": 4,
            "return_type": "int",
        },
    ],
    "python": [
        {
            "name": "clamped_add",
            "source": "def clamped_add(a: int, b: int) -> int:\n    s = a + b\n    return 100 if s > 100 else s",
            "invoke_fn": "clamped_add",
            "invoke_args": [60, 50],
            "expected_return": 100,
            "return_type": "int",
        },
        {
            "name": "fact_and_bool",
            "source": "def fact(n: int) -> int:\n    return 1 if n <= 1 else n * fact(n - 1)\n\ndef valid_pos(x: int) -> bool:\n    return (not (x == 0)) and (x > 0 or x == -1)",
            "invoke_fn": "valid_pos",
            "invoke_args": [-1],
            "expected_return": True,
            "return_type": "bool",
        },
        {
            "name": "seq_and_annotation",
            "source": "def id_int(x: int) -> int:\n    return x\n\ndef emit(x: int) -> None:\n    print(x)\n    print(-x)",
            "invoke_fn": "id_int",
            "invoke_args": [4],
            "expected_return": 4,
            "return_type": "int",
        },
    ],
    "rust": [
        {
            "name": "clamped_add",
            "source": "fn clamped_add(a: i64, b: i64) -> i64 {\n    let s = a + b;\n    if s > 100 { 100 } else { s }\n}",
            "invoke_fn": "clamped_add",
            "invoke_args": [60, 50],
            "expected_return": 100,
            "return_type": "int",
        },
        {
            "name": "fact_and_bool",
            "source": "fn fact(n: i64) -> i64 {\n    if n <= 1 { 1 } else { n * fact(n - 1) }\n}\n\nfn valid_pos(x: i64) -> bool {\n    !(x == 0) && (x > 0 || x == -1)\n}",
            "invoke_fn": "valid_pos",
            "invoke_args": [-1],
            "expected_return": True,
            "return_type": "bool",
        },
        {
            "name": "seq_and_annotation",
            "source": "fn id_int(x: i64) -> i64 {\n    x\n}\n\nfn emit(x: i64) {\n    println!(\"{}\", x);\n    println!(\"{}\", -x);\n}",
            "invoke_fn": "id_int",
            "invoke_args": [4],
            "expected_return": 4,
            "return_type": "int",
        },
    ],
}


def _format_examples(variant: str) -> str:
    return "\n\n".join(ex["source"] for ex in PILOT_GUIDE_EXAMPLES[variant])


# Production-verified versioned (`guides@2`) language guides matching `docs/grammar.ebnf`.
PILOT_LANGUAGE_GUIDES: dict[str, str] = {
    "infija@1": (
        "Language: AXL surface `infija@1`.\n"
        "Types & Semantics: exact 64-bit signed `int` (truncating `/` and `%`; overflow and div-by-zero trap), "
        "`bool` (`true`/`false`), `str` (\"...\"), `unit`. One function per line; forward references and direct/mutual "
        "recursion are supported.\n"
        "Signatures & Entry: EVERY function MUST declare explicit parameter and return types `fn(a:int,b:int):int=expr`. "
        "End with EITHER an implicit entry expression of type `unit` on the final line (e.g. `print(...)`) OR an explicit "
        "`main():unit=...` function (never both).\n"
        "Syntax: `let(x,e1,e2)`, `if(cond,then_e,else_e)`, `seq(e1,e2)`, `print(e)`. "
        "Operators: unary `-`, `!`; binary `* / %`, `+ -`, `< <= > >=`, `== !=`, short-circuit `&&`, `||`.\n"
        f"Examples:\n{_format_examples('infija@1')}\n"
        "Output ONLY valid `infija@1` source code, no markdown fences or commentary."
    ),
    "exp04@1": (
        "Language: AXL surface `exp04@1` (type-inferred infix).\n"
        "Types & Semantics: exact 64-bit signed `int` (truncating `/` and `%`; overflow and div-by-zero trap), "
        "`bool` (`true`/`false`), `str` (\"...\"), `unit`. One function per line; forward references and direct/mutual "
        "recursion are supported.\n"
        "Inference & Entry: Parameter and return types are inferred monomorphically (`fn(a,b)=expr`). If a parameter or "
        "result type is unconstrained (e.g. an identity function), add explicit annotations (`fn(x:int):int=x`) to avoid "
        "`T_AMBIGUOUS`. End with EITHER an implicit entry expression of type `unit` on the final line OR `main():unit=...` (never both).\n"
        "Syntax: `let(x,e1,e2)`, `if(cond,then_e,else_e)`, `seq(e1,e2)`, `print(e)`. "
        "Operators: unary `-`, `!`; binary `* / %`, `+ -`, `< <= > >=`, `== !=`, short-circuit `&&`, `||`.\n"
        f"Examples:\n{_format_examples('exp04@1')}\n"
        "Output ONLY valid `exp04@1` source code, no markdown fences or commentary."
    ),
    "exp05@1": (
        "Language: AXL surface `exp05@1` (tokenizer-aware compact infix).\n"
        "Types & Semantics: exact 64-bit signed `int` (truncating `/` and `%`; overflow and div-by-zero trap), "
        "`bool` (`true`/`false`), `str` (\"...\"), `unit`. One function per line; forward references and direct/mutual "
        "recursion are supported.\n"
        "Inference & Entry: Parameter and return types are inferred monomorphically (`fn(a,b)=expr`); add explicit annotations "
        "(`fn(x:int):int=x`) when unconstrained to avoid `T_AMBIGUOUS`. End with EITHER an implicit entry expression of type "
        "`unit` on the final line OR `main():unit=...` (never both).\n"
        "Syntax: compact binding `x=e1;e2` (or `let(x,e1,e2)`), compact ternary `cond?then_e:else_e` (or `if(c,t,e)`), "
        "compact sequencing `e1;e2` (or `seq(e1,e2)`; wrap `(c?a:b);d` when sequencing after ternary), `print(e)`. "
        "Operators: unary `-`, `!`; binary `* / %`, `+ -`, `< <= > >=`, `== !=`, short-circuit `&&`, `||`.\n"
        f"Examples:\n{_format_examples('exp05@1')}\n"
        "Output ONLY valid `exp05@1` source code, no markdown fences or commentary."
    ),
    "exp07@1": (
        "Language: AXL surface `exp07@1` (fixed-arity prefix).\n"
        "Types & Semantics: exact 64-bit signed `int` (truncating `/` and `%`; overflow and div-by-zero trap), "
        "`bool` (`true`/`false`), `str` (\"...\"), `unit`. One function per line; forward references and direct/mutual "
        "recursion are supported via two-pass arity discovery.\n"
        "Inference & Entry: Parameter and return types are inferred monomorphically (`fn(a,b)=expr`); add explicit annotations "
        "(`fn(x:int):int=x`) when unconstrained to avoid `T_AMBIGUOUS`. End with EITHER an implicit entry expression of type "
        "`unit` on the final line OR `main():unit=...` (never both).\n"
        "Syntax: NO call parentheses/commas — `fn a b` consumes exact arity. Forms: `let:x e1 e2`, `if c t e`, `seq e1 e2`, "
        "`print e`. Unary ops: `neg a`, `not a`. Binary ops: `+ - * / % == != < <= > >= && ||` (short-circuit `&&`/`||`). "
        "Negative literals are contiguous `-42`; binary sub is separated `- a b`. Put a space after `=` before `==` (`f(a,b)= == a b`).\n"
        f"Examples:\n{_format_examples('exp07@1')}\n"
        "Output ONLY valid `exp07@1` source code, no markdown fences or commentary."
    ),
    "arbol@1": (
        "Language: AXL surface `arbol@1` (explicit S-expression tree).\n"
        "Types & Semantics: exact 64-bit signed `int` (truncating `/` and `%`; overflow and div-by-zero trap), "
        "`bool` (`true`/`false`), `str` (\"...\"), `unit`. One function per line; forward references and direct/mutual "
        "recursion are supported.\n"
        "Inference & Entry: Parameter and return types are inferred monomorphically (`fn(a,b)=tree`); add explicit annotations "
        "(`fn(x:int):int=x`) when unconstrained to avoid `T_AMBIGUOUS`. End with EITHER an implicit entry expression of type "
        "`unit` on the final line OR `main():unit=...` (never both).\n"
        "Syntax: every operation is parenthesized `(op args...)`; user calls MUST use `@`: `(@fn args...)`. "
        "Forms: `(let:x e1 e2)`, `(if c t e)`, `(seq e1 e2)`, `(print e)`, `(neg a)`, `(not a)`, "
        "`(+ a b)` `(- a b)` `(* a b)` `(/ a b)` `(% a b)` `(== a b)` `(!= a b)` `(< a b)` `(<= a b)` `(> a b)` `(>= a b)` "
        "`(&& a b)` `(|| a b)` (short-circuit `&&`/`||`). Negative literals are contiguous `-42`.\n"
        f"Examples:\n{_format_examples('arbol@1')}\n"
        "Output ONLY valid `arbol@1` source code, no markdown fences or commentary."
    ),
    "python": (
        "Language: Python 3.\n"
        "Types & Semantics: define the requested top-level function (and any needed helpers) with exact `int`, `bool`, "
        "`str`, or `None` returns matching the signature. Use exact 64-bit truncating-toward-zero integer division/remainder "
        "(Python `//` floors negatives; for exact truncation use `q = abs(a) // abs(b); -q if (a < 0) ^ (b < 0) else q`, "
        "and `a - q * b` for remainder). Forward helper references and direct/mutual recursion are supported.\n"
        "Entry & Scope: Do NOT add interactive I/O or a `main` driver; the external oracle invokes the requested function directly. "
        "Use standard Python control flow, `and`/`or`/`not` (short-circuit), and `print(...)` when output is required.\n"
        f"Examples:\n{_format_examples('python')}\n"
        "Output ONLY valid Python 3 source code, no markdown fences or commentary."
    ),
    "rust": (
        "Language: Rust 2021.\n"
        "Types & Semantics: define the requested top-level `fn` (and any needed helpers) using exact `i64` for integers, "
        "`bool` for booleans, `String` (or `&str` for string parameters) for strings, and `()` for unit. Rust `/` and `%` "
        "on `i64` truncate toward zero; guard `b == 0` and `i64::MIN / -1` overflow when specified. Direct and mutual "
        "recursion are supported.\n"
        "Entry & Scope: Do NOT define `fn main()`; the isolated test harness appends `main()` and invokes the requested "
        "function directly. Use explicit parameter/return types, `let`, `if`/`else`, `&&`/`||`/`!`, and `println!(\"{}\", ...)`.\n"
        f"Examples:\n{_format_examples('rust')}\n"
        "Output ONLY valid Rust 2021 function definitions (no `fn main`), no markdown fences or commentary."
    ),
}

# Primary recommendation: llama.cpp (`llama-server`) for genuine per-request `cache_prompt` control
# on RTX 5070 Ti Laptop GPU (12,227 MiB VRAM total, ~9,453 MiB free).
RECOMMENDED_LOCAL_MODEL_SPEC: dict[str, Any] = {
    "model_family": "Qwen2.5-Coder-7B-Instruct",
    "upstream_hf_repo": "Qwen/Qwen2.5-Coder-7B-Instruct",
    "upstream_hf_revision": "c03e6d358207e414f1eca0bb1891e29f1db0e242",
    "recommended_quantization": "Q4_K_M",
    "alternative_quantization": "Q5_K_M",
    "primary_server_kind": "llama_cpp",
    "primary_server_reason": (
        "llama.cpp `llama-server` enforces genuine per-request KV-cache control (`cache_prompt: false` "
        "for cold_context vs `cache_prompt: true` for repeated_context), reports exact `timings.cache_n`, "
        "and supports 100% GPU-resident offload (`-ngl 99`)."
    ),
    "secondary_server_kind": "ollama",
    "secondary_server_limitation": (
        "Ollama `/v1/chat/completions` does NOT guarantee per-request KV-cache clearing; runs on Ollama "
        "MUST be tagged `uncontrolled_cache` and cannot be used for controlled cold vs repeated cache comparisons."
    ),
    "llama_cpp_gguf_filename": "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf",
    "ollama_tag": "qwen2.5-coder:7b-instruct-q4_K_M",
    "context_length_n_ctx": 8192,
    "gpu_offload": "full_gpu_resident (-ngl 99 / num_gpu=99)",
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
    "expected_model_digest": None,  # Populated/pinned once approved GGUF/Ollama artifact is installed
    "expected_quantization": "Q4_K_M",
}

REQUIRED_METRICS_SCHEMA: dict[str, str] = {
    "input_tokens": "Actual provider-reported prompt tokens (integer; null if unavailable).",
    "output_tokens": "Actual provider-reported total completion tokens (already includes reasoning_tokens per OpenAI spec; never double-counted).",
    "reasoning_tokens": "Actual provider-reported reasoning tokens subset (null if model/server does not emit).",
    "cached_input_tokens": "Actual provider-reported cached prompt tokens (`timings.cache_n` or `prompt_tokens_details.cached_tokens`; null if unavailable).",
    "ttft_ms": "Measured streaming time-to-first-token in milliseconds (null if non-streaming or unavailable).",
    "latency_ms": "Measured total generation wall latency in milliseconds (null if unavailable).",
    "syntax_validity_rate": "Fraction of unique episodes passing syntax check on Attempt 1 (Wilson 95% CI).",
    "semantic_validity_rate": "Fraction of unique episodes passing type/semantic check on Attempt 1 (Wilson 95% CI).",
    "first_attempt_correctness": "Fraction passing ALL public + hidden vectors on Attempt 1 (strictly separated from final accuracy).",
    "final_functional_success": "Fraction passing ALL public + hidden vectors within max_attempts=3 (unique-task Wilson 95% CI).",
    "mean_correction_attempts": "Mean repair attempts per episode (all failed attempts counted).",
    "tokens_per_solved": "Total input + output tokens across ALL attempts (including failures, without double-counting reasoning_tokens) divided by solved episodes.",
    "end_to_end_ms_per_solved": "Total generation + validation wall milliseconds across ALL attempts divided by solved episodes (null if any timing missing).",
    "model_error_attempts": "Count of syntax/semantic/functional/patch failures attributable to model output.",
    "infra_error_attempts": "Count of server/sandbox/host infrastructure errors (strictly separated from model errors).",
    "failure_breakdown": "Counts by outcome_category preserving every failure and infrastructure error.",
}


def _canonical_json_file_sha256(path: Path) -> str:
    """Platform-independent SHA-256 over LF-normalized UTF-8 JSON bytes (Windows CRLF == Linux LF)."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_head_sha() -> str | None:
    try:
        r = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None
    except Exception:
        return None


def load_tasks_by_ids(task_ids: list[str], corpus_path: Path = CORPUS_PATH) -> tuple[list[dict[str, Any]], str]:
    raw = corpus_path.read_bytes()
    corpus_sha = _canonical_json_file_sha256(corpus_path)
    corpus = json.loads(raw.decode("utf-8"))
    by_id = {t["id"]: t for t in corpus["tasks"]}
    selected: list[dict[str, Any]] = []
    for tid in task_ids:
        if tid not in by_id:
            raise KeyError(f"Pilot task {tid!r} missing from {corpus_path}")
        t = by_id[tid]
        if t.get("status", t.get("classification")) != "executable_v0_1":
            raise ValueError(f"Pilot task {tid!r} is not executable_v0_1")
        selected.append(t)
    return selected, corpus_sha


def load_pilot_tasks(corpus_path: Path = CORPUS_PATH) -> tuple[list[dict[str, Any]], str]:
    return load_tasks_by_ids(PILOT_TASK_IDS, corpus_path=corpus_path)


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
        out[var] = {
            "chars": len(txt),
            "bytes_utf8": len(txt.encode("utf-8")),
            "sha256": sha256_text(txt),
            "cl100k_base_tokens": len(tiktoken_encs["cl100k_base"].encode(txt)) if "cl100k_base" in tiktoken_encs else None,
            "o200k_base_tokens": len(tiktoken_encs["o200k_base"].encode(txt)) if "o200k_base" in tiktoken_encs else None,
            "qwen25_coder_tokens": len(qwen_tok.encode(txt).ids) if qwen_tok is not None else None,
        }
    return out


def build_deterministic_schedule(
    task_ids: list[str],
    variants: list[str],
    *,
    context_modes: list[str],
    replicas: int,
    seed: int,
) -> list[dict[str, Any]]:
    """Generate frozen deterministic episode order (seeded shuffle per context_mode & replica)."""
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


def _compute_canonical_manifest_sha256(manifest: dict[str, Any]) -> str:
    """Compute canonical SHA-256 over all frozen specification fields (excluding timestamps & results)."""
    frozen_view = {
        k: v
        for k, v in manifest.items()
        if k not in {"created_utc", "measured_results", "manifest_integrity"}
    }
    return sha256_text(json.dumps(frozen_view, sort_keys=True, ensure_ascii=False))


def build_frozen_pilot_manifest(
    *,
    axl_bin: str | None = None,
    server_kind: str = "llama_cpp",
    base_url: str | None = None,
    model_id: str = "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf",
    max_attempts: int = 3,
    seed: int = 20260101,
    experiment_id: str = "axl-phase3a-local-pilot-v2",
) -> dict[str, Any]:
    tasks, corpus_sha = load_pilot_tasks()
    # Genuine cache control only when server_kind == "llama_cpp"; otherwise tag explicitly uncontrolled.
    stage_ab_ctx_modes = ["cold_context"] if server_kind == "llama_cpp" else ["uncontrolled_cache"]
    cache_control_policy = (
        "explicit_per_request_cache_prompt"
        if server_kind == "llama_cpp"
        else "uncontrolled_server_managed"
    )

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
        context_modes=stage_ab_ctx_modes,
        familiarity_condition="C1_fewshot_calibrated",
        replicas=1,  # Deterministic greedy decoding (temperature=0.0): 1 run per task, no fake replicas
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
    guides_bundle_sha = sha256_text(json.dumps(PILOT_LANGUAGE_GUIDES, sort_keys=True, ensure_ascii=False))

    stage_a_schedule = build_deterministic_schedule(
        STAGE_A_TASK_IDS, PILOT_VARIANTS, context_modes=stage_ab_ctx_modes, replicas=1, seed=seed
    )
    stage_b_schedule = build_deterministic_schedule(
        PILOT_TASK_IDS, PILOT_VARIANTS, context_modes=stage_ab_ctx_modes, replicas=1, seed=seed
    )

    axl_bin_sha = _file_sha256(Path(axl_bin)) if axl_bin and Path(axl_bin).is_file() else None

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
        "schema": 5,
        "experiment_id": experiment_id,
        "phase": "3A",
        "guides_version": PILOT_GUIDES_VERSION,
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
            "note": "Stage A & Stage B use public tasks and are exploratory only; Stage C uses external confidential holdout.",
        },
        "variants": list(PILOT_VARIANTS),
        "tasks": task_summaries,
        "model_configuration": {
            **RECOMMENDED_LOCAL_MODEL_SPEC,
            "selected_server_kind": server_kind,
            "selected_base_url": adapter.base_url,
            "selected_model_id": model_id,
            "cache_control_policy": cache_control_policy,
        },
        "experimental_controls": {
            "context_modes": stage_ab_ctx_modes,
            "cache_control_policy": cache_control_policy,
            "familiarity_condition": "C1_fewshot_calibrated",
            "deterministic_greedy_replicas": 1,
            "statistical_independence_rule": (
                "Identical deterministic repetitions (temperature=0.0, fixed seed) are NOT treated as "
                "independent statistical samples. Stage A & Stage B use replicas=1 (N=unique_tasks); "
                "multi-replica sampling is permitted only for stochastic decoding (temperature>0.0) with distinct seeds."
            ),
            "max_attempts": max_attempts,
            "max_repair_retries": max_attempts - 1,
            "random_seed": seed,
            "bootstrap_resamples": 10_000,
            "bootstrap_seed": seed,
            "confidence_level": 0.95,
            "hidden_vectors_exposed_in_prompts_or_feedback": False,
            "failed_attempts_and_retry_tokens_counted": True,
            "reasoning_tokens_included_in_output_tokens_no_double_count": True,
            "model_errors_separated_from_infra_errors": True,
            "null_policy": "Unavailable provider measurements MUST remain null; never estimated.",
        },
        "staged_execution_plan": {
            "stage_a_smoke": {
                "stage_id": "stage_a_smoke",
                "status": "unexecuted_pending_approval",
                "purpose": "Instrumentation smoke test: 1 task x 7 variants (streaming TTFT, usage accounting, bwrap+prlimit, axl invoke).",
                "task_ids": list(STAGE_A_TASK_IDS),
                "variants": list(PILOT_VARIANTS),
                "context_modes": stage_ab_ctx_modes,
                "replicas": 1,
                "planned_episodes": len(stage_a_schedule),
                "max_planned_attempts": len(stage_a_schedule) * max_attempts,
                "schedule_sha256": sha256_text(json.dumps(stage_a_schedule, sort_keys=True, ensure_ascii=False)),
                "episode_schedule": stage_a_schedule,
                "output_subdir": "stage_a_smoke",
            },
            "stage_b_exploratory": {
                "stage_id": "stage_b_exploratory",
                "status": "unexecuted_pending_approval",
                "requires_prior_stage": "stage_a_smoke",
                "purpose": "First exploratory cross-surface comparison: 10 public tasks x 7 variants (NOT confirmatory).",
                "task_ids": list(PILOT_TASK_IDS),
                "variants": list(PILOT_VARIANTS),
                "context_modes": stage_ab_ctx_modes,
                "replicas": 1,
                "planned_episodes": len(stage_b_schedule),
                "max_planned_attempts": len(stage_b_schedule) * max_attempts,
                "schedule_sha256": sha256_text(json.dumps(stage_b_schedule, sort_keys=True, ensure_ascii=False)),
                "episode_schedule": stage_b_schedule,
                "output_subdir": "stage_b_exploratory",
            },
            "stage_c_preregistered": {
                "stage_id": "stage_c_preregistered",
                "status": "gated_pending_stage_b_review",
                "requires_prior_stage": "stage_b_exploratory",
                "purpose": "Full preregistered confirmatory experiment on external confidential holdout (30 generation + 30 editing tasks).",
                "holdout_protocol_path": "benchmarks/phase2b/private_holdout_protocol.json",
                "required_server_kind_for_cache_split": "llama_cpp",
                "context_modes": ["cold_context", "repeated_context"],
                "replicas": 1,
                "output_subdir": "stage_c_preregistered",
            },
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
            "compiler_git_commit": _git_head_sha(),
            "freeze_host_compiler_binary_sha256": axl_bin_sha,
            "host_sandbox_at_freeze_time": preflight["sandbox_capabilities"],
        },
        "language_guides": {
            var: {
                "version": PILOT_GUIDES_VERSION,
                "text": PILOT_LANGUAGE_GUIDES[var],
                "overhead": guide_metrics[var],
            }
            for var in PILOT_VARIANTS
        },
        "metrics_contract": REQUIRED_METRICS_SCHEMA,
        "measured_results": {
            "stage_a_smoke": {"status": "unexecuted_pending_approval", "summary_path": None},
            "stage_b_exploratory": {"status": "unexecuted_pending_approval", "summary_path": None},
            "stage_c_preregistered": {"status": "gated_pending_stage_b_review", "summary_path": None},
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
    manifest["manifest_integrity"] = {
        "corpus_sha256": corpus_sha,
        "guides_version": PILOT_GUIDES_VERSION,
        "guides_bundle_sha256": guides_bundle_sha,
        "stage_a_schedule_sha256": manifest["staged_execution_plan"]["stage_a_smoke"]["schedule_sha256"],
        "stage_b_schedule_sha256": manifest["staged_execution_plan"]["stage_b_exploratory"]["schedule_sha256"],
        "axl_cli_version": manifest["sandbox_and_cli_controls"]["axl_cli_version"],
        "canonical_manifest_sha256": _compute_canonical_manifest_sha256(manifest),
    }
    return manifest


def validate_frozen_manifest(
    manifest: dict[str, Any],
    *,
    corpus_path: Path = CORPUS_PATH,
    axl_bin: str | None = None,
    server_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Strictly verify corpus hash, guide hashes, schedule hashes, canonical manifest hash,
    compiler version/surface compatibility, and (when probed) server model digest/quantization.
    Raises ValueError on ANY integrity mismatch.
    """
    errors: list[str] = []
    integrity = manifest.get("manifest_integrity") or {}

    # 1. Corpus SHA-256 (LF-normalized so Windows CRLF and Linux LF verify identically)
    actual_corpus_sha = _canonical_json_file_sha256(corpus_path)
    expected_corpus_sha = manifest.get("source_corpus", {}).get("sha256")
    if actual_corpus_sha != expected_corpus_sha or actual_corpus_sha != integrity.get("corpus_sha256"):
        errors.append(
            f"CORPUS_HASH_MISMATCH: expected={expected_corpus_sha!r} actual={actual_corpus_sha!r}"
        )

    # 2. Per-variant guide hashes & bundle hash
    guides_obj = manifest.get("language_guides") or {}
    guide_texts: dict[str, str] = {}
    for var in manifest.get("variants", []):
        g = guides_obj.get(var)
        if not isinstance(g, dict) or not isinstance(g.get("text"), str):
            errors.append(f"GUIDE_MISSING: variant={var!r}")
            continue
        actual_g_sha = sha256_text(g["text"])
        recorded_g_sha = (g.get("overhead") or {}).get("sha256")
        if actual_g_sha != recorded_g_sha:
            errors.append(f"GUIDE_HASH_MISMATCH:{var}: expected={recorded_g_sha!r} actual={actual_g_sha!r}")
        guide_texts[var] = g["text"]
    actual_bundle_sha = sha256_text(json.dumps(guide_texts, sort_keys=True, ensure_ascii=False))
    if actual_bundle_sha != integrity.get("guides_bundle_sha256"):
        errors.append(
            f"GUIDES_BUNDLE_HASH_MISMATCH: expected={integrity.get('guides_bundle_sha256')!r} actual={actual_bundle_sha!r}"
        )

    # 3. Stage A & Stage B schedule hashes + deterministic replica independence rule
    stages = manifest.get("staged_execution_plan") or {}
    for st_key, integrity_key in (
        ("stage_a_smoke", "stage_a_schedule_sha256"),
        ("stage_b_exploratory", "stage_b_schedule_sha256"),
    ):
        st = stages.get(st_key) or {}
        sched = st.get("episode_schedule") or []
        actual_sched_sha = sha256_text(json.dumps(sched, sort_keys=True, ensure_ascii=False))
        if actual_sched_sha != st.get("schedule_sha256") or actual_sched_sha != integrity.get(integrity_key):
            errors.append(
                f"SCHEDULE_HASH_MISMATCH:{st_key}: expected={st.get('schedule_sha256')!r} actual={actual_sched_sha!r}"
            )
        temp = float((manifest.get("model_configuration") or {}).get("decoding_parameters", {}).get("temperature", 0.0))
        if temp == 0.0 and int(st.get("replicas", 1)) > 1:
            errors.append(
                f"DETERMINISTIC_REPLICA_VIOLATION:{st_key}: temperature=0.0 must use replicas=1 "
                "(identical deterministic repetitions are not independent statistical samples)."
            )

    # 4. Canonical manifest hash
    actual_canonical_sha = _compute_canonical_manifest_sha256(manifest)
    if actual_canonical_sha != integrity.get("canonical_manifest_sha256"):
        errors.append(
            f"CANONICAL_MANIFEST_HASH_MISMATCH: expected={integrity.get('canonical_manifest_sha256')!r} "
            f"actual={actual_canonical_sha!r}"
        )

    # 5. Compiler version & surface compatibility (when axl_bin is provided)
    runtime_compiler_info: dict[str, Any] | None = None
    if axl_bin:
        probe_cfg = SandboxConfig(wall_timeout_s=5.0, cpu_timeout_s=5.0, max_processes=4, require_approved_sandbox=False)
        caps = discover_axl_capabilities(axl_bin, sandbox_cfg=probe_cfg)
        runtime_compiler_info = {
            **caps,
            "binary_sha256": _file_sha256(Path(axl_bin)) if Path(axl_bin).is_file() else None,
        }
        expected_cli_ver = (manifest.get("sandbox_and_cli_controls") or {}).get("axl_cli_version")
        if not caps.get("available"):
            errors.append(f"COMPILER_UNAVAILABLE: {caps.get('error')}")
        elif not caps.get("supports_invoke"):
            errors.append("COMPILER_INCOMPATIBLE: axl binary lacks `invoke` capability")
        elif expected_cli_ver and caps.get("raw_version") != expected_cli_ver:
            errors.append(
                f"COMPILER_VERSION_MISMATCH: expected={expected_cli_ver!r} actual={caps.get('raw_version')!r}"
            )
        expected_surfaces = set((manifest.get("sandbox_and_cli_controls") or {}).get("discovered_surfaces") or [])
        actual_surfaces = set(caps.get("surfaces") or [])
        if expected_surfaces and not expected_surfaces.issubset(actual_surfaces):
            errors.append(
                f"COMPILER_SURFACES_MISMATCH: missing={sorted(expected_surfaces - actual_surfaces)}"
            )

    # 6. Model digest & quantization verification (when server_meta is provided)
    if server_meta is not None:
        mcfg = manifest.get("model_configuration") or {}
        if not server_meta.get("reachable"):
            errors.append(f"SERVER_UNREACHABLE: {server_meta.get('probe_error')}")
        if server_meta.get("available_models") and not server_meta.get("model_available", True):
            errors.append(f"MODEL_NOT_SERVED: {mcfg.get('selected_model_id')!r}")
        exp_dig = mcfg.get("expected_model_digest")
        if exp_dig and server_meta.get("model_digest") != exp_dig:
            errors.append(
                f"MODEL_DIGEST_MISMATCH: expected={exp_dig!r} actual={server_meta.get('model_digest')!r}"
            )
        exp_quant = mcfg.get("expected_quantization")
        act_quant = server_meta.get("quantization")
        if exp_quant and act_quant and str(act_quant).upper() != str(exp_quant).upper():
            errors.append(f"MODEL_QUANTIZATION_MISMATCH: expected={exp_quant!r} actual={act_quant!r}")

    if errors:
        raise ValueError("FROZEN_MANIFEST_VALIDATION_FAILED: " + "; ".join(errors))

    return {
        "valid": True,
        "corpus_sha256": actual_corpus_sha,
        "guides_bundle_sha256": actual_bundle_sha,
        "canonical_manifest_sha256": actual_canonical_sha,
        "runtime_compiler": runtime_compiler_info,
    }


def load_and_validate_frozen_manifest(
    manifest_path: Path,
    *,
    corpus_path: Path = CORPUS_PATH,
    axl_bin: str | None = None,
    server_meta: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Load an existing frozen manifest JSON from disk and validate all cryptographic hashes."""
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Frozen manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    validation = validate_frozen_manifest(
        manifest,
        corpus_path=corpus_path,
        axl_bin=axl_bin,
        server_meta=server_meta,
    )
    return manifest, validation


def run_pilot_execution(
    *,
    manifest_path: Path,
    stage: str,
    axl_bin: str | None,
    out_dir: Path,
    execute_live: bool,
    director_approved: bool,
) -> dict[str, Any]:
    """
    Load and validate the FROZEN manifest from disk (never silently rebuilding it!) and execute
    the requested stage (`stage_a_smoke` or `stage_b_exploratory`) ONLY when BOTH
    `execute_live=True` and `director_approved=True` AND all preflight checks pass.
    """
    if stage not in {"stage_a_smoke", "stage_b_exploratory"}:
        raise ValueError(
            f"Unsupported live pilot stage {stage!r}; Stage C requires the external confidential holdout runner."
        )
    if execute_live and not director_approved:
        raise PermissionError(
            "Refusing to execute real-model pilot generation without explicit Project Director "
            "approval (`--director-approved`)."
        )

    manifest, validation = load_and_validate_frozen_manifest(manifest_path, axl_bin=axl_bin)
    st_cfg = manifest["staged_execution_plan"][stage]
    tasks, corpus_sha = load_tasks_by_ids(st_cfg["task_ids"])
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

    if execute_live:
        srv_meta = adapter.probe_server_metadata()
        validate_frozen_manifest(manifest, axl_bin=axl_bin, server_meta=srv_meta)

    stage_out = out_dir / st_cfg["output_subdir"]
    runner = LocalBenchmarkRunner(
        adapter=adapter,
        variants=list(st_cfg["variants"]),
        axl_bin=axl_bin,
        context_modes=list(st_cfg["context_modes"]),
        familiarity_condition=ectrl["familiarity_condition"],
        replicas=int(st_cfg["replicas"]),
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
        system_guides={v: manifest["language_guides"][v]["text"] for v in st_cfg["variants"]},
    )
    res = runner.run(
        experiment_id=f"{manifest['experiment_id']}:{stage}",
        tasks=tasks,
        out_dir=stage_out,
        corpus_path=manifest["source_corpus"]["path"],
        corpus_sha256=corpus_sha,
        holdout_source="public_exploratory_pilot_NOT_confirmatory",
        holdout_sha256=None,
        partition=stage,
        plan_only=not (execute_live and director_approved),
    )
    res["stage"] = stage
    res["manifest_validation"] = validation
    return res


def main() -> int:
    parser = argparse.ArgumentParser(
        description="AXL Phase 3A Controlled Local Pilot Manifest Freezer, Validator & Staged Orchestrator."
    )
    parser.add_argument("--freeze-manifest", action="store_true", help="Write frozen pilot manifest JSON (no LLM calls).")
    parser.add_argument("--validate-manifest", action="store_true", help="Validate an existing frozen manifest JSON.")
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST_OUT), help="Path to frozen pilot manifest JSON.")
    parser.add_argument("--stage", choices=["stage_a_smoke", "stage_b_exploratory"], default="stage_a_smoke")
    parser.add_argument("--axl-bin", default=os.environ.get("AXL_BIN"))
    parser.add_argument("--server-kind", choices=["llama_cpp", "ollama", "vllm", "generic"], default="llama_cpp")
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--model", default="Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf")
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20260101)
    parser.add_argument("--out-dir", default=None, help="Output directory when running plan-only or approved live stage.")
    parser.add_argument("--execute-live", action="store_true", help="Request live execution (also requires --director-approved).")
    parser.add_argument("--director-approved", action="store_true", help="Explicit Project Director approval flag for live generation.")
    args = parser.parse_args()

    manifest_path = Path(args.manifest)

    if args.freeze_manifest:
        manifest = build_frozen_pilot_manifest(
            axl_bin=args.axl_bin,
            server_kind=args.server_kind,
            base_url=args.base_url,
            model_id=args.model,
            max_attempts=args.max_attempts,
            seed=args.seed,
        )
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
        manifest_path.write_text(payload, encoding="utf-8")
        validation = validate_frozen_manifest(manifest, axl_bin=args.axl_bin)
        print(
            f"PHASE3A_PILOT_MANIFEST_FROZEN: path={manifest_path} guides={manifest['guides_version']} "
            f"canonical_sha256={validation['canonical_manifest_sha256'][:16]} "
            f"stage_a={manifest['staged_execution_plan']['stage_a_smoke']['planned_episodes']}ep "
            f"stage_b={manifest['staged_execution_plan']['stage_b_exploratory']['planned_episodes']}ep "
            f"server={manifest['model_configuration']['selected_server_kind']} "
            f"status={manifest['execution_status']}"
        )
        return 0

    if args.validate_manifest or not args.out_dir:
        manifest, validation = load_and_validate_frozen_manifest(manifest_path, axl_bin=args.axl_bin)
        print(json.dumps({"manifest_path": str(manifest_path), "guides_version": manifest["guides_version"], **validation}, indent=2))
        return 0

    res = run_pilot_execution(
        manifest_path=manifest_path,
        stage=args.stage,
        axl_bin=args.axl_bin,
        out_dir=Path(args.out_dir),
        execute_live=args.execute_live,
        director_approved=args.director_approved,
    )
    print(json.dumps({"stage": res["stage"], "plan_only": res["plan_only"], "manifest_path": res["manifest_path"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
