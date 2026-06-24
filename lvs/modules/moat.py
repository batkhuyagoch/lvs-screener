"""M6: Moat Proxy — Gross margin stability, revenue consistency, ROE persistence."""

import numpy as np


def score_moat(d: dict) -> tuple:
    """Returns (score 0-100, details dict)."""
    gm = d.get("gm")
    gm_1y = d.get("gm_1y")
    gm_2y = d.get("gm_2y")
    gm_3y = d.get("gm_3y")
    revenue = d.get("revenue")
    revenue_1y = d.get("revenue_1y")
    revenue_2y = d.get("revenue_2y")
    revenue_3y = d.get("revenue_3y")
    roe = d.get("roe")
    roe_1y = d.get("roe_1y")
    roe_2y = d.get("roe_2y")
    roe_3y = d.get("roe_3y")

    # 1. Gross margin stability (low CV = pricing power)
    gm_vals = [v for v in [gm, gm_1y, gm_2y, gm_3y] if v is not None]
    gm_stable = 0.0
    if len(gm_vals) >= 3:
        avg = np.mean(gm_vals)
        std = np.std(gm_vals)
        cv = abs(std / avg * 100) if avg != 0 else 100
        if cv < 5:
            gm_stable = 100
        elif cv < 10:
            gm_stable = 75
        elif cv < 20:
            gm_stable = 50
        else:
            gm_stable = 25

    # 2. Revenue growth consistency
    rev_periods = []
    if revenue and revenue_1y and revenue_1y > 0:
        rev_periods.append((revenue - revenue_1y) / revenue_1y)
    if revenue_1y and revenue_2y and revenue_2y > 0:
        rev_periods.append((revenue_1y - revenue_2y) / revenue_2y)
    if revenue_2y and revenue_3y and revenue_3y > 0:
        rev_periods.append((revenue_2y - revenue_3y) / revenue_3y)

    rev_consistency = 0.0
    if rev_periods:
        positive = sum(1 for r in rev_periods if r > 0)
        rev_consistency = (positive / len(rev_periods)) * 100

    # 3. ROE persistence above 15% (cap at 100% to handle low-equity companies)
    roe_vals = [v for v in [roe, roe_1y, roe_2y, roe_3y] if v is not None]
    roe_persist = 0.0
    if roe_vals:
        # Cap ROE at 100% — values above that indicate near-zero equity, not real profitability
        capped = [min(r, 100) for r in roe_vals]
        above_15 = sum(1 for r in capped if 15 <= r <= 100)
        roe_persist = (above_15 / len(capped)) * 100

    score = (gm_stable + rev_consistency + roe_persist) / 3.0
    label = "WIDE" if score >= 80 else ("NARROW" if score >= 50 else "NONE")

    return score, {
        "label": label,
        "gm_stability": round(gm_stable, 1),
        "rev_consistency": round(rev_consistency, 1),
        "roe_persistence": round(roe_persist, 1),
        "gm_values": [round(v, 1) for v in gm_vals] if gm_vals else [],
        "roe_values": [round(v, 1) for v in roe_vals] if roe_vals else [],
    }
