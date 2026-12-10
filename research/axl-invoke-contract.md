# Coordinated CLI Contract Proposal: `axl invoke` (Codex <-> Gemini)

> **Status:** Interface proposal coordinated between Gemini (Benchmark Engineering) and Codex (Semantic Core & CLI). Does **not** modify `src/` or core semantics; the benchmark adapter in [verifiers.py](../tools/benchmark/generation_framework/verifiers.py) is pre-wired and remains dormant (`public_tests_passed = null`, `hidden_tests_passed = null`) until Codex implements `axl invoke`.

## Motivation

`docs/spec.md` defines `axl check`, `axl ir`, and `axl run` (which executes `main():unit` with empty inputs). To evaluate parameterized functions against hidden/procedural test vectors without rewriting candidate source files or embedding expected outputs inside untrusted candidate modules, the benchmark harness needs a deterministic invocation entry point.

## Proposed CLI Invocation

```text
axl invoke --surface <SURFACE> --function <NAME> --args-json <JSON_ARRAY> [--fuel <N>] [--depth <N>] [--output-bytes <N>] <FILE.axl>
```

- `--surface <SURFACE>`: Explicit experimental frontend selector (e.g., `infija`, `arbol`, `exp04_type_inferred`, `exp05_tokenizer_aware_ops`, `exp07_fixed_arity_prefix`).
- `--function <NAME>`: Nominal function identifier to invoke directly (bypassing `main()`).
- `--args-json <JSON_ARRAY>`: UTF-8 JSON array of positional argument values matching the function's verified parameter types (`int`, `bool`, `str`, `unit`).
- `--fuel`, `--depth`, `--output-bytes`: Optional overrides of the reference execution profile (`100_000` fuel, `256` frames, `1 MiB` stdout per `docs/spec.md`).
- `<FILE.axl>`: Path to candidate source file (read-only inside sandbox).

## Exit Codes

| Exit Code | Meaning |
|---:|---|
| `0` | Verified module executed cleanly (either normal return `"status": "ok"` OR deterministic runtime trap `"status": "trap"`). |
| `2` | Parse, resolution, type-check, or verifier failure (structured diagnostics emitted on `stderr`; `stdout` empty). |
| `3` | CLI usage, I/O, or `--args-json` arity/type mismatch error (`stderr` explains error; `stdout` empty). |

## Structured `stdout` JSON Observation Schema (`schema: 1`)

On exit code `0`, `axl invoke` emits **exactly one** single-line JSON object to `stdout`, with any `Print(...)` output captured inside the `"stdout"` string field so candidate output can never corrupt the oracle protocol:

```json
{
  "schema": 1,
  "status": "ok",
  "return_type": "int",
  "value": 120,
  "stdout": "",
  "trap": null,
  "fuel_used": 64
}
```

Example deterministic trap (`div_trace(9, 0)` preserving partial output before `R_ZERO`):

```json
{
  "schema": 1,
  "status": "trap",
  "return_type": null,
  "value": null,
  "stdout": "9\n",
  "trap": "R_ZERO",
  "fuel_used": 9
}
```

## Security & Oracle Separation Guarantees

- Expected outputs **never** pass to `axl invoke`; the trusted parent verifier compares `(return_type, value, stdout, trap)` against the held-out vector.
- `axl invoke` runs inside the isolated sandbox (`bwrap --unshare-all` + `prlimit` on Linux) with zero network, read-only `/work`, `RLIMIT_FSIZE=0`, and bounded output/wall-clock limits.
- Until `axl --help` advertises `invoke`, `verifiers.verify_axl` strictly reports `public_tests_passed = None` and `hidden_tests_passed = None`.
