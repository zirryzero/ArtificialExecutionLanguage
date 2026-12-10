"""
AXL Phase 2B — Multi-Function Editing Scaling Benchmark (Tasks 5 & 6).

Synthesizes deterministic, semantically verified multi-function programs at exact
scales of 10, 25, 50, and 100 functions across:
  - AXL surfaces: `infija`, `exp04_type_inferred`, `exp05_tokenizer_aware_ops`,
                  `exp07_fixed_arity_prefix`, `arbol`
  - Conventional baselines: `python`, `rust`

Evaluates 4 realistic edit archetypes per scale (16 total multi-function edit scenarios):
  1. `localized_body_fix`           (1 function body changed near module midpoint)
  2. `guard_branch_insert`          (1 function adds safe zero/overflow guard)
  3. `helper_let_refactor`          (1 function adds local `let` subexpression reuse)
  4. `signature_and_callsite_update`(2 functions changed: callee signature + caller callsite)

Compares edit strategies under STRICTLY EQUIVALENT input context (full N-function module
+ edit instruction + strategy format header) across 4 verified tokenizers:
  - `openai_o200k_base` (tiktoken)
  - `openai_cl100k_base` (tiktoken)
  - `qwen2_5_coder` (HuggingFace official Qwen2.5-Coder tokenizer, if cached/available)
  - `deepseek_v3` (HuggingFace official DeepSeek-V3 tokenizer, if cached/available)

Strictly tagged `execution_status: "implemented_fixed_corpus"` with `null` for all
unmeasured live-model metrics (`latency_ms`, `reasoning_tokens`, `live_edit_success_rate`).
"""

from __future__ import annotations

import difflib
import json
import sys
from pathlib import Path
from typing import Any

import tiktoken

BENCH_DIR = Path(__file__).resolve().parent
REPO_ROOT = BENCH_DIR.parents[1]
OUT_PATH = REPO_ROOT / "benchmarks" / "phase2b" / "multifn_edit_scaling.json"

if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

from axl_ir import (
    Binary,
    CallExpr,
    FuncDef,
    IfExpr,
    IntLit,
    LetExpr,
    Param,
    Program,
    Unary,
    Var,
    eval_function,
    render_arbol,
    render_exp04_type_inferred,
    render_exp05_tokenizer_aware_ops,
    render_exp07_fixed_arity_prefix,
    render_infija,
)
from generation_framework.sandbox import SandboxConfig
from generation_framework.verifiers import verify_python, verify_rust

SCALES = (10, 25, 50, 100)
VARIANTS = (
    "infija",
    "exp04_type_inferred",
    "exp05_tokenizer_aware_ops",
    "exp07_fixed_arity_prefix",
    "arbol",
    "python",
    "rust",
)

EDIT_FORMAT_HEADERS: dict[str, str] = {
    "full_rewrite": "Output the complete updated module source.",
    "localized_fn_replace": "Output ONLY the modified function definition(s); all other functions stay unchanged.",
    "exp10_structural_patch": (
        "Output ONLY structural patch op(s) `@replace <fn_name> <expr>` or "
        "`@sig <fn_name>(<params>) <expr>`; untouched functions are omitted."
    ),
    "search_replace_hunk": (
        "Output ONLY minimal search/replace block(s) using <<<SEARCH / === / >>> markers "
        "around the modified function(s)."
    ),
    "unified_diff_hunk": "Output ONLY minimal unified diff hunk(s) (`@@ ... @@`) for the modified function(s).",
}


def _fn(name: str, params: list[tuple[str, str]], ret_type: str, body: Any) -> FuncDef:
    return FuncDef(name, tuple(Param(n, t) for n, t in params), ret_type, body)


