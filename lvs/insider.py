"""Insider transaction signals using yfinance.

Fetches Form 4 / insider buy-sell activity for a ticker and classifies
as BULLISH (net buying), BEARISH (net selling), or NEUTRAL over a
configurable lookback window.

Uses yf.Ticker.get_insider_transactions() — no external API keys needed.
"""

import yfinance as yf
import pandas as pd
from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional


# Session-level cache so each ticker is only fetched once per run
_cache: dict[str, dict] = {}

# Known column name patterns across yfinance versions (case-insensitive match)
_TYPE_PATTERNS   = ["transaction", "text"]
_SHARES_PATTERNS = ["shares", "#shares", "value"]
_NAME_PATTERNS   = ["insider", "name", "filer"]
_DATE_PATTERNS   = ["start date", "date", "startdate"]


def _find_col(df: pd.DataFrame, patterns: list) -> Optional[str]:
    """Return first column whose lower-cased name contains any of `patterns`."""
    cols_lower = {c.lower(): c for c in df.columns}
    for pat in patterns:
        for lc, orig in cols_lower.items():
            if pat in lc:
                return orig
    return None


def get_insider_signal(ticker: str, lookback_days: int = 90) -> dict:
    """Return insider activity summary for a single ticker.

    Args:
        ticker: Stock symbol (case-insensitive).
        lookback_days: How many calendar days back to look.

    Returns dict with keys:
        signal          — "BULLISH" | "BEARISH" | "NEUTRAL"
        buys            — number of purchase transactions in window
        sells           — number of sale transactions in window
        net_shares      — net shares (purchases minus sales; positive = net buying)
        biggest_buyer   — name of the largest single buyer (or None)
        biggest_buyer_shares — shares bought by the largest buyer
    """
    key = ticker.upper()
    if key in _cache:
        return _cache[key]

    result: dict = {
        "signal": "NEUTRAL",
        "buys": 0,
        "sells": 0,
        "net_shares": 0.0,
        "biggest_buyer": None,
        "biggest_buyer_shares": 0.0,
    }

    try:
        df = yf.Ticker(ticker).get_insider_transactions()
        if df is None or df.empty:
            _cache[key] = result
            return result

        # ── Filter to lookback window ─────────────────────────────────────────
        date_col = _find_col(df, _DATE_PATTERNS)
        if date_col:
            cutoff = pd.Timestamp(date.today() - timedelta(days=lookback_days))
            df = df[pd.to_datetime(df[date_col], errors="coerce") >= cutoff]

        if df.empty:
            _cache[key] = result
            return result

        # ── Identify columns ──────────────────────────────────────────────────
        type_col   = _find_col(df, _TYPE_PATTERNS)
        shares_col = _find_col(df, _SHARES_PATTERNS)
        name_col   = _find_col(df, _NAME_PATTERNS)

        if type_col is None:
            _cache[key] = result
            return result

        type_series = df[type_col].astype(str).str.lower()
        buy_mask  = type_series.str.contains(r"purchase|buy|\bp\b|p -", regex=True, na=False)
        sell_mask = type_series.str.contains(r"sale|sell|\bs\b|s -",    regex=True, na=False)

        buy_rows  = df[buy_mask]
        sell_rows = df[sell_mask]

        result["buys"]  = len(buy_rows)
        result["sells"] = len(sell_rows)

        # ── Net shares ────────────────────────────────────────────────────────
        if shares_col:
            def _sum_shares(rows: pd.DataFrame) -> float:
                return float(pd.to_numeric(rows[shares_col], errors="coerce").fillna(0).abs().sum())

            buy_shares  = _sum_shares(buy_rows)
            sell_shares = _sum_shares(sell_rows)
            result["net_shares"] = buy_shares - sell_shares

            # Biggest single buyer
            if len(buy_rows) > 0 and name_col:
                buy_rows = buy_rows.copy()
                buy_rows["_n"] = pd.to_numeric(buy_rows[shares_col], errors="coerce").fillna(0).abs()
                top = buy_rows.loc[buy_rows["_n"].idxmax()]
                result["biggest_buyer"]        = str(top[name_col])
                result["biggest_buyer_shares"] = float(top["_n"])

        # ── Classify ──────────────────────────────────────────────────────────
        net = result["net_shares"]
        buys, sells = result["buys"], result["sells"]

        if buys >= 1 and net > 0:
            result["signal"] = "BULLISH"
        elif sells > buys and net < 0:
            result["signal"] = "BEARISH"
        # else NEUTRAL (equal activity, option exercises, auto-plans, etc.)

    except Exception:
        pass  # return NEUTRAL on any yfinance error

    _cache[key] = result
    return result


def get_insider_signals_batch(
    tickers: list[str],
    lookback_days: int = 90,
    max_workers: int = 5,
) -> dict[str, dict]:
    """Fetch insider signals for multiple tickers in parallel.

    Returns:
        Dict keyed by upper-case ticker. Every input ticker is present;
        tickers that fail get signal="NEUTRAL".
    """
    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(get_insider_signal, t, lookback_days): t.upper()
            for t in tickers
        }
        for future in as_completed(futures):
            ticker = futures[future]
            try:
                results[ticker] = future.result()
            except Exception:
                results[ticker] = {
                    "signal": "NEUTRAL", "buys": 0, "sells": 0,
                    "net_shares": 0.0, "biggest_buyer": None,
                    "biggest_buyer_shares": 0.0,
                }
    return results
