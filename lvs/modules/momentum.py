"""M4: Earnings Momentum + Sector Relative Strength."""


def score_momentum(d: dict) -> tuple:
    """Returns (score 0-100, details dict)."""
    eps = d.get("eps")
    eps_1y = d.get("eps_1y")
    eps_2y = d.get("eps_2y")
    revenue = d.get("revenue")
    revenue_1y = d.get("revenue_1y")
    roe = d.get("roe")
    roe_1y = d.get("roe_1y")
    stock_ret_60 = d.get("stock_ret_60")
    sector_ret_60 = d.get("sector_ret_60")

    revenue_2y = d.get("revenue_2y")

    # Revenue growth — use 2-year CAGR if 1-year is negative (smooths cycles)
    rev_growth = None
    if revenue and revenue_1y and revenue_1y > 0:
        rev_growth = ((revenue - revenue_1y) / revenue_1y) * 100
    # If 1yr is negative but 2yr CAGR is positive, use that instead
    if rev_growth is not None and rev_growth < 0 and revenue and revenue > 0 and revenue_2y and revenue_2y > 0:
        cagr_2y = ((revenue / revenue_2y) ** 0.5 - 1) * 100
        if cagr_2y > 0:
            rev_growth = cagr_2y  # Override with 2yr CAGR

    # EPS growth — same 2-year smoothing
    eps_g1 = None
    if eps and eps_1y and eps_1y > 0:
        eps_g1 = ((eps - eps_1y) / abs(eps_1y)) * 100
    if eps_g1 is not None and eps_g1 < 0 and eps and eps > 0 and eps_2y and eps_2y > 0:
        eps_cagr = ((eps / eps_2y) ** 0.5 - 1) * 100
        if eps_cagr > 0:
            eps_g1 = eps_cagr

    eps_g2 = None
    if eps_1y and eps_2y and eps_2y > 0:
        eps_g2 = ((eps_1y - eps_2y) / abs(eps_2y)) * 100

    # EPS acceleration
    eps_accel = (eps_g1 - eps_g2) if eps_g1 is not None and eps_g2 is not None else None

    # ROE improvement
    roe_imp = (roe - roe_1y) if roe is not None and roe_1y is not None else None

    # Relative strength — use peer comparison if available, sector ETF fallback
    peer_rs = d.get("peer_rs")
    rel_strength = peer_rs  # Already computed as stock_return - peer_avg_return
    if rel_strength is None and stock_ret_60 is not None and sector_ret_60 is not None:
        rel_strength = stock_ret_60 - sector_ret_60
    comp_type = d.get("comp_type", "etf")
    comp_label = d.get("comp_label", "?")

    # Score components
    def rev_sc(v):
        if v is None: return 0
        if v > 20: return 100
        if v > 10: return 75
        if v > 5: return 50
        if v > 0: return 25
        return 0

    def eps_sc(v):
        if v is None: return 0
        if v > 25: return 100
        if v > 15: return 80
        if v > 5: return 60
        if v > 0: return 40
        if v > -10: return 20
        return 0

    def accel_sc(v):
        if v is None: return 0
        if v > 10: return 100
        if v > 0: return 70
        if v > -10: return 40
        return 10

    def roe_sc(v):
        if v is None: return 0
        if v > 5: return 100
        if v > 0: return 70
        if v > -5: return 40
        return 10

    raw = (rev_sc(rev_growth) + eps_sc(eps_g1) + accel_sc(eps_accel) + roe_sc(roe_imp)) / 4.0

    # RS adjustment
    rel_adj = 0.0
    if rel_strength is not None:
        if rel_strength > 5:
            rel_adj = 8.0
        elif rel_strength > 0:
            rel_adj = 4.0
        elif rel_strength < -10:
            rel_adj = -8.0

    score = max(min(raw + rel_adj, 100), 0)

    return score, {
        "rev_growth": round(rev_growth, 2) if rev_growth else None,
        "eps_growth": round(eps_g1, 2) if eps_g1 else None,
        "eps_accel": round(eps_accel, 2) if eps_accel else None,
        "roe_trend": round(roe_imp, 2) if roe_imp else None,
        "rel_strength": round(rel_strength, 2) if rel_strength else None,
        "rs_adjustment": rel_adj,
        "comparison_type": comp_type,
        "compared_to": comp_label,
    }
