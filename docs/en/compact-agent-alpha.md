# Compact agent alpha

[Español](../es/compact-agent-alpha.md) · [Node Engine](node-engine-alpha.md)

This experimental adapter implements a restricted, untyped subset of exp12-packed and the single-node exp15 patch payload. It does not add a production selector or change the existing five frontends. Build using Rust stable:

~~~sh
cargo build --locked --bin axl-agent
cargo run --locked --bin axl-agent -- examples/packed_repair.axl
~~~

Enter one command per line:

~~~text
v
r
i 2
p 0 4 3
r
q
~~~

Expected: the first run traps with R_ZERO at node 2; inspection shows divisor node 4; patch commits revision 1; second run prints 4 followed by LF in the JSON observation. No source is regenerated. The process retains its verified module until EOF or q.

## Packed grammar subset

Function headers are f/N=body (aliases f,g,h,j; N=0..5). Parameters are implicitly a,b,c,d,e in order. The final expression is a unit entry. The maximal-munch scanner recognizes signed decimal integers, strings, ASCII lowercase words, fixed operators, ? (if), p (print), and l:x (let). Ordinary local names are single lowercase letters excluding f,g,h,j,p. Separate adjacent words/numbers when required; - followed by a digit is a negative literal, not subtraction. Keep each body on one line. Supported words: true, false, unit, neg, not, seq. The existing exp07 parser handles arity, scope, types and diagnostics. Expanded byte/token limits also apply. Downstream spans address <packed-expanded>, not the original compact text. Ambiguous inference requires a different supported frontend; this subset does not support type annotations or arbitrary original function names.

## Single-session protocol

| Command | Meaning |
|---|---|
| v | Revision, protocol version, count |
| f NAME | Function root editing ID |
| i ID | Inspect one node and its child IDs |
| r | Execute current verified main |
| p REV ID PAYLOAD | Atomic literal or operator replacement; revision required |
| u REV | One-level rollback; revision required |
| q | End session |

Use JSON scalar literals for literal patches (including quoted strings), symbols for binary operators, neg/not for unary operators. IDs are session-scoped, never transferable. Revisions are decimal strings in responses. Commands require ASCII spaces between fields and are bounded to 64 KiB. The client must track the current revision and inspect the actual session IDs; IDs from a renamed external reference are not necessarily identical. The binary accepts one source file explicitly supplied by the caller. It exposes no other host effects. This is not an OS sandbox. The interpreter reruns the full program; no execution cache, network daemon or persistent storage exists. exp16's context reuse here means retaining the module and revision, not a new grammar or incremental execution.

## Evidence and limits

The prior ten-task experiment measured 263 versus 309 o200k_base source tokens (14.9% fewer) for packed versus exp05, excluding name maps, documentation and prompts. With external original-name mappings packed rose to 318 tokens. Ten compact single-node patch payloads measured 69 versus 310 full-source tokens (77.7% fewer); this excludes the actual inspection, error replies and other protocol framing. No live AI generation, latency superiority or full workflow savings have been established. Tests cover all ten measured packed source programs against renamed exp05, malformed inputs and repair/rollback. Existing public name mappings are not implemented by the packed adapter. CI must pass before integration.

Reproduce the source-token experiment from the repository root with `cd benchmarks`, `npm ci --ignore-scripts` and `node phase4c/measure.mjs`. The shared ten-case fixture is used by both the Rust tests and the tokenizer script. It also measures an exp05 control with the same renamed identifiers and actual `print` spelling. This helps separate alias effects from encoding effects. The test suite launches the real axl-agent process and checks JSONL repair across commands.
