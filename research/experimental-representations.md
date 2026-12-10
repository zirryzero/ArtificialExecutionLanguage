# AXL Phase 1B — Experimental Syntax Representations

> **Status & Architectural Decisions (Phase 1B):**
> - **Promoted experimental frontend candidates (for Phase 2 live generation trials):** `exp05_tokenizer_aware_ops`, `exp04_type_inferred`, and `exp07_fixed_arity_prefix` (alongside Phase 0 `infija` and `arbol` controls).
> - **Approved frontend feature:** Implicit entry points (frontend normalization synthesizing `main():unit` without altering semantic IR).
> - **Rejected as mandatory syntax:** Numeric or sigil-based identifiers (`$0`, `f0`, `_0` from `exp02`, `exp03`, `exp06`, `exp09`).
> - **No definitive syntax selected:** Final selection awaits Phase 2 live model generation trials measuring accuracy, retries, and total completion cost.

## Methodology & Round-Trip Validation (P1 #7)

All representations are rendered from a shared canonical AST ([axl_ir.py](../../tools/benchmark/axl_ir.py)), **and** all 5 Phase 0 candidates (`infija`, `arbol`, `prefija`, `posfija`, `filas`) plus all 3 promoted Phase 1 candidates (`exp04`, `exp05`, `exp07`) are independently **parsed back and lowered to a canonical AST** by [roundtrip_validator.py](../../tools/benchmark/roundtrip_validator.py).

- **Round-trip catch & fix:** Initial Phase 1B round-trip parsing caught `15` structural associativity mismatches across `3` tasks (`algo_fast_pow`, `cond_triangle_kind`, `str_exact_match_utf8`) where right-nested AST nodes were emitted without parentheses in `infija` and re-parsed left-associatively. After fixing `_render_infix_expr` to parenthesize right-nested equal-precedence binary nodes and normalizing those 3 ASTs, **all `43 × 8 = 344` independent parses achieve `0` AST mismatches** ([roundtrip_validation.json](../../benchmarks/phase1/roundtrip_validation.json)).
- **Remaining production gate:** Full production round-trip equivalence (`parse -> lower -> type-check -> verify -> canonical IR`) remains gated on Codex's Rust frontends in `src/`.

## Phase 1B Empirical Source-Output Token Totals (54 Tasks, Full Programs with Entry)

