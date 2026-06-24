"""Data fetching layer using yfinance. All modules read from this."""

import os
import pickle
import yfinance as yf
import pandas as pd
import numpy as np
from functools import lru_cache
from datetime import datetime, timedelta


# Session-level caches
_cache = {}
_etf_cache = {}
_request_count = 0
_request_start = None

# Disk cache — persists across runs within the same calendar day
_CACHE_DIR = os.path.join(os.path.dirname(__file__), "..", "output", "cache")


def _disk_cache_path() -> str:
    today = datetime.now().strftime("%Y%m%d")
    return os.path.join(_CACHE_DIR, f"stock_data_{today}.pkl")


def load_disk_cache():
    """Load today's disk cache into the session cache. Call once at startup."""
    global _cache
    path = _disk_cache_path()
    if not os.path.exists(path):
        return 0
    try:
        with open(path, "rb") as f:
            saved = pickle.load(f)
        _cache.update(saved)
        return len(saved)
    except Exception:
        return 0


def save_disk_cache():
    """Persist the current session cache to disk for reuse."""
    os.makedirs(_CACHE_DIR, exist_ok=True)
    path = _disk_cache_path()
    try:
        with open(path, "wb") as f:
            pickle.dump(_cache, f, protocol=pickle.HIGHEST_PROTOCOL)
        return len(_cache)
    except Exception:
        return 0


def _get_sector_return(etf_ticker):
    """Get 60-day return for a sector ETF, cached per session."""
    if etf_ticker in _etf_cache:
        return _etf_cache[etf_ticker]
    try:
        etf_hist = yf.Ticker(etf_ticker).history(period="6mo")
        if len(etf_hist) >= 60:
            ec = etf_hist["Close"]
            ret = float((ec.iloc[-1] - ec.iloc[-60]) / ec.iloc[-60] * 100)
        else:
            ret = None
    except Exception:
        ret = None
    _etf_cache[etf_ticker] = ret
    return ret


def _throttle():
    """Respect Yahoo Finance rate limits (~2000 req/hr)."""
    global _request_count, _request_start
    import time as _time
    now = _time.time()
    if _request_start is None:
        _request_start = now
    _request_count += 1
    elapsed = now - _request_start
    # If we've made >1500 requests in under 50 minutes, slow down
    if _request_count > 1500 and elapsed < 3000:
        wait = 0.5
        _time.sleep(wait)
    # Reset counter every hour
    if elapsed > 3600:
        _request_count = 0
        _request_start = now


def get_stock_data(ticker: str, use_cache: bool = True) -> dict:
    """Fetch all fundamental + price data for a single stock.

    Returns a flat dict with standardized field names matching the
    PineScript indicator's data requirements.
    """
    if use_cache and ticker in _cache:
        return _cache[ticker]

    try:
        data = _fetch(ticker)
    except Exception as e:
        # Retry once on rate limit
        if "Rate" in str(e) or "Too Many" in str(e):
            import time as _time
            _time.sleep(5)
            try:
                data = _fetch(ticker)
            except Exception as e2:
                data = {"ticker": ticker, "error": str(e2), "valid": False}
        else:
            data = {"ticker": ticker, "error": str(e), "valid": False}

    if use_cache:
        _cache[ticker] = data
        # Persist to disk every 50 new valid entries — resilient to interruption
        if data.get("valid") and len(_cache) % 50 == 0:
            save_disk_cache()
    return data


def clear_cache():
    global _request_count, _request_start
    _cache.clear()
    _etf_cache.clear()
    _request_count = 0
    _request_start = None


from .utils import safe_float as _safe


def _get_row(df, label):
    """Safely get a row from a DataFrame by label."""
    if df is None or df.empty:
        return None
    for idx in df.index:
        if label.lower() in str(idx).lower():
            vals = df.loc[idx].dropna()
            return vals if not vals.empty else None
    return None


