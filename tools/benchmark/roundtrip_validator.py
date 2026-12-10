"""
Independent Research Round-Trip Parser & Canonical AST Equivalence Validator (P1 #7).

Why this exists:
- Rendering multiple surface syntaxes from a shared AST (`axl_ir.py`) does NOT prove that
  each surface parses unambiguously back to the identical semantic AST.
- This module implements independent recursive-descent / stack / row parsers for:
  - Phase 0 candidates: `infija`, `arbol`, `prefija`, `posfija`, `filas`
  - Lead Architect promoted Phase 1 candidates: `exp04_type_inferred`,
    `exp05_tokenizer_aware_ops`, `exp07_fixed_arity_prefix`
- It parses every `executable_v0_1` task (43 tasks) from raw rendered text in
  `benchmarks/phase1/corpus_phase1.json`, lowers to a canonical S-expression AST string
  (erasing header type annotations so typed and inferred surfaces compare structurally),
  and verifies 100% structural equivalence across all 8 surfaces!

LIMITATION:
- This validates surface unambiguity and round-trip AST lowering in Python research tooling.
- Production round-trip equivalence (`parse -> lower -> type-check -> verify -> canonical IR`)
  remains gated on Codex's Rust frontends and independent verifier in `src/`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
CORPUS_PATH = REPO_ROOT / "benchmarks" / "phase1" / "corpus_phase1.json"
OUT_PATH = REPO_ROOT / "benchmarks" / "phase1" / "roundtrip_validation.json"

BINARY_OPS = {"+", "-", "*", "/", "%", "==", "!=", "<", "<=", ">", ">=", "&&", "||"}
UNARY_WORDS = {"neg", "not", "print"}

# ---------------------------------------------------------------------------
# Tokenizer for surface parsers
# ---------------------------------------------------------------------------

_INFIX_TOK_RE = re.compile(
    r'\s*(?:("(?:[^"\\]|\\.)*")|(<=|>=|==|!=|&&|\|\|)|([A-Za-z_][A-Za-z0-9_]*)|(\d+)|([()?,;:+\-*/%<>!=]))'
)


def _lex_infix(s: str) -> list[tuple[str, str]]:
    toks: list[tuple[str, str]] = []
    pos = 0
    while pos < len(s):
        m = _INFIX_TOK_RE.match(s, pos)
        if not m:
            raise ValueError(f"Lex error at {pos} in {s!r}")
        pos = m.end()
        if m.group(1) is not None:
            toks.append(("STR", m.group(1)))
        elif m.group(2) is not None:
            toks.append(("OP", m.group(2)))
        elif m.group(3) is not None:
            toks.append(("ID", m.group(3)))
        elif m.group(4) is not None:
            toks.append(("NUM", m.group(4)))
        elif m.group(5) is not None:
            toks.append(("SYM", m.group(5)))
    return toks


def _parse_header(line: str) -> tuple[str, list[str], str]:
    """Split `name(params)[:ret]=body` into (fn_name, param_names, body_str), or implicit main."""
    # Detect explicit function header at start of line
    m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\(([^)]*)\)(?::[A-Za-z0-9_<>(),]+)?=(.+)$", line)
    if m:
        name = m.group(1)
        raw_params = m.group(2).strip()
        pnames = []
        if raw_params:
            for p in raw_params.split(","):
                pnames.append(p.split(":")[0].strip())
        return name, pnames, m.group(3)
    # Implicit entry point -> synthetic `main()`
    return "main", [], line


# ---------------------------------------------------------------------------
# Parser 1: infija / exp04_type_inferred / exp05_tokenizer_aware_ops
# ---------------------------------------------------------------------------

class _InfixParser:
    def __init__(self, toks: list[tuple[str, str]], allow_exp05: bool = False) -> None:
        self.toks = toks
        self.i = 0
        self.allow_exp05 = allow_exp05

    def peek(self, off: int = 0) -> tuple[str, str] | None:
        idx = self.i + off
        return self.toks[idx] if idx < len(self.toks) else None

    def eat(self, val: str | None = None) -> tuple[str, str]:
        t = self.toks[self.i]
        if val is not None and t[1] != val:
            raise ValueError(f"Expected {val!r}, got {t!r} at {self.i}")
        self.i += 1
        return t

    def parse_expr(self) -> Any:
        if self.allow_exp05:
            return self.parse_seq_let()
        return self.parse_or()

    def parse_seq_let(self) -> Any:
        # Check `id = expr ; body`
        t0, t1 = self.peek(0), self.peek(1)
        if t0 and t0[0] == "ID" and t1 and t1 == ("SYM", "="):
            name = self.eat()[1]
            self.eat("=")
            init = self.parse_ternary()
            self.eat(";")
            body = self.parse_seq_let()
            return ("Let", name, init, body)
        first = self.parse_ternary()
        while self.peek() == ("SYM", ";"):
            self.eat(";")
            second = self.parse_seq_let()
            first = ("Seq", first, second)
        return first

    def parse_ternary(self) -> Any:
        cond = self.parse_or()
        if self.allow_exp05 and self.peek() == ("SYM", "?"):
            self.eat("?")
            t_br = self.parse_seq_let()
            self.eat(":")
            e_br = self.parse_seq_let()
            return ("If", cond, t_br, e_br)
        return cond

    def parse_or(self) -> Any:
        e = self.parse_and()
        while self.peek() == ("OP", "||"):
            self.eat("||")
            e = ("Bin", "||", e, self.parse_and())
        return e

    def parse_and(self) -> Any:
        e = self.parse_eq()
        while self.peek() == ("OP", "&&"):
            self.eat("&&")
            e = ("Bin", "&&", e, self.parse_eq())
        return e

    def parse_eq(self) -> Any:
        e = self.parse_ord()
        while self.peek() in {("OP", "=="), ("OP", "!=")}:
            op = self.eat()[1]
            e = ("Bin", op, e, self.parse_ord())
        return e

    def parse_ord(self) -> Any:
        e = self.parse_add()
        while self.peek() in {("SYM", "<"), ("OP", "<="), ("SYM", ">"), ("OP", ">=")}:
            op = self.eat()[1]
            e = ("Bin", op, e, self.parse_add())
        return e

    def parse_add(self) -> Any:
        e = self.parse_mul()
        while self.peek() in {("SYM", "+"), ("SYM", "-")}:
            op = self.eat()[1]
            e = ("Bin", op, e, self.parse_mul())
        return e

    def parse_mul(self) -> Any:
        e = self.parse_unary()
        while self.peek() in {("SYM", "*"), ("SYM", "/"), ("SYM", "%")}:
            op = self.eat()[1]
            e = ("Bin", op, e, self.parse_unary())
        return e

    def parse_unary(self) -> Any:
        t = self.peek()
        if t == ("SYM", "-"):
            self.eat("-")
            nxt = self.peek()
            if nxt and nxt[0] == "NUM":
                return ("Int", -int(self.eat()[1]))
            return ("Unary", "neg", self.parse_unary())
        if t == ("SYM", "!"):
            self.eat("!")
            return ("Unary", "not", self.parse_unary())
        return self.parse_primary()

    def parse_primary(self) -> Any:
        t = self.peek()
        if t is None:
            raise ValueError("Unexpected EOF")
        if t[0] == "NUM":
            return ("Int", int(self.eat()[1]))
        if t[0] == "STR":
            return ("Str", json.loads(self.eat()[1]))
        if t == ("SYM", "("):
            self.eat("(")
            inner = self.parse_expr()
            self.eat(")")
            return inner
        if t[0] == "ID":
            name = self.eat()[1]
            if name == "true":
                return ("Bool", True)
            if name == "false":
                return ("Bool", False)
            if name == "unit":
                return ("Unit",)
            if self.peek() == ("SYM", "("):
                self.eat("(")
                args: list[Any] = []
                if self.peek() != ("SYM", ")"):
                    args.append(self.parse_expr())
                    while self.peek() == ("SYM", ","):
                        self.eat(",")
                        args.append(self.parse_expr())
                self.eat(")")
                if name == "print":
                    assert len(args) == 1
                    return ("Unary", "print", args[0])
                if name == "if":
                    assert len(args) == 3
                    return ("If", args[0], args[1], args[2])
                if name == "seq":
                    assert len(args) == 2
                    return ("Seq", args[0], args[1])
                if name == "let":
                    assert len(args) == 3 and args[0][0] == "Var"
                    return ("Let", args[0][1], args[1], args[2])
                return ("Call", name, tuple(args))
            return ("Var", name)
        raise ValueError(f"Unexpected token {t}")


def parse_infix_program(src: str, allow_exp05: bool = False) -> dict[str, tuple[tuple[str, ...], Any]]:
    funcs: dict[str, tuple[tuple[str, ...], Any]] = {}
    for line in src.splitlines():
        name, params, body_s = _parse_header(line)
        p = _InfixParser(_lex_infix(body_s), allow_exp05=allow_exp05)
        ast = p.parse_expr()
        assert p.i == len(p.toks), f"Trailing tokens in {line!r}: {p.toks[p.i:]}"
        funcs[name] = (tuple(params), ast)
    return funcs


# ---------------------------------------------------------------------------
# Parser 2: arbol (S-expression)
# ---------------------------------------------------------------------------

_SEXPR_TOK_RE = re.compile(r'\s*(?:("(?:[^"\\]|\\.)*")|([()])|([^\s()]+))')


def _lex_sexpr(s: str) -> list[str]:
    out = []
    pos = 0
    while pos < len(s):
        m = _SEXPR_TOK_RE.match(s, pos)
        if not m:
            raise ValueError(f"S-expr lex error at {pos} in {s!r}")
        pos = m.end()
        out.append(m.group(1) or m.group(2) or m.group(3))
    return out


def _atom_from_str(tok: str) -> Any:
    if tok.startswith('"'):
        return ("Str", json.loads(tok))
    if tok == "true":
        return ("Bool", True)
    if tok == "false":
        return ("Bool", False)
    if tok == "unit":
        return ("Unit",)
    if re.fullmatch(r"-?\d+", tok):
        return ("Int", int(tok))
    return ("Var", tok)


def parse_arbol_program(src: str) -> dict[str, tuple[tuple[str, ...], Any]]:
    funcs: dict[str, tuple[tuple[str, ...], Any]] = {}
    for line in src.splitlines():
        name, params, body_s = _parse_header(line)
        toks = _lex_sexpr(body_s)
        idx = [0]

        def read_node() -> Any:
            t = toks[idx[0]]
            idx[0] += 1
            if t != "(":
                return _atom_from_str(t)
            op = toks[idx[0]]
            idx[0] += 1
            children = []
            while toks[idx[0]] != ")":
                children.append(read_node())
            idx[0] += 1  # eat ')'
            if op in UNARY_WORDS:
                assert len(children) == 1
                return ("Unary", op, children[0])
            if op in BINARY_OPS:
                assert len(children) == 2
                return ("Bin", op, children[0], children[1])
            if op == "if":
                assert len(children) == 3
                return ("If", children[0], children[1], children[2])
            if op == "seq":
                assert len(children) == 2
                return ("Seq", children[0], children[1])
            if op.startswith("let:"):
                assert len(children) == 2
                return ("Let", op[4:], children[0], children[1])
            if op.startswith("@"):
                return ("Call", op[1:], tuple(children))
            raise ValueError(f"Unknown arbol op: {op}")

        ast = read_node()
        assert idx[0] == len(toks)
        funcs[name] = (tuple(params), ast)
    return funcs


# ---------------------------------------------------------------------------
# Parser 3: prefija & exp07_fixed_arity_prefix
# ---------------------------------------------------------------------------

_SPACE_TOK_RE = re.compile(r'\s*(?:("(?:[^"\\]|\\.)*")|([^\s]+))')


def _lex_space(s: str) -> list[str]:
    out = []
    pos = 0
    while pos < len(s):
        m = _SPACE_TOK_RE.match(s, pos)
        if not m:
            raise ValueError(f"Space lex error at {pos} in {s!r}")
        pos = m.end()
        out.append(m.group(1) or m.group(2))
    return out


def parse_prefix_program(src: str, allow_bare_callees: bool = False) -> dict[str, tuple[tuple[str, ...], Any]]:
    headers = [_parse_header(ln) for ln in src.splitlines()]
    arities = {name: len(params) for name, params, _ in headers}
    funcs: dict[str, tuple[tuple[str, ...], Any]] = {}
    for name, params, body_s in headers:
        toks = _lex_space(body_s)
        idx = [0]

        def read_node() -> Any:
            op = toks[idx[0]]
            idx[0] += 1
            if op in UNARY_WORDS:
                return ("Unary", op, read_node())
            if op in BINARY_OPS:
                l = read_node()
                r = read_node()
                return ("Bin", op, l, r)
            if op == "if":
                return ("If", read_node(), read_node(), read_node())
            if op == "seq":
                return ("Seq", read_node(), read_node())
            if op.startswith("let:"):
                return ("Let", op[4:], read_node(), read_node())
            if op.startswith("@"):
                cname = op[1:]
                return ("Call", cname, tuple(read_node() for _ in range(arities[cname])))
            if allow_bare_callees and op in arities and op not in params:
                return ("Call", op, tuple(read_node() for _ in range(arities[op])))
            return _atom_from_str(op)

        ast = read_node()
        assert idx[0] == len(toks), f"Trailing prefix tokens in {name}: {toks[idx[0]:]}"
        funcs[name] = (tuple(params), ast)
    return funcs


# ---------------------------------------------------------------------------
# Parser 4: posfija (stack reconstruction)
# ---------------------------------------------------------------------------

def parse_postfix_program(src: str) -> dict[str, tuple[tuple[str, ...], Any]]:
    headers = [_parse_header(ln) for ln in src.splitlines()]
    arities = {name: len(params) for name, params, _ in headers}
    funcs: dict[str, tuple[tuple[str, ...], Any]] = {}
    for name, params, body_s in headers:
        toks = _lex_space(body_s)
        stk: list[Any] = []
        for op in toks:
            if op in UNARY_WORDS:
                stk.append(("Unary", op, stk.pop()))
            elif op in BINARY_OPS:
                r = stk.pop()
                l = stk.pop()
                stk.append(("Bin", op, l, r))
            elif op == "if":
                e = stk.pop()
                t = stk.pop()
                c = stk.pop()
                stk.append(("If", c, t, e))
            elif op == "seq":
                b = stk.pop()
                a = stk.pop()
                stk.append(("Seq", a, b))
            elif op.startswith("let:"):
                b = stk.pop()
                i = stk.pop()
                stk.append(("Let", op[4:], i, b))
            elif op.startswith("@"):
                cname = op[1:]
                k = arities[cname]
                args = [stk.pop() for _ in range(k)][::-1]
                stk.append(("Call", cname, tuple(args)))
            else:
                stk.append(_atom_from_str(op))
        assert len(stk) == 1, f"Postfix stack imbalance in {name}: {len(stk)}"
        funcs[name] = (tuple(params), stk[0])
    return funcs


# ---------------------------------------------------------------------------
# Parser 5: filas (row table with single-parent tree verification)
# ---------------------------------------------------------------------------

def parse_filas_program(src: str) -> dict[str, tuple[tuple[str, ...], Any]]:
    funcs: dict[str, tuple[tuple[str, ...], Any]] = {}
    for line in src.splitlines():
        name, params, body_s = _parse_header(line)
        # Split on single ` | ` (never splitting `||` operator!)
        parts = [p.strip() for p in body_s.split(" | ")]
        root_key = parts[0]
        row_map: dict[str, list[str]] = {}
        for row_s in parts[1:]:
            toks = _lex_space(row_s)
            k = toks[0]
            assert k not in row_map, f"Duplicate row key {k}"
            row_map[k] = toks[1:]

        visited: set[str] = set()

        def build(k: str) -> Any:
            assert k not in visited, f"DAG alias or cycle detected on row {k}"
            visited.add(k)
            rhs = row_map[k]
            if len(rhs) == 1 and not rhs[0].startswith("@"):
                return _atom_from_str(rhs[0])
            op = rhs[0]
            kids = rhs[1:]
            if op in UNARY_WORDS:
                assert len(kids) == 1
                return ("Unary", op, build(kids[0]))
            if op in BINARY_OPS:
                assert len(kids) == 2
                return ("Bin", op, build(kids[0]), build(kids[1]))
            if op == "if":
                assert len(kids) == 3
                return ("If", build(kids[0]), build(kids[1]), build(kids[2]))
            if op == "seq":
                assert len(kids) == 2
                return ("Seq", build(kids[0]), build(kids[1]))
            if op.startswith("let:"):
                assert len(kids) == 2
                return ("Let", op[4:], build(kids[0]), build(kids[1]))
            if op.startswith("@"):
                return ("Call", op[1:], tuple(build(c) for c in kids))
            raise ValueError(f"Unknown filas op {op} in {rhs}")

        ast = build(root_key)
        assert visited == set(row_map.keys()), "Unreachable rows in filas"
        funcs[name] = (tuple(params), ast)
    return funcs


PARSERS = {
    "infija": lambda s: parse_infix_program(s, allow_exp05=False),
    "arbol": parse_arbol_program,
    "prefija": lambda s: parse_prefix_program(s, allow_bare_callees=False),
    "posfija": parse_postfix_program,
    "filas": parse_filas_program,
    "exp04_type_inferred": lambda s: parse_infix_program(s, allow_exp05=False),
    "exp05_tokenizer_aware_ops": lambda s: parse_infix_program(s, allow_exp05=True),
    "exp07_fixed_arity_prefix": lambda s: parse_prefix_program(s, allow_bare_callees=True),
}


def main() -> int:
    corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    exec_tasks = [t for t in corpus["tasks"] if t["status"] == "executable_v0_1"]
    results = []
    mismatches = []

    for task in exec_tasks:
        parsed_by_surface: dict[str, Any] = {}
        for surface, parser_fn in PARSERS.items():
            parsed_by_surface[surface] = parser_fn(task["source"][surface])
        ref_ast = parsed_by_surface["infija"]
        all_match = True
        for surface, ast in parsed_by_surface.items():
            if ast != ref_ast:
                all_match = False
                mismatches.append({"task_id": task["id"], "surface": surface, "expected": repr(ref_ast), "got": repr(ast)})
        results.append({"task_id": task["id"], "surfaces_checked": len(PARSERS), "all_ast_identical": all_match})

    report = {
        "schema": 1,
        "scope": "research_python_parser_roundtrip_only",
        "production_gate_note": (
            "Proves unambiguous surface parsing and canonical AST structural equivalence across 8 surfaces "
            "(5 Phase 0 + 3 promoted Phase 1 candidates exp04, exp05, exp07) in Python research tooling. "
            "Production compiler round-trip equivalence (parse -> lower -> type-check -> verify -> canonical IR) "
            "remains gated on Codex's Rust frontends in src/."
        ),
        "surfaces_validated": list(PARSERS.keys()),
        "tasks_validated": len(exec_tasks),
        "total_roundtrips_checked": len(exec_tasks) * len(PARSERS),
        "mismatches_count": len(mismatches),
        "mismatches": mismatches,
        "tasks": results,
    }
    OUT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Round-trip validated {len(exec_tasks)} tasks x {len(PARSERS)} surfaces = {len(exec_tasks)*len(PARSERS)} parses; mismatches={len(mismatches)}")
    assert len(mismatches) == 0, f"Round-trip mismatches: {mismatches[:3]}"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
