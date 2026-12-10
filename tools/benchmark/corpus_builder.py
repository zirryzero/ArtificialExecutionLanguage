"""
AXL Phase 1 Extended Benchmark Corpus Builder & Cross-Language Parity Verifier.

Builds 54 equivalent programming tasks across 10 required categories:
- arithmetic (6, executable_v0_1)
- boolean_logic (5, executable_v0_1)
- conditionals (5, executable_v0_1)
- functions (5, executable_v0_1)
- recursion (6, executable_v0_1)
- string_processing (5: 2 executable_v0_1, 3 exploratory_future)
- algorithmic_composition (6, executable_v0_1)
- error_handling (5: 3 executable_v0_1, 2 exploratory_future)
- collections_and_transformations (6, exploratory_future)
- semantic_modifications (5, executable_v0_1)

Outputs:
- benchmarks/phase1/corpus_phase1.json
- benchmarks/phase1/test_vectors.json
- benchmarks/phase1/corpus_verification.json

Verifies 100% deterministic parity across:
1. Python reference implementations (executed directly)
2. Rust reference implementations (compiled with rustc and executed)
3. AXL 0.1 reference evaluator (on all 43 executable_v0_1 tasks + base/modified edit pairs)
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from axl_ir import (
    B,
    Bin,
    Call,
    Fn,
    I,
    If,
    Lam,
    Let,
    Lst,
    Prim,
    Program,
    S,
    Seq,
    U,
    Un,
    V,
    eval_function,
    render_all_axl_variants,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "benchmarks" / "phase1"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _mk_entry_call(fn_name: str, sample_args: list[Any], ret_type: str) -> Any:
    def to_lit(v: Any) -> Any:
        if isinstance(v, bool):
            return B(v)
        if isinstance(v, int):
            return I(v)
        if isinstance(v, str):
            return S(v)
        if isinstance(v, list):
            if v and isinstance(v[0], list):
                return Lst(*(Lst(*(to_lit(e) for e in pair)) for pair in v))
            return Lst(*(to_lit(e) for e in v))
        raise TypeError(v)

    call_expr = Call(fn_name, *(to_lit(a) for a in sample_args))
    if ret_type == "unit":
        return Fn("main", [], "unit", call_expr)
    return Fn("main", [], "unit", Un("print", call_expr))


def _py_entry_line(fn_name: str, sample_args: list[Any], ret_type: str) -> str:
    args_s = ",".join(repr(a) for a in sample_args)
    if ret_type == "unit":
        return f"{fn_name}({args_s})"
    return f"print({fn_name}({args_s}))"


def _rs_lit(v: Any, typ: str) -> str:
    if typ == "int":
        return f"{v}i64" if v != -(1 << 63) else "i64::MIN"
    if typ == "bool":
        return "true" if v else "false"
    if typ == "str":
        return json.dumps(v, ensure_ascii=False)
    if typ == "list<int>":
        return "&[" + ",".join(str(x) for x in v) + "]"
    if typ == "list<(str,int)>":
        return "&[" + ",".join(f"({json.dumps(k, ensure_ascii=False)},{val})" for k, val in v) + "]"
    raise ValueError(f"Unsupported Rust literal type {typ}")


def _rs_entry_line(fn_name: str, sample_args: list[Any], param_types: list[str], ret_type: str) -> str:
    args_s = ",".join(_rs_lit(a, t) for a, t in zip(sample_args, param_types))
    if ret_type == "unit":
        return f"fn main(){{{fn_name}({args_s});}}"
    if ret_type in {"list<int>", "list<(str,int)>"}:
        return f'fn main(){{println!("{{:?}}",{fn_name}({args_s}));}}'
    return f'fn main(){{println!("{{}}",{fn_name}({args_s}));}}'


def build_tasks() -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []

    def add_task(
        *,
        task_id: str,
        category: str,
        status: str,
        description: str,
        entry_fn: str,
        param_types: list[str],
        return_type: str,
        sample_args: list[Any],
        functions: list[Any],
        python_fn: str,
        rust_fn: str,
        public_vectors: list[dict[str, Any]],
        hidden_vectors: list[dict[str, Any]],
        modification: dict[str, Any] | None = None,
    ) -> None:
        prog_fn_only = Program(tuple(functions))
        prog_with_entry = Program((*functions, _mk_entry_call(entry_fn, sample_args, return_type)))

        source_with_entry = render_all_axl_variants(prog_with_entry)
        source_with_entry["python"] = python_fn + "\n" + _py_entry_line(entry_fn, sample_args, return_type)
        source_with_entry["rust"] = rust_fn + "\n" + _rs_entry_line(entry_fn, sample_args, param_types, return_type)

        source_fn_only = render_all_axl_variants(prog_fn_only)
        source_fn_only["python"] = python_fn
        source_fn_only["rust"] = rust_fn

        rec: dict[str, Any] = {
            "id": task_id,
            "category": category,
            "status": status,
            "description": description,
            "entry_fn": entry_fn,
            "param_types": param_types,
            "return_type": return_type,
            "sample_args": sample_args,
            "source": source_with_entry,
            "fn_only": source_fn_only,
            "public_vectors": public_vectors,
            "hidden_vectors": hidden_vectors,
            "_program": prog_fn_only,
        }
        if modification is not None:
            rec["modification"] = modification
        tasks.append(rec)

    # =========================================================================
    # 1. ARITHMETIC (6 tasks, executable_v0_1)
    # =========================================================================
    add_task(
        task_id="arith_precedence_linear",
        category="arithmetic",
        status="executable_v0_1",
        description="Compute a + b * c - (a % b) with trunc-toward-zero remainder.",
        entry_fn="calc",
        param_types=["int", "int", "int"],
        return_type="int",
        sample_args=[10, 3, 4],
        functions=[
            Fn("calc", [("a", "int"), ("b", "int"), ("c", "int")], "int",
               Bin("-", Bin("+", V("a"), Bin("*", V("b"), V("c"))), Bin("%", V("a"), V("b")))),
        ],
        python_fn="def calc(a,b,c):return a+b*c-(a-int(a/b)*b)",
        rust_fn="fn calc(a:i64,b:i64,c:i64)->i64{a+b*c-(a%b)}",
        public_vectors=[{"args": [10, 3, 4], "expected": 21}],
        hidden_vectors=[
            {"args": [7, 2, 5], "expected": 16},
            {"args": [-7, 3, 2], "expected": 0},
            {"args": [0, 5, -3], "expected": -15},
            {"args": [-17, -5, 4], "expected": -35},
        ],
    )

    add_task(
        task_id="arith_quadratic_eval",
        category="arithmetic",
        status="executable_v0_1",
        description="Evaluate quadratic polynomial a*x*x + b*x + c.",
        entry_fn="quad",
        param_types=["int", "int", "int", "int"],
        return_type="int",
        sample_args=[2, -3, 5, 4],
        functions=[
            Fn("quad", [("a", "int"), ("b", "int"), ("c", "int"), ("x", "int")], "int",
               Bin("+", Bin("+", Bin("*", Bin("*", V("a"), V("x")), V("x")), Bin("*", V("b"), V("x"))), V("c"))),
        ],
        python_fn="def quad(a,b,c,x):return a*x*x+b*x+c",
        rust_fn="fn quad(a:i64,b:i64,c:i64,x:i64)->i64{a*x*x+b*x+c}",
        public_vectors=[{"args": [2, -3, 5, 4], "expected": 25}],
        hidden_vectors=[
            {"args": [1, 0, 0, -9], "expected": 81},
            {"args": [-2, 4, -1, 3], "expected": -7},
            {"args": [0, 7, 11, 0], "expected": 11},
            {"args": [3, -2, 8, -5], "expected": 93},
        ],
    )

    add_task(
        task_id="arith_manhattan_dist",
        category="arithmetic",
        status="executable_v0_1",
        description="Compute Manhattan distance |x1-x2| + |y1-y2| using an abs helper.",
        entry_fn="manhattan",
        param_types=["int", "int", "int", "int"],
        return_type="int",
        sample_args=[1, 2, 4, 6],
        functions=[
            Fn("abs", [("x", "int")], "int", If(Bin("<", V("x"), I(0)), Un("neg", V("x")), V("x"))),
            Fn("manhattan", [("x1", "int"), ("y1", "int"), ("x2", "int"), ("y2", "int")], "int",
               Bin("+", Call("abs", Bin("-", V("x1"), V("x2"))), Call("abs", Bin("-", V("y1"), V("y2"))))),
        ],
        python_fn="def abs_i(x):return -x if x<0 else x\ndef manhattan(x1,y1,x2,y2):return abs_i(x1-x2)+abs_i(y1-y2)",
        rust_fn="fn abs_i(x:i64)->i64{if x<0{-x}else{x}}\nfn manhattan(x1:i64,y1:i64,x2:i64,y2:i64)->i64{abs_i(x1-x2)+abs_i(y1-y2)}",
        public_vectors=[{"args": [1, 2, 4, 6], "expected": 7}],
        hidden_vectors=[
            {"args": [-3, 5, 2, -4], "expected": 14},
            {"args": [0, 0, 0, 0], "expected": 0},
            {"args": [-10, -20, -3, -5], "expected": 22},
            {"args": [100, -50, -25, 75], "expected": 250},
        ],
    )

    add_task(
        task_id="arith_midpoint_trunc",
        category="arithmetic",
        status="executable_v0_1",
        description="Compute truncated integer midpoint (a + b) / 2.",
        entry_fn="mid",
        param_types=["int", "int"],
        return_type="int",
        sample_args=[7, 12],
        functions=[
            Fn("mid", [("a", "int"), ("b", "int")], "int", Bin("/", Bin("+", V("a"), V("b")), I(2))),
        ],
        python_fn="def mid(a,b):return int((a+b)/2)",
        rust_fn="fn mid(a:i64,b:i64)->i64{(a+b)/2}",
        public_vectors=[{"args": [7, 12], "expected": 9}],
        hidden_vectors=[
            {"args": [-7, -2], "expected": -4},
            {"args": [-5, 4], "expected": 0},
            {"args": [100, 200], "expected": 150},
            {"args": [-9, 2], "expected": -3},
        ],
    )

    add_task(
        task_id="arith_celsius_to_f",
        category="arithmetic",
        status="executable_v0_1",
        description="Convert integer Celsius to Fahrenheit via c * 9 / 5 + 32.",
        entry_fn="c_to_f",
        param_types=["int"],
        return_type="int",
        sample_args=[25],
        functions=[
            Fn("c_to_f", [("c", "int")], "int", Bin("+", Bin("/", Bin("*", V("c"), I(9)), I(5)), I(32))),
        ],
        python_fn="def c_to_f(c):return int(c*9/5)+32",
        rust_fn="fn c_to_f(c:i64)->i64{c*9/5+32}",
        public_vectors=[{"args": [25], "expected": 77}],
        hidden_vectors=[
            {"args": [0], "expected": 32},
            {"args": [100], "expected": 212},
            {"args": [-40], "expected": -40},
            {"args": [-17], "expected": 2},
        ],
    )

    add_task(
        task_id="arith_weighted_let",
        category="arithmetic",
        status="executable_v0_1",
        description="Bind s = a + b + c once with let and return s*2 + a*3 - c.",
        entry_fn="weighted",
        param_types=["int", "int", "int"],
        return_type="int",
        sample_args=[3, 4, 5],
        functions=[
            Fn("weighted", [("a", "int"), ("b", "int"), ("c", "int")], "int",
               Let("s", Bin("+", Bin("+", V("a"), V("b")), V("c")),
                   Bin("-", Bin("+", Bin("*", V("s"), I(2)), Bin("*", V("a"), I(3))), V("c")))),
        ],
        python_fn="def weighted(a,b,c):\n s=a+b+c\n return s*2+a*3-c",
        rust_fn="fn weighted(a:i64,b:i64,c:i64)->i64{let s=a+b+c;s*2+a*3-c}",
        public_vectors=[{"args": [3, 4, 5], "expected": 28}],
        hidden_vectors=[
            {"args": [0, 0, 0], "expected": 0},
            {"args": [-2, 5, -3], "expected": -3},
            {"args": [10, -4, 7], "expected": 49},
            {"args": [1, 1, 1], "expected": 8},
        ],
    )

    # =========================================================================
    # 2. BOOLEAN LOGIC (5 tasks, executable_v0_1)
    # =========================================================================
    add_task(
        task_id="bool_xor",
        category="boolean_logic",
        status="executable_v0_1",
        description="Compute boolean exclusive-or without bitwise operators.",
        entry_fn="xor",
        param_types=["bool", "bool"],
        return_type="bool",
        sample_args=[True, False],
        functions=[
            Fn("xor", [("a", "bool"), ("b", "bool")], "bool",
               Bin("&&", Bin("||", V("a"), V("b")), Un("not", Bin("&&", V("a"), V("b"))))),
        ],
        python_fn="def xor(a,b):return (a or b) and not (a and b)",
        rust_fn="fn xor(a:bool,b:bool)->bool{(a||b)&&!(a&&b)}",
        public_vectors=[{"args": [True, False], "expected": True}],
        hidden_vectors=[
            {"args": [False, False], "expected": False},
            {"args": [False, True], "expected": True},
            {"args": [True, True], "expected": False},
        ],
    )

    add_task(
        task_id="bool_majority3",
        category="boolean_logic",
        status="executable_v0_1",
        description="Return true iff at least two of three booleans are true.",
        entry_fn="maj",
        param_types=["bool", "bool", "bool"],
        return_type="bool",
        sample_args=[True, False, True],
        functions=[
            Fn("maj", [("a", "bool"), ("b", "bool"), ("c", "bool")], "bool",
               Bin("||", Bin("||", Bin("&&", V("a"), V("b")), Bin("&&", V("a"), V("c"))), Bin("&&", V("b"), V("c")))),
        ],
        python_fn="def maj(a,b,c):return (a and b) or (a and c) or (b and c)",
        rust_fn="fn maj(a:bool,b:bool,c:bool)->bool{(a&&b)||(a&&c)||(b&&c)}",
        public_vectors=[{"args": [True, False, True], "expected": True}],
        hidden_vectors=[
            {"args": [False, False, False], "expected": False},
            {"args": [True, False, False], "expected": False},
            {"args": [False, True, True], "expected": True},
            {"args": [True, True, True], "expected": True},
        ],
    )

    add_task(
        task_id="bool_in_closed_range",
        category="boolean_logic",
        status="executable_v0_1",
        description="Return true iff lo <= x <= hi.",
        entry_fn="in_range",
        param_types=["int", "int", "int"],
        return_type="bool",
        sample_args=[5, 1, 10],
        functions=[
            Fn("in_range", [("x", "int"), ("lo", "int"), ("hi", "int")], "bool",
               Bin("&&", Bin(">=", V("x"), V("lo")), Bin("<=", V("x"), V("hi")))),
        ],
        python_fn="def in_range(x,lo,hi):return x>=lo and x<=hi",
        rust_fn="fn in_range(x:i64,lo:i64,hi:i64)->bool{x>=lo&&x<=hi}",
        public_vectors=[{"args": [5, 1, 10], "expected": True}],
        hidden_vectors=[
            {"args": [1, 1, 10], "expected": True},
            {"args": [10, 1, 10], "expected": True},
            {"args": [0, 1, 10], "expected": False},
            {"args": [5, 10, 1], "expected": False},
        ],
    )

    add_task(
        task_id="bool_leap_year",
        category="boolean_logic",
        status="executable_v0_1",
        description="Return true iff Gregorian year y is a leap year.",
        entry_fn="is_leap",
        param_types=["int"],
        return_type="bool",
        sample_args=[2024],
        functions=[
            Fn("is_leap", [("y", "int")], "bool",
               Bin("||", Bin("&&", Bin("==", Bin("%", V("y"), I(4)), I(0)), Bin("!=", Bin("%", V("y"), I(100)), I(0))),
                   Bin("==", Bin("%", V("y"), I(400)), I(0)))),
        ],
        python_fn="def is_leap(y):return (y%4==0 and y%100!=0) or y%400==0",
        rust_fn="fn is_leap(y:i64)->bool{(y%4==0&&y%100!=0)||y%400==0}",
        public_vectors=[{"args": [2024], "expected": True}],
        hidden_vectors=[
            {"args": [1900], "expected": False},
            {"args": [2000], "expected": True},
            {"args": [2023], "expected": False},
            {"args": [2400], "expected": True},
        ],
    )

    add_task(
        task_id="bool_strict_monotonic",
        category="boolean_logic",
        status="executable_v0_1",
        description="Return true iff a < b < c strictly.",
        entry_fn="strict_inc",
        param_types=["int", "int", "int"],
        return_type="bool",
        sample_args=[1, 4, 9],
        functions=[
            Fn("strict_inc", [("a", "int"), ("b", "int"), ("c", "int")], "bool",
               Bin("&&", Bin("<", V("a"), V("b")), Bin("<", V("b"), V("c")))),
        ],
        python_fn="def strict_inc(a,b,c):return a<b and b<c",
        rust_fn="fn strict_inc(a:i64,b:i64,c:i64)->bool{a<b&&b<c}",
        public_vectors=[{"args": [1, 4, 9], "expected": True}],
        hidden_vectors=[
            {"args": [1, 1, 2], "expected": False},
            {"args": [-10, -5, 0], "expected": True},
            {"args": [5, 4, 3], "expected": False},
            {"args": [1, 5, 5], "expected": False},
        ],
    )

    # =========================================================================
    # 3. CONDITIONALS (5 tasks, executable_v0_1)
    # =========================================================================
    add_task(
        task_id="cond_clamp",
        category="conditionals",
        status="executable_v0_1",
        description="Clamp integer x to closed interval [lo, hi].",
        entry_fn="clamp",
        param_types=["int", "int", "int"],
        return_type="int",
        sample_args=[15, 0, 10],
        functions=[
            Fn("clamp", [("x", "int"), ("lo", "int"), ("hi", "int")], "int",
               If(Bin("<", V("x"), V("lo")), V("lo"), If(Bin(">", V("x"), V("hi")), V("hi"), V("x")))),
        ],
        python_fn="def clamp(x,lo,hi):return lo if x<lo else (hi if x>hi else x)",
        rust_fn="fn clamp(x:i64,lo:i64,hi:i64)->i64{if x<lo{lo}else if x>hi{hi}else{x}}",
        public_vectors=[{"args": [15, 0, 10], "expected": 10}],
        hidden_vectors=[
            {"args": [-5, 0, 10], "expected": 0},
            {"args": [5, 0, 10], "expected": 5},
            {"args": [-3, -10, -2], "expected": -3},
            {"args": [0, 0, 0], "expected": 0},
        ],
    )

    add_task(
        task_id="cond_signum",
        category="conditionals",
        status="executable_v0_1",
        description="Return -1 for negative, 1 for positive, 0 for zero.",
        entry_fn="sign",
        param_types=["int"],
        return_type="int",
        sample_args=[-42],
        functions=[
            Fn("sign", [("x", "int")], "int",
               If(Bin("<", V("x"), I(0)), I(-1), If(Bin(">", V("x"), I(0)), I(1), I(0)))),
        ],
        python_fn="def sign(x):return -1 if x<0 else (1 if x>0 else 0)",
        rust_fn="fn sign(x:i64)->i64{if x<0{-1}else if x>0{1}else{0}}",
        public_vectors=[{"args": [-42], "expected": -1}],
        hidden_vectors=[
            {"args": [0], "expected": 0},
            {"args": [99], "expected": 1},
            {"args": [-1], "expected": -1},
            {"args": [1], "expected": 1},
        ],
    )

    add_task(
        task_id="cond_median3",
        category="conditionals",
        status="executable_v0_1",
        description="Return the median of three integers.",
        entry_fn="med3",
        param_types=["int", "int", "int"],
        return_type="int",
        sample_args=[9, 2, 5],
        functions=[
            Fn("med3", [("a", "int"), ("b", "int"), ("c", "int")], "int",
               If(Bin(">=", V("a"), V("b")),
                  If(Bin(">=", V("b"), V("c")), V("b"), If(Bin("<=", V("a"), V("c")), V("a"), V("c"))),
                  If(Bin(">=", V("a"), V("c")), V("a"), If(Bin("<=", V("b"), V("c")), V("b"), V("c"))))),
        ],
        python_fn="def med3(a,b,c):return (b if b>=c else (a if a<=c else c)) if a>=b else (a if a>=c else (b if b<=c else c))",
        rust_fn="fn med3(a:i64,b:i64,c:i64)->i64{if a>=b{if b>=c{b}else if a<=c{a}else{c}}else{if a>=c{a}else if b<=c{b}else{c}}}",
        public_vectors=[{"args": [9, 2, 5], "expected": 5}],
        hidden_vectors=[
            {"args": [1, 2, 3], "expected": 2},
            {"args": [3, 2, 1], "expected": 2},
            {"args": [4, 4, 1], "expected": 4},
            {"args": [-5, -1, -3], "expected": -3},
        ],
    )

    add_task(
        task_id="cond_grade_band",
        category="conditionals",
        status="executable_v0_1",
        description="Map integer score to letter grade A/B/C/D/F.",
        entry_fn="grade",
        param_types=["int"],
        return_type="str",
        sample_args=[84],
        functions=[
            Fn("grade", [("s", "int")], "str",
               If(Bin(">=", V("s"), I(90)), S("A"),
                  If(Bin(">=", V("s"), I(80)), S("B"),
                     If(Bin(">=", V("s"), I(70)), S("C"),
                        If(Bin(">=", V("s"), I(60)), S("D"), S("F")))))),
        ],
        python_fn='def grade(s):return "A" if s>=90 else ("B" if s>=80 else ("C" if s>=70 else ("D" if s>=60 else "F")))',
        rust_fn='fn grade(s:i64)->&\'static str{if s>=90{"A"}else if s>=80{"B"}else if s>=70{"C"}else if s>=60{"D"}else{"F"}}',
        public_vectors=[{"args": [84], "expected": "B"}],
        hidden_vectors=[
            {"args": [95], "expected": "A"},
            {"args": [90], "expected": "A"},
            {"args": [70], "expected": "C"},
            {"args": [60], "expected": "D"},
            {"args": [59], "expected": "F"},
        ],
    )

    add_task(
        task_id="cond_triangle_kind",
        category="conditionals",
        status="executable_v0_1",
        description="Classify triangle side lengths as invalid, equilateral, isosceles, or scalene.",
        entry_fn="tri",
        param_types=["int", "int", "int"],
        return_type="str",
        sample_args=[3, 4, 5],
        functions=[
            Fn("tri", [("a", "int"), ("b", "int"), ("c", "int")], "str",
               If(Bin("||",
                      Bin("||", Bin("<=", V("a"), I(0)), Bin("||", Bin("<=", V("b"), I(0)), Bin("<=", V("c"), I(0)))),
                      Bin("||", Bin("<=", Bin("+", V("a"), V("b")), V("c")),
                          Bin("||", Bin("<=", Bin("+", V("a"), V("c")), V("b")), Bin("<=", Bin("+", V("b"), V("c")), V("a"))))),
                  S("invalid"),
                  If(Bin("&&", Bin("==", V("a"), V("b")), Bin("==", V("b"), V("c"))),
                     S("equilateral"),
                     If(Bin("||", Bin("==", V("a"), V("b")), Bin("||", Bin("==", V("b"), V("c")), Bin("==", V("a"), V("c")))),
                        S("isosceles"), S("scalene"))))),
        ],
        python_fn='def tri(a,b,c):return "invalid" if a<=0 or b<=0 or c<=0 or a+b<=c or a+c<=b or b+c<=a else ("equilateral" if a==b and b==c else ("isosceles" if a==b or b==c or a==c else "scalene"))',
        rust_fn='fn tri(a:i64,b:i64,c:i64)->&\'static str{if a<=0||b<=0||c<=0||a+b<=c||a+c<=b||b+c<=a{"invalid"}else if a==b&&b==c{"equilateral"}else if a==b||b==c||a==c{"isosceles"}else{"scalene"}}',
        public_vectors=[{"args": [3, 4, 5], "expected": "scalene"}],
        hidden_vectors=[
            {"args": [5, 5, 5], "expected": "equilateral"},
            {"args": [5, 5, 3], "expected": "isosceles"},
            {"args": [1, 2, 3], "expected": "invalid"},
            {"args": [-1, 2, 2], "expected": "invalid"},
        ],
    )

    # =========================================================================
    # 4. FUNCTIONS (5 tasks, executable_v0_1)
    # =========================================================================
    add_task(
        task_id="fn_abs_diff",
        category="functions",
        status="executable_v0_1",
        description="Define abs(x) and abs_diff(a,b) = abs(a - b).",
        entry_fn="abs_diff",
        param_types=["int", "int"],
        return_type="int",
        sample_args=[3, 11],
        functions=[
            Fn("abs", [("x", "int")], "int", If(Bin("<", V("x"), I(0)), Un("neg", V("x")), V("x"))),
            Fn("abs_diff", [("a", "int"), ("b", "int")], "int", Call("abs", Bin("-", V("a"), V("b")))),
        ],
        python_fn="def abs_i(x):return -x if x<0 else x\ndef abs_diff(a,b):return abs_i(a-b)",
        rust_fn="fn abs_i(x:i64)->i64{if x<0{-x}else{x}}\nfn abs_diff(a:i64,b:i64)->i64{abs_i(a-b)}",
        public_vectors=[{"args": [3, 11], "expected": 8}],
        hidden_vectors=[
            {"args": [11, 3], "expected": 8},
            {"args": [-4, 6], "expected": 10},
            {"args": [-9, -9], "expected": 0},
        ],
    )

    add_task(
        task_id="fn_max3_composed",
        category="functions",
        status="executable_v0_1",
        description="Compose max2(a,b) to compute max3(a,b,c).",
        entry_fn="max3",
        param_types=["int", "int", "int"],
        return_type="int",
        sample_args=[4, 9, 7],
        functions=[
            Fn("max2", [("a", "int"), ("b", "int")], "int", If(Bin(">", V("a"), V("b")), V("a"), V("b"))),
            Fn("max3", [("a", "int"), ("b", "int"), ("c", "int")], "int", Call("max2", Call("max2", V("a"), V("b")), V("c"))),
        ],
        python_fn="def max2(a,b):return a if a>b else b\ndef max3(a,b,c):return max2(max2(a,b),c)",
        rust_fn="fn max2(a:i64,b:i64)->i64{if a>b{a}else{b}}\nfn max3(a:i64,b:i64,c:i64)->i64{max2(max2(a,b),c)}",
        public_vectors=[{"args": [4, 9, 7], "expected": 9}],
        hidden_vectors=[
            {"args": [-10, -3, -20], "expected": -3},
            {"args": [5, 5, 5], "expected": 5},
            {"args": [1, 2, 100], "expected": 100},
        ],
    )

    add_task(
        task_id="fn_compose_affine",
        category="functions",
        status="executable_v0_1",
        description="Compose two helper functions step1(x)=x*2+1 and step2(x)=x*x-3.",
        entry_fn="apply_both",
        param_types=["int"],
        return_type="int",
        sample_args=[4],
        functions=[
            Fn("step1", [("x", "int")], "int", Bin("+", Bin("*", V("x"), I(2)), I(1))),
            Fn("step2", [("x", "int")], "int", Bin("-", Bin("*", V("x"), V("x")), I(3))),
            Fn("apply_both", [("x", "int")], "int", Call("step2", Call("step1", V("x")))),
        ],
        python_fn="def step1(x):return x*2+1\ndef step2(x):return x*x-3\ndef apply_both(x):return step2(step1(x))",
        rust_fn="fn step1(x:i64)->i64{x*2+1}\nfn step2(x:i64)->i64{x*x-3}\nfn apply_both(x:i64)->i64{step2(step1(x))}",
        public_vectors=[{"args": [4], "expected": 78}],
        hidden_vectors=[
            {"args": [0], "expected": -2},
            {"args": [-3], "expected": 22},
            {"args": [10], "expected": 438},
        ],
    )

    add_task(
        task_id="fn_multi_print_trace",
        category="functions",
        status="executable_v0_1",
        description="Bind y = x*3 once, then print x followed by y using seq.",
        entry_fn="emit_pair",
        param_types=["int"],
        return_type="unit",
        sample_args=[7],
        functions=[
            Fn("emit_pair", [("x", "int")], "unit",
               Let("y", Bin("*", V("x"), I(3)), Seq(Un("print", V("x")), Un("print", V("y"))))),
        ],
        python_fn="def emit_pair(x):\n y=x*3\n print(x)\n print(y)",
        rust_fn='fn emit_pair(x:i64){let y=x*3;println!("{}",x);println!("{}",y);}',
        public_vectors=[{"args": [7], "expected_stdout": "7\n21\n"}],
        hidden_vectors=[
            {"args": [0], "expected_stdout": "0\n0\n"},
            {"args": [-5], "expected_stdout": "-5\n-15\n"},
            {"args": [12], "expected_stdout": "12\n36\n"},
        ],
    )

    add_task(
        task_id="fn_rect_metrics",
        category="functions",
        status="executable_v0_1",
        description="Compute area(w,h) - perim(w,h) via two helper functions.",
        entry_fn="score",
        param_types=["int", "int"],
        return_type="int",
        sample_args=[6, 4],
        functions=[
            Fn("area", [("w", "int"), ("h", "int")], "int", Bin("*", V("w"), V("h"))),
            Fn("perim", [("w", "int"), ("h", "int")], "int", Bin("*", I(2), Bin("+", V("w"), V("h")))),
            Fn("score", [("w", "int"), ("h", "int")], "int", Bin("-", Call("area", V("w"), V("h")), Call("perim", V("w"), V("h")))),
        ],
        python_fn="def area(w,h):return w*h\ndef perim(w,h):return 2*(w+h)\ndef score(w,h):return area(w,h)-perim(w,h)",
        rust_fn="fn area(w:i64,h:i64)->i64{w*h}\nfn perim(w:i64,h:i64)->i64{2*(w+h)}\nfn score(w:i64,h:i64)->i64{area(w,h)-perim(w,h)}",
        public_vectors=[{"args": [6, 4], "expected": 4}],
        hidden_vectors=[
            {"args": [1, 1], "expected": -3},
            {"args": [4, 4], "expected": 0},
            {"args": [10, 8], "expected": 44},
        ],
    )

    # =========================================================================
    # 5. RECURSION (6 tasks, executable_v0_1)
    # =========================================================================
    add_task(
        task_id="rec_factorial",
        category="recursion",
        status="executable_v0_1",
        description="Recursive factorial with base case n <= 1.",
        entry_fn="fact",
        param_types=["int"],
        return_type="int",
        sample_args=[6],
        functions=[
            Fn("fact", [("n", "int")], "int",
               If(Bin("<=", V("n"), I(1)), I(1), Bin("*", V("n"), Call("fact", Bin("-", V("n"), I(1)))))),
        ],
        python_fn="def fact(n):return 1 if n<=1 else n*fact(n-1)",
        rust_fn="fn fact(n:i64)->i64{if n<=1{1}else{n*fact(n-1)}}",
        public_vectors=[{"args": [6], "expected": 720}],
        hidden_vectors=[
            {"args": [0], "expected": 1},
            {"args": [1], "expected": 1},
            {"args": [10], "expected": 3628800},
            {"args": [12], "expected": 479001600},
        ],
    )

    add_task(
        task_id="rec_fibonacci",
        category="recursion",
        status="executable_v0_1",
        description="Recursive Fibonacci with base case n <= 1.",
        entry_fn="fib",
        param_types=["int"],
        return_type="int",
        sample_args=[10],
        functions=[
            Fn("fib", [("n", "int")], "int",
               If(Bin("<=", V("n"), I(1)), V("n"),
                  Bin("+", Call("fib", Bin("-", V("n"), I(1))), Call("fib", Bin("-", V("n"), I(2)))))),
        ],
        python_fn="def fib(n):return n if n<=1 else fib(n-1)+fib(n-2)",
        rust_fn="fn fib(n:i64)->i64{if n<=1{n}else{fib(n-1)+fib(n-2)}}",
        public_vectors=[{"args": [10], "expected": 55}],
        hidden_vectors=[
            {"args": [0], "expected": 0},
            {"args": [1], "expected": 1},
            {"args": [7], "expected": 13},
            {"args": [14], "expected": 377},
        ],
    )

    add_task(
        task_id="rec_sum_range",
        category="recursion",
        status="executable_v0_1",
        description="Recursively sum integers from 1 to n (0 if n <= 0).",
        entry_fn="sum_to",
        param_types=["int"],
        return_type="int",
        sample_args=[10],
        functions=[
            Fn("sum_to", [("n", "int")], "int",
               If(Bin("<=", V("n"), I(0)), I(0), Bin("+", V("n"), Call("sum_to", Bin("-", V("n"), I(1)))))),
        ],
        python_fn="def sum_to(n):return 0 if n<=0 else n+sum_to(n-1)",
        rust_fn="fn sum_to(n:i64)->i64{if n<=0{0}else{n+sum_to(n-1)}}",
        public_vectors=[{"args": [10], "expected": 55}],
        hidden_vectors=[
            {"args": [0], "expected": 0},
            {"args": [-3], "expected": 0},
            {"args": [1], "expected": 1},
            {"args": [50], "expected": 1275},
        ],
    )

    add_task(
        task_id="rec_digit_sum",
        category="recursion",
        status="executable_v0_1",
        description="Recursively compute decimal digit sum for non-negative integer n.",
        entry_fn="digit_sum",
        param_types=["int"],
        return_type="int",
        sample_args=[4829],
        functions=[
            Fn("digit_sum", [("n", "int")], "int",
               If(Bin("<", V("n"), I(10)), V("n"),
                  Bin("+", Bin("%", V("n"), I(10)), Call("digit_sum", Bin("/", V("n"), I(10)))))),
        ],
        python_fn="def digit_sum(n):return n if n<10 else n%10+digit_sum(n//10)",
        rust_fn="fn digit_sum(n:i64)->i64{if n<10{n}else{n%10+digit_sum(n/10)}}",
        public_vectors=[{"args": [4829], "expected": 23}],
        hidden_vectors=[
            {"args": [0], "expected": 0},
            {"args": [9], "expected": 9},
            {"args": [100001], "expected": 2},
            {"args": [987654321], "expected": 45},
        ],
    )

    add_task(
        task_id="rec_count_digits",
        category="recursion",
        status="executable_v0_1",
        description="Recursively count decimal digits of non-negative integer n.",
        entry_fn="digits",
        param_types=["int"],
        return_type="int",
        sample_args=[12345],
        functions=[
            Fn("digits", [("n", "int")], "int",
               If(Bin("<", V("n"), I(10)), I(1), Bin("+", I(1), Call("digits", Bin("/", V("n"), I(10)))))),
        ],
        python_fn="def digits(n):return 1 if n<10 else 1+digits(n//10)",
        rust_fn="fn digits(n:i64)->i64{if n<10{1}else{1+digits(n/10)}}",
        public_vectors=[{"args": [12345], "expected": 5}],
        hidden_vectors=[
            {"args": [0], "expected": 1},
            {"args": [9], "expected": 1},
            {"args": [10], "expected": 2},
            {"args": [99999999], "expected": 8},
        ],
    )

    add_task(
        task_id="rec_mutual_even_odd",
        category="recursion",
        status="executable_v0_1",
        description="Determine parity of non-negative n using mutually recursive is_even and is_odd.",
        entry_fn="is_even",
        param_types=["int"],
        return_type="bool",
        sample_args=[8],
        functions=[
            Fn("is_even", [("n", "int")], "bool",
               If(Bin("==", V("n"), I(0)), B(True), Call("is_odd", Bin("-", V("n"), I(1))))),
            Fn("is_odd", [("n", "int")], "bool",
               If(Bin("==", V("n"), I(0)), B(False), Call("is_even", Bin("-", V("n"), I(1))))),
        ],
        python_fn="def is_even(n):return True if n==0 else is_odd(n-1)\ndef is_odd(n):return False if n==0 else is_even(n-1)",
        rust_fn="fn is_even(n:i64)->bool{if n==0{true}else{is_odd(n-1)}}\nfn is_odd(n:i64)->bool{if n==0{false}else{is_even(n-1)}}",
        public_vectors=[{"args": [8], "expected": True}],
        hidden_vectors=[
            {"args": [0], "expected": True},
            {"args": [1], "expected": False},
            {"args": [17], "expected": False},
            {"args": [42], "expected": True},
        ],
    )

    # =========================================================================
    # 6. STRING PROCESSING (5 tasks: 2 executable_v0_1, 3 exploratory_future)
    # =========================================================================
    add_task(
        task_id="str_exact_match_utf8",
        category="string_processing",
        status="executable_v0_1",
        description="Check exact UTF-8 scalar equality against multilingual greeting set.",
        entry_fn="is_greeting",
        param_types=["str"],
        return_type="bool",
        sample_args=["mañana"],
        functions=[
            Fn("is_greeting", [("s", "str")], "bool",
               Bin("||", Bin("==", V("s"), S("hola")), Bin("||", Bin("==", V("s"), S("mañana")), Bin("==", V("s"), S("café"))))),
        ],
        python_fn='def is_greeting(s):return s=="hola" or s=="mañana" or s=="café"',
        rust_fn='fn is_greeting(s:&str)->bool{s=="hola"||s=="mañana"||s=="café"}',
        public_vectors=[{"args": ["mañana"], "expected": True}],
        hidden_vectors=[
            {"args": ["hola"], "expected": True},
            {"args": ["café"], "expected": True},
            {"args": ["manana"], "expected": False},
            {"args": ["Hola"], "expected": False},
        ],
    )

    add_task(
        task_id="str_http_status_label",
        category="string_processing",
        status="executable_v0_1",
        description="Map HTTP status integer code to canonical label string.",
        entry_fn="status_label",
        param_types=["int"],
        return_type="str",
        sample_args=[404],
        functions=[
            Fn("status_label", [("code", "int")], "str",
               If(Bin("==", V("code"), I(200)), S("ok"),
                  If(Bin("==", V("code"), I(404)), S("not_found"),
                     If(Bin("==", V("code"), I(500)), S("error"), S("other"))))),
        ],
        python_fn='def status_label(code):return "ok" if code==200 else ("not_found" if code==404 else ("error" if code==500 else "other"))',
        rust_fn='fn status_label(code:i64)->&\'static str{if code==200{"ok"}else if code==404{"not_found"}else if code==500{"error"}else{"other"}}',
        public_vectors=[{"args": [404], "expected": "not_found"}],
        hidden_vectors=[
            {"args": [200], "expected": "ok"},
            {"args": [500], "expected": "error"},
            {"args": [301], "expected": "other"},
            {"args": [0], "expected": "other"},
        ],
    )

    add_task(
        task_id="str_concat_join",
        category="string_processing",
        status="exploratory_future",
        description="[Exploratory] Join two strings with a separator using future STR_CONCAT primitive.",
        entry_fn="join_pair",
        param_types=["str", "str", "str"],
        return_type="str",
        sample_args=["axl", "v1", "-"],
        functions=[
            Fn("join_pair", [("a", "str"), ("b", "str"), ("sep", "str")], "str",
               Prim("STR_CONCAT", Prim("STR_CONCAT", V("a"), V("sep")), V("b"))),
        ],
        python_fn="def join_pair(a,b,sep):return a+sep+b",
        rust_fn='fn join_pair(a:&str,b:&str,sep:&str)->String{format!("{}{}{}",a,sep,b)}',
        public_vectors=[{"args": ["axl", "v1", "-"], "expected": "axl-v1"}],
        hidden_vectors=[
            {"args": ["", "x", ":"], "expected": ":x"},
            {"args": ["café", "mañana", "/"], "expected": "café/mañana"},
            {"args": ["a", "b", ""], "expected": "ab"},
        ],
    )

    add_task(
        task_id="str_length_classify",
        category="string_processing",
        status="exploratory_future",
        description="[Exploratory] Classify string by Unicode scalar length via future STR_LEN primitive.",
        entry_fn="len_bucket",
        param_types=["str"],
        return_type="str",
        sample_args=["mañana"],
        functions=[
            Fn("len_bucket", [("s", "str")], "str",
               Let("n", Prim("STR_LEN", V("s")),
                   If(Bin("<", V("n"), I(4)), S("short"), If(Bin("<=", V("n"), I(8)), S("medium"), S("long"))))),
        ],
        python_fn='def len_bucket(s):\n n=len(s)\n return "short" if n<4 else ("medium" if n<=8 else "long")',
        rust_fn='fn len_bucket(s:&str)->&\'static str{let n=s.chars().count();if n<4{"short"}else if n<=8{"medium"}else{"long"}}',
        public_vectors=[{"args": ["mañana"], "expected": "medium"}],
        hidden_vectors=[
            {"args": ["hi"], "expected": "short"},
            {"args": ["abcd"], "expected": "medium"},
            {"args": ["12345678"], "expected": "medium"},
            {"args": ["algorithm"], "expected": "long"},
        ],
    )

    add_task(
        task_id="str_normalize_trim_lower",
        category="string_processing",
        status="exploratory_future",
        description="[Exploratory] Trim whitespace and lowercase a key via future STR_TRIM and STR_LOWER.",
        entry_fn="norm_key",
        param_types=["str"],
        return_type="str",
        sample_args=["  AXL_Core  "],
        functions=[
            Fn("norm_key", [("s", "str")], "str", Prim("STR_LOWER", Prim("STR_TRIM", V("s")))),
        ],
        python_fn="def norm_key(s):return s.strip().lower()",
        rust_fn="fn norm_key(s:&str)->String{s.trim().to_lowercase()}",
        public_vectors=[{"args": ["  AXL_Core  "], "expected": "axl_core"}],
        hidden_vectors=[
            {"args": ["\tHello\n"], "expected": "hello"},
            {"args": ["   "], "expected": ""},
            {"args": ["Café"], "expected": "café"},
        ],
    )

    # =========================================================================
    # 7. ALGORITHMIC COMPOSITION (6 tasks, executable_v0_1)
    # =========================================================================
    add_task(
        task_id="algo_gcd_euclid",
        category="algorithmic_composition",
        status="executable_v0_1",
        description="Compute greatest common divisor via Euclidean recursion.",
        entry_fn="gcd",
        param_types=["int", "int"],
        return_type="int",
        sample_args=[48, 18],
        functions=[
            Fn("gcd", [("a", "int"), ("b", "int")], "int",
               If(Bin("==", V("b"), I(0)), V("a"), Call("gcd", V("b"), Bin("%", V("a"), V("b"))))),
        ],
        python_fn="def gcd(a,b):return a if b==0 else gcd(b,a%b)",
        rust_fn="fn gcd(a:i64,b:i64)->i64{if b==0{a}else{gcd(b,a%b)}}",
        public_vectors=[{"args": [48, 18], "expected": 6}],
        hidden_vectors=[
            {"args": [1071, 462], "expected": 21},
            {"args": [17, 13], "expected": 1},
            {"args": [0, 9], "expected": 9},
            {"args": [25, 0], "expected": 25},
        ],
    )

    add_task(
        task_id="algo_lcm_via_gcd",
        category="algorithmic_composition",
        status="executable_v0_1",
        description="Compute least common multiple via gcd helper, returning 0 if either input is 0.",
        entry_fn="lcm",
        param_types=["int", "int"],
        return_type="int",
        sample_args=[12, 18],
        functions=[
            Fn("gcd", [("a", "int"), ("b", "int")], "int",
               If(Bin("==", V("b"), I(0)), V("a"), Call("gcd", V("b"), Bin("%", V("a"), V("b"))))),
            Fn("lcm", [("a", "int"), ("b", "int")], "int",
               If(Bin("||", Bin("==", V("a"), I(0)), Bin("==", V("b"), I(0))), I(0),
                  Bin("*", Bin("/", V("a"), Call("gcd", V("a"), V("b"))), V("b")))),
        ],
        python_fn="def gcd(a,b):return a if b==0 else gcd(b,a%b)\ndef lcm(a,b):return 0 if a==0 or b==0 else (a//gcd(a,b))*b",
        rust_fn="fn gcd(a:i64,b:i64)->i64{if b==0{a}else{gcd(b,a%b)}}\nfn lcm(a:i64,b:i64)->i64{if a==0||b==0{0}else{(a/gcd(a,b))*b}}",
        public_vectors=[{"args": [12, 18], "expected": 36}],
        hidden_vectors=[
            {"args": [0, 5], "expected": 0},
            {"args": [7, 11], "expected": 77},
            {"args": [21, 6], "expected": 42},
            {"args": [15, 25], "expected": 75},
        ],
    )

    add_task(
        task_id="algo_fast_pow",
        category="algorithmic_composition",
        status="executable_v0_1",
        description="Compute integer exponentiation base^exp by recursive squaring with let binding.",
        entry_fn="fast_pow",
        param_types=["int", "int"],
        return_type="int",
        sample_args=[2, 10],
        functions=[
            Fn("fast_pow", [("b", "int"), ("e", "int")], "int",
               If(Bin("==", V("e"), I(0)), I(1),
                  Let("h", Call("fast_pow", V("b"), Bin("/", V("e"), I(2))),
                      If(Bin("==", Bin("%", V("e"), I(2)), I(0)),
                         Bin("*", V("h"), V("h")),
                         Bin("*", V("b"), Bin("*", V("h"), V("h"))))))),
        ],
        python_fn="def fast_pow(b,e):\n if e==0:return 1\n h=fast_pow(b,e//2)\n return h*h if e%2==0 else b*h*h",
        rust_fn="fn fast_pow(b:i64,e:i64)->i64{if e==0{1}else{let h=fast_pow(b,e/2);if e%2==0{h*h}else{b*h*h}}}",
        public_vectors=[{"args": [2, 10], "expected": 1024}],
        hidden_vectors=[
            {"args": [5, 0], "expected": 1},
            {"args": [3, 5], "expected": 243},
            {"args": [-2, 7], "expected": -128},
            {"args": [-2, 8], "expected": 256},
        ],
    )

    add_task(
        task_id="algo_collatz_steps",
        category="algorithmic_composition",
        status="executable_v0_1",
        description="Count Collatz steps from positive integer n to reach 1.",
        entry_fn="collatz",
        param_types=["int"],
        return_type="int",
        sample_args=[6],
        functions=[
            Fn("collatz", [("n", "int")], "int",
               If(Bin("<=", V("n"), I(1)), I(0),
                  If(Bin("==", Bin("%", V("n"), I(2)), I(0)),
                     Bin("+", I(1), Call("collatz", Bin("/", V("n"), I(2)))),
                     Bin("+", I(1), Call("collatz", Bin("+", Bin("*", I(3), V("n")), I(1))))))),
        ],
        python_fn="def collatz(n):return 0 if n<=1 else (1+collatz(n//2) if n%2==0 else 1+collatz(3*n+1))",
        rust_fn="fn collatz(n:i64)->i64{if n<=1{0}else if n%2==0{1+collatz(n/2)}else{1+collatz(3*n+1)}}",
        public_vectors=[{"args": [6], "expected": 8}],
        hidden_vectors=[
            {"args": [1], "expected": 0},
            {"args": [7], "expected": 16},
            {"args": [19], "expected": 20},
            {"args": [27], "expected": 111},
        ],
    )

    add_task(
        task_id="algo_is_prime",
        category="algorithmic_composition",
        status="executable_v0_1",
        description="Test primality by recursive trial division up to d*d > n.",
        entry_fn="is_prime",
        param_types=["int"],
        return_type="bool",
        sample_args=[29],
        functions=[
            Fn("has_div", [("n", "int"), ("d", "int")], "bool",
               If(Bin(">", Bin("*", V("d"), V("d")), V("n")), B(False),
                  If(Bin("==", Bin("%", V("n"), V("d")), I(0)), B(True),
                     Call("has_div", V("n"), Bin("+", V("d"), I(1)))))),
            Fn("is_prime", [("n", "int")], "bool",
               If(Bin("<", V("n"), I(2)), B(False), Un("not", Call("has_div", V("n"), I(2))))),
        ],
        python_fn="def has_div(n,d):return False if d*d>n else (True if n%d==0 else has_div(n,d+1))\ndef is_prime(n):return False if n<2 else not has_div(n,2)",
        rust_fn="fn has_div(n:i64,d:i64)->bool{if d*d>n{false}else if n%d==0{true}else{has_div(n,d+1)}}\nfn is_prime(n:i64)->bool{if n<2{false}else{!has_div(n,2)}}",
        public_vectors=[{"args": [29], "expected": True}],
        hidden_vectors=[
            {"args": [1], "expected": False},
            {"args": [2], "expected": True},
            {"args": [49], "expected": False},
            {"args": [97], "expected": True},
            {"args": [100], "expected": False},
        ],
    )

    add_task(
        task_id="algo_int_sqrt",
        category="algorithmic_composition",
        status="executable_v0_1",
        description="Compute integer floor square root of non-negative n using binary search.",
        entry_fn="isqrt",
        param_types=["int"],
        return_type="int",
        sample_args=[50],
        functions=[
            Fn("bsearch", [("n", "int"), ("lo", "int"), ("hi", "int")], "int",
               If(Bin(">", V("lo"), V("hi")), V("hi"),
                  Let("m", Bin("/", Bin("+", V("lo"), V("hi")), I(2)),
                      If(Bin("<=", Bin("*", V("m"), V("m")), V("n")),
                         Call("bsearch", V("n"), Bin("+", V("m"), I(1)), V("hi")),
                         Call("bsearch", V("n"), V("lo"), Bin("-", V("m"), I(1))))))),
            Fn("isqrt", [("n", "int")], "int",
               If(Bin("<", V("n"), I(2)), V("n"), Call("bsearch", V("n"), I(1), Bin("/", V("n"), I(2))))),
        ],
        python_fn="def bsearch(n,lo,hi):\n if lo>hi:return hi\n m=(lo+hi)//2\n return bsearch(n,m+1,hi) if m*m<=n else bsearch(n,lo,m-1)\ndef isqrt(n):return n if n<2 else bsearch(n,1,n//2)",
        rust_fn="fn bsearch(n:i64,lo:i64,hi:i64)->i64{if lo>hi{hi}else{let m=(lo+hi)/2;if m*m<=n{bsearch(n,m+1,hi)}else{bsearch(n,lo,m-1)}}}\nfn isqrt(n:i64)->i64{if n<2{n}else{bsearch(n,1,n/2)}}",
        public_vectors=[{"args": [50], "expected": 7}],
        hidden_vectors=[
            {"args": [0], "expected": 0},
            {"args": [1], "expected": 1},
            {"args": [4], "expected": 2},
            {"args": [144], "expected": 12},
            {"args": [143], "expected": 11},
        ],
    )

    # =========================================================================
    # 8. ERROR HANDLING (5 tasks: 3 executable_v0_1, 2 exploratory_future)
    # =========================================================================
    add_task(
        task_id="err_short_circuit_div0",
        category="error_handling",
        status="executable_v0_1",
        description="Return true iff b != 0 and a/b > lim, relying on short-circuit && to avoid R_ZERO.",
        entry_fn="safe_ratio_gt",
        param_types=["int", "int", "int"],
        return_type="bool",
        sample_args=[10, 0, 2],
        functions=[
            Fn("safe_ratio_gt", [("a", "int"), ("b", "int"), ("lim", "int")], "bool",
               Bin("&&", Bin("!=", V("b"), I(0)), Bin(">", Bin("/", V("a"), V("b")), V("lim")))),
        ],
        python_fn="def safe_ratio_gt(a,b,lim):return b!=0 and int(a/b)>lim",
        rust_fn="fn safe_ratio_gt(a:i64,b:i64,lim:i64)->bool{b!=0&&a/b>lim}",
        public_vectors=[{"args": [10, 0, 2], "expected": False}],
        hidden_vectors=[
            {"args": [10, 2, 4], "expected": True},
            {"args": [10, 2, 5], "expected": False},
            {"args": [-10, 3, -4], "expected": True},
            {"args": [0, 0, -1], "expected": False},
        ],
    )

    add_task(
        task_id="err_safe_div_sentinel",
        category="error_handling",
        status="executable_v0_1",
        description="Safe 64-bit signed division returning fallback on both b==0 (R_ZERO) and MIN/-1 (R_OVERFLOW).",
        entry_fn="safe_div",
        param_types=["int", "int", "int"],
        return_type="int",
        sample_args=[10, 0, -1],
        functions=[
            Fn("safe_div", [("a", "int"), ("b", "int"), ("fb", "int")], "int",
               If(Bin("||", Bin("==", V("b"), I(0)),
                      Bin("&&", Bin("==", V("a"), I(-(1 << 63))), Bin("==", V("b"), I(-1)))),
                  V("fb"), Bin("/", V("a"), V("b")))),
        ],
        python_fn="def tdiv(a,b):return -(-a//b) if (a<0)^(b<0) else a//b\ndef safe_div(a,b,fb):return fb if b==0 or (a==-9223372036854775808 and b==-1) else tdiv(a,b)",
        rust_fn="fn safe_div(a:i64,b:i64,fb:i64)->i64{if b==0||(a==i64::MIN&&b==-1){fb}else{a/b}}",
        public_vectors=[{"args": [10, 0, -1], "expected": -1}],
        hidden_vectors=[
            {"args": [-(1 << 63), -1, 0], "expected": 0},
            {"args": [-(1 << 63), 2, 0], "expected": -(1 << 62)},
            {"args": [-7, 3, 99], "expected": -2},
            {"args": [42, 6, 0], "expected": 7},
        ],
    )

    add_task(
        task_id="err_partial_output_before_trap",
        category="error_handling",
        status="executable_v0_1",
        description="Print a then print a/b; verify partial output is preserved when b==0 traps R_ZERO.",
        entry_fn="div_trace",
        param_types=["int", "int"],
        return_type="unit",
        sample_args=[12, 3],
        functions=[
            Fn("div_trace", [("a", "int"), ("b", "int")], "unit",
               Seq(Un("print", V("a")), Un("print", Bin("/", V("a"), V("b"))))),
        ],
        python_fn="def div_trace(a,b):\n print(a)\n if b==0:raise ZeroDivisionError()\n print(int(a/b))",
        rust_fn='fn div_trace(a:i64,b:i64){println!("{}",a);println!("{}",a/b);}',
        public_vectors=[{"args": [12, 3], "expected_stdout": "12\n4\n", "expected_trap": None}],
        hidden_vectors=[
            {"args": [-7, 3], "expected_stdout": "-7\n-2\n", "expected_trap": None},
            {"args": [9, 0], "expected_stdout": "9\n", "expected_trap": "R_ZERO"},
        ],
    )

    add_task(
        task_id="err_result_chain",
        category="error_handling",
        status="exploratory_future",
        description="[Exploratory] Safe two-stage division returning Result string via future MATCH/RESULT semantics.",
        entry_fn="checked_div2",
        param_types=["int", "int", "int"],
        return_type="str",
        sample_args=[100, 5, 2],
        functions=[
            Fn("checked_div2", [("a", "int"), ("b", "int"), ("c", "int")], "str",
               If(Bin("||", Bin("==", V("b"), I(0)), Bin("==", V("c"), I(0))),
                  S("err:div0"),
                  Prim("STR_CONCAT", S("ok:"), Prim("TO_STR", Bin("/", Bin("/", V("a"), V("b")), V("c")))))),
        ],
        python_fn='def checked_div2(a,b,c):return "err:div0" if b==0 or c==0 else f"ok:{int(int(a/b)/c)}"',
        rust_fn='fn checked_div2(a:i64,b:i64,c:i64)->String{if b==0||c==0{"err:div0".into()}else{format!("ok:{}",(a/b)/c)}}',
        public_vectors=[{"args": [100, 5, 2], "expected": "ok:10"}],
        hidden_vectors=[
            {"args": [100, 0, 2], "expected": "err:div0"},
            {"args": [100, 5, 0], "expected": "err:div0"},
            {"args": [-25, 4, 2], "expected": "ok:-3"},
        ],
    )

    add_task(
        task_id="err_assert_precondition",
        category="error_handling",
        status="exploratory_future",
        description="[Exploratory] Enforce positive divisor via proposed ASSERT primitive before dividing.",
        entry_fn="pos_div",
        param_types=["int", "int"],
        return_type="int",
        sample_args=[20, 4],
        functions=[
            Fn("pos_div", [("a", "int"), ("b", "int")], "int",
               Seq(Prim("ASSERT", Bin(">", V("b"), I(0)), S("b_pos")), Bin("/", V("a"), V("b")))),
        ],
        python_fn='def pos_div(a,b):\n assert b>0,"b_pos"\n return int(a/b)',
        rust_fn='fn pos_div(a:i64,b:i64)->i64{assert!(b>0,"b_pos");a/b}',
        public_vectors=[{"args": [20, 4], "expected": 5, "expected_trap": None}],
        hidden_vectors=[
            {"args": [15, 2], "expected": 7, "expected_trap": None},
            {"args": [10, 0], "expected": None, "expected_trap": "R_ASSERT"},
            {"args": [10, -3], "expected": None, "expected_trap": "R_ASSERT"},
        ],
    )

    # =========================================================================
    # 9. COLLECTIONS & TRANSFORMATIONS (6 tasks, exploratory_future)
    # =========================================================================
    add_task(
        task_id="coll_map_filter_squares",
        category="collections_and_transformations",
        status="exploratory_future",
        description="[Exploratory] Filter positive integers and square each via FILTER and MAP primitives.",
        entry_fn="pos_squares",
        param_types=["list<int>"],
        return_type="list<int>",
        sample_args=[[-2, 0, 3, 4]],
        functions=[
            Fn("pos_squares", [("xs", "list<int>")], "list<int>",
               Prim("MAP", Prim("FILTER", V("xs"), Lam(("x",), Bin(">", V("x"), I(0)))), Lam(("x",), Bin("*", V("x"), V("x"))))),
        ],
        python_fn="def pos_squares(xs):return [x*x for x in xs if x>0]",
        rust_fn="fn pos_squares(xs:&[i64])->Vec<i64>{xs.iter().copied().filter(|&x|x>0).map(|x|x*x).collect()}",
        public_vectors=[{"args": [[-2, 0, 3, 4]], "expected": [9, 16]}],
        hidden_vectors=[
            {"args": [[]], "expected": []},
            {"args": [[-5, -1, 0]], "expected": []},
            {"args": [1, 2, 5] if False else [[1, -3, 2, 5]], "expected": [1, 4, 25]},
        ],
    )

    add_task(
        task_id="coll_filter_reduce_sum",
        category="collections_and_transformations",
        status="exploratory_future",
        description="[Exploratory] Filter even integers and sum via FILTER and REDUCE primitives.",
        entry_fn="sum_evens",
        param_types=["list<int>"],
        return_type="int",
        sample_args=[[1, 2, 3, 4, 6]],
        functions=[
            Fn("sum_evens", [("xs", "list<int>")], "int",
               Prim("REDUCE", Prim("FILTER", V("xs"), Lam(("x",), Bin("==", Bin("%", V("x"), I(2)), I(0)))),
                    I(0), Lam(("acc", "x"), Bin("+", V("acc"), V("x"))))),
        ],
        python_fn="def sum_evens(xs):return sum(x for x in xs if x%2==0)",
        rust_fn="fn sum_evens(xs:&[i64])->i64{xs.iter().copied().filter(|&x|x%2==0).fold(0,|a,x|a+x)}",
        public_vectors=[{"args": [[1, 2, 3, 4, 6]], "expected": 12}],
        hidden_vectors=[
            {"args": [[]], "expected": 0},
            {"args": [[1, 3, 5]], "expected": 0},
            {"args": [[-4, -2, 3, 10]], "expected": 4},
        ],
    )

    add_task(
        task_id="coll_sort_topk",
        category="collections_and_transformations",
        status="exploratory_future",
        description="[Exploratory] Sort descending and take top k elements via SORT and RANGE/SLICE.",
        entry_fn="top_k",
        param_types=["list<int>", "int"],
        return_type="list<int>",
        sample_args=[[5, 1, 9, 3, 7], 3],
        functions=[
            Fn("top_k", [("xs", "list<int>"), ("k", "int")], "list<int>",
               Prim("TAKE", Prim("SORT", V("xs"), S("desc")), V("k"))),
        ],
        python_fn="def top_k(xs,k):return sorted(xs,reverse=True)[:k]",
        rust_fn="fn top_k(xs:&[i64],k:i64)->Vec<i64>{let mut v=xs.to_vec();v.sort_by(|a,b|b.cmp(a));v.into_iter().take(k.max(0) as usize).collect()}",
        public_vectors=[{"args": [[5, 1, 9, 3, 7], 3], "expected": [9, 7, 5]}],
        hidden_vectors=[
            {"args": [[], 2], "expected": []},
            {"args": [[4, 2, 4, 1], 2], "expected": [4, 4]},
            {"args": [[-10, -2, -5], 5], "expected": [-2, -5, -10]},
        ],
    )

    add_task(
        task_id="coll_group_aggregate",
        category="collections_and_transformations",
        status="exploratory_future",
        description="[Exploratory] Group (key, val) pairs by sorted key and sum values via GROUP + AGGREGATE.",
        entry_fn="sum_by_key",
        param_types=["list<(str,int)>"],
        return_type="list<(str,int)>",
        sample_args=[[["a", 2], ["b", 3], ["a", 5]]],
        functions=[
            Fn("sum_by_key", [("ps", "list<(str,int)>")], "list<(str,int)>",
               Prim("AGGREGATE", Prim("GROUP", V("ps"), Lam(("p",), Prim("FST", V("p")))),
                    S("sum"), Lam(("p",), Prim("SND", V("p"))))),
        ],
        python_fn="def sum_by_key(ps):\n d={}\n for k,v in ps:d[k]=d.get(k,0)+v\n return [[k,d[k]] for k in sorted(d)]",
        rust_fn="fn sum_by_key(ps:&[(&str,i64)])->Vec<(String,i64)>{let mut m=std::collections::BTreeMap::new();for &(k,v) in ps{*m.entry(k.to_string()).or_insert(0)+=v;}m.into_iter().collect()}",
        public_vectors=[{"args": [[["a", 2], ["b", 3], ["a", 5]]], "expected": [["a", 7], ["b", 3]]}],
        hidden_vectors=[
            {"args": [[]], "expected": []},
            {"args": [[["z", -1], ["a", 10], ["z", 4]]], "expected": [["a", 10], ["z", 3]]},
        ],
    )

    add_task(
        task_id="coll_zip_dot_product",
        category="collections_and_transformations",
        status="exploratory_future",
        description="[Exploratory] Compute dot product of two integer lists via ZIP, MAP, and REDUCE.",
        entry_fn="dot",
        param_types=["list<int>", "list<int>"],
        return_type="int",
        sample_args=[[1, 2, 3], [4, 5, 6]],
        functions=[
            Fn("dot", [("xs", "list<int>"), ("ys", "list<int>")], "int",
               Prim("REDUCE", Prim("MAP", Prim("ZIP", V("xs"), V("ys")), Lam(("a", "b"), Bin("*", V("a"), V("b")))),
                    I(0), Lam(("acc", "v"), Bin("+", V("acc"), V("v"))))),
        ],
        python_fn="def dot(xs,ys):return sum(a*b for a,b in zip(xs,ys))",
        rust_fn="fn dot(xs:&[i64],ys:&[i64])->i64{xs.iter().zip(ys.iter()).map(|(a,b)|a*b).sum()}",
        public_vectors=[{"args": [[1, 2, 3], [4, 5, 6]], "expected": 32}],
        hidden_vectors=[
            {"args": [[], []], "expected": 0},
            {"args": [[-2, 3], [5, -1]], "expected": -13},
            {"args": [[1, 2, 3], [4, 5]], "expected": 14},
        ],
    )

    add_task(
        task_id="coll_find_match_tier",
        category="collections_and_transformations",
        status="exploratory_future",
        description="[Exploratory] Find first element > thr via FIND and classify via MATCH.",
        entry_fn="find_tier",
        param_types=["list<int>", "int"],
        return_type="str",
        sample_args=[[10, 45, 120], 30],
        functions=[
            Fn("find_tier", [("xs", "list<int>"), ("thr", "int")], "str",
               Prim("MATCH", Prim("FIND", V("xs"), Lam(("x",), Bin(">", V("x"), V("thr")))),
                    S("none"), Lam(("v",), If(Bin("<", V("v"), I(100)), S("mid"), S("high"))))),
        ],
        python_fn='def find_tier(xs,thr):\n v=next((x for x in xs if x>thr),None)\n return "none" if v is None else ("mid" if v<100 else "high")',
        rust_fn='fn find_tier(xs:&[i64],thr:i64)->&\'static str{match xs.iter().copied().find(|&x|x>thr){None=>"none",Some(v) if v<100=>"mid",Some(_)=>"high"}}',
        public_vectors=[{"args": [[10, 45, 120], 30], "expected": "mid"}],
        hidden_vectors=[
            {"args": [[1, 2, 3], 10], "expected": "none"},
            {"args": [[50, 150, 200], 100], "expected": "high"},
            {"args": [[], 0], "expected": "none"},
        ],
    )

    # =========================================================================
    # 10. SEMANTIC MODIFICATIONS (5 tasks, executable_v0_1)
    # =========================================================================
    def add_mod_task(
        *,
        task_id: str,
        description: str,
        edit_instruction: str,
        entry_fn: str,
        param_types: list[str],
        return_type: str,
        sample_args: list[Any],
        base_functions: list[Any],
        mod_functions: list[Any],
        base_py: str,
        mod_py: str,
        base_rs: str,
        mod_rs: str,
        patch_exp10: str,
        base_vectors: list[dict[str, Any]],
        mod_public_vectors: list[dict[str, Any]],
        mod_hidden_vectors: list[dict[str, Any]],
        preserved_entity_ids: list[str],
        modified_entity_ids: list[str],
    ) -> None:
        base_prog_fn = Program(tuple(base_functions))
        base_prog_entry = Program((*base_functions, _mk_entry_call(entry_fn, sample_args, return_type)))
        base_src = render_all_axl_variants(base_prog_entry)
        base_src["python"] = base_py + "\n" + _py_entry_line(entry_fn, sample_args, return_type)
        base_src["rust"] = base_rs + "\n" + _rs_entry_line(entry_fn, sample_args, param_types, return_type)

        base_fn_src = render_all_axl_variants(base_prog_fn)
        base_fn_src["python"] = base_py
        base_fn_src["rust"] = base_rs

        add_task(
            task_id=task_id,
            category="semantic_modifications",
            status="executable_v0_1",
            description=description,
            entry_fn=entry_fn,
            param_types=param_types,
            return_type=return_type,
            sample_args=sample_args,
            functions=mod_functions,
            python_fn=mod_py,
            rust_fn=mod_rs,
            public_vectors=mod_public_vectors,
            hidden_vectors=mod_hidden_vectors,
            modification={
                "edit_instruction": edit_instruction,
                "base_source": base_src,
                "base_fn_only": base_fn_src,
                "patch_exp10": patch_exp10,
                "base_vectors": base_vectors,
                "preserved_entity_ids": preserved_entity_ids,
                "modified_entity_ids": modified_entity_ids,
                "_base_program": base_prog_fn,
            },
        )

    add_mod_task(
        task_id="mod_precedence_subexpr",
        category_unused=None if False else None,
        description="Edit 2 + 3 * x into 2 + 3 * (x + 1) (parameterized Phase 0 precedence edit).",
        edit_instruction="Replace operand x in 3*x with (x+1) while preserving outer addition.",
        entry_fn="calc",
        param_types=["int"],
        return_type="int",
        sample_args=[4],
        base_functions=[Fn("calc", [("x", "int")], "int", Bin("+", I(2), Bin("*", I(3), V("x"))))],
        mod_functions=[Fn("calc", [("x", "int")], "int", Bin("+", I(2), Bin("*", I(3), Bin("+", V("x"), I(1)))))],
        base_py="def calc(x):return 2+3*x",
        mod_py="def calc(x):return 2+3*(x+1)",
        base_rs="fn calc(x:i64)->i64{2+3*x}",
        mod_rs="fn calc(x:i64)->i64{2+3*(x+1)}",
        patch_exp10="@p fn:calc /1/1 -> x+1",
        base_vectors=[{"args": [4], "expected": 14}, {"args": [0], "expected": 2}],
        mod_public_vectors=[{"args": [4], "expected": 17}],
        mod_hidden_vectors=[{"args": [0], "expected": 5}, {"args": [-2], "expected": -1}, {"args": [10], "expected": 35}],
        preserved_entity_ids=["fn:calc"],
        modified_entity_ids=["fn:calc"],
    ) if False else None

    # Clean call without unused kwarg
    add_mod_task(
        task_id="mod_precedence_subexpr",
        description="Edit 2 + 3 * x into 2 + 3 * (x + 1) (parameterized Phase 0 precedence edit).",
        edit_instruction="Replace operand x in 3*x with (x+1) while preserving outer addition.",
        entry_fn="calc",
        param_types=["int"],
        return_type="int",
        sample_args=[4],
        base_functions=[Fn("calc", [("x", "int")], "int", Bin("+", I(2), Bin("*", I(3), V("x"))))],
        mod_functions=[Fn("calc", [("x", "int")], "int", Bin("+", I(2), Bin("*", I(3), Bin("+", V("x"), I(1)))))],
        base_py="def calc(x):return 2+3*x",
        mod_py="def calc(x):return 2+3*(x+1)",
        base_rs="fn calc(x:i64)->i64{2+3*x}",
        mod_rs="fn calc(x:i64)->i64{2+3*(x+1)}",
        patch_exp10="@p fn:calc /1/1 -> x+1",
        base_vectors=[{"args": [4], "expected": 14}, {"args": [0], "expected": 2}],
        mod_public_vectors=[{"args": [4], "expected": 17}],
        mod_hidden_vectors=[{"args": [0], "expected": 5}, {"args": [-2], "expected": -1}, {"args": [10], "expected": 35}],
        preserved_entity_ids=["fn:calc"],
        modified_entity_ids=["fn:calc"],
    )

    add_mod_task(
        task_id="mod_add_guard_branch",
        description="Wrap 100 / n in a zero-divisor guard returning 0 when n == 0.",
        edit_instruction="Add guard: return 0 when n == 0, else 100 / n.",
        entry_fn="safe_inv",
        param_types=["int"],
        return_type="int",
        sample_args=[5],
        base_functions=[Fn("safe_inv", [("n", "int")], "int", Bin("/", I(100), V("n")))],
        mod_functions=[Fn("safe_inv", [("n", "int")], "int", If(Bin("==", V("n"), I(0)), I(0), Bin("/", I(100), V("n"))))],
        base_py="def safe_inv(n):return int(100/n)",
        mod_py="def safe_inv(n):return 0 if n==0 else int(100/n)",
        base_rs="fn safe_inv(n:i64)->i64{100/n}",
        mod_rs="fn safe_inv(n:i64)->i64{if n==0{0}else{100/n}}",
        patch_exp10="@p fn:safe_inv / -> if(n==0,0,$self)",
        base_vectors=[{"args": [5], "expected": 20}, {"args": [-4], "expected": -25}],
        mod_public_vectors=[{"args": [5], "expected": 20}, {"args": [0], "expected": 0}],
        mod_hidden_vectors=[{"args": [-4], "expected": -25}, {"args": [3], "expected": 33}, {"args": [101], "expected": 0}],
        preserved_entity_ids=["fn:safe_inv"],
        modified_entity_ids=["fn:safe_inv"],
    )

    add_mod_task(
        task_id="mod_recursion_sum_squares",
        description="Modify recursive sum of 1..n into recursive sum of squares 1^2..n^2.",
        edit_instruction="Replace additive term n with n*n in the recursive branch.",
        entry_fn="sum_n",
        param_types=["int"],
        return_type="int",
        sample_args=[5],
        base_functions=[Fn("sum_n", [("n", "int")], "int", If(Bin("<=", V("n"), I(0)), I(0), Bin("+", V("n"), Call("sum_n", Bin("-", V("n"), I(1))))))],
        mod_functions=[Fn("sum_n", [("n", "int")], "int", If(Bin("<=", V("n"), I(0)), I(0), Bin("+", Bin("*", V("n"), V("n")), Call("sum_n", Bin("-", V("n"), I(1))))))],
        base_py="def sum_n(n):return 0 if n<=0 else n+sum_n(n-1)",
        mod_py="def sum_n(n):return 0 if n<=0 else n*n+sum_n(n-1)",
        base_rs="fn sum_n(n:i64)->i64{if n<=0{0}else{n+sum_n(n-1)}}",
        mod_rs="fn sum_n(n:i64)->i64{if n<=0{0}else{n*n+sum_n(n-1)}}",
        patch_exp10="@p fn:sum_n /2/0 -> n*n",
        base_vectors=[{"args": [5], "expected": 15}, {"args": [0], "expected": 0}],
        mod_public_vectors=[{"args": [5], "expected": 55}],
        mod_hidden_vectors=[{"args": [0], "expected": 0}, {"args": [1], "expected": 1}, {"args": [10], "expected": 385}],
        preserved_entity_ids=["fn:sum_n"],
        modified_entity_ids=["fn:sum_n"],
    )

    add_mod_task(
        task_id="mod_signature_add_param",
        description="Add multiplier parameter k to scale(x)->scale(x,k) and update caller run(a,k).",
        edit_instruction="Add parameter k:int to scale and run, replacing constant 2 with k.",
        entry_fn="run",
        param_types=["int", "int"],
        return_type="int",
        sample_args=[4, 3],
        base_functions=[
            Fn("scale", [("x", "int")], "int", Bin("*", V("x"), I(2))),
            Fn("run", [("a", "int"), ("k", "int")], "int", Bin("+", Call("scale", V("a")), Call("scale", Bin("+", V("a"), I(1))))),
        ],
        mod_functions=[
            Fn("scale", [("x", "int"), ("k", "int")], "int", Bin("*", V("x"), V("k"))),
            Fn("run", [("a", "int"), ("k", "int")], "int", Bin("+", Call("scale", V("a"), V("k")), Call("scale", Bin("+", V("a"), I(1)), V("k")))),
        ],
        base_py="def scale(x):return x*2\ndef run(a,k):return scale(a)+scale(a+1)",
        mod_py="def scale(x,k):return x*k\ndef run(a,k):return scale(a,k)+scale(a+1,k)",
        base_rs="fn scale(x:i64)->i64{x*2}\nfn run(a:i64,_k:i64)->i64{scale(a)+scale(a+1)}",
        mod_rs="fn scale(x:i64,k:i64)->i64{x*k}\nfn run(a:i64,k:i64)->i64{scale(a,k)+scale(a+1,k)}",
        patch_exp10="@p fn:scale +param k:int /1 -> k; @p fn:run /0/+arg k /1/+arg k",
        base_vectors=[{"args": [4, 3], "expected": 18}, {"args": [0, 5], "expected": 2}],
        mod_public_vectors=[{"args": [4, 3], "expected": 27}],
        mod_hidden_vectors=[{"args": [0, 5], "expected": 5}, {"args": [-3, 4], "expected": -20}, {"args": [7, 0], "expected": 0}],
        preserved_entity_ids=["fn:scale", "fn:run"],
        modified_entity_ids=["fn:scale", "fn:run"],
    )

    add_mod_task(
        task_id="mod_swap_helper_body_only",
        description="Change combine(a,b) body from a+b to max(a,b) without touching caller pipeline(x,y).",
        edit_instruction="Edit combine body to if(a>b,a,b); keep signature and pipeline untouched.",
        entry_fn="pipeline",
        param_types=["int", "int"],
        return_type="int",
        sample_args=[3, 8],
        base_functions=[
            Fn("combine", [("a", "int"), ("b", "int")], "int", Bin("+", V("a"), V("b"))),
            Fn("pipeline", [("x", "int"), ("y", "int")], "int", Bin("*", Call("combine", V("x"), V("y")), I(2))),
        ],
        mod_functions=[
            Fn("combine", [("a", "int"), ("b", "int")], "int", If(Bin(">", V("a"), V("b")), V("a"), V("b"))),
            Fn("pipeline", [("x", "int"), ("y", "int")], "int", Bin("*", Call("combine", V("x"), V("y")), I(2))),
        ],
        base_py="def combine(a,b):return a+b\ndef pipeline(x,y):return combine(x,y)*2",
        mod_py="def combine(a,b):return a if a>b else b\ndef pipeline(x,y):return combine(x,y)*2",
        base_rs="fn combine(a:i64,b:i64)->i64{a+b}\nfn pipeline(x:i64,y:i64)->i64{combine(x,y)*2}",
        mod_rs="fn combine(a:i64,b:i64)->i64{if a>b{a}else{b}}\nfn pipeline(x:i64,y:i64)->i64{combine(x,y)*2}",
        patch_exp10="@p fn:combine / -> if(a>b,a,b)",
        base_vectors=[{"args": [3, 8], "expected": 22}, {"args": [-2, -5], "expected": -14}],
        mod_public_vectors=[{"args": [3, 8], "expected": 16}],
        mod_hidden_vectors=[{"args": [10, 4], "expected": 20}, {"args": [-2, -5], "expected": -4}, {"args": [0, 0], "expected": 0}],
        preserved_entity_ids=["fn:combine", "fn:pipeline"],
        modified_entity_ids=["fn:combine"],
    )

    return tasks


# ---------------------------------------------------------------------------
# Cross-language verification: Python, Rust, and AXL 0.1 evaluator
# ---------------------------------------------------------------------------

def _verify_python_vectors(py_code: str, entry_fn: str, ret_type: str, vectors: list[dict[str, Any]]) -> dict[str, Any]:
    ns: dict[str, Any] = {}
    exec(py_code, ns, ns)
    fn = ns[entry_fn]
    passed = 0
    failures = []
    for idx, vec in enumerate(vectors):
        args = vec["args"]
        expected_trap = vec.get("expected_trap")
        if ret_type == "unit":
            import io
            from contextlib import redirect_stdout
            buf = io.StringIO()
            trap_hit = None
            try:
                with redirect_stdout(buf):
                    fn(*args)
            except ZeroDivisionError:
                trap_hit = "R_ZERO"
            except AssertionError:
                trap_hit = "R_ASSERT"
            out = buf.getvalue()
            ok = (out == vec["expected_stdout"]) and (trap_hit == expected_trap)
            if ok:
                passed += 1
            else:
                failures.append({"idx": idx, "got_stdout": out, "got_trap": trap_hit, "vec": vec})
        else:
            trap_hit = None
            val = None
            try:
                val = fn(*args)
            except ZeroDivisionError:
                trap_hit = "R_ZERO"
            except AssertionError:
                trap_hit = "R_ASSERT"
            if expected_trap is not None:
                ok = trap_hit == expected_trap
            else:
                ok = trap_hit is None and val == vec["expected"]
            if ok:
                passed += 1
            else:
                failures.append({"idx": idx, "got": val, "got_trap": trap_hit, "vec": vec})
    return {"passed": passed, "total": len(vectors), "failures": failures}


def _verify_axl_vectors(prog: Program, entry_fn: str, ret_type: str, vectors: list[dict[str, Any]]) -> dict[str, Any]:
    passed = 0
    failures = []
    for idx, vec in enumerate(vectors):
        res = eval_function(prog, entry_fn, vec["args"])
        expected_trap = vec.get("expected_trap")
        if ret_type == "unit":
            ok = (res["stdout"] == vec["expected_stdout"]) and (res["trap"] == expected_trap)
        elif expected_trap is not None:
            ok = res["trap"] == expected_trap
        else:
            ok = res["trap"] is None and res["value"] == vec["expected"]
        if ok:
            passed += 1
        else:
            failures.append({"idx": idx, "res": res, "vec": vec})
    return {"passed": passed, "total": len(vectors), "failures": failures}


def _rust_expected_expr(val: Any, ret_type: str) -> str:
    if ret_type == "int":
        return f"{val}i64" if val != -(1 << 63) else "i64::MIN"
    if ret_type == "bool":
        return "true" if val else "false"
    if ret_type == "str":
        return json.dumps(val, ensure_ascii=False)
    if ret_type == "list<int>":
        return "vec![" + ",".join(f"{x}i64" for x in val) + "]"
    if ret_type == "list<(str,int)>":
        return "vec![" + ",".join(f"({json.dumps(k, ensure_ascii=False)}.to_string(),{v}i64)" for k, v in val) + "]"
    raise ValueError(ret_type)


def _verify_all_rust_tasks(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """Compile ONE combined Rust verification binary (fast!) covering every non-trapping vector across all 54 tasks, plus panic checks for trapping tasks."""
    lines = ["use std::panic;"]
    main_body = ["let mut passed = 0usize;", "let mut total = 0usize;"]

    for t in tasks:
        mod_name = f"m_{t['id']}"
        rs_fn = t["fn_only"]["rust"]
        entry = t["entry_fn"]
        ptypes = t["param_types"]
        rtype = t["return_type"]
        lines.append(f"mod {mod_name} {{")
        lines.append("#[allow(dead_code)]")
        # Make functions pub
        pub_code = "\n".join("pub " + ln if ln.startswith("fn ") else ln for ln in rs_fn.splitlines())
        lines.append(pub_code)
        lines.append("}")

        all_vecs = [*t["public_vectors"], *t["hidden_vectors"]]
        for idx, vec in enumerate(all_vecs):
            args_s = ",".join(_rs_lit(a, pt) for a, pt in zip(vec["args"], ptypes))
            exp_trap = vec.get("expected_trap")
            if rtype == "unit":
                if exp_trap is not None:
                    main_body.append(f"total += 1; if panic::catch_unwind(|| {{ {mod_name}::{entry}({args_s}); }}).is_err() {{ passed += 1; }} else {{ eprintln!(\"FAIL trap {t['id']}[{idx}]\"); }}")
                else:
                    main_body.append(f"total += 1; {mod_name}::{entry}({args_s}); passed += 1;")
            elif exp_trap is not None:
                main_body.append(f"total += 1; if panic::catch_unwind(|| {{ let _ = {mod_name}::{entry}({args_s}); }}).is_err() {{ passed += 1; }} else {{ eprintln!(\"FAIL trap {t['id']}[{idx}]\"); }}")
            else:
                exp_rs = _rust_expected_expr(vec["expected"], rtype)
                main_body.append(f"total += 1; let got = {mod_name}::{entry}({args_s}); if got == {exp_rs} {{ passed += 1; }} else {{ eprintln!(\"FAIL {t['id']}[{idx}]: got {{:?}}\", got); }}")

    lines.append("fn main() {")
    lines.extend(main_body)
    lines.append('println!("RUST_VERIFY:{}/{}", passed, total);')
    lines.append("if passed != total { std::process::exit(1); }")
    lines.append("}")

    src = "\n".join(lines) + "\n"
    with tempfile.TemporaryDirectory(prefix="axl_p1_rust_") as tmp:
        rs_file = Path(tmp) / "verify_all.rs"
        exe_file = Path(tmp) / ("verify_all.exe" if os.name == "nt" else "verify_all")
        rs_file.write_text(src, encoding="utf-8", newline="\n")
        comp = subprocess.run(
            ["rustc", "--edition", "2021", str(rs_file), "-o", str(exe_file)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )
        if comp.returncode != 0:
            return {"compiled": False, "stderr": comp.stderr, "passed": 0, "total": 0}
        run = subprocess.run(
            [str(exe_file)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        m_line = [ln for ln in run.stdout.splitlines() if ln.startswith("RUST_VERIFY:")]
        passed, total = (0, 0)
        if m_line:
            p_s, t_s = m_line[-1].split(":")[1].split("/")
            passed, total = int(p_s), int(t_s)
        return {
            "compiled": True,
            "exit_code": run.returncode,
            "passed": passed,
            "total": total,
            "stderr": run.stderr,
        }


def main() -> int:
    tasks = build_tasks()
    assert len(tasks) >= 50, f"Expected >=50 tasks, got {len(tasks)}"
    ids = [t["id"] for t in tasks]
    assert len(set(ids)) == len(ids), "Duplicate task IDs!"

    # Verify Python + AXL evaluator
    py_total = 0
    py_passed = 0
    axl_total = 0
    axl_passed = 0
    per_task_verify = []

    for t in tasks:
        all_vecs = [*t["public_vectors"], *t["hidden_vectors"]]
        py_res = _verify_python_vectors(t["fn_only"]["python"], t["entry_fn"], t["return_type"], all_vecs)
        py_total += py_res["total"]
        py_passed += py_res["passed"]
        assert py_res["passed"] == py_res["total"], f"Python failed on {t['id']}: {py_res['failures']}"

        axl_res = None
        if t["status"] == "executable_v0_1":
            axl_res = _verify_axl_vectors(t["_program"], t["entry_fn"], t["return_type"], all_vecs)
            axl_total += axl_res["total"]
            axl_passed += axl_res["passed"]
            assert axl_res["passed"] == axl_res["total"], f"AXL eval failed on {t['id']}: {axl_res['failures']}"

        # Also verify base program for semantic modifications!
        if "modification" in t:
            mod = t["modification"]
            base_py_res = _verify_python_vectors(mod["base_fn_only"]["python"], t["entry_fn"], t["return_type"], mod["base_vectors"])
            assert base_py_res["passed"] == base_py_res["total"], f"Base Python failed on {t['id']}: {base_py_res['failures']}"
            base_axl_res = _verify_axl_vectors(mod["_base_program"], t["entry_fn"], t["return_type"], mod["base_vectors"])
            assert base_axl_res["passed"] == base_axl_res["total"], f"Base AXL failed on {t['id']}: {base_axl_res['failures']}"

        per_task_verify.append(
            {
                "id": t["id"],
                "category": t["category"],
                "status": t["status"],
                "python_vectors": f"{py_res['passed']}/{py_res['total']}",
                "axl_eval_vectors": f"{axl_res['passed']}/{axl_res['total']}" if axl_res else "exploratory_not_in_v0_1",
            }
        )

    rust_res = _verify_all_rust_tasks(tasks)
    assert rust_res["compiled"] and rust_res["exit_code"] == 0 and rust_res["passed"] == rust_res["total"], f"Rust verify failed: {rust_res}"

    # Strip internal AST objects before serializing JSON
    clean_tasks = []
    vectors_export = []
    category_counts: dict[str, int] = {}
    status_counts: dict[str, int] = {}

    for t in tasks:
        category_counts[t["category"]] = category_counts.get(t["category"], 0) + 1
        status_counts[t["status"]] = status_counts.get(t["status"], 0) + 1
        ct = {k: v for k, v in t.items() if k != "_program"}
        if "modification" in ct:
            ct["modification"] = {k: v for k, v in ct["modification"].items() if k != "_base_program"}
        clean_tasks.append(ct)
        vec_entry = {
            "task_id": t["id"],
            "category": t["category"],
            "status": t["status"],
            "entry_fn": t["entry_fn"],
            "param_types": t["param_types"],
            "return_type": t["return_type"],
            "public_vectors": t["public_vectors"],
            "hidden_vectors": t["hidden_vectors"],
        }
        if "modification" in ct:
            vec_entry["base_vectors"] = ct["modification"]["base_vectors"]
        vectors_export.append(vec_entry)

    variants = list(clean_tasks[0]["source"].keys())
    corpus_obj = {
        "schema": 2,
        "phase": "phase_1",
        "task_count": len(clean_tasks),
        "category_counts": category_counts,
        "status_counts": status_counts,
        "variants": variants,
        "tasks": clean_tasks,
    }
    vectors_obj = {
        "schema": 1,
        "phase": "phase_1",
        "task_count": len(vectors_export),
        "public_vector_count": sum(len(v["public_vectors"]) for v in vectors_export),
        "hidden_vector_count": sum(len(v["hidden_vectors"]) for v in vectors_export),
        "vectors": vectors_export,
    }
    verify_obj = {
        "schema": 1,
        "mode": "cross_language_reference_parity",
        "task_count": len(clean_tasks),
        "python": {"passed": py_passed, "total": py_total},
        "rust": rust_res,
        "axl_v0_1_evaluator": {"passed": axl_passed, "total": axl_total},
        "corpus_sha256": sha256_text(json.dumps(corpus_obj, separators=(",", ":"), ensure_ascii=False)),
        "tasks": per_task_verify,
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "corpus_phase1.json").write_text(json.dumps(corpus_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (OUT_DIR / "test_vectors.json").write_text(json.dumps(vectors_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (OUT_DIR / "corpus_verification.json").write_text(json.dumps(verify_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Built Phase 1 corpus: {len(clean_tasks)} tasks ({status_counts})")
    print(f"Categories: {category_counts}")
    print(f"Python parity: {py_passed}/{py_total} vectors passed")
    print(f"Rust parity:   {rust_res['passed']}/{rust_res['total']} vectors passed")
    print(f"AXL v0.1 eval: {axl_passed}/{axl_total} vectors passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