def _fetch(ticker: str) -> dict:
    _throttle()
    tk = yf.Ticker(ticker)

    # fast_info: lightweight endpoint — price, 52-week range, shares, market cap
    # Falls back gracefully if unavailable (older yfinance or delisted tickers)
    fi = None
    try:
        fi = tk.fast_info
    except Exception:
        pass

    info = tk.info or {}

    # Price history (2 years for SMAs and relative calculations)
    hist = tk.history(period="2y")
    if hist.empty:
        return {"ticker": ticker, "error": "no price data", "valid": False}

    close = hist["Close"]
    # Prefer fast_info.last_price (single lightweight request) over computing from history
    current_price = None
    if fi is not None:
        try:
            current_price = _safe(fi.last_price)
        except Exception:
            pass
    if current_price is None:
        current_price = _safe(close.iloc[-1]) if len(close) > 0 else None

    # Financials — annual only (quarterly fetched but not yet used)
    fin = tk.financials
    bs = tk.balance_sheet
    cf = tk.cashflow

    # --- Current fundamentals ---
    eps = _safe(info.get("trailingEps"))
    bvps = _safe(info.get("bookValue"))
    pe = _safe(info.get("trailingPE"))
    pb = _safe(info.get("priceToBook"))
    roe = _safe(info.get("returnOnEquity"))
    if roe is not None:
        roe *= 100  # Convert to percentage
    gm = _safe(info.get("grossMargins"))
    if gm is not None:
        gm *= 100
    nm = _safe(info.get("profitMargins"))
    if nm is not None:
        nm *= 100
    de = _safe(info.get("debtToEquity"))
    cr = _safe(info.get("currentRatio"))
    # Prefer fast_info.shares (faster than info["sharesOutstanding"])
    shares = None
    if fi is not None:
        try:
            shares = _safe(fi.shares)
        except Exception:
            pass
    if shares is None:
        shares = _safe(info.get("sharesOutstanding"))
    sector = info.get("sector", "Unknown")
    industry = info.get("industry", "Unknown")
    dividend_yield = _safe(info.get("dividendYield"))
    if dividend_yield is not None:
        dividend_yield *= 100
    dps = _safe(info.get("dividendRate"))
    # Prefer fast_info for 52-week range (more reliable, same endpoint as price)
    hi52 = None
    lo52 = None
    if fi is not None:
        try:
            hi52 = _safe(fi.year_high)
            lo52 = _safe(fi.year_low)
        except Exception:
            pass
    if hi52 is None:
        hi52 = _safe(info.get("fiftyTwoWeekHigh"))
    if lo52 is None:
        lo52 = _safe(info.get("fiftyTwoWeekLow"))
    beta = _safe(info.get("beta"))

    # --- From financial statements ---
    def _latest(df, label):
        row = _get_row(df, label)
        return _safe(row.iloc[0]) if row is not None and len(row) > 0 else None

    def _prev(df, label, idx=1):
        row = _get_row(df, label)
        return _safe(row.iloc[idx]) if row is not None and len(row) > idx else None

    # Income statement
    revenue = _latest(fin, "Total Revenue")
    revenue_1y = _prev(fin, "Total Revenue", 1)
    revenue_2y = _prev(fin, "Total Revenue", 2)
    revenue_3y = _prev(fin, "Total Revenue", 3)
    ni = _latest(fin, "Net Income")
    ni_1y = _prev(fin, "Net Income", 1)
    ebit = _latest(fin, "EBIT")
    ebitda = _latest(fin, "EBITDA")
    gross_profit = _latest(fin, "Gross Profit")
    op_income = _latest(fin, "Operating Income")
    interest_exp = _latest(fin, "Interest Expense")

    # Prior year margins from statements
    gm_1y = None
    if revenue_1y and _prev(fin, "Gross Profit", 1):
        gp_1y = _prev(fin, "Gross Profit", 1)
        gm_1y = (gp_1y / revenue_1y) * 100 if revenue_1y else None
    gm_2y = None
    if revenue_2y and _prev(fin, "Gross Profit", 2):
        gp_2y = _prev(fin, "Gross Profit", 2)
        gm_2y = (gp_2y / revenue_2y) * 100 if revenue_2y else None
    gm_3y = None
    if revenue_3y and _prev(fin, "Gross Profit", 3):
        gp_3y = _prev(fin, "Gross Profit", 3)
        gm_3y = (gp_3y / revenue_3y) * 100 if revenue_3y else None

    # ROE history (compute from NI / equity)
    equity = _latest(bs, "Stockholders Equity") or _latest(bs, "Total Equity")
    equity_1y = _prev(bs, "Stockholders Equity", 1) or _prev(bs, "Total Equity", 1)
    equity_2y = _prev(bs, "Stockholders Equity", 2) or _prev(bs, "Total Equity", 2)
    equity_3y = _prev(bs, "Stockholders Equity", 3) or _prev(bs, "Total Equity", 3)
    roe_1y = (ni_1y / equity_1y * 100) if ni_1y and equity_1y and equity_1y != 0 else None
    roe_2y = (_prev(fin, "Net Income", 2) / equity_2y * 100) if _prev(fin, "Net Income", 2) and equity_2y and equity_2y != 0 else None
    roe_3y = (_prev(fin, "Net Income", 3) / equity_3y * 100) if _prev(fin, "Net Income", 3) and equity_3y and equity_3y != 0 else None

    # Balance sheet
    total_assets = _latest(bs, "Total Assets")
    total_assets_1y = _prev(bs, "Total Assets", 1)
    total_debt = _latest(bs, "Total Debt") or _latest(bs, "Long Term Debt")
    cash_equiv = _latest(bs, "Cash And Cash Equivalents") or _latest(bs, "Cash")
    cur_assets = _latest(bs, "Current Assets")
    cur_liab = _latest(bs, "Current Liabilities")
    shares_1y = _prev(bs, "Ordinary Shares Number", 1) or _prev(bs, "Share Issued", 1)

    # Prior-year current ratio and debt/equity from annual balance sheet
    cr_1y = None
    de_1y = None
    ca_1y = _prev(bs, "Current Assets", 1)
    cl_1y = _prev(bs, "Current Liabilities", 1)
    if ca_1y and cl_1y and cl_1y > 0:
        cr_1y = ca_1y / cl_1y
    td_1y = _prev(bs, "Total Debt", 1) or _prev(bs, "Long Term Debt", 1)
    if td_1y and equity_1y and equity_1y > 0:
        de_1y = td_1y / equity_1y

    # Cash flow
    fcf = _latest(cf, "Free Cash Flow")
    fcf_1y = _prev(cf, "Free Cash Flow", 1)
    op_cf = _latest(cf, "Operating Cash Flow") or _latest(cf, "Cash Flow From Continuing Operating Activities")
    capex = _latest(cf, "Capital Expenditure")
    dep_amort = _latest(cf, "Depreciation And Amortization") or _latest(fin, "Depreciation")
    div_paid = _latest(cf, "Common Stock Dividend Paid") or _latest(cf, "Cash Dividends Paid")

    # EPS history — compute from NI/shares, not from info (which is always current)
    if ni and shares and shares > 0:
        eps = ni / shares
    eps_1y = None
    if ni_1y and shares_1y and shares_1y > 0:
        eps_1y = ni_1y / shares_1y
    eps_2y = None
    ni_2y = _prev(fin, "Net Income", 2)
    shares_2y = _prev(bs, "Ordinary Shares Number", 2) or _prev(bs, "Share Issued", 2)
    if ni_2y and shares_2y:
        eps_2y = ni_2y / shares_2y

    # Price-based calculations
    sma200 = float(close.rolling(200).mean().iloc[-1]) if len(close) >= 200 else None
    sma50 = float(close.rolling(50).mean().iloc[-1]) if len(close) >= 50 else None
    atr_20 = None
    if len(hist) >= 21:
        tr = pd.concat([
            hist["High"] - hist["Low"],
            (hist["High"] - hist["Close"].shift(1)).abs(),
            (hist["Low"] - hist["Close"].shift(1)).abs()
        ], axis=1).max(axis=1)
        atr_20 = float(tr.rolling(20).mean().iloc[-1])

    # Price 1 year ago
    price_1y = float(close.iloc[-252]) if len(close) >= 252 else None
    price_60d_ago = float(close.iloc[-60]) if len(close) >= 60 else None
    price_20d_ago = float(close.iloc[-20]) if len(close) >= 20 else None

    # Sector ETF mapping
    sector_etf_map = {
        "Technology": "XLK", "Healthcare": "XLV", "Financial Services": "XLF",
        "Consumer Cyclical": "XLY", "Consumer Defensive": "XLP",
        "Energy": "XLE", "Industrials": "XLI", "Basic Materials": "XLB",
        "Utilities": "XLU", "Real Estate": "XLRE",
        "Communication Services": "XLC",
    }
    sector_etf = sector_etf_map.get(sector, "SPY")

    # Peer-relative strength (competitors first, sector ETF fallback)
    from .peers import get_peer_return
    stock_ret_60 = None
    if current_price and price_60d_ago and price_60d_ago > 0:
        stock_ret_60 = (current_price - price_60d_ago) / price_60d_ago * 100

    peer_rs, comp_type, comp_label = get_peer_return(ticker, sector)
    # Use peer RS if available, otherwise compute from sector ETF
    if peer_rs is not None:
        sector_ret_60 = stock_ret_60 - peer_rs if stock_ret_60 else None
        # Actually peer_rs IS the relative strength already
        sector_ret_60_raw = _get_sector_return(sector_etf)
    else:
        sector_ret_60 = _get_sector_return(sector_etf)
        peer_rs = (stock_ret_60 - sector_ret_60) if stock_ret_60 and sector_ret_60 else None
        comp_type = "etf"
        comp_label = sector_etf

    # ADX trend strength (14-period) — uses already-fetched price history
    adx_14 = None
    adx_dmp = None
    adx_dmn = None
    try:
        import pandas_ta_classic as ta
        adx_df = ta.adx(hist["High"], hist["Low"], hist["Close"], length=14)
        if adx_df is not None and not adx_df.empty:
            # Column names: ADX_14, DMP_14, DMN_14
            cols = list(adx_df.columns)
            adx_col = next((c for c in cols if c.startswith("ADX")), None)
            dmp_col = next((c for c in cols if c.startswith("DMP")), None)
            dmn_col = next((c for c in cols if c.startswith("DMN")), None)
            if adx_col:
                adx_14 = _safe(adx_df[adx_col].iloc[-1])
            if dmp_col:
                adx_dmp = _safe(adx_df[dmp_col].iloc[-1])
            if dmn_col:
                adx_dmn = _safe(adx_df[dmn_col].iloc[-1])
    except Exception:
        pass

    # 52-week high proximity — % price is below 52wk high (0 = at high, 30 = 30% below)
    below_hi52 = None
    if current_price and hi52 and hi52 > 0:
        below_hi52 = (hi52 - current_price) / hi52 * 100

    # Short interest — from info dict (already fetched)
    short_float = _safe(info.get("shortPercentOfFloat"))
    if short_float is not None:
        short_float *= 100  # decimal → percentage
    short_ratio = _safe(info.get("shortRatio"))

    # Institutional ownership % (from info, already fetched)
    inst_pct = _safe(info.get("heldPercentInstitutions"))
    if inst_pct is not None:
        inst_pct *= 100  # decimal → percentage

    # Analyst data — revisions, surprise track record, consensus, forward estimates
    _analyst = {}
    try:
        from .modules.analyst import _fetch_analyst_fields
        _fetch_analyst_fields(ticker, _analyst)
    except Exception:
        pass

    result = {
        "ticker": ticker, "valid": True, "price": current_price,
        "sector": sector, "industry": industry, "sector_etf": sector_etf,
        # Valuation
        "eps": eps, "eps_1y": eps_1y, "eps_2y": eps_2y,
        "bvps": bvps, "pe": pe, "pb": pb,
        # Profitability
        "roe": roe, "roe_1y": roe_1y, "roe_2y": roe_2y, "roe_3y": roe_3y,
        "gm": gm, "gm_1y": gm_1y, "gm_2y": gm_2y, "gm_3y": gm_3y,
        "nm": nm,
        # Growth
        "revenue": revenue, "revenue_1y": revenue_1y, "revenue_2y": revenue_2y, "revenue_3y": revenue_3y,
        "ni": ni, "ni_1y": ni_1y, "ebit": ebit, "ebitda": ebitda,
        "op_income": op_income, "interest_exp": interest_exp,
        # Balance sheet
        "total_assets": total_assets, "total_assets_1y": total_assets_1y,
        "total_debt": total_debt, "cash_equiv": cash_equiv,
        "cur_assets": cur_assets, "cur_liab": cur_liab,
        "cr": cr, "de": de, "cr_1y": cr_1y, "de_1y": de_1y,
        "shares": shares, "shares_1y": shares_1y,
        # Cash flow
        "fcf": fcf, "fcf_1y": fcf_1y, "op_cf": op_cf,
        "capex": capex, "dep_amort": dep_amort, "div_paid": div_paid,
        # Dividends
        "dps": dps, "dividend_yield": dividend_yield,
        # Price data
        "sma200": sma200, "sma50": sma50, "atr_20": atr_20,
        "hi52": hi52, "lo52": lo52, "beta": beta,
        "price_1y": price_1y, "price_60d_ago": price_60d_ago, "price_20d_ago": price_20d_ago,
        # Relative strength (peer or sector ETF)
        "stock_ret_60": stock_ret_60, "sector_ret_60": sector_ret_60,
        "peer_rs": peer_rs, "comp_type": comp_type, "comp_label": comp_label,
        # Technical / microstructure (live only — not point-in-time safe)
        "adx_14": adx_14, "adx_dmp": adx_dmp, "adx_dmn": adx_dmn,
        "below_hi52": below_hi52,
        "short_float": short_float, "short_ratio": short_ratio,
        "inst_pct": inst_pct,
        # Analyst signals (live only — not point-in-time safe for backtesting)
        "analyst_rev_net":      _analyst.get("analyst_rev_net"),
        "analyst_rev_net_7d":   _analyst.get("analyst_rev_net_7d"),
        "analyst_surprise_avg": _analyst.get("analyst_surprise_avg"),
        "analyst_beat_rate":    _analyst.get("analyst_beat_rate"),
        "analyst_buy_pct":      _analyst.get("analyst_buy_pct"),
        "analyst_fwd_growth":   _analyst.get("analyst_fwd_growth"),
        "analyst_target_upside": _analyst.get("analyst_target_upside"),
    }

    return result
