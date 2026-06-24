"""Point-in-time stock data from SEC EDGAR (fundamentals) + yfinance (prices).

Returns a dict compatible with lvs.composite.score_stock(). Drop-in replacement
for historical.get_stock_data_as_of() with TWO key improvements:

  1. Full-history XBRL fundamentals (vs yfinance's 5-quarter ceiling)
  2. Exact filing-date gating — no 45-day lag approximation

Prices, SMAs, ATR, and 52-week ranges still come from yfinance since EDGAR
doesn't carry price history.
"""

from datetime import datetime, timedelta
from typing import Optional

import pandas as pd
import yfinance as yf

from . import edgar_client as ec


# ── Helpers ───────────────────────────────────────────────────────────────────

def _pit(ticker: str, concept: str, as_of: datetime, prefer_fp=None) -> Optional[float]:
    """Point-in-time: return the value, or None."""
    entries = ec.get_concept_entries(ticker, concept)
    r = ec.point_in_time_value(entries, as_of, prefer_fp=prefer_fp)
    return float(r[0]) if r and r[0] is not None else None


def _ttm(ticker: str, concept: str, as_of: datetime) -> Optional[float]:
    entries = ec.get_concept_entries(ticker, concept)
    return ec.ttm_value(entries, as_of)


def _historical_value(ticker: str, concept: str, as_of: datetime,
                      years_back: int) -> Optional[float]:
    """Snapshot of concept as it stood `years_back` years before as_of_date."""
    target = as_of - timedelta(days=365 * years_back)
    return _pit(ticker, concept, target)


def _historical_ttm(ticker: str, concept: str, as_of: datetime,
                    years_back: int) -> Optional[float]:
    target = as_of - timedelta(days=365 * years_back)
    return _ttm(ticker, concept, target)


# ── Price data via yfinance (EDGAR has no prices) ─────────────────────────────

# In-process cache: ticker → full price history DataFrame. Populated once per
# ticker per process, then sliced per cohort. Cuts yfinance calls from N_cohorts
# to 1 per ticker for a multi-date backtest.
_price_hist_cache: dict = {}


def _fetch_price_history(ticker: str):
    if ticker in _price_hist_cache:
        return _price_hist_cache[ticker]
    try:
        hist = yf.Ticker(ticker).history(period="10y")
    except Exception:
        hist = None
    _price_hist_cache[ticker] = hist
    return hist


_sector_cache: dict = {}


def _sector_cache_get(ticker: str):
    if ticker in _sector_cache:
        return _sector_cache[ticker]
    try:
        info = yf.Ticker(ticker).info or {}
        result = (info.get("sector", "Unknown"), info.get("industry", "Unknown"))
    except Exception:
        result = ("Unknown", "Unknown")
    _sector_cache[ticker] = result
    return result


