"""M2: Intrinsic Value — Graham + Buffett DCF-lite with yield normalization.

Fixed: Uses multi-year growth averaging and revenue growth as proxy
when EPS growth is noisy from buybacks/one-time items.
"""

import math


def score_intrinsic(d: dict, aaa_yield: float = 4.5, base_mult: float = 8.5,
                    growth_mult: float = 2.0, discount_rate: float = 10.0) -> tuple:
    """Returns (score 0-100, details dict)."""
    eps = d.get("eps")
    price = d.get("price")
    eps_1y = d.get("eps_1y")
    eps_2y = d.get("eps_2y")
    ni = d.get("ni")
    dep_amort = d.get("dep_amort")
    capex = d.get("capex")
    shares = d.get("shares")
    revenue = d.get("revenue")
    revenue_1y = d.get("revenue_1y")
    revenue_2y = d.get("revenue_2y")

    if not eps or eps <= 0 or not price or price <= 0:
        return 0, {"error": "no positive EPS or price"}

    # EPS growth — use best available estimate
    eps_g1 = None
    if eps_1y and eps_1y > 0:
        eps_g1 = ((eps - eps_1y) / abs(eps_1y)) * 100

    eps_g2 = None
    if eps_1y and eps_2y and eps_2y > 0:
        eps_g2 = ((eps_1y - eps_2y) / abs(eps_2y)) * 100

    # Revenue growth (more stable than EPS for buyback-heavy companies)
    rev_g1 = None
    if revenue and revenue_1y and revenue_1y > 0:
        rev_g1 = ((revenue - revenue_1y) / revenue_1y) * 100

    rev_g2 = None
    if revenue_1y and revenue_2y and revenue_2y > 0:
        rev_g2 = ((revenue_1y - revenue_2y) / revenue_2y) * 100

    # Best growth estimate: blend EPS and revenue growth, multi-year average
    growth_estimates = []
    if eps_g1 is not None:
        growth_estimates.append(eps_g1)
    if eps_g2 is not None:
        growth_estimates.append(eps_g2)
    if rev_g1 is not None:
        growth_estimates.append(rev_g1)
    if rev_g2 is not None:
        growth_estimates.append(rev_g2)

    if growth_estimates:
        # Use median to reduce outlier impact
        growth_estimates.sort()
        mid = len(growth_estimates) // 2
        if len(growth_estimates) % 2 == 0:
            blended_growth = (growth_estimates[mid - 1] + growth_estimates[mid]) / 2
        else:
            blended_growth = growth_estimates[mid]
    else:
        blended_growth = 0

    growth_rate = max(blended_growth, 0)

    # Yield normalization (cap between 0.6 and 1.8)
    yield_adj = max(min(4.4 / aaa_yield, 1.8), 0.6)

    # Graham formula: V = EPS × (base + growth_mult × g) × yield_adj
    graham_iv = eps * (base_mult + growth_mult * min(growth_rate, 25)) * yield_adj

    # Owner earnings (Buffett): NI + D&A - CapEx
    owner_earn = None
    if ni is not None and dep_amort is not None and capex is not None:
        owner_earn = ni + dep_amort - abs(capex)

    owner_earn_ps = None
    if owner_earn is not None and shares and shares > 0:
        owner_earn_ps = owner_earn / shares

    # Buffett DCF-lite: Owner Earnings / (discount - sustainable growth)
    sust_growth = min(growth_rate, discount_rate - 1)
    buffett_iv = None
    if owner_earn_ps and owner_earn_ps > 0:
        denom = discount_rate / 100 - sust_growth / 100
        if denom > 0.01:
            buffett_iv = owner_earn_ps / denom

    # Blended intrinsic value
    if graham_iv and buffett_iv:
        intrinsic_v = (graham_iv + buffett_iv) / 2
    elif graham_iv:
        intrinsic_v = graham_iv
    elif buffett_iv:
        intrinsic_v = buffett_iv
    else:
        intrinsic_v = None

    # Margin of safety
    mos = None
    if intrinsic_v and intrinsic_v > 0:
        mos = ((intrinsic_v - price) / intrinsic_v) * 100

    # Score
    if mos is None:
        score = 0.0
    elif mos > 50:
        score = 100
    elif mos > 30:
        score = 85
    elif mos > 15:
        score = 70
    elif mos > 0:
        score = 50
    elif mos > -20:
        score = 25
    else:
        score = 0

    return score, {
        "graham_iv": round(graham_iv, 2) if graham_iv else None,
        "buffett_iv": round(buffett_iv, 2) if buffett_iv else None,
        "intrinsic_v": round(intrinsic_v, 2) if intrinsic_v else None,
        "margin_of_safety": round(mos, 2) if mos else None,
        "yield_adj": round(yield_adj, 3),
        "blended_growth": round(blended_growth, 2),
        "eps_growth_1y": round(eps_g1, 2) if eps_g1 is not None else None,
        "rev_growth_1y": round(rev_g1, 2) if rev_g1 is not None else None,
    }
