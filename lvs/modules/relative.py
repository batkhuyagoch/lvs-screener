"""M1: Relative Self-Value — Is the stock cheap vs its own history?"""


def score_relative(d: dict) -> tuple:
    """Returns (score 0-100, details dict)."""
    price = d.get("price")
    pe = d.get("pe")
    pb = d.get("pb")
    hi52 = d.get("hi52")
    lo52 = d.get("lo52")
    price_1y = d.get("price_1y")
    eps = d.get("eps")
    eps_1y = d.get("eps_1y")
    bvps = d.get("bvps")

    # P/E 1 year ago
    pe_1y = (price_1y / eps_1y) if price_1y and eps_1y and eps_1y > 0 else None
    pb_1y = None  # Would need BVPS 1yr ago, approximate from data

    # P/E discount vs own history
    pe_disc = ((pe_1y - pe) / pe_1y * 100) if pe and pe_1y and pe_1y > 0 else None
    pb_disc = None  # Limited data

    # 52-week range position
    price_disc = 50.0
    if hi52 and lo52 and price and hi52 != lo52:
        price_disc = (1 - (price - lo52) / (hi52 - lo52)) * 100

    # Score components
    def tier(val):
        if val is None:
            return 0.0
        if val > 30: return 100
        if val > 15: return 75
        if val > 0: return 50
        if val > -15: return 25
        return 0

    s1 = tier(pe_disc)
    s3 = 100 if price_disc > 60 else (75 if price_disc > 40 else (50 if price_disc > 25 else (25 if price_disc > 10 else 0)))

    score = (s1 + s3) / 2.0

    return score, {
        "pe_discount": round(pe_disc, 2) if pe_disc else None,
        "price_position_52w": round(price_disc, 2),
        "pe_1y": round(pe_1y, 2) if pe_1y else None,
    }
