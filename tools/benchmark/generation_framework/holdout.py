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


def _tdiv(a: int, b: int) -> int:
    sign = -1 if (a < 0) ^ (b < 0) else 1
    return sign * (abs(a) // abs(b))


def _trem(a: int, b: int) -> int:
    return a - _tdiv(a, b) * b


def load_external_holdout(path: Path | str | None = None) -> tuple[dict[str, Any] | None, str | None]:
    """
    Load an external confidential holdout JSON bundle outside the public repository.
    Returns (bundle_dict, sha256_hex) or (None, None) if not configured.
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
