# exp17 — compact data protocol

[Español](../es/exp17-alpha.md) · [Native data microtasks](data-microtasks-alpha.md)

Select `cargo run --locked --bin axl-data -- --compact` explicitly. Default axl-data still accepts the original JSON-envelope protocol. In axl-agent, prefix individual compact commands with `d17 `; responses to those commands alone use compact framing. The Rust API is axl::data::compact::DataSession. The original Rust agent::command remains JSON-only.

One request per line. Success is = followed by one JSON value; failure is !CODE or !CODE:STAGE (zero-based). Use v to obtain ="exp17@1-alpha" once if needed. No metadata is repeated in successful observations. JSON integers remain exact i64; use a lossless JSON decoder.

~~~text
{"rows":[{"status":"ok","amount":120},{"status":"bad","amount":99},{"status":"ok","amount":80}]};g "/rows";f "/status","ok";s "/amount";+
~~~

Returns =200. Semicolons delimit stages outside JSON strings. Stage aliases are followed by ASCII space and comma-separated JSON arguments where needed. JSON quoting/escaping is unchanged. The existing Rust pipeline implements all operations; this is a wire adapter, not a second evaluator.

| Alias | Operation | Alias | Operation |
|---|---|---|---|
| g | get | t | set |
| j | parse | J | stringify |
| s | select | f | filter |
| o | sort | + | sum |
| m | min | M | max |
| # | count | x | split |
| k | join | r | replace |
| ? | contains | l | length |
| a | assert | e | exists |

## Retain data

~~~text
put [10,20,30]
@1;+
save @1;o
@2;#
drop 1
clear
~~~

Expected replies =1, =60, =2, =3, =null, =null. put stores a JSON value; save stores a successfully evaluated pipeline result instead of returning its contents. Both return a numeric u32 handle. @ID selects the immutable retained input. Evaluation never overwrites it. drop releases one handle, clear releases all. IDs are never recycled during the process lifetime. Failed requests allocate no new handle. No disk persistence, automatic caching, mutable pipeline IDs or effectful operations.

Limits: existing data bounds (64 KiB request and expanded logical pipeline, 8,192 values, depth 32, max 32 stages), up to 32 retained values and 256 KiB aggregate serialized data. Actual heap usage includes representation overhead. CLI line limit includes terminator and agent prefix. The store is independent of program revision and scalar cache. No OS sandbox.

## Reproduce the experiment

From the repository root, build the actual binary and run the pinned tokenizer benchmark:

~~~sh
cargo build --locked --release --bin axl-data
cd benchmarks
npm ci --ignore-scripts
AXL_DATA_BIN=../target/release/axl-data node phase5b/measure.mjs
~~~

Set the environment variable using PowerShell syntax on Windows. The 20 original valid fixtures are shared by Rust conformance tests and this benchmark. The script requires actual old/new native replies and runs the Python controls; it does not fabricate observations. Static token counts exclude startup guides, model inference, retries and transport framing. A separate shared-input example includes upload/acknowledgement costs. It does not establish general savings or latency superiority.
