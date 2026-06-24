"""M8: Analyst — earnings revisions, surprise track record, and consensus.

The #1 quant alpha factor in academic literature after price momentum.
Stocks with rising analyst estimates systematically outperform because:
  1. Analysts are slow to revise — positive revisions persist for weeks/months
  2. Earnings surprises exhibit drift (PEAD): beating estimates → further outperformance
  3. Consensus upgrades attract institutional buying flow

Data sources (all via yfinance, live only — not available point-in-time for backtest):
  - ticker.get_eps_revisions()     → upLast7d/30d, downLast7d/30d per period
  - ticker.get_earnings_history()  → last 4 quarters epsEstimate/epsActual/surprisePercent
  - ticker.recommendations_summary → strongBuy/buy/hold/sell/strongSell counts
  - ticker.earnings_estimate       → fwd EPS growth estimate (1y)
  - ticker.analyst_price_targets   → consensus price target upside

Scoring:
  1. EPS revision trend     0–40 pts  (rising estimates = strong buy signal)
  2. Earnings surprise rate 0–30 pts  (consistent beaters = PEAD alpha)
  3. Analyst consensus      0–20 pts  (% buy ratings)
  4. Forward growth signal  0–10 pts  (fwd EPS growth > 15%)
"""

import yfinance as yf


from ..utils import safe_float as _safe_float


def score_analyst(d: dict) -> tuple:
    """Score analyst sentiment for a stock.

    Accepts pre-fetched analyst data fields in d (set by get_stock_data()),
    or fetches live from yfinance if ticker is present and fields are missing.

    Pre-fetched fields (added to d by get_stock_data()):
        analyst_rev_net     — net EPS revisions (up - down, last 30d, all periods)
        analyst_rev_net_7d  — net EPS revisions last 7 days
        analyst_surprise_avg — avg earnings surprise % last 4 quarters
        analyst_beat_rate   — fraction of last 4 quarters where EPS beat estimate
        analyst_buy_pct     — % of analyst ratings that are buy/strong-buy
        analyst_target_upside — % upside to consensus price target
        analyst_fwd_growth  — forward EPS growth estimate (next year, %)

    Returns (score 0-100, detail dict).
    """
    score = 0
    max_score = 0
    detail = {}

    # ── Try to pull from pre-fetched fields first ─────────────────────────────
    rev_net     = _safe_float(d.get("analyst_rev_net"))
    rev_net_7d  = _safe_float(d.get("analyst_rev_net_7d"))
    surprise_avg = _safe_float(d.get("analyst_surprise_avg"))
    beat_rate   = _safe_float(d.get("analyst_beat_rate"))
    buy_pct     = _safe_float(d.get("analyst_buy_pct"))
    fwd_growth  = _safe_float(d.get("analyst_fwd_growth"))
    target_upside = _safe_float(d.get("analyst_target_upside"))

    # ── If any key field is missing, fetch live ───────────────────────────────
    # Skip live fetch during backtesting — analyst data is not point-in-time safe
    ticker_sym = d.get("ticker")
    is_backtest = d.get("backtest", False)
    if ticker_sym and not is_backtest and rev_net is None and surprise_avg is None and buy_pct is None:
        try:
            _fetch_analyst_fields(ticker_sym, d)
            rev_net      = _safe_float(d.get("analyst_rev_net"))
            rev_net_7d   = _safe_float(d.get("analyst_rev_net_7d"))
            surprise_avg = _safe_float(d.get("analyst_surprise_avg"))
            beat_rate    = _safe_float(d.get("analyst_beat_rate"))
            buy_pct      = _safe_float(d.get("analyst_buy_pct"))
            fwd_growth   = _safe_float(d.get("analyst_fwd_growth"))
            target_upside = _safe_float(d.get("analyst_target_upside"))
        except Exception:
            pass

    # ── 1. EPS revision trend  (0–40 pts) ────────────────────────────────────
    # Net revisions = (analysts raising estimates) - (analysts cutting estimates)
    # Positive → market underestimates earnings → stock likely to re-rate higher
    if rev_net is not None:
        detail["rev_net_30d"] = rev_net
        if   rev_net >= 5:  pts = 40
        elif rev_net >= 3:  pts = 32
        elif rev_net >= 1:  pts = 22
        elif rev_net >= 0:  pts = 12
        elif rev_net >= -2: pts = 4
        else:               pts = 0
        score += pts

        # Recency bonus: recent 7d revisions are stronger signal
        if rev_net_7d is not None and rev_net_7d > 0:
            detail["rev_net_7d"] = rev_net_7d
            score += min(8, int(rev_net_7d) * 3)  # up to 8 bonus pts
    max_score += 48  # 40 + up to 8 recency bonus

    # ── 2. Earnings surprise track record  (0–30 pts) ────────────────────────
    # Stocks that consistently beat estimates exhibit Post-Earnings Announcement Drift
    if surprise_avg is not None and beat_rate is not None:
        detail["surprise_avg_pct"] = round(surprise_avg, 2)
        detail["beat_rate_4q"] = round(beat_rate, 2)

        # Beat rate across last 4 quarters
        if   beat_rate >= 0.75: pts_br = 15
        elif beat_rate >= 0.50: pts_br = 10
        elif beat_rate >= 0.25: pts_br = 5
        else:                   pts_br = 0

        # Magnitude of average surprise
        if   surprise_avg > 10: pts_sur = 15
        elif surprise_avg > 5:  pts_sur = 11
        elif surprise_avg > 2:  pts_sur = 7
        elif surprise_avg > 0:  pts_sur = 4
        else:                   pts_sur = 0

        score += pts_br + pts_sur
    max_score += 30

    # ── 3. Analyst consensus  (0–20 pts) ─────────────────────────────────────
    # High buy% → institutional conviction → price support + upgrade optionality
    if buy_pct is not None:
        detail["analyst_buy_pct"] = round(buy_pct, 1)
        if   buy_pct >= 80: pts = 20
        elif buy_pct >= 70: pts = 16
        elif buy_pct >= 60: pts = 11
        elif buy_pct >= 50: pts = 6
        elif buy_pct >= 40: pts = 2
        else:               pts = 0
        score += pts
    max_score += 20

    # ── 4. Forward EPS growth signal  (0–10 pts) ─────────────────────────────
    # Analyst consensus fwd growth > 15% = structural tailwind (not mean-reversion)
    if fwd_growth is not None:
        detail["fwd_eps_growth_pct"] = round(fwd_growth, 1)
        if   fwd_growth > 25: pts = 10
        elif fwd_growth > 15: pts = 7
        elif fwd_growth > 8:  pts = 4
        elif fwd_growth > 0:  pts = 2
        else:                 pts = 0
        score += pts
    max_score += 10

    # ── Price target upside as context (not scored — too noisy) ──────────────
    if target_upside is not None:
        detail["target_upside_pct"] = round(target_upside, 1)

    if max_score == 0:
        return 0, {"error": "no analyst data available"}

    final = round(score / max_score * 100, 2)
    detail["raw_score"] = score
    detail["max_score"] = max_score
    return final, detail


