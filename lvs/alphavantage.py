"""Alpha Vantage enrichment for top picks.

Free tier: 25 calls/day. Use ONLY for the top 10-15 picks after Yahoo scan.
Provides: analyst ratings, target price, forward PE, insider/institutional %,
quarterly growth rates, PEG ratio — data Yahoo doesn't give reliably.
"""

import urllib.request
import json
import os
import time
from datetime import datetime

API_KEY = "UL5Y1PKKC2BXSWT4"
_BASE = "https://www.alphavantage.co/query"
_calls_today = 0
_CACHE = {}


def _fetch(function, symbol):
    """Fetch from Alpha Vantage with rate awareness."""
    global _calls_today

    cache_key = f"{function}:{symbol}"
    if cache_key in _CACHE:
        return _CACHE[cache_key]

    if _calls_today >= 24:
        return {"error": "daily limit reached (25 calls/day free tier)"}

    url = f"{_BASE}?function={function}&symbol={symbol}&apikey={API_KEY}"
    try:
        resp = urllib.request.urlopen(url, timeout=15)
        data = json.loads(resp.read())
        _calls_today += 1
        time.sleep(2.5)  # AV free tier: ~1 call per 2 seconds

        if "Information" in data:
            # Rate limited — wait and retry once
            time.sleep(5)
            try:
                resp2 = urllib.request.urlopen(url, timeout=15)
                data = json.loads(resp2.read())
                _calls_today += 1
                time.sleep(2.5)
                if "Information" in data:
                    return {"error": "rate limited after retry"}
            except Exception:
                return {"error": "rate limited"}

        _CACHE[cache_key] = data
        return data
    except Exception as e:
        return {"error": str(e)}


def _safe(val):
    if val is None or val == "None" or val == "-":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def enrich_stock(ticker: str) -> dict:
    """Get Alpha Vantage enrichment data for a single stock.

    Call this ONLY for top picks after the Yahoo scan.
    Returns additional data points not available from yfinance.
    """
    overview = _fetch("OVERVIEW", ticker)
    if "error" in overview:
        return {"ticker": ticker, "av_error": overview["error"]}

    # Analyst consensus
    strong_buy = int(overview.get("AnalystRatingStrongBuy", 0) or 0)
    buy = int(overview.get("AnalystRatingBuy", 0) or 0)
    hold = int(overview.get("AnalystRatingHold", 0) or 0)
    sell = int(overview.get("AnalystRatingSell", 0) or 0)
    strong_sell = int(overview.get("AnalystRatingStrongSell", 0) or 0)
    total_analysts = strong_buy + buy + hold + sell + strong_sell
    bull_pct = ((strong_buy + buy) / total_analysts * 100) if total_analysts > 0 else None

    target = _safe(overview.get("AnalystTargetPrice"))
    price = _safe(overview.get("MarketCapitalization"))
    forward_pe = _safe(overview.get("ForwardPE"))
    trailing_pe = _safe(overview.get("TrailingPE"))

    # Upside to analyst target
    book_val = _safe(overview.get("BookValue"))
    eps = _safe(overview.get("EPS"))
    current_price = None
    if eps and trailing_pe and trailing_pe > 0:
        current_price = eps * trailing_pe

    upside = None
    if target and current_price and current_price > 0:
        upside = ((target - current_price) / current_price) * 100

    # PE compression (forward vs trailing)
    pe_compression = None
    if forward_pe and trailing_pe and trailing_pe > 0:
        pe_compression = ((trailing_pe - forward_pe) / trailing_pe) * 100

    return {
        "ticker": ticker,
        # Analyst data (Yahoo doesn't have this reliably)
        "analyst_target": target,
        "analyst_upside": round(upside, 1) if upside else None,
        "analyst_strong_buy": strong_buy,
        "analyst_buy": buy,
        "analyst_hold": hold,
        "analyst_sell": sell + strong_sell,
        "analyst_total": total_analysts,
        "analyst_bull_pct": round(bull_pct, 1) if bull_pct else None,
        # Valuation
        "forward_pe": forward_pe,
        "trailing_pe": trailing_pe,
        "pe_compression": round(pe_compression, 1) if pe_compression else None,
        "peg_ratio": _safe(overview.get("PEGRatio")),
        "ev_ebitda": _safe(overview.get("EVToEBITDA")),
        "ev_revenue": _safe(overview.get("EVToRevenue")),
        # Growth
        "quarterly_earnings_growth": _safe(overview.get("QuarterlyEarningsGrowthYOY")),
        "quarterly_revenue_growth": _safe(overview.get("QuarterlyRevenueGrowthYOY")),
        # Ownership
        "insider_pct": _safe(overview.get("PercentInsiders")),
        "institutional_pct": _safe(overview.get("PercentInstitutions")),
        # Other
        "beta": _safe(overview.get("Beta")),
        "profit_margin": _safe(overview.get("ProfitMargin")),
        "operating_margin": _safe(overview.get("OperatingMarginTTM")),
        "roe": _safe(overview.get("ReturnOnEquityTTM")),
        "latest_quarter": overview.get("LatestQuarter"),
    }


