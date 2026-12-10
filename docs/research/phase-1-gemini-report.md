# AXL — Phase 1 Research & Benchmark Engineering Report (Gemini)

- **Branch:** `gemini/phase-1-research` (independent Git worktree; `main` untouched)
- **Role:** Research, Benchmark, Tooling, and Independent Verification Engineer
- **Ownership compliance:** Zero modifications to `src/`, `Cargo.toml`, `docs/spec.md`, `docs/grammar.ebnf`, `docs/decisions.md`, or Phase 0 files (`benchmarks/corpus.json`, `benchmarks/results.json`, `benchmarks/measure.mjs`, `benchmarks/package*.json`).
- **Paid API calls executed:** `0` (`generation.* = null` in all empirical datasets; live LLM experiments remain `unexecuted_pending_approval`).

---

## Executive Summary

1. **Phase 0 independently verified (0 discrepancies):** All `126/126` recorded Phase 0 tokenization observations match official Python `tiktoken 0.14.0` identically; `6/6` Python and `6/6` Rust baselines execute to exact `expected_stdout`. The `o200k_base` implicit-entry-point result for `infija` is independently confirmed at **`124 -> 100` tokens** (`-24` tokens, `-19.35%`). We also report a BPE boundary asymmetry across representations: removing `main():unit=` saves `24` tokens on `infija`/`arbol`/`prefija`, `23` on `posfija` (`124 -> 101`), and only `18` on `filas` (`299 -> 281`) under `o200k_base` due to `=root` token merging.
2. **Expanded 54-task corpus with 100% verified cross-language parity:** Built `54` equivalent programming tasks (`43 executable_v0_1`, `11 exploratory_future`) across all `10` required categories with `250` public+hidden deterministic test vectors. Verified `250/250` Python pass, `250/250` Rust (`rustc --edition 2021`) pass, and `206/206` AXL 0.1 reference evaluator pass.
3. **Ten experimental representations evaluated across 9 tokenizers (`7,776` source observations):**
   - **Shorter UTF-8 text does NOT imply fewer tokens:** We detected **`577` non-monotonic pairs** on `o200k_base`. `exp09_context_dependent` is the shortest encoding in bytes (`3,074 B`), yet costs **+190 MORE tokens** than `exp05_tokenizer_aware_ops` (`3,695 B`, `1,691` vs `1,881` tokens on `o200k_base`) because `$0`/`f0`/`_0` split into 2 tokens in modern 100k–200k BPE vocabularies while natural single-letter/short identifiers are 1 token.
   - **Vocabulary-dependent efficiency split:** On all modern large-vocab tokenizers (`o200k_base`, `cl100k_base`, `Qwen2.5-Coder`, `DeepSeek-V3`), **`exp05_tokenizer_aware_ops`** ranks #1, beating Python by **`14.4%–16.0%`** and Rust by **`41.1%–44.4%`**, winning in **all 10 task categories**. On smaller 32k–65k tokenizers (`p50k_base`, `StarCoder2`, `CodeLlama`, `Anthropic legacy v2`), **`exp07_fixed_arity_prefix`** ranks #1, beating Python by **`15.3%–24.2%`**.
   - **No definitive syntax is selected:** Fixed-corpus tokenization provides a lower bound; Phase 2 live generation testing is required to measure first-attempt accuracy and retry cost.
4. **Incremental modification cost:** Across `5` semantic modification tasks on `o200k_base`, **`exp10_incremental_patch`** requires `85` output tokens vs `162` for AXL `infija` full rewrite (**`-47.5%`**), `137` for Python (**`-38.0%`**), `211` for Rust (**`-59.7%`**), and `481` for `filas` (**`-82.3%`**).
5. **Eleven high-level semantic primitive proposals:** Research proposals (`MAP`, `FILTER`, `REDUCE`, `SORT`, `GROUP`, `FIND`, `MATCH`, `RANGE`, `ZIP`, `AGGREGATE`, `ASSERT` — **not approved in core**) reduce AXL token count by **`66.6%`** (`643 -> 215` in typed `infija`; `643 -> 170` in `exp09`, **`-73.6%`**) vs manual recursive boilerplate, matching Python (`213`) and beating Rust (`348`) by **`38.2%–51.1%`**.
6. **Provider-independent generation benchmark framework:** Delivered complete multi-provider harness (`OpenAI`, `Gemini`, `Claude`, `Local OpenAI-compatible`, `SimulatedDryRunAdapter`), strict paid-API guardrails, training-familiarity control conditions (`C0`–`C3`), cold-vs-repeated context accounting, hidden-vector isolation, JSONL attempt ledger, and paired task-level bootstrap 95% CIs (`10,000` resamples).

