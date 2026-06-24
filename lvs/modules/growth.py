"""M7: Growth — revenue momentum, EPS trajectory, and margin expansion.

Captures what the IC analysis shows the market actually rewards in UPTREND:
  - Revenue growth rate and multi-year CAGR
  - EPS growth and acceleration (is growth speeding up?)
  - Gross margin expansion (pricing power confirmation)

IC evidence (n=3,023 backtest):
  - Intrinsic is the only surviving positive factor (+0.062***)
  - But intrinsic penalizes high-growth stocks for high P/E
  - Growth module is designed to COMPLEMENT intrinsic by identifying
    stocks where the high P/E is actually justified by compounding growth
"""


def score_growth(d: dict) -> tuple:
    """Score revenue + EPS growth trajectory.

    Returns (score 0-100, detail dict).
    Data used: revenue/revenue_1y/revenue_2y/revenue_3y, eps/eps_1y/eps_2y,
               gm/gm_1y, ni/ni_1y.
    All fields are available from both get_stock_data() and _reconstruct().
    """
    score = 0
    max_score = 0
    detail = {}

    revenue   = d.get("revenue")
    revenue_1y = d.get("revenue_1y")
    revenue_2y = d.get("revenue_2y")
    revenue_3y = d.get("revenue_3y")
    eps    = d.get("eps")
    eps_1y = d.get("eps_1y")
    eps_2y = d.get("eps_2y")
    gm     = d.get("gm")
    gm_1y  = d.get("gm_1y")
    gm_2y  = d.get("gm_2y")
    ni     = d.get("ni")
    ni_1y  = d.get("ni_1y")

    # ── 1. Revenue growth YoY  (0–30 pts) ────────────────────────────────────
    if revenue and revenue_1y and revenue_1y > 0:
        rev_g = (revenue - revenue_1y) / revenue_1y * 100
        detail["rev_growth_1y"] = round(rev_g, 1)
        if   rev_g > 30: pts = 30
        elif rev_g > 20: pts = 25
        elif rev_g > 10: pts = 18
        elif rev_g > 5:  pts = 12
        elif rev_g > 0:  pts = 6
        else:            pts = 0
        score += pts
    max_score += 30

    # ── 2. Revenue 3-yr CAGR  (0–20 pts) ─────────────────────────────────────
    if revenue and revenue_3y and revenue_3y > 0:
        cagr = ((revenue / revenue_3y) ** (1 / 3) - 1) * 100
        detail["rev_cagr_3y"] = round(cagr, 1)
        if   cagr > 20: pts = 20
        elif cagr > 12: pts = 15
        elif cagr > 6:  pts = 10
        elif cagr > 0:  pts = 5
        else:           pts = 0
        score += pts
    elif revenue and revenue_2y and revenue_2y > 0:
        # Fallback: 2yr CAGR
        cagr = ((revenue / revenue_2y) ** (1 / 2) - 1) * 100
        detail["rev_cagr_2y"] = round(cagr, 1)
        if   cagr > 20: pts = 16
        elif cagr > 12: pts = 12
        elif cagr > 6:  pts = 8
        elif cagr > 0:  pts = 4
        else:           pts = 0
        score += pts
    max_score += 20

    # ── 3. EPS growth YoY  (0–25 pts) ────────────────────────────────────────
    if eps is not None and eps_1y is not None:
        if eps_1y > 0 and eps is not None:
            eps_g = (eps - eps_1y) / eps_1y * 100
            detail["eps_growth_1y"] = round(eps_g, 1)
            if   eps_g > 30: pts = 25
            elif eps_g > 20: pts = 20
            elif eps_g > 10: pts = 14
            elif eps_g > 0:  pts = 7
            else:            pts = 0
            score += pts
        elif eps_1y <= 0 and eps is not None and eps > 0:
            # Loss-to-profit turnaround — highly bullish
            detail["eps_turnaround"] = True
            score += 20
    max_score += 25

    # ── 4. EPS acceleration  (0–15 pts) ──────────────────────────────────────
    # Is EPS growing faster than the prior period? (second derivative positive)
    if eps is not None and eps_1y is not None and eps_2y is not None:
        if eps_1y != 0 and eps_2y != 0 and abs(eps_1y) > 0 and abs(eps_2y) > 0:
            g_recent = (eps - eps_1y) / abs(eps_1y) * 100
            g_prior  = (eps_1y - eps_2y) / abs(eps_2y) * 100
            accel = g_recent - g_prior
            detail["eps_accel"] = round(accel, 1)
            if   accel > 20: pts = 15
            elif accel > 8:  pts = 10
            elif accel > 0:  pts = 5
            else:            pts = 0
            score += pts
    max_score += 15

    # ── 5. Gross margin expansion  (0–10 pts) ────────────────────────────────
    # Expanding margins = pricing power = durable growth
    if gm is not None and gm_1y is not None:
        delta = gm - gm_1y
        detail["gm_delta"] = round(delta, 2)
        if   delta > 3:  pts = 10
        elif delta > 1:  pts = 7
        elif delta > 0:  pts = 4
        elif delta > -2: pts = 2
        else:            pts = 0
        score += pts
    elif gm is not None and gm_2y is not None:
        # Fallback: 2yr delta
        delta = gm - gm_2y
        detail["gm_delta_2y"] = round(delta, 2)
        pts = 7 if delta > 3 else (4 if delta > 0 else 0)
        score += pts
    max_score += 10

    # ── Normalize to 0–100 ───────────────────────────────────────────────────
    if max_score == 0:
        return 0, {"error": "no growth data available"}

    final = round(score / max_score * 100, 2)
    detail["raw_score"] = score
    detail["max_score"] = max_score

    return final, detail
