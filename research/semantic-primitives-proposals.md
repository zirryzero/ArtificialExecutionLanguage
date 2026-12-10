# AXL Phase 1 — High-Level Semantic Primitive Proposals

> **Status:** Research proposals only. **None** of the 11 primitives below are approved language features, and **none** are implemented in AXL's semantic core (`src/`). Architectural adoption requires Lead Architect review and Phase 2 generation evidence.

## Motivation

AXL 0.1 (`docs/spec.md`) intentionally limits its core to scalars (`int`, `bool`, `str`, `unit`), lexical `Let`, `If`, `Seq`, `Print`, and static recursion. While minimal and deterministic, expressing everyday data transformations via explicit index-recursion forces AI agents to emit repetitive loop accumulators, base-case guards, and index arithmetic — inflating output tokens, deepening call stacks (risking `R_DEPTH`), and increasing off-by-one defects.

Machine-readable specification and verified reference implementations live in [semantic_primitives.json](semantic_primitives.json) (`Python 23/23` and `Rust 23/23` test vectors verified via [primitives_lab.py](../tools/benchmark/primitives_lab.py)).

## Tokenization Summary Across All 11 Primitives (`o200k_base`)

| Primitive | AXL `infija` Primitive | AXL `exp09` Primitive | AXL Manual Boilerplate | Python Reference | Rust Reference | Savings (`infija` vs Manual) |
|---|---:|---:|---:|---:|---:|---:|
| `MAP` | 16 | 14 | 56 | 13 | 25 | -71.4% |
| `FILTER` | 17 | 15 | 67 | 16 | 29 | -74.6% |
| `REDUCE` | 20 | 17 | 49 | 19 | 29 | -59.2% |
| `SORT` | 14 | 11 | 70 | 12 | 35 | -80.0% |
| `GROUP` | 22 | 15 | 109 | 34 | 64 | -79.8% |
| `FIND` | 22 | 14 | 61 | 21 | 32 | -63.9% |
| `MATCH` | 27 | 26 | 31 | 40 | 32 | -12.9% |
| `RANGE` | 17 | 13 | 49 | 15 | 24 | -65.3% |
| `ZIP` | 26 | 18 | 76 | 20 | 38 | -65.8% |
| `AGGREGATE` | 15 | 11 | 50 | 8 | 19 | -70.0% |
| `ASSERT` | 19 | 16 | 25 | 15 | 21 | -24.0% |
| **Total (11)** | **215** | **170** | **643** | **213** | **348** | **-66.6%** |

**Headline result:** High-level semantic primitives cut AXL token volume by **66.6%** (`643 -> 215` in typed `infija`) and **73.6%** (`643 -> 170` in `exp09`) relative to manual recursive boilerplate, reaching parity with Python (`213`) even under full static typing and beating Rust (`348`) by **38.2%–51.1%**.

---

## Detailed Candidate Proposals

### 1. `MAP`
- **Proposed signature:** `MAP<T, U>(xs: list<T>, f: (T) -> U) -> list<U>`
- **Intended semantics:** Deterministic left-to-right application of `f` to every element of `xs`, returning a new immutable `list<U>` of equal length. Consumes 1 fuel unit for the `MAP` node plus 1 fuel per invocation; traps propagate at the exact first failing index.
- **Type constraints:** `xs` must be `list<T>`; `f` must be a monomorphized callable `(T) -> U`.
- **Error behavior:** Static `T_NOT_LIST`, `T_CALLABLE_ARITY`, `T_PARAM_TYPE`; runtime `R_FUEL`, `R_OUTPUT`, plus propagated traps from `f`.
- **Equivalent implementations:**
  - Python: `def sq(xs):return [x*x for x in xs]`
  - Rust: `fn sq(xs:&[i64])->Vec<i64>{xs.iter().map(|&x|x*x).collect()}`
  - AXL `infija`: `sq(xs:list<int>):list<int>=MAP(xs,(x)=>x*x)`
