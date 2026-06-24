"""Earnings calendar — flags picks with upcoming earnings events.

Uses yf.Calendars bulk API (one call for the date window) then falls back
to per-ticker get_earnings_dates() for any tickers not found in the bulk result.
"""

import yfinance as yf
import pandas as pd
from datetime import date, timedelta


def flag_earnings_risk(tickers: list[str], days_ahead: int = 5) -> dict[str, dict]:
    """Return earnings-risk info for tickers reporting within `days_ahead` days.

    Args:
        tickers: List of ticker symbols to check.
        days_ahead: Flag tickers whose earnings fall within this many calendar days.

    Returns:
        Dict keyed by ticker (upper-case) with:
            date     — earnings date (datetime.date)
            days_out — calendar days until earnings (0 = today)
            risk     — "HIGH" (≤2 days) or "MEDIUM" (3–5 days)

    Only tickers WITH upcoming earnings are included; the rest are absent.
    """
    if not tickers:
        return {}

    today = date.today()
    cutoff = today + timedelta(days=days_ahead)
    ticker_set = {t.upper() for t in tickers}
    found: dict[str, date] = {}

    # ── 1. Bulk calendar (most efficient — one request) ───────────────────────
    try:
        cal = yf.Calendars(
            start=today.isoformat(),
            end=cutoff.isoformat(),
        ).get_earnings_calendar(limit=1000)

        if cal is not None and not cal.empty:
            # Normalise column names across yfinance versions
            col_map = {c.lower().replace(" ", "_"): c for c in cal.columns}
            sym_col = col_map.get("symbol") or col_map.get("ticker")
            date_col = (
                col_map.get("earnings_date")
                or col_map.get("startdatetime")
                or col_map.get("date")
            )

            if sym_col and date_col:
                for _, row in cal.iterrows():
                    sym = str(row[sym_col]).upper()
                    if sym not in ticker_set:
                        continue
                    raw_date = row[date_col]
                    try:
                        if hasattr(raw_date, "date"):
                            ed = raw_date.date()
                        elif isinstance(raw_date, str):
                            ed = date.fromisoformat(raw_date[:10])
                        else:
                            ed = pd.Timestamp(raw_date).date()
                        if today <= ed <= cutoff:
                            found[sym] = ed
                    except Exception:
                        pass
    except Exception:
        pass  # bulk failed — per-ticker fallback below handles everything

    # ── 2. Per-ticker fallback for any tickers the bulk result missed ─────────
    missing = ticker_set - found.keys()
    for ticker in missing:
        try:
            dates_df = yf.Ticker(ticker).get_earnings_dates(limit=4)
            if dates_df is None or dates_df.empty:
                continue
            for idx in dates_df.index:
                try:
                    ed = idx.date() if hasattr(idx, "date") else pd.Timestamp(idx).date()
                    if today <= ed <= cutoff:
                        found[ticker] = ed
                        break
                except Exception:
                    continue
        except Exception:
            pass

    # ── 3. Build output dict ──────────────────────────────────────────────────
    result = {}
    for ticker, ed in found.items():
        days_out = (ed - today).days
        result[ticker] = {
            "date": ed,
            "days_out": days_out,
            "risk": "HIGH" if days_out <= 2 else "MEDIUM",
        }
    return result
