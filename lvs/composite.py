"""Composite score: aggregates 6 modules + safety layers + sizing.

Uses regime-adaptive weights by default, or investor-profile weights.
See RESEARCH.md for regime methodology.
See investor_profiles.py for investor type definitions.
"""

import yfinance as yf

from .modules import (
    score_relative, score_intrinsic, score_piotroski,
    score_momentum, score_quality, score_moat, score_growth, score_analyst,
    score_technical,
)
from .safety import check_distress, check_dividend_risk, check_falling_knife, check_accruals


# Regime-specific weights — SLSQP + OLS optimized (Apr 2026 backtest, n=3,023 picks).
# OLS factor analysis results:
#   UPTREND (n=2,309): intrinsic +0.079***, moat -0.220***, relative -0.158***, piotroski -0.136***
#   BEAR    (n=504):   momentum +0.705***, intrinsic +0.181**, quality -0.262***
#   Growth module added (Apr 2026): targets revenue/EPS compounders missed by value factors.
#
# Key changes from prior version:
#   - Added "growth" weight (7th module) — captures AI/tech/high-growth stocks
#   - UPTREND: moat → 0.0 (IC=-0.220***), piotroski → 0.0 (IC=-0.136***), relative → 0.0
#   - UPTREND: growth dominant alongside intrinsic
#   - BEAR: momentum dominant (confirmed by SLSQP), growth trimmed
REGIME_WEIGHTS = {
    "DOWNTURN": {
        # Capital preservation. Analyst revisions early warning for earnings cuts.
        # Growth and momentum filter for companies holding up fundamentally.
        # Technical: ADX+52wk high helps find stocks resisting the downtrend.
        "relative": 0.05, "intrinsic": 0.5, "piotroski": 0.3,
        "momentum": 0.6, "quality": 0.2, "moat": 0.05, "growth": 0.3,
        "analyst": 0.4, "technical": 0.2,
    },
    "BEAR": {
        # Momentum (already bottoming) + quality (survival). Analyst revisions
        # as contrarian signal — heavily cut estimates = capitulation = buy.
        # Technical weight low — ADX/52wk signals unreliable in sustained bear.
        "relative": 0.2, "intrinsic": 0.2, "piotroski": 0.05,
        "momentum": 0.6, "quality": 0.5, "moat": 0.05, "growth": 0.1,
        "analyst": 0.3, "technical": 0.1,
    },
    "RECOVERY": {
        # Intrinsic + growth: value stocks with recovering earnings.
        # Analyst upgrades confirm the turn. Kill moat — defensives lag recoveries.
        # Technical: ADX breakout + 52wk high proximity = recovery confirmation.
        "relative": 0.15, "intrinsic": 0.8, "piotroski": 0.1,
        "momentum": 0.5, "quality": 0.1, "moat": 0.0, "growth": 0.7,
        "analyst": 0.6, "technical": 0.3,
    },
    "UPTREND": {
        # OLS-informed: kill moat/piotroski/relative (all IC < -0.13***).
        # Analyst revisions = #1 factor in bull markets (rising estimates → re-rating).
        # Growth + intrinsic confirm the fundamental case.
        # Technical: ADX + 52wk high confirm the trend is real (not noise).
        "relative": 0.0, "intrinsic": 0.6, "piotroski": 0.0,
        "momentum": 0.2, "quality": 0.05, "moat": 0.0, "growth": 0.8,
        "analyst": 1.0, "technical": 0.4,
    },
}

# Per-date regime cache: {as_of_date_str: regime}
# Live regime uses key = None.
_regime_cache: dict = {}
# SPX history cache (10y window, one fetch per process)
_spx_history = None


def _get_spx_history():
    """Return cached SPX close series covering the last 10 years."""
    global _spx_history
    if _spx_history is None:
        try:
            _spx_history = yf.Ticker("^GSPC").history(period="10y")
        except Exception:
            _spx_history = None
    return _spx_history


def _classify_regime(close_series) -> str:
    """Apply regime rules to a close-price series ending at the evaluation date."""
    if close_series is None or len(close_series) == 0:
        return "UPTREND"

    current = float(close_series.iloc[-1])
    sma50  = float(close_series.rolling(50).mean().iloc[-1])  if len(close_series) >= 50  else current
    sma200 = float(close_series.rolling(200).mean().iloc[-1]) if len(close_series) >= 200 else current
    mo3 = (current - float(close_series.iloc[-63])) / float(close_series.iloc[-63]) * 100 if len(close_series) >= 63 else 0
    hi52 = float(close_series.tail(252).max())
    drawdown = (current - hi52) / hi52 * 100 if hi52 else 0

    if current < sma200 and sma50 < sma200 and drawdown < -15:
        return "BEAR"
    if current < sma200 or (current < sma50 and sma50 < sma200):
        return "DOWNTURN"
    if current > sma200 and sma50 < sma200 and mo3 > 0:
        return "RECOVERY"
    return "UPTREND"