- **Tokenization (`o200k_base`):** AXL `infija` `16`, AXL `exp09` `14`, AXL manual `56`, Python `13`, Rust `25`.
- **Optimization opportunities:** Map-map fusion, map-filter-reduce stream deforestation (zero intermediate allocation), upfront output allocation to `len(xs)`, SIMD vectorization for pure arithmetic lambdas.
- **Implementation complexity:** **Medium** — requires `list<T>`, inline lambda/function-reference typing, and an explicit iterative continuation frame in the interpreter.

### 2. `FILTER`
- **Proposed signature:** `FILTER<T>(xs: list<T>, pred: (T) -> bool) -> list<T>`
- **Intended semantics:** Evaluates `pred(x)` strictly left-to-right and retains elements returning `true` in original relative order as a new immutable `list<T>`.
- **Type constraints:** `xs: list<T>`; `pred: (T) -> bool`.
- **Error behavior:** Static `T_NOT_LIST`, `T_PREDICATE_TYPE`; runtime `R_FUEL` and propagated traps from `pred`.
- **Equivalent implementations:**
  - Python: `def pos(xs):return [x for x in xs if x>0]`
  - Rust: `fn pos(xs:&[i64])->Vec<i64>{xs.iter().copied().filter(|&x|x>0).collect()}`
  - AXL `infija`: `pos(xs:list<int>):list<int>=FILTER(xs,(x)=>x>0)`
- **Tokenization (`o200k_base`):** AXL `infija` `17`, AXL `exp09` `15`, AXL manual `67`, Python `16`, Rust `29`.
- **Optimization opportunities:** Filter-filter conjunction fusion, filter-reduce fusion eliminating intermediate buffers, branchless selection on pure numeric predicates.
- **Implementation complexity:** **Medium** (incremental cost is low once `MAP` / `list<T>` / lambdas exist).

### 3. `REDUCE`
- **Proposed signature:** `REDUCE<T, A>(xs: list<T>, init: A, f: (A, T) -> A) -> A`
- **Intended semantics:** Strict left fold starting at `acc = init`, updating `acc = f(acc, x)` for each `x` in `xs` left-to-right. Empty list returns `init` without invoking `f`.
- **Type constraints:** `xs: list<T>`, `init: A`, `f: (A, T) -> A`. Explicit `init` eliminates empty-collection partiality.
- **Error behavior:** Static `T_NOT_LIST`, `T_FOLD_ACC_MISMATCH`; runtime `R_FUEL`, `R_OVERFLOW`, and traps inside `f`.
- **Equivalent implementations:**
  - Python: `def sum_all(xs):\n a=0\n for x in xs:a+=x\n return a`
  - Rust: `fn sum_all(xs:&[i64])->i64{xs.iter().copied().fold(0,|a,x|a+x)}`
  - AXL `infija`: `sum_all(xs:list<int>):int=REDUCE(xs,0,(a,x)=>a+x)`
- **Tokenization (`o200k_base`):** AXL `infija` `20`, AXL `exp09` `17`, AXL manual `49`, Python `19`, Rust `29`.
- **Optimization opportunities:** Stream consumer fusion with `RANGE`/`MAP`/`FILTER`/`ZIP` in $O(1)$ extra memory; eliminates `R_DEPTH` call-stack exhaustion on long lists.
- **Implementation complexity:** **Medium** — 2-parameter lambda typing + explicit accumulator continuation frame.

### 4. `SORT`
- **Proposed signature:** `SORT<T: Ord>(xs: list<T>, dir: str) -> list<T>` (extensible to `SORT_BY<T, K: Ord>`)
- **Intended semantics:** Deterministic stable $O(n \log n)$ sort returning a new immutable `list<T>`. Total order defined strictly on `{int, bool, str}` (`false < true`, lexicographic Unicode scalar order on `str`).
- **Type constraints:** `T` (or key `K`) must satisfy `Ord` (no unordered composites or floating-point NaN ambiguity).
- **Error behavior:** Static `T_NOT_ORD`, `T_INVALID_SORT_DIR`; runtime `R_FUEL` (charged per comparison), `R_INVALID_ARG`.
- **Equivalent implementations:**
  - Python: `def sort_desc(xs):return sorted(xs,reverse=True)`
  - Rust: `fn sort_desc(xs:&[i64])->Vec<i64>{let mut v=xs.to_vec();v.sort_by(|a,b|b.cmp(a));v}`
  - AXL `infija`: `sort_desc(xs:list<int>):list<int>=SORT(xs,"desc")`
