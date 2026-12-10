# Production CLI Integration Notes: `axl invoke` (`infija@1`, wire schema 1)

> **Status:** Adopted in [verifiers.py](../tools/benchmark/generation_framework/verifiers.py) and verified live against Codex's Phase 2A executable (`origin/codex/phase-2-frontend`, commit `1470756`). Authoritative contract lives in Codex's `docs/benchmark-invocation.md` (PR #2). Does **not** modify `src/` or core semantics.

## Authoritative Production Contract Summary

Build Codex's reference CLI with `cargo build --locked --release --bin axl` and point `AXL_BIN` to the absolute executable path.

### Capability & Surface Discovery (`axl --version`)

- Probe `[axl_bin, "--version"]` (exit `0`, e.g. `axl 0.1.0 infija@1 core@1`).
- Never rely on `--help` (unsupported; exits `4` with `C_USAGE`).
- Pin `--surface infija@1` for the reference `infija` surface.
- Surfaces not advertised by `--version` (e.g., `exp05_tokenizer_aware_ops`, `exp04_type_inferred`, `exp07_fixed_arity_prefix`, `arbol`) return `outcome_category = "unsupported_surface"` with all boolean pass flags `null` (never misclassified as incorrect programs).

### Invocation

```text
axl check --surface infija@1 <FILE.axl>
axl invoke --surface infija@1 --function <NAME> --args-json <JSON_ARRAY> <FILE.axl>
```

- Portable exact `i64` argument encoding: `{"int": "-9223372036854775808"}` (canonical decimal string, zero binary64 precision loss); booleans, strings, and `null` map natively.
- Fresh isolated sandbox process per vector (`run_isolated_command`).

### Exit Codes

| Exit Code | Meaning | Verifier Classification |
|---:|---|---|
| `0` | Success (`status: "ok"`, `code: null`, tagged `value`, `output`, `fuel_used`) | Oracle compares exact `(value.type, value.value, output)` -> `passed` or `incorrect_program` |
| `2` | Source rejection (`lex`, `parse`, `resolve`, `type`, or frontend limit; JSON diagnostic on stderr) | `syntax_or_semantic_error` (`syntax_valid=False` for `lex`/`parse`, `True` for `resolve`/`type`; `semantic_valid=False`) |
| `3` | Runtime trap or interpreter resource exhaustion (`status: "error"`, `value: null`, `output`, `code`, `fuel_used` on stdout + diagnostic on stderr) | Oracle compares exact `(code, output)` -> `passed` (expected trap) or `incorrect_program` |
| `4` | Command, host, configuration, or argument-decoding error (stderr only) | `infrastructure_error` (`public_tests_passed=null`, `hidden_tests_passed=null`; `unmeasured` on `C_USAGE`) |

### Wire Schema 1 Observations (`stdout`)

Success (exit `0`):

```json
{"schema":1,"status":"ok","value":{"type":"int","value":"42"},"output":"","fuel_used":"12","code":null}
```

Unit return (exit `0`):

```json
{"schema":1,"status":"ok","value":{"type":"unit","value":null},"output":"12\n4\n","fuel_used":"9","code":null}
```

Deterministic runtime trap with preserved prior output (`div_trace(9, 0)`, exit `3`):

```json
{"schema":1,"status":"error","value":null,"output":"9\n","fuel_used":"7","code":"R_ZERO"}
```

## Verified Results Against Codex `1470756`

Recorded in [axl_cli_verification.json](../benchmarks/phase1/axl_cli_verification.json) via [verify_axl_cli.py](../tools/benchmark/verify_axl_cli.py):

- `axl --version`: `axl 0.1.0 infija@1 core@1`
- `executable_v0_1` reference suite (`infija@1`): **43/43 tasks**, **214/214 public regression vectors passed**, **20,679** total fuel
- Negative & contract probes: **8/8 passed** (`--help` exit `4` `C_USAGE`, incorrect program `incorrect_program`, parse error exit `2` `P_EOF`, type error exit `2` `T_MISMATCH`, implicit entry on `infija@1`, unsupported surface `exp05_tokenizer_aware_ops` -> `unsupported_surface` with `null` flags, exploratory task -> `unsupported_surface`, unknown function -> exit `4` `H_FUNCTION`).
