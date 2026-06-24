"""M3: Piotroski F-Score + Directional Momentum."""


def score_piotroski(d: dict) -> tuple:
    """Returns (score 0-100, details dict) with F-Score direction."""

    def _bool(val):
        return val is not None

    ni = d.get("ni")
    roe = d.get("roe")
    op_cf = d.get("op_cf")
    de = d.get("de")
    de_1y = d.get("de_1y")
    cr = d.get("cr")
    cr_1y = d.get("cr_1y")
    shares = d.get("shares")
    shares_1y = d.get("shares_1y")
    gm = d.get("gm")
    gm_1y = d.get("gm_1y")
    revenue = d.get("revenue")
    revenue_1y = d.get("revenue_1y")
    total_assets = d.get("total_assets")
    total_assets_1y = d.get("total_assets_1y")

    # Current F-Score (9 points)
    f1 = 1 if ni and ni > 0 else 0
    f2 = 1 if roe and roe > 0 else 0
    f3 = 1 if op_cf and op_cf > 0 else 0
    f4 = 1 if op_cf and ni and op_cf > ni else 0
    f5 = 1 if de is not None and de_1y is not None and de <= de_1y else 0
    f6 = 1 if cr is not None and cr_1y is not None and cr >= cr_1y else 0
    f7 = 1 if shares is not None and shares_1y is not None and shares <= shares_1y else 0
    f8 = 1 if gm is not None and gm_1y is not None and gm >= gm_1y else 0

    # Asset turnover
    at_now = (revenue / total_assets) if revenue and total_assets and total_assets > 0 else None
    at_1y = (revenue_1y / total_assets_1y) if revenue_1y and total_assets_1y and total_assets_1y > 0 else None
    f9 = 1 if at_now is not None and at_1y is not None and at_now >= at_1y else 0

    f_now = f1 + f2 + f3 + f4 + f5 + f6 + f7 + f8 + f9

    # Prior period F-Score — use 1yr-ago data where available, else 0 (not current-year proxy)
    ni_1y = d.get("ni_1y")
    roe_1y = d.get("roe_1y")
    op_cf_1y = None  # not available from yfinance annual; default 0
    de_2y = None     # not available; default 0
    cr_2y = None     # not available; default 0
    shares_2y = d.get("shares_2y") if hasattr(d, "get") else None
    gm_2y = d.get("gm_2y")

    f1_prev = 1 if ni_1y and ni_1y > 0 else 0
    f2_prev = 1 if roe_1y and roe_1y > 0 else 0
    f3_prev = 0   # op_cf 1yr ago not available
    f4_prev = 0   # op_cf vs ni 1yr ago not available
    f5_prev = 0   # de trend 1yr ago not available
    f6_prev = 0   # cr trend 1yr ago not available
    f7_prev = 0   # dilution 1yr ago not available
    f8_prev = 1 if (gm_1y is not None and gm_2y is not None and gm_1y >= gm_2y) else 0
    f9_prev = 0   # asset turnover 1yr ago not available

    f_prev = f1_prev + f2_prev + f3_prev + f4_prev + f5_prev + f6_prev + f7_prev + f8_prev + f9_prev

    f_change = f_now - f_prev

    # Direction label
    if f_change >= 2:
        f_dir = "ACCEL"
    elif f_change == 1:
        f_dir = "IMPROVING"
    elif f_change == 0:
        f_dir = "STABLE"
    elif f_change == -1:
        f_dir = "SOFTENING"
    else:
        f_dir = "DECLINING"

    # Momentum adjustment
    piot_adj = {2: 10, 1: 5, 0: 0, -1: -5}.get(f_change, -10 if f_change <= -2 else 10)

    raw = f_now / 9.0 * 100
    score = max(min(raw + piot_adj, 100), 0)

    return score, {
        "f_score": f_now,
        "f_prev": f_prev,
        "f_change": f_change,
        "f_direction": f_dir,
        "components": {
            "positive_ni": f1, "positive_roe": f2, "positive_cf": f3,
            "cf_gt_ni": f4, "decreasing_debt": f5, "improving_cr": f6,
            "no_dilution": f7, "improving_gm": f8, "improving_turnover": f9,
        }
    }
