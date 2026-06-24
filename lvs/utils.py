"""Shared helpers used across modules."""

import math


def safe_float(val):
    """Convert to float; return None for NaN, inf, or unconvertible values."""
    if val is None:
        return None
    try:
        v = float(val)
        return None if (math.isnan(v) or math.isinf(v)) else v
    except (TypeError, ValueError):
        return None
