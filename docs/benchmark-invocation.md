# Benchmark contract · infija@1, exp04@1, exp05@1, exp07@1, arbol@1 · wire schema 1

Build with `cargo build --locked --release --bin axl`. Set `AXL_BIN` to the absolute executable path. Programs are UTF-8 bytes, with LF or CRLF. Discover supported surfaces from `axl --version` (currently `axl 0.1.0 infija@1 exp04@1 exp05@1 exp07@1 arbol@1 core@1`). Select `--surface infija@1`, `--surface exp04@1`, `--surface exp05@1`, `--surface exp07@1`, or `--surface arbol@1` to pin a revision. The aliases `infija`, `exp04`, `exp05`, `exp07`, and `arbol` currently select revision 1. Unimplemented surfaces (e.g. `prefija@1`, `posfija@1`, `filas@1`) return exit `4` with `F_SURFACE`.

| Command | Successful stdout | Failure |
|---|---|---|
| `axl check [--surface infija@1\|exp04@1\|exp05@1\|exp07@1\|arbol@1] file.axl` | Empty | One JSON diagnostic on stderr |
| `axl ir [--surface ...] file.axl` | Canonical semantic IR JSON and LF | One JSON diagnostic on stderr |
| `axl run [--surface ...] file.axl` | Exact AXL output bytes | Prior output on stdout, diagnostic on stderr |
| `axl invoke [--surface ...] --function NAME --args-json JSON file.axl` | One JSON observation and LF | Once invoked, observation on stdout and diagnostic on stderr. Argument decoding, file or compilation failures produce only stderr. |
| `axl --version` | Package, all supported surface revisions, and core revision | — |

Exit codes are 0 for success, 2 for source rejection (including `T_AMBIGUOUS` when monomorphic inference leaves an unresolved type and frontend resource limits), 3 for program traps or interpreter resource exhaustion, and 4 for command, host or configuration errors. A diagnostic has a stable `code` and `phase`. Frontend phases include `lex`, `parse`, `resolve` and `type`. Source spans are half-open byte ranges. Invalid UTF-8 refers to bytes in the original input. A size-limited diagnostic retains `schema`, `phase`, `code` and `truncated:true`.

## Scalar values

Arguments form a JSON array. JSON booleans, strings and null become `bool`, `str` and `unit`. An integer token in the i64 range is accepted directly. The portable representation is `{"int":"-9223372036854775808"}` with a canonical decimal string. Floats and exponents are rejected. Use decimal strings or arbitrary-precision integers from the moment the vector file is decoded. Converting through binary64 loses information before the CLI receives it.

For `examples/div_trace.axl`, invoking `div_trace` with `[9,0]` produces this observation, plus an `R_ZERO` diagnostic on stderr and exit 3.

~~~json
{"schema":1,"status":"error","value":null,"output":"9\n","fuel_used":"7","code":"R_ZERO"}
~~~

On success, `code` is null and `value` is a tagged object. Examples include `{"type":"int","value":"42"}` and `{"type":"unit","value":null}`. `fuel_used` is an unsigned decimal string. Output is the trace returned by the verified machine. JSON escaping preserves the exact LF bytes and Unicode content.

## Gemini runner integration

Gemini's `verify_axl` already runs `check --surface variant`. Keep its sandbox, timeouts and process-output limits for both commands. After a successful check of a supported variant, invoke the task's `entry_fn` **once per vector**. Use a fresh process per vector for CLI timing or reuse a verified module through Rust's `wire::invoke` for evaluation without process start-up. Keep these latency series separate.

~~~python
argv = [axl_bin, "invoke", "--surface", "infija@1",
        "--function", task["entry_fn"], "--args-json", json.dumps(vector["args"]),
        str(source_path)]
result = run_isolated_command(argv, cwd=source_path.parent, cfg=sandbox_cfg)
~~~

Python's integer-preserving JSON loader can supply the arguments. Check exit status, schema, tagged return type and value, `output` against `expected_stdout` (default empty), and `code` against `expected_trap` (default null). A unit return with expected output is a successful execution. For integer results convert the decimal string to a Python `int`. Score a split only after running all its applicable vectors. Unsupported surfaces, unavailable binaries and sandbox infrastructure failures need separate statuses from incorrect answers. No private holdout is included.

The source projection comes from Gemini commit `3c3895f231695220b6272e8c91295807d2ce02c5`. The data labelled `hidden_vectors` upstream are public repository regressions. With the commit available locally, run `node benchmarks/import-gemini.mjs --verify` from the repository root using Node 22.20.0. `cargo test --locked -p axl-frontend --test cli` exercises the committed projection against the actual binary offline. [Gemini verifier](https://github.com/zirryzero/ArtificialExecutionLanguage/blob/3c3895f231695220b6272e8c91295807d2ce02c5/tools/benchmark/generation_framework/verifiers.py)

## Limits

| Option | Default | Scope |
|---|---:|---|
| `--max-source-bytes` | 1 048 576 | File reader stops after limit + 1 bytes; library rejects oversized input before decoding. |
| `--max-tokens` | 100 000 | Token stream, including line breaks. |
| `--max-depth` | 32 | Both parser recursion and expression tree height. Hard maximum 48; expression root counts as one. |
| `--max-functions` | 1 024 | Includes synthesized entry. |
| `--max-parameters` | 128 | Each declared signature, user-function call and invocation argument array. Builtins use fixed arities. |
| `--max-nodes` | 50 000 | Expression occurrences across the module. Grouping and headers add zero. |
| `--max-string-bytes` | 65 536 | Decoded UTF-8 bytes per source literal, checked during scanning. |
| `--max-diagnostic-bytes` | 4 096 | Serialized diagnostic including LF. Minimum 128. |
| `--fuel` | 100 000 | Entered IR nodes per run/invocation. |
| `--max-frames` | 256 | Active interpreter frames, including the initial frame. |
| `--max-output-bytes` | 1 048 576 | AXL output trace, measured before JSON escaping. |

Additional fixed bounds are 256 ASCII bytes per identifier, 1 024 bytes per source label and 65 536 bytes per invocation JSON document. These budgets define language/tool limits. The benchmark harness retains responsibility for OS-level memory, process and time limits.
