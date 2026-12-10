# Node Engine — experimental alpha

[Español](../es/node-engine-alpha.md) · [Architecture](architecture.md)

This milestone introduces an in-memory Rust editing API, not a new source syntax or agent server. It accepts a VerifiedModule from any current frontend and assigns session-scoped editing IDs in canonical preorder. IDs are separate from internal arena positions. They remain stable for the supported topology-preserving changes; persistence across sessions and insertion/deletion are not implemented.

## Lifecycle

1. Compile once and create EditSession.
2. Execute the borrowed verified module using its normal profile.
3. Translate a located diagnostic with diagnostic_node and inspect its children.
4. Apply a batch of literal or unary/binary operator replacements against the current revision.
5. The engine clones the verified IR, applies changes and fully verifies the candidate. If verification fails, neither revision nor module nor undo slot changes.
6. Execute the verified revision again. One-level rollback restores previous code and increments the revision, preventing old revision numbers from becoming valid again.

Run the example from the repository root:

~~~sh
cargo run --locked --example node_repair
~~~

Expected output:

~~~text
revision=0 code=R_ZERO node=2
revision=1 patched=4
4
~~~

The engine patches the divisor of 12/0 to 3 without regenerating source or invoking a parser. The existing interpreter performs a full new execution. The result is not a speed benchmark.

## Boundaries

- No shape changes, signature changes, new nodes, new functions, cross-session IDs, persistent storage, CLI patch protocol, cache or incremental execution.
- All patches preserve the declared node type and kind. Operator changes with incompatible types fail through the existing verifier. A valid edit can still introduce a runtime trap.
- The candidate is fully cloned and verified on each commit. A single previous module is retained. Memory/time usage therefore scales with the module, not only with patch size.
- Edited functions discard old source provenance; diagnostics still identify their semantic nodes. Rollback restores original provenance with the snapshot.
- Editing IDs are local to a session. A future protocol must enforce session ownership and carry revision context. Diagnostics must be associated with their emitting revision.
- No new core semantics or changes to canonical IR. Rollback restores code, not effects from earlier executions.
- Host applications remain responsible for resource bounds and OS isolation.

## Validation

Tests cover repair of R_ZERO, batch atomicity, stale revisions, invalid targets/types/kinds, duplicate targets, rollback, stable identities and all five source surfaces. CI is the release gate. This is an experimental first slice; subsequent work should add transaction-aware subtree replacement, resource budgets and a compact agent protocol before incremental execution.