def _detect_regime(as_of_date: str = None) -> str:
    """Detect market regime, optionally as of a historical date.

    as_of_date: ISO string "YYYY-MM-DD". If None, uses the latest close.
    """
    cache_key = as_of_date or "__live__"
    if cache_key in _regime_cache:
        return _regime_cache[cache_key]

    try:
        hist = _get_spx_history()
        if hist is None or hist.empty:
            _regime_cache[cache_key] = "UPTREND"
            return "UPTREND"

        close = hist["Close"]
        if as_of_date:
            import pandas as pd
            cutoff = pd.Timestamp(as_of_date)
            if close.index.tz is not None:
                cutoff = cutoff.tz_localize(close.index.tz)
            close = close[close.index <= cutoff]
            if len(close) == 0:
                _regime_cache[cache_key] = "UPTREND"
                return "UPTREND"

        regime = _classify_regime(close)
        _regime_cache[cache_key] = regime
        return regime

    except Exception:
        _regime_cache[cache_key] = "UPTREND"
        return "UPTREND"


def _get_regime_weights(d):
    """Get weights appropriate for the market regime on this stock's as-of date."""
    as_of = d.get("as_of_date") if d else None
    regime = _detect_regime(as_of)
    return REGIME_WEIGHTS.get(regime, REGIME_WEIGHTS["UPTREND"])


def get_current_regime():
    """Public function to check what regime the system is using (live)."""
    return _detect_regime()


