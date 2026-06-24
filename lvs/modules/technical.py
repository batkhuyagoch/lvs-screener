"""M9: Technical / Market Microstructure signals.

Four signals that academic research shows predict returns beyond fundamentals:

  1. ADX trend strength    — Elder (1986): ADX>25 + DMP>DMN = confirmed uptrend.
                             Filters choppy markets where factor alphas decay.
  2. 52-week high proximity — George & Hwang (2004): stocks near their 52-week high
                             outperform by ~3%/yr due to anchoring + breakout flow.
  3. Short interest        — Asquith et al. (2005): high short + improving price =
                             squeeze fuel. Low short = uninhibited upside.
  4. Institutional ownership — smart money validation; high inst% = price support.

Data fields (pre-computed in get_stock_data()):
    adx_14        — 14-period Average Directional Index
    adx_dmp       — +DI (directional movement positive)
    adx_dmn       — -DI (directional movement negative)
    below_hi52    — % price is below its 52-week high (0 = AT high, 30 = 30% below)
    short_float   — short interest as % of float
    inst_pct      — % held by institutions

Scoring:
  1. ADX trend strength    0–30 pts
  2. 52-week high proximity 0–25 pts
  3. Short interest setup  0–25 pts
  4. Institutional ownership 0–20 pts
"""


from ..utils import safe_float as _safe_float


def score_technical(d: dict) -> tuple:
    """Score technical/microstructure signals for a stock.

    Returns (score 0-100, detail dict).
    """
    score = 0
    detail = {}

    adx    = _safe_float(d.get("adx_14"))
    dmp    = _safe_float(d.get("adx_dmp"))
    dmn    = _safe_float(d.get("adx_dmn"))
    below  = _safe_float(d.get("below_hi52"))   # % below 52wk high (0 = at high)
    short_float = _safe_float(d.get("short_float"))  # % of float short
    inst   = _safe_float(d.get("inst_pct"))           # % held by institutions

    price  = _safe_float(d.get("price"))
    sma50  = _safe_float(d.get("sma50"))
    above_sma50 = (price > sma50) if price and sma50 else False

    # ── 1. ADX trend strength  (0–30 pts) ────────────────────────────────────
    # Confirmed uptrend (ADX>25 + DMP>DMN) = trend is real, not noise
    if adx is not None and dmp is not None and dmn is not None:
        detail["adx"] = round(adx, 1)
        detail["dmp"] = round(dmp, 1)
        detail["dmn"] = round(dmn, 1)
        up = dmp > dmn
        if   adx > 35 and up:  pts = 30   # very strong confirmed uptrend
        elif adx > 25 and up:  pts = 22   # confirmed uptrend
        elif adx > 20 and up:  pts = 14   # building uptrend
        elif adx > 20 and not up: pts = 5  # strong trend but downward
        elif adx > 15:         pts = 8    # weak trend
        else:                  pts = 3    # choppy / no trend
        score += pts
    elif adx is not None:
        # Have ADX but not DI lines
        detail["adx"] = round(adx, 1)
        score += 8 if adx > 20 else 3

    # ── 2. 52-week high proximity  (0–25 pts) ─────────────────────────────────
    # George & Hwang (2004): near-high stocks attract breakout buyers and
    # short-covering; analyst upgrades cluster around new highs
    if below is not None:
        detail["below_hi52_pct"] = round(below, 1)
        if   below < 3:   pts = 25   # at/just below new 52-week high
        elif below < 8:   pts = 20
        elif below < 15:  pts = 14
        elif below < 25:  pts = 8
        else:             pts = 3    # well below high = momentum headwind
        score += pts

    # ── 3. Short interest squeeze setup  (0–25 pts) ──────────────────────────
    # Low short = uninhibited upside.  High short + rising price = squeeze fuel.
    if short_float is not None:
        detail["short_float_pct"] = round(short_float, 1)
        if short_float > 20 and above_sma50:
            pts = 25  # classic squeeze setup: heavy short + recovering price
        elif short_float > 15 and above_sma50:
            pts = 20
        elif short_float > 10 and above_sma50:
            pts = 14
        elif short_float < 3:
            pts = 18  # very clean — institutions not worried enough to short
        elif short_float < 6:
            pts = 13  # normal / healthy
        elif short_float < 10:
            pts = 8   # slightly elevated
        elif short_float > 15 and not above_sma50:
            pts = 2   # high short + falling price = distress risk
        else:
            pts = 5   # moderately elevated, below SMA50
        score += pts
    else:
        score += 8   # unknown short interest → neutral 8 pts

    # ── 4. Institutional ownership  (0–20 pts) ───────────────────────────────
    # High institutional ownership = validated by smart money + price support
    if inst is not None:
        detail["inst_pct"] = round(inst, 1)
        if   inst > 80: pts = 20
        elif inst > 65: pts = 16
        elif inst > 50: pts = 12
        elif inst > 35: pts = 7
        elif inst > 20: pts = 3
        else:           pts = 1
        score += pts

    score = max(0, min(100, score))
    detail["raw_score"] = score
    return float(score), detail
