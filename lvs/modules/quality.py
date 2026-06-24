"""M5: FCF Quality + Buyback Yield (Shareholder Yield)."""


def score_quality(d: dict) -> tuple:
    """Returns (score 0-100, details dict)."""
    fcf = d.get("fcf")
    fcf_1y = d.get("fcf_1y")
    ni = d.get("ni")
    shares = d.get("shares")
    shares_1y = d.get("shares_1y")
    price = d.get("price")
    dps = d.get("dps")

    # FCF per share & yield
    fcf_ps = (fcf / shares) if fcf and shares and shares > 0 else None
    fcf_yield = (fcf_ps / price * 100) if fcf_ps and price and price > 0 else None

    # FCF / Net Income ratio (earnings quality)
    fcf_ni = (fcf / ni) if fcf and ni and ni > 0 else None

    # FCF growth
    fcf_growth = None
    if fcf and fcf_1y and fcf_1y > 0:
        fcf_growth = ((fcf - fcf_1y) / fcf_1y) * 100

    # Buyback yield (share reduction)
    buyback_yield = 0.0
    if shares_1y and shares and shares_1y > 0:
        buyback_yield = ((shares_1y - shares) / shares_1y) * 100

    # Dividend yield
    div_yield = (dps / price * 100) if dps and dps > 0 and price and price > 0 else 0
    total_sh_yield = buyback_yield + div_yield

    # Score components
    def fy_sc(v):
        if v is None: return 0
        if v > 8: return 100
        if v > 5: return 80
        if v > 3: return 60
        if v > 1: return 40
        if v > 0: return 20
        return 0

    def fq_sc(v):
        if v is None: return 0
        if v > 1.2: return 100
        if v > 0.8: return 75
        if v > 0.5: return 50
        if v > 0: return 25
        return 0

    def fg_sc(v):
        if v is None: return 0
        if v > 20: return 100
        if v > 10: return 75
        if v > 0: return 50
        return 0

    def bb_sc(v):
        if v is None: return 0
        if v > 5: return 100
        if v > 3: return 80
        if v > 1: return 60
        if v > 0: return 40
        if v > -1: return 20
        return 0

    # Weighted: 80% original FCF metrics, 20% buyback
    fcf_base = (fy_sc(fcf_yield) + fq_sc(fcf_ni) + fg_sc(fcf_growth)) / 3.0
    score = fcf_base * 0.8 + bb_sc(buyback_yield) * 0.2

    return score, {
        "fcf_yield": round(fcf_yield, 2) if fcf_yield else None,
        "fcf_ni_ratio": round(fcf_ni, 2) if fcf_ni else None,
        "fcf_growth": round(fcf_growth, 2) if fcf_growth else None,
        "buyback_yield": round(buyback_yield, 2),
        "total_shareholder_yield": round(total_sh_yield, 2),
    }
