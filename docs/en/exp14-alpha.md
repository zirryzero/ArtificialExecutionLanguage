# exp14 — direct typed graph construction

[Español](../es/exp14-alpha.md)

The experimental exp14@1-alpha frontend builds the actual typed semantic IR directly, without the text parser or type inference. Each nonblank line is a JSON function record: [name, parameters, result type, root index, node rows]. Parameters are [name,type]. A node row is [type,opcode,...operands]. Its zero-based position is its construction index, local to that function. Forward edges are permitted. All identifiers are ASCII identifiers (up to 256 bytes). Types: i (int), b (bool), s (str), u (unit).

~~~text
["main",[],"u",3,[["i","l",12],["i","l",3],["i","/",0,1],["u","p",2]]]
~~~

This prints 4. Node operands use exact JSON integers, booleans, strings or null for literals. For other operations, operands are node indexes except named bindings and callees.

| Opcode | Operands |
|---|---|
| l | literal scalar |
| r | binding name |
| c | function name, zero or more argument indexes |
| b | binding name, initializer index, body index |
| ? | condition, true branch, false branch |
| s | first, second |
| p | printable child |
| neg, not | child |
| + - * / % == != < <= > >= && or logical double vertical bar | two child indexes |

The logical OR opcode is the two ASCII vertical bars. All core@1 operations are represented. Type tags are required, including each node's result. An explicit main with zero parameters and unit result is mandatory. The independent core verifier rejects missing references, repeated children, cycles, orphan nodes, invalid scopes/signatures and incorrect types. Despite the graph name, the current core represents expression occurrence trees plus a function-call graph, not unrestricted shared-node DAGs. Table indexes are not stable edit IDs; the EditSession allocates those separately. No provenance/source spans are synthesized.

~~~sh
cargo run --locked --bin axl-agent -- --graph examples/graph_factorial.axl
cargo run --locked --bin axl -- run --surface exp14@1-alpha examples/graph_factorial.axl
~~~

The agent accepts the existing exp15 and exp18 repair commands on graph-loaded modules. The old reference surface list remains unchanged for existing benchmark contracts; exp14 is an explicit experimental selector.

Default limits remain 1 MiB source, 100,000 JSON lexical tokens (punctuation and complete scalars), 1,024 functions, 128 parameters/call arguments, 50,000 nodes, depth 32 (max 48), 64 KiB strings. JSON parsing has its own nesting guard. Logical depth is checked iteratively. The large-code benchmark uses an explicitly increased 300,000 lexical-token limit for graph tables only, reported in the results, since explicit edges cost more lexical tokens than compact source. This is not a relaxation of the defaults. No additional dependencies or changes to core semantics.

Code-scale now compares all five reference surfaces, original packed where applicable, indexed packed, positional packed, graph tables, Python and Rust; actual compilation/execution and canonical equivalence are checked before and after an edit. These are deterministic synthetic programs, not live-model generation trials.