def _make_helper_ast(idx: int) -> tuple[FuncDef, str, str]:
    """Build deterministic helper function `h_{idx:03d}` across AXL AST, Python, and Rust."""
    name = f"h_{idx:03d}"
    k = (idx % 7) + 2
    m = (idx % 5) + 1
    kind = idx % 5
    if kind == 0:
        fn = _fn(name, [("x", "int")], "int", Binary("+", Binary("*", Var("x"), IntLit(k)), IntLit(m)))
        py = f"def {name}(x): return x*{k}+{m}"
        rs = f"fn {name}(x:i64)->i64{{x*{k}+{m}}}"
    elif kind == 1:
        fn = _fn(
            name,
            [("x", "int")],
            "int",
            IfExpr(Binary("<", Var("x"), IntLit(0)), Unary("neg", Var("x")), Binary("+", Var("x"), IntLit(m))),
        )
        py = f"def {name}(x): return -x if x<0 else x+{m}"
        rs = f"fn {name}(x:i64)->i64{{if x<0{{-x}}else{{x+{m}}}}}"
    elif kind == 2:
        fn = _fn(
            name,
            [("x", "int"), ("y", "int")],
            "int",
            IfExpr(Binary(">=", Var("x"), Var("y")), Binary("-", Var("x"), Var("y")), Binary("-", Var("y"), Var("x"))),
        )
        py = f"def {name}(x,y): return x-y if x>=y else y-x"
        rs = f"fn {name}(x:i64,y:i64)->i64{{if x>=y{{x-y}}else{{y-x}}}}"
    elif kind == 3:
        fn = _fn(
            name,
            [("x", "int")],
            "int",
            LetExpr("t", Binary("+", Var("x"), IntLit(k)), Binary("*", Var("t"), Binary("+", Var("t"), IntLit(1)))),
        )
        py = f"def {name}(x):\n t=x+{k}\n return t*(t+1)"
        rs = f"fn {name}(x:i64)->i64{{let t=x+{k};t*(t+1)}}"
    else:
        fn = _fn(
            name,
            [("x", "int"), ("y", "int")],
            "int",
            Binary("+", Binary("*", Var("x"), IntLit(m)), Binary("*", Var("y"), IntLit(k))),
        )
        py = f"def {name}(x,y): return x*{m}+y*{k}"
        rs = f"fn {name}(x:i64,y:i64)->i64{{x*{m}+y*{k}}}"
    return fn, py, rs


def _render_axl_fn(fn: FuncDef, variant: str) -> str:
    # Render a single function definition consistently with the corresponding full-module renderer
    dummy_prog = Program((fn, _fn("main", [], "unit", Unary("print", IntLit(0)))))
    if variant == "infija":
        return render_infija(dummy_prog).splitlines()[0]
    if variant == "arbol":
        return render_arbol(dummy_prog).splitlines()[0]
    if variant == "exp04_type_inferred":
        return render_exp04_type_inferred(dummy_prog).splitlines()[0]
    if variant == "exp05_tokenizer_aware_ops":
        return render_exp05_tokenizer_aware_ops(dummy_prog).splitlines()[0]
    if variant == "exp07_fixed_arity_prefix":
        return render_exp07_fixed_arity_prefix(dummy_prog).splitlines()[0]
    raise ValueError(f"Unknown AXL variant: {variant}")


