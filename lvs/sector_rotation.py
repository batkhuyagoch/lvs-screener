"""Sector rotation module — ranks S&P 500 sectors by 60-day relative strength vs SPX.

Each sector is mapped to its SPDR ETF. RS is computed as sector return minus SPX return
over the trailing 60 trading days. Sectors are classified as LEADING, NEUTRAL, or LAGGING
based on their RS rank.

Exposes:
    rank_sectors()            → sorted list of (sector_name, etf, rs, regime)
    get_sector_boost(sector)  → +3 (LEADING) | 0 (NEUTRAL) | -3 (LAGGING)
"""

import yfinance as yf

# SPDR sector ETF mapping (matches yfinance sector names)
SECTOR_ETFS = {
    "Technology":             "XLK",
    "Healthcare":             "XLV",
    "Financial Services":     "XLF",
    "Consumer Cyclical":      "XLY",
    "Consumer Defensive":     "XLP",
    "Energy":                 "XLE",
    "Industrials":            "XLI",
    "Basic Materials":        "XLB",
    "Utilities":              "XLU",
    "Real Estate":            "XLRE",
    "Communication Services": "XLC",
}

# How many top/bottom sectors to classify as LEADING/LAGGING (rest are NEUTRAL)
LEADING_N = 3
LAGGING_N = 3

# Cache: (rankings list, boost dict) — refreshed once per process
_cache: dict = {}


def _fetch_60d_return(ticker: str):
    """Return 60-trading-day price return for a ticker."""
    try:
        hist = yf.Ticker(ticker).history(period="4mo")
        if len(hist) < 60:
            return None
        close = hist["Close"]
        return float((close.iloc[-1] - close.iloc[-60]) / close.iloc[-60] * 100)
    except Exception:
        return None


def rank_sectors(refresh: bool = False) -> list:
    """Return sectors ranked by 60-day RS vs SPX, best first.

    Each entry:
        sector   — yfinance sector name
        etf      — SPDR ETF ticker
        rs       — relative strength vs SPX (sector return − SPX return)
        ret      — raw sector ETF return (%)
        regime   — "LEADING" | "NEUTRAL" | "LAGGING"

    Results are cached for the session lifetime. Pass refresh=True to force re-fetch.
    """
    if _cache and not refresh:
        return _cache["rankings"]

    # Fetch SPX return first
    spx_ret = _fetch_60d_return("^GSPC") or 0.0

    results = []
    for sector, etf in SECTOR_ETFS.items():
        ret = _fetch_60d_return(etf)
        if ret is None:
            continue
        results.append({
            "sector": sector,
            "etf":    etf,
            "ret":    round(ret, 2),
            "rs":     round(ret - spx_ret, 2),
            "regime": "NEUTRAL",  # assigned below
        })

    # Sort by RS descending
    results.sort(key=lambda x: x["rs"], reverse=True)

    # Classify top N as LEADING, bottom N as LAGGING
    n = len(results)
    for i, r in enumerate(results):
        if i < LEADING_N:
            r["regime"] = "LEADING"
        elif i >= n - LAGGING_N:
            r["regime"] = "LAGGING"

    # Build boost lookup: sector_name → regime
    boost_map = {r["sector"]: r["regime"] for r in results}

    _cache["rankings"] = results
    _cache["boost_map"] = boost_map
    return results


def get_sector_boost(sector: str) -> tuple:
    """Return (score_delta, regime) for a stock's sector.

    score_delta: +3 for LEADING, 0 for NEUTRAL, -3 for LAGGING.
    """
    if not _cache:
        rank_sectors()

    boost_map = _cache.get("boost_map", {})
    regime = boost_map.get(sector, "NEUTRAL")
    delta = 3 if regime == "LEADING" else (-3 if regime == "LAGGING" else 0)
    return delta, regime