def _price_snapshot(ticker: str, as_of: datetime) -> dict:
    """Fetch price history and compute point-in-time price stats.

    Returns dict with keys: price, sma50, sma200, hi52, lo52, atr_20,
    price_1y, price_60d_ago, price_20d_ago, stock_ret_60, volume_surge.
    On any error, returns all-None with price=None — caller should check.
    """
    empty = {
        "price": None, "sma50": None, "sma200": None, "hi52": None, "lo52": None,
        "atr_20": None, "price_1y": None, "price_60d_ago": None, "price_20d_ago": None,
        "stock_ret_60": None, "volume_surge": False,
    }
    full_hist = _fetch_price_history(ticker)
    if full_hist is None or full_hist.empty:
        return empty
    # Slice to the window we care about
    tz = full_hist.index.tz
    end_ts = pd.Timestamp(as_of + timedelta(days=5)).tz_localize(tz) if tz else pd.Timestamp(as_of + timedelta(days=5))
    start_ts = pd.Timestamp(as_of - timedelta(days=600)).tz_localize(tz) if tz else pd.Timestamp(as_of - timedelta(days=600))
    hist = full_hist[(full_hist.index >= start_ts) & (full_hist.index <= end_ts)]
    if hist.empty:
        return empty

    close = hist["Close"]
    tz = close.index.tz
    cutoff = pd.Timestamp(as_of).tz_localize(tz) if tz else pd.Timestamp(as_of)
    valid = close[close.index <= cutoff]
    if valid.empty:
        return empty

    current = float(valid.iloc[-1])
    sma50 = float(valid.rolling(50).mean().iloc[-1]) if len(valid) >= 50 else None
    sma200 = float(valid.rolling(200).mean().iloc[-1]) if len(valid) >= 200 else None
    yr = valid.tail(252)
    hi52 = float(yr.max()) if len(yr) > 20 else None
    lo52 = float(yr.min()) if len(yr) > 20 else None
    price_1y = float(valid.iloc[-252]) if len(valid) >= 252 else None
    price_60d_ago = float(valid.iloc[-60]) if len(valid) >= 60 else None
    price_20d_ago = float(valid.iloc[-20]) if len(valid) >= 20 else None

    atr_20 = None
    if len(hist) >= 21:
        tr = pd.concat([
            hist["High"] - hist["Low"],
            (hist["High"] - hist["Close"].shift(1)).abs(),
            (hist["Low"] - hist["Close"].shift(1)).abs(),
        ], axis=1).max(axis=1)
        valid_tr = tr[tr.index <= cutoff]
        if len(valid_tr) >= 20:
            atr_20 = float(valid_tr.rolling(20).mean().iloc[-1])

    stock_ret_60 = None
    if current and price_60d_ago and price_60d_ago > 0:
        stock_ret_60 = (current - price_60d_ago) / price_60d_ago * 100

    volume_surge = False
    if "Volume" in hist.columns and len(hist) >= 21:
        vol = hist["Volume"]
        valid_vol = vol[vol.index <= cutoff]
        if len(valid_vol) >= 20:
            avg = float(valid_vol.rolling(20).mean().iloc[-1])
            cur = float(valid_vol.iloc[-1])
            volume_surge = cur > 2 * avg if avg > 0 else False

    return {
        "price": current, "sma50": sma50, "sma200": sma200,
        "hi52": hi52, "lo52": lo52, "atr_20": atr_20,
        "price_1y": price_1y, "price_60d_ago": price_60d_ago,
        "price_20d_ago": price_20d_ago,
        "stock_ret_60": stock_ret_60, "volume_surge": volume_surge,
    }


# ── Main entry point ──────────────────────────────────────────────────────────

