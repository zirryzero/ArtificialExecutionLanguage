# Native data microtasks — Phase 5A alpha

[Español](../es/data-microtasks-alpha.md) · [Incremental engine](incremental-alpha.md)

AXL now has a separate experimental Rust data library, `axl-data@1-alpha`, using the existing serde_json dependency. It processes explicit JSON data, without generating a general-purpose script. It is callable through the standalone CLI or through the compact agent's `d` command (exp15@4-alpha).

~~~sh
cargo run --locked --bin axl-data
~~~

Enter one request per line, then close stdin. For the existing axl-agent process, prefix the same request with `d `.

~~~text
pipe [{"rows":[{"status":"ok","amount":120},{"status":"bad","amount":99},{"status":"ok","amount":80}]},[["get","/rows"],["filter","/status","ok"],["select","/amount"],["sum"]]]
~~~

Expected observation: `{"schema":1,"protocol":"axl-data@1-alpha","status":"ok","value":200}` (field order may differ). The input is supplied once; intermediate results remain in memory. A failure identifies its zero-based pipeline stage and returns no partial result.

## Native operations

All arguments are an explicit JSON array. Compact aliases and descriptive names are equivalent. Each operation takes its data argument first.

| Compact | Descriptive | Arguments |
|---|---|---|
| parse | json.parse | JSON text |
| stringify | json.stringify | value |
| get | json.get | value, JSON pointer |
| set | json.set | value, existing pointer, replacement |
| select | list.select | array, pointer relative to each item |
| filter | list.filter_eq | array, pointer, expected value |
| sort | list.sort | integer array, ascending |
| sum | list.sum | integer array, checked left-to-right addition |
| min | list.min | nonempty integer array |
| max | list.max | nonempty integer array |
| count | list.count | array |
| split | text.split | string, nonempty delimiter |
| join | text.join | string array, delimiter |
| replace | text.replace | string, nonempty literal needle, replacement |
| contains | text.contains | string, literal needle |
| length | text.length | string, counts Unicode scalar values |
| assert | assert.eq | value, expected value; returns input if equal |
| exists | assert.exists | value, pointer; returns input if present |
| pipe | — | initial value, stage arrays of [operation, extra arguments] |

The empty JSON pointer selects the root. Escapes ~0 and ~1 are supported. Missing paths are errors, distinct from a present null. Set replaces an existing value only. Select and filter reject missing fields; filter preserves input order. Equality is exact JSON value equality. Integer sums trap on i64 overflow even if a later term would cancel it. Empty sums return zero; empty min/max fail. No floats or arbitrary-precision arithmetic. JSON object duplicate keys use serde_json's last-value-wins behavior; use unique keys. Wire integers are exact JSON numbers, so clients must use lossless parsing beyond JavaScript's safe integer range. Text operations are literal, case-sensitive and do not normalize Unicode.

## Bounds and security

Requests and serialized values are limited to 64 KiB, JSON value count to 8,192, value nesting to 32 levels, pointers to 1,024 bytes and pipelines to 32 stages. The CLI line limit includes the line terminator. Amplifying text operations are checked while building output. These are language/API limits, not an OS sandbox. No file reads or writes, network, subprocesses, arbitrary predicates, CSV, general eval, or external effects are exposed. The library is separate from core@1: data values are not yet first-class IR values, pipeline stages have no persistent node IDs and do not use the scalar execution cache. Each request is independent. The agent's d command cannot mutate the code revision.

Tests cover native results, localized failures, exact integers, Unicode, limits, an actual axl-data subprocess and agent integration. This first slice does not establish token or latency savings against Python.