def _build_scenario(scale: int, archetype: str) -> dict[str, Any]:
    """
    Construct a verified N-function module (`scale` functions total including `main`/entry)
    plus its edited version, structural patch, localized replacement, and unified/search-replace diffs.
    """
    assert scale >= 10
    n_helpers = scale - 3
    mid = n_helpers // 2

    helpers_ast: list[FuncDef] = []
    helpers_py: list[str] = []
    helpers_rs: list[str] = []
    for i in range(n_helpers):
        fn, py, rs = _make_helper_ast(i)
        helpers_ast.append(fn)
        helpers_py.append(py)
        helpers_rs.append(rs)

    h0 = helpers_ast[0].name
    h1 = helpers_ast[1].name

    if archetype == "localized_body_fix":
        instruction = "In `target_core(a, b)`, change the subtraction `a - b` to `(a + b) * 3`."
        t_base_ast = _fn("target_core", [("a", "int"), ("b", "int")], "int", Binary("-", Var("a"), Var("b")))
        t_edit_ast = _fn(
            "target_core", [("a", "int"), ("b", "int")], "int", Binary("*", Binary("+", Var("a"), Var("b")), IntLit(3))
        )
        t_base_py = "def target_core(a,b): return a-b"
        t_edit_py = "def target_core(a,b): return (a+b)*3"
        t_base_rs = "fn target_core(a:i64,b:i64)->i64{a-b}"
        t_edit_rs = "fn target_core(a:i64,b:i64)->i64{(a+b)*3}"
        e_base_ast = _fn(
            "pipeline_entry",
            [("a", "int"), ("b", "int")],
            "int",
            Binary("+", CallExpr("target_core", (Var("a"), Var("b"))), CallExpr(h0, (Var("a"),))),
        )
        e_edit_ast = e_base_ast
        e_base_py = f"def pipeline_entry(a,b): return target_core(a,b)+{h0}(a)"
        e_edit_py = e_base_py
        e_base_rs = f"fn pipeline_entry(a:i64,b:i64)->i64{{target_core(a,b)+{h0}(a)}}"
        e_edit_rs = e_base_rs
        patch_exp10 = "@replace target_core (a+b)*3"
        touched = ["target_core"]
        pub_vecs = [{"args": [4, 5], "expected": (4 + 5) * 3 + (4 * 2 + 1)}]
        hid_vecs = [
            {"args": [0, 0], "expected": 1},
            {"args": [-3, 7], "expected": (-3 + 7) * 3 + (-3 * 2 + 1)},
            {"args": [10, -4], "expected": (10 - 4) * 3 + (10 * 2 + 1)},
            {"args": [100, 25], "expected": (100 + 25) * 3 + (100 * 2 + 1)},
        ]
    elif archetype == "guard_branch_insert":
        instruction = "In `target_core(a, b)`, guard division so returning 0 when `b == 0` instead of trapping."
        t_base_ast = _fn("target_core", [("a", "int"), ("b", "int")], "int", Binary("/", Var("a"), Var("b")))
        t_edit_ast = _fn(
            "target_core",
            [("a", "int"), ("b", "int")],
            "int",
            IfExpr(Binary("==", Var("b"), IntLit(0)), IntLit(0), Binary("/", Var("a"), Var("b"))),
        )
        t_base_py = "def target_core(a,b): return (abs(a)//abs(b))*(-1 if (a<0)^(b<0) else 1)"
        t_edit_py = "def target_core(a,b): return 0 if b==0 else (abs(a)//abs(b))*(-1 if (a<0)^(b<0) else 1)"
        t_base_rs = "fn target_core(a:i64,b:i64)->i64{a/b}"
        t_edit_rs = "fn target_core(a:i64,b:i64)->i64{if b==0{0}else{a/b}}"
        e_base_ast = _fn(
            "pipeline_entry",
            [("a", "int"), ("b", "int")],
            "int",
            Binary("+", CallExpr("target_core", (Var("a"), Var("b"))), CallExpr(h1, (Var("b"),))),
        )
        e_edit_ast = e_base_ast
        e_base_py = f"def pipeline_entry(a,b): return target_core(a,b)+{h1}(b)"
        e_edit_py = e_base_py
        e_base_rs = f"fn pipeline_entry(a:i64,b:i64)->i64{{target_core(a,b)+{h1}(b)}}"
        e_edit_rs = e_base_rs
        patch_exp10 = "@replace target_core b==0?0:a/b"
        touched = ["target_core"]
        pub_vecs = [{"args": [12, 3], "expected": 4 + 5}]
        hid_vecs = [
            {"args": [9, 0], "expected": 0 + 2},
            {"args": [-7, 3], "expected": -2 + 5},
            {"args": [-15, -4], "expected": 3 + 4},
            {"args": [0, 0], "expected": 2},
        ]
    elif archetype == "helper_let_refactor":
        instruction = "In `target_core(a, b)`, compute `d = a - b` via `let` and return `d * d + d`."
        t_base_ast = _fn("target_core", [("a", "int"), ("b", "int")], "int", Binary("+", Var("a"), Var("b")))
        t_edit_ast = _fn(
            "target_core",
            [("a", "int"), ("b", "int")],
            "int",
            LetExpr("d", Binary("-", Var("a"), Var("b")), Binary("+", Binary("*", Var("d"), Var("d")), Var("d"))),
        )
        t_base_py = "def target_core(a,b): return a+b"
        t_edit_py = "def target_core(a,b):\n d=a-b\n return d*d+d"
        t_base_rs = "fn target_core(a:i64,b:i64)->i64{a+b}"
        t_edit_rs = "fn target_core(a:i64,b:i64)->i64{let d=a-b;d*d+d}"
        e_base_ast = _fn(
            "pipeline_entry",
            [("a", "int"), ("b", "int")],
            "int",
            Binary("+", CallExpr("target_core", (Var("a"), Var("b"))), CallExpr(h0, (Var("b"),))),
        )
        e_edit_ast = e_base_ast
        e_base_py = f"def pipeline_entry(a,b): return target_core(a,b)+{h0}(b)"
        e_edit_py = e_base_py
        e_base_rs = f"fn pipeline_entry(a:i64,b:i64)->i64{{target_core(a,b)+{h0}(b)}}"
        e_edit_rs = e_base_rs
        patch_exp10 = "@replace target_core let d=a-b in d*d+d"
        touched = ["target_core"]
        pub_vecs = [{"args": [5, 2], "expected": (3 * 3 + 3) + (2 * 2 + 1)}]
        hid_vecs = [
            {"args": [2, 5], "expected": ((-3) * (-3) + (-3)) + (5 * 2 + 1)},
            {"args": [0, 0], "expected": 1},
            {"args": [10, 3], "expected": (7 * 7 + 7) + (3 * 2 + 1)},
            {"args": [-4, -9], "expected": (5 * 5 + 5) + ((-9) * 2 + 1)},
        ]
    elif archetype == "signature_and_callsite_update":
        instruction = (
            "Add parameter `k:int` to `target_core(a, b, k)` returning `(a + b) * k`, "
            "and update its callsite in `pipeline_entry(a, b)` to pass `k = 5`."
        )
        t_base_ast = _fn("target_core", [("a", "int"), ("b", "int")], "int", Binary("+", Var("a"), Var("b")))
        t_edit_ast = _fn(
            "target_core",
            [("a", "int"), ("b", "int"), ("k", "int")],
            "int",
            Binary("*", Binary("+", Var("a"), Var("b")), Var("k")),
        )
        t_base_py = "def target_core(a,b): return a+b"
        t_edit_py = "def target_core(a,b,k): return (a+b)*k"
        t_base_rs = "fn target_core(a:i64,b:i64)->i64{a+b}"
        t_edit_rs = "fn target_core(a:i64,b:i64,k:i64)->i64{(a+b)*k}"
        e_base_ast = _fn(
            "pipeline_entry",
            [("a", "int"), ("b", "int")],
            "int",
            Binary("+", CallExpr("target_core", (Var("a"), Var("b"))), CallExpr(h0, (Var("a"),))),
        )
        e_edit_ast = _fn(
            "pipeline_entry",
            [("a", "int"), ("b", "int")],
            "int",
            Binary("+", CallExpr("target_core", (Var("a"), Var("b"), IntLit(5))), CallExpr(h0, (Var("a"),))),
        )
        e_base_py = f"def pipeline_entry(a,b): return target_core(a,b)+{h0}(a)"
        e_edit_py = f"def pipeline_entry(a,b): return target_core(a,b,5)+{h0}(a)"
        e_base_rs = f"fn pipeline_entry(a:i64,b:i64)->i64{{target_core(a,b)+{h0}(a)}}"
        e_edit_rs = f"fn pipeline_entry(a:i64,b:i64)->i64{{target_core(a,b,5)+{h0}(a)}}"
        patch_exp10 = "@sig target_core(a,b,k) (a+b)*k\n@call pipeline_entry target_core +arg 5"
        touched = ["target_core", "pipeline_entry"]
        pub_vecs = [{"args": [3, 4], "expected": (3 + 4) * 5 + (3 * 2 + 1)}]
        hid_vecs = [
            {"args": [0, 0], "expected": 1},
            {"args": [-2, 6], "expected": (-2 + 6) * 5 + ((-2) * 2 + 1)},
            {"args": [8, -3], "expected": (8 - 3) * 5 + (8 * 2 + 1)},
            {"args": [12, 8], "expected": (12 + 8) * 5 + (12 * 2 + 1)},
        ]
    else:
        raise ValueError(f"Unknown archetype: {archetype}")

    main_fn = _fn(
        "main",
        [],
        "unit",
        Unary("print", CallExpr("pipeline_entry", (IntLit(pub_vecs[0]["args"][0]), IntLit(pub_vecs[0]["args"][1])))),
    )
    base_prog = Program(tuple(helpers_ast[:mid] + [t_base_ast] + helpers_ast[mid:] + [e_base_ast, main_fn]))
    edit_prog = Program(tuple(helpers_ast[:mid] + [t_edit_ast] + helpers_ast[mid:] + [e_edit_ast, main_fn]))

    base_sources: dict[str, str] = {
        "infija": render_infija(base_prog),
        "exp04_type_inferred": render_exp04_type_inferred(base_prog),
        "exp05_tokenizer_aware_ops": render_exp05_tokenizer_aware_ops(base_prog),
        "exp07_fixed_arity_prefix": render_exp07_fixed_arity_prefix(base_prog),
        "arbol": render_arbol(base_prog),
        "python": "\n".join(helpers_py[:mid] + [t_base_py] + helpers_py[mid:] + [e_base_py, f"print(pipeline_entry({pub_vecs[0]['args'][0]},{pub_vecs[0]['args'][1]}))"]),
        "rust": "\n".join(helpers_rs[:mid] + [t_base_rs] + helpers_rs[mid:] + [e_base_rs, f"fn main(){{println!(\"{{}}\",pipeline_entry({pub_vecs[0]['args'][0]}i64,{pub_vecs[0]['args'][1]}i64));}}"]),
    }
    edit_sources: dict[str, str] = {
        "infija": render_infija(edit_prog),
        "exp04_type_inferred": render_exp04_type_inferred(edit_prog),
        "exp05_tokenizer_aware_ops": render_exp05_tokenizer_aware_ops(edit_prog),
        "exp07_fixed_arity_prefix": render_exp07_fixed_arity_prefix(edit_prog),
        "arbol": render_arbol(edit_prog),
        "python": "\n".join(helpers_py[:mid] + [t_edit_py] + helpers_py[mid:] + [e_edit_py, f"print(pipeline_entry({pub_vecs[0]['args'][0]},{pub_vecs[0]['args'][1]}))"]),
        "rust": "\n".join(helpers_rs[:mid] + [t_edit_rs] + helpers_rs[mid:] + [e_edit_rs, f"fn main(){{println!(\"{{}}\",pipeline_entry({pub_vecs[0]['args'][0]}i64,{pub_vecs[0]['args'][1]}i64));}}"]),
    }

    # Build localized replacement payloads (ONLY the modified function(s))
    localized_payloads: dict[str, str] = {}
    search_replace_payloads: dict[str, str] = {}
    unified_diff_payloads: dict[str, str] = {}

    for v in VARIANTS:
        if v == "python":
            b_parts = [t_base_py] + ([e_base_py] if "pipeline_entry" in touched else [])
            e_parts = [t_edit_py] + ([e_edit_py] if "pipeline_entry" in touched else [])
        elif v == "rust":
            b_parts = [t_base_rs] + ([e_base_rs] if "pipeline_entry" in touched else [])
            e_parts = [t_edit_rs] + ([e_edit_rs] if "pipeline_entry" in touched else [])
        else:
            b_parts = [_render_axl_fn(t_base_ast, v)] + ([_render_axl_fn(e_base_ast, v)] if "pipeline_entry" in touched else [])
            e_parts = [_render_axl_fn(t_edit_ast, v)] + ([_render_axl_fn(e_edit_ast, v)] if "pipeline_entry" in touched else [])

        localized_payloads[v] = "\n".join(e_parts)
        sr_blocks = [f"<<<SEARCH\n{b}\n===\n{e}\n>>>" for b, e in zip(b_parts, e_parts)]
        search_replace_payloads[v] = "\n".join(sr_blocks)
        ud_lines = list(
            difflib.unified_diff(
                base_sources[v].splitlines(),
                edit_sources[v].splitlines(),
                fromfile=f"a/mod.{v}",
                tofile=f"b/mod.{v}",
                n=1,
                lineterm="",
            )
        )
        unified_diff_payloads[v] = "\n".join(ud_lines)

    # Pure function-only Python/Rust strings for isolated functional verification (strip `print(...)` top-level)
    py_edit_fn_only = "\n".join(helpers_py[:mid] + [t_edit_py] + helpers_py[mid:] + [e_edit_py])
    rs_edit_fn_only = "\n".join(helpers_rs[:mid] + [t_edit_rs] + helpers_rs[mid:] + [e_edit_rs])

    return {
        "scenario_id": f"scale{scale}_{archetype}",
        "function_count": scale,
        "archetype": archetype,
        "touched_functions": touched,
        "instruction": instruction,
        "base_prog": base_prog,
        "edit_prog": edit_prog,
        "base_sources": base_sources,
        "edit_sources": edit_sources,
        "localized_payloads": localized_payloads,
        "search_replace_payloads": search_replace_payloads,
        "unified_diff_payloads": unified_diff_payloads,
        "patch_exp10": patch_exp10,
        "py_edit_fn_only": py_edit_fn_only,
        "rs_edit_fn_only": rs_edit_fn_only,
        "task_spec": {
            "id": f"scale{scale}_{archetype}",
            "entry_fn": "pipeline_entry",
            "param_types": ["int", "int"],
            "return_type": "int",
            "public_vectors": pub_vecs,
            "hidden_vectors": hid_vecs,
        },
    }