> **Phase 1A -> Phase 1B Delta Note (P1 #6 & #13):** Replacing floating-point `int(a/b)` with exact arbitrary-precision `tdiv(a,b)` in Python references (to match AXL/Rust `i64` trunc-toward-zero semantics on $> 2^{53}$ inputs) increased Python's `o200k_base` source total from **`2,012`** (archived Phase 1A snapshot: [phase1a_tokenization_summary.json](../../benchmarks/phase1/archive/phase1a_tokenization_summary.json)) to **`2,288`** (`+276` tokens). Both baselines are reported transparently. **Note:** These figures measure fixed-corpus `source_output_tokens` only (`reasoning_tokens = null`, `retry_tokens = null`, `tokens_per_solved_task = null`).

| Representation | Status | UTF-8 B | `o200k` | `cl100k` | `p50k` | `Qwen2.5` | `DeepSeek` | `StarCoder2` | `CodeLlama` | `Anth (v2)` | `Flan-T5` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `infija` | Phase 0 control | 5,429 | 2,252 | 2,242 | 3,023 | 2,316 | 2,357 | 2,954 | 3,033 | 2,887 | 3,503 |
| `arbol` | Phase 0 control | 6,632 | 2,723 | 2,709 | 2,992 | 2,783 | 2,792 | 3,180 | 3,290 | 2,897 | 4,199 |
| `prefija` | Phase 0 | 5,750 | 2,395 | 2,381 | 2,609 | 2,455 | 2,467 | 2,803 | 2,872 | 2,524 | 3,499 |
| `posfija` | Phase 0 | 5,750 | 2,279 | 2,265 | 2,602 | 2,339 | 2,346 | 2,759 | 2,826 | 2,523 | 3,468 |
| `filas` | Phase 0 | 14,560 | 6,987 | 6,973 | 7,311 | 7,457 | 7,170 | 7,921 | 7,988 | 7,228 | 9,978 |
| `exp01_implicit_entry` | Approved feature | 4,781 | 2,036 | 2,026 | 2,807 | 2,100 | 2,141 | 2,738 | 2,817 | 2,671 | 3,233 |
| `exp02_positional_args` | Rejected (mandatory) | 4,722 | 2,128 | 2,107 | 2,674 | 2,181 | 2,236 | 2,545 | 2,632 | 2,486 | 3,122 |
| `exp03_anonymous_locals` | Rejected (mandatory) | 4,783 | 2,043 | 2,033 | 2,804 | 2,107 | 2,152 | 2,728 | 2,815 | 2,661 | 3,234 |
| **`exp04_type_inferred`** | **Promoted candidate** | 3,935 | 1,775 | 1,763 | 2,394 | 1,837 | 1,860 | 2,336 | 2,410 | 2,265 | 2,608 |
| **`exp05_tokenizer_aware_ops`** | **Promoted candidate** | **3,695** | **1,691** | **1,686** | 2,246 | **1,760** | **1,772** | 2,202 | 2,257 | 2,126 | 2,459 |
| `exp06_compact_fn_refs` | Rejected (mandatory) | 3,279 | 1,780 | 1,771 | 2,316 | 1,845 | 1,817 | 2,304 | 2,346 | 2,237 | 2,529 |
| **`exp07_fixed_arity_prefix`** | **Promoted candidate** | 4,170 | 1,824 | 1,814 | **1,884** | 1,888 | 1,865 | **2,109** | **2,156** | **1,820** | 2,522 |
| `exp08_semantic_graph` | Research only | 5,142 | 2,663 | 2,676 | 2,874 | 2,766 | 2,793 | 3,024 | 3,127 | 2,727 | 3,690 |
| `exp09_context_dependent` | Rejected (mandatory) | **3,074** | 1,881 | 1,863 | 2,195 | 1,937 | 1,944 | 2,119 | 2,175 | 2,073 | **2,304** |
| `python` (Phase 1B exact `tdiv`) | Baseline | 5,744 | 2,288 | 2,275 | 2,863 | 2,361 | 2,348 | 2,854 | 2,915 | 2,723 | 3,432 |
| `python` (Phase 1A approx `int(a/b)`) | Archived baseline | 5,099 | 2,012 | 1,999 | 2,485 | 2,073 | 2,070 | 2,501 | 2,545 | 2,381 | 2,991 |
| `rust` | Baseline | 6,931 | 2,897 | 2,862 | 3,861 | 3,164 | 3,023 | 3,695 | 3,896 | 3,532 | 4,687 |

## Matched-Context Edit Comparison (`5` Modification Tasks, `o200k_base`)

Comparing structural patches (`exp10`) against localized textual edits under **identical base function-only input context + edit instruction + format guide**:

| Base Language | Strategy | Base + Instr Input | Format Guide | Output Tokens | Cold Total (5 tasks) | Repeated-Cached Total |
|---|---|---:|---:|---:|---:|---:|
| **`exp05`** | **`localized_fn_replace`** | **160** | **15** | **70** | **305** | **245** |
| `exp04` | `localized_fn_replace` | 161 | 15 | 75 | 311 | 251 |
| `exp07` | `localized_fn_replace` | 170 | 15 | 81 | 326 | 266 |
| `infija` | `localized_fn_replace` | 183 | 15 | 95 | 353 | 293 |
| `exp05` | `exp10_structural_patch` | 160 | 60 | 85 | 545 | 305 |
| `infija` | `exp10_structural_patch` | 183 | 60 | 85 | 568 | 328 |
| `python` | `localized_fn_replace` | 213 | 15 | 105 | 393 | 333 |
| `rust` | `localized_fn_replace` | 214 | 15 | 122 | 411 | 351 |
| `exp05` | `search_replace_hunk` | 160 | 27 | 150 | 445 | 337 |
| `python` | `search_replace_hunk` | 213 | 27 | 189 | 537 | 429 |
| `rust` | `search_replace_hunk` | 214 | 27 | 245 | 594 | 486 |
| `exp05` | `unified_diff_hunk` | 160 | 26 | 176 | 466 | 362 |
| `python` | `unified_diff_hunk` | 213 | 26 | 213 | 556 | 452 |
| `rust` | `unified_diff_hunk` | 214 | 26 | 275 | 619 | 515 |

**Key takeaway:** Under equivalent context conditions on small (1–2 function) modules, **localized nominal-ID function replacement** (`exp05`: `70` output, `305` cold, `245` repeated) beats **both** structural AST path patches (`exp10`: `85` output, `545` cold, `305` repeated due to its `60`-token patch guide) **and** line-oriented `search_replace` / `unified_diff` hunks (which repeat unchanged tokens on modified lines). Structural path patches should therefore be re-evaluated on larger multi-block functions in Phase 2 rather than assumed universally superior.
