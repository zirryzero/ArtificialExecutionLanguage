# Phase 2C · Complete Five-Surface Frontends (`infija@1`, `exp04@1`, `exp05@1`, `exp07@1`, `arbol@1`)

## 1. Overview & Branch Hygiene

Built on approved compiler commit `7371a6b` (`gemini/phase-2b-surfaces`) in an independent branch `gemini/phase-2c-surfaces`. All semantic core files (`src/`), `Cargo.toml`, and `Cargo.lock` remain untouched. Benchmark readiness additions (private editing-task runner + 5-surface CLI verification artifact) live on a separate independent branch `gemini/phase-2c-benchmarks` built from approved benchmark commit `2de1ea6`. No branches were merged into `main`, and zero paid APIs or real-model runs were executed.

## 2. Five Operational Production Surfaces

`axl --version` now advertises:

```text
axl 0.1.0 infija@1 exp04@1 exp05@1 exp07@1 arbol@1 core@1
```

All five surfaces reuse the single shared `lex -> parse -> infer -> lower -> axl::verify` pipeline with zero duplicated semantic logic:

| Surface | Alias | Key Surface Characteristics | Backward Compatibility & Isolation |
|---|---|---|---|
| `infija@1` | `infija` | Explicit typed signatures, infix precedence, `if`/`let`/`seq`, implicit final entry | 100% preserved (`T_SIGNATURE`, `L_TOKEN` on `?`, `;`, `@`) |
| `exp04@1` | `exp04` | Infix expressions + optional inferred signatures (`infer.rs`) | Rejects `?`, `;`, `@` with `L_TOKEN`; rejects unresolved types with `T_AMBIGUOUS` |
| `exp05@1` | `exp05` | Inferred signatures + compact `? :`, `id=init;body`, `a;b` | Rejects `@` with `L_TOKEN`; backward-compatible with functional `if`/`let`/`seq` |
| `exp07@1` | `exp07` | Two-pass arity discovery + parenthesis-free fixed-arity prefix (`let:x`, `neg`, `not`, direct user calls) | Contiguous `-42` vs binary `- a b`; missing (`P_EOF`) / excess (`P_TRAILING`) operand errors; local-var shadowing |
| `arbol@1` | `arbol` | Explicit S-expression tree `(op arg...)`, `(@fn arg...)`, `(let:x init body)` | `@` enabled only in `Arbol` lexer; exact arity enforcement (`P_ARITY`, `N_ARITY`); explicit or inferred signatures |

Unimplemented research notations (`prefija@1`, `posfija@1`, `filas@1`) continue returning exit `4` with `F_SURFACE`.

## 3. Cross-Surface Validation Evidence

Local host: Windows x86-64 MSVC, Rust/Cargo 1.100.1, Node v22.20.0.

| Verification Check | Observed Result |
|---|---|
| `cargo fmt --check` | Passed |
| `cargo clippy --locked --all-targets -- -D warnings` | Passed (0 warnings) |
| `cargo test --locked` | **47/47 tests passed** (23 core + 3 doc-tests + 3 CLI + 7 Phase 2A + 7 Phase 2B + 4 Phase 2C tests) |
| `cargo test --locked --release` | **47/47 tests passed** |
| Phase 0 `arbol@1` vs `infija@1` (`benchmarks/corpus.json`) | **6/6** byte-identical stdout and byte-identical canonical IR |
| Phase 1 5-surface canonical IR equivalence (`axl ir`) | **43/43** executable v0.1 tasks byte-identical across all 5 surfaces |
| Phase 1 5-surface vector execution (`axl invoke`) | **214/214** vectors (**1,070** total invocations) byte-identical across all 5 surfaces (`value`, `output`, `code`, `fuel_used`) |
| Exploratory future tasks (11 tasks) | Explicitly excluded / unmeasured (`null`); zero expectations altered |
| Seeded 5-surface differential & mutation suite (`surfaces_phase2c.rs`) | **256** seeded multi-construct programs identical across all 5 surfaces; **512** byte mutations on `Exp07`/`Arbol` with zero panics and valid UTF-8 spans |
| `node benchmarks/import-gemini.mjs --verify` | Passed (43 tasks x 5 surfaces, 214 vectors pinned to commit `3c3895f231695220b6272e8c91295807d2ce02c5`) |
| Executable examples | `examples/exp07_max.axl` (`9\n`), `examples/exp07_mutual.axl` (`true\n`), `examples/arbol_factorial.axl` (`120\n`), `examples/arbol_div_trace.axl` (`12\n4\n`) |

## 4. Benchmark Integration & Private Editing Runner

On the paired benchmark branch `gemini/phase-2c-benchmarks`:
- Executed `tools/benchmark/verify_axl_cli.py` against the compiled 5-surface `axl` executable across all five discovered surfaces (`43/43` tasks x `5` surfaces, `1,070/1,070` invocations passed, `43/43` 5-way canonical IR matches, `11/11` exploratory tasks explicitly unmeasured).
- Implemented `tools/benchmark/generation_framework/edit_runner.py` (private multi-function editing-task runner applying `localized_fn_replace`, `search_replace_hunk`, `unified_diff_hunk`, `exp10_structural_patch`, and `full_rewrite` edits onto base modules and evaluating the resulting programs against independent functional tests inside the isolated sandbox with out-of-repo holdout enforcement).

## 5. Constraints Maintained

- No definitive syntax selected; all five production surfaces remain experimental candidates for authorized Phase 2 generation/editing trials.
- No new semantic primitives, native compilation, MCP servers, paid API calls, or live LLM experiments.
