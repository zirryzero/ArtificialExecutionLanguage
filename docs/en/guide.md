# Getting started and language reference

[English](../en/guide.md) · [Español](../es/guide.md) · [Documentation](README.md) · [AXL](../../README.md)

## Build and run

Prerequisites: Git and stable Rust/Cargo with edition 2024 support. The core and CLI do not require Python, Node.js, a GPU or an AI model. Python and Node.js are used by the separate benchmark laboratory.

~~~sh
git clone https://github.com/zirryzero/ArtificialExecutionLanguage.git
cd ArtificialExecutionLanguage
cargo build --locked --release --bin axl
cargo run --locked --bin axl -- --version
cargo run --locked --bin axl -- run --surface exp05@1 examples/exp05_factorial.axl
~~~

On Linux/macOS the release binary is target/release/axl; on Windows it is target/release/axl.exe. The commands below use Cargo for portability.

## Five executable surfaces

Each example prints 120 for factorial(5). Select the exact surface revision with --surface. No definitive syntax has been chosen.

### infija@1

Explicit function signatures.

~~~text
fact(n:int):int=if(n<=1,1,n*fact(n-1))
print(fact(5))
~~~

### exp04@1

Monomorphic signature inference.

~~~text
fact(n)=if(n<=1,1,n*fact(n-1))
print(fact(5))
~~~

### exp05@1

Compact infix, ternary, binding and sequence.

~~~text
fact(n)=n<=1?1:n*fact(n-1)
print(fact(5))
~~~

### exp07@1

Fixed-arity prefix.

~~~text
fact(n)=if <= n 1 1 * n fact - n 1
print fact 5
~~~

### arbol@1

Explicit S-expression tree.

~~~text
fact(n:int):int=(if (<= n 1) 1 (* n (@fact (- n 1))))
main():unit=(print (@fact 5))
~~~

## Core semantics

A module contains named functions. Each function body is an expression; its value is the return value. An implicit final expression must be unit and becomes main():unit. Do not combine it with an explicit main. Forward calls and mutual recursion are supported.

| Type | Meaning |
|---|---|
| int | Checked signed 64-bit integer |
| bool | true / false |
| str | Immutable Unicode string |
| unit | No meaningful return value |

Infix operators: +, -, *, /, %, ==, !=, <, <=, >, >=, &&, || and unary - / !. Precedence follows the grammar; binary operators at a precedence level associate to the left. Logical conjunction and disjunction short-circuit. Equality accepts matching int, bool or str operands. Ordered comparison accepts integers. Division truncates toward zero; remainder follows that division. Overflow traps with R_OVERFLOW; division by zero traps with R_ZERO. MIN % -1 is zero. Strings compare exact Unicode scalar sequences without normalization.

Values are immutable. Function names are unique per module; parameters and local bindings are unique per function, including sibling branches. Inference is monomorphic, not generic. Annotate ambiguous signatures rather than expecting the compiler to guess.

### exp05@1

~~~text
tax(x)=v=x*19;v/100
print(tax(1000))
~~~

This returns an integer tax amount and prints 190. Compact binding is id=initializer;body. Compact sequencing a;b requires the first expression to return unit. Ternary syntax is condition?then:else, with lazy branches. Functional forms if(c,t,e), let(x,a,b), seq(a,b) also work.

Prefix uses let:x, neg, not, && and ||; tree syntax uses (let:x a b), (neg a), (not a) and (@fn args...). For full productions consult the [EBNF](../grammar.ebnf).

## CLI

~~~sh
cargo run --locked --bin axl -- check --surface exp05@1 examples/exp05_factorial.axl
cargo run --locked --bin axl -- ir --surface exp05@1 examples/exp05_factorial.axl
cargo run --locked --bin axl -- invoke --surface exp05@1 --function fact --args-json '[6]' examples/exp05_factorial.axl
~~~

| Command | Successful output |
|---|---|
| check | Empty stdout; verifies source |
| ir | Canonical IR JSON |
| run | Exact program output |
| invoke | JSON observation, including tagged result |
| --version | Package, surfaces and core revisions |

The invoke example returns an int tagged with decimal string 720. Invoke accepts a JSON array: booleans, strings, null and exact i64 integers. Portable integer argument:

~~~json
[{"int":"-9223372036854775808"}]
~~~

Wire schema 1 uses status, value, output, fuel_used and code. Integers and fuel in observations are decimal strings. Preserve integer precision when consuming the separate canonical IR export, which uses JSON integer numbers.

| Exit code | Meaning |
|---:|---|
| 0 | Success |
| 2 | Source rejected |
| 3 | Runtime trap or resource exhaustion |
| 4 | Host, CLI or configuration error |

Diagnostics use stable phase/code fields, optional half-open UTF-8 byte ranges and structured type information. Runtime traps preserve prior output.

## Resource limits

| Option | Default |
|---|---:|
| --max-source-bytes | 1,048,576 |
| --max-tokens | 100,000 |
| --max-depth | 32 (max 48) |
| --max-functions | 1,024 |
| --max-parameters | 128 |
| --max-nodes | 50,000 |
| --max-string-bytes | 65,536 |
| --max-diagnostic-bytes | 4,096 |
| --fuel | 100,000 |
| --max-frames | 256 |
| --max-output-bytes | 1,048,576 |

These language limits are not an OS sandbox. Use separate process, memory and time isolation for untrusted execution. Full details: [CLI contract](../benchmark-invocation.md).

## Rust API

~~~sh
cargo run --locked --example semantic
~~~

This example builds a typed program in Rust and prints 42. Function::push creates arena nodes; verify(Program) seals a VerifiedModule; run/invoke execute it with an explicit profile; canonical_json exports canonical IR; Diagnostic::to_json exports structured diagnostics.

[Rust example](../../examples/semantic.rs) · [Library](../../src/lib.rs) · [Core specification](../spec.md)