def get_stock_data_edgar(ticker: str, as_of_date) -> dict:
    """Reconstruct fundamentals from EDGAR + prices from yfinance.

    Returns a dict in the same shape as lvs.historical.get_stock_data_as_of().
    """
    as_of = as_of_date if isinstance(as_of_date, datetime) else datetime.combine(as_of_date, datetime.min.time())

    facts = ec.get_company_facts(ticker)
    if not facts:
        return {"ticker": ticker, "valid": False, "error": "no EDGAR data"}

    # ── Fundamentals (TTM from XBRL) ──
    revenue   = _ttm(ticker, "revenue", as_of)
    ni        = _ttm(ticker, "net_income", as_of)
    gross     = _ttm(ticker, "gross_profit", as_of)
    op_income = _ttm(ticker, "operating_income", as_of)
    ebit      = op_income  # proxy
    ebitda    = None
    if op_income is not None:
        da = _ttm(ticker, "dep_amort", as_of)
        ebitda = op_income + da if da else op_income
    interest_exp = _ttm(ticker, "interest_expense", as_of)
    op_cf     = _ttm(ticker, "op_cash_flow", as_of)
    capex     = _ttm(ticker, "capex", as_of)
    div_paid  = _ttm(ticker, "dividends_paid", as_of)

    fcf = (op_cf - abs(capex)) if (op_cf is not None and capex is not None) else None

    # Balance-sheet items (point-in-time, instant)
    total_assets = _pit(ticker, "assets", as_of)
    total_liab   = _pit(ticker, "liabilities", as_of)
    equity       = _pit(ticker, "equity", as_of)
    cash         = _pit(ticker, "cash", as_of)
    cur_assets   = _pit(ticker, "current_assets", as_of)
    cur_liab     = _pit(ticker, "current_liab", as_of)
    lt_debt      = _pit(ticker, "long_term_debt", as_of)
    st_debt      = _pit(ticker, "short_term_debt", as_of)
    total_debt   = (lt_debt or 0) + (st_debt or 0) if (lt_debt or st_debt) else None
    shares       = _pit(ticker, "shares_out", as_of)

    # Historical snapshots (1-3 years back)
    revenue_1y = _historical_ttm(ticker, "revenue", as_of, 1)
    revenue_2y = _historical_ttm(ticker, "revenue", as_of, 2)
    revenue_3y = _historical_ttm(ticker, "revenue", as_of, 3)
    ni_1y      = _historical_ttm(ticker, "net_income", as_of, 1)
    fcf_1y_op  = _historical_ttm(ticker, "op_cash_flow", as_of, 1)
    fcf_1y_cx  = _historical_ttm(ticker, "capex", as_of, 1)
    fcf_1y = (fcf_1y_op - abs(fcf_1y_cx)) if (fcf_1y_op is not None and fcf_1y_cx is not None) else None

    total_assets_1y = _historical_value(ticker, "assets", as_of, 1)
    shares_1y = _historical_value(ticker, "shares_out", as_of, 1)
    eq_1y = _historical_value(ticker, "equity", as_of, 1)

    # Historical margins for moat proxy (annual gross profit / annual revenue)
    gm_vals = [None, None, None, None]
    for i in range(4):
        rev_i = _historical_ttm(ticker, "revenue", as_of, i)
        gp_i  = _historical_ttm(ticker, "gross_profit", as_of, i)
        if rev_i and gp_i and rev_i > 0:
            gm_vals[i] = gp_i / rev_i * 100
    gm, gm_1y, gm_2y, gm_3y = gm_vals

    # Computed ratios
    eps = (ni / shares) if ni and shares and shares > 0 else None
    eps_1y = (ni_1y / shares_1y) if ni_1y and shares_1y and shares_1y > 0 else None
    eps_2y = None  # optional

    # ── Prices from yfinance ──
    prices = _price_snapshot(ticker, as_of)
    if prices["price"] is None:
        return {"ticker": ticker, "valid": False, "error": "no price data for this date"}
    current_price = prices["price"]

    pe = (current_price / eps) if eps and eps > 0 else None
    bvps = (equity / shares) if equity and shares and shares > 0 else None
    pb = (current_price / bvps) if bvps and bvps > 0 else None

    roe = (ni / equity * 100) if ni and equity and equity != 0 else None
    roe_1y = (ni_1y / eq_1y * 100) if ni_1y and eq_1y and eq_1y != 0 else None
    nm = (ni / revenue * 100) if ni and revenue and revenue > 0 else None

    cr = (cur_assets / cur_liab) if cur_assets and cur_liab and cur_liab > 0 else None
    de = (total_debt / equity) if total_debt and equity and equity > 0 else None

    dps = None
    if div_paid and shares and shares > 0:
        dps = abs(div_paid) / shares

    # Sector info — cached per-ticker since it's static
    sector, industry = _sector_cache_get(ticker)

    sector_etf_map = {
        "Technology": "XLK", "Healthcare": "XLV", "Financial Services": "XLF",
        "Consumer Cyclical": "XLY", "Consumer Defensive": "XLP",
        "Energy": "XLE", "Industrials": "XLI", "Basic Materials": "XLB",
        "Utilities": "XLU", "Real Estate": "XLRE", "Communication Services": "XLC",
    }
    sector_etf = sector_etf_map.get(sector, "SPY")

    # Sector 60d return via yfinance (cached per-session upstream in historical.py)
    sector_ret_60 = None
    try:
        from . import historical as _h
        # Reuse the ETF history cache
        if sector_etf not in _h._etf_hist_cache:
            _h._etf_hist_cache[sector_etf] = yf.Ticker(sector_etf).history(period="5y")
        etf_hist = _h._etf_hist_cache[sector_etf]
        if etf_hist is not None and len(etf_hist) >= 60:
            ec_close = etf_hist["Close"]
            tz = ec_close.index.tz
            cutoff = pd.Timestamp(as_of).tz_localize(tz) if tz else pd.Timestamp(as_of)
            ve = ec_close[ec_close.index <= cutoff]
            if len(ve) >= 60:
                sector_ret_60 = float((ve.iloc[-1] - ve.iloc[-60]) / ve.iloc[-60] * 100)
    except Exception:
        pass

    return {
        "ticker": ticker, "valid": True, "price": current_price,
        "backtest": True,
        "data_source": "edgar",
        "as_of_date": as_of.strftime("%Y-%m-%d"),
        "sector": sector, "industry": industry, "sector_etf": sector_etf,
        "eps": eps, "eps_1y": eps_1y, "eps_2y": eps_2y,
        "bvps": bvps, "pe": pe, "pb": pb,
        "roe": roe, "roe_1y": roe_1y, "roe_2y": None, "roe_3y": None,
        "gm": gm, "gm_1y": gm_1y, "gm_2y": gm_2y, "gm_3y": gm_3y, "nm": nm,
        "revenue": revenue, "revenue_1y": revenue_1y, "revenue_2y": revenue_2y, "revenue_3y": revenue_3y,
        "ni": ni, "ni_1y": ni_1y, "ebit": ebit, "ebitda": ebitda,
        "op_income": op_income, "interest_exp": interest_exp,
        "total_assets": total_assets, "total_assets_1y": total_assets_1y,
        "total_debt": total_debt, "cash_equiv": cash,
        "cur_assets": cur_assets, "cur_liab": cur_liab,
        "cr": cr, "de": de, "cr_1y": None, "de_1y": None,
        "shares": shares, "shares_1y": shares_1y,
        "fcf": fcf, "fcf_1y": fcf_1y, "op_cf": op_cf,
        "capex": capex, "dep_amort": None, "div_paid": div_paid,
        "dps": dps, "dividend_yield": None,
        "sma200": prices["sma200"], "sma50": prices["sma50"], "atr_20": prices["atr_20"],
        "hi52": prices["hi52"], "lo52": prices["lo52"], "beta": None,
        "price_1y": prices["price_1y"], "price_60d_ago": prices["price_60d_ago"],
        "price_20d_ago": prices["price_20d_ago"],
        "stock_ret_60": prices["stock_ret_60"], "sector_ret_60": sector_ret_60,
        "volume_surge": prices["volume_surge"],
    }