- **Tokenization (`o200k_base`):** AXL `infija` `14`, AXL `exp09` `11`, AXL manual `70`, Python `12`, Rust `35`.
- **Optimization opportunities:** `SORT + TAKE(k)` lowers to $O(n \log k)$ heap selection; `SORT + FIRST/LAST` lowers to $O(n)$ scan; Schwartzian key caching for `SORT_BY`.
- **Implementation complexity:** **Medium** — deterministic Rust `slice::sort_by` with checked fuel budget per comparison.

### 5. `GROUP`
- **Proposed signature:** `GROUP<T, K: Ord>(xs: list<T>, key: (T) -> K) -> list<(K, list<T>)>`
- **Intended semantics:** Partitions `xs` by `key(x)`. To obey `docs/spec.md`'s strict exclusion of hash-table iteration order, output groups are canonically ordered by sorted key `K` (BTree order) while preserving input order inside each group.
- **Type constraints:** `xs: list<T>`, `key: (T) -> K` with `K` in `{int, bool, str}`.
- **Error behavior:** Static `T_NOT_LIST`, `T_KEY_NOT_ORD`; runtime `R_FUEL`, propagated traps from `key(x)`.
- **Equivalent implementations:**
  - Python: `def by_mod(xs):\n d={}\n for x in xs:d.setdefault(x%2,[]).append(x)\n return [[k,d[k]] for k in sorted(d)]`
  - Rust: `fn by_mod(xs:&[i64])->Vec<(i64,Vec<i64>)>{let mut m=std::collections::BTreeMap::<i64,Vec<i64>>::new();for &x in xs{m.entry(x%2).or_default().push(x);}m.into_iter().collect()}`
  - AXL `infija`: `by_mod(xs:list<int>):list<(int,list<int>)>=GROUP(xs,(x)=>x%2)`
- **Tokenization (`o200k_base`):** AXL `infija` `22`, AXL `exp09` `15`, AXL manual `109`, Python `34`, Rust `64` (**beats Python by 35%–56% and Rust by 66%–77%!**).
- **Optimization opportunities:** `GROUP + AGGREGATE` streaming fusion avoids materializing intermediate per-group lists entirely.
- **Implementation complexity:** **High** — requires tuple types `(K, V)`, nested lists, `Ord` key constraints, and `BTreeMap`-backed deterministic grouping.

### 6. `FIND`
- **Proposed signature:** `FIND<T>(xs: list<T>, pred: (T) -> bool) -> Option<T>`
- **Intended semantics:** Scans `xs` left-to-right and returns `Some(x)` at the first match, immediately short-circuiting remaining elements (trailing traps are never triggered). Returns `None` if unmatched.
- **Type constraints:** `xs: list<T>`, `pred: (T) -> bool`; requires `Option<T>`.
- **Error behavior:** Static `T_NOT_LIST`, `T_PREDICATE_TYPE`; runtime `R_FUEL` (charged only through match index), traps before match propagate.
- **Equivalent implementations:**
  - Python: `def first_gt(xs,t):return next((x for x in xs if x>t),None)`
  - Rust: `fn first_gt(xs:&[i64],t:i64)->Option<i64>{xs.iter().copied().find(|&x|x>t)}`
  - AXL `infija`: `first_gt(xs:list<int>,t:int):opt<int>=FIND(xs,(x)=>x>t)`
- **Tokenization (`o200k_base`):** AXL `infija` `22`, AXL `exp09` `14`, AXL manual `61`, Python `21`, Rust `32`.
- **Optimization opportunities:** Lazy early-exit fusion with `RANGE`/`MAP`/`FILTER`.
- **Implementation complexity:** **Medium** — introduces `Option<T>` (`Some`/`None`), pairing cleanly with `MATCH`.