def score_stock(d: dict, weights=None, investor_type: str = None, regime_blend: float = 0.3) -> dict:
    """Score a single stock. Returns full result dict.

    Args:
        d: Stock data dict from get_stock_data()
        weights: Explicit weight dict (overrides everything if provided)
        investor_type: One of "GRAHAM", "BUFFETT", "LYNCH", "GREENBLATT",
                       "MINERVINI", "DIVIDEND", "TEMPLETON" — or None for regime-adaptive
        regime_blend: When using investor_type, how much the market regime influences
                      the weights. 0.0 = pure investor style, 0.3 = 70% style + 30% regime (default)
    """
    if not d.get("valid"):
        return {"ticker": d.get("ticker"), "valid": False, "error": d.get("error")}

    # Resolve weights (capture regime once for reuse in return dict)
    as_of = d.get("as_of_date")
    regime = _detect_regime(as_of)
    active_profile = None
    if weights is not None:
        w = weights
    elif investor_type is not None:
        from .investor_profiles import get_profile_weights, INVESTOR_PROFILES
        regime_w = REGIME_WEIGHTS.get(regime, REGIME_WEIGHTS["UPTREND"])
        w = get_profile_weights(investor_type, regime_w, regime_blend)
        active_profile = investor_type.upper()
    else:
        w = REGIME_WEIGHTS.get(regime, REGIME_WEIGHTS["UPTREND"])

    # Score all 9 modules
    rel_score, rel_detail = score_relative(d)
    iv_score, iv_detail = score_intrinsic(d)
    piot_score, piot_detail = score_piotroski(d)
    mom_score, mom_detail = score_momentum(d)
    qual_score, qual_detail = score_quality(d)
    moat_score, moat_detail = score_moat(d)
    growth_score, growth_detail = score_growth(d)
    analyst_score, analyst_detail = score_analyst(d)
    tech_score, tech_detail = score_technical(d)

    # Safety checks
    distressed, distress_reason, distress_detail = check_distress(d)
    div_risk = check_dividend_risk(d)
    accrual_ratio, accrual_adj, accrual_quality = check_accruals(d)

    # Trend
    price = d.get("price")
    sma200 = d.get("sma200")
    sma50 = d.get("sma50")
    ab200 = price > sma200 if price and sma200 else False
    golden_cross = sma50 > sma200 if sma50 and sma200 else False
    trend_ok = ab200 or golden_cross

    # Falling knife
    rel_strength = mom_detail.get("rel_strength")
    is_knife, knife_penalty = check_falling_knife(
        mom_score, iv_score, trend_ok, rel_strength
    )

    # Drawdown speed
    price_20d = d.get("price_20d_ago")
    dd_spd = ((price - price_20d) / price_20d * 100) if price and price_20d and price_20d > 0 else 0
    accel_penalty = 10.0 if dd_spd < -10 and not ab200 else 0

    # Weighted composite (new module weights default to 0 for backward compat)
    tw = sum(w.values())
    raw = (
        rel_score    * w.get("relative",   0) + iv_score    * w.get("intrinsic",  0) +
        piot_score   * w.get("piotroski",  0) + mom_score   * w.get("momentum",   0) +
        qual_score   * w.get("quality",    0) + moat_score  * w.get("moat",       0) +
        growth_score * w.get("growth",     0) + analyst_score * w.get("analyst",  0) +
        tech_score   * w.get("technical",  0)
    ) / tw if tw > 0 else 0

    # Apply safety layers
    distress_mult = 0.6 if distressed else 1.0
    div_adj = 5.0 if div_risk else 0
    composite = max(raw * distress_mult - knife_penalty - accel_penalty - div_adj + accrual_adj, 0)

    # Sector rotation boost (+3 LEADING / -3 LAGGING)
    # Live-only: uses today's ETF prices — not point-in-time safe for backtesting.
    sector = d.get("sector", "Unknown")
    is_backtest = d.get("backtest", False)
    sector_delta, sector_regime = 0, "NEUTRAL"
    if not is_backtest:
        try:
            from .sector_rotation import get_sector_boost
            sector_delta, sector_regime = get_sector_boost(sector)
        except Exception:
            pass
    composite = max(composite + sector_delta, 0)

    # Insider signal adjustment (+5 BULLISH / -5 BEARISH)
    # Live-only: insider data is not point-in-time safe for backtesting
    insider_signal = "NEUTRAL"
    insider_delta = 0.0
    ticker_sym = d.get("ticker")
    if ticker_sym and composite >= 30 and not is_backtest:
        try:
            from .insider import get_insider_signal
            ins = get_insider_signal(ticker_sym)
            insider_signal = ins.get("signal", "NEUTRAL")
            if insider_signal == "BULLISH":
                insider_delta = 5.0
            elif insider_signal == "BEARISH":
                insider_delta = -5.0
        except Exception:
            pass
    composite = max(composite + insider_delta, 0)

    # Signal
    strong_buy = composite >= 75 and trend_ok and mom_score >= 40 and not distressed
    buy = composite >= 55 and not strong_buy
    hold = 35 <= composite < 55
    signal = "DISTRESS" if distressed and composite < 55 else (
        "STRONG BUY" if strong_buy else (
            "BUY" if buy else ("HOLD" if hold else "AVOID")))

    # Sizing — legacy conviction multiplier (used by backtest conviction-weighting)
    pos_mult = 1.5 if composite >= 85 else (1.25 if composite >= 75 else (1.0 if composite >= 55 else 0.5))
    atr = d.get("atr_20")
    atr_pct = (atr / price * 100) if atr and price and price > 0 else 1.5
    vol_adj = 0.7 if atr_pct > 2.5 else (0.85 if atr_pct > 1.5 else (1.2 if atr_pct < 0.8 else 1.0))
    size_weight = round(pos_mult * vol_adj, 2)

    # Sizing — fractional Kelly as a concrete position size (% of portfolio)
    try:
        from .position_sizing import kelly_size
        kelly = kelly_size(score=composite, volatility_pct=atr_pct)
    except Exception:
        kelly = {"fraction": 0.0, "reason": "kelly unavailable"}
    position_size_pct = round(kelly["fraction"] * 100, 2)

    return {
        "ticker": d["ticker"],
        "valid": True,
        "composite": round(composite, 2),
        "signal": signal,
        "regime": regime,
        "investor_type": active_profile,
        "weights_used": {k: round(v, 2) for k, v in w.items()},
        "sector": d.get("sector", "Unknown"),
        "sector_regime": sector_regime,
        "price": d.get("price"),
        # Module scores
        "relative": round(rel_score, 2),
        "intrinsic": round(iv_score, 2),
        "piotroski": round(piot_score, 2),
        "momentum": round(mom_score, 2),
        "quality": round(qual_score, 2),
        "moat": round(moat_score, 2),
        "moat_label": moat_detail.get("label", "N/A"),
        "growth": round(growth_score, 2),
        "analyst": round(analyst_score, 2),
        "technical": round(tech_score, 2),
        # Safety
        "distressed": distressed,
        "distress_reason": distress_reason,
        "div_risk": div_risk,
        "is_knife": is_knife,
        "accrual_quality": accrual_quality,
        "accrual_ratio": accrual_ratio,
        "trend_ok": trend_ok,
        # Insider signal
        "insider_signal": insider_signal,
        "insider_delta": insider_delta,
        # Sizing
        "size_weight": size_weight,
        "position_size_pct": position_size_pct,
        "kelly_detail": kelly,
        # Details
        "details": {
            "relative": rel_detail,
            "intrinsic": iv_detail,
            "piotroski": piot_detail,
            "momentum": mom_detail,
            "quality": qual_detail,
            "moat": moat_detail,
            "growth": growth_detail,
            "analyst": analyst_detail,
            "technical": tech_detail,
            "distress": distress_detail,
        }
    }
