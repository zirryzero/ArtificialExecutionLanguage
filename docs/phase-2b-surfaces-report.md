# Phase 2B · Production Experimental Frontends (`exp04@1`, `exp05@1`)

## 1. Delivery & Base

Branched cleanly from approved `origin/main` (`5b0400d`, Phase 2A integrated) into `gemini/phase-2b-surfaces`. Zero modifications were made to the semantic core (`src/`), `Cargo.toml`, or `Cargo.lock`; all existing Gemini research and benchmark branches (`gemini/phase-1-research` `a2f98a6`, `gemini/phase-2b-benchmarks` `2de1ea6`) remain preserved untouched.

Implemented two versioned production experimental frontends inside `axl-frontend` while keeping `infija@1` 100% backward compatible:

- **`exp04@1` (`Exp04`, alias `exp04`):** Identical expression grammar to `infija@1` with optional parameter and return type annotations, resolved via a shared deterministic monomorphic signature inference engine ([infer.rs](../frontend/src/infer.rs)).
- **`exp05@1` (`Exp05`, alias `exp05`):** Extends `exp04@1` with tokenizer-aware compact operators: ternary conditional (`cond ? then : else` -> `If`), compact lexical binding (`id = init ; body` -> `Let`), and compact sequencing (`first ; second` -> `Seq`), while remaining compatible with functional `if(...)`, `let(...)`, and `seq(...)` and optional explicit type annotations.
- **CLI capability discovery (`axl --version`):** Now advertises `axl 0.1.0 infija@1 exp04@1 exp05@1 core@1`. Unimplemented roadmap surfaces (`exp07@1`, `arbol@1`) continue returning exit `4` with `F_SURFACE`.

## 2. Shared Compiler Architecture & Monomorphic Inference

All three surfaces share one parameterized pipeline (`lex -> parse -> infer -> lower -> axl::verify`) with zero duplicated compiler logic:

1. **Surface-scoped lexing (`lex.rs`):** `?` and `;` are lexed only for `Syntax::Exp05`; `infija@1` and `exp04@1` continue rejecting them with `L_TOKEN`.
2. **Unambiguous line-header classification (`parse.rs`):** `infija@1` preserves its Phase 2A signature rule (`T_SIGNATURE` when `:type` is missing). `exp04@1` and `exp05@1` distinguish function definitions from implicit entry expressions (including `exp05` implicit entries containing `? :`, `=`, or `;`) via balanced-parenthesis prefix lookahead `id "(" ... ")" (":" | "=")`.
3. **Deterministic monomorphic inference (`infer.rs`):**
   - Uses an iterative path-halving Union-Find over `{Int, Bool, Str, Unit}` plus a tracked `non_unit: Option<Span>` constraint for `==`, `!=`, and `print`.
   - Pass 1 registers all function headers (supporting forward references, direct recursion, and mutual recursion) and validates `N_DUP_FUNCTION` and `N_ENTRY`.
   - Pass 2 collects and unifies all expression and call-site constraints (including dead/unreachable branches) and checks `N_DUP_BIND`, `N_BIND`, `N_CALLEE`, `N_ARITY`, `T_MISMATCH`, and `T_UNIT_OPERAND` symmetrically regardless of declaration order.
   - Pass 3 materializes concrete signatures and rejects any remaining unconstrained type variable with `("type", "T_AMBIGUOUS")` carrying its source span — never guessing unresolved types.
   - Time and memory are bounded linearly by existing frontend limits (`functions`, `parameters`, `nodes`, `depth <= 48`) with zero recursion in `Unifier::find`.
4. **Shared lowering & verification (`lower.rs`, `axl::verify`):** Resolved concrete declarations lower through the exact same AST-to-IR emitter and independent verifier, preserving canonical IR identity, UTF-8 byte-range provenance, traps, and fuel accounting.

## 3. Validation Evidence

Local host: Windows x86-64 MSVC, Rust/Cargo 1.100.1, Node v22.20.0.

| Check | Result |
|---|---|
| `cargo fmt --check` | Passed |
| `cargo clippy --locked --all-targets -- -D warnings` | Passed (0 warnings) |
| `cargo test --locked` | **43 tests passed** (23 core + 3 doc-tests + 3 CLI + 7 Phase 2A conformance + 7 Phase 2B surface/inference/differential tests) |
| `cargo test --locked --release` | **43 tests passed** |
| `node benchmarks/import-gemini.mjs --verify` | Passed (43 tasks across `infija`, `exp04`, `exp05`; 214 vectors from commit `3c3895f231695220b6272e8c91295807d2ce02c5`) |
| 3-surface canonical IR equivalence (`infija@1` vs `exp04@1` vs `exp05@1`) | **43/43 identical** byte-for-byte via `axl ir --surface ...` |
| 3-surface vector execution parity (`axl invoke --surface ...`) | **214/214 vectors** (**642** total invocations) matched exact `value`, `output`, `code`, and `fuel_used` |
| Seeded differential & mutation properties (`surfaces_phase2b.rs`) | **256** seeded multi-construct programs matched canonical IR & execution across all 3 surfaces; **512** byte mutations on `Exp04`/`Exp05` handled without panics or out-of-bounds spans |
| Executable examples | `examples/exp04_max.axl` (`9\n`), `examples/exp05_factorial.axl` (`120\n`), `examples/exp05_mutual.axl` (`true\n`), `examples/exp05_div_trace.axl` (`12\n4\n`) |

## 4. Files Changed

- **Compiler frontend:** [lib.rs](../frontend/src/lib.rs), [lex.rs](../frontend/src/lex.rs), [parse.rs](../frontend/src/parse.rs), [infer.rs](../frontend/src/infer.rs), [lower.rs](../frontend/src/lower.rs), [main.rs](../frontend/src/main.rs)
- **Tests & projection:** [cli.rs](../frontend/tests/cli.rs), [surfaces_phase2b.rs](../frontend/tests/surfaces_phase2b.rs), [gemini.jsonl](../frontend/tests/gemini.jsonl), [import-gemini.mjs](../benchmarks/import-gemini.mjs)
- **Specifications & ADRs:** [spec.md](spec.md), [grammar.ebnf](grammar.ebnf), [decisions.md](decisions.md) (ADR 016), [benchmark-invocation.md](benchmark-invocation.md), [phase-2b-surfaces-report.md](phase-2b-surfaces-report.md)
- **Examples & CI:** [exp04_max.axl](../examples/exp04_max.axl), [exp05_factorial.axl](../examples/exp05_factorial.axl), [exp05_mutual.axl](../examples/exp05_mutual.axl), [exp05_div_trace.axl](../examples/exp05_div_trace.axl), [core.yml](../.github/workflows/core.yml)

## 5. Scope Boundaries & Next Steps

- `exp07@1` and `arbol@1` remain intentionally unimplemented (`F_SURFACE`) for a follow-up milestone.
- No new semantic primitives, native code generation, MCP servers, or definitive syntax selection were introduced.
- Once merged, Gemini's `verify_axl_cli.py` and `LocalBenchmarkRunner` will automatically discover `infija@1`, `exp04@1`, and `exp05@1` via `axl --version` for authorized Phase 2 evaluations.
