"""
External confidential holdout loader & seeded procedural vector generator (P1 #8).

Why this exists:
- Vectors committed to a public GitHub repository (`benchmarks/phase1/test_vectors.json`)
  are development/regression vectors, NOT confidential holdout tests.
- Phase 2 evaluations MUST load confidential held-out tasks/vectors from an external
  private path (`AXL_HOLDOUT_PATH` or `--holdout-file`) and/or generate fresh unseen
  inputs at evaluation time using a private run seed (`AXL_EVAL_SEED`) checked against
  verified reference oracles.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
from pathlib import Path
from typing import Any


I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1

MIN_PRIVATE_GENERATION_TASKS = 30
MIN_PRIVATE_MULTIFN_EDIT_TASKS = 30
REQUIRED_EDIT_SCALE_TIERS = (10, 25, 50, 100)


def _tdiv(a: int, b: int) -> int:
    sign = -1 if (a < 0) ^ (b < 0) else 1
    return sign * (abs(a) // abs(b))


def _trem(a: int, b: int) -> int:
    return a - _tdiv(a, b) * b


def is_path_inside_repo(path: Path, repo_root: Path) -> bool:
    """Return True if `path` resides anywhere inside the public repository tree."""
    try:
        path.resolve().relative_to(repo_root.resolve())
        return True
    except ValueError:
        return False


def validate_private_holdout_bundle(
    bundle: dict[str, Any],
    *,
    source_path: Path | None = None,
    repo_root: Path | None = None,
    public_corpus_path: Path | None = None,
    min_generation_tasks: int = MIN_PRIVATE_GENERATION_TASKS,
    min_edit_tasks: int = MIN_PRIVATE_MULTIFN_EDIT_TASKS,
) -> dict[str, Any]:
    """
    Validate a Phase 2B confidential holdout bundle against scientific & hygiene rules:
    1. Must declare `"visibility": "private_holdout"`.
    2. Must NOT reside inside the public Git repository when `source_path` and `repo_root` are given.
    3. Must contain >=30 generation tasks AND >=30 multi-function editing tasks covering
       module scales 10, 25, 50, and 100 functions.
    4. Must have zero task-ID overlap with the public repository corpus (`corpus_phase1.json`).
    5. Every task must provide >=1 public example vector and >=4 disjoint hidden evaluation vectors.
    """
    errors: list[str] = []
    if bundle.get("visibility") != "private_holdout":
        errors.append("Bundle must declare `visibility == 'private_holdout'`.")
    if source_path is not None and repo_root is not None and is_path_inside_repo(source_path, repo_root):
        errors.append(
            f"Confidential holdout file {source_path} must be stored OUTSIDE the public repository {repo_root}."
        )

    gen_tasks = bundle.get("generation_tasks")
    edit_tasks = bundle.get("multifn_edit_tasks")
    if not isinstance(gen_tasks, list):
        errors.append("Missing list field `generation_tasks`.")
        gen_tasks = []
    if not isinstance(edit_tasks, list):
        errors.append("Missing list field `multifn_edit_tasks`.")
        edit_tasks = []

    if len(gen_tasks) < min_generation_tasks:
        errors.append(f"Expected >= {min_generation_tasks} generation_tasks, got {len(gen_tasks)}.")
    if len(edit_tasks) < min_edit_tasks:
        errors.append(f"Expected >= {min_edit_tasks} multifn_edit_tasks, got {len(edit_tasks)}.")

    public_ids: set[str] = set()
    if public_corpus_path and public_corpus_path.exists():
        pub_doc = json.loads(public_corpus_path.read_text(encoding="utf-8"))
        public_ids = {t["id"] for t in pub_doc.get("tasks", []) if isinstance(t, dict) and "id" in t}

    seen_ids: set[str] = set()
    edit_scales_found: set[int] = set()

    for kind, rows in (("generation", gen_tasks), ("multifn_edit", edit_tasks)):
        for idx, t in enumerate(rows):
            if not isinstance(t, dict):
                errors.append(f"{kind}[{idx}] is not an object.")
                continue
            tid = t.get("id")
            if not isinstance(tid, str) or not tid:
                errors.append(f"{kind}[{idx}] missing string `id`.")
                continue
            if tid in seen_ids:
                errors.append(f"Duplicate holdout task id: {tid!r}.")
            seen_ids.add(tid)
            if tid in public_ids:
                errors.append(f"Contamination violation: holdout task id {tid!r} overlaps public corpus.")
            for req in ("category", "entry_fn", "param_types", "return_type"):
                if req not in t:
                    errors.append(f"{kind}[{tid}] missing required field {req!r}.")
            pub_v = t.get("public_vectors") or []
            hid_v = t.get("hidden_vectors") or []
            if len(pub_v) < 1:
                errors.append(f"{kind}[{tid}] requires >=1 public_vectors.")
            if len(hid_v) < 4:
                errors.append(f"{kind}[{tid}] requires >=4 hidden_vectors, got {len(hid_v)}.")
            pub_args = {json.dumps(v.get("args"), sort_keys=True) for v in pub_v if isinstance(v, dict)}
            hid_args = {json.dumps(v.get("args"), sort_keys=True) for v in hid_v if isinstance(v, dict)}
            if pub_args & hid_args:
                errors.append(f"{kind}[{tid}] overlaps public_vectors and hidden_vectors inputs.")
            if kind == "multifn_edit":
                fn_cnt = t.get("function_count")
                if not isinstance(fn_cnt, int) or fn_cnt < 10:
                    errors.append(f"{kind}[{tid}] missing valid `function_count` (>=10).")
                else:
                    edit_scales_found.add(fn_cnt)
                if "edit_archetype" not in t:
                    errors.append(f"{kind}[{tid}] missing `edit_archetype`.")

    missing_scales = [s for s in REQUIRED_EDIT_SCALE_TIERS if s not in edit_scales_found]
    if missing_scales:
        errors.append(f"multifn_edit_tasks missing required module scale tiers: {missing_scales}.")

    return {
        "valid": len(errors) == 0,
        "generation_task_count": len(gen_tasks),
        "multifn_edit_task_count": len(edit_tasks),
        "edit_scale_tiers_found": sorted(edit_scales_found),
        "public_corpus_overlap_count": len(seen_ids & public_ids),
        "errors": errors,
    }


def load_external_holdout(
    path: Path | str | None = None,
    *,
    validate_full_protocol: bool = False,
    repo_root: Path | None = None,
    public_corpus_path: Path | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """
    Load an external confidential holdout JSON bundle outside the public repository.
    Returns (bundle_dict, sha256_hex) or (None, None) if not configured.
    When `validate_full_protocol=True`, enforces the full Phase 2B 30+30 holdout protocol
    and rejects bundles stored inside the public Git repository.
    """
    target = path or os.environ.get("AXL_HOLDOUT_PATH")
    if not target:
        return None, None
    p = Path(target).resolve()
    if not p.exists():
        raise FileNotFoundError(f"Configured external holdout file not found: {p}")
    raw = p.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    data = json.loads(raw.decode("utf-8"))
    if data.get("visibility") != "private_holdout":
        raise ValueError("External holdout bundle must declare `\"visibility\": \"private_holdout\"`.")
    if validate_full_protocol:
        chk = validate_private_holdout_bundle(
            data,
            source_path=p,
            repo_root=repo_root,
            public_corpus_path=public_corpus_path,
        )
        if not chk["valid"]:
            raise ValueError("Invalid Phase 2B private holdout bundle: " + "; ".join(chk["errors"]))
    return data, digest


def generate_procedural_holdout_vectors(task_id: str, seed: int, count: int = 8) -> list[dict[str, Any]]:
    """
    Deterministically synthesize fresh unseen evaluation vectors from a private evaluation seed
    for supported parameterized tasks (preventing memorization of public repository vectors).
    """
    rng = random.Random(f"{seed}:{task_id}")
    vecs: list[dict[str, Any]] = []

    if task_id == "arith_precedence_linear":
        for _ in range(count):
            a = rng.randint(-10_000, 10_000)
            b = rng.choice([-1, 1]) * rng.randint(1, 500)
            c = rng.randint(-500, 500)
            vecs.append({"args": [a, b, c], "expected": a + b * c - _trem(a, b)})
    elif task_id == "arith_midpoint_trunc":
        # Includes >2^53 boundary pairs where float64 division fails!
        vecs.append({"args": [(1 << 62) + 3, 2], "expected": _tdiv((1 << 62) + 5, 2)})
        vecs.append({"args": [-(1 << 62) - 5, -2], "expected": _tdiv(-(1 << 62) - 7, 2)})
        for _ in range(max(0, count - 2)):
            a = rng.randint(-1_000_000_000, 1_000_000_000)
            b = rng.randint(-1_000_000_000, 1_000_000_000)
            vecs.append({"args": [a, b], "expected": _tdiv(a + b, 2)})
    elif task_id == "rec_factorial":
        for n in rng.sample(range(0, 21), min(count, 21)):
            f = 1
            for k in range(2, n + 1):
                f *= k
            vecs.append({"args": [n], "expected": f})
    elif task_id == "algo_gcd_euclid":
        import math
        for _ in range(count):
            a = rng.randint(1, 1_000_000)
            b = rng.randint(1, 1_000_000)
            vecs.append({"args": [a, b], "expected": math.gcd(a, b)})
    elif task_id == "err_safe_div_sentinel":
        vecs.append({"args": [I64_MIN, -1, 777], "expected": 777})
        vecs.append({"args": [I64_MAX, 0, -999], "expected": -999})
        vecs.append({"args": [I64_MAX, 2, 0], "expected": _tdiv(I64_MAX, 2)})
        for _ in range(max(0, count - 3)):
            a = rng.randint(-(1 << 60), 1 << 60)
            b = rng.choice([0, -1, 1, 3, -7, 13, -29])
            fb = rng.randint(-100, 100)
            exp = fb if (b == 0 or (a == I64_MIN and b == -1)) else _tdiv(a, b)
            vecs.append({"args": [a, b, fb], "expected": exp})
    return vecs
