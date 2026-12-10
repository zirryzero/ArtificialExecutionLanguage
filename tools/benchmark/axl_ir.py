"""
AXL Phase 1 Research AST, Reference Evaluator, and Multi-Representation Renderers.

This module is strictly a research & benchmarking tool in `tools/benchmark/` and does NOT
modify the production Rust compiler in `src/`.

Capabilities:
1. Typed semantic AST representing AXL 0.1 programs + exploratory Phase 1 primitives.
2. Deterministic AXL 0.1 reference evaluator implementing docs/spec.md rules:
   - 64-bit signed checked arithmetic (R_OVERFLOW on overflow or i64::MIN / -1)
   - Truncation-toward-zero division and remainder (R_ZERO on div/rem by 0)
   - Short-circuit `&&` and `||`, lazy `If`
   - Fuel (100_000), call depth (256), and output byte (1 MiB) quotas
3. Deterministic renderers from a single canonical AST into:
   - 5 Phase 0 candidate representations: infija, arbol, prefija, posfija, filas
   - 9 Phase 1 experimental full-program representations: exp01..exp09
   - Plus exp10_incremental_patch for semantic modification tasks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any, Union

I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1


# ---------------------------------------------------------------------------
# Semantic AST nodes
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class IntLit:
    value: int


@dataclass(frozen=True)
class BoolLit:
    value: bool


@dataclass(frozen=True)
class StrLit:
    value: str


@dataclass(frozen=True)
class UnitLit:
    pass


@dataclass(frozen=True)
class Var:
    name: str


@dataclass(frozen=True)
class Unary:
    op: str  # "neg", "not", "print"
    arg: Expr


@dataclass(frozen=True)
class Binary:
    op: str  # "+", "-", "*", "/", "%", "==", "!=", "<", "<=", ">", ">=", "&&", "||"
    left: Expr
    right: Expr


@dataclass(frozen=True)
class IfExpr:
    cond: Expr
    then_branch: Expr
    else_branch: Expr


@dataclass(frozen=True)
class SeqExpr:
    first: Expr
    second: Expr


@dataclass(frozen=True)
class LetExpr:
    name: str
    init: Expr
    body: Expr


@dataclass(frozen=True)
class CallExpr:
    callee: str
    args: tuple[Expr, ...]


# Exploratory future nodes (not part of AXL 0.1 semantic core)
@dataclass(frozen=True)
class ListLit:
    items: tuple[Expr, ...]


@dataclass(frozen=True)
class LambdaExpr:
    params: tuple[str, ...]
    body: Expr


@dataclass(frozen=True)
class PrimExpr:
    """High-level exploratory primitive: MAP, FILTER, REDUCE, SORT, GROUP, FIND, MATCH, RANGE, ZIP, AGGREGATE, ASSERT, etc."""
    name: str
    args: tuple[Expr, ...]


Expr = Union[
    IntLit,
    BoolLit,
    StrLit,
    UnitLit,
    Var,
    Unary,
    Binary,
    IfExpr,
    SeqExpr,
    LetExpr,
    CallExpr,
    ListLit,
    LambdaExpr,
    PrimExpr,
]


@dataclass(frozen=True)
class Param:
    name: str
    typ: str


@dataclass(frozen=True)
class FuncDef:
    name: str
    params: tuple[Param, ...]
    ret_type: str
    body: Expr


@dataclass(frozen=True)
class Program:
    functions: tuple[FuncDef, ...]


# ---------------------------------------------------------------------------
# Helper constructors for concise task authoring
# ---------------------------------------------------------------------------

def I(v: int) -> IntLit:
    return IntLit(v)


def B(v: bool) -> BoolLit:
    return BoolLit(v)


def S(v: str) -> StrLit:
    return StrLit(v)


def U() -> UnitLit:
    return UnitLit()


def V(name: str) -> Var:
    return Var(name)


def Un(op: str, arg: Expr) -> Unary:
    return Unary(op, arg)


def Bin(op: str, left: Expr, right: Expr) -> Binary:
    return Binary(op, left, right)


def If(c: Expr, t: Expr, e: Expr) -> IfExpr:
    return IfExpr(c, t, e)


def Seq(a: Expr, b: Expr) -> SeqExpr:
    return SeqExpr(a, b)


def Let(name: str, init: Expr, body: Expr) -> LetExpr:
    return LetExpr(name, init, body)


def Call(callee: str, *args: Expr) -> CallExpr:
    return CallExpr(callee, args)


def Lst(*items: Expr) -> ListLit:
    return ListLit(items)


def Lam(params: tuple[str, ...], body: Expr) -> LambdaExpr:
    return LambdaExpr(params, body)


def Prim(name: str, *args: Expr) -> PrimExpr:
    return PrimExpr(name, args)


def Fn(name: str, params: list[tuple[str, str]], ret_type: str, body: Expr) -> FuncDef:
    return FuncDef(name, tuple(Param(n, t) for n, t in params), ret_type, body)


# ---------------------------------------------------------------------------
# AXL 0.1 Deterministic Reference Evaluator (for independent verification)
# ---------------------------------------------------------------------------

class AxlTrap(Exception):
    def __init__(self, code: str, stdout: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.stdout = stdout


def _check_i64(val: int, out_buf: list[str]) -> int:
    if val < I64_MIN or val > I64_MAX:
        raise AxlTrap("R_OVERFLOW", "".join(out_buf))
    return val


def _trunc_div(a: int, b: int, out_buf: list[str]) -> int:
    if b == 0:
        raise AxlTrap("R_ZERO", "".join(out_buf))
    if a == I64_MIN and b == -1:
        raise AxlTrap("R_OVERFLOW", "".join(out_buf))
    sign = -1 if (a < 0) ^ (b < 0) else 1
    return sign * (abs(a) // abs(b))


def _trunc_rem(a: int, b: int, out_buf: list[str]) -> int:
    if b == 0:
        raise AxlTrap("R_ZERO", "".join(out_buf))
    if a == I64_MIN and b == -1:
        return 0
    q = _trunc_div(a, b, out_buf)
    return a - q * b


def eval_function(
    program: Program,
    entry_fn: str,
    arg_values: list[Any],
    fuel_limit: int = 100_000,
    depth_limit: int = 256,
    output_limit: int = 1024 * 1024,
) -> dict[str, Any]:
    """Evaluate an AXL 0.1 function under docs/spec.md reference quotas."""
    fn_map = {fn.name: fn for fn in program.functions}
    fuel = [fuel_limit]
    out_buf: list[str] = []
    out_bytes = [0]

    def consume_fuel() -> None:
        if fuel[0] <= 0:
            raise AxlTrap("R_FUEL", "".join(out_buf))
        fuel[0] -= 1

    def eval_expr(expr: Expr, env: dict[str, Any], depth: int) -> Any:
        consume_fuel()
        if isinstance(expr, IntLit):
            return _check_i64(expr.value, out_buf)
        if isinstance(expr, BoolLit):
            return expr.value
        if isinstance(expr, StrLit):
            return expr.value
        if isinstance(expr, UnitLit):
            return None
        if isinstance(expr, Var):
            return env[expr.name]
        if isinstance(expr, Unary):
            v = eval_expr(expr.arg, env, depth)
            if expr.op == "neg":
                return _check_i64(-v, out_buf)
            if expr.op == "not":
                return not v
            if expr.op == "print":
                if isinstance(v, bool):
                    line = ("true" if v else "false") + "\n"
                elif isinstance(v, int):
                    line = f"{v}\n"
                else:
                    line = f"{v}\n"
                b_len = len(line.encode("utf-8"))
                if out_bytes[0] + b_len > output_limit:
                    raise AxlTrap("R_OUTPUT", "".join(out_buf))
                out_bytes[0] += b_len
                out_buf.append(line)
                return None
            raise ValueError(f"Unknown unary op: {expr.op}")
        if isinstance(expr, Binary):
            if expr.op == "&&":
                lv = eval_expr(expr.left, env, depth)
                return False if not lv else bool(eval_expr(expr.right, env, depth))
            if expr.op == "||":
                lv = eval_expr(expr.left, env, depth)
                return True if lv else bool(eval_expr(expr.right, env, depth))
            lv = eval_expr(expr.left, env, depth)
            rv = eval_expr(expr.right, env, depth)
            if expr.op == "+":
                return _check_i64(lv + rv, out_buf)
            if expr.op == "-":
                return _check_i64(lv - rv, out_buf)
            if expr.op == "*":
                return _check_i64(lv * rv, out_buf)
            if expr.op == "/":
                return _trunc_div(lv, rv, out_buf)
            if expr.op == "%":
                return _trunc_rem(lv, rv, out_buf)
            if expr.op == "==":
                return lv == rv
            if expr.op == "!=":
                return lv != rv
            if expr.op == "<":
                return lv < rv
            if expr.op == "<=":
                return lv <= rv
            if expr.op == ">":
                return lv > rv
            if expr.op == ">=":
                return lv >= rv
            raise ValueError(f"Unknown binary op: {expr.op}")
        if isinstance(expr, IfExpr):
            c = eval_expr(expr.cond, env, depth)
            return eval_expr(expr.then_branch if c else expr.else_branch, env, depth)
        if isinstance(expr, SeqExpr):
            eval_expr(expr.first, env, depth)
            return eval_expr(expr.second, env, depth)
        if isinstance(expr, LetExpr):
            val = eval_expr(expr.init, env, depth)
            new_env = dict(env)
            new_env[expr.name] = val
            return eval_expr(expr.body, new_env, depth)
        if isinstance(expr, CallExpr):
            vals = [eval_expr(a, env, depth) for a in expr.args]
            if depth + 1 > depth_limit:
                raise AxlTrap("R_DEPTH", "".join(out_buf))
            callee_fn = fn_map[expr.callee]
            call_env = {p.name: v for p, v in zip(callee_fn.params, vals)}
            return eval_expr(callee_fn.body, call_env, depth + 1)
        raise ValueError(f"Unsupported exploratory node in AXL 0.1 evaluator: {type(expr).__name__}")

    target = fn_map[entry_fn]
    init_env = {p.name: v for p, v in zip(target.params, arg_values)}
    try:
        result = eval_expr(target.body, init_env, depth=1)
        return {
            "status": "ok",
            "value": result,
            "stdout": "".join(out_buf),
            "trap": None,
            "fuel_used": fuel_limit - fuel[0],
        }
    except AxlTrap as trap:
        return {
            "status": "trap",
            "value": None,
            "stdout": trap.stdout,
            "trap": trap.code,
            "fuel_used": fuel_limit - fuel[0],
        }


# ---------------------------------------------------------------------------
# Canonical string encoding for literals
# ---------------------------------------------------------------------------

def _fmt_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Phase 0 Renderers: infija, arbol, prefija, posfija, filas
# ---------------------------------------------------------------------------

PRECEDENCE = {
    "||": 1,
    "&&": 2,
    "==": 3,
    "!=": 3,
    "<": 4,
    "<=": 4,
    ">": 4,
    ">=": 4,
    "+": 5,
    "-": 5,
    "*": 6,
    "/": 6,
    "%": 6,
}


def _render_infix_expr(
    expr: Expr,
    parent_prec: int = 0,
    is_right: bool = False,
    var_map: dict[str, str] | None = None,
    fn_map: dict[str, str] | None = None,
    anon_locals: bool = False,
    local_stack: list[str] | None = None,
    use_ternary: bool = False,
    word_bool_ops: bool = False,
) -> str:
    var_map = var_map or {}
    fn_map = fn_map or {}
    local_stack = local_stack or []

    def sub(e: Expr, p: int = 0, r: bool = False, ls: list[str] | None = None) -> str:
        return _render_infix_expr(
            e,
            parent_prec=p,
            is_right=r,
            var_map=var_map,
            fn_map=fn_map,
            anon_locals=anon_locals,
            local_stack=local_stack if ls is None else ls,
            use_ternary=use_ternary,
            word_bool_ops=word_bool_ops,
        )

    if isinstance(expr, IntLit):
        return str(expr.value)
    if isinstance(expr, BoolLit):
        return "true" if expr.value else "false"
    if isinstance(expr, StrLit):
        return _fmt_str(expr.value)
    if isinstance(expr, UnitLit):
        return "unit"
    if isinstance(expr, Var):
        if anon_locals and expr.name in local_stack:
            idx = len(local_stack) - 1 - local_stack.index(expr.name)
            return f"_{idx}"
        return var_map.get(expr.name, expr.name)
    if isinstance(expr, Unary):
        if expr.op == "print":
            return f"print({sub(expr.arg)})"
        if expr.op == "neg":
            inner = sub(expr.arg, 7, False)
            return f"-{inner}"
        if expr.op == "not":
            sym = "not " if word_bool_ops else "!"
            inner = sub(expr.arg, 7, False)
            return f"{sym}{inner}"
        raise ValueError(expr.op)
    if isinstance(expr, Binary):
        prec = PRECEDENCE[expr.op]
        op_str = expr.op
        if word_bool_ops:
            if expr.op == "&&":
                op_str = " and "
            elif expr.op == "||":
                op_str = " or "
        lhs = sub(expr.left, prec, False)
        rhs = sub(expr.right, prec, True)
        rendered = f"{lhs}{op_str}{rhs}"
        needs_paren = prec < parent_prec or (is_right and prec == parent_prec and expr.op in {"-", "/", "%"})
        return f"({rendered})" if needs_paren else rendered
    if isinstance(expr, IfExpr):
        if use_ternary:
            c = sub(expr.cond, 1, False)
            t = sub(expr.then_branch, 0, False)
            e = sub(expr.else_branch, 0, False)
            rendered = f"{c}?{t}:{e}"
            return f"({rendered})" if parent_prec > 0 else rendered
        return f"if({sub(expr.cond)},{sub(expr.then_branch)},{sub(expr.else_branch)})"
    if isinstance(expr, SeqExpr):
        if use_ternary:
            rendered = f"{sub(expr.first)};{sub(expr.second)}"
            return f"({rendered})" if parent_prec > 0 else rendered
        return f"seq({sub(expr.first)},{sub(expr.second)})"
    if isinstance(expr, LetExpr):
        init_s = sub(expr.init)
        if anon_locals:
            new_stack = [*local_stack, expr.name]
            body_s = sub(expr.body, 0, False, new_stack)
            return f"let({init_s},{body_s})"
        body_s = sub(expr.body)
        if use_ternary:
            return f"{expr.name}={init_s};{body_s}"
        return f"let({expr.name},{init_s},{body_s})"
    if isinstance(expr, CallExpr):
        cname = fn_map.get(expr.callee, expr.callee)
        args_s = ",".join(sub(a) for a in expr.args)
        return f"{cname}({args_s})"
    if isinstance(expr, ListLit):
        return "[" + ",".join(sub(x) for x in expr.items) + "]"
    if isinstance(expr, LambdaExpr):
        p_s = ",".join(expr.params)
        return f"({p_s})=>{sub(expr.body)}"
    if isinstance(expr, PrimExpr):
        pname = expr.name.lower() if use_ternary else expr.name
        args_s = ",".join(sub(a) for a in expr.args)
        return f"{pname}({args_s})"
    raise TypeError(type(expr))


def _fmt_sig(fn: FuncDef, infer_types: bool = False, positional_params: bool = False, fn_map: dict[str, str] | None = None) -> str:
    fn_map = fn_map or {}
    name = fn_map.get(fn.name, fn.name)
    if positional_params:
        if infer_types:
            return f"{name}/{len(fn.params)}"
        pts = ",".join(p.typ for p in fn.params)
        return f"{name}({pts}):{fn.ret_type}"
    if infer_types:
        ps = ",".join(p.name for p in fn.params)
        return f"{name}({ps})"
    ps = ",".join(f"{p.name}:{p.typ}" for p in fn.params)
    return f"{name}({ps}):{fn.ret_type}"


def render_infija(prog: Program) -> str:
    lines = []
    for fn in prog.functions:
        lines.append(f"{_fmt_sig(fn)}={_render_infix_expr(fn.body)}")
    return "\n".join(lines)


def _render_arbol_expr(expr: Expr) -> str:
    if isinstance(expr, IntLit):
        return str(expr.value)
    if isinstance(expr, BoolLit):
        return "true" if expr.value else "false"
    if isinstance(expr, StrLit):
        return _fmt_str(expr.value)
    if isinstance(expr, UnitLit):
        return "unit"
    if isinstance(expr, Var):
        return expr.name
    if isinstance(expr, Unary):
        return f"({expr.op} {_render_arbol_expr(expr.arg)})"
    if isinstance(expr, Binary):
        return f"({expr.op} {_render_arbol_expr(expr.left)} {_render_arbol_expr(expr.right)})"
    if isinstance(expr, IfExpr):
        return f"(if {_render_arbol_expr(expr.cond)} {_render_arbol_expr(expr.then_branch)} {_render_arbol_expr(expr.else_branch)})"
    if isinstance(expr, SeqExpr):
        return f"(seq {_render_arbol_expr(expr.first)} {_render_arbol_expr(expr.second)})"
    if isinstance(expr, LetExpr):
        return f"(let:{expr.name} {_render_arbol_expr(expr.init)} {_render_arbol_expr(expr.body)})"
    if isinstance(expr, CallExpr):
        parts = [f"@{expr.callee}", *(_render_arbol_expr(a) for a in expr.args)]
        return "(" + " ".join(parts) + ")"
    if isinstance(expr, ListLit):
        return "(list " + " ".join(_render_arbol_expr(x) for x in expr.items) + ")"
    if isinstance(expr, LambdaExpr):
        return f"(fn:{','.join(expr.params)} {_render_arbol_expr(expr.body)})"
    if isinstance(expr, PrimExpr):
        parts = [expr.name, *(_render_arbol_expr(a) for a in expr.args)]
        return "(" + " ".join(parts) + ")"
    raise TypeError(type(expr))


def render_arbol(prog: Program) -> str:
    return "\n".join(f"{_fmt_sig(fn)}={_render_arbol_expr(fn.body)}" for fn in prog.functions)


def _render_prefija_expr(expr: Expr, drop_at: bool = False, fn_map: dict[str, str] | None = None) -> str:
    fn_map = fn_map or {}

    def sub(e: Expr) -> str:
        return _render_prefija_expr(e, drop_at=drop_at, fn_map=fn_map)

    if isinstance(expr, IntLit):
        return str(expr.value)
    if isinstance(expr, BoolLit):
        return "true" if expr.value else "false"
    if isinstance(expr, StrLit):
        return _fmt_str(expr.value)
    if isinstance(expr, UnitLit):
        return "unit"
    if isinstance(expr, Var):
        return expr.name
    if isinstance(expr, Unary):
        return f"{expr.op} {sub(expr.arg)}"
    if isinstance(expr, Binary):
        return f"{expr.op} {sub(expr.left)} {sub(expr.right)}"
    if isinstance(expr, IfExpr):
        return f"if {sub(expr.cond)} {sub(expr.then_branch)} {sub(expr.else_branch)}"
    if isinstance(expr, SeqExpr):
        return f"seq {sub(expr.first)} {sub(expr.second)}"
    if isinstance(expr, LetExpr):
        return f"let:{expr.name} {sub(expr.init)} {sub(expr.body)}"
    if isinstance(expr, CallExpr):
        cname = fn_map.get(expr.callee, expr.callee)
        head = cname if drop_at else f"@{cname}"
        parts = [head, *(sub(a) for a in expr.args)]
        return " ".join(parts)
    if isinstance(expr, ListLit):
        return f"list:{len(expr.items)} " + " ".join(sub(x) for x in expr.items)
    if isinstance(expr, LambdaExpr):
        return f"fn:{','.join(expr.params)} {sub(expr.body)}"
    if isinstance(expr, PrimExpr):
        return " ".join([expr.name, *(sub(a) for a in expr.args)])
    raise TypeError(type(expr))


def render_prefija(prog: Program) -> str:
    return "\n".join(f"{_fmt_sig(fn)}={_render_prefija_expr(fn.body)}" for fn in prog.functions)


def _render_posfija_expr(expr: Expr) -> str:
    if isinstance(expr, IntLit):
        return str(expr.value)
    if isinstance(expr, BoolLit):
        return "true" if expr.value else "false"
    if isinstance(expr, StrLit):
        return _fmt_str(expr.value)
    if isinstance(expr, UnitLit):
        return "unit"
    if isinstance(expr, Var):
        return expr.name
    if isinstance(expr, Unary):
        return f"{_render_posfija_expr(expr.arg)} {expr.op}"
    if isinstance(expr, Binary):
        return f"{_render_posfija_expr(expr.left)} {_render_posfija_expr(expr.right)} {expr.op}"
    if isinstance(expr, IfExpr):
        return f"{_render_posfija_expr(expr.cond)} {_render_posfija_expr(expr.then_branch)} {_render_posfija_expr(expr.else_branch)} if"
    if isinstance(expr, SeqExpr):
        return f"{_render_posfija_expr(expr.first)} {_render_posfija_expr(expr.second)} seq"
    if isinstance(expr, LetExpr):
        return f"{_render_posfija_expr(expr.init)} {_render_posfija_expr(expr.body)} let:{expr.name}"
    if isinstance(expr, CallExpr):
        parts = [*(_render_posfija_expr(a) for a in expr.args), f"@{expr.callee}"]
        return " ".join(parts)
    if isinstance(expr, ListLit):
        parts = [*(_render_posfija_expr(x) for x in expr.items), f"list:{len(expr.items)}"]
        return " ".join(parts)
    if isinstance(expr, LambdaExpr):
        return f"{_render_posfija_expr(expr.body)} fn:{','.join(expr.params)}"
    if isinstance(expr, PrimExpr):
        parts = [*(_render_posfija_expr(a) for a in expr.args), expr.name]
        return " ".join(parts)
    raise TypeError(type(expr))


def render_posfija(prog: Program) -> str:
    return "\n".join(f"{_fmt_sig(fn)}={_render_posfija_expr(fn.body)}" for fn in prog.functions)


def _render_filas_fn(fn: FuncDef) -> str:
    rows: list[str] = []
    counter = [0]

    def fresh() -> str:
        idx = counter[0]
        counter[0] += 1
        return "root" if idx == 0 else f"n{idx}"

    def emit(expr: Expr) -> str:
        key = fresh()
        if isinstance(expr, IntLit):
            rows.append(f"{key} {expr.value}")
        elif isinstance(expr, BoolLit):
            rows.append(f"{key} {'true' if expr.value else 'false'}")
        elif isinstance(expr, StrLit):
            rows.append(f"{key} {_fmt_str(expr.value)}")
        elif isinstance(expr, UnitLit):
            rows.append(f"{key} unit")
        elif isinstance(expr, Var):
            rows.append(f"{key} {expr.name}")
        elif isinstance(expr, Unary):
            pos = len(rows)
            rows.append("")
            c = emit(expr.arg)
            rows[pos] = f"{key} {expr.op} {c}"
        elif isinstance(expr, Binary):
            pos = len(rows)
            rows.append("")
            l = emit(expr.left)
            r = emit(expr.right)
            rows[pos] = f"{key} {expr.op} {l} {r}"
        elif isinstance(expr, IfExpr):
            pos = len(rows)
            rows.append("")
            c = emit(expr.cond)
            t = emit(expr.then_branch)
            e = emit(expr.else_branch)
            rows[pos] = f"{key} if {c} {t} {e}"
        elif isinstance(expr, SeqExpr):
            pos = len(rows)
            rows.append("")
            a = emit(expr.first)
            b = emit(expr.second)
            rows[pos] = f"{key} seq {a} {b}"
        elif isinstance(expr, LetExpr):
            pos = len(rows)
            rows.append("")
            i = emit(expr.init)
            b = emit(expr.body)
            rows[pos] = f"{key} let:{expr.name} {i} {b}"
        elif isinstance(expr, CallExpr):
            pos = len(rows)
            rows.append("")
            cs = [emit(a) for a in expr.args]
            tail = (" " + " ".join(cs)) if cs else ""
            rows[pos] = f"{key} @{expr.callee}{tail}"
        elif isinstance(expr, ListLit):
            pos = len(rows)
            rows.append("")
            cs = [emit(x) for x in expr.items]
            rows[pos] = f"{key} list " + " ".join(cs)
        elif isinstance(expr, LambdaExpr):
            pos = len(rows)
            rows.append("")
            b = emit(expr.body)
            rows[pos] = f"{key} fn:{','.join(expr.params)} {b}"
        elif isinstance(expr, PrimExpr):
            pos = len(rows)
            rows.append("")
            cs = [emit(a) for a in expr.args]
            rows[pos] = f"{key} {expr.name} " + " ".join(cs)
        else:
            raise TypeError(type(expr))
        return key

    root_key = emit(fn.body)
    return f"{_fmt_sig(fn)}={root_key} | " + " | ".join(rows)


def render_filas(prog: Program) -> str:
    return "\n".join(_render_filas_fn(fn) for fn in prog.functions)


# ---------------------------------------------------------------------------
# Phase 1 Experimental Representations (exp01 .. exp09)
# ---------------------------------------------------------------------------

def render_exp01_implicit_entry(prog: Program) -> str:
    """Implicit entry point: omits `main():unit=` header on entry function."""
    lines = []
    for fn in prog.functions:
        body = _render_infix_expr(fn.body)
        if fn.name == "main" and len(fn.params) == 0 and fn.ret_type == "unit":
            lines.append(body)
        else:
            lines.append(f"{_fmt_sig(fn)}={body}")
    return "\n".join(lines)


def render_exp02_positional_args(prog: Program) -> str:
    """Positional arguments ($0, $1, ...) with implicit entry and typed signatures."""
    lines = []
    for fn in prog.functions:
        var_map = {p.name: f"${idx}" for idx, p in enumerate(fn.params)}
        body = _render_infix_expr(fn.body, var_map=var_map)
        if fn.name == "main" and len(fn.params) == 0 and fn.ret_type == "unit":
            lines.append(body)
        else:
            lines.append(f"{_fmt_sig(fn, positional_params=True)}={body}")
    return "\n".join(lines)


def render_exp03_anonymous_locals(prog: Program) -> str:
    """Optional local identifiers via De Bruijn indices (_0, _1, ...) + implicit entry."""
    lines = []
    for fn in prog.functions:
        body = _render_infix_expr(fn.body, anon_locals=True)
        if fn.name == "main" and len(fn.params) == 0 and fn.ret_type == "unit":
            lines.append(body)
        else:
            lines.append(f"{_fmt_sig(fn)}={body}")
    return "\n".join(lines)


def render_exp04_type_inferred(prog: Program) -> str:
    """Type inference in function signatures + implicit entry."""
    lines = []
    for fn in prog.functions:
        body = _render_infix_expr(fn.body)
        if fn.name == "main" and len(fn.params) == 0 and fn.ret_type == "unit":
            lines.append(body)
        else:
            lines.append(f"{_fmt_sig(fn, infer_types=True)}={body}")
    return "\n".join(lines)


def render_exp05_tokenizer_aware_ops(prog: Program) -> str:
    """Tokenizer-aware surface: ternary `?:`, `;` sequencing, `x=e;b` let, inferred types, implicit entry."""
    lines = []
    for fn in prog.functions:
        body = _render_infix_expr(fn.body, use_ternary=True, word_bool_ops=False)
        if fn.name == "main" and len(fn.params) == 0 and fn.ret_type == "unit":
            lines.append(body)
        else:
            lines.append(f"{_fmt_sig(fn, infer_types=True)}={body}")
    return "\n".join(lines)


def render_exp06_compact_fn_refs(prog: Program) -> str:
    """Compact indexed function references (f0, f1, ...) + inferred types + implicit entry."""
    non_main = [fn.name for fn in prog.functions if fn.name != "main"]
    fn_map = {name: f"f{idx}" for idx, name in enumerate(non_main)}
    lines = []
    for fn in prog.functions:
        body = _render_infix_expr(fn.body, fn_map=fn_map)
        if fn.name == "main" and len(fn.params) == 0 and fn.ret_type == "unit":
            lines.append(body)
        else:
            lines.append(f"{_fmt_sig(fn, infer_types=True, fn_map=fn_map)}={body}")
    return "\n".join(lines)


def render_exp07_fixed_arity_prefix(prog: Program) -> str:
    """Fixed-arity prefix with inferred types, implicit entry, and pre-indexed call table (no `@`)."""
    lines = []
    for fn in prog.functions:
        body = _render_prefija_expr(fn.body, drop_at=True)
        if fn.name == "main" and len(fn.params) == 0 and fn.ret_type == "unit":
            lines.append(body)
        else:
            lines.append(f"{_fmt_sig(fn, infer_types=True)}={body}")
    return "\n".join(lines)


def _render_graph_fn(fn: FuncDef) -> str:
    """Compact semantic DAG/SSA representation with numeric IDs and structural deduplication (pure subexpressions)."""
    nodes: list[str] = []
    memo: dict[str, str] = {}

    def is_pure(e: Expr) -> bool:
        if isinstance(e, (IntLit, BoolLit, StrLit, UnitLit, Var)):
            return True
        if isinstance(e, Unary):
            return e.op != "print" and is_pure(e.arg)
        if isinstance(e, Binary):
            return e.op not in {"/", "%"} and is_pure(e.left) and is_pure(e.right)
        return False

    def emit(expr: Expr) -> str:
        if isinstance(expr, IntLit):
            return str(expr.value)
        if isinstance(expr, BoolLit):
            return "true" if expr.value else "false"
        if isinstance(expr, StrLit):
            return _fmt_str(expr.value)
        if isinstance(expr, UnitLit):
            return "unit"
        if isinstance(expr, Var):
            return expr.name

        if isinstance(expr, Unary):
            spec = f"{expr.op} {emit(expr.arg)}"
        elif isinstance(expr, Binary):
            spec = f"{expr.op} {emit(expr.left)} {emit(expr.right)}"
        elif isinstance(expr, IfExpr):
            spec = f"if {emit(expr.cond)} {emit(expr.then_branch)} {emit(expr.else_branch)}"
        elif isinstance(expr, SeqExpr):
            spec = f"seq {emit(expr.first)} {emit(expr.second)}"
        elif isinstance(expr, LetExpr):
            spec = f"let:{expr.name} {emit(expr.init)} {emit(expr.body)}"
        elif isinstance(expr, CallExpr):
            args = [emit(a) for a in expr.args]
            spec = " ".join([expr.callee, *args])
        elif isinstance(expr, ListLit):
            spec = "list " + " ".join(emit(x) for x in expr.items)
        elif isinstance(expr, LambdaExpr):
            spec = f"fn:{','.join(expr.params)} {emit(expr.body)}"
        elif isinstance(expr, PrimExpr):
            spec = " ".join([expr.name, *(emit(a) for a in expr.args)])
        else:
            raise TypeError(type(expr))

        if is_pure(expr) and spec in memo:
            return memo[spec]
        ref = f"%{len(nodes)}"
        nodes.append(spec)
        if is_pure(expr):
            memo[spec] = ref
        return ref

    root = emit(fn.body)
    body = ";".join(nodes) if nodes else root
    if fn.name == "main" and len(fn.params) == 0 and fn.ret_type == "unit":
        return body
    return f"{_fmt_sig(fn, infer_types=True)}={body}"


def render_exp08_semantic_graph(prog: Program) -> str:
    """Compact semantic graph (indexed DAG/SSA) with implicit entry and inferred types."""
    return "\n".join(_render_graph_fn(fn) for fn in prog.functions)


def render_exp09_context_dependent(prog: Program) -> str:
    """Combined AI-first encoding: implicit entry + positional args + inferred types + compact fn refs + ternary."""
    non_main = [fn.name for fn in prog.functions if fn.name != "main"]
    fn_map = {name: f"f{idx}" for idx, name in enumerate(non_main)}
    lines = []
    for fn in prog.functions:
        var_map = {p.name: f"${idx}" for idx, p in enumerate(fn.params)}
        body = _render_infix_expr(
            fn.body,
            var_map=var_map,
            fn_map=fn_map,
            anon_locals=True,
            use_ternary=True,
        )
        if fn.name == "main" and len(fn.params) == 0 and fn.ret_type == "unit":
            lines.append(body)
        else:
            lines.append(f"{_fmt_sig(fn, infer_types=True, positional_params=True, fn_map=fn_map)}={body}")
    return "\n".join(lines)


ALL_PHASE0_RENDERERS = {
    "infija": render_infija,
    "arbol": render_arbol,
    "prefija": render_prefija,
    "posfija": render_posfija,
    "filas": render_filas,
}

ALL_PHASE1_RENDERERS = {
    "exp01_implicit_entry": render_exp01_implicit_entry,
    "exp02_positional_args": render_exp02_positional_args,
    "exp03_anonymous_locals": render_exp03_anonymous_locals,
    "exp04_type_inferred": render_exp04_type_inferred,
    "exp05_tokenizer_aware_ops": render_exp05_tokenizer_aware_ops,
    "exp06_compact_fn_refs": render_exp06_compact_fn_refs,
    "exp07_fixed_arity_prefix": render_exp07_fixed_arity_prefix,
    "exp08_semantic_graph": render_exp08_semantic_graph,
    "exp09_context_dependent": render_exp09_context_dependent,
}


def render_all_axl_variants(prog: Program) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, fn in ALL_PHASE0_RENDERERS.items():
        out[name] = fn(prog)
    for name, fn in ALL_PHASE1_RENDERERS.items():
        out[name] = fn(prog)
    return out
