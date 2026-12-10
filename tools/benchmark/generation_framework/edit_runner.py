"""
AXL Phase 2C — Private Multi-Function Editing-Task Runner (Section 6).

Applies generated edits to multi-function base modules (10, 25, 50, 100 functions),
verifies patch application integrity, and evaluates the resulting full modules against
independent functional test vectors inside the hardened isolated sandbox.

Supported edit strategies:
  - `full_rewrite`           (complete updated module source)
  - `localized_fn_replace`   (replaces only emitted named function definitions in base module)
  - `search_replace_hunk`    (exact unique `<<<SEARCH / === / >>>` blocks)
  - `unified_diff_hunk`      (strict context-checked `@@ ... @@` unified diff hunks)
  - `exp10_structural_patch` (`@replace`, `@sig`, `@call` structural patch ops on AXL modules)

Security & scientific guarantees:
  1. Confidential holdout editing tasks MUST live outside the public Git repository
     (`load_external_holdout(..., validate_full_protocol=True, repo_root=REPO_ROOT)`).
  2. Requires approved Linux kernel isolation (`bwrap --unshare-all` + `prlimit`) by default
     (`require_approved_sandbox=True`) whenever running untrusted live generated edits.
  3. Repair feedback NEVER exposes hidden/confidential evaluation vectors.
  4. Zero paid API calls; defaults to `--plan-only` unless `--execute-live` is passed.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import random
import re
import sys
from pathlib import Path
from typing import Any

THIS_DIR = Path(__file__).resolve().parent
BENCH_TOOLS_DIR = THIS_DIR.parent
if str(BENCH_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_TOOLS_DIR))

from generation_framework.holdout import load_external_holdout
from generation_framework.local_runner import extract_code_from_response, sha256_text
from generation_framework.metrics import aggregate_attempts
from generation_framework.providers import LocalOpenAICompatibleAdapter
from generation_framework.sandbox import (
    SandboxConfig,
    SandboxEnforcementError,
    get_sandbox_capabilities,
)
from generation_framework.schemas import (
    AttemptRecord,
    ContextMode,
    ExecutionStatus,
    ExperimentManifest,
    FamiliarityCondition,
)
from generation_framework.verifiers import (
    VerificationResult,
    _resolve_surface_pin,
    discover_axl_capabilities,
    verify_candidate,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
CORPUS_PATH = REPO_ROOT / "benchmarks" / "phase1" / "corpus_phase1.json"

VALID_EDIT_STRATEGIES = (
    "full_rewrite",
    "localized_fn_replace",
    "search_replace_hunk",
    "unified_diff_hunk",
    "exp10_structural_patch",
)

EDIT_STRATEGY_GUIDES: dict[str, str] = {
    "full_rewrite": "Output ONLY the complete updated module source with no markdown fences.",
    "localized_fn_replace": (
        "Output ONLY the modified function definition(s). Untouched functions stay unchanged. "
        "No markdown fences."
    ),
    "search_replace_hunk": (
        "Output ONLY minimal search/replace block(s) formatted as:\n"
        "<<<SEARCH\n<exact old lines>\n===\n<new lines>\n>>>\n"
        "No markdown fences."
    ),
    "unified_diff_hunk": (
        "Output ONLY minimal unified diff hunk(s) (`@@ -a,b +c,d @@`) with exact context lines. "
        "No markdown fences."
    ),
    "exp10_structural_patch": (
        "Output ONLY structural patch op(s) one per line:\n"
        "@replace <fn_name> <new_body>\n"
        "@sig <fn_name>(<params>) <new_body>\n"
        "@call <caller_fn> <callee_fn> +arg <expr>\n"
        "No markdown fences."
    ),
}


# ---------------------------------------------------------------------------
# Deterministic Patch Application (Fails Closed on Ambiguous / Unmatched Edits)
# ---------------------------------------------------------------------------

def _split_python_top_blocks(source: str) -> list[tuple[str | None, str]]:
    """Split Python source into top-level `(fn_name_or_None, block_text)` segments."""
    lines = source.splitlines()
    blocks: list[tuple[str | None, list[str]]] = []
    cur_name: str | None = None
    cur_lines: list[str] = []
    for ln in lines:
        m = re.match(r"^def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", ln)
        if m:
            if cur_lines:
                blocks.append((cur_name, cur_lines))
            cur_name = m.group(1)
            cur_lines = [ln]
        elif ln and not ln[0].isspace() and cur_name is not None:
            blocks.append((cur_name, cur_lines))
            cur_name = None
            cur_lines = [ln]
        else:
            cur_lines.append(ln)
    if cur_lines:
        blocks.append((cur_name, cur_lines))
    return [(name, "\n".join(ls)) for name, ls in blocks]


def _split_rust_top_blocks(source: str) -> list[tuple[str | None, str]]:
    """Split Rust source into top-level `(fn_name_or_None, block_text)` segments by brace balance."""
    lines = source.splitlines()
    blocks: list[tuple[str | None, list[str]]] = []
    cur_name: str | None = None
    cur_lines: list[str] = []
    brace_depth = 0
    for ln in lines:
        m = re.match(r"^(?:pub\s+)?fn\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", ln)
        if m and brace_depth == 0:
            if cur_lines:
                blocks.append((cur_name, cur_lines))
            cur_name = m.group(1)
            cur_lines = [ln]
        else:
            cur_lines.append(ln)
        brace_depth += ln.count("{") - ln.count("}")
        if brace_depth <= 0 and cur_name is not None and "{" in "".join(cur_lines):
            blocks.append((cur_name, cur_lines))
            cur_name = None
            cur_lines = []
            brace_depth = 0
    if cur_lines:
        blocks.append((cur_name, cur_lines))
    return [(name, "\n".join(ls)) for name, ls in blocks]


def _split_axl_lines(source: str) -> list[tuple[str | None, str]]:
    """Split AXL module lines into `(fn_name_or_None, line_text)` entries."""
    out: list[tuple[str | None, str]] = []
    for ln in source.splitlines():
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\([^)]*\)\s*(?::[a-z]+)?\s*=", ln)
        out.append((m.group(1) if m else None, ln))
    return out


def _apply_localized_fn_replace(base_source: str, edit_payload: str, variant: str) -> tuple[bool, str, str]:
    if not edit_payload.strip():
        return False, "", "PATCH_EMPTY: localized replacement payload is empty"
    if variant == "python":
        base_blocks = _split_python_top_blocks(base_source)
        edit_blocks = _split_python_top_blocks(edit_payload)
    elif variant == "rust":
        base_blocks = _split_rust_top_blocks(base_source)
        edit_blocks = _split_rust_top_blocks(edit_payload)
    else:
        base_blocks = _split_axl_lines(base_source)
        edit_blocks = _split_axl_lines(edit_payload)

    replacements: dict[str, str] = {}
    for name, text in edit_blocks:
        if not text.strip():
            continue
        if name is None:
            return False, "", f"PATCH_MALFORMED: non-function top-level fragment in localized_fn_replace: {text[:80]!r}"
        replacements[name] = text
    if not replacements:
        return False, "", "PATCH_EMPTY: no function definitions found in localized_fn_replace"

    base_names = {name for name, _ in base_blocks if name is not None}
    missing = sorted(set(replacements.keys()) - base_names)
    if missing:
        return False, "", f"PATCH_TARGET_NOT_FOUND: unknown function(s) {missing}"

    updated = [(replacements[name] if name in replacements else text) for name, text in base_blocks]
    return True, "\n".join(updated) + "\n", ""


def _apply_search_replace_hunks(base_source: str, edit_payload: str) -> tuple[bool, str, str]:
    blocks = re.findall(r"<<<SEARCH\r?\n(.*?)\r?\n===\r?\n(.*?)\r?\n>>>", edit_payload, flags=re.DOTALL)
    if not blocks:
        return False, "", "PATCH_MALFORMED: no <<<SEARCH / === / >>> blocks found"
    cur = base_source
    for idx, (old_txt, new_txt) in enumerate(blocks):
        count = cur.count(old_txt)
        if count == 0:
            return False, "", f"PATCH_SEARCH_MISMATCH: block {idx} target text not found"
        if count > 1:
            return False, "", f"PATCH_AMBIGUOUS_HUNK: block {idx} matched {count} occurrences"
        cur = cur.replace(old_txt, new_txt, 1)
    return True, cur, ""


def _apply_unified_diff(base_source: str, edit_payload: str) -> tuple[bool, str, str]:
    diff_lines = edit_payload.splitlines()
    hunks: list[tuple[int, int, list[str]]] = []
    i = 0
    while i < len(diff_lines):
        ln = diff_lines[i]
        m = re.match(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", ln)
        if m:
            old_start = int(m.group(1))
            old_len = int(m.group(2)) if m.group(2) is not None else 1
            i += 1
            body: list[str] = []
            while i < len(diff_lines) and not diff_lines[i].startswith("@@") and not diff_lines[i].startswith("--- ") and not diff_lines[i].startswith("+++ "):
                if diff_lines[i].startswith((" ", "-", "+")):
                    body.append(diff_lines[i])
                i += 1
            hunks.append((old_start, old_len, body))
        else:
            i += 1
    if not hunks:
        return False, "", "PATCH_MALFORMED: no valid unified diff `@@` hunks found"

    src_lines = base_source.splitlines()
    offset = 0
    for h_idx, (old_start, _old_len, body) in enumerate(hunks):
        pos = max(0, old_start - 1 + offset)
        expected_old = [ln[1:] for ln in body if ln.startswith((" ", "-"))]
        replacement = [ln[1:] for ln in body if ln.startswith((" ", "+"))]
        actual_slice = src_lines[pos : pos + len(expected_old)]
        if actual_slice != expected_old:
            return False, "", f"PATCH_DIFF_CONTEXT_MISMATCH: hunk {h_idx} at line {old_start}"
        src_lines[pos : pos + len(expected_old)] = replacement
        offset += len(replacement) - len(expected_old)

    return True, "\n".join(src_lines) + "\n", ""


def _find_matching_paren(text: str, open_idx: int) -> int:
    """Return index of matching `)` for `(` at `open_idx`, skipping quoted strings, or -1."""
    depth = 0
    in_str = False
    escaped = False
    for i in range(open_idx, len(text)):
        ch = text[i]
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
    return -1


def _is_ident_char(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _rewrite_paren_calls_add_arg(
    expr: str,
    callee: str,
    extra_arg: str,
    *,
    arbol_mode: bool,
) -> tuple[str, int]:
    """
    Recursively add `extra_arg` to every call to `callee` in `expr`, correctly handling
    arbitrarily nested calls (e.g. `callee(f(x), callee(y))` or `(@callee (@f x) (@callee y))`)
    and skipping string literals.
    """
    out: list[str] = []
    n_sub = 0
    i = 0
    n = len(expr)
    in_str = False
    escaped = False
    arbol_prefix = f"(@{callee}"

    while i < n:
        ch = expr[i]
        if in_str:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue

        if arbol_mode and expr.startswith(arbol_prefix, i):
            after = i + len(arbol_prefix)
            if after < n and expr[after] in (" ", "\t", ")"):
                close_idx = _find_matching_paren(expr, i)
                if close_idx != -1:
                    inner = expr[after:close_idx]
                    rewritten_inner, inner_subs = _rewrite_paren_calls_add_arg(
                        inner, callee, extra_arg, arbol_mode=True
                    )
                    n_sub += inner_subs + 1
                    inner_stripped = rewritten_inner.strip()
                    if inner_stripped:
                        out.append(f"(@{callee} {inner_stripped} {extra_arg})")
                    else:
                        out.append(f"(@{callee} {extra_arg})")
                    i = close_idx + 1
                    continue

        if not arbol_mode and expr.startswith(callee, i):
            prev_ok = (i == 0) or (not _is_ident_char(expr[i - 1]))
            after = i + len(callee)
            if prev_ok and after < n and expr[after] == "(":
                close_idx = _find_matching_paren(expr, after)
                if close_idx != -1:
                    inner = expr[after + 1 : close_idx]
                    rewritten_inner, inner_subs = _rewrite_paren_calls_add_arg(
                        inner, callee, extra_arg, arbol_mode=False
                    )
                    n_sub += inner_subs + 1
                    if rewritten_inner.strip():
                        out.append(f"{callee}({rewritten_inner},{extra_arg})")
                    else:
                        out.append(f"{callee}({extra_arg})")
                    i = close_idx + 1
                    continue

        out.append(ch)
        i += 1

    return "".join(out), n_sub


def _apply_exp10_structural_patch(
    base_source: str,
    edit_payload: str,
    variant: str = "exp05@1",
) -> tuple[bool, str, str]:
    ops = [ln.strip() for ln in edit_payload.splitlines() if ln.strip()]
    if not ops:
        return False, "", "PATCH_EMPTY: no exp10 structural patch operations found"
    lines = base_source.splitlines()
    norm_var = variant.lower()
    is_arbol = norm_var.startswith("arbol")
    is_exp07 = norm_var.startswith("exp07")

    def _find_fn_line(fn_name: str) -> int | None:
        pat = re.compile(rf"^{re.escape(fn_name)}\s*\(")
        for idx, ln in enumerate(lines):
            if pat.match(ln):
                return idx
        return None

    for op in ops:
        m_rep = re.match(r"^@replace\s+([A-Za-z_][A-Za-z0-9_]*)\s+(.+)$", op)
        if m_rep:
            fname, new_body = m_rep.group(1), m_rep.group(2).strip()
            idx = _find_fn_line(fname)
            if idx is None:
                return False, "", f"PATCH_TARGET_NOT_FOUND: @replace target `{fname}` not found"
            m_hdr = re.match(r"^([^=]+)=(.*)$", lines[idx])
            if not m_hdr:
                return False, "", f"PATCH_MALFORMED: cannot parse header for `{fname}`"
            sep = "= " if new_body.startswith("=") else "="
            lines[idx] = f"{m_hdr.group(1)}{sep}{new_body}"
            continue

        m_sig = re.match(r"^@sig\s+([A-Za-z_][A-Za-z0-9_]*)\(([^)]*)\)(?::([a-z]+))?\s+(.+)$", op)
        if m_sig:
            fname, params, ret_t, new_body = m_sig.group(1), m_sig.group(2), m_sig.group(3), m_sig.group(4).strip()
            idx = _find_fn_line(fname)
            if idx is None:
                return False, "", f"PATCH_TARGET_NOT_FOUND: @sig target `{fname}` not found"
            ret_suffix = f":{ret_t}" if ret_t else ""
            sep = "= " if new_body.startswith("=") else "="
            lines[idx] = f"{fname}({params}){ret_suffix}{sep}{new_body}"
            continue

        m_call = re.match(r"^@call\s+([A-Za-z_][A-Za-z0-9_]*)\s+([A-Za-z_][A-Za-z0-9_]*)\s+\+arg\s+(.+)$", op)
        if m_call:
            if is_exp07:
                return (
                    False,
                    "",
                    "PATCH_STRATEGY_UNSUPPORTED_FOR_SURFACE: `@call +arg` is explicitly excluded on "
                    "parenthesis-free `exp07@1` (ambiguous without full arity AST); use `@replace` or `localized_fn_replace`.",
                )
            caller, callee, extra_arg = m_call.group(1), m_call.group(2), m_call.group(3).strip()
            idx = _find_fn_line(caller)
            if idx is None:
                return False, "", f"PATCH_TARGET_NOT_FOUND: @call caller `{caller}` not found"
            m_hdr = re.match(r"^([^=]+=)(.*)$", lines[idx])
            if not m_hdr:
                return False, "", f"PATCH_MALFORMED: cannot split header/body for `{caller}`"
            hdr_part, body_part = m_hdr.group(1), m_hdr.group(2)
            new_body, n_sub = _rewrite_paren_calls_add_arg(
                body_part, callee, extra_arg, arbol_mode=is_arbol
            )
            if n_sub == 0:
                return False, "", f"PATCH_OP_FAILED: call to `{callee}` not found inside `{caller}`"
            lines[idx] = f"{hdr_part}{new_body}"
            continue

        return False, "", f"PATCH_MALFORMED: unsupported exp10 op {op!r}"

    return True, "\n".join(lines) + "\n", ""


def verify_unaffected_code_preserved(
    base_source: str,
    updated_source: str,
    *,
    variant: str,
    allowed_modified_functions: set[str],
) -> tuple[bool, list[str]]:
    """
    Verify that EVERY top-level function and non-function block not listed in
    `allowed_modified_functions` is preserved byte-for-byte after an edit.
    Returns `(all_preserved, list_of_unexpectedly_modified_items)`.
    """
    if variant == "python":
        base_blocks = _split_python_top_blocks(base_source)
        upd_blocks = _split_python_top_blocks(updated_source)
    elif variant == "rust":
        base_blocks = _split_rust_top_blocks(base_source)
        upd_blocks = _split_rust_top_blocks(updated_source)
    else:
        base_blocks = _split_axl_lines(base_source)
        upd_blocks = _split_axl_lines(updated_source)

    changed: list[str] = []
    if len(base_blocks) != len(upd_blocks):
        return False, [f"block_count_changed:{len(base_blocks)}->{len(upd_blocks)}"]

    for idx, ((b_name, b_text), (u_name, u_text)) in enumerate(zip(base_blocks, upd_blocks)):
        if b_name != u_name:
            changed.append(f"block_{idx}_identity_changed:{b_name!r}->{u_name!r}")
            continue
        if b_name is not None and b_name in allowed_modified_functions:
            continue
        if b_text != u_text:
            label = b_name if b_name is not None else f"non_fn_block_{idx}"
            changed.append(label)

    return len(changed) == 0, changed


def apply_generated_edit(
    base_source: str,
    edit_payload: str,
    strategy: str,
    variant: str,
) -> tuple[bool, str, str]:
    """
    Apply a model-generated edit onto `base_source` according to `strategy`.
    Returns `(applied_ok, updated_source, error_message)`.
    """
    if strategy == "full_rewrite":
        cleaned = edit_payload.strip()
        if not cleaned:
            return False, "", "PATCH_EMPTY: full_rewrite returned empty source"
        return True, cleaned + "\n", ""
    if strategy == "localized_fn_replace":
        return _apply_localized_fn_replace(base_source, edit_payload, variant)
    if strategy == "search_replace_hunk":
        return _apply_search_replace_hunks(base_source, edit_payload)
    if strategy == "unified_diff_hunk":
        return _apply_unified_diff(base_source, edit_payload)
    if strategy == "exp10_structural_patch":
        return _apply_exp10_structural_patch(base_source, edit_payload, variant=variant)
    return False, "", f"PATCH_STRATEGY_UNKNOWN: {strategy!r}"


def build_edit_prompt(
    task: dict[str, Any],
    variant: str,
    strategy: str,
    *,
    feedback: str | None = None,
    prev_edit: str | None = None,
) -> str:
    """Build matched-context edit prompt (NEVER includes hidden/confidential evaluation vectors!)."""
    base_src = task["base_sources"][variant]
    pub_ex = task["public_vectors"][0]
    prompt = (
        f"Edit the following `{variant}` program ({task.get('function_count', '?')} functions).\n"
        f"Edit instruction: {task['instruction']}\n"
        f"Entry function: `{task['entry_fn']}` ({task['param_types']} -> {task['return_type']})\n"
        f"Public example after edit: {json.dumps(pub_ex, ensure_ascii=False)}\n"
        f"Format requirement: {EDIT_STRATEGY_GUIDES[strategy]}\n\n"
        f"Base module:\n{base_src}"
    )
    if feedback is None:
        return prompt
    return (
        f"{prompt}\n\n"
        f"Previous edit attempt:\n{prev_edit}\n\n"
        f"Patch/verification diagnostic:\n{feedback}\n\n"
        f"Fix the edit. {EDIT_STRATEGY_GUIDES[strategy]}"
    )


def evaluate_edit_attempt(
    base_source: str,
    edit_payload: str,
    *,
    strategy: str,
    variant: str,
    task: dict[str, Any],
    sandbox_cfg: SandboxConfig | None = None,
    eval_vectors_override: list[dict[str, Any]] | None = None,
) -> tuple[bool, str | None, VerificationResult]:
    """
    Apply `edit_payload` to `base_source` and evaluate the resulting edited program against
    independent functional tests inside the isolated sandbox.
    """
    applied, updated_source, patch_err = apply_generated_edit(base_source, edit_payload, strategy, variant)
    if not applied:
        return (
            False,
            None,
            VerificationResult(
                syntax_valid=False,
                semantic_valid=False,
                public_tests_passed=False,
                hidden_tests_passed=False,
                validation_ms=0.0,
                diagnostic_phase="patch_apply",
                diagnostic_code=patch_err.split(":", 1)[0],
                public_feedback=patch_err,
                timed_out=False,
                sandbox_backend=None,
                outcome_category="patch_apply_failed",
            ),
        )
    ver = verify_candidate(
        updated_source,
        variant,
        task,
        sandbox_cfg=sandbox_cfg,
        eval_vectors_override=eval_vectors_override,
    )
    return True, updated_source, ver


class PrivateEditBenchmarkRunner:
    """
    Reproducible private multi-function editing-task benchmark runner (Phase 2C Section 6).

    Enforces:
    - Out-of-repo confidential holdout loading (`validate_full_protocol=True` optional).
    - Approved Linux kernel sandbox (`bwrap+prlimit`) for untrusted live generated edits.
    - Actual edit application + independent functional oracle verification (no string matching).
    """

    def __init__(
        self,
        *,
        adapter: LocalOpenAICompatibleAdapter,
        variants: list[str],
        strategies_by_variant: dict[str, list[str]],
        axl_bin: str | None = None,
        context_modes: list[str] | None = None,
        replicas: int = 1,
        max_attempts: int = 3,
        temperature: float = 0.0,
        top_p: float = 1.0,
        max_output_tokens: int = 1024,
        random_seed: int = 20260101,
        require_approved_sandbox: bool = True,
        sandbox_cfg: SandboxConfig | None = None,
    ) -> None:
        self.adapter = adapter
        self.variants = list(variants)
        self.strategies_by_variant = {k: list(v) for k, v in strategies_by_variant.items()}
        self.axl_bin = axl_bin or os.environ.get("AXL_BIN")
        self.context_modes = context_modes or [ContextMode.COLD_CONTEXT.value]
        self.replicas = replicas
        self.max_attempts = max_attempts
        self.temperature = temperature
        self.top_p = top_p
        self.max_output_tokens = max_output_tokens
        self.random_seed = random_seed
        self.require_approved_sandbox = require_approved_sandbox
        self.sandbox_cfg = sandbox_cfg or SandboxConfig(
            wall_timeout_s=3.0,
            cpu_timeout_s=3.0,
            memory_limit_bytes=256 * 1024 * 1024,
            max_output_bytes=65_536,
            max_processes=4,
            require_approved_sandbox=require_approved_sandbox,
        )

    def run_edit_suite(
        self,
        *,
        experiment_id: str,
        edit_tasks: list[dict[str, Any]],
        out_dir: Path,
        holdout_source: str,
        holdout_sha256: str | None,
        plan_only: bool = False,
    ) -> dict[str, Any]:
        sbx_caps = get_sandbox_capabilities()
        probe_cfg = SandboxConfig(wall_timeout_s=5.0, cpu_timeout_s=5.0, max_processes=4, require_approved_sandbox=False)
        axl_caps = discover_axl_capabilities(self.axl_bin, sandbox_cfg=probe_cfg)
        srv_meta = self.adapter.probe_server_metadata() if not plan_only else {"probed": False}

        if not plan_only and self.require_approved_sandbox and not sbx_caps["approved_for_untrusted_live"]:
            raise SandboxEnforcementError(
                "PrivateEditBenchmarkRunner refused untrusted live edit execution without approved "
                f"Linux kernel sandbox (backend={sbx_caps['backend']!r})."
            )

        out_dir.mkdir(parents=True, exist_ok=True)
        manifest = ExperimentManifest(
            experiment_id=experiment_id,
            schema=3,
            execution_status=(
                ExecutionStatus.UNEXECUTED_PENDING_APPROVAL.value
                if plan_only
                else ExecutionStatus.LIVE_MEASURED.value
            ),
            created_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            corpus_path="external_private_edit_holdout",
            corpus_sha256=holdout_sha256 or "",
            holdout_source=holdout_source,
            holdout_sha256=holdout_sha256,
            partition="eval_private_multifn_edit_holdout",
            variants=list(self.variants),
            models=[
                {
                    "provider": self.adapter.provider_name,
                    "server_kind": self.adapter.server_kind,
                    "base_url": self.adapter.base_url,
                    "model_id": self.adapter.model_id,
                    "requires_paid_approval": False,
                }
            ],
            model_revisions={self.adapter.model_id: srv_meta},
            axl_cli_version=axl_caps.get("raw_version"),
            discovered_surfaces=axl_caps.get("surfaces", []),
            sandbox_capabilities=sbx_caps,
            context_modes=list(self.context_modes),
            familiarity_condition=FamiliarityCondition.C1_FEWSHOT_CALIBRATED.value,
            replicas=self.replicas,
            max_attempts=self.max_attempts,
            temperature=self.temperature,
            top_p=self.top_p,
            max_output_tokens=self.max_output_tokens,
            random_seed=self.random_seed,
            require_os_container_sandbox=self.require_approved_sandbox,
            paid_api_calls_executed=False,
            notes=f"Private multi-function edit runner ({len(edit_tasks)} tasks).",
        )
        manifest_path = out_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        if plan_only:
            return {"plan_only": True, "manifest_path": str(manifest_path), "summary": None}

        prev_axl_env = os.environ.get("AXL_BIN")
        if self.axl_bin:
            os.environ["AXL_BIN"] = self.axl_bin

        rng = random.Random(self.random_seed)
        records: list[dict[str, Any]] = []
        srv_digest = srv_meta.get("model_digest")

        try:
            for ctx_mode in self.context_modes:
                for replica in range(1, self.replicas + 1):
                    tasks_shuffled = list(edit_tasks)
                    rng.shuffle(tasks_shuffled)
                    for task in tasks_shuffled:
                        combos = [
                            (v, s)
                            for v in self.variants
                            for s in self.strategies_by_variant.get(v, ["localized_fn_replace"])
                        ]
                        rng.shuffle(combos)
                        for variant, strategy in combos:
                            sys_prompt = f"You are an expert code editor for `{variant}`. {EDIT_STRATEGY_GUIDES[strategy]}"
                            feedback: str | None = None
                            prev_edit: str | None = None
                            group_variant_key = f"{variant}:{strategy}"

                            for attempt in range(1, self.max_attempts + 1):
                                user_prompt = build_edit_prompt(
                                    task, variant, strategy, feedback=feedback, prev_edit=prev_edit
                                )
                                # Check unsupported AXL surface before running edit verification
                                if variant not in {"python", "rust"} and (
                                    not axl_caps["available"]
                                    or _resolve_surface_pin(variant, axl_caps["surfaces"]) is None
                                ):
                                    records.append(
                                        AttemptRecord(
                                            experiment_id=experiment_id,
                                            execution_status=ExecutionStatus.LIVE_MEASURED.value,
                                            provider=f"{self.adapter.provider_name}:{self.adapter.server_kind}",
                                            model=self.adapter.model_id,
                                            task_id=task["id"],
                                            category=f"edit_scale_{task.get('function_count', 'x')}",
                                            variant=group_variant_key,
                                            context_mode=ctx_mode,
                                            familiarity_condition=FamiliarityCondition.C1_FEWSHOT_CALIBRATED.value,
                                            replica=replica,
                                            attempt=attempt,
                                            prompt_sha256=sha256_text(sys_prompt + "\n" + user_prompt),
                                            response_sha256=None,
                                            extracted_source=None,
                                            input_tokens=None,
                                            cached_input_tokens=None,
                                            output_tokens=None,
                                            reasoning_tokens=None,
                                            ttft_ms=None,
                                            latency_ms=None,
                                            validation_ms=0.0,
                                            syntax_valid=None,
                                            semantic_valid=None,
                                            public_tests_passed=None,
                                            hidden_tests_passed=None,
                                            diagnostic_phase="surface",
                                            diagnostic_code="AXL_SURFACE_UNSUPPORTED",
                                            cost_usd=None,
                                            sandbox_backend=sbx_caps["backend"],
                                            outcome_category="unsupported_surface",
                                            model_revision=str(srv_digest) if srv_digest else None,
                                        ).to_dict()
                                    )
                                    break

                                resp = self.adapter.generate(
                                    system_prompt=sys_prompt,
                                    user_prompt=user_prompt,
                                    temperature=self.temperature,
                                    top_p=self.top_p,
                                    max_output_tokens=self.max_output_tokens,
                                    context_mode=ctx_mode,
                                    paid_approved=False,
                                    metadata={
                                        "task_id": task["id"],
                                        "variant": variant,
                                        "strategy": strategy,
                                        "attempt": attempt,
                                    },
                                )
                                extracted = extract_code_from_response(resp.text)
                                if resp.infra_error or extracted is None:
                                    records.append(
                                        AttemptRecord(
                                            experiment_id=experiment_id,
                                            execution_status=ExecutionStatus.LIVE_MEASURED.value,
                                            provider=f"{self.adapter.provider_name}:{self.adapter.server_kind}",
                                            model=self.adapter.model_id,
                                            task_id=task["id"],
                                            category=f"edit_scale_{task.get('function_count', 'x')}",
                                            variant=group_variant_key,
                                            context_mode=ctx_mode,
                                            familiarity_condition=FamiliarityCondition.C1_FEWSHOT_CALIBRATED.value,
                                            replica=replica,
                                            attempt=attempt,
                                            prompt_sha256=sha256_text(sys_prompt + "\n" + user_prompt),
                                            response_sha256=None,
                                            extracted_source=None,
                                            input_tokens=resp.input_tokens,
                                            cached_input_tokens=resp.cached_input_tokens,
                                            output_tokens=resp.output_tokens,
                                            reasoning_tokens=resp.reasoning_tokens,
                                            ttft_ms=resp.ttft_ms,
                                            latency_ms=resp.latency_ms,
                                            validation_ms=None,
                                            syntax_valid=None,
                                            semantic_valid=None,
                                            public_tests_passed=None,
                                            hidden_tests_passed=None,
                                            diagnostic_phase="infrastructure",
                                            diagnostic_code="LLM_INFRA_ERROR",
                                            cost_usd=None,
                                            sandbox_backend=sbx_caps["backend"],
                                            outcome_category="infrastructure_error",
                                            model_revision=str(srv_digest) if srv_digest else None,
                                            truncated=resp.truncated,
                                            timed_out=resp.timed_out,
                                            infra_error=resp.infra_error,
                                        ).to_dict()
                                    )
                                    break

                                _applied, _updated_src, ver = evaluate_edit_attempt(
                                    task["base_sources"][variant],
                                    extracted,
                                    strategy=strategy,
                                    variant=variant,
                                    task=task,
                                    sandbox_cfg=self.sandbox_cfg,
                                )
                                cost = self.adapter.rate_card.compute_cost_usd(
                                    resp.input_tokens,
                                    resp.cached_input_tokens,
                                    resp.output_tokens,
                                    resp.reasoning_tokens,
                                )
                                records.append(
                                    AttemptRecord(
                                        experiment_id=experiment_id,
                                        execution_status=ExecutionStatus.LIVE_MEASURED.value,
                                        provider=f"{self.adapter.provider_name}:{self.adapter.server_kind}",
                                        model=self.adapter.model_id,
                                        task_id=task["id"],
                                        category=f"edit_scale_{task.get('function_count', 'x')}",
                                        variant=group_variant_key,
                                        context_mode=ctx_mode,
                                        familiarity_condition=FamiliarityCondition.C1_FEWSHOT_CALIBRATED.value,
                                        replica=replica,
                                        attempt=attempt,
                                        prompt_sha256=sha256_text(sys_prompt + "\n" + user_prompt),
                                        response_sha256=sha256_text(resp.text or ""),
                                        extracted_source=extracted,
                                        input_tokens=resp.input_tokens,
                                        cached_input_tokens=resp.cached_input_tokens,
                                        output_tokens=resp.output_tokens,
                                        reasoning_tokens=resp.reasoning_tokens,
                                        ttft_ms=resp.ttft_ms,
                                        latency_ms=resp.latency_ms,
                                        validation_ms=ver.validation_ms,
                                        syntax_valid=ver.syntax_valid,
                                        semantic_valid=ver.semantic_valid,
                                        public_tests_passed=ver.public_tests_passed,
                                        hidden_tests_passed=ver.hidden_tests_passed,
                                        diagnostic_phase=ver.diagnostic_phase,
                                        diagnostic_code=ver.diagnostic_code,
                                        cost_usd=cost,
                                        sandbox_backend=ver.sandbox_backend,
                                        outcome_category=ver.outcome_category,
                                        fuel_used_total=ver.fuel_used_total,
                                        model_revision=str(srv_digest) if srv_digest else None,
                                        truncated=resp.truncated,
                                        timed_out=bool(resp.timed_out or ver.timed_out),
                                    ).to_dict()
                                )
                                if ver.public_tests_passed is True or ver.outcome_category in {
                                    "unsupported_surface",
                                    "infrastructure_error",
                                    "unmeasured",
                                }:
                                    break
                                feedback = ver.public_feedback or f"{ver.diagnostic_phase}:{ver.diagnostic_code}"
                                prev_edit = extracted
        finally:
            if prev_axl_env is None:
                os.environ.pop("AXL_BIN", None)
            else:
                os.environ["AXL_BIN"] = prev_axl_env

        ledger_path = out_dir / "ledger.jsonl"
        ledger_path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + ("\n" if records else ""),
            encoding="utf-8",
        )
        summary = aggregate_attempts(records)
        summary["experiment_id"] = experiment_id
        summary["manifest_sha256"] = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        summary_path = out_dir / "summary.json"
        summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return {
            "plan_only": False,
            "manifest_path": str(manifest_path),
            "ledger_path": str(ledger_path),
            "summary_path": str(summary_path),
            "summary": summary,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="AXL Phase 2C Private Multi-Function Editing-Task Runner.")
    parser.add_argument("--holdout-file", required=True, help="External private 30+30 holdout JSON path (outside public repo)")
    parser.add_argument("--server-kind", choices=["ollama", "llama_cpp", "vllm", "generic"], default="llama_cpp")
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--model", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--experiment-id", default="axl-phase2c-private-edit")
    parser.add_argument("--execute-live", action="store_true", help="Explicitly authorize live local-model execution (default: plan-only)")
    args = parser.parse_args()

    bundle, sha = load_external_holdout(
        args.holdout_file,
        validate_full_protocol=True,
        repo_root=REPO_ROOT,
        public_corpus_path=CORPUS_PATH,
    )
    assert bundle is not None
    adapter = LocalOpenAICompatibleAdapter(args.model, base_url=args.base_url, server_kind=args.server_kind)
    runner = PrivateEditBenchmarkRunner(
        adapter=adapter,
        variants=["infija", "exp04_type_inferred", "exp05_tokenizer_aware_ops", "exp07_fixed_arity_prefix", "arbol", "python", "rust"],
        strategies_by_variant={
            "infija": ["localized_fn_replace", "exp10_structural_patch"],
            "exp04_type_inferred": ["localized_fn_replace", "exp10_structural_patch"],
            "exp05_tokenizer_aware_ops": ["localized_fn_replace", "exp10_structural_patch"],
            "exp07_fixed_arity_prefix": ["localized_fn_replace"],
            "arbol": ["localized_fn_replace"],
            "python": ["localized_fn_replace", "search_replace_hunk", "unified_diff_hunk"],
            "rust": ["localized_fn_replace", "search_replace_hunk", "unified_diff_hunk"],
        },
        require_approved_sandbox=True,
    )
    res = runner.run_edit_suite(
        experiment_id=args.experiment_id,
        edit_tasks=bundle["multifn_edit_tasks"],
        out_dir=Path(args.out_dir),
        holdout_source="external_private_holdout",
        holdout_sha256=sha,
        plan_only=not args.execute_live,
    )
    print(json.dumps({"plan_only": res["plan_only"], "manifest_path": res["manifest_path"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