### 7. `MATCH`
- **Proposed signature:** `MATCH(scrutinee: T, pat1 => expr1, ..., _ => default) -> U`
- **Intended semantics:** Evaluates `scrutinee` exactly once, tests patterns top-to-bottom, and evaluates only the first matching arm (unmatched arms cost zero fuel). Supports literal constants (`int`, `bool`, `str`), `Option`/`Result` constructors, and wildcard `_`.
- **Type constraints:** Pattern types must match `T`; all arms must unify to identical result type `U`; exhaustiveness statically verified.
- **Error behavior:** Static `T_NON_EXHAUSTIVE_MATCH`, `T_PATTERN_TYPE_MISMATCH`, `T_ARM_TYPE_MISMATCH`; runtime `R_FUEL` on scrutinee + matched arm only.
- **Equivalent implementations:**
  - Python: `def code_txt(c):\n match c:\n  case 200:return "ok"\n  case 404:return "not_found"\n  case 500:return "error"\n  case _:return "other"`
  - Rust: `fn code_txt(c:i64)->&'static str{match c{200=>"ok",404=>"not_found",500=>"error",_=>"other"}}`
  - AXL `infija`: `code_txt(c:int):str=MATCH(c,200=>"ok",404=>"not_found",500=>"error",_=>"other")`
- **Tokenization (`o200k_base`):** AXL `infija` `27`, AXL `exp09` `26`, AXL manual `31`, Python `40`, Rust `32` (**beats both Python and Rust!**).
- **Optimization opportunities:** $O(1)$ jump tables for dense integer arms; eliminates repeated scrutinee evaluation and variable mentions; compile-time exhaustiveness prevents missing-case agent bugs.
- **Implementation complexity:** **Medium to High** — pattern AST, exhaustiveness verification, and single-evaluation scrutinee IR node. Note: literal-only `MATCH` is compatible with AXL 0.1 types even before collections exist!

### 8. `RANGE`
- **Proposed signature:** `RANGE(start: int, end: int, step: int = 1) -> list<int>`
- **Intended semantics:** Deterministic half-open sequence `[start, end)` with stride `step`. Returns empty list when direction opposes bounds. Checks upfront element count against fuel/memory quota before allocation.
- **Type constraints:** `start, end, step: int`.
- **Error behavior:** Static `T_OPERAND`; runtime `R_ZERO`/`R_INVALID_ARG` if `step == 0`, `R_OVERFLOW`, `R_FUEL`.
- **Equivalent implementations:**
  - Python: `def evens_to(n):return list(range(0,n,2))`
  - Rust: `fn evens_to(n:i64)->Vec<i64>{(0..n).step_by(2).collect()}`
  - AXL `infija`: `evens_to(n:int):list<int>=RANGE(0,n,2)`
- **Tokenization (`o200k_base`):** AXL `infija` `17`, AXL `exp09` `13`, AXL manual `49`, Python `15`, Rust `24`.
- **Optimization opportunities:** Zero-allocation lazy iterator fusion with `MAP`/`FILTER`/`REDUCE`; eliminates manual counting recursion (`R_DEPTH`).
- **Implementation complexity:** **Low** — checked integer stepping with upfront quota check.

### 9. `ZIP`
- **Proposed signature:** `ZIP<A, B>(xs: list<A>, ys: list<B>) -> list<(A, B)>`
- **Intended semantics:** Pairs `(xs[i], ys[i])` left-to-right up to `min(len(xs), len(ys))`, matching Python `zip` and Rust `Iterator::zip` (optional strict variant `ZIP_STRICT` trapping `R_LEN_MISMATCH`).
- **Type constraints:** `xs: list<A>`, `ys: list<B>` -> `list<(A, B)>`.
- **Error behavior:** Static `T_NOT_LIST`; runtime `R_FUEL` (no out-of-bounds panic).
- **Equivalent implementations:**
  - Python: `def pair_sum(xs,ys):return [a+b for a,b in zip(xs,ys)]`
  - Rust: `fn pair_sum(xs:&[i64],ys:&[i64])->Vec<i64>{xs.iter().zip(ys.iter()).map(|(a,b)|a+b).collect()}`
  - AXL `infija`: `pair_sum(xs:list<int>,ys:list<int>):list<int>=MAP(ZIP(xs,ys),(a,b)=>a+b)`
