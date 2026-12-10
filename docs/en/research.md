# Research and benchmarks

[English](../en/research.md) · [Español](../es/research.md) · [Documentation](README.md) · [AXL](../../README.md)

## What is measured today

The public Phase 1 corpus contains 54 tasks, of which 43 execute on core@1 and 11 require future semantics. The historical tokenizer experiment measures 16 representations with nine tokenizer implementations (some historical or proxy tokenizers, not current proprietary models). The Phase 2C reference artifact reports 214 vectors on each of five surfaces, 1,070 successful invocations and 43 canonical IR matches. These numbers describe reference code and conformance, not AI performance.

| Representation | o200k_base | Qwen2.5-Coder |
|---|---:|---:|
| exp05 | 1,316 | 1,376 |
| exp04 | 1,370 | 1,424 |
| exp07 | 1,404 | 1,460 |
| infija | 1,746 | 1,802 |
| Python | 1,795 | 1,861 |
| arbol | 2,134 | 2,185 |
| Rust | 2,231 | 2,474 |

Source: totals_executable_v0_1 in the Phase 1 tokenization summary, restricted to 43 supported tasks. exp05 uses about 26.7% fewer reference source tokens than Python and 41.0% fewer than Rust under o200k_base. This excludes instructions, prompt framing, reasoning, repairs and execution. Corrected Python references include exact truncating division. Do not extrapolate static counts to cost or latency of an actual agent.

[Tokenization data](../../benchmarks/phase1/tokenization_summary.json) · [Five-surface artifact](../../benchmarks/phase2c/axl_5surface_cli_verification.json) · [Historical research report](../research/phase-1-gemini-report.md)

## Reproduction

Run the Rust suite from the repository root. The projection test exercises the actual CLI, not a mock.

~~~sh
cargo test --locked -p axl-frontend --test cli
cargo test --locked --release
cargo build --locked --release --bin axl
~~~

For the Python/Node research harness, use its pinned dependencies and setup guide. On Linux, untrusted live generated code requires approved bubblewrap/prlimit isolation. Windows Job Objects alone are not approved for untrusted live execution. No paid or live model runs are authorized by these docs.

[Benchmark tooling setup](../../tools/benchmark/README.md) · [Experimental design](../../research/generation-benchmark-design.md)

## Next experiment

Start with a controlled local-model smoke test, then a public exploratory pilot, before confirmatory private tasks. At the documentation baseline, Phase 3A preparation is separate from main and no real-model result has been established. Freeze model revision, quantization, prompt guides, corpus, compiler, decoding, seeds and schedule; verify actual runtime settings. Count input/output tokens, reasoning when separately reported (without double counting), cache usage, all retries, tool calls, verification/execution latency and correctness. Unavailable values remain null. Compare cold and repeated contexts only when cache behavior is controlled. Deterministic repetitions are not independent samples.

## Agent microtask evaluation

Test complete workflows, not just single factorial functions: structured data transformations, extraction, validation and several repairs. File/JSON/CSV operations remain exploratory until implemented. Include equivalent Python full regeneration, localized editing and AST-based editing, Rust controls when applicable, and AXL full generation, function replacement, direct node patches and incremental execution as those become available.

Use independent functional tests and confidential holdouts stored outside the public repository. Compare matched tasks and budgets; include documentation overhead, patch metadata, context retrieval, failed attempts and infrastructure errors. The primary outcome is total measured tokens and end-to-end time per correctly solved task, alongside first-attempt and final success rates. Publish denominators, uncertainty and limitations.

[Holdout protocol](../../research/holdout-evaluation-protocol.md) · [Original evaluation criteria](../plan.md)
