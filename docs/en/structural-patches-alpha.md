# Structural Patch Engine — alpha

[Español](../es/structural-patches-alpha.md) · [Compact agent](compact-agent-alpha.md)

The experimental exp15@2-alpha protocol extends the existing verified edit session with typed subtree replacement. It retains all exp15@1-alpha commands.

| Command | Meaning |
|---|---|
| rep REV ID EXPR | Replace the target with a typed fragment |
| ins REV ID EXPR | Wrap the target in a fresh expression; EXPR must retain @ID |
| del REV ID CHILD | Promote a direct child; its type must match the target |
| dep ID | Inspect ancestors and conservative transitive callers |

Fragments use whitespace-delimited prefix expressions. @ID retains an existing subtree; JSON scalar literals create fresh values; binary operators, neg/not, ? (if), s (seq), p (print) create fresh operators. Quoted strings preserve spaces. The protocol supports this restricted fragment grammar; the Rust API also accepts typed fresh nodes for calls, bindings and references. Only disjoint subtrees within the target may be retained; outside references, overlapping reuse, repeated nodes, cycles and malformed fragments fail. The full independent verifier checks lexical scope and types after every successful candidate construction.

Example: start axl-agent with a packed file containing `p/12 3`. Use:

~~~text
r
ins 0 2 * @2 2
r
dep 3
del 1 5 2
r
rep 2 2 + @3 @4
r
u 3
r
~~~

Expected outputs: 4, 8, 4, 15, 4 (in run observations). New nodes receive monotonically allocated session IDs; unchanged and explicitly retained subtrees preserve theirs. The replacement root may have a fresh ID. Removed IDs disappear from inspection; rollback restores original IDs but does not reuse IDs allocated in a committed discarded revision. A failed transaction does not advance revision or publish provisional IDs. Error diagnostics can include candidate arena positions; only the separate returned editing ID is usable, if present.

The core bounds a fragment to 1,024 nodes and successful structural edits to 50,000 live nodes. The protocol also limits fragment depth to 32 and commands to 64 KiB. This is not an OS sandbox. The current implementation clones, compacts and fully verifies the candidate; execution is a full rerun. Ancestors and callers are conservative dependency information, not a cache-invalidation or incremental-execution guarantee. No new effects, native compilation or on-disk persistence are added. The tests and CI are the validation gate.