- **Tokenization (`o200k_base`):** AXL `infija` `26`, AXL `exp09` `18`, AXL manual `76`, Python `20`, Rust `38`.
- **Optimization opportunities:** `ZIP + MAP/REDUCE` fusion avoids materializing intermediate tuple lists; single upfront `min` length check eliminates per-iteration bounds checks.
- **Implementation complexity:** **Low to Medium** — requires 2-tuple `(A, B)` plus `list<T>`.

### 10. `AGGREGATE`
- **Proposed signature:** `AGGREGATE<T>(xs: list<T>, op: AggOp) -> R` (`op` in `{"sum", "count", "min", "max"}`)
- **Intended semantics:** Closed set of declarative reductions. `sum` uses checked `i64` addition returning `0` on empty list; `count` returns `int`; `min`/`max` return `Option<T>` (`None` on empty list).
- **Type constraints:** `sum` requires `list<int>`; `min`/`max` require `list<T: Ord>`; `count` accepts any `list<T>`.
- **Error behavior:** Static `T_NOT_LIST`, `T_AGG_TYPE_MISMATCH`, `T_UNKNOWN_AGG_OP`; runtime `R_OVERFLOW` (checked sum), `R_FUEL`.
- **Equivalent implementations:**
  - Python: `def total(xs):return sum(xs)`
  - Rust: `fn total(xs:&[i64])->i64{xs.iter().copied().sum()}`
  - AXL `infija`: `total(xs:list<int>):int=AGGREGATE(xs,"sum")`
- **Tokenization (`o200k_base`):** AXL `infija` `15`, AXL `exp09` `11`, AXL manual `50`, Python `8`, Rust `19`.
- **Optimization opportunities:** Zero closure overhead vs `REDUCE`; direct single-pass fusion with `GROUP`; eliminates accumulator-ordering and identity-value agent mistakes.
- **Implementation complexity:** **Low** — closed enum dispatch over checked Rust loops.

### 11. `ASSERT`
- **Proposed signature:** `ASSERT(cond: bool, msg: str) -> unit`
- **Intended semantics:** Evaluates `cond`. If `true`, returns `unit` without evaluating `msg` (lazy message evaluation). If `false`, evaluates `msg` and traps deterministically with `R_ASSERT` carrying `msg`, preserving prior `Print` output.
- **Type constraints:** `cond: bool`, `msg: str` -> `unit` (composes directly with `Seq`).
- **Error behavior:** Static `T_COND_NOT_BOOL`, `T_MSG_NOT_STR`; runtime `R_ASSERT`, `R_FUEL`.
- **Equivalent implementations:**
  - Python: `def require_pos(x):\n assert x>0,"non_positive"\n return x`
  - Rust: `fn require_pos(x:i64)->i64{assert!(x>0,"non_positive");x}`
  - AXL `infija`: `require_pos(x:int):int=seq(ASSERT(x>0,"non_positive"),x)`
- **Tokenization (`o200k_base`):** AXL `infija` `19`, AXL `exp09` `16`, AXL manual `25`, Python `15`, Rust `21`.
- **Optimization opportunities:** Enables static/range-analysis propagation (e.g., `ASSERT(b > 0)` proves subsequent `a / b` cannot trap `R_ZERO`); supports self-verifying AI contracts.
- **Implementation complexity:** **Very Low** — requires zero collection or closure types; fits cleanly into AXL 0.1 with 1 new IR node and 1 new trap code `R_ASSERT`.

## Recommended Phasing for Lead Architect Review

1. **Near-term (compatible with scalar AXL 0.1):** `ASSERT` (very low complexity) and scalar-literal `MATCH` (eliminates verbose nested `if` chains and beats Python/Rust on tokens today).
2. **Medium-term (requires `list<T>` + `Option<T>` + monomorphic lambdas):** `RANGE`, `MAP`, `FILTER`, `REDUCE`, `FIND`, `AGGREGATE`, `SORT`.
3. **Later-stage (requires tuples `(A, B)` + deterministic `BTreeMap` grouping):** `ZIP`, `GROUP`, plus `GROUP+AGGREGATE` and `MAP+FILTER+REDUCE` IR fusion passes.