def enrich_top_picks(picks: list) -> list:
    """Enrich a list of top picks with Alpha Vantage data.

    Args:
        picks: List of dicts with at least 'ticker' key (from scanner output)

    Returns:
        Same list with AV data merged in
    """
    enriched = []
    for i, pick in enumerate(picks):
        ticker = pick.get("ticker") or pick.get("s")
        if not ticker:
            enriched.append(pick)
            continue

        print(f"  [{i+1}/{len(picks)}] Enriching {ticker}...")
        av = enrich_stock(ticker)

        merged = {**pick, **{f"av_{k}": v for k, v in av.items() if k != "ticker"}}
        enriched.append(merged)

    return enriched


def print_enriched(picks: list):
    """Pretty-print enriched picks."""
    print(f"\n{'='*90}")
    print(f"  ALPHA VANTAGE ENRICHMENT — Top {len(picks)} Picks")
    print(f"{'='*90}\n")

    print(f"{'#':>3} {'Ticker':<7} {'Score':>6} {'Target':>8} {'Upside':>7} {'FwdPE':>6} "
          f"{'PEG':>5} {'Bull%':>6} {'Insider':>8} {'QtrEPS':>7} {'QtrRev':>7}")
    print("-" * 90)

    for i, p in enumerate(picks, 1):
        score = p.get("composite", p.get("c", "?"))
        target = p.get("av_analyst_target")
        upside = p.get("av_analyst_upside")
        fpe = p.get("av_forward_pe")
        peg = p.get("av_peg_ratio")
        bull = p.get("av_analyst_bull_pct")
        insider = p.get("av_insider_pct")
        qe = p.get("av_quarterly_earnings_growth")
        qr = p.get("av_quarterly_revenue_growth")

        print(f"{i:>3} {p.get('ticker', '?'):<7} {score:>5}% "
              f"${target:>6.0f} " if target else f"{i:>3} {p.get('ticker', '?'):<7} {score:>5}% {'N/A':>8} ",
              end="")
        print(f"{upside:>+6.1f}% " if upside else f"{'N/A':>7} ", end="")
        print(f"{fpe:>5.1f} " if fpe else f"{'N/A':>6} ", end="")
        print(f"{peg:>4.1f} " if peg else f"{'N/A':>5} ", end="")
        print(f"{bull:>5.0f}% " if bull else f"{'N/A':>6} ", end="")
        print(f"{insider:>6.1f}% " if insider else f"{'N/A':>8} ", end="")
        print(f"{qe:>+6.1%} " if qe else f"{'N/A':>7} ", end="")
        print(f"{qr:>+6.1%}" if qr else f"{'N/A':>7}")

    remaining = 25 - _calls_today
    print(f"\n  AV calls used: {_calls_today}/25 today ({remaining} remaining)")
    print(f"{'='*90}\n")