---

## 1. Reproducible Commands Executed

All commands were executed inside the independent worktree `ArtificialExecutionLanguage-gemini-phase-1`:

```powershell
# 1. Verify Phase 0 artifacts untouched via original Node harness
Set-Location benchmarks
cmd /c "npm ci --ignore-scripts"
node measure.mjs --verify

# 2. Independent Phase 0 validation (Python tiktoken 0.14.0 + Python/Rust execution + implicit entry)
Set-Location ..\tools\benchmark
.\.venv\Scripts\python.exe verify_phase0.py

# 3. Build 54-task Phase 1 corpus + verify Python/Rust/AXL parity across 250 test vectors
.\.venv\Scripts\python.exe corpus_builder.py

# 4. Verify all 11 semantic primitive Python & Rust reference implementations
.\.venv\Scripts\python.exe primitives_lab.py

# 5. Run 9-provider tokenization lab (7,776 source observations + guides + edits + primitives)
.\.venv\Scripts\python.exe tokenization_lab.py

# 6. Generate unexecuted Phase 2 manifest + run zero-cost simulated harness dry-run
.\.venv\Scripts\python.exe generation_framework\runner.py --plan-only --dry-run-sim

# 7. Run automated Phase 1 pytest verification suite
.\.venv\Scripts\python.exe -m pytest -v test_phase1_suite.py

# 8. Verify Rust repository checks remain clean (src/ untouched)
Set-Location ..\..
cargo fmt --check
cargo clippy --all-targets -- -D warnings
cargo test
```

---

## 2. Independent Verification of Phase 0

Artifact: [phase0_verification.json](../../benchmarks/phase1/phase0_verification.json)

### 2.1 Tokenization & Execution Validation

