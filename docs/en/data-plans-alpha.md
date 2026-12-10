# Phase 5C — authorized file snapshots and editable data plans

[Español](../es/data-plans-alpha.md) · [exp17](exp17-alpha.md)

The standalone axl-data CLI supports explicit host-selected read-only file snapshots. Only trusted launch arguments grant access; stdin cannot supply paths or grant capabilities. Files are UTF-8 regular files, read once at startup in argument order, with handle IDs 1, 2, etc. No unsolicited data is emitted. Invalid startup arguments or files terminate the process. The host must choose trusted paths and protect the filesystem against concurrent replacement; this is not an OS sandbox, path confinement or protection against a hostile launcher.

~~~sh
cargo run --locked --bin axl-data -- --compact --read-json examples/data_records.json --read-csv examples/data_records.csv
~~~

CSV accepts comma separators, LF/CRLF, quoted fields, doubled quotes, quoted multiline content and an optional UTF-8 BOM. The first record is a unique nonempty header. Ragged rows and malformed quotes fail. Every cell is a string; exp17 I (legacy ints) explicitly converts an array of canonical decimal i64 strings. No floating-point inference.

~~~text
meta @2
page @2 0 1
@2;s "/amount";I;+
plan 0 @2;s "/amount";I;+
pi
pr 1
pm
pe 1 3 M
pr 2
pm
~~~

The sum is 200; after replacing the last stage, the maximum is 120. pm reports [evaluated stages,reused stages]: first [3,0], then [1,2].

| Command | Meaning |
|---|---|
| meta @ID | [kind, element/key/character count, serialized bytes] |
| page @ID OFFSET LIMIT | Zero-based array page, up to 100 items |
| plan REV @ID;STAGES | Create/replace one active plan; initial revision 0 |
| pi | [revision,input handle,ordered stage IDs] |
| ps ID | Inspect one stage's descriptive operation/arguments |
| pe REV ID STAGE | Replace stage, preserving its ID |
| pa REV ID STAGE | Insert before ID; ID 0 appends |
| pd REV ID | Delete stage |
| pr REV | Execute current revision |
| pv REV | Execute and retain output, returning a data handle |
| pm | Latest attempted run counters, or null |

Plan edits validate operation names, arity and existing resource bounds before committing. Runtime type/path/assertion errors are deliberately allowed in a plan so it can be repaired; errors identify the zero-based stage position, which pi maps to stable IDs. Edits require the current revision. Stage IDs and revisions are monotonically allocated in a session. Failed edits do not modify the plan. One active linear plan, not general data DAG or scalar IR integration.

The cache retains a contiguous successful prefix (up to 256 KiB serialized values); replacement/insertion/deletion invalidates from the affected position. Dropping the input handle or clearing values invalidates its cache and makes execution fail. There is no cross-process persistence or undo. Cached and uncached stages use the same pure native evaluator. Counters measure stages, not CPU time. Host file loading is available only in axl-data for now; the plan commands also work through axl-agent d17.

Existing 64 KiB value/request, 8,192 value-node, 32 stage and 256 KiB retained-store limits remain. CSV expansion counts toward the value limit. Page outputs remain bounded. The prefix cache is a separate 256 KiB serialized budget, not actual heap size. Full-file streaming, 100 MB files, arbitrary file paths, writes, directory traversal and network access are not implemented.
