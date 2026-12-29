# Roadmap and contributing

[English](../en/roadmap.md) · [Español](../es/roadmap.md) · [Documentation](README.md) · [AXL](../../README.md)

## Priorities

The roadmap below incorporates the founder's AI-agent microtask and direct-repair vision. It is a proposed prioritization, not a release commitment. Historical phase reports and original experimental thresholds are preserved.

| Milestone | Status | Acceptance focus |
|---|---|---|
| Core and five surfaces | Implemented | Verified deterministic semantics and cross-surface equivalence |
| [Local AI pilot](live-pilot.md) | Ready to run, no results | Real generation, comparable guides, measured metrics and approved isolation |
| Radical representations | Proposed | Compare exp11–exp16 against existing baselines without selecting by bytes alone |
| Node Engine | Experimental (alpha), no disk persistence | Persistent IDs, atomic revisioned patches, stale rejection, no regressions |
| Microtask Runtime | Experimental (alpha), partial | Session isolation, correct invalidation, safe reuse of pure work |
| Native primitives | Experimental (alpha), outside the core | Typed collections, text, JSON/CSV and capability-scoped file operations |
| Agent integration | Proposed | Compact protocol, SDK/API and possible MCP adapter |
| End-to-end microtask benchmarks | Proposed | Compare full workflows with strong Python and Rust controls |
| Native compilation | Proposed | Demonstrate benefit including compile cost and semantics equivalence |

Research ambitions: investigate 50% less generation tokens, 90% less modification tokens, 80% less retrieved context and 50% less total latency, together with full identity preservation of unaffected nodes. These are aspirational targets, not measured outcomes, and must not replace preregistered confirmatory criteria or justify lower correctness.

## Contributing

AXL was conceived and founded by [zirryzero](https://github.com/zirryzero). Contributions are welcome under the repository's MIT license. Discuss substantial semantic, protocol or security changes before implementation. Use separate branches and pull requests targeting main; preserve branch protection. Do not merge without the project owner's approval.

For compiler changes, document semantics and compatibility, add positive and negative tests, preserve canonical equivalence across supported surfaces and run the following checks:

~~~sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo test --locked --release
~~~

For research changes, keep measured, simulated, exploratory and unexecuted data separate. Pin dependencies and inputs; do not modify expected outputs merely to make a test pass. Keep private holdouts, credentials and user files out of Git. Run untrusted candidates only in the approved isolation environment. Ask for explicit approval before paid APIs or live experiments.

For documentation changes, update the English and Spanish counterparts together. Keep code snippets, identifiers, command names and numeric evidence consistent. Distinguish implemented behavior from future proposals. Preserve historical reports and link to the normative specification rather than silently changing it.

[Architecture decisions](../decisions.md) · [MIT License](../../LICENSE)
