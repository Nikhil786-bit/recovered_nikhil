"""Small, dependency-free statistics helpers used by the benchmark scorer.

All functions are pure and deterministic (bootstrap takes an explicit seed).
"""

from __future__ import annotations

import math
import random
from typing import Any, Iterable


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value from discordant pair counts.

    ``b`` = model A correct / model B wrong.
    ``c`` = model A wrong / model B correct.
    Under H0, discordant pairs follow Binomial(b + c, 0.5).
    """
    if b < 0 or c < 0:
        raise ValueError("b and c must be non-negative")
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / float(2 ** n)
    return min(1.0, 2.0 * tail)


def paired_mcnemar(flags_a: dict[Any, bool], flags_b: dict[Any, bool]) -> dict[str, Any]:
    """McNemar exact test on aligned per-field correctness maps.

    Keys present in only one map are ignored (unpaired).
    """
    keys = sorted(set(flags_a) & set(flags_b), key=lambda k: str(k))
    b = c = agree = 0
    for key in keys:
        a = bool(flags_a[key])
        bb = bool(flags_b[key])
        if a and not bb:
            b += 1
        elif bb and not a:
            c += 1
        else:
            agree += 1
    p = mcnemar_exact(b, c)
    return {
        "n_paired": len(keys),
        "n_agree": agree,
        "b_a_correct_b_wrong": b,
        "c_a_wrong_b_correct": c,
        "p_value": p,
        "significant": bool(p < 0.05),
    }


def bootstrap_accuracy_ci(
    flags: Iterable[bool],
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = 12345,
) -> dict[str, float | int | None]:
    """Percentile bootstrap 95% CI for field accuracy (resampling fields)."""
    values = [bool(x) for x in flags]
    n = len(values)
    if n == 0:
        return {"n": 0, "accuracy": None, "ci_low": None, "ci_high": None, "n_boot": n_boot}
    point = sum(values) / n
    rng = random.Random(seed)
    stats = []
    for _ in range(int(n_boot)):
        sample = rng.choices(values, k=n)
        stats.append(sum(sample) / n)
    stats.sort()
    if int(n_boot) <= 1:
        lo = hi = stats[0]
    else:
        lo_idx = max(0, int(math.floor((alpha / 2.0) * (len(stats) - 1))))
        hi_idx = min(len(stats) - 1, int(math.ceil((1.0 - alpha / 2.0) * (len(stats) - 1))))
        lo, hi = stats[lo_idx], stats[hi_idx]
    return {
        "n": n,
        "accuracy": point,
        "ci_low": lo,
        "ci_high": hi,
        "n_boot": int(n_boot),
    }


def wilson_lower_fallback(correct: int, n: int, z: float = 1.96) -> float:
    """Wilson score lower bound, used only if verifier.wilson_lower is absent."""
    if n <= 0:
        return 0.0
    p = correct / n
    denom = 1.0 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    lower = (centre - margin) / denom
    return max(0.0, min(1.0, lower))


def normalize_wilson_value(value: Any) -> float | None:
    """Accept either a 0..1 proportion or a 0..100 percentage."""
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v > 1.0 and v <= 100.0:
        v = v / 100.0
    return max(0.0, min(1.0, v))


__all__ = [
    "bootstrap_accuracy_ci",
    "mcnemar_exact",
    "normalize_wilson_value",
    "paired_mcnemar",
    "wilson_lower_fallback",
]