- **Method:** Re-tokenized all `6 cases × 7 variants × 3 encodings = 126` observations using official Python `tiktoken 0.14.0` (independent of Phase 0's Node `js-tiktoken 1.0.21`), checked SHA-256 digests, UTF-8 byte lengths, exact decode round-trip, and executed all `6` Python and `6` Rust programs (`rustc --edition 2021`).
- **Result:** **`126/126` observations match `benchmarks/results.json` with `0` discrepancies.** `6/6` Python and `6/6` Rust baselines exit `0` and match `expected_stdout` byte-for-byte (including UTF-8 `"mañana\n"`, `"sí\n"`, and short-circuit avoidance of `10/0`).

| Encoding | `infija` | `arbol` | `prefija` | `posfija` | `filas` | `rust` | `python` | Matches Recorded |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `p50k_base` | 153 | 148 | 128 | 127 | 308 | 195 | 114 | Exact (0 diff) |
| `cl100k_base` | 125 | 151 | 133 | 125 | 300 | 145 | 101 | Exact (0 diff) |
| `o200k_base` | 124 | 150 | 132 | 124 | 299 | 146 | 100 | Exact (0 diff) |

### 2.2 Implicit-Entry-Point Experiment Reproduction

Stripping `(^|\n)main():unit=` from all 6 Phase 0 cases:

| Encoding | `infija` | `arbol` | `prefija` | `posfija` | `filas` |
|---|---:|---:|---:|---:|---:|
| `p50k_base` | `153 -> 129` (`-24`) | `148 -> 130` (`-18`) | `128 -> 104` (`-24`) | `127 -> 104` (`-23`) | `308 -> 284` (`-24`) |
| `cl100k_base` | `125 -> 101` (`-24`) | `151 -> 127` (`-24`) | `133 -> 109` (`-24`) | `125 -> 102` (`-23`) | `300 -> 282` (`-18`) |
| **`o200k_base`** | **`124 -> 100` (`-24`)** | `150 -> 126` (`-24`) | `132 -> 108` (`-24`) | `124 -> 101` (`-23`) | `299 -> 281` (`-18`) |

- **Claim verification (`o200k_base` `infija`):** Explicit = **`124`**, Implicit = **`100`** (`0` discrepancy vs reported `124 -> 100`), exactly matching Python's `100` tokens.
- **New boundary finding:** Even though removing `main():unit=` deletes identical `12` UTF-8 bytes per case across all five surfaces, BPE boundary merges cause non-uniform token savings: `posfija` saves `23` instead of `24` (because `="` merges in `literal`), `filas` saves only `18` under `cl100k_base`/`o200k_base` (because `=root` merges into one token across all 6 cases), and `arbol` saves only `18` under `p50k_base` (because `=(` merges).

---

## 3. Extended 54-Task Benchmark Corpus & Hidden Test Vectors

Artifacts: [corpus_phase1.json](../../benchmarks/phase1/corpus_phase1.json), [test_vectors.json](../../benchmarks/phase1/test_vectors.json), [corpus_verification.json](../../benchmarks/phase1/corpus_verification.json)

| Category | Tasks | `executable_v0_1` | `exploratory_future` | Representative Tasks |
|---|---:|---:|---:|---|
| `arithmetic` | 6 | 6 | 0 | `arith_precedence_linear`, `arith_manhattan_dist`, `arith_weighted_let` |
| `boolean_logic` | 5 | 5 | 0 | `bool_xor`, `bool_majority3`, `bool_leap_year` |
| `conditionals` | 5 | 5 | 0 | `cond_clamp`, `cond_median3`, `cond_triangle_kind` |
| `functions` | 5 | 5 | 0 | `fn_max3_composed`, `fn_compose_affine`, `fn_multi_print_trace` |
| `recursion` | 6 | 6 | 0 | `rec_factorial`, `rec_fibonacci`, `rec_mutual_even_odd` |
| `string_processing` | 5 | 2 | 3 | `str_exact_match_utf8`, `str_http_status_label`, `str_normalize_trim_lower` |
| `algorithmic_composition` | 6 | 6 | 0 | `algo_gcd_euclid`, `algo_fast_pow`, `algo_collatz_steps`, `algo_int_sqrt` |
| `error_handling` | 5 | 3 | 2 | `err_short_circuit_div0`, `err_safe_div_sentinel` (`i64::MIN / -1`), `err_partial_output_before_trap` |
| `collections_and_transformations` | 6 | 0 | 6 | `coll_map_filter_squares`, `coll_group_aggregate`, `coll_zip_dot_product`, `coll_find_match_tier` |
| `semantic_modifications` | 5 | 5 | 0 | `mod_precedence_subexpr`, `mod_signature_add_param`, `mod_swap_helper_body_only` |
| **Total** | **54** | **43** | **11** | **`250` deterministic vectors (`55` public, `195` hidden)** |

- **Cross-language execution parity:** `250/250` Python pass, `250/250` Rust (`rustc --edition 2021`) pass, `206/206` AXL v0.1 evaluator pass (plus all `10/10` base-program vectors for `semantic_modifications`).
- **Semantic fidelity note:** Because AXL and Rust specify 64-bit trunc-toward-zero division/remainder while Python `//`/`%` uses floor division, Python reference implementations require explicit truncation logic (`int(a/b)` or `tdiv` for `i64::MIN`) whenever negative dividends occur. This surfaces real semantic-specification cost in `error_handling` and `arithmetic`.

---

## 4. Multi-Provider Tokenization Lab & Experimental Representations

Artifacts: [tokenization_results.json](../../benchmarks/phase1/tokenization_results.json), [tokenization_summary.json](../../benchmarks/phase1/tokenization_summary.json), [experimental-representations.md](../../research/experimental-representations.md)

### 4.1 Tokenizer Provenance & Limitations

| Lab Key | Provider / Library | Tokenizer ID | Vocab | Algorithm | Exact Round-Trip (`1,838` texts) | Scope & Limitations |
|---|---|---|---:|---|---:|---|
| `openai_p50k_base` | OpenAI / `tiktoken 0.14.0` | `p50k_base` | 50,281 | Byte-BPE | 100.0% | Historical Codex/GPT-3 contrast; excludes chat tokens. |
| `openai_cl100k_base` | OpenAI / `tiktoken 0.14.0` | `cl100k_base` | 100,277 | Byte-BPE | 100.0% | Official GPT-4 / GPT-3.5; excludes chat tokens. |
| `openai_o200k_base` | OpenAI / `tiktoken 0.14.0` | `o200k_base` | 200,019 | Byte-BPE | 100.0% | Official GPT-4o / o1 / o3; excludes chat tokens. |
| `qwen2_5_coder` | Alibaba / `tokenizers 0.23.3` | `Qwen/Qwen2.5-Coder-7B-Instruct` | 151,665 | Byte-BPE | 100.0% | Official open-weight code model; excludes chat template. |
| `deepseek_v3` | DeepSeek / `tokenizers 0.23.3` | `deepseek-ai/DeepSeek-V3` | 128,815 | Byte-BPE | 100.0% | Official open-weight reasoning/code model; excludes template. |
| `starcoder2` | BigCode / `tokenizers 0.23.3` | `bigcode/starcoder2-7b` | 49,152 | Byte-BPE | 100.0% | Official code-specialized smaller-vocab tokenizer. |
| `codellama` | Meta / `tokenizers 0.23.3` | `codellama/CodeLlama-7b-hf` | 32,016 | SP-BPE | 100.0% | Official SentencePiece-BPE 32k code tokenizer. |
| `anthropic_legacy_claude2` | Anthropic / `@anthropic-ai/tokenizer 0.0.4` | `claude-v1-v2-legacy` | 65,000 | BPE+NFKC | 100.0% | **Legacy Claude 1/2 ONLY.** Does **NOT** represent Claude 3/3.5/4. |
| `google_flan_t5_sp` | Google / `tokenizers 0.23.3` | `google/flan-t5-base` | 32,100 | SP-Unigram | **20.89%** | **Open Flan-T5 Unigram baseline ONLY.** Does **NOT** represent proprietary Gemini 1.5/2.0/2.5 (256k SP); drops newlines/formatting on decode. |

> **Explicit disclaimer:** Proprietary tokenizers for Gemini 1.5/2.0/2.5 and Claude 3/3.5/4 are not publicly redistributed as local libraries; no proxy tokenizer in this lab is claimed to exactly match those proprietary models.

### 4.2 Full-Program Source Totals Across All 9 Tokenizers (54 Tasks)

| Variant | UTF-8 B | `o200k` | `cl100k` | `p50k` | `Qwen2.5` | `DeepSeek` | `StarCoder2` | `CodeLlama` | `Anth (v2)` | `Flan-T5` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `infija` | 5,429 | 2,252 | 2,242 | 3,023 | 2,316 | 2,357 | 2,954 | 3,033 | 2,887 | 3,503 |
| `arbol` | 6,632 | 2,722 | 2,708 | 2,993 | 2,782 | 2,793 | 3,179 | 3,291 | 2,896 | 4,199 |
| `prefija` | 5,750 | 2,395 | 2,381 | 2,609 | 2,455 | 2,467 | 2,803 | 2,872 | 2,524 | 3,499 |
| `posfija` | 5,750 | 2,279 | 2,265 | 2,602 | 2,339 | 2,346 | 2,759 | 2,826 | 2,523 | 3,468 |
| `filas` | 14,560 | 6,987 | 6,973 | 7,311 | 7,457 | 7,170 | 7,921 | 7,988 | 7,228 | 9,978 |
| `exp01_implicit_entry` | 4,781 | 2,036 | 2,026 | 2,807 | 2,100 | 2,141 | 2,738 | 2,817 | 2,671 | 3,233 |
| `exp02_positional_args` | 4,722 | 2,128 | 2,107 | 2,674 | 2,181 | 2,236 | 2,545 | 2,632 | 2,486 | 3,122 |
| `exp03_anonymous_locals` | 4,783 | 2,043 | 2,033 | 2,804 | 2,107 | 2,152 | 2,728 | 2,815 | 2,661 | 3,234 |
| `exp04_type_inferred` | 3,935 | 1,775 | 1,763 | 2,394 | 1,837 | 1,860 | 2,336 | 2,410 | 2,265 | 2,608 |
| **`exp05_tokenizer_aware_ops`** | **3,695** | **1,691** | **1,686** | 2,246 | **1,760** | **1,772** | 2,202 | 2,257 | 2,126 | 2,459 |
| `exp06_compact_fn_refs` | 3,279 | 1,780 | 1,771 | 2,316 | 1,845 | 1,817 | 2,304 | 2,346 | 2,237 | 2,529 |
| **`exp07_fixed_arity_prefix`** | **4,170** | 1,824 | 1,814 | **1,884** | 1,888 | 1,865 | **2,109** | **2,156** | **1,820** | 2,522 |
| `exp08_semantic_graph` | 5,136 | 2,659 | 2,672 | 2,870 | 2,762 | 2,789 | 3,020 | 3,123 | 2,723 | 3,684 |
| `exp09_context_dependent` | **3,074** | 1,881 | 1,863 | 2,195 | 1,937 | 1,944 | 2,119 | 2,175 | 2,073 | **2,304** |
| `python` | 5,099 | 2,012 | 1,999 | 2,485 | 2,073 | 2,070 | 2,501 | 2,545 | 2,381 | 2,991 |
| `rust` | 6,931 | 2,897 | 2,862 | 3,861 | 3,164 | 3,023 | 3,695 | 3,896 | 3,532 | 4,687 |

### 4.3 Token Savings by Task Category (`o200k_base`, Full Programs)

| Category (Tasks) | `infija` | `exp01` | `exp04` | `exp05` | `exp07` | `exp09` | `python` | `rust` | `exp05` vs `python` | `exp05` vs `rust` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `arithmetic` (6) | 209 | 185 | 157 | **155** | 170 | 171 | 182 | 287 | -14.8% | -46.0% |
| `boolean_logic` (5) | 165 | 145 | 123 | **123** | **123** | 135 | 145 | 200 | -15.2% | -38.5% |
| `conditionals` (5) | 264 | 244 | 223 | **203** | 219 | 237 | 247 | 335 | -17.8% | -39.4% |
| `functions` (5) | 217 | 197 | 161 | **157** | 163 | 182 | 185 | 283 | -15.1% | -44.5% |
| `recursion` (6) | 205 | 181 | 160 | **155** | 165 | 177 | 180 | 261 | -13.9% | -40.6% |
| `string_processing` (5) | 188 | 168 | 152 | **139** | 155 | 147 | 155 | 218 | -10.3% | -36.2% |
| `algorithmic_composition` (6) | 333 | 309 | 275 | **260** | 282 | 302 | 300 | 421 | -13.3% | -38.2% |
| `error_handling` (5) | 203 | 183 | 161 | **155** | 163 | 159 | 214 | 251 | **-27.6%** | -38.2% |
| `collections_and_transformations` (6) | 306 | 282 | 245 | **229** | 261 | 231 | 267 | 430 | -14.2% | -46.7% |
| `semantic_modifications` (5) | 162 | 142 | 118 | **115** | 123 | 140 | 137 | 211 | -16.1% | -45.5% |
| **Total (54)** | **2,252** | **2,036** | **1,775** | **1,691** | **1,824** | **1,881** | **2,012** | **2,897** | **-16.0%** | **-41.6%** |

- **Executable v0.1 (`43` tasks, `o200k_base`):** `exp05 = 1,316` vs `python = 1,586` (**`-17.0%`**) vs `rust = 2,231` (**`-41.0%`**) vs Phase 0 `infija = 1,746` (**`-24.6%`**).
- **Function-only (`fn_only`, `54` tasks, `o200k_base`):** `exp05 = 1,192` vs `python = 1,497` (**`-20.4%`**) vs `rust = 1,972` (**`-39.6%`**) vs `infija = 1,546` (**`-22.9%`**).

### 4.4 Representation Overhead Decomposition & Incremental Modification Cost (`o200k_base`)

- **Entry-point overhead (`source - fn_only` in `infija`):** `706` tokens (`31.35%` of total corpus tokens; `216` tokens strictly from `main():unit=` headers, `490` from driver calls).
- **Header type-annotation overhead (`exp01 - exp04`):** `261` tokens (`12.8%` of `exp01`).
- **Ternary & `;` sequencing savings (`exp04 - exp05`):** `84` additional tokens.
- **Anti-patterns on 100k–200k BPE:** Positional args `$0/$1` (`exp02`) **add +92 tokens**, De Bruijn `_0` (`exp03`) **adds +7 tokens**, and numeric function IDs `f0/f1` (`exp06`) **add +5 tokens** despite cutting hundreds of bytes.
- **Incremental modification cost (`5` edit tasks, `o200k_base`):**
  - Full-program rewrite: `infija = 162`, `python = 137`, `rust = 211`, `filas = 481`, `exp05 = 115`.
  - Localized target-function-only rewrite: `infija = 95`, `python = 91`, `rust = 122`, `exp05 = 70`.
  - **`exp10_incremental_patch` structural delta:** **`85` tokens** (**`-47.5%`** vs `infija` full rewrite, **`-38.0%`** vs Python full rewrite, **`-59.7%`** vs Rust full rewrite), with a `60`-token patch guide amortized across edits.
  - On Phase 0's `3*4 -> 3*(4+1)` example (`o200k_base`), `filas` row patch (`12` tokens) beats `mod_infija` (`14`), but pays `30` base input tokens vs `infija`'s `12` base input tokens.

---

## 5. High-Level Semantic Primitive Proposals

Full technical specification: [semantic-primitives-proposals.md](../../research/semantic-primitives-proposals.md) and [semantic_primitives.json](../../research/semantic_primitives.json) (`Python 23/23`, `Rust 23/23` verified).

- Across all 11 primitives (`MAP`, `FILTER`, `REDUCE`, `SORT`, `GROUP`, `FIND`, `MATCH`, `RANGE`, `ZIP`, `AGGREGATE`, `ASSERT`), `o200k_base` totals are:
  - **AXL manual recursive boilerplate:** `643` tokens
  - **AXL `infija` primitives:** **`215` tokens** (`-66.6%` vs manual)
  - **AXL `exp09` primitives:** **`170` tokens** (`-73.6%` vs manual, `-20.2%` vs Python, `-51.1%` vs Rust)
  - **Python reference:** `213` tokens
  - **Rust reference:** `348` tokens
- Largest single wins over conventional languages: `GROUP` (`22` vs Python `34`, Rust `64`) and `MATCH` (`27` vs Python `40`, Rust `32`).

---

## 6. Provider-Independent Generation Benchmark Framework

Full design: [generation-benchmark-design.md](../../research/generation-benchmark-design.md) · Code: [tools/benchmark/generation_framework/](../../tools/benchmark/generation_framework/)

- **Implemented & tested:** Frozen manifest schema, JSONL attempt ledger, dual paid-API safety guardrail (`PaidApiBlockedError`), `py_compile`/Python & `rustc`/Rust & `AXL_BIN` verifier hooks, strict hidden-vector exclusion from repair prompts, paired task-level bootstrap 95% CIs (`10,000` resamples), and four familiarity-control conditions (`C0`–`C3`).
- **Simulated dry-run (`simulated_dry_run`, zero real LLM calls):** Validated end-to-end over `12` tasks × `7` variants × `2` context modes (`cold_context` and `repeated_context`), exercising attempt-1 fault injection, diagnostic feedback loops, and bootstrap ratio CIs. Latency and USD cost remain strictly `null`.
- **Unexecuted Phase 2 plan:** Frozen in [phase2_unexecuted_manifest.json](../../benchmarks/phase1/generation_framework/phase2_unexecuted_manifest.json) targeting `openai:gpt-4o`, `google:gemini-2.5-pro`, `anthropic:claude-sonnet`, and `local:qwen2.5-coder` pending Codex's `axl` CLI and explicit budget sign-off.

---

## 7. Research Limitations

1. **Fixed-corpus tokenization is NOT generation cost:** All Phase 1 token numbers assume an oracle emits syntactically and semantically valid programs on the first try. Real LLMs have massive pretraining familiarity with Python and Rust and zero exposure to AXL; extra retries in AXL can erase a 16% per-attempt token lead.
2. **Cold-context guide tax:** AXL's syntax guide costs `41–97` input tokens vs Python/Rust's `29`. On `exp05`, break-even vs Python requires **`2.4` tasks** (assuming equal accuracy); on `exp04`, **`5.9` tasks**; on `infija`, AXL never breaks even vs Python on single-shot output alone.
3. **Proprietary tokenizer opacity:** `anthropic_legacy_claude2` covers Claude 1/2 only, and `google_flan_t5_sp` is an open 32k Unigram baseline with `20.89%` round-trip fidelity (stripping newlines). Neither represents proprietary Claude 3+ or Gemini 1.5/2.0/2.5 tokenizers.
4. **Exploratory tasks (`11/54`):** Collection and extended string tasks cannot yet execute in AXL 0.1 and await future type-system decisions (`list<T>`, `Option<T>`, closures).
5. **Small edit programs:** Our `5` `semantic_modifications` tasks contain 1–2 functions (`15–40` tokens). The relative advantage of localized entity editing and `exp10_incremental_patch` should grow substantially on larger multi-function modules (`10+` functions), which should be added in Phase 2.

---

## 8. Prioritized Recommendations for Lead Architect & Project Director

| Priority | Recommendation | Evidence | Target Owner |
|---|---|---|---|
| **P0** | **Adopt implicit entry point (optional `main():unit=`) in surface revision r1.** | Saves `19.35%` in Phase 0 (`124 -> 100`) and `216` header tokens across Phase 1 without changing IR semantics (`docs/spec.md` can synthesize `main():unit` in frontend normalization). | ChatGPT (ADR) -> Codex |
| **P0** | **Do NOT adopt sigil-indexed names (`$0`, `f0`, `_0`) for modern BPE models.** | Proven counter-productive on `o200k_base`, `cl100k_base`, `Qwen2.5`, and `DeepSeek-V3` (`+92` tokens for `$0`, `+5` for `f0`, `+190` for `exp09` vs `exp05`), while harming model familiarity. | ChatGPT (ADR) |
| **P1** | **Promote `exp04_type_inferred`, `exp05_tokenizer_aware_ops`, and `exp07_fixed_arity_prefix` into Phase 2 live generation trials alongside Phase 0 `infija` and `arbol`.** | `exp05` beats Python by `14.4%–16.0%` and Rust by `41.1%–44.4%` across all 4 modern large-vocab tokenizers (break-even `2.4` tasks vs Python); `exp07` wins all 4 smaller-vocab tokenizers (`-15.3%` to `-24.2%` vs Python). Keep `filas` deprecated for full-file emission (`3.1×` tax) in favor of localized nominal-ID patching (`exp10`). | ChatGPT + Gemini |
| **P1** | **Prioritize `ASSERT` and scalar-literal `MATCH` as the first semantic primitives post-0.1.** | `ASSERT` requires very low complexity (1 IR node, `R_ASSERT`, zero collection types); `MATCH` immediately beats Python (`27` vs `40`) and Rust (`32`) on dispatch tasks and prevents non-exhaustive branch bugs. Defer `MAP`/`FILTER`/`REDUCE`/`GROUP` until `list<T>` and `Option<T>` are ratified. | ChatGPT (Spec 0.2) |
| **P2** | **Execute Phase 2 zero-cost local pilot first (`Qwen2.5-Coder` via `LocalOpenAICompatibleAdapter`) once Codex's `axl check`/`axl run` lands.** | Validates real retry rates, familiarity-control condition `C1`/`C2`, and `AXL_BIN` integration before spending API budget on GPT/Gemini/Claude. | Codex + Gemini |

---

## 9. Files Created on `gemini/phase-1-research`

All created files strictly adhere to Section 8 ownership boundaries (`benchmarks/`, `research/`, `docs/research/`, `tools/benchmark/`):

- **Benchmarks (`benchmarks/phase1/`):**
  - `benchmarks/phase1/phase0_verification.json`
  - `benchmarks/phase1/corpus_phase1.json`
  - `benchmarks/phase1/test_vectors.json`
  - `benchmarks/phase1/corpus_verification.json`
  - `benchmarks/phase1/tokenization_results.json`
  - `benchmarks/phase1/tokenization_summary.json`
  - `benchmarks/phase1/generation_framework/phase2_unexecuted_manifest.json`
  - `benchmarks/phase1/generation_framework/dryrun_simulated_ledger.jsonl`
  - `benchmarks/phase1/generation_framework/dryrun_simulated_summary.json`
- **Research (`research/`):**
  - `research/experimental-representations.md`
  - `research/semantic-primitives-proposals.md`
  - `research/semantic_primitives.json`
  - `research/generation-benchmark-design.md`
- **Report (`docs/research/`):**
  - `docs/research/phase-1-gemini-report.md`
- **Tooling (`tools/benchmark/`):**
  - `tools/benchmark/.gitignore`
  - `tools/benchmark/package.json`
  - `tools/benchmark/package-lock.json`
  - `tools/benchmark/anthropic_worker.mjs`
  - `tools/benchmark/verify_phase0.py`
  - `tools/benchmark/axl_ir.py`
  - `tools/benchmark/corpus_builder.py`
  - `tools/benchmark/primitives_lab.py`
  - `tools/benchmark/tokenization_lab.py`
  - `tools/benchmark/test_phase1_suite.py`
  - `tools/benchmark/generation_framework/__init__.py`
  - `tools/benchmark/generation_framework/schemas.py`
  - `tools/benchmark/generation_framework/providers.py`
  - `tools/benchmark/generation_framework/verifiers.py`
  - `tools/benchmark/generation_framework/metrics.py`
  - `tools/benchmark/generation_framework/runner.py`
