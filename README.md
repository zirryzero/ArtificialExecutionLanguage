# AXL — Artificial Execution Language

[English](README.md) · [Español](README.es.md)

**Created and founded by [zirryzero](https://github.com/zirryzero) · 2026**

> AI-first programming language and execution engine for agent microtasks.

AXL is an open-source research project designed to reduce the total cost of generating, executing, inspecting and repairing programs with AI agents. Agents often create temporary Python scripts while solving larger tasks; a failed step may require another tool call, more context and a source edit or rewrite. AXL investigates a different workflow: compact generation, typed semantic representation, precise diagnostics and direct semantic repair.

Human readability is secondary. The goal is not obscurity or the shortest text at any cost, but fewer tokens, fewer unnecessary retries and less repeated computation at equal correctness. AXL programs execute without an AI model. The current interpreter is implemented in Rust; native compilation of AXL programs is future work.

## Project status

**0.1.0 — experimental research prototype.** The five frontends, typed IR, independent verifier, deterministic interpreter and CLI are available on main. Experimental session-local semantic edits, structural patches, the packed agent, pure-call caching and a separate native data pipeline are available. Disk persistence, first-class collection/JSON IR types, file/CSV primitives and MCP integration remain planned. The research corpus is not proof of superior real-model performance.

See [native data microtasks](docs/en/data-microtasks-alpha.md) and [experimental engines](docs/en/README.md#experimental-engines-and-data-library).

## Quick start

Install stable Rust with Cargo (edition 2024 support), then run:

~~~sh
git clone https://github.com/zirryzero/ArtificialExecutionLanguage.git
cd ArtificialExecutionLanguage
cargo build --locked --release --bin axl
cargo run --locked --bin axl -- --version
cargo run --locked --bin axl -- run --surface exp05@1 examples/exp05_factorial.axl
~~~

The example prints `120`.

~~~text
fact(n)=n<=1?1:n*fact(n-1)
print(fact(5))
~~~

Five interchangeable representations share the same semantics:

| Surface | Purpose |
|---|---|
| `infija@1` | Explicit function signatures |
| `exp04@1` | Monomorphic signature inference |
| `exp05@1` | Compact infix, ternary, binding and sequence |
| `exp07@1` | Fixed-arity prefix |
| `arbol@1` | Explicit S-expression tree |

## Current and intended workflow

Current: source → frontend → typed IR → independent verification → interpreter.

Experimental agent: compact source → revisioned node engine → local repair → verified execution → bounded pure-call reuse. Use `axl-agent` for these operations. `axl-data` provides separate bounded data pipelines. First-class data IR and broader incremental execution remain future work.

## Evidence

Phase 2C reports 47 automated Rust tests, 43 reference programs with identical canonical IR and 214 vectors per surface (1,070 invocations across five surfaces). The other 11 exploratory tasks are not executable under core@1. Static token counts and reference execution are distinct from actual LLM generation, repair and latency measurements.

[Phase 2C report](docs/phase-2c-report.md) · [Verification artifact](benchmarks/phase2c/axl_5surface_cli_verification.json)

## Documentation

- [Documentation index](docs/en/README.md)
- [Getting started and language reference](docs/en/guide.md)
- [Architecture and microtask vision](docs/en/architecture.md)
- [Research and benchmarks](docs/en/research.md)
- [Roadmap and contributing](docs/en/roadmap.md)

## Development

~~~sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo test --locked --release
~~~

Use pull requests and preserve the independent verifier and existing conformance tests. See the contribution guidance before proposing language or runtime changes.

## Author and license

AXL was conceived and founded by [zirryzero](https://github.com/zirryzero) in 2026. Contributions are credited to their contributors.

Copyright (c) 2026 zirryzero and AXL contributors. [MIT License](LICENSE).
