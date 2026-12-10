# AXL Phase 1 — Experimental Syntax Representations

> **Status:** Research exploration only. All ten experimental representations below are strictly independent of AXL's semantic IR (`docs/spec.md`) and do **not** represent an approved or definitive language syntax.

## Design Methodology

Every representation in this study (`5` Phase 0 candidates + `9` Phase 1 full-program experimental candidates + `1` incremental patch format = `15` AXL surfaces, compared against `python` and `rust`) is rendered deterministically from a **single canonical semantic AST** in [axl_ir.py](../../tools/benchmark/axl_ir.py). This guarantees structural equivalence across representations and eliminates transcription drift.

All measurements below come from the **54-task Phase 1 fixed corpus** ([corpus_phase1.json](../../benchmarks/phase1/corpus_phase1.json), 43 `executable_v0_1` + 11 `exploratory_future`) across **9 official/verified tokenizers** (`7,776` source observations). No live LLM generation metrics are claimed here (`generation.* = null`).

## Catalog of Ten Phase 1 Experimental Representations

| ID | Variant | Feature Under Investigation | Example (`max` + entry) |
|---|---|---|---|
| `exp01` | `exp01_implicit_entry` | Implicit entry point (drops `main():unit=`) | `max(a:int,b:int):int=if(a>b,a,b)`<br>`print(max(4,9))` |
| `exp02` | `exp02_positional_args` | Positional parameters (`$0,$1,...`) without parameter names in headers | `max(int,int):int=if($0>$1,$0,$1)`<br>`print(max(4,9))` |
| `exp03` | `exp03_anonymous_locals` | Optional local identifiers via De Bruijn indices (`_0,_1,...`) | `weighted(a:int,b:int,c:int):int=let(a+b+c,_0*2+a*3-c)` |
| `exp04` | `exp04_type_inferred` | Monomorphic type inference omitting header `:type` annotations | `max(a,b)=if(a>b,a,b)`<br>`print(max(4,9))` |
| `exp05` | `exp05_tokenizer_aware_ops` | BPE-aligned compact operators (`c?t:e`, `;` seq, `x=v;b` let) + inferred types + implicit entry | `max(a,b)=a>b?a:b`<br>`print(max(4,9))` |
| `exp06` | `exp06_compact_fn_refs` | Compact indexed function IDs (`f0,f1,...`) with sidecar symbol table | `f0(a,b)=if(a>b,a,b)`<br>`print(f0(4,9))` |
| `exp07` | `exp07_fixed_arity_prefix` | Fixed-arity prefix without `@` sigil (pre-indexed arity table) + inferred types + implicit entry | `max(a,b)=if > a b a b`<br>`print max 4 9` |
| `exp08` | `exp08_semantic_graph` | Compact indexed SSA/DAG graph (`%0,%1`, `;` delimiter, pure CSE) replacing verbose `filas` | `max(a,b)=> a b;if %0 a b`<br>`max 4 9;print %0` |
| `exp09` | `exp09_context_dependent` | Combined encoding: implicit entry + arity header `f0/2=` + positional `$0` + De Bruijn `_0` + ternary `?:` | `f0/2=$0>$1?$0:$1`<br>`print(f0(4,9))` |
| `exp10` | `exp10_incremental_patch` | Structural semantic delta targeting nominal entity ID + AST path | `@p fn:calc /1/1 -> x+1` |

## Empirical Tokenization Results (54 Tasks, Full Programs with Entry)

| Representation | UTF-8 Bytes | `o200k` | `cl100k` | `p50k` | `Qwen2.5` | `DeepSeek-V3` | `StarCoder2` | `CodeLlama` | `Anthropic (v2)` | `Flan-T5 (SP)` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `infija` (Phase 0) | 5,429 | 2,252 | 2,242 | 3,023 | 2,316 | 2,357 | 2,954 | 3,033 | 2,887 | 3,503 |
| `arbol` (Phase 0) | 6,632 | 2,722 | 2,708 | 2,993 | 2,782 | 2,793 | 3,179 | 3,291 | 2,896 | 4,199 |
| `prefija` (Phase 0) | 5,750 | 2,395 | 2,381 | 2,609 | 2,455 | 2,467 | 2,803 | 2,872 | 2,524 | 3,499 |
| `posfija` (Phase 0) | 5,750 | 2,279 | 2,265 | 2,602 | 2,339 | 2,346 | 2,759 | 2,826 | 2,523 | 3,468 |
| `filas` (Phase 0) | 14,560 | 6,987 | 6,973 | 7,311 | 7,457 | 7,170 | 7,921 | 7,988 | 7,228 | 9,978 |
| `exp01_implicit_entry` | 4,781 | 2,036 | 2,026 | 2,807 | 2,100 | 2,141 | 2,738 | 2,817 | 2,671 | 3,233 |
| `exp02_positional_args` | 4,722 | 2,128 | 2,107 | 2,674 | 2,181 | 2,236 | 2,545 | 2,632 | 2,486 | 3,122 |
| `exp03_anonymous_locals` | 4,783 | 2,043 | 2,033 | 2,804 | 2,107 | 2,152 | 2,728 | 2,815 | 2,661 | 3,234 |
| `exp04_type_inferred` | 3,935 | 1,775 | 1,763 | 2,394 | 1,837 | 1,860 | 2,336 | 2,410 | 2,265 | 2,608 |
| **`exp05_tokenizer_aware_ops`** | **3,695** | **1,691** | **1,686** | 2,246 | **1,760** | **1,772** | 2,202 | 2,257 | 2,126 | 2,459 |
| `exp06_compact_fn_refs` | 3,279 | 1,780 | 1,771 | 2,316 | 1,845 | 1,817 | 2,304 | 2,346 | 2,237 | 2,529 |
| **`exp07_fixed_arity_prefix`** | **4,170** | 1,824 | 1,814 | **1,884** | 1,888 | 1,865 | **2,109** | **2,156** | **1,820** | 2,522 |
| `exp08_semantic_graph` | 5,136 | 2,659 | 2,672 | 2,870 | 2,762 | 2,789 | 3,020 | 3,123 | 2,723 | 3,684 |
| `exp09_context_dependent` | **3,074** | 1,881 | 1,863 | 2,195 | 1,937 | 1,944 | 2,119 | 2,175 | 2,073 | **2,304** |
| `python` (baseline) | 5,099 | 2,012 | 1,999 | 2,485 | 2,073 | 2,070 | 2,501 | 2,545 | 2,381 | 2,991 |
| `rust` (baseline) | 6,931 | 2,897 | 2,862 | 3,861 | 3,164 | 3,023 | 3,695 | 3,896 | 3,532 | 4,687 |

