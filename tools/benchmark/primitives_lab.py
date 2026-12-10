"""
AXL Phase 1 High-Level Semantic Primitives Research Lab.

Defines and verifies 11 research-proposal primitives (NOT approved language features,
NOT implemented in src/):
  MAP, FILTER, REDUCE, SORT, GROUP, FIND, MATCH, RANGE, ZIP, AGGREGATE, ASSERT

For each candidate:
- Intended semantics (deterministic, pure-by-default, quota-compatible with docs/spec.md)
- Type constraints
- Error behavior (static diagnostics + runtime traps)
- Executable Python and Rust reference implementations (verified against test vectors!)
- AXL compact primitive expression vs AXL manual/expanded boilerplate
- Potential optimization opportunities
- Implementation complexity (type checker, IR, verifier, interpreter)

Outputs: research/semantic_primitives.json
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_JSON = REPO_ROOT / "research" / "semantic_primitives.json"


PRIMITIVES: list[dict[str, Any]] = [
    {
        "name": "MAP",
        "status": "research_proposal_unapproved",
        "signature": "MAP<T, U>(xs: list<T>, f: (T) -> U) -> list<U>",
        "intended_semantics": (
            "Applies function f deterministically left-to-right to each element of xs, producing a new "
            "immutable list of identical length. Consumes 1 fuel unit per node plus 1 fuel per element "
            "invocation. Preserves element order and propagates traps at the exact failing index."
        ),
        "type_constraints": (
            "First argument must be list<T>; second argument must be a callable (T) -> U (named function "
            "or inline lambda) matching element type T. Monomorphized at check time."
        ),
        "error_behavior": {
            "static": ["T_NOT_LIST if xs is not list<T>", "T_CALLABLE_ARITY or T_PARAM_TYPE if f does not match (T)->U"],
            "runtime": ["R_FUEL if iteration exceeds fuel budget", "R_OUTPUT if callback prints beyond quota", "Propagates traps from f at first failing element (left-to-right)"],
        },
        "axl_primitive_infija": "sq(xs:list<int>):list<int>=MAP(xs,(x)=>x*x)",
        "axl_primitive_exp09": "f0/1=map($0,(x)=>x*x)",
        "axl_boilerplate_manual": (
            "sq_go(xs:list<int>,i:int,acc:list<int>):list<int>=if(i>=len(xs),acc,sq_go(xs,i+1,push(acc,get(xs,i)*get(xs,i))))\n"
            "sq(xs:list<int>):list<int>=sq_go(xs,0,[])"
        ),
        "python_impl": "def sq(xs):return [x*x for x in xs]",
        "rust_impl": "fn sq(xs:&[i64])->Vec<i64>{xs.iter().map(|&x|x*x).collect()}",
        "entry_fn": "sq",
        "param_types": ["list<int>"],
        "return_type": "list<int>",
        "test_vectors": [
            {"args": [[1, -2, 3, 0]], "expected": [1, 4, 9, 0]},
            {"args": [[]], "expected": []},
        ],
        "optimization_opportunities": [
            "Map-map fusion: MAP(MAP(xs, f), g) -> single pass MAP(xs, x => g(f(x))) when pure.",
            "Map-filter-reduce stream deforestation avoiding intermediate list allocations.",
            "Pre-allocation of output buffer to exact input length len(xs).",
            "SIMD vectorization for pure arithmetic lambdas once native backend exists.",
        ],
        "implementation_complexity": {
            "level": "medium",
            "components": "Requires list<T> generic container type, first-class or inline closure/function-ref typing, and explicit continuation frame for fuel-checked element iteration.",
        },
    },
    {
        "name": "FILTER",
        "status": "research_proposal_unapproved",
        "signature": "FILTER<T>(xs: list<T>, pred: (T) -> bool) -> list<T>",
        "intended_semantics": (
            "Evaluates pred(x) left-to-right for each element x of xs and retains elements where pred(x) == true "
            "in original relative order. Returns a new immutable list<T>."
        ),
        "type_constraints": "xs: list<T>; pred must have exact type (T) -> bool.",
        "error_behavior": {
            "static": ["T_NOT_LIST", "T_PREDICATE_TYPE if pred does not return bool"],
            "runtime": ["R_FUEL", "Propagates traps from pred at exact failing index"],
        },
        "axl_primitive_infija": "pos(xs:list<int>):list<int>=FILTER(xs,(x)=>x>0)",
        "axl_primitive_exp09": "f0/1=filter($0,(x)=>x>0)",
        "axl_boilerplate_manual": (
            "pos_go(xs:list<int>,i:int,acc:list<int>):list<int>=if(i>=len(xs),acc,if(get(xs,i)>0,pos_go(xs,i+1,push(acc,get(xs,i))),pos_go(xs,i+1,acc)))\n"
            "pos(xs:list<int>):list<int>=pos_go(xs,0,[])"
        ),
        "python_impl": "def pos(xs):return [x for x in xs if x>0]",
        "rust_impl": "fn pos(xs:&[i64])->Vec<i64>{xs.iter().copied().filter(|&x|x>0).collect()}",
        "entry_fn": "pos",
        "param_types": ["list<int>"],
        "return_type": "list<int>",
        "test_vectors": [
            {"args": [[-3, 0, 4, -1, 7]], "expected": [4, 7]},
            {"args": [[]], "expected": []},
        ],
        "optimization_opportunities": [
            "Filter-filter fusion: FILTER(FILTER(xs, p), q) -> FILTER(xs, x => p(x) && q(x)).",
            "Filter-reduce fusion eliminating intermediate list allocation entirely.",
            "Predicate short-circuiting and branchless selection for pure numeric predicates.",
        ],
        "implementation_complexity": {
            "level": "medium",
            "components": "Same list<T> + closure infrastructure as MAP; trivial interpreter loop once MAP exists.",
        },
    },
    {
        "name": "REDUCE",
        "status": "research_proposal_unapproved",
        "signature": "REDUCE<T, A>(xs: list<T>, init: A, f: (A, T) -> A) -> A",
        "intended_semantics": (
            "Strict left fold: starts with acc = init, then for each x in xs left-to-right sets acc = f(acc, x), "
            "returning final acc. Empty list returns init without invoking f."
        ),
        "type_constraints": "xs: list<T>, init: A, f: (A, T) -> A. Requiring explicit init avoids partial empty-list traps.",
        "error_behavior": {
            "static": ["T_NOT_LIST", "T_FOLD_ACC_MISMATCH if init or f return type disagrees with A"],
            "runtime": ["R_FUEL", "R_OVERFLOW or other traps inside f stop immediately at exact step"],
        },
        "axl_primitive_infija": "sum_all(xs:list<int>):int=REDUCE(xs,0,(a,x)=>a+x)",
        "axl_primitive_exp09": "f0/1=reduce($0,0,(a,x)=>a+x)",
        "axl_boilerplate_manual": (
            "sum_go(xs:list<int>,i:int,acc:int):int=if(i>=len(xs),acc,sum_go(xs,i+1,acc+get(xs,i)))\n"
            "sum_all(xs:list<int>):int=sum_go(xs,0,0)"
        ),
        "python_impl": "def sum_all(xs):\n a=0\n for x in xs:a+=x\n return a",
        "rust_impl": "fn sum_all(xs:&[i64])->i64{xs.iter().copied().fold(0,|a,x|a+x)}",
        "entry_fn": "sum_all",
        "param_types": ["list<int>"],
        "return_type": "int",
        "test_vectors": [
            {"args": [[2, 4, 6, -1]], "expected": 11},
            {"args": [[]], "expected": 0},
        ],
        "optimization_opportunities": [
            "Fuses downstream of MAP/FILTER/RANGE/ZIP into O(1) extra memory.",
            "Eliminates recursion depth pressure (no R_DEPTH risk on large lists unlike recursive folds).",
            "Recognizable associative reductions (+, *, min, max) amenable to unrolling.",
        ],
        "implementation_complexity": {
            "level": "medium",
            "components": "2-argument lambda typing + explicit accumulator state in interpreter frame.",
        },
    },
    {
        "name": "SORT",
        "status": "research_proposal_unapproved",
        "signature": "SORT<T: Ord>(xs: list<T>, dir: str) -> list<T>  [or SORT_BY<T, K: Ord>(xs, key_fn, dir)]",
        "intended_semantics": (
            "Returns a new list sorted deterministically using a stable O(n log n) algorithm (e.g., TimSort/MergeSort). "
            "Order is total on int (numeric), bool (false < true), and str (lexicographic UTF-8 scalar order). "
            "dir must be \"asc\" or \"desc\" (compile-time enum preferred in final design)."
        ),
        "type_constraints": "Element type T (or key type K) must belong to ordered primitive set {int, bool, str}.",
        "error_behavior": {
            "static": ["T_NOT_ORD if T is unit or non-ordered composite", "T_INVALID_SORT_DIR if direction literal invalid"],
            "runtime": ["R_FUEL (charged O(n log n) deterministic comparisons)", "R_INVALID_ARG if dynamic dir invalid"],
        },
        "axl_primitive_infija": "sort_desc(xs:list<int>):list<int>=SORT(xs,\"desc\")",
        "axl_primitive_exp09": "f0/1=sort($0,\"desc\")",
        "axl_boilerplate_manual": (
            "ins(x:int,ys:list<int>):list<int>=if(len(ys)==0,[x],if(x>=head(ys),cons(x,ys),cons(head(ys),ins(x,tail(ys)))))\n"
            "sort_desc(xs:list<int>):list<int>=if(len(xs)==0,[],ins(head(xs),sort_desc(tail(xs))))"
        ),
        "python_impl": "def sort_desc(xs):return sorted(xs,reverse=True)",
        "rust_impl": "fn sort_desc(xs:&[i64])->Vec<i64>{let mut v=xs.to_vec();v.sort_by(|a,b|b.cmp(a));v}",
        "entry_fn": "sort_desc",
        "param_types": ["list<int>"],
        "return_type": "list<int>",
        "test_vectors": [
            {"args": [[3, 1, 4, 1, 5]], "expected": [5, 4, 3, 1, 1]},
            {"args": [[]], "expected": []},
        ],
        "optimization_opportunities": [
            "SORT + TAKE(k) lowers to O(n log k) partial heap selection instead of full sort.",
            "SORT + FIRST/LAST lowers to O(n) linear min/max scan.",
            "Key-extraction caching (Schwartzian transform) for SORT_BY with pure key functions.",
        ],
        "implementation_complexity": {
            "level": "medium",
            "components": "Stable deterministic sort in Rust std (`slice::sort_by`) with deterministic fuel accounting per comparison; avoids hash or floating-point non-determinism.",
        },
    },
    {
        "name": "GROUP",
        "status": "research_proposal_unapproved",
        "signature": "GROUP<T, K: Ord>(xs: list<T>, key: (T) -> K) -> list<(K, list<T>)>",
        "intended_semantics": (
            "Partitions xs into groups keyed by key(x). To satisfy AXL's strict determinism contract (docs/spec.md "
            "explicitly excludes hash table iteration order), output groups are ordered canonically by sorted key K "
            "(BTree order) and preserve relative input order within each group."
        ),
        "type_constraints": "xs: list<T>, key: (T) -> K where K in {int, bool, str} (total order, no hash-order ambiguity).",
        "error_behavior": {
            "static": ["T_NOT_LIST", "T_KEY_NOT_ORD if K lacks canonical total order"],
            "runtime": ["R_FUEL", "Propagates traps from key(x) at exact element index"],
        },
        "axl_primitive_infija": "by_mod(xs:list<int>):list<(int,list<int>)>=GROUP(xs,(x)=>x%2)",
        "axl_primitive_exp09": "f0/1=group($0,(x)=>x%2)",
        "axl_boilerplate_manual": (
            "put(m:list<(int,list<int>)>,k:int,v:int):list<(int,list<int>)>=if(len(m)==0,[(k,[v])],if(fst(head(m))==k,cons((k,push(snd(head(m)),v)),tail(m)),cons(head(m),put(tail(m),k,v))))\n"
            "by_mod(xs:list<int>):list<(int,list<int>)>=SORT_BY(REDUCE(xs,[],(m,x)=>put(m,x%2,x)),(p)=>fst(p),\"asc\")"
        ),
        "python_impl": "def by_mod(xs):\n d={}\n for x in xs:d.setdefault(x%2,[]).append(x)\n return [[k,d[k]] for k in sorted(d)]",
        "rust_impl": "fn by_mod(xs:&[i64])->Vec<(i64,Vec<i64>)>{let mut m=std::collections::BTreeMap::<i64,Vec<i64>>::new();for &x in xs{m.entry(x%2).or_default().push(x);}m.into_iter().collect()}",
        "entry_fn": "by_mod",
        "param_types": ["list<int>"],
        "return_type": "list<(int,list<int>)>",
        "test_vectors": [
            {"args": [[1, 2, 3, 4, 5]], "expected": [[0, [2, 4]], [1, [1, 3, 5]]]},
            {"args": [[]], "expected": []},
        ],
        "optimization_opportunities": [
            "GROUP + AGGREGATE fusion computes streaming sums/counts/min/max per key without materializing group sub-lists.",
            "BTreeMap backing guarantees deterministic output order with O(n log g) cost.",
        ],
        "implementation_complexity": {
            "level": "high",
            "components": "Requires tuple types (K, V), nested list types, ordered-key constraint checking, and BTree-backed deterministic runtime grouping.",
        },
    },
    {
        "name": "FIND",
        "status": "research_proposal_unapproved",
        "signature": "FIND<T>(xs: list<T>, pred: (T) -> bool) -> Option<T>",
        "intended_semantics": (
            "Scans xs left-to-right and returns Some(x) for the first element with pred(x) == true, stopping immediately "
            "(short-circuiting remaining elements so trailing traps are never evaluated). Returns None if no element matches."
        ),
        "type_constraints": "xs: list<T>, pred: (T) -> bool. Requires Option<T> algebraic sum type.",
        "error_behavior": {
            "static": ["T_NOT_LIST", "T_PREDICATE_TYPE"],
            "runtime": ["R_FUEL (only charged up to matching element)", "Traps in pred after first match are NOT triggered"],
        },
        "axl_primitive_infija": "first_gt(xs:list<int>,t:int):opt<int>=FIND(xs,(x)=>x>t)",
        "axl_primitive_exp09": "f0/2=find($0,(x)=>x>$1)",
        "axl_boilerplate_manual": (
            "find_go(xs:list<int>,t:int,i:int):opt<int>=if(i>=len(xs),None,if(get(xs,i)>t,Some(get(xs,i)),find_go(xs,t,i+1)))\n"
            "first_gt(xs:list<int>,t:int):opt<int>=find_go(xs,t,0)"
        ),
        "python_impl": "def first_gt(xs,t):return next((x for x in xs if x>t),None)",
        "rust_impl": "fn first_gt(xs:&[i64],t:i64)->Option<i64>{xs.iter().copied().find(|&x|x>t)}",
        "entry_fn": "first_gt",
        "param_types": ["list<int>", "int"],
        "return_type": "opt<int>",
        "test_vectors": [
            {"args": [[2, 8, 12, 5], 6], "expected": 8},
            {"args": [[1, 2, 3], 10], "expected": None},
        ],
        "optimization_opportunities": [
            "Short-circuit exit avoids evaluating predicate on suffix.",
            "Fuses with upstream MAP/FILTER/RANGE lazily without allocating intermediate collections.",
        ],
        "implementation_complexity": {
            "level": "medium",
            "components": "Introduces Option<T> (Some/None) type constructor; pairs naturally with MATCH.",
        },
    },
    {
        "name": "MATCH",
        "status": "research_proposal_unapproved",
        "signature": "MATCH(scrutinee: T, arm1, ..., default) -> U",
        "intended_semantics": (
            "Evaluates scrutinee exactly once, then tests patterns top-to-bottom and executes ONLY the first matching arm. "
            "Supports literal constants (int, bool, str), Option/Result constructors (Some(v)/None, Ok(v)/Err(e)), and wildcard `_`."
        ),
        "type_constraints": (
            "All pattern literals/constructors must match scrutinee type T. All arm bodies must have identical result type U. "
            "Exhaustiveness is statically checked at verification time."
        ),
        "error_behavior": {
            "static": ["T_NON_EXHAUSTIVE_MATCH", "T_PATTERN_TYPE_MISMATCH", "T_ARM_TYPE_MISMATCH", "T_UNREACHABLE_ARM warning/error"],
            "runtime": ["R_FUEL (scrutinee + matched arm only; unmatched arms cost 0 fuel)"],
        },
        "axl_primitive_infija": 'code_txt(c:int):str=MATCH(c,200=>"ok",404=>"not_found",500=>"error",_=>"other")',
        "axl_primitive_exp09": 'f0/1=match($0,200=>"ok",404=>"not_found",500=>"error",_=>"other")',
        "axl_boilerplate_manual": 'code_txt(c:int):str=if(c==200,"ok",if(c==404,"not_found",if(c==500,"error","other")))',
        "python_impl": 'def code_txt(c):\n match c:\n  case 200:return "ok"\n  case 404:return "not_found"\n  case 500:return "error"\n  case _:return "other"',
        "rust_impl": 'fn code_txt(c:i64)->&\'static str{match c{200=>"ok",404=>"not_found",500=>"error",_=>"other"}}',
        "entry_fn": "code_txt",
        "param_types": ["int"],
        "return_type": "str",
        "test_vectors": [
            {"args": [404], "expected": "not_found"},
            {"args": [200], "expected": "ok"},
            {"args": [418], "expected": "other"},
        ],
        "optimization_opportunities": [
            "Dense integer arms compile to O(1) jump/lookup table instead of linear `if` chains.",
            "Eliminates repeated scrutinee variable references (cuts both AST size and token count).",
            "Static exhaustiveness checking removes entire classes of agent omission bugs.",
        ],
        "implementation_complexity": {
            "level": "medium_to_high",
            "components": "Pattern AST nodes, exhaustiveness checker (simple for literals+wildcard and Option/Result; harder for nested ADTs), and single-evaluation scrutinee IR node.",
        },
    },
    {
        "name": "RANGE",
        "status": "research_proposal_unapproved",
        "signature": "RANGE(start: int, end: int, step: int = 1) -> list<int>",
        "intended_semantics": (
            "Generates deterministic half-open integer sequence [start, end) with stride step. "
            "Returns empty list if step > 0 and start >= end, or step < 0 and start <= end. "
            "Enforces strict fuel/length limit to prevent OOM DoS (e.g., RANGE(0, 10^12))."
        ),
        "type_constraints": "start, end, step must all be int.",
        "error_behavior": {
            "static": ["T_OPERAND if any argument is not int"],
            "runtime": ["R_ZERO or R_INVALID_ARG if step == 0", "R_OVERFLOW on step overflow", "R_FUEL / R_MEMORY if resulting count exceeds quota"],
        },
        "axl_primitive_infija": "evens_to(n:int):list<int>=RANGE(0,n,2)",
        "axl_primitive_exp09": "f0/1=range(0,$0,2)",
        "axl_boilerplate_manual": (
            "ev_go(cur:int,n:int,acc:list<int>):list<int>=if(cur>=n,acc,ev_go(cur+2,n,push(acc,cur)))\n"
            "evens_to(n:int):list<int>=ev_go(0,n,[])"
        ),
        "python_impl": "def evens_to(n):return list(range(0,n,2))",
        "rust_impl": "fn evens_to(n:i64)->Vec<i64>{(0..n).step_by(2).collect()}",
        "entry_fn": "evens_to",
        "param_types": ["int"],
        "return_type": "list<int>",
        "test_vectors": [
            {"args": [7], "expected": [0, 2, 4, 6]},
            {"args": [0], "expected": []},
        ],
        "optimization_opportunities": [
            "Zero-allocation lazy iterator fusion with MAP/FILTER/REDUCE (e.g. REDUCE(RANGE(1, n+1), 0, +) needs O(1) memory!).",
            "Closed-form strength reduction for simple arithmetic sums in optimizing backends.",
            "Eliminates manual recursion for bounded loops, removing R_DEPTH failures.",
        ],
        "implementation_complexity": {
            "level": "low",
            "components": "Pure integer arithmetic loop with checked overflow and upfront length quota check before allocation.",
        },
    },
    {
        "name": "ZIP",
        "status": "research_proposal_unapproved",
        "signature": "ZIP<A, B>(xs: list<A>, ys: list<B>) -> list<(A, B)>",
        "intended_semantics": (
            "Pairs corresponding elements (xs[i], ys[i]) left-to-right up to min(len(xs), len(ys)), "
            "matching Python `zip` and Rust `Iterator::zip` default truncation semantics (with optional strict mode `ZIP_STRICT` trapping R_LEN_MISMATCH)."
        ),
        "type_constraints": "xs: list<A>, ys: list<B>; produces list<(A, B)>.",
        "error_behavior": {
            "static": ["T_NOT_LIST on either argument"],
            "runtime": ["R_FUEL (1 unit per paired element)", "No out-of-bounds panic due to min-length bound"],
        },
        "axl_primitive_infija": "pair_sum(xs:list<int>,ys:list<int>):list<int>=MAP(ZIP(xs,ys),(a,b)=>a+b)",
        "axl_primitive_exp09": "f0/2=map(zip($0,$1),(a,b)=>a+b)",
        "axl_boilerplate_manual": (
            "ps_go(xs:list<int>,ys:list<int>,i:int,acc:list<int>):list<int>=if(i>=len(xs)||i>=len(ys),acc,ps_go(xs,ys,i+1,push(acc,get(xs,i)+get(ys,i))))\n"
            "pair_sum(xs:list<int>,ys:list<int>):list<int>=ps_go(xs,ys,0,[])"
        ),
        "python_impl": "def pair_sum(xs,ys):return [a+b for a,b in zip(xs,ys)]",
        "rust_impl": "fn pair_sum(xs:&[i64],ys:&[i64])->Vec<i64>{xs.iter().zip(ys.iter()).map(|(a,b)|a+b).collect()}",
        "entry_fn": "pair_sum",
        "param_types": ["list<int>", "list<int>"],
        "return_type": "list<int>",
        "test_vectors": [
            {"args": [[1, 2, 3], [10, 20]], "expected": [11, 22]},
            {"args": [[], [1, 2]], "expected": []},
        ],
        "optimization_opportunities": [
            "ZIP + MAP/REDUCE fusion eliminates materializing intermediate tuple list.",
            "Single bounds check (`min(len(xs), len(ys))`) enables bounds-check-free inner loop.",
        ],
        "implementation_complexity": {
            "level": "low_to_medium",
            "components": "Requires 2-tuple type (A, B) plus list<T>; trivial linear scan in interpreter.",
        },
    },
    {
        "name": "AGGREGATE",
        "status": "research_proposal_unapproved",
        "signature": "AGGREGATE<T>(xs: list<T>, op: AggOp) -> R  (op in {sum, count, min, max})",
        "intended_semantics": (
            "Built-in declarative reductions over collections (or grouped collections from GROUP). "
            "`sum` over int returns 0 on empty list with checked i64 addition; `count` returns int length; "
            "`min`/`max` over ordered types return Option<T> (None on empty list) to prevent empty-collection traps."
        ),
        "type_constraints": "`sum` requires list<int>; `min`/`max` require list<T: Ord>; `count` accepts any list<T>.",
        "error_behavior": {
            "static": ["T_NOT_LIST", "T_AGG_TYPE_MISMATCH (e.g. sum on list<str>)", "T_UNKNOWN_AGG_OP"],
            "runtime": ["R_OVERFLOW on checked i64 sum overflow", "R_FUEL proportional to len(xs)"],
        },
        "axl_primitive_infija": 'total(xs:list<int>):int=AGGREGATE(xs,"sum")',
        "axl_primitive_exp09": 'f0/1=agg($0,"sum")',
        "axl_boilerplate_manual": (
            "tot_go(xs:list<int>,i:int,acc:int):int=if(i>=len(xs),acc,tot_go(xs,i+1,acc+get(xs,i)))\n"
            "total(xs:list<int>):int=tot_go(xs,0,0)"
        ),
        "python_impl": "def total(xs):return sum(xs)",
        "rust_impl": "fn total(xs:&[i64])->i64{xs.iter().copied().sum()}",
        "entry_fn": "total",
        "param_types": ["list<int>"],
        "return_type": "int",
        "test_vectors": [
            {"args": [[5, -2, 9]], "expected": 12},
            {"args": [[]], "expected": 0},
        ],
        "optimization_opportunities": [
            "Eliminates lambda closure overhead entirely compared to REDUCE.",
            "Directly fusible with GROUP (`GROUP_AGGREGATE`) for single-pass analytical pipelines.",
            "Lower generation error rate: agents cannot accidentally flip accumulator order or initial identity (0 vs 1).",
        ],
        "implementation_complexity": {
            "level": "low",
            "components": "Fixed closed enum of aggregation operators; straightforward checked loops in Rust interpreter.",
        },
    },
    {
        "name": "ASSERT",
        "status": "research_proposal_unapproved",
        "signature": "ASSERT(cond: bool, msg: str) -> unit",
        "intended_semantics": (
            "Evaluates cond. If true, returns unit without evaluating msg (lazy message evaluation avoids unnecessary "
            "work and formatting traps). If false, evaluates msg and traps with deterministic code R_ASSERT carrying msg "
            "in structured diagnostic output, preserving any prior Print output."
        ),
        "type_constraints": "cond: bool, msg: str; result type is unit (composable directly with Seq).",
        "error_behavior": {
            "static": ["T_COND_NOT_BOOL", "T_MSG_NOT_STR"],
            "runtime": ["R_ASSERT with structured message when cond == false", "R_FUEL"],
        },
        "axl_primitive_infija": 'require_pos(x:int):int=seq(ASSERT(x>0,"non_positive"),x)',
        "axl_primitive_exp09": 'f0/1=assert($0>0,"non_positive");$0',
        "axl_boilerplate_manual": 'require_pos(x:int):int=if(x>0,x,seq(print("ERR:non_positive"),1/0))',
        "python_impl": 'def require_pos(x):\n assert x>0,"non_positive"\n return x',
        "rust_impl": 'fn require_pos(x:i64)->i64{assert!(x>0,"non_positive");x}',
        "entry_fn": "require_pos",
        "param_types": ["int"],
        "return_type": "int",
        "test_vectors": [
            {"args": [7], "expected": 7, "expected_trap": None},
            {"args": [0], "expected": None, "expected_trap": "R_ASSERT"},
        ],
        "optimization_opportunities": [
            "Provides static/range-analysis hints (e.g., after ASSERT(b > 0), subsequent division a / b cannot trap R_ZERO).",
            "Can drive AI self-verification and precondition/postcondition contracts without external test harnesses.",
        ],
        "implementation_complexity": {
            "level": "very_low",
            "components": "Fits directly into AXL 0.1 without collections or closures! Only requires 1 new IR node + 1 trap code `R_ASSERT`.",
        },
    },
]


def verify_python_and_rust() -> dict[str, Any]:
    py_passed = 0
    py_total = 0
    for p in PRIMITIVES:
        ns: dict[str, Any] = {}
        exec(p["python_impl"], ns, ns)
        fn = ns[p["entry_fn"]]
        for vec in p["test_vectors"]:
            py_total += 1
            exp_trap = vec.get("expected_trap")
            trap = None
            val = None
            try:
                val = fn(*vec["args"])
            except AssertionError:
                trap = "R_ASSERT"
            ok = (trap == exp_trap) if exp_trap else (trap is None and val == vec["expected"])
            assert ok, f"Python failed for primitive {p['name']}: got val={val} trap={trap}, expected={vec}"
            py_passed += 1

    # Verify all 11 Rust implementations compile and pass all vectors
    lines = ["use std::panic;"]
    main_lines = ["let mut passed = 0usize;", "let mut total = 0usize;"]

    def rs_lit(val: Any, typ: str) -> str:
        if typ == "int":
            return f"{val}i64"
        if typ == "list<int>":
            return "&[" + ",".join(f"{x}i64" for x in val) + "]"
        raise ValueError(typ)

    def rs_exp(val: Any, typ: str) -> str:
        if typ == "int":
            return f"{val}i64"
        if typ == "str":
            return json.dumps(val, ensure_ascii=False)
        if typ == "list<int>":
            return "vec![" + ",".join(f"{x}i64" for x in val) + "]"
        if typ == "opt<int>":
            return "None" if val is None else f"Some({val}i64)"
        if typ == "list<(int,list<int>)>":
            return "vec![" + ",".join(f"({k}i64,vec![" + ",".join(f"{x}i64" for x in vs) + "])" for k, vs in val) + "]"
        raise ValueError(typ)

    for p in PRIMITIVES:
        m = f"p_{p['name'].lower()}"
        pub_rs = "\n".join("pub " + ln if ln.startswith("fn ") else ln for ln in p["rust_impl"].splitlines())
        lines.append(f"mod {m} {{\n{pub_rs}\n}}")
        for vec in p["test_vectors"]:
            args_s = ",".join(rs_lit(a, t) for a, t in zip(vec["args"], p["param_types"]))
            if vec.get("expected_trap"):
                main_lines.append(f"total += 1; if panic::catch_unwind(|| {{ let _ = {m}::{p['entry_fn']}({args_s}); }}).is_err() {{ passed += 1; }}")
            else:
                exp_s = rs_exp(vec["expected"], p["return_type"])
                main_lines.append(f"total += 1; assert_eq!({m}::{p['entry_fn']}({args_s}), {exp_s}); passed += 1;")

    lines.append("fn main() {")
    lines.extend(main_lines)
    lines.append('println!("PRIM_RUST:{}/{}", passed, total);')
    lines.append("if passed != total { std::process::exit(1); }")
    lines.append("}")

    with tempfile.TemporaryDirectory(prefix="axl_prim_rs_") as tmp:
        rs_f = Path(tmp) / "prim_verify.rs"
        exe_f = Path(tmp) / ("prim_verify.exe" if os.name == "nt" else "prim_verify")
        rs_f.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        comp = subprocess.run(["rustc", "--edition", "2021", str(rs_f), "-o", str(exe_f)], capture_output=True, text=True, check=False)
        assert comp.returncode == 0, f"Rust compile failed: {comp.stderr}"
        run = subprocess.run([str(exe_f)], capture_output=True, text=True, check=False)
        assert run.returncode == 0, f"Rust run failed: {run.stderr}"
        p_s, t_s = [ln for ln in run.stdout.splitlines() if ln.startswith("PRIM_RUST:")][-1].split(":")[1].split("/")
        rs_passed, rs_total = int(p_s), int(t_s)

    return {
        "python": {"passed": py_passed, "total": py_total},
        "rust": {"passed": rs_passed, "total": rs_total},
    }


def main() -> int:
    verification = verify_python_and_rust()
    out = {
        "schema": 1,
        "status": "research_proposals_not_approved_in_core",
        "primitive_count": len(PRIMITIVES),
        "reference_verification": verification,
        "primitives": PRIMITIVES,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Verified {len(PRIMITIVES)} semantic primitives: Python {verification['python']}, Rust {verification['rust']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
