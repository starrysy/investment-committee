"""Shared low-level coercion helpers.

Kept dependency-free (stdlib only) so any module — including ``config`` — can
import from here without risking an import cycle.
"""
from __future__ import annotations

import math
from typing import Any


def coerce_float(value: Any) -> float | None:
    """Best-effort float conversion.

    Returns ``None`` for ``None``, non-numeric input, NaN, or infinities so
    callers never have to special-case those downstream.
    """
    if value is None:
        return None
    try:
        amount = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if math.isnan(amount) or math.isinf(amount):
        return None
    return amount