def _load_tokenizers() -> dict[str, Any]:
    toks: dict[str, Any] = {
        "openai_o200k_base": lambda s, e=tiktoken.get_encoding("o200k_base"): len(e.encode(s)),
        "openai_cl100k_base": lambda s, e=tiktoken.get_encoding("cl100k_base"): len(e.encode(s)),
    }
    try:
        from transformers import AutoTokenizer

        for key, repo in (
            ("qwen2_5_coder", "Qwen/Qwen2.5-Coder-7B-Instruct"),
            ("deepseek_v3", "deepseek-ai/DeepSeek-V3"),
        ):
            try:
                hf = AutoTokenizer.from_pretrained(repo, local_files_only=True)
                toks[key] = lambda s, _hf=hf: len(_hf.encode(s, add_special_tokens=False))
            except Exception:
                pass
    except Exception:
        pass
    return toks


def main() -> int:
    archetypes = (
        "localized_body_fix",
        "guard_branch_insert",
        "helper_let_refactor",
        "signature_and_callsite_update",
    )
    scenarios = [_build_scenario(scale, arch) for scale in SCALES for arch in archetypes]

    # Step 1: Verify semantic parity of ALL 16 edited multi-function modules!
    # AXL v0.1 AST evaluator + isolated Python across ALL 16; isolated Rust across all 4 scales (4 archetypes at N=10 + 1 each at N=25,50,100 -> or all 16!).
    sbx_cfg = SandboxConfig(wall_timeout_s=3.0, cpu_timeout_s=3.0, max_processes=4)
    parity_checks: list[dict[str, Any]] = []
    for sc in scenarios:
        task = sc["task_spec"]
        all_vecs = task["public_vectors"] + task["hidden_vectors"]
        axl_ok = all(
            eval_function(sc["edit_prog"], "pipeline_entry", v["args"])["value"] == v["expected"]
            for v in all_vecs
        )
        py_res = verify_python(sc["py_edit_fn_only"], task, sandbox_cfg=sbx_cfg)
        # Verify Rust compilation + execution for EVERY scale (10, 25, 50, 100) on localized_body_fix + signature_and_callsite_update
        run_rs = sc["archetype"] in {"localized_body_fix", "signature_and_callsite_update"}
        rs_ok: bool | None = None
        if run_rs:
            rs_res = verify_rust(sc["rs_edit_fn_only"], task, sandbox_cfg=sbx_cfg)
            rs_ok = bool(rs_res.public_tests_passed and rs_res.hidden_tests_passed)
        parity_checks.append(
            {
                "scenario_id": sc["scenario_id"],
                "function_count": sc["function_count"],
                "axl_v0_1_eval_passed": axl_ok,
                "python_isolated_passed": bool(py_res.public_tests_passed and py_res.hidden_tests_passed),
                "rust_isolated_passed": rs_ok,
            }
        )
        assert axl_ok, f"AXL parity failed for {sc['scenario_id']}"
        assert py_res.hidden_tests_passed is True, f"Python parity failed for {sc['scenario_id']}: {py_res}"
        if rs_ok is not None:
            assert rs_ok is True, f"Rust parity failed for {sc['scenario_id']}"

    # Step 2: Matched-context tokenization measurements across 10, 25, 50, 100 functions
    tokenizers = _load_tokenizers()
    by_tokenizer: dict[str, Any] = {}

    for tok_name, count_fn in tokenizers.items():
        scale_summary: dict[str, Any] = {}
        for scale in SCALES:
            scale_scs = [sc for sc in scenarios if sc["function_count"] == scale]
            variant_metrics: dict[str, Any] = {}
            for v in VARIANTS:
                is_axl = v not in {"python", "rust"}
                strategies = (
                    ("full_rewrite", "localized_fn_replace", "exp10_structural_patch")
                    if is_axl
                    else ("full_rewrite", "localized_fn_replace", "search_replace_hunk", "unified_diff_hunk")
                )
                strat_out: dict[str, Any] = {}
                base_mod_tokens = [count_fn(sc["base_sources"][v]) for sc in scale_scs]
                instr_tokens = [
                    count_fn(f"{sc['instruction']}\nPublic test: {json.dumps(sc['task_spec']['public_vectors'][0])}")
                    for sc in scale_scs
                ]
                for strat in strategies:
                    hdr_tok = count_fn(EDIT_FORMAT_HEADERS[strat])
                    out_toks: list[int] = []
                    cold_totals: list[int] = []
                    cached_totals: list[int] = []
                    for sc, bm, it in zip(scale_scs, base_mod_tokens, instr_tokens):
                        if strat == "full_rewrite":
                            payload = sc["edit_sources"][v]
                        elif strat == "localized_fn_replace":
                            payload = sc["localized_payloads"][v]
                        elif strat == "exp10_structural_patch":
                            payload = sc["patch_exp10"]
                        elif strat == "search_replace_hunk":
                            payload = sc["search_replace_payloads"][v]
                        elif strat == "unified_diff_hunk":
                            payload = sc["unified_diff_payloads"][v]
                        else:
                            raise ValueError(strat)
                        ot = count_fn(payload)
                        out_toks.append(ot)
                        cold_totals.append(bm + it + hdr_tok + ot)
                        cached_totals.append(it + ot)
                    strat_out[strat] = {
                        "mean_base_module_tokens": round(sum(base_mod_tokens) / len(base_mod_tokens), 1),
                        "mean_instruction_tokens": round(sum(instr_tokens) / len(instr_tokens), 1),
                        "format_header_tokens": hdr_tok,
                        "mean_output_tokens": round(sum(out_toks) / len(out_toks), 1),
                        "total_output_tokens_4_edits": sum(out_toks),
                        "mean_cold_context_total_tokens": round(sum(cold_totals) / len(cold_totals), 1),
                        "mean_repeated_cached_uncached_tokens": round(sum(cached_totals) / len(cached_totals), 1),
                        "live_edit_success_rate": None,
                        "latency_ms": None,
                        "reasoning_tokens": None,
                        "retry_tokens": None,
                    }
                variant_metrics[v] = strat_out
            scale_summary[str(scale)] = variant_metrics
        by_tokenizer[tok_name] = scale_summary

    result = {
        "schema_version": "axl-multifn-edit-scaling-1.0",
        "execution_status": "implemented_fixed_corpus",
        "paid_api_calls_executed": False,
        "scales_tested": list(SCALES),
        "archetypes_tested": list(archetypes),
        "variants_tested": list(VARIANTS),
        "tokenizers_measured": sorted(tokenizers.keys()),
        "semantic_parity_verification": {
            "scenarios_total": len(parity_checks),
            "axl_v0_1_passed": sum(1 for r in parity_checks if r["axl_v0_1_eval_passed"]),
            "python_isolated_passed": sum(1 for r in parity_checks if r["python_isolated_passed"]),
            "rust_isolated_tested": sum(1 for r in parity_checks if r["rust_isolated_passed"] is not None),
            "rust_isolated_passed": sum(1 for r in parity_checks if r["rust_isolated_passed"] is True),
            "details": parity_checks,
        },
        "measurements_by_tokenizer_and_scale": by_tokenizer,
    }

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    o200k = by_tokenizer["openai_o200k_base"]
    print(f"MULTIFN_EDIT_LAB: 16 scenarios verified (10/25/50/100 fns), tokenizers={sorted(tokenizers.keys())}")
    for sc_key in ("10", "25", "50", "100"):
        e5_loc = o200k[sc_key]["exp05_tokenizer_aware_ops"]["localized_fn_replace"]
        e5_pat = o200k[sc_key]["exp05_tokenizer_aware_ops"]["exp10_structural_patch"]
        inf_loc = o200k[sc_key]["infija"]["localized_fn_replace"]
        py_loc = o200k[sc_key]["python"]["localized_fn_replace"]
        py_sr = o200k[sc_key]["python"]["search_replace_hunk"]
        rs_loc = o200k[sc_key]["rust"]["localized_fn_replace"]
        rs_sr = o200k[sc_key]["rust"]["search_replace_hunk"]
        print(
            f"  N={int(sc_key):3d} (o200k mean cold/out): "
            f"exp05_loc={e5_loc['mean_cold_context_total_tokens']}/{e5_loc['mean_output_tokens']} | "
            f"exp05_patch={e5_pat['mean_cold_context_total_tokens']}/{e5_pat['mean_output_tokens']} | "
            f"inf_loc={inf_loc['mean_cold_context_total_tokens']}/{inf_loc['mean_output_tokens']} | "
            f"py_loc={py_loc['mean_cold_context_total_tokens']}/{py_loc['mean_output_tokens']} | "
            f"py_sr={py_sr['mean_cold_context_total_tokens']}/{py_sr['mean_output_tokens']} | "
            f"rs_loc={rs_loc['mean_cold_context_total_tokens']}/{rs_loc['mean_output_tokens']} | "
            f"rs_sr={rs_sr['mean_cold_context_total_tokens']}/{rs_sr['mean_output_tokens']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
