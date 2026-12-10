# exp19–exp24 bounded prototypes

[Español](../es/exp19-24-alpha.md)

- exp19: JSON [count,start,step,argument,body] expands a bounded repeated exp05 expression family with {i} and {k}, then uses the normal verifier. Fixed f0000 names and balanced sum of calls. Up to 1023 helpers; normal expanded source budgets. Not a general macro language.
- exp20: axl-stream CSV_PATH, host grants one read-only file; queries ["sum","status","ok","amount"], min/max or count (three fields). Native streaming, strict UTF-8 CSV, 1 billion bytes per scan, 64 KiB record, 256 columns, checked sequential i64 aggregate. Rewinds open file per request; host must prevent concurrent changes. No OS sandbox or general streaming pipeline. Benchmark through 100 MB, not 1 GB; no RSS measurement.
- exp21: pinned js-tiktoken selection among already generated equivalent sources, three tokenizers; source cost only. No live-model inference or candidate generation.
- exp22: ModuleSet Rust API, up to 64 named graph units, revision-checked transactional static relink of all units, global names and shared aggregate limits. No independent compilation, module ABI or stable IDs across relinks.
- exp23: S/C/L/H aliases for conditional sum/count/min/max, fused pure JSON aggregates. Same successful outputs as equivalent pipelines; invalid-input error ordering can differ.
- exp24: x ctx REV ID DEPTH COUNT, bounded breadth-first compact context rows, depth 0..8, 1..64 nodes, 4096-byte reply with truncation flag. Explicit scope, not automatic model-based relevance.

No new Rust dependencies or core semantics. See the Spanish specification for more detailed contracts and benchmark caveats.
