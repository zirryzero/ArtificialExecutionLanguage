# Scalable packed and compact editing experiments

[Español](../es/scalable-exp-alpha.md)

exp12-packed@2 extends the original opt-in packed grammar. Four-digit indexed function aliases @0000 through @9999 map to canonical names f0000 through f9999. A header @0000/1=BODY declares one parameter. A call consumes exactly four digits after @; any subsequent digits begin an operand. The old f,g,h,j aliases still work. The optional exp13-style positional parameter tokens $0 through $4 map to implicit a through e; positions must be within the declared arity. $ consumes exactly one digit. Existing frontend limits remain, including 1,024 functions total (including main), 50,000 nodes, 32 default expression depth and five packed parameters. No module splitting or general graph-construction grammar.

Run:

~~~sh
cargo run --locked --bin axl-agent -- --packed2 examples/packed_indexed.axl
~~~

The new opt-in exp18@1-alpha compact editing commands use the x prefix in axl-agent:

| Command | Response |
|---|---|
| x v | =[protocol,revision,node count] |
| x i ID | =[id,type,kind,data,children] |
| x at NAME PATH | Same inspection by root-relative path |
| x find REV NAME JSON | =ID for a unique exact literal occurrence |
| x p REV ID PAYLOAD | ="new revision" |
| x pa REV NAME PATH PAYLOAD | Same literal/operator patch by path |
| x u REV | ="new revision" |

PATH is - for root or dot-separated zero-based child indexes, up to 48. Function names in this protocol are canonical, such as f0000. Type codes i/b/s/u mean int/bool/str/unit. Kind codes l/r/c/b/?/s/p/u/o mean literal/ref/call/binding/if/seq/print/unary/binary. Int data and revisions remain decimal strings. Errors use !CODE; ambiguous literal searches return !E_AMBIGUOUS and never pick a candidate. Search stays within one function and checks revision. Inspection reads current revision; all mutations delegate to the existing verifier and require a revision. Full diagnostic envelopes and structural patches remain available through original commands. No change to semantics, cache or resource policy.

The code-scale benchmark compares indexed and positional source against the previous corpus, and actual legacy inspection, unique-literal search and path patch exchanges. The direct-path case assumes a known path, whereas search assumes known function and old literal. No LLM generation, no arbitrary code compression, no claim of general superiority. Reproduce using the Semantic core corpus job.