## Key Findings

1. **Shorter UTF-8 text does NOT imply fewer tokens (577 non-monotonic pairs on `o200k_base`).**
   - `exp09_context_dependent` is the **shortest representation in bytes** (`3,074 B`, 16.8% shorter than `exp05`'s `3,695 B`), yet costs **+190 MORE tokens** than `exp05` on `o200k_base` (`1,881` vs `1,691`), **+177 MORE** on `Qwen2.5-Coder`, and **+172 MORE** on `DeepSeek-V3`.
   - **Root cause #1 — Positional sigil splitting (`exp02`):** `$0`, `$1`, `$2` split into two tokens (`$` + digit) in 100k–200k BPE vocabularies, adding **+92 tokens** over `exp01` (`2,128` vs `2,036`) despite being 59 bytes shorter.
   - **Root cause #2 — Indexed function names (`exp06`):** `f0`, `f1` split into `f` + digit (2 tokens), whereas natural identifiers like `max`, `fact`, `fib`, `sign`, `grade`, `clamp`, `score`, `area` are single tokens in large vocabularies. Thus `exp06` cuts **656 UTF-8 bytes** vs `exp04` (`3,279` vs `3,935`) while actually **increasing** token count on `o200k_base` (`1,780` vs `1,775`) and `Qwen2.5-Coder` (`1,845` vs `1,837`).
   - **Root cause #3 — De Bruijn locals (`exp03`):** `_0` splits into `_` + `0` (2 tokens) vs single-token `x`/`s`/`m`/`h`, adding +7 tokens over `exp01` on `o200k_base`.

2. **Two distinct efficiency frontiers emerge by tokenizer vocabulary size:**
   - **Large modern BPE vocabularies (100k–200k: `o200k_base`, `cl100k_base`, `Qwen2.5-Coder`, `DeepSeek-V3`):** `exp05_tokenizer_aware_ops` wins every single one, beating Python by **14.4%–16.0%** and Rust by **41.1%–44.4%**. Close second is `exp04_type_inferred`, which beats Python by **10.1%–11.8%** and Rust by **38.4%–41.9%** while keeping standard `if(...)` / `let(...)` / `seq(...)` syntax.
   - **Smaller/code-legacy vocabularies (32k–65k: `p50k_base`, `StarCoder2`, `CodeLlama`, `Anthropic v2`):** `exp07_fixed_arity_prefix` wins every single one, beating Python by **15.3%–24.2%** and Rust by **42.9%–51.2%**, because eliminating parentheses and commas saves more tokens when punctuation pairs are not merged into single vocabulary entries.

3. **Compact Semantic Graph (`exp08`) vs Phase 0 `filas`:**
   - Replacing verbose named row keys (`filas`: `6,987` tokens on `o200k_base`) with compact indexed DAG nodes (`exp08`: `2,659` tokens) cuts graph representation cost by **61.9%**, bringing it slightly below `arbol` (`2,722`) and Rust (`2,897`), though still +57.2% above `exp05` for full-file emission.

4. **Incremental Patch (`exp10`) wins decisively on modification tasks:**
   - Across the 5 `semantic_modifications` tasks on `o200k_base`, `exp10_incremental_patch` requires **85 output tokens** vs `162` for AXL `infija` full rewrite (**-47.5%**), `137` for Python full rewrite (**-38.0%**), `211` for Rust full rewrite (**-59.7%**), and `481` for `filas` full rewrite (**-82.3%**).
   - Even localized single-function rewrites (`exp05` target function only = **70 tokens**) outperform full-file rewrites dramatically, suggesting that **localized nominal-ID function replacement + structural path patches** may outperform global row-key encoding (`filas`) without paying `filas`'s 3.1× full-program tax.