# ─── Data fetcher (called by get_stock_data() and score_analyst live fallback) ──

def fetch_analyst_fields(ticker_sym: str) -> dict:
    """Fetch all analyst fields for a ticker. Returns flat dict of fields."""
    d = {}
    _fetch_analyst_fields(ticker_sym, d)
    return d


def _fetch_analyst_fields(ticker_sym: str, d: dict):
    """Populate analyst fields into d in-place. Silently skips missing data."""
    try:
        tk = yf.Ticker(ticker_sym)
    except Exception:
        return

    # ── EPS revisions ─────────────────────────────────────────────────────────
    # DataFrame: index=period ('0q','+1q','0y','+1y'), columns=upLast7days/upLast30days/downLast30days/downLast7Days
    try:
        revisions = tk.get_eps_revisions()
        if revisions is not None and not revisions.empty:
            net_30d_total = 0
            net_7d_total  = 0
            count = 0
            for period_idx in revisions.index:
                row = revisions.loc[period_idx]
                up30 = _safe_float(row.get("upLast30days"))
                dn30 = _safe_float(row.get("downLast30days"))
                up7  = _safe_float(row.get("upLast7days"))
                # yfinance uses "downLast7Days" (capital D) — check both variants
                dn7  = _safe_float(row.get("downLast7Days") or row.get("downLast7days"))
                if up30 is not None and dn30 is not None:
                    net_30d_total += (up30 - dn30)
                    count += 1
                if up7 is not None and dn7 is not None:
                    net_7d_total += (up7 - dn7)

            d["analyst_rev_net"]    = net_30d_total if count > 0 else None
            d["analyst_rev_net_7d"] = net_7d_total  if count > 0 else None
    except Exception:
        pass

    # ── Earnings surprise history ─────────────────────────────────────────────
    # surprisePercent is a decimal (0.08 = 8%) — multiply by 100
    try:
        hist = tk.get_earnings_history()
        if hist is not None and len(hist) >= 2:
            surprises = []
            for _, row in hist.head(4).iterrows():
                s = _safe_float(row.get("surprisePercent"))
                if s is not None:
                    surprises.append(s * 100)  # decimal → percentage
            if surprises:
                d["analyst_surprise_avg"] = sum(surprises) / len(surprises)
                d["analyst_beat_rate"]    = sum(1 for s in surprises if s > 0) / len(surprises)
    except Exception:
        pass

    # ── Analyst consensus ─────────────────────────────────────────────────────
    try:
        rec = tk.recommendations_summary
        if rec is not None and not rec.empty:
            row = rec.iloc[0]
            strong_buy = int(row.get("strongBuy", 0) or 0)
            buy        = int(row.get("buy",        0) or 0)
            hold       = int(row.get("hold",       0) or 0)
            sell       = int(row.get("sell",       0) or 0)
            strong_sell = int(row.get("strongSell", 0) or 0)
            total = strong_buy + buy + hold + sell + strong_sell
            if total > 0:
                d["analyst_buy_pct"] = (strong_buy + buy) / total * 100
    except Exception:
        pass

    # ── Forward EPS growth ────────────────────────────────────────────────────
    # earnings_estimate: index=period ('+1y','+1q','0q','0y'), columns include 'growth'
    # growth is a decimal (0.34 = 34%) — multiply by 100
    try:
        ee = tk.earnings_estimate
        if ee is not None and not ee.empty:
            # Try next-year then current-year
            for period in ["+1y", "0y", "+1q"]:
                if period in ee.index and "growth" in ee.columns:
                    g = _safe_float(ee.loc[period, "growth"])
                    if g is not None:
                        d["analyst_fwd_growth"] = g * 100  # 0.34 → 34%
                        break
    except Exception:
        pass

    # ── Price target upside ───────────────────────────────────────────────────
    try:
        targets = tk.analyst_price_targets
        if targets is not None:
            mean_target = _safe_float(targets.get("mean") if isinstance(targets, dict) else None)
            price = _safe_float(d.get("price"))
            if mean_target and price and price > 0:
                d["analyst_target_upside"] = (mean_target - price) / price * 100
    except Exception:
        pass