# ── Fallback wrapper: EDGAR first, yfinance-historical on miss ────────────────

def get_stock_data_as_of(ticker: str, as_of_date) -> dict:
    """EDGAR-first with yfinance fallback.

    Tries the EDGAR reconstruction first. If EDGAR doesn't have the issuer
    (non-US, too small, delisted), falls back to the original yfinance-based
    historical reconstruction.
    """
    d = get_stock_data_edgar(ticker, as_of_date)
    if d.get("valid"):
        return d
    # Fallback
    from .historical import get_stock_data_as_of as _yf_pit
    fallback = _yf_pit(ticker, as_of_date if isinstance(as_of_date, datetime)
                       else datetime.combine(as_of_date, datetime.min.time()))
    if fallback.get("valid"):
        fallback["data_source"] = "yfinance"
    return fallback


# ── Smoke test ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    from lvs.composite import score_stock

    p = argparse.ArgumentParser()
    p.add_argument("ticker")
    p.add_argument("--as-of", required=True, help="YYYY-MM-DD")
    p.add_argument("--profile", default=None)
    args = p.parse_args()

    as_of = datetime.strptime(args.as_of, "%Y-%m-%d")
    d = get_stock_data_as_of(args.ticker, as_of)
    if not d.get("valid"):
        print("INVALID:", d.get("error"))
        raise SystemExit(1)
    print(f"Source: {d.get('data_source')}")
    print(f"Price:  ${d['price']:.2f}")
    print(f"Revenue TTM: ${d.get('revenue', 0)/1e9:.1f}B")
    print(f"NI TTM:      ${(d.get('ni') or 0)/1e9:.2f}B")
    print(f"Equity:      ${(d.get('equity') or 0)/1e9:.1f}B (key: total_assets={d.get('total_assets',0)/1e9:.1f}B)")
    print(f"P/E: {d.get('pe')}")
    print(f"ROE: {d.get('roe')}")
    print()
    s = score_stock(d, investor_type=args.profile)
    print(f"Composite: {s['composite']} | Signal: {s['signal']} | Regime: {s['regime']}")
    print(f"Size (Kelly): {s['position_size_pct']}%")
    print(f"Modules: iv={s['intrinsic']}, piot={s['piotroski']}, mom={s['momentum']}, "
          f"qual={s['quality']}, moat={s['moat']}, growth={s['growth']}")
