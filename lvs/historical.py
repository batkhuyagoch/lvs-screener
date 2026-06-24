"""Point-in-time historical data reconstruction.

Rebuilds what fundamentals were PUBLICLY AVAILABLE on a given date,
using yfinance quarterly/annual statements with a filing lag offset.

This is the critical piece that makes backtesting honest.
"""

import yfinance as yf
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from functools import lru_cache
import time

# Cache ticker objects to avoid redundant API calls
_ticker_cache = {}
# Cache sector ETF history: {etf_ticker: DataFrame} — populated once per session
_etf_hist_cache = {}


def _get_ticker(symbol):
    if symbol not in _ticker_cache:
        _ticker_cache[symbol] = yf.Ticker(symbol)
    return _ticker_cache[symbol]


def _safe(val):
    if val is None:
        return None
    try:
        v = float(val)
        return None if (np.isnan(v) or np.isinf(v)) else v
    except (TypeError, ValueError):
        return None


def _get_available_quarters(df, as_of_date, filing_lag_days=45):
    """Filter DataFrame columns to only quarters that were FILED before as_of_date.

    A quarter ending 2024-09-30 is typically filed ~45 days later (mid-Nov).
    So on 2024-11-01, Q3 2024 is NOT yet available. Q2 2024 IS available.
    """
    if df is None or df.empty:
        return pd.DataFrame()

    cutoff = as_of_date - timedelta(days=filing_lag_days)
    # Columns are period-end dates (Timestamps)
    available_cols = [col for col in df.columns if col.to_pydatetime().replace(tzinfo=None) <= cutoff]

    if not available_cols:
        return pd.DataFrame()

    return df[sorted(available_cols, reverse=True)]


def _row_val(df, label, col_idx=0):
    """Get a value from a DataFrame by row label (fuzzy match) and column index."""
    if df is None or df.empty:
        return None
    for idx in df.index:
        if label.lower() in str(idx).lower():
            if col_idx < len(df.columns):
                return _safe(df.loc[idx].iloc[col_idx])
    return None


def _ttm_sum(df, label, max_quarters=4):
    """Compute trailing twelve months by summing the last N available quarters."""
    if df is None or df.empty:
        return None
    for idx in df.index:
        if label.lower() in str(idx).lower():
            vals = df.loc[idx].dropna().head(max_quarters)
            if len(vals) >= 4:
                return _safe(vals.sum())
            elif len(vals) >= 2:
                # Annualize if fewer quarters
                return _safe(vals.sum() * (4 / len(vals)))
    return None


def get_stock_data_as_of(ticker: str, as_of_date: datetime, filing_lag_days: int = 45) -> dict:
    """Reconstruct what fundamentals were publicly available on as_of_date.

    This is the honest version of data.get_stock_data() — it only uses
    data that a real investor could have accessed on the given date.
    """
    try:
        return _fetch_historical(ticker, as_of_date, filing_lag_days)
    except Exception as e:
        return {"ticker": ticker, "valid": False, "error": str(e)}


