# Incremental execution — Phase 4E alpha

[Español](../es/incremental-alpha.md) · [Structural patches](structural-patches-alpha.md)

The exp15@3-alpha agent adds opt-in incremental execution by memoizing successful, transitively pure function calls. This is function-granularity reuse, not arbitrary node-level incremental evaluation.

## Commands

Start the agent:

~~~sh
cargo run --locked --bin axl-agent -- examples/incremental.axl
~~~

~~~text
ri
ri
f f
i 1
p 0 3 4
ri
u 1
ri
c
q
~~~

The program prints 51 initially. Editing the multiplier in f changes the result to 71. Rollback restores 51. Independent h can remain cached through both edits. The ordinary r command still executes without memoization; ri includes cache statistics in its JSON observation. c clears the session cache without modifying the program revision. f and i inspect the relevant root and children; do not assume example IDs apply to another program.

## Guarantees and scope

- Exact typed arguments (int, bool, unit) and function identity address cache entries. String arguments/results and signatures above 128 arguments are not cached.
- Print makes a function and its transitive callers ineligible, including effects in untaken branches. Arguments are evaluated normally before a call can be reused.
- Only completed successful calls enter the cache. A successful pure subcall can be retained even if an enclosing call later traps.
- Exact canonical function bodies are compared at committed edits and rollback. Changed functions and their transitive callers are invalidated; unchanged independent calls are retained. No hash collision assumptions.
- Cached calls retain logical fuel cost and maximum relative call depth. If either budget would be exceeded, execute normally to preserve diagnostic location and prior output. No output is replayed from the cache.
- Each session holds at most 256 entries, using deterministic ordered eviction rather than LRU. No cross-session or disk persistence.
- Full independent module verification remains mandatory after edits. Metadata rebuild is whole-module work. No incremental verification, new primitives, or native AXL backend.

Metrics: hits/misses count eligible function lookup attempts; evaluated_nodes counts actual interpreter node entries; reused_nodes counts logical node entries avoided. Their sum equals the unchanged logical fuel_used. Entries reports cache occupancy. These are work counters, not elapsed time or model token savings. Caching can add overhead for small functions; latency must be measured separately.

The test suite compares full and cached outcomes, including resource diagnostics, recursion, effects, arguments, invalidation after scalar/structural edits, rollback, and bounded storage. CI must pass before integration.
