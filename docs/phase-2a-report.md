# Phase 2A · first executable frontend

## Delivery and base

Phase 1 PR #1 was integrated at `a2060e8` after the Windows, Linux and corpus checks passed. The Phase 2 branch starts at that merge. `axl-frontend` is a separate workspace crate with a public versioned frontend interface, a verified-module API and the `axl` executable. The semantic core under `src/` and its canonical schema retain their Phase 1 implementation.

`infija@1` accepts explicit signatures, lexical bindings and either an explicit `main` or a final unit expression. The lexer validates raw bytes, the parser builds a bounded surface tree, and normalization creates the entry declaration. A signature pass precedes lexical resolution and local type inference. Lowering attaches source byte ranges and submits the program to the independent verifier. Executable examples cover recursion, an implicit entry and a function that retains prior output on a trap. [Specification](spec.md) · [CLI and benchmark contract](benchmark-invocation.md)

## Validation evidence

Local host: Windows x86-64 MSVC, Rust/Cargo 1.100.1, Node v22.20.0.

| Check | Observation |
|---|---|
| `cargo fmt --check` | Passed |
| `cargo clippy --locked --all-targets -- -D warnings` | Passed |
| `cargo test --locked` and `cargo test --locked --release` | 36 tests passed per profile, including all 26 original semantic-core tests |
| Phase 0 infix corpus | 6/6 programs executed through `axl run` with exact expected stdout |
| Gemini executable v0.1 corpus | 43/43 infix programs passed `axl check --surface infija`; all 214 parameterized cases matched value, stdout, trap and process status through `axl invoke` |
| `node benchmarks/import-gemini.mjs --verify` | Pinned projection reproduced using original JSON integer tokens, including integers beyond binary64 precision |
| Differential checks | 256 seeded arithmetic programs matched independently constructed Rust IR and execution observations. One byte mutation per program exercised malformed input handling. |
| Directed checks | Exact fuel, left associativity, short-circuit and branch selection, UTF-8 provenance, partial output, recursion, limits, integer boundaries and malformed syntax |

GitHub Actions completed the PR matrix for implementation commit `2dac6ec`. The Windows and Ubuntu jobs passed formatting, strict Clippy, both workspace test profiles and the CLI example. The Linux corpus job reproduced the fixed benchmarks and verified the imported Gemini projection. The push workflow also passed. [PR run 48461327279](https://github.com/zirryzero/ArtificialExecutionLanguage/actions/runs/48461327279) · [Push run 48461235281](https://github.com/zirryzero/ArtificialExecutionLanguage/actions/runs/48461235281)

## Corpus accounting

The reference projection comes from Gemini's `3c3895f231695220b6272e8c91295807d2ce02c5`. The 214 vectors are public repository regressions, including expected traps. No executable v0.1 infix task was excluded. Eleven explicitly exploratory tasks belong to later semantics and received no execution score:

- String operations: `str_concat_join`, `str_length_classify`, `str_normalize_trim_lower`.
- Error abstractions: `err_result_chain`, `err_assert_precondition`.
- Collections: `coll_map_filter_squares`, `coll_filter_reduce_sum`, `coll_sort_topk`, `coll_group_aggregate`, `coll_zip_dot_product`, `coll_find_match_tier`.

[Gemini Phase 1 report](https://github.com/zirryzero/ArtificialExecutionLanguage/blob/3c3895f231695220b6272e8c91295807d2ce02c5/docs/research/phase-1-gemini-report.md)

## Interchange and remaining risks

| Candidate | Next implementation experiment |
|---|---|
| `exp04_type_inferred` | Add a signature-constraint pass and reject unresolved or conflicting types before verified lowering. |
| `exp05_tokenizer_aware_ops` | Normalize candidate operator spellings against reference trees and test per-tokenizer tradeoffs. |
| `exp07_fixed_arity_prefix` | Collect signatures before segmenting operands. Check arity errors and partial-program recovery. |
| `arbol` | Map explicit child lists to equivalent typed IR and verify canonical equality. |

The surface registry exposes `infija` and `infija@1`. The four roadmap selectors produce `F_SURFACE`. Source files use one definition per line and an optional final expression. The parser and lowering use bounded host recursion (maximum 48); the core uses its explicit continuations. Limits are per input/invocation and the benchmark harness supplies process isolation. The CLI validates a file per subprocess; Rust callers can compile once and invoke multiple vectors on the sealed module.

The contract is compatible with Gemini's existing `check --surface` command. Its separately versioned runner needs to call `invoke` to score generated solutions; this milestone measures the public reference programs. Private holdout accuracy, model retries, generation latency and a definitive syntax remain open.