def _fetch_historical(ticker, as_of_date, filing_lag_days):
    tk = _get_ticker(ticker)

    # Fetch all statements (yfinance caches these per ticker)
    try:
        qfin = tk.quarterly_financials
        qbs = tk.quarterly_balance_sheet
        qcf = tk.quarterly_cashflow
        fin = tk.financials
        bs = tk.balance_sheet
        cf = tk.cashflow
        info = tk.info or {}
    except Exception:
        # Rate limit retry
        time.sleep(2)
        qfin = tk.quarterly_financials
        qbs = tk.quarterly_balance_sheet
        qcf = tk.quarterly_cashflow
        fin = tk.financials
        bs = tk.balance_sheet
        cf = tk.cashflow
        info = tk.info or {}

    # Filter to only FILED statements
    aq_fin = _get_available_quarters(qfin, as_of_date, filing_lag_days)
    aq_bs = _get_available_quarters(qbs, as_of_date, filing_lag_days)
    aq_cf = _get_available_quarters(qcf, as_of_date, filing_lag_days)
    a_fin = _get_available_quarters(fin, as_of_date, filing_lag_days)
    a_bs = _get_available_quarters(bs, as_of_date, filing_lag_days)
    a_cf = _get_available_quarters(cf, as_of_date, filing_lag_days)

    if aq_fin.empty and a_fin.empty:
        return {"ticker": ticker, "valid": False, "error": "no financial data for this date"}

    # --- Price data as of as_of_date ---
    start_price = as_of_date - timedelta(days=600)
    end_price = as_of_date + timedelta(days=5)
    try:
        hist = tk.history(start=start_price.strftime("%Y-%m-%d"), end=end_price.strftime("%Y-%m-%d"))
    except Exception:
        time.sleep(2)
        hist = tk.history(start=start_price.strftime("%Y-%m-%d"), end=end_price.strftime("%Y-%m-%d"))

    if hist.empty:
        return {"ticker": ticker, "valid": False, "error": "no price data for this date"}

    # Get price on or before as_of_date
    close = hist["Close"]
    valid_prices = close[close.index <= pd.Timestamp(as_of_date, tz=close.index.tz)]
    if valid_prices.empty:
        valid_prices = close
    current_price = float(valid_prices.iloc[-1])

    # SMAs from historical prices
    sma200 = float(valid_prices.rolling(200).mean().iloc[-1]) if len(valid_prices) >= 200 else None
    sma50 = float(valid_prices.rolling(50).mean().iloc[-1]) if len(valid_prices) >= 50 else None

    # 52-week high/low
    yr_prices = valid_prices.tail(252)
    hi52 = float(yr_prices.max()) if len(yr_prices) > 20 else None
    lo52 = float(yr_prices.min()) if len(yr_prices) > 20 else None

    # Price 1yr ago, 60d ago, 20d ago
    price_1y = float(valid_prices.iloc[-252]) if len(valid_prices) >= 252 else None
    price_60d_ago = float(valid_prices.iloc[-60]) if len(valid_prices) >= 60 else None
    price_20d_ago = float(valid_prices.iloc[-20]) if len(valid_prices) >= 20 else None

    # ATR
    atr_20 = None
    if len(hist) >= 21:
        tr = pd.concat([
            hist["High"] - hist["Low"],
            (hist["High"] - hist["Close"].shift(1)).abs(),
            (hist["Low"] - hist["Close"].shift(1)).abs()
        ], axis=1).max(axis=1)
        valid_tr = tr[tr.index <= pd.Timestamp(as_of_date, tz=tr.index.tz)]
        if len(valid_tr) >= 20:
            atr_20 = float(valid_tr.rolling(20).mean().iloc[-1])

    # --- Fundamentals (TTM from quarterly, or annual fallback) ---
    revenue = _ttm_sum(aq_fin, "Total Revenue") or _row_val(a_fin, "Total Revenue")
    ni = _ttm_sum(aq_fin, "Net Income") or _row_val(a_fin, "Net Income")
    ebit = _ttm_sum(aq_fin, "EBIT") or _row_val(a_fin, "EBIT")
    ebitda = _ttm_sum(aq_fin, "EBITDA") or _row_val(a_fin, "EBITDA")
    gross_profit = _ttm_sum(aq_fin, "Gross Profit") or _row_val(a_fin, "Gross Profit")
    op_income = _ttm_sum(aq_fin, "Operating Income") or _row_val(a_fin, "Operating Income")
    interest_exp = _ttm_sum(aq_fin, "Interest Expense") or _row_val(a_fin, "Interest Expense")
    dep_amort = _ttm_sum(aq_fin, "Depreciation") or _row_val(a_fin, "Depreciation")

    # Prior year revenue (from quarterly, offset by 4 quarters)
    revenue_1y = None
    if not aq_fin.empty and len(aq_fin.columns) >= 8:
        rev_row = None
        for idx in aq_fin.index:
            if "total revenue" in str(idx).lower():
                rev_row = aq_fin.loc[idx]
                break
        if rev_row is not None:
            rev_1y_vals = rev_row.iloc[4:8].dropna()
            if len(rev_1y_vals) >= 4:
                revenue_1y = _safe(rev_1y_vals.sum())
    if revenue_1y is None:
        revenue_1y = _row_val(a_fin, "Total Revenue", 1)

    # NI prior year
    ni_1y = _row_val(a_fin, "Net Income", 1)

    # Balance sheet (latest available quarter)
    total_assets = _row_val(aq_bs, "Total Assets") or _row_val(a_bs, "Total Assets")
    total_assets_1y = _row_val(a_bs, "Total Assets", 1)
    total_debt = _row_val(aq_bs, "Total Debt") or _row_val(aq_bs, "Long Term Debt") or _row_val(a_bs, "Total Debt")
    cash_equiv = _row_val(aq_bs, "Cash And Cash Equivalents") or _row_val(aq_bs, "Cash") or _row_val(a_bs, "Cash")
    cur_assets = _row_val(aq_bs, "Current Assets") or _row_val(a_bs, "Current Assets")
    cur_liab = _row_val(aq_bs, "Current Liabilities") or _row_val(a_bs, "Current Liabilities")
    equity = _row_val(aq_bs, "Stockholders Equity") or _row_val(aq_bs, "Total Equity") or _row_val(a_bs, "Stockholders Equity")
    shares = _row_val(aq_bs, "Ordinary Shares") or _row_val(aq_bs, "Share Issued") or _row_val(a_bs, "Ordinary Shares")
    shares_1y = _row_val(a_bs, "Ordinary Shares", 1) or _row_val(a_bs, "Share Issued", 1)

    # Cash flow (TTM)
    fcf = _ttm_sum(aq_cf, "Free Cash Flow") or _row_val(a_cf, "Free Cash Flow")
    fcf_1y = _row_val(a_cf, "Free Cash Flow", 1)
    op_cf = _ttm_sum(aq_cf, "Operating Cash Flow") or _ttm_sum(aq_cf, "Cash Flow From Continuing") or _row_val(a_cf, "Operating Cash Flow")
    capex = _ttm_sum(aq_cf, "Capital Expenditure") or _row_val(a_cf, "Capital Expenditure")
    div_paid = _ttm_sum(aq_cf, "Dividend") or _row_val(a_cf, "Dividend")

    # Computed ratios
    eps = (ni / shares) if ni and shares and shares > 0 else None
    eps_1y = (ni_1y / shares_1y) if ni_1y and shares_1y and shares_1y > 0 else None
    eps_2y = None
    ni_2y = _row_val(a_fin, "Net Income", 2)
    shares_2y = _row_val(a_bs, "Ordinary Shares", 2) or _row_val(a_bs, "Share Issued", 2)
    if ni_2y and shares_2y and shares_2y > 0:
        eps_2y = ni_2y / shares_2y

    pe = (current_price / eps) if eps and eps > 0 else None
    bvps = (equity / shares) if equity and shares and shares > 0 else None
    pb = (current_price / bvps) if bvps and bvps > 0 else None

    roe = (ni / equity * 100) if ni and equity and equity != 0 else None
    gm = (gross_profit / revenue * 100) if gross_profit and revenue and revenue > 0 else None
    nm = (ni / revenue * 100) if ni and revenue and revenue > 0 else None

    cr = (cur_assets / cur_liab) if cur_assets and cur_liab and cur_liab > 0 else None
    de = (total_debt / equity) if total_debt and equity and equity > 0 else None

    # Historical margins for moat proxy
    gm_vals = []
    for i in range(4):
        r = _row_val(a_fin, "Total Revenue", i)
        g = _row_val(a_fin, "Gross Profit", i)
        if r and g and r > 0:
            gm_vals.append(g / r * 100)
    gm_1y = gm_vals[1] if len(gm_vals) > 1 else None
    gm_2y = gm_vals[2] if len(gm_vals) > 2 else None
    gm_3y = gm_vals[3] if len(gm_vals) > 3 else None

    # ROE history
    roe_1y = None
    eq_1y = _row_val(a_bs, "Stockholders Equity", 1) or _row_val(a_bs, "Total Equity", 1)
    if ni_1y and eq_1y and eq_1y != 0:
        roe_1y = ni_1y / eq_1y * 100
    roe_2y = roe_3y = None

    revenue_2y = _row_val(a_fin, "Total Revenue", 2)
    revenue_3y = _row_val(a_fin, "Total Revenue", 3)

    # DPS — info.get("dividendRate") is live snapshot, not point-in-time.
    # Approximate from dividends paid / shares over TTM instead.
    dps = None
    if div_paid and shares and shares > 0:
        dps = abs(_safe(div_paid) or 0) / shares
    if not dps:
        dps = None

    # Sector (static from info)
    sector = info.get("sector", "Unknown")

    # Sector ETF
    sector_etf_map = {
        "Technology": "XLK", "Healthcare": "XLV", "Financial Services": "XLF",
        "Consumer Cyclical": "XLY", "Consumer Defensive": "XLP",
        "Energy": "XLE", "Industrials": "XLI", "Basic Materials": "XLB",
        "Utilities": "XLU", "Real Estate": "XLRE", "Communication Services": "XLC",
    }
    sector_etf = sector_etf_map.get(sector, "SPY")

    # Sector RS (historical) — ETF history cached per session to avoid repeated fetches
    stock_ret_60 = ((current_price - price_60d_ago) / price_60d_ago * 100) if current_price and price_60d_ago and price_60d_ago > 0 else None
    sector_ret_60 = None
    try:
        if sector_etf not in _etf_hist_cache:
            etf = _get_ticker(sector_etf)
            _etf_hist_cache[sector_etf] = etf.history(period="5y")
        etf_hist = _etf_hist_cache[sector_etf]
        if len(etf_hist) >= 60:
            ec = etf_hist["Close"]
            tz = ec.index.tz
            cutoff = pd.Timestamp(as_of_date).tz_localize(tz) if tz else pd.Timestamp(as_of_date)
            valid_ec = ec[ec.index <= cutoff]
            if len(valid_ec) >= 60:
                sector_ret_60 = float((valid_ec.iloc[-1] - valid_ec.iloc[-60]) / valid_ec.iloc[-60] * 100)
    except Exception:
        pass

    # Volume data
    volume_surge = False
    if len(hist) >= 21:
        vol = hist["Volume"]
        valid_vol = vol[vol.index <= pd.Timestamp(as_of_date, tz=vol.index.tz)]
        if len(valid_vol) >= 20:
            avg_vol = float(valid_vol.rolling(20).mean().iloc[-1])
            cur_vol = float(valid_vol.iloc[-1])
            volume_surge = cur_vol > 2 * avg_vol if avg_vol > 0 else False

    return {
        "ticker": ticker, "valid": True, "price": current_price,
        "backtest": True,
        "as_of_date": as_of_date.strftime("%Y-%m-%d"),
        "sector": sector, "industry": info.get("industry", "Unknown"), "sector_etf": sector_etf,
        "eps": eps, "eps_1y": eps_1y, "eps_2y": eps_2y,
        "bvps": bvps, "pe": pe, "pb": pb,
        "roe": roe, "roe_1y": roe_1y, "roe_2y": roe_2y, "roe_3y": roe_3y,
        "gm": gm, "gm_1y": gm_1y, "gm_2y": gm_2y, "gm_3y": gm_3y, "nm": nm,
        "revenue": revenue, "revenue_1y": revenue_1y, "revenue_2y": revenue_2y, "revenue_3y": revenue_3y,
        "ni": ni, "ni_1y": ni_1y, "ebit": ebit, "ebitda": ebitda,
        "op_income": op_income, "interest_exp": interest_exp,
        "total_assets": total_assets, "total_assets_1y": total_assets_1y,
        "total_debt": total_debt, "cash_equiv": cash_equiv,
        "cur_assets": cur_assets, "cur_liab": cur_liab,
        "cr": cr, "de": de, "cr_1y": None, "de_1y": None,
        "shares": shares, "shares_1y": shares_1y,
        "fcf": fcf, "fcf_1y": fcf_1y, "op_cf": op_cf,
        "capex": capex, "dep_amort": dep_amort, "div_paid": div_paid,
        "dps": dps, "dividend_yield": None,
        "sma200": sma200, "sma50": sma50, "atr_20": atr_20,
        "hi52": hi52, "lo52": lo52, "beta": None,  # info.get("beta") is live-only
        "price_1y": price_1y, "price_60d_ago": price_60d_ago, "price_20d_ago": price_20d_ago,
        "stock_ret_60": stock_ret_60, "sector_ret_60": sector_ret_60,
        "volume_surge": volume_surge,
    }
