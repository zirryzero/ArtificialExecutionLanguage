"""
AXL Phase 1 Multi-Provider Tokenization Lab.

Measures across 9 official/verified tokenizers from diverse model families:
  1. openai_p50k_base          (tiktoken 0.14.0, BPE 50k, historical code contrast)
  2. openai_cl100k_base        (tiktoken 0.14.0, BPE 100k, GPT-4 / GPT-3.5)
  3. openai_o200k_base         (tiktoken 0.14.0, BPE 200k, GPT-4o / o1 / o3)
  4. qwen2_5_coder             (Qwen/Qwen2.5-Coder-7B-Instruct, HF tokenizers, BPE 151k)
  5. deepseek_v3               (deepseek-ai/DeepSeek-V3, HF tokenizers, BPE 128k)
  6. starcoder2                (bigcode/starcoder2-7b, HF tokenizers, BPE 49k)
  7. codellama                 (codellama/CodeLlama-7b-hf, HF tokenizers, SP-BPE 32k)
  8. anthropic_legacy_claude2  (@anthropic-ai/tokenizer 0.0.4, legacy Claude 1/2 ONLY)
  9. google_flan_t5_sp         (google/flan-t5-base, Google open SP-Unigram 32k ONLY)

Measurements:
- Source tokens (full standalone with entry + fn_only) across 54 tasks x 16 representations
- Executable v0.1 (43 tasks) vs Exploratory future (11 tasks) breakdown
- Token savings by all 10 task categories
- Specification & instructional guide tokens + cold-context vs repeated-context break-even
- Representation overhead decomposition (entry, types, identifiers, delimiters)
- Bytes-vs-tokens non-monotonicity audit
- Incremental modification cost (full rewrite vs body-only vs exp10_incremental_patch)
- All 11 semantic primitive proposals tokenization cost

Outputs:
- benchmarks/phase1/tokenization_results.json
- benchmarks/phase1/tokenization_summary.json
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import tiktoken
import tokenizers
from tokenizers import Tokenizer

REPO_ROOT = Path(__file__).resolve().parents[2]
CORPUS_PATH = REPO_ROOT / "benchmarks" / "phase1" / "corpus_phase1.json"
PRIMITIVES_PATH = REPO_ROOT / "research" / "semantic_primitives.json"
ANTHROPIC_WORKER = Path(__file__).resolve().parent / "anthropic_worker.mjs"
OUT_FULL = REPO_ROOT / "benchmarks" / "phase1" / "tokenization_results.json"
OUT_SUMMARY = REPO_ROOT / "benchmarks" / "phase1" / "tokenization_summary.json"


# Minimal, information-equivalent specification / syntax guides taught in cold-context prompts
SPEC_GUIDES: dict[str, str] = {
    "infija": (
        "AXL-infija: Functions `name(p:type,...):ret=expr` separated by LF. Entry `main():unit=expr`. "
        "Types: int,bool,str,unit. Ops: +,-,*,/,%,==,!=,<,<=,>,>=,&&,||, unary -/!, print(x), "
        "if(c,t,e), seq(a,b), let(x,init,body). Example: max(a:int,b:int):int=if(a>b,a,b)"
    ),
    "arbol": (
        "AXL-arbol: Functions `name(p:type,...):ret=expr` separated by LF. Entry `main():unit=expr`. "
        "S-expr nodes `(op a b)` with ops +,-,*,/,%,==,!=,<,<=,>,>=,&&,||,neg,not,print,if,seq,let:x,@fn. "
        "Example: max(a:int,b:int):int=(if (> a b) a b)"
    ),
    "prefija": (
        "AXL-prefija: Functions `name(p:type,...):ret=expr` separated by LF. Entry `main():unit=expr`. "
        "Space-separated fixed-arity prefix (no parens): op args..., let:x init body, @fn args. "
        "Example: max(a:int,b:int):int=if > a b a b"
    ),
    "posfija": (
        "AXL-posfija: Functions `name(p:type,...):ret=expr` separated by LF. Entry `main():unit=expr`. "
        "Space-separated stack postfix building an AST lazily: args... op, init body let:x, args @fn. "
        "Example: max(a:int,b:int):int=a b > a b if"
    ),
    "filas": (
        "AXL-filas: Functions `name(p:type,...):ret=root | key op child...` separated by LF. "
        "Each row defines a unique node key; single parent per row, acyclic tree. "
        "Example: max(a:int,b:int):int=root | root if c t e | c > a b | t a | e b"
    ),
    "exp01_implicit_entry": (
        "AXL-exp01: Same as AXL-infija except top-level entry expression omits `main():unit=`. "
        "Functions `name(p:type,...):ret=expr`, ops +,-,*,/,%,==,!=,<,<=,>,>=,&&,||,if(c,t,e),seq(a,b),let(x,v,b). "
        "Example: max(a:int,b:int):int=if(a>b,a,b)\\nprint(max(4,9))"
    ),
    "exp02_positional_args": (
        "AXL-exp02: Implicit entry + positional parameters `$0,$1,...` in bodies; signatures list types only `name(t0,t1):ret=expr`. "
        "Ops match AXL-infija. Example: max(int,int):int=if($0>$1,$0,$1)"
    ),
    "exp03_anonymous_locals": (
        "AXL-exp03: Implicit entry + anonymous `let(init,body)` with De Bruijn locals `_0` (innermost), `_1` (next). "
        "Signatures `name(p:type):ret=expr`. Example: f(a:int):int=let(a+1,_0*2)"
    ),
    "exp04_type_inferred": (
        "AXL-exp04: Implicit entry + monomorphic type inference omitting `:type` in headers: `name(p1,p2)=expr`. "
        "Static checking infers types from literals/ops/calls. Example: max(a,b)=if(a>b,a,b)"
    ),
    "exp05_tokenizer_aware_ops": (
        "AXL-exp05: Implicit entry + inferred types + compact ternary `c?t:e`, `;` sequencing, `x=v;b` let binding. "
        "Example: max(a,b)=a>b?a:b"
    ),
    "exp06_compact_fn_refs": (
        "AXL-exp06: Implicit entry + inferred types + indexed function IDs `f0,f1,...` mapped in sidecar table. "
        "Example: f0(a,b)=if(a>b,a,b)"
    ),
    "exp07_fixed_arity_prefix": (
        "AXL-exp07: Implicit entry + inferred types + fixed-arity prefix without `@` sigil (callee arity pre-indexed). "
        "Example: max(a,b)=if > a b a b"
    ),
    "exp08_semantic_graph": (
        "AXL-exp08: Implicit entry + inferred types + indexed SSA/DAG nodes separated by `;`, referenced as `%0,%1,...` with pure CSE. "
        "Example: max(a,b)=> a b;if %0 a b"
    ),
    "exp09_context_dependent": (
        "AXL-exp09: Combines implicit entry, arity header `f0/2=`, positional args `$0,$1`, De Bruijn locals `_0`, ternary `?:`, `;` seq. "
        "Example: f0/2=$0>$1?$0:$1"
    ),
    "exp10_incremental_patch": (
        "AXL-exp10-patch: Emit targeted AST edits `@p fn:<name> <path> -> <expr>` (or `+param p:t`, `/+arg e`, `$self` for replaced subtree). "
        "Example: @p fn:calc /1/1 -> x+1"
    ),
    "python": (
        "Python 3: Write minimal valid Python 3 function(s) matching exact specification and 64-bit trunc-toward-zero semantics where specified."
    ),
    "rust": (
        "Rust 2021: Write minimal valid Rust function(s) using i64/bool/&str/Vec matching exact specification and standard library only."
    ),
}

# Equivalent edit-format prompt guides for matched-context edit comparison (P1 #10)
EDIT_FORMAT_GUIDES: dict[str, str] = {
    "full_rewrite": "Edit format: Return the entire updated module source code with no extra text.",
    "localized_fn_replace": "Edit format: Return ONLY the updated definition(s) of modified function(s).",
    "search_replace": "Edit format: Emit minimal search/replace block `<<<\\nold\\n===\\nnew\\n>>>` for changed lines only.",
    "unified_diff": "Edit format: Emit a minimal unified diff (`@@ ... @@`, `-old`, `+new`) with zero context lines.",
    "exp10_structural_patch": SPEC_GUIDES["exp10_incremental_patch"],
}


def _make_search_replace(old_src: str, new_src: str) -> str:
    old_lines = old_src.splitlines()
    new_lines = new_src.splitlines()
    sm = difflib.SequenceMatcher(None, old_lines, new_lines)
    blocks = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            o = "\n".join(old_lines[i1:i2])
            n = "\n".join(new_lines[j1:j2])
            blocks.append(f"<<<\n{o}\n===\n{n}\n>>>")
    return "\n".join(blocks)


def _make_unified_diff(old_src: str, new_src: str) -> str:
    diff_lines = list(
        difflib.unified_diff(
            old_src.splitlines(),
            new_src.splitlines(),
            lineterm="",
            n=0,
        )
    )
    # Strip standard ---/+++ file header boilerplate to measure minimal hunk cost
    hunks = [ln for ln in diff_lines if not ln.startswith("--- ") and not ln.startswith("+++ ")]
    return "\n".join(hunks)


class ProviderAdapter:
    def __init__(self, key: str, metadata: dict[str, Any]) -> None:
        self.key = key
        self.metadata = metadata

    def encode_batch(self, texts: list[str]) -> list[dict[str, Any]]:
        raise NotImplementedError


class TiktokenProvider(ProviderAdapter):
    def __init__(self, key: str, encoding_name: str, notes: str) -> None:
        enc = tiktoken.get_encoding(encoding_name)
        super().__init__(
            key,
            {
                "provider": "openai",
                "library": "tiktoken",
                "library_version": tiktoken.__version__,
                "tokenizer_id": encoding_name,
                "algorithm": "byte_level_bpe",
                "vocab_size": enc.n_vocab,
                "official_status": "official_openai_reference",
                "limitations": notes,
            },
        )
        self.enc = enc

    def encode_batch(self, texts: list[str]) -> list[dict[str, Any]]:
        out = []
        for t in texts:
            ids = self.enc.encode(t)
            dec = self.enc.decode(ids)
            out.append({"tokens": len(ids), "exact_roundtrip": dec == t})
        return out


class HFTokenizerProvider(ProviderAdapter):
    def __init__(self, key: str, provider: str, repo_id: str, algorithm: str, official_status: str, notes: str) -> None:
        tok = Tokenizer.from_pretrained(repo_id)
        super().__init__(
            key,
            {
                "provider": provider,
                "library": "tokenizers",
                "library_version": tokenizers.__version__,
                "tokenizer_id": repo_id,
                "algorithm": algorithm,
                "vocab_size": tok.get_vocab_size(),
                "official_status": official_status,
                "limitations": notes,
            },
        )
        self.tok = tok

    def encode_batch(self, texts: list[str]) -> list[dict[str, Any]]:
        out = []
        for t in texts:
            enc = self.tok.encode(t, add_special_tokens=False)
            dec = self.tok.decode(enc.ids, skip_special_tokens=False)
            unk = enc.tokens.count("<unk>")
            out.append({"tokens": len(enc.ids), "exact_roundtrip": (dec == t and unk == 0), "unk_count": unk})
        return out


class AnthropicLegacyProvider(ProviderAdapter):
    def __init__(self) -> None:
        super().__init__(
            "anthropic_legacy_claude2",
            {
                "provider": "anthropic",
                "library": "@anthropic-ai/tokenizer",
                "library_version": "0.0.4",
                "tokenizer_id": "claude-v1-v2-legacy",
                "algorithm": "bpe_with_nfkc_normalization",
                "vocab_size": 65000,
                "official_status": "official_legacy_pre_claude3_only",
                "limitations": (
                    "Official Anthropic legacy package for Claude 1/2 ONLY. Anthropic does not release a local "
                    "tokenizer for Claude 3/3.5/4; do NOT interpret these counts as exact Claude 3+ token counts. "
                    "Applies NFKC normalization prior to encoding."
                ),
            },
        )

    def encode_batch(self, texts: list[str]) -> list[dict[str, Any]]:
        payload = json.dumps({"texts": texts}, ensure_ascii=False)
        proc = subprocess.run(
            ["node", str(ANTHROPIC_WORKER)],
            input=payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        data = json.loads(proc.stdout)
        return [
            {"tokens": r["tokens"], "exact_roundtrip": r["exact_roundtrip_raw"]}
            for r in data["results"]
        ]


def build_providers() -> list[ProviderAdapter]:
    return [
        TiktokenProvider(
            "openai_p50k_base",
            "p50k_base",
            "Historical OpenAI GPT-3/Codex vocabulary; retained for Phase 0 continuity and code-era contrast.",
        ),
        TiktokenProvider(
            "openai_cl100k_base",
            "cl100k_base",
            "Official OpenAI GPT-4 / GPT-3.5-turbo vocabulary; excludes chat framing special tokens.",
        ),
        TiktokenProvider(
            "openai_o200k_base",
            "o200k_base",
            "Official OpenAI GPT-4o / o1 / o3 vocabulary; excludes chat framing special tokens.",
        ),
        HFTokenizerProvider(
            "qwen2_5_coder",
            "alibaba_qwen",
            "Qwen/Qwen2.5-Coder-7B-Instruct",
            "byte_level_bpe",
            "official_open_weight_tokenizer",
            "Official Qwen2.5-Coder tokenizer; measured without chat template special tokens.",
        ),
        HFTokenizerProvider(
            "deepseek_v3",
            "deepseek",
            "deepseek-ai/DeepSeek-V3",
            "byte_level_bpe",
            "official_open_weight_tokenizer",
            "Official DeepSeek-V3 tokenizer; measured without chat template special tokens.",
        ),
        HFTokenizerProvider(
            "starcoder2",
            "bigcode",
            "bigcode/starcoder2-7b",
            "byte_level_bpe",
            "official_open_weight_tokenizer",
            "Official StarCoder2 code-specialized tokenizer; smaller 49k vocabulary highlights syntax sensitivity.",
        ),
        HFTokenizerProvider(
            "codellama",
            "meta",
            "codellama/CodeLlama-7b-hf",
            "sentencepiece_bpe",
            "official_open_weight_tokenizer",
            "Official CodeLlama SentencePiece-BPE 32k tokenizer; prepends Metaspace on decode so raw round-trip differs on leading whitespace.",
        ),
        AnthropicLegacyProvider(),
        HFTokenizerProvider(
            "google_flan_t5_sp",
            "google",
            "google/flan-t5-base",
            "sentencepiece_unigram",
            "official_google_open_sp_unigram_not_gemini",
            (
                "Official Google open SentencePiece Unigram 32k baseline (Flan-T5). NOT equivalent to proprietary "
                "Gemini 1.5/2.0/2.5 (256k SentencePiece) or gated Gemma tokenizers; notably maps newlines and some "
                "symbols/UTF-8 scalars to <unk> or strips formatting (measured explicitly in roundtrip_exact_rate)."
            ),
        ),
    ]


def main() -> int:
    corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    prims_doc = json.loads(PRIMITIVES_PATH.read_text(encoding="utf-8"))
    providers = build_providers()

    variants = corpus["variants"]
    tasks = corpus["tasks"]
    categories = sorted(set(t["category"] for t in tasks))

    # Collect all unique texts to tokenize in ONE fast batch per provider!
    unique_texts: list[str] = []
    text_to_idx: dict[str, int] = {}

    def intern(s: str) -> int:
        if s not in text_to_idx:
            text_to_idx[s] = len(unique_texts)
            unique_texts.append(s)
        return text_to_idx[s]

    # Intern corpus texts (source, fn_only, prompts, modifications, matched-context textual edits)
    matched_edit_variants = ["infija", "exp04_type_inferred", "exp05_tokenizer_aware_ops", "exp07_fixed_arity_prefix", "python", "rust"]
    mod_sr_texts: dict[tuple[str, str], str] = {}
    mod_ud_texts: dict[tuple[str, str], str] = {}

    for t in tasks:
        for v in variants:
            intern(t["source"][v])
            intern(t["fn_only"][v])
        prompt_text = f"Task: {t['description']}\nPublic test: {json.dumps(t['public_vectors'][0], ensure_ascii=False)}"
        intern(prompt_text)
        if "modification" in t:
            mod = t["modification"]
            for v in variants:
                intern(mod["base_source"][v])
                intern(mod["base_fn_only"][v])
            intern(mod["patch_exp10"])
            intern(f"Edit task: {mod['edit_instruction']}")
            target_fns = set(mod["modified_entity_ids"])
            for v in variants:
                lines = t["fn_only"][v].splitlines()
                if len(target_fns) == 1 and len(lines) > 1:
                    intern(lines[0])
                else:
                    intern(t["fn_only"][v])
            for v in matched_edit_variants:
                sr = _make_search_replace(mod["base_fn_only"][v], t["fn_only"][v])
                ud = _make_unified_diff(mod["base_fn_only"][v], t["fn_only"][v])
                mod_sr_texts[(t["id"], v)] = sr
                mod_ud_texts[(t["id"], v)] = ud
                intern(sr)
                intern(ud)

    # Intern spec guides & edit format guides
    for g in SPEC_GUIDES.values():
        intern(g)
    for g in EDIT_FORMAT_GUIDES.values():
        intern(g)

    # Intern semantic primitives
    for p in prims_doc["primitives"]:
        for field in ("axl_primitive_infija", "axl_primitive_exp09", "axl_boilerplate_manual", "python_impl", "rust_impl"):
            intern(p[field])

    # Intern Phase 0 edit example (3*4 -> 3*(4+1))
    p0_edit = {
        "base_infija": "main():unit=print(2+3*4)",
        "mod_infija": "main():unit=print(2+3*(4+1))",
        "base_filas": "main():unit=root | root print sum | sum + a prod | a 2 | prod * b c | b 3 | c 4",
        "mod_filas": "main():unit=root | root print sum | sum + a prod | a 2 | prod * b c | b 3 | c + old step | old 4 | step 1",
        "filas_row_patch": "c + old step | old 4 | step 1",
        "exp10_patch": "@p fn:main /0/1/1 -> 4+1",
        "mod_python": "print(2+3*(4+1))",
        "mod_rust": 'fn main(){println!("{}",2+3*(4+1));}',
    }
    for s in p0_edit.values():
        intern(s)

    # Run all 9 providers!
    tok_cache: dict[str, list[dict[str, Any]]] = {}
    provider_meta: dict[str, Any] = {}
    for prov in providers:
        batch = prov.encode_batch(unique_texts)
        tok_cache[prov.key] = batch
        exact_rt = sum(1 for r in batch if r["exact_roundtrip"])
        unk_total = sum(r.get("unk_count", 0) for r in batch)
        provider_meta[prov.key] = {
            **prov.metadata,
            "texts_measured": len(unique_texts),
            "roundtrip_exact_count": exact_rt,
            "roundtrip_exact_rate": round(exact_rt / len(unique_texts), 4),
            "total_unk_tokens": unk_total,
        }

    def count(pkey: str, text: str) -> int:
        return tok_cache[pkey][text_to_idx[text]]["tokens"]

    # 1. Corpus source totals (full with entry, fn_only, executable vs exploratory, by category)
    totals_source: dict[str, dict[str, int]] = {}
    totals_fn_only: dict[str, dict[str, int]] = {}
    totals_exec_v0_1: dict[str, dict[str, int]] = {}
    totals_exploratory: dict[str, dict[str, int]] = {}
    by_category: dict[str, dict[str, dict[str, int]]] = {}
    bytes_source: dict[str, int] = {v: 0 for v in variants}
    bytes_fn_only: dict[str, int] = {v: 0 for v in variants}

    for t in tasks:
        for v in variants:
            bytes_source[v] += len(t["source"][v].encode("utf-8"))
            bytes_fn_only[v] += len(t["fn_only"][v].encode("utf-8"))

    for prov in providers:
        pk = prov.key
        totals_source[pk] = {v: 0 for v in variants}
        totals_fn_only[pk] = {v: 0 for v in variants}
        totals_exec_v0_1[pk] = {v: 0 for v in variants}
        totals_exploratory[pk] = {v: 0 for v in variants}
        by_category[pk] = {cat: {v: 0 for v in variants} for cat in categories}

        for t in tasks:
            cat = t["category"]
            for v in variants:
                ts = count(pk, t["source"][v])
                tf = count(pk, t["fn_only"][v])
                totals_source[pk][v] += ts
                totals_fn_only[pk][v] += tf
                by_category[pk][cat][v] += ts
                if t["status"] == "executable_v0_1":
                    totals_exec_v0_1[pk][v] += ts
                else:
                    totals_exploratory[pk][v] += ts

    # 2. Specification & instructional guide tokens + cold vs repeated context analysis
    spec_tokens: dict[str, dict[str, int]] = {}
    context_analysis: dict[str, dict[str, Any]] = {}
    for prov in providers:
        pk = prov.key
        spec_tokens[pk] = {k: count(pk, g) for k, g in SPEC_GUIDES.items()}
        task_prompt_sum = sum(
            count(pk, f"Task: {t['description']}\nPublic test: {json.dumps(t['public_vectors'][0], ensure_ascii=False)}")
            for t in tasks
        )
        avg_prompt = task_prompt_sum / len(tasks)
        py_avg_out = totals_source[pk]["python"] / len(tasks)
        rs_avg_out = totals_source[pk]["rust"] / len(tasks)
        py_guide = spec_tokens[pk]["python"]
        rs_guide = spec_tokens[pk]["rust"]

        per_var_ctx = {}
        for v in variants:
            guide_t = spec_tokens[pk][v]
            avg_out = totals_source[pk][v] / len(tasks)
            cold_total_per_task = guide_t + avg_prompt + avg_out
            repeated_54_total_per_task = (guide_t / len(tasks)) + avg_prompt + avg_out
            # Break-even N vs Python and Rust (when output savings > 0)
            sav_vs_py = py_avg_out - avg_out
            sav_vs_rs = rs_avg_out - avg_out
            extra_guide_vs_py = guide_t - py_guide
            extra_guide_vs_rs = guide_t - rs_guide
            be_py = round(extra_guide_vs_py / sav_vs_py, 1) if sav_vs_py > 0 and extra_guide_vs_py > 0 else (0.0 if sav_vs_py > 0 else None)
            be_rs = round(extra_guide_vs_rs / sav_vs_rs, 1) if sav_vs_rs > 0 and extra_guide_vs_rs > 0 else (0.0 if sav_vs_rs > 0 else None)
            per_var_ctx[v] = {
                "guide_tokens": guide_t,
                "avg_task_prompt_tokens": round(avg_prompt, 2),
                "avg_output_tokens": round(avg_out, 2),
                "cold_context_total_tokens_per_task": round(cold_total_per_task, 2),
                "repeated_54_amortized_tokens_per_task": round(repeated_54_total_per_task, 2),
                "breakeven_tasks_vs_python": be_py,
                "breakeven_tasks_vs_rust": be_rs,
            }
        context_analysis[pk] = per_var_ctx

    # 3. Representation overhead decomposition (on primary o200k_base and all providers)
    overhead_decomp: dict[str, dict[str, Any]] = {}
    for prov in providers:
        pk = prov.key
        ts = totals_source[pk]
        tf = totals_fn_only[pk]
        overhead_decomp[pk] = {
            "entry_point_overhead_infija": ts["infija"] - tf["infija"],
            "entry_point_overhead_pct_of_infija": round(((ts["infija"] - tf["infija"]) / ts["infija"]) * 100.0, 2),
            "type_annotation_overhead_exp01_minus_exp04": ts["exp01_implicit_entry"] - ts["exp04_type_inferred"],
            "fn_identifier_overhead_exp04_minus_exp06": ts["exp04_type_inferred"] - ts["exp06_compact_fn_refs"],
            "positional_arg_delta_exp01_minus_exp02": ts["exp01_implicit_entry"] - ts["exp02_positional_args"],
            "anon_local_delta_exp01_minus_exp03": ts["exp01_implicit_entry"] - ts["exp03_anonymous_locals"],
            "ternary_seq_delta_exp04_minus_exp05": ts["exp04_type_inferred"] - ts["exp05_tokenizer_aware_ops"],
            "paren_tree_overhead_arbol_minus_infija": ts["arbol"] - ts["infija"],
            "row_key_overhead_filas_minus_infija": ts["filas"] - ts["infija"],
            "graph_overhead_exp08_minus_exp04": ts["exp08_semantic_graph"] - ts["exp04_type_inferred"],
            "combined_ai_first_savings_infija_to_exp09": ts["infija"] - ts["exp09_context_dependent"],
            "combined_ai_first_savings_pct": round(((ts["infija"] - ts["exp09_context_dependent"]) / ts["infija"]) * 100.0, 2),
            "exp09_vs_python_delta": ts["exp09_context_dependent"] - ts["python"],
            "exp09_vs_python_pct": round(((ts["exp09_context_dependent"] - ts["python"]) / ts["python"]) * 100.0, 2),
            "exp09_vs_rust_delta": ts["exp09_context_dependent"] - ts["rust"],
            "exp09_vs_rust_pct": round(((ts["exp09_context_dependent"] - ts["rust"]) / ts["rust"]) * 100.0, 2),
        }

    # 4. Incremental modification cost analysis (5 semantic_modifications tasks + Phase 0 edit)
    mod_tasks = [t for t in tasks if t["category"] == "semantic_modifications"]
    incremental_edits: dict[str, Any] = {}
    for prov in providers:
        pk = prov.key
        full_rewrite_sums = {v: 0 for v in variants}
        fn_rewrite_sums = {v: 0 for v in variants}
        local_fn_only_sums = {v: 0 for v in variants}
        base_context_sums = {v: 0 for v in variants}
        patch_exp10_sum = 0
        per_mod_case = []

        for t in mod_tasks:
            mod = t["modification"]
            target_fns = set(mod["modified_entity_ids"])
            p_tok = count(pk, mod["patch_exp10"])
            patch_exp10_sum += p_tok
            case_row: dict[str, Any] = {
                "task_id": t["id"],
                "modified_entities": mod["modified_entity_ids"],
                "patch_exp10_tokens": p_tok,
                "full_rewrite_tokens": {},
                "fn_only_rewrite_tokens": {},
                "localized_target_fn_tokens": {},
            }
            for v in variants:
                fr = count(pk, t["source"][v])
                fnr = count(pk, t["fn_only"][v])
                bc = count(pk, mod["base_source"][v])
                lines = t["fn_only"][v].splitlines()
                loc_text = lines[0] if (len(target_fns) == 1 and len(lines) > 1) else t["fn_only"][v]
                lr = count(pk, loc_text)
                full_rewrite_sums[v] += fr
                fn_rewrite_sums[v] += fnr
                local_fn_only_sums[v] += lr
                base_context_sums[v] += bc
                case_row["full_rewrite_tokens"][v] = fr
                case_row["fn_only_rewrite_tokens"][v] = fnr
                case_row["localized_target_fn_tokens"][v] = lr
            per_mod_case.append(case_row)

        # Matched-context edit comparison (P1 #10): structural patch vs localized textual edits
        # under identical base_fn_only input context + edit instruction + format guide
        instr_sum = sum(count(pk, f"Edit task: {t['modification']['edit_instruction']}") for t in mod_tasks)
        base_fn_ctx_sums = {
            v: sum(count(pk, t["modification"]["base_fn_only"][v]) for t in mod_tasks)
            for v in matched_edit_variants
        }
        sr_out_sums = {v: sum(count(pk, mod_sr_texts[(t["id"], v)]) for t in mod_tasks) for v in matched_edit_variants}
        ud_out_sums = {v: sum(count(pk, mod_ud_texts[(t["id"], v)]) for t in mod_tasks) for v in matched_edit_variants}
        edit_guides_tok = {k: count(pk, g) for k, g in EDIT_FORMAT_GUIDES.items()}

        n_mod = len(mod_tasks)
        matched_context_comparison: dict[str, Any] = {}
        for v in matched_edit_variants:
            base_in = base_fn_ctx_sums[v] + instr_sum
            matched_context_comparison[v] = {
                "input_base_plus_instruction_tokens": base_in,
                "strategies": {
                    "full_fn_rewrite": {
                        "output_tokens": fn_rewrite_sums[v],
                        "format_guide_tokens": edit_guides_tok["full_rewrite"],
                        "cold_total_tokens": base_in + n_mod * edit_guides_tok["full_rewrite"] + fn_rewrite_sums[v],
                        "repeated_cached_total_tokens": base_in + edit_guides_tok["full_rewrite"] + fn_rewrite_sums[v],
                    },
                    "localized_fn_replace": {
                        "output_tokens": local_fn_only_sums[v],
                        "format_guide_tokens": edit_guides_tok["localized_fn_replace"],
                        "cold_total_tokens": base_in + n_mod * edit_guides_tok["localized_fn_replace"] + local_fn_only_sums[v],
                        "repeated_cached_total_tokens": base_in + edit_guides_tok["localized_fn_replace"] + local_fn_only_sums[v],
                    },
                    "search_replace_hunk": {
                        "output_tokens": sr_out_sums[v],
                        "format_guide_tokens": edit_guides_tok["search_replace"],
                        "cold_total_tokens": base_in + n_mod * edit_guides_tok["search_replace"] + sr_out_sums[v],
                        "repeated_cached_total_tokens": base_in + edit_guides_tok["search_replace"] + sr_out_sums[v],
                    },
                    "unified_diff_hunk": {
                        "output_tokens": ud_out_sums[v],
                        "format_guide_tokens": edit_guides_tok["unified_diff"],
                        "cold_total_tokens": base_in + n_mod * edit_guides_tok["unified_diff"] + ud_out_sums[v],
                        "repeated_cached_total_tokens": base_in + edit_guides_tok["unified_diff"] + ud_out_sums[v],
                    },
                },
            }
        # Structural patch exp10 evaluated against `infija` and `exp05` base contexts
        for base_v in ("infija", "exp05_tokenizer_aware_ops"):
            base_in = base_fn_ctx_sums[base_v] + instr_sum
            matched_context_comparison[base_v]["strategies"]["exp10_structural_patch"] = {
                "output_tokens": patch_exp10_sum,
                "format_guide_tokens": edit_guides_tok["exp10_structural_patch"],
                "cold_total_tokens": base_in + n_mod * edit_guides_tok["exp10_structural_patch"] + patch_exp10_sum,
                "repeated_cached_total_tokens": base_in + edit_guides_tok["exp10_structural_patch"] + patch_exp10_sum,
            }

        incremental_edits[pk] = {
            "task_count": len(mod_tasks),
            "base_input_context_sums": base_context_sums,
            "full_rewrite_output_sums": full_rewrite_sums,
            "fn_only_rewrite_output_sums": fn_rewrite_sums,
            "localized_target_fn_output_sums": local_fn_only_sums,
            "exp10_patch_output_sum": patch_exp10_sum,
            "exp10_patch_guide_tokens": spec_tokens[pk]["exp10_incremental_patch"],
            "exp10_savings_vs_infija_full_pct": round(((full_rewrite_sums["infija"] - patch_exp10_sum) / full_rewrite_sums["infija"]) * 100.0, 2),
            "exp10_savings_vs_python_full_pct": round(((full_rewrite_sums["python"] - patch_exp10_sum) / full_rewrite_sums["python"]) * 100.0, 2),
            "exp10_savings_vs_rust_full_pct": round(((full_rewrite_sums["rust"] - patch_exp10_sum) / full_rewrite_sums["rust"]) * 100.0, 2),
            "matched_context_edit_comparison": matched_context_comparison,
            "phase0_precedence_edit_case": {k: count(pk, v) for k, v in p0_edit.items()},
            "cases": per_mod_case,
        }

    # 5. Semantic primitives tokenization cost
    primitives_tok: dict[str, Any] = {}
    for prov in providers:
        pk = prov.key
        rows = []
        sums = {"axl_primitive_infija": 0, "axl_primitive_exp09": 0, "axl_boilerplate_manual": 0, "python_impl": 0, "rust_impl": 0}
        for p in prims_doc["primitives"]:
            r = {"name": p["name"]}
            for f in sums:
                c = count(pk, p[f])
                r[f] = c
                sums[f] += c
            r["savings_vs_manual_pct"] = round(((r["axl_boilerplate_manual"] - r["axl_primitive_infija"]) / r["axl_boilerplate_manual"]) * 100.0, 2)
            rows.append(r)
        primitives_tok[pk] = {
            "totals": sums,
            "infija_savings_vs_manual_pct": round(((sums["axl_boilerplate_manual"] - sums["axl_primitive_infija"]) / sums["axl_boilerplate_manual"]) * 100.0, 2),
            "exp09_savings_vs_python_pct": round(((sums["python_impl"] - sums["axl_primitive_exp09"]) / sums["python_impl"]) * 100.0, 2),
            "exp09_savings_vs_rust_pct": round(((sums["rust_impl"] - sums["axl_primitive_exp09"]) / sums["rust_impl"]) * 100.0, 2),
            "primitives": rows,
        }

    # 6. Bytes-vs-tokens non-monotonicity examples (fewer bytes, MORE tokens!)
    bytes_vs_tokens_anomalies = []
    for t in tasks:
        pairs = []
        for v in variants:
            s = t["source"][v]
            pairs.append((v, len(s.encode("utf-8")), count("openai_o200k_base", s)))
        for i in range(len(pairs)):
            for j in range(i + 1, len(pairs)):
                v1, b1, t1 = pairs[i]
                v2, b2, t2 = pairs[j]
                if b1 < b2 and t1 > t2:
                    bytes_vs_tokens_anomalies.append(
                        {"task_id": t["id"], "shorter_bytes_variant": v1, "shorter_bytes": b1, "shorter_tokens": t1,
                         "longer_bytes_variant": v2, "longer_bytes": b2, "longer_tokens": t2, "token_penalty": t1 - t2}
                    )
                elif b2 < b1 and t2 > t1:
                    bytes_vs_tokens_anomalies.append(
                        {"task_id": t["id"], "shorter_bytes_variant": v2, "shorter_bytes": b2, "shorter_tokens": t2,
                         "longer_bytes_variant": v1, "longer_bytes": b1, "longer_tokens": t1, "token_penalty": t2 - t1}
                    )
    bytes_vs_tokens_anomalies.sort(key=lambda x: (-x["token_penalty"], x["task_id"]))

    # Per-task compact observation matrix for full reproducibility
    task_matrix = []
    for t in tasks:
        row_obj: dict[str, Any] = {"id": t["id"], "category": t["category"], "status": t["status"], "utf8_bytes": {}, "tokens_o200k": {}}
        for v in variants:
            row_obj["utf8_bytes"][v] = len(t["source"][v].encode("utf-8"))
            row_obj["tokens_o200k"][v] = count("openai_o200k_base", t["source"][v])
        task_matrix.append(row_obj)

    # Compare against archived Phase 1A summary (P1 #13 artifact preservation & delta tracking)
    archive_p1a = REPO_ROOT / "benchmarks" / "phase1" / "archive" / "phase1a_tokenization_summary.json"
    phase1a_delta: dict[str, Any] | None = None
    if archive_p1a.exists():
        p1a = json.loads(archive_p1a.read_text(encoding="utf-8"))
        phase1a_delta = {
            "archived_snapshot": "benchmarks/phase1/archive/phase1a_tokenization_summary.json",
            "reason_for_change": (
                "Phase 1B replaced floating-point `int(a/b)` with exact arbitrary-precision `tdiv(a,b)` in "
                "Python references (P1 #6) and normalized 3 right-nested AXL ASTs to canonical left-associative "
                "form verified by independent round-trip parsers (P1 #7)."
            ),
            "o200k_base_source_deltas": {
                v: totals_source["openai_o200k_base"][v] - p1a["totals_source"]["openai_o200k_base"][v]
                for v in variants
            },
        }

    # Explicit cost-dimension separation (P1 #9)
    separated_cost_schema_o200k = {
        v: {
            "source_output_tokens_total": totals_source["openai_o200k_base"][v],
            "source_output_tokens_avg": round(totals_source["openai_o200k_base"][v] / len(tasks), 2),
            "input_guide_tokens": spec_tokens["openai_o200k_base"][v],
            "input_task_prompt_tokens_avg": context_analysis["openai_o200k_base"][v]["avg_task_prompt_tokens"],
            "reasoning_tokens": None,
            "retry_tokens": None,
            "total_tokens_per_solved_task": None,
        }
        for v in variants
    }

    full_output = {
        "schema": 3,
        "mode": "fixed_corpus_multi_provider",
        "corpus_task_count": len(tasks),
        "variant_count": len(variants),
        "provider_count": len(providers),
        "total_source_observations": len(tasks) * len(variants) * len(providers),
        "generation": {
            "status": "unexecuted_in_tokenization_lab",
            "model": None,
            "latency_ms": None,
            "reasoning_tokens": None,
            "retry_tokens": None,
            "tokens_per_solved_task": None,
            "first_attempt_correctness": None,
            "syntax_validity": None,
            "semantic_validity": None,
            "functional_test_success": None,
            "correction_attempts": None,
            "total_task_completion_cost_usd": None,
        },
        "phase1a_vs_phase1b_delta": phase1a_delta,
        "separated_cost_o200k": separated_cost_schema_o200k,
        "providers": provider_meta,
        "utf8_bytes_totals": {"source": bytes_source, "fn_only": bytes_fn_only},
        "totals_source": totals_source,
        "totals_fn_only": totals_fn_only,
        "totals_executable_v0_1": totals_exec_v0_1,
        "totals_exploratory_future": totals_exploratory,
        "totals_by_category": by_category,
        "spec_guide_tokens": spec_tokens,
        "context_and_breakeven": context_analysis,
        "representation_overhead": overhead_decomp,
        "incremental_modifications": incremental_edits,
        "semantic_primitives": primitives_tok,
        "bytes_vs_tokens_anomalies_count": len(bytes_vs_tokens_anomalies),
        "bytes_vs_tokens_top_anomalies": bytes_vs_tokens_anomalies[:15],
        "per_task_o200k_matrix": task_matrix,
    }

    summary_output = {
        "schema": 3,
        "mode": "fixed_corpus_multi_provider_summary",
        "corpus_task_count": len(tasks),
        "variant_count": len(variants),
        "provider_count": len(providers),
        "total_source_observations": len(tasks) * len(variants) * len(providers),
        "phase1a_vs_phase1b_delta": phase1a_delta,
        "separated_cost_o200k": separated_cost_schema_o200k,
        "providers": provider_meta,
        "utf8_bytes_totals": {"source": bytes_source, "fn_only": bytes_fn_only},
        "totals_source": totals_source,
        "totals_fn_only": totals_fn_only,
        "totals_executable_v0_1": totals_exec_v0_1,
        "totals_exploratory_future": totals_exploratory,
        "representation_overhead_o200k": overhead_decomp["openai_o200k_base"],
        "context_and_breakeven_o200k": context_analysis["openai_o200k_base"],
        "incremental_edits_o200k": incremental_edits["openai_o200k_base"],
        "semantic_primitives_o200k": primitives_tok["openai_o200k_base"],
        "bytes_vs_tokens_anomalies_count": len(bytes_vs_tokens_anomalies),
        "bytes_vs_tokens_top_5": bytes_vs_tokens_anomalies[:5],
    }

    OUT_FULL.write_text(json.dumps(full_output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    OUT_SUMMARY.write_text(json.dumps(summary_output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # Print crisp console tables
    print(f"Measured {len(tasks)} tasks x {len(variants)} variants x {len(providers)} providers = {len(tasks)*len(variants)*len(providers)} source observations")
    print("\n=== Full-Program Source Totals (54 tasks) ===")
    header = ["provider", "infija", "arbol", "prefija", "posfija", "filas", "exp01", "exp02", "exp04", "exp05", "exp06", "exp07", "exp08", "exp09", "rust", "python"]
    print(" | ".join(f"{h:>8}" for h in header))
    for pk in totals_source:
        t = totals_source[pk]
        vals = [
            pk[:8], t["infija"], t["arbol"], t["prefija"], t["posfija"], t["filas"],
            t["exp01_implicit_entry"], t["exp02_positional_args"], t["exp04_type_inferred"],
            t["exp05_tokenizer_aware_ops"], t["exp06_compact_fn_refs"], t["exp07_fixed_arity_prefix"],
            t["exp08_semantic_graph"], t["exp09_context_dependent"], t["rust"], t["python"],
        ]
        print(" | ".join(f"{str(v):>8}" for v in vals))

    print("\n=== Function-Only Totals (54 tasks, o200k_base) ===")
    for v in variants:
        print(f"  {v:<26}: source={totals_source['openai_o200k_base'][v]:4d}  fn_only={totals_fn_only['openai_o200k_base'][v]:4d}  bytes={bytes_source[v]:4d}")

    print("\n=== Incremental Modifications (5 edit tasks, o200k_base) ===")
    ie = incremental_edits["openai_o200k_base"]
    print(f"  infija full rewrite: {ie['full_rewrite_output_sums']['infija']} | python full: {ie['full_rewrite_output_sums']['python']} | rust full: {ie['full_rewrite_output_sums']['rust']} | exp10 patch: {ie['exp10_patch_output_sum']}")
    print("\n=== 11 Semantic Primitives Totals (o200k_base) ===")
    print(" ", primitives_tok["openai_o200k_base"]["totals"])
    print(f"\nBytes-vs-tokens non-monotonic anomalies found (o200k_base): {len(bytes_vs_tokens_anomalies)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
