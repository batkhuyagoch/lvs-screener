"""Full multi-date accuracy study — quarterly entry points across 3 years.

Tests the screener at 13 quarterly entry dates (Jan 2022 – Jan 2025),
scoring stocks with ONLY data available at each date, then measuring
what happened 12 months later.

Key design:
- Pre-fetch all financial statements per ticker ONCE (avoids rate limits)
- Reconstruct point-in-time fundamentals at each test date locally
- Score top N by composite, pick portfolio, measure forward returns
- Report: alpha, win rate, rank correlation (Spearman score → return)

Answers: "Does a higher composite score actually predict higher returns?"
"""

import yfinance as yf
import pandas as pd
import numpy as np
import time
import pickle
import hashlib
from pathlib import Path
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from scipy import stats

from lvs.universe import get_universe
from lvs.composite import score_stock, REGIME_WEIGHTS
from lvs.historical import _get_available_quarters, _row_val, _ttm_sum, _safe

# ─── Disk cache config ────────────────────────────────────────────────────────
_CACHE_DIR = Path(__file__).parent.parent / "output" / "bt_cache"
_CACHE_TTL_HOURS = 24   # Refresh if older than this


def _cache_key(tickers: list) -> str:
    return hashlib.md5(",".join(sorted(tickers)).encode()).hexdigest()[:10]


def _load_disk_cache(tickers: list):
    """Load pre-fetch cache from disk if it exists and is fresh."""
    path = _CACHE_DIR / f"prefetch_{_cache_key(tickers)}.pkl"
    if not path.exists():
        return None
    age_h = (time.time() - path.stat().st_mtime) / 3600
    if age_h > _CACHE_TTL_HOURS:
        return None
    try:
        with open(path, "rb") as f:
            data = pickle.load(f)
        print(f"  Loaded pre-fetch cache from disk ({age_h:.1f}h old) — skipping Phase 1 API calls")
        return data
    except Exception:
        return None


def _save_disk_cache(tickers: list, payload: dict):
    """Persist pre-fetch cache to disk for fast re-runs."""
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _CACHE_DIR / f"prefetch_{_cache_key(tickers)}.pkl"
    try:
        with open(path, "wb") as f:
            pickle.dump(payload, f, protocol=pickle.HIGHEST_PROTOCOL)
        print(f"  Saved pre-fetch cache → {path}")
    except Exception as e:
        print(f"  Warning: could not save cache — {e}")


# ─── SPX price cache ─────────────────────────────────────────────────────────
# Cached separately so it survives across runs without re-fetching every time.

_SPX_CACHE_PATH = _CACHE_DIR / "spx_hist.pkl"
_SPX_CACHE_TTL_HOURS = 24


def _load_spx_cache():
    if not _SPX_CACHE_PATH.exists():
        return None
    age_h = (time.time() - _SPX_CACHE_PATH.stat().st_mtime) / 3600
    if age_h > _SPX_CACHE_TTL_HOURS:
        return None
    try:
        with open(_SPX_CACHE_PATH, "rb") as f:
            return pickle.load(f)
    except Exception:
        return None


def _save_spx_cache(hist):
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        with open(_SPX_CACHE_PATH, "wb") as f:
            pickle.dump(hist, f, protocol=pickle.HIGHEST_PROTOCOL)
    except Exception:
        pass


def _fetch_spx_hist():
    """Fetch SPX price history: disk cache → yfinance → FRED fallback."""
    # 1. Disk cache
    cached = _load_spx_cache()
    if cached is not None:
        return cached

    # 2. yfinance (primary)
    try:
        raw = yf.download("^GSPC", start=PRICE_START, progress=False, auto_adjust=True)
        if raw is not None and not raw.empty:
            _save_spx_cache(raw)
            print("  SPX loaded from yfinance")
            return raw
    except Exception as e:
        print(f"  yfinance SPX failed ({e}) — trying FRED fallback...")

    # 3. FRED SP500 series (Federal Reserve, free, no API key, no rate limits)
    try:
        import pandas_datareader.data as pdr
        from datetime import date
        fred = pdr.get_data_fred("SP500", start=PRICE_START, end=date.today().isoformat())
        if fred is not None and not fred.empty:
            # FRED returns a Series named SP500; rename to Close for _forward_return compat
            fred.columns = ["Close"] if hasattr(fred, "columns") else None
            if isinstance(fred, pd.DataFrame):
                pass  # already has columns
            else:
                fred = fred.to_frame("Close")
            _save_spx_cache(fred)
            print(f"  SPX loaded from FRED ({len(fred)} rows)")
            return fred
    except Exception as e:
        print(f"  FRED fallback also failed ({e})")

    print("  Warning: SPX data unavailable — using hardcoded regime map, raw returns only")
    return None


# ─── Row-label index helpers ─────────────────────────────────────────────────

def _build_label_index(df: pd.DataFrame) -> dict:
    """Build {lower_label: integer_row_position} for O(1) _row_val / _ttm_sum lookups."""
    if df is None or df.empty:
        return {}
    return {str(idx).lower(): pos for pos, idx in enumerate(df.index)}


def _row_val_fast(df, label, col_idx=0, idx_map=None):
    """Like _row_val but uses pre-built index dict when available."""
    if df is None or df.empty:
        return None
    lbl = label.lower()
    pos = None
    if idx_map:
        pos = idx_map.get(lbl)
        if pos is None:
            for k, v in idx_map.items():
                if lbl in k:
                    pos = v
                    break
    else:
        for i, idx in enumerate(df.index):
            if lbl in str(idx).lower():
                pos = i
                break
    if pos is None or col_idx >= len(df.columns):
        return None
    return _safe(df.iat[pos, col_idx])


def _ttm_sum_fast(df, label, max_quarters=4, idx_map=None):
    """Like _ttm_sum but uses pre-built index dict when available."""
    if df is None or df.empty:
        return None
    lbl = label.lower()
    pos = None
    if idx_map:
        pos = idx_map.get(lbl)
        if pos is None:
            for k, v in idx_map.items():
                if lbl in k:
                    pos = v
                    break
    else:
        for i, idx in enumerate(df.index):
            if lbl in str(idx).lower():
                pos = i
                break
    if pos is None:
        return None
    vals = df.iloc[pos].dropna().head(max_quarters)
    if len(vals) >= 4:
        return _safe(vals.sum())
    elif len(vals) >= 2:
        return _safe(vals.sum() * (4 / len(vals)))
    return None


# ─── Bulk price download ─────────────────────────────────────────────────────

PRICE_START = "2015-01-01"   # 10+ years of price history for robust SMA/momentum/RS


def _bulk_download_prices(tickers: list, extra: list = None) -> dict:
    """Download price history for all tickers in ONE yf.download() call.

    Uses PRICE_START (2015-01-01) for 10yr history — better SMA/momentum/RS accuracy.
    Returns {ticker: DataFrame} mapping.
    """
    all_syms = list(dict.fromkeys(tickers + (extra or [])))  # dedupe, preserve order
    print(f"  Bulk downloading prices for {len(all_syms)} symbols (from {PRICE_START})...")
    try:
        raw = yf.download(
            tickers=all_syms,
            start=PRICE_START,
            group_by="ticker",
            threads=True,
            auto_adjust=True,
            progress=False,
        )
    except Exception as e:
        print(f"  Warning: bulk download failed ({e}) — falling back to per-ticker")
        return {}

    result = {}
    if isinstance(raw.columns, pd.MultiIndex):
        # yf.download returns (ticker, field) at levels 0/1
        available = raw.columns.get_level_values(0).unique().tolist()
        for sym in available:
            try:
                df = raw.xs(sym, axis=1, level=0).dropna(how="all")
                if not df.empty:
                    result[sym] = df
            except Exception:
                pass
    else:
        # Single ticker returned as flat DataFrame
        if len(all_syms) == 1 and not raw.empty:
            result[all_syms[0]] = raw
    return result


# ─── Test dates: monthly first-business-day from Jan 2022 → Mar 2025 ────────
# Each needs 12 months of FORWARD returns.
# Today = Apr 2026 → last entry with full 12mo data is Apr 2025, but use Mar 2025 for safety.
# Financial statements go back to 2021 in yfinance → Jan 2022 is safe earliest start.
def _monthly_test_dates(start: str = "2022-01-01", end: str = "2025-03-01") -> list:
    """Generate first-business-day-of-month dates between start and end (inclusive)."""
    dates = pd.date_range(start=start, end=end, freq="BMS")  # Business Month Start
    return [d.to_pydatetime() for d in dates]


TEST_DATES = _monthly_test_dates()

# Regime-aware min_score thresholds — bear/downturn suppress momentum so lower bar needed
REGIME_MIN_SCORE = {
    "UPTREND":  20,
    "DOWNTURN": 15,
    "RECOVERY": 15,
    "BEAR":     10,
}

# Fallback hardcoded regimes (used if SPX data unavailable)
_DATE_REGIMES_FALLBACK = {
    "2022-01-03": "DOWNTURN",
    "2022-04-04": "DOWNTURN",
    "2022-07-05": "BEAR",
    "2022-10-03": "BEAR",
    "2023-01-03": "RECOVERY",
    "2023-04-03": "RECOVERY",
    "2023-07-03": "UPTREND",
    "2023-10-02": "UPTREND",
    "2024-01-02": "UPTREND",
    "2024-04-01": "UPTREND",
    "2024-07-01": "DOWNTURN",
    "2024-10-01": "UPTREND",
    "2025-01-02": "DOWNTURN",
}
# Populated at runtime by _build_regime_map()
DATE_REGIMES: dict = {}

SECTOR_ETF = {
    "Technology": "XLK", "Healthcare": "XLV", "Financial Services": "XLF",
    "Consumer Cyclical": "XLY", "Consumer Defensive": "XLP",
    "Energy": "XLE", "Industrials": "XLI", "Basic Materials": "XLB",
    "Utilities": "XLU", "Real Estate": "XLRE", "Communication Services": "XLC",
}

ALL_SECTOR_ETFS = list(SECTOR_ETF.values())  # 11 ETFs for bulk download


def _build_regime_map(spx_hist: pd.DataFrame) -> dict:
    """Compute regime for each TEST_DATE from SPX price history.

    Rules (applied in priority order):
      BEAR     — price < SMA200 AND SMA50 < SMA200 AND drawdown from 52w-high > 15%
      DOWNTURN — price < SMA200 OR (price < SMA50 AND SMA50 < SMA200)
      RECOVERY — price > SMA200 AND prior 3mo return > 0 AND SMA50 still < SMA200
      UPTREND  — price > SMA200 AND SMA50 > SMA200
    """
    if spx_hist is None or (hasattr(spx_hist, "empty") and spx_hist.empty):
        return _DATE_REGIMES_FALLBACK.copy()

    # Handle both DataFrame and Series inputs
    close = spx_hist["Close"] if isinstance(spx_hist, pd.DataFrame) and "Close" in spx_hist.columns else spx_hist
    tz = close.index.tz
    regimes = {}

    for test_date in TEST_DATES:
        date_str = test_date.strftime("%Y-%m-%d")
        cutoff = pd.Timestamp(test_date).tz_localize(tz) if tz else pd.Timestamp(test_date)
        hist = close[close.index <= cutoff]

        if len(hist) < 200:
            regimes[date_str] = _DATE_REGIMES_FALLBACK.get(date_str, "UPTREND")
            continue

        price  = float(hist.iloc[-1])
        sma50  = float(hist.rolling(50).mean().iloc[-1])
        sma200 = float(hist.rolling(200).mean().iloc[-1])
        hi52   = float(hist.tail(252).max())
        drawdown = (price - hi52) / hi52 * 100  # negative = below peak

        # 3-month momentum (~63 trading days)
        mo3 = float((price - hist.iloc[-63]) / hist.iloc[-63] * 100) if len(hist) >= 63 else 0.0

        if price < sma200 and sma50 < sma200 and drawdown < -15:
            regime = "BEAR"
        elif price < sma200 or (price < sma50 and sma50 < sma200):
            regime = "DOWNTURN"
        elif price > sma200 and sma50 < sma200 and mo3 > 0:
            regime = "RECOVERY"
        else:
            regime = "UPTREND"

        regimes[date_str] = regime

    return regimes


# ─── Pre-fetch all data for one ticker ────────────────────────────────────
def _prefetch(ticker: str, price_data: dict = None):
    """Fetch financial statements for a ticker. Uses pre-downloaded price data if provided.

    Args:
        ticker:     Stock symbol.
        price_data: Dict of {symbol: DataFrame} from _bulk_download_prices(). When
                    provided, skips the per-ticker .history() API call entirely.

    Returns cache dict or None if data unavailable.
    """
    try:
        tk = yf.Ticker(ticker)
        info = tk.info or {}
        if not info.get("sector"):
            return None

        # Financial statements — still fetched per-ticker (no bulk API for these)
        qfin = tk.quarterly_financials
        qbs = tk.quarterly_balance_sheet
        qcf = tk.quarterly_cashflow
        fin = tk.financials
        bs = tk.balance_sheet
        cf = tk.cashflow

        # Price history — use bulk-downloaded data when available
        if price_data and ticker in price_data:
            hist = price_data[ticker]
        else:
            hist = tk.history(start=PRICE_START)

        if hist.empty or len(hist) < 252:
            return None

        return {
            "ticker": ticker,
            "info": info,
            "qfin": qfin, "qbs": qbs, "qcf": qcf,
            "fin": fin, "bs": bs, "cf": cf,
            "hist": hist,
            # Pre-built row-label indices — O(1) lookups in _reconstruct()
            "_idx_fin":  _build_label_index(fin),
            "_idx_qfin": _build_label_index(qfin),
            "_idx_bs":   _build_label_index(bs),
            "_idx_qbs":  _build_label_index(qbs),
            "_idx_cf":   _build_label_index(cf),
            "_idx_qcf":  _build_label_index(qcf),
        }
    except Exception:
        return None


# ─── Pre-compute price metrics for all (ticker, date) combos ────────────────
def _precompute_price_metrics(caches: dict, test_dates: list) -> dict:
    """Compute SMA/ATR/range metrics for every (ticker, test_date) in one pass.

    Eliminates 1,040 repeated pandas filter + rolling operations from _reconstruct().
    Returns {(ticker, date_str): metrics_dict | None}.
    """
    result = {}
    for ticker, cache in caches.items():
        hist_full = cache["hist"]
        tz = hist_full.index.tz

        for test_date in test_dates:
            date_str = test_date.strftime("%Y-%m-%d")
            cutoff = pd.Timestamp(test_date).tz_localize(tz) if tz else pd.Timestamp(test_date)
            hist = hist_full[hist_full.index <= cutoff]

            if len(hist) < 20:
                result[(ticker, date_str)] = None
                continue

            close = hist["Close"]
            price   = float(close.iloc[-1])
            sma200  = float(close.rolling(200).mean().iloc[-1]) if len(close) >= 200 else None
            sma50   = float(close.rolling(50).mean().iloc[-1])  if len(close) >= 50  else None
            hi52    = float(close.tail(252).max()) if len(close) > 20 else None
            lo52    = float(close.tail(252).min()) if len(close) > 20 else None
            p1y     = float(close.iloc[-252]) if len(close) >= 252 else None
            p60d    = float(close.iloc[-60])  if len(close) >= 60  else None
            p20d    = float(close.iloc[-20])  if len(close) >= 20  else None

            atr_20 = None
            if len(hist) >= 21:
                tr = pd.concat([
                    hist["High"] - hist["Low"],
                    (hist["High"] - hist["Close"].shift(1)).abs(),
                    (hist["Low"]  - hist["Close"].shift(1)).abs(),
                ], axis=1).max(axis=1)
                atr_20 = float(tr.rolling(20).mean().iloc[-1])

            ret60 = ((price - p60d) / p60d * 100) if price and p60d and p60d > 0 else None

            result[(ticker, date_str)] = {
                "price": price, "sma200": sma200, "sma50": sma50,
                "hi52": hi52, "lo52": lo52, "atr_20": atr_20,
                "price_1y": p1y, "price_60d_ago": p60d, "price_20d_ago": p20d,
                "stock_ret_60": ret60,
            }
    return result


# ─── Reconstruct point-in-time data from pre-fetched cache ────────────────
def _reconstruct(cache: dict, as_of_date: datetime, filing_lag: int = 45,
                 price_metrics: dict = None, etf_prices: dict = None) -> dict:
    """Build a score_stock-compatible dict from cached data at as_of_date.

    Args:
        price_metrics: Optional pre-computed metrics from _precompute_price_metrics().
                       When provided, skips all pandas filter/rolling operations.
        etf_prices:    Optional {etf_ticker: DataFrame} from bulk download.
                       Used to compute point-in-time sector_ret_60.
    """
    ticker = cache["ticker"]
    info = cache["info"]
    date_str = as_of_date.strftime("%Y-%m-%d")

    # ── Price metrics ──────────────────────────────────────────────────────
    if price_metrics and (ticker, date_str) in price_metrics:
        pm = price_metrics[(ticker, date_str)]
        if pm is None:
            return {"ticker": ticker, "valid": False, "error": "insufficient price history"}
        current_price  = pm["price"]
        sma200         = pm["sma200"]
        sma50          = pm["sma50"]
        hi52           = pm["hi52"]
        lo52           = pm["lo52"]
        atr_20         = pm["atr_20"]
        price_1y       = pm["price_1y"]
        price_60d_ago  = pm["price_60d_ago"]
        price_20d_ago  = pm["price_20d_ago"]
        stock_ret_60   = pm["stock_ret_60"]
    else:
        # Fallback: compute on-the-fly (original path)
        hist_full = cache["hist"]
        tz = hist_full.index.tz
        cutoff_ts = pd.Timestamp(as_of_date).tz_localize(tz) if tz else pd.Timestamp(as_of_date)
        hist = hist_full[hist_full.index <= cutoff_ts]
        if len(hist) < 20:
            return {"ticker": ticker, "valid": False, "error": "insufficient price history"}
        close = hist["Close"]
        current_price = float(close.iloc[-1])
        sma200 = float(close.rolling(200).mean().iloc[-1]) if len(close) >= 200 else None
        sma50  = float(close.rolling(50).mean().iloc[-1])  if len(close) >= 50  else None
        hi52   = float(close.tail(252).max()) if len(close) > 20 else None
        lo52   = float(close.tail(252).min()) if len(close) > 20 else None
        price_1y      = float(close.iloc[-252]) if len(close) >= 252 else None
        price_60d_ago = float(close.iloc[-60])  if len(close) >= 60  else None
        price_20d_ago = float(close.iloc[-20])  if len(close) >= 20  else None
        atr_20 = None
        if len(hist) >= 21:
            tr = pd.concat([
                hist["High"] - hist["Low"],
                (hist["High"] - hist["Close"].shift(1)).abs(),
                (hist["Low"]  - hist["Close"].shift(1)).abs(),
            ], axis=1).max(axis=1)
            atr_20 = float(tr.rolling(20).mean().iloc[-1])
        stock_ret_60 = ((current_price - price_60d_ago) / price_60d_ago * 100
                        if current_price and price_60d_ago and price_60d_ago > 0 else None)

    # ── Financial statements filtered to point-in-time ────────────────────
    aq_fin = _get_available_quarters(cache["qfin"], as_of_date, filing_lag)
    aq_bs  = _get_available_quarters(cache["qbs"],  as_of_date, filing_lag)
    aq_cf  = _get_available_quarters(cache["qcf"],  as_of_date, filing_lag)
    a_fin  = _get_available_quarters(cache["fin"],  as_of_date, filing_lag)
    a_bs   = _get_available_quarters(cache["bs"],   as_of_date, filing_lag)
    a_cf   = _get_available_quarters(cache["cf"],   as_of_date, filing_lag)

    if aq_fin.empty and a_fin.empty:
        return {"ticker": ticker, "valid": False, "error": "no financials at this date"}

    # Retrieve pre-built label indices (built once in _prefetch, used here for O(1) lookup)
    # _get_available_quarters returns a column-filtered view, so row indices are unchanged.
    idx_fin  = cache.get("_idx_fin",  {})
    idx_qfin = cache.get("_idx_qfin", {})
    idx_bs   = cache.get("_idx_bs",   {})
    idx_qbs  = cache.get("_idx_qbs",  {})
    idx_cf   = cache.get("_idx_cf",   {})
    idx_qcf  = cache.get("_idx_qcf",  {})

    def rv(df, lbl, col=0, idx=None):
        return _row_val_fast(df, lbl, col, idx)

    def ttm(df, lbl, idx=None):
        return _ttm_sum_fast(df, lbl, idx_map=idx)

    # Income statement (TTM from quarterly, annual fallback)
    revenue      = ttm(aq_fin, "Total Revenue",     idx_qfin) or rv(a_fin, "Total Revenue",     0, idx_fin)
    ni           = ttm(aq_fin, "Net Income",         idx_qfin) or rv(a_fin, "Net Income",         0, idx_fin)
    ebit         = ttm(aq_fin, "EBIT",               idx_qfin) or rv(a_fin, "EBIT",               0, idx_fin)
    ebitda       = ttm(aq_fin, "EBITDA",             idx_qfin) or rv(a_fin, "EBITDA",             0, idx_fin)
    gross_profit = ttm(aq_fin, "Gross Profit",       idx_qfin) or rv(a_fin, "Gross Profit",       0, idx_fin)
    op_income    = ttm(aq_fin, "Operating Income",   idx_qfin) or rv(a_fin, "Operating Income",   0, idx_fin)
    interest_exp = ttm(aq_fin, "Interest Expense",   idx_qfin) or rv(a_fin, "Interest Expense",   0, idx_fin)
    dep_amort    = ttm(aq_fin, "Depreciation",       idx_qfin) or rv(a_fin, "Depreciation",       0, idx_fin)

    ni_1y      = rv(a_fin, "Net Income",    1, idx_fin)
    revenue_1y = rv(a_fin, "Total Revenue", 1, idx_fin)
    revenue_2y = rv(a_fin, "Total Revenue", 2, idx_fin)
    revenue_3y = rv(a_fin, "Total Revenue", 3, idx_fin)

    # Balance sheet
    total_assets    = rv(aq_bs, "Total Assets",              0, idx_qbs) or rv(a_bs, "Total Assets",    0, idx_bs)
    total_assets_1y = rv(a_bs,  "Total Assets",              1, idx_bs)
    total_debt      = (rv(aq_bs, "Total Debt",               0, idx_qbs)
                       or rv(aq_bs, "Long Term Debt",        0, idx_qbs)
                       or rv(a_bs,  "Total Debt",            0, idx_bs))
    cash_equiv      = (rv(aq_bs, "Cash And Cash Equivalents", 0, idx_qbs)
                       or rv(aq_bs, "Cash",                  0, idx_qbs)
                       or rv(a_bs,  "Cash",                  0, idx_bs))
    cur_assets      = rv(aq_bs, "Current Assets",            0, idx_qbs) or rv(a_bs, "Current Assets",  0, idx_bs)
    cur_liab        = rv(aq_bs, "Current Liabilities",       0, idx_qbs) or rv(a_bs, "Current Liabilities", 0, idx_bs)
    equity          = (rv(aq_bs, "Stockholders Equity",      0, idx_qbs)
                       or rv(aq_bs, "Total Equity",          0, idx_qbs)
                       or rv(a_bs,  "Stockholders Equity",   0, idx_bs))
    shares          = (rv(aq_bs, "Ordinary Shares",          0, idx_qbs)
                       or rv(aq_bs, "Share Issued",          0, idx_qbs)
                       or rv(a_bs,  "Ordinary Shares",       0, idx_bs))
    shares_1y       = rv(a_bs, "Ordinary Shares", 1, idx_bs) or rv(a_bs, "Share Issued", 1, idx_bs)

    # Cash flow (TTM)
    fcf      = ttm(aq_cf, "Free Cash Flow",      idx_qcf) or rv(a_cf, "Free Cash Flow",      0, idx_cf)
    fcf_1y   = rv(a_cf,  "Free Cash Flow",   1,  idx_cf)
    op_cf    = (ttm(aq_cf, "Operating Cash Flow",        idx_qcf)
                or ttm(aq_cf, "Cash Flow From Continuing", idx_qcf)
                or rv(a_cf,  "Operating Cash Flow",    0, idx_cf))
    capex    = ttm(aq_cf, "Capital Expenditure", idx_qcf) or rv(a_cf, "Capital Expenditure", 0, idx_cf)
    div_paid = ttm(aq_cf, "Dividend",            idx_qcf) or rv(a_cf, "Dividend",            0, idx_cf)

    # Derived ratios
    eps    = (ni    / shares)   if ni    and shares    and shares    > 0 else None
    eps_1y = (ni_1y / shares_1y) if ni_1y and shares_1y and shares_1y > 0 else None
    ni_2y     = rv(a_fin, "Net Income",    2, idx_fin)
    shares_2y = rv(a_bs,  "Ordinary Shares", 2, idx_bs)
    eps_2y = (ni_2y / shares_2y) if ni_2y and shares_2y and shares_2y > 0 else None

    pe   = (current_price / eps)   if eps   and eps   > 0 else None
    bvps = (equity / shares)       if equity and shares and shares > 0 else None
    pb   = (current_price / bvps)  if bvps  and bvps  > 0 else None

    roe  = (ni / equity * 100) if ni and equity and equity != 0 else None
    eq_1y = rv(a_bs, "Stockholders Equity", 1, idx_bs) or rv(a_bs, "Total Equity", 1, idx_bs)
    roe_1y = (ni_1y / eq_1y * 100) if ni_1y and eq_1y and eq_1y != 0 else None

    gm = (gross_profit / revenue * 100) if gross_profit and revenue and revenue > 0 else None
    nm = (ni / revenue * 100)           if ni and revenue and revenue > 0 else None
    cr = (cur_assets / cur_liab)        if cur_assets and cur_liab and cur_liab > 0 else None
    de = (total_debt / equity)          if total_debt and equity and equity > 0 else None

    gm_vals = []
    for i in range(4):
        r = rv(a_fin, "Total Revenue", i, idx_fin)
        g = rv(a_fin, "Gross Profit",  i, idx_fin)
        if r and g and r > 0:
            gm_vals.append(g / r * 100)
    gm_1y = gm_vals[1] if len(gm_vals) > 1 else None
    gm_2y = gm_vals[2] if len(gm_vals) > 2 else None
    gm_3y = gm_vals[3] if len(gm_vals) > 3 else None

    sector = info.get("sector", "Unknown")
    sector_etf_sym = SECTOR_ETF.get(sector, "SPY")

    # ── Sector RS (point-in-time) ──────────────────────────────────────────
    sector_ret_60 = None
    if etf_prices and sector_etf_sym in etf_prices:
        try:
            etf_hist = etf_prices[sector_etf_sym]
            tz_e = etf_hist.index.tz
            cutoff_e = pd.Timestamp(as_of_date).tz_localize(tz_e) if tz_e else pd.Timestamp(as_of_date)
            ec = etf_hist["Close"][etf_hist.index <= cutoff_e]
            if len(ec) >= 60:
                sector_ret_60 = float((ec.iloc[-1] - ec.iloc[-60]) / ec.iloc[-60] * 100)
        except Exception:
            pass

    return {
        "ticker": ticker, "valid": True, "price": current_price,
        "as_of_date": date_str,
        "sector": sector, "industry": info.get("industry", "Unknown"),
        "sector_etf": sector_etf_sym,
        "eps": eps, "eps_1y": eps_1y, "eps_2y": eps_2y,
        "bvps": bvps, "pe": pe, "pb": pb,
        "roe": roe, "roe_1y": roe_1y, "roe_2y": None, "roe_3y": None,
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
        # dps/beta from info.* are live-only — approximate dps from div_paid/shares, null beta.
        "dps": (abs(_safe(div_paid) or 0) / shares) if (div_paid and shares and shares > 0) else None,
        "dividend_yield": None,
        "sma200": sma200, "sma50": sma50, "atr_20": atr_20,
        "hi52": hi52, "lo52": lo52, "beta": None,
        "price_1y": price_1y, "price_60d_ago": price_60d_ago, "price_20d_ago": price_20d_ago,
        "stock_ret_60": stock_ret_60, "sector_ret_60": sector_ret_60,
        "volume_surge": False,
        # Signal to composite/modules: skip live API calls (not point-in-time safe)
        "backtest": True,
    }


def fetch_one(t):
    return t, _prefetch(t)


def _forward_return(hist_full, entry_date, hold_months=12):
    """Get 12-month forward return from cached price history."""
    try:
        tz = hist_full.index.tz
        entry_ts = pd.Timestamp(entry_date).tz_localize(tz) if tz else pd.Timestamp(entry_date)
        exit_date = entry_date + timedelta(days=hold_months * 30)
        exit_ts = pd.Timestamp(exit_date).tz_localize(tz) if tz else pd.Timestamp(exit_date)

        # Handle both DataFrame and Series inputs
        close = hist_full["Close"] if isinstance(hist_full, pd.DataFrame) and "Close" in hist_full.columns else hist_full

        # Entry: first bar >= entry_date
        entry_bars = close[close.index >= entry_ts]
        if entry_bars.empty:
            return None
        entry_price = float(entry_bars.iloc[0])

        # Exit: last bar <= exit_date (or last available)
        exit_bars = close[close.index <= exit_ts]
        if exit_bars.empty:
            return None
        exit_price = float(exit_bars.iloc[-1])

        if entry_price <= 0:
            return None
        return round((exit_price - entry_price) / entry_price * 100, 2)
    except Exception:
        return None


def _diversify(scored, max_per_sector=3, top_n=10):
    """Return top_n picks with sector cap."""
    sector_count = {}
    selected = []
    for s in scored:
        if len(selected) >= top_n:
            break
        sec = s.get("sector", "Unknown")
        if sector_count.get(sec, 0) < max_per_sector:
            selected.append(s)
            sector_count[sec] = sector_count.get(sec, 0) + 1
    return selected


def _get_regime_for_date(date_str):
    return DATE_REGIMES.get(date_str) or _DATE_REGIMES_FALLBACK.get(date_str, "UPTREND")


def run_holding_period_study(
    sample_size=80,
    top_n=10,
    max_per_sector=3,
    max_workers=8,
    min_score=20,
    investor_types=None,
    tickers=None,
):
    """Compare 12mo vs 24mo vs 36mo returns across investor profiles.

    Shows whether longer holding periods improve performance for value/quality strategies
    vs momentum strategies.

    Args:
        tickers: Optional explicit list of tickers (overrides sample_size / universe sampling).
                 Pass get_tech_universe() to run tech-only study.
    """
    from lvs.composite import score_stock as _score_stock
    from lvs.investor_profiles import INVESTOR_PROFILES

    if investor_types is None:
        investor_types = ["GRAHAM", "BUFFETT", "MINERVINI", None]  # None = regime-adaptive

    if tickers is not None:
        sample = list(tickers)
    else:
        universe = get_universe()
        step = max(1, len(universe) // sample_size)
        sample = universe[::step][:sample_size]

    print(f"\n{'='*90}")
    print(f"  HOLDING PERIOD STUDY — 12mo vs 24mo vs 36mo")
    print(f"  {len(sample)} stocks | Investor profiles: {[p or 'REGIME' for p in investor_types]}")
    print(f"{'='*90}\n")

    # Pre-fetch — disk cache → bulk download → per-ticker API
    print("Pre-fetching data...")
    caches = _load_disk_cache(sample)
    if caches is None:
        price_data = _bulk_download_prices(sample, extra=["^GSPC"] + ALL_SECTOR_ETFS)

        def _fetch_with_prices(t):
            return t, _prefetch(t, price_data=price_data)

        caches = {}
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            futs = {ex.submit(_fetch_with_prices, t): t for t in sample}
            for fut in as_completed(futs):
                try:
                    t, cache = fut.result()
                    if cache:
                        caches[t] = cache
                except Exception:
                    pass
        _save_disk_cache(sample, caches)
        etf_prices = {etf: price_data[etf] for etf in ALL_SECTOR_ETFS if etf in price_data}
    else:
        etf_prices = {}   # Sector ETFs not needed for profile study
        price_data = {}
    print(f"  {len(caches)} tickers ready | {len(etf_prices)} sector ETFs\n")

    # Pre-compute price metrics once, reused across all dates × investor types
    print("  Pre-computing price metrics...")
    price_metrics = _precompute_price_metrics(caches, TEST_DATES)
    print(f"  Price metrics ready: {len(price_metrics)} entries\n")

    spx_hist = _fetch_spx_hist()

    # Build dynamic regime map
    global DATE_REGIMES
    DATE_REGIMES = _build_regime_map(spx_hist)

    # Use only dates where 24mo forward data is available
    # Today = Apr 2026 → need entry before Apr 2024 for 24mo
    # For 36mo: need entry before Apr 2023
    hold_periods = [12, 24, 36]

    # Results: {investor_type: {hold_months: [cohort_results]}}
    all_results = {p: {h: [] for h in hold_periods} for p in investor_types}

    from lvs.composite import REGIME_WEIGHTS as RW
    from lvs.investor_profiles import get_profile_weights

    def _score_one_date(test_date):
        """Score all investor types for a single test date. Returns list of cohort dicts."""
        date_str  = test_date.strftime("%Y-%m-%d")
        regime    = _get_regime_for_date(date_str)
        regime_w  = RW.get(regime, RW["UPTREND"])
        date_cohorts = []  # list of (investor_type, hold_months, cohort_dict)

        threshold = REGIME_MIN_SCORE.get(regime, min_score)

        # Reconstruct all tickers once for this date (shared across investor types)
        reconstructed = {}
        for ticker, cache in caches.items():
            try:
                d = _reconstruct(cache, test_date, price_metrics=price_metrics,
                                 etf_prices=etf_prices)
                if d.get("valid"):
                    reconstructed[ticker] = d
            except Exception:
                pass

        for investor_type in investor_types:
            if investor_type:
                w = get_profile_weights(investor_type, regime_w, 0.3)
            else:
                w = regime_w

            def _score_one(item, _w=w, _it=investor_type, _threshold=threshold):
                ticker, d = item
                try:
                    result = _score_stock(d, weights=_w)
                    if _it:
                        result["investor_type"] = _it
                    return result if result.get("valid") and result.get("composite", 0) >= _threshold else None
                except Exception:
                    return None

            scored = []
            with ThreadPoolExecutor(max_workers=max_workers) as ex:
                for result in ex.map(_score_one, reconstructed.items()):
                    if result is not None:
                        scored.append(result)

            if len(scored) < 5:
                continue

            scored.sort(key=lambda x: x.get("composite", 0), reverse=True)
            portfolio = _diversify(scored, max_per_sector, top_n)

            for hold_months in hold_periods:
                spx_fwd = _forward_return(spx_hist, test_date, hold_months)
                if spx_fwd is None:
                    continue

                picks = []
                for s in portfolio:
                    cache = caches.get(s["ticker"])
                    fwd = _forward_return(cache["hist"], test_date, hold_months) if cache else None
                    picks.append({
                        "ticker":      s["ticker"],
                        "composite":   s["composite"],
                        "size_weight": s.get("size_weight", 1.0),
                        "return":      fwd,
                    })

                valid_picks = [p for p in picks if p["return"] is not None]
                if not valid_picks:
                    continue

                eq_ret   = sum(p["return"] for p in valid_picks) / len(valid_picks)
                tw       = sum(p["size_weight"] for p in valid_picks)
                conv_ret = sum(p["return"] * p["size_weight"] for p in valid_picks) / tw if tw > 0 else eq_ret

                date_cohorts.append((investor_type, hold_months, {
                    "date":        date_str,
                    "regime":      regime,
                    "eq_return":   eq_ret,
                    "conv_return": conv_ret,
                    "spx_return":  spx_fwd,
                    "alpha":       conv_ret - spx_fwd,
                    "n":           len(valid_picks),
                    "picks":       picks,
                }))
        return date_cohorts

    # Run all test dates in parallel (each date is independent after pre-fetch)
    print(f"Scoring {len(TEST_DATES)} dates in parallel (max_workers={max_workers})...")
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(_score_one_date, td): td for td in TEST_DATES}
        for fut in as_completed(futs):
            try:
                for investor_type, hold_months, cohort in fut.result():
                    all_results[investor_type][hold_months].append(cohort)
            except Exception as e:
                td = futs[fut]
                print(f"  Warning: date {td.strftime('%Y-%m-%d')} failed — {e}")

    # ── Print summary ────────────────────────────────────────────────────────
    print(f"\n{'='*90}")
    print(f"  RESULTS: Average alpha over SPX by investor type and holding period")
    print(f"{'='*90}\n")

    from lvs.investor_profiles import INVESTOR_PROFILES as IP

    print(f"  {'Profile':<12}", end="")
    for h in hold_periods:
        print(f"  {'12mo' if h==12 else '24mo' if h==24 else '36mo':>18}", end="")
    print()
    print(f"  {'':12}  {'avg alpha | win rate':>18}  {'avg alpha | win rate':>18}  {'avg alpha | win rate':>18}")
    print(f"  {'-'*75}")

    for investor_type in investor_types:
        label = investor_type or "REGIME"
        print(f"  {label:<12}", end="")
        for h in hold_periods:
            cohorts = all_results[investor_type][h]
            if not cohorts:
                print(f"  {'no data':>18}", end="")
                continue
            avg_alpha = sum(c["alpha"] for c in cohorts) / len(cohorts)
            beats = sum(1 for c in cohorts if c["alpha"] > 0)
            print(f"  {avg_alpha:>+7.1f}% | {beats}/{len(cohorts)} wins", end="")
        print()

    # ── Detail by holding period for each profile ─────────────────────────
    print(f"\n{'='*90}")
    print(f"  PER-COHORT DETAIL")
    print(f"{'='*90}")

    for investor_type in investor_types:
        label = investor_type or "REGIME-ADAPTIVE"
        name = IP.get(investor_type, {}).get("name", "Regime-Adaptive") if investor_type else "Regime-Adaptive"
        print(f"\n  {label} ({name})")
        print(f"  {'Date':<12} {'Regime':<10}", end="")
        for h in hold_periods:
            print(f"  {str(h)+'mo alpha':>12}", end="")
        print()
        print(f"  {'-'*65}")

        # Collect all unique dates that appear in any hold period
        all_dates = sorted(set(c["date"] for h in hold_periods for c in all_results[investor_type][h]))
        for date_str in all_dates:
            regime = _get_regime_for_date(date_str)
            print(f"  {date_str:<12} {regime:<10}", end="")
            for h in hold_periods:
                match = [c for c in all_results[investor_type][h] if c["date"] == date_str]
                if match:
                    c = match[0]
                    trend = "↑" if c["alpha"] > 0 else "↓"
                    print(f"  {c['alpha']:>+10.1f}% {trend}", end="")
                else:
                    print(f"  {'no data':>12}", end="")
            print()

            # Print picks (from 12mo cohort — same portfolio across hold periods)
            ref = next((c for c in all_results[investor_type][12] if c["date"] == date_str), None)
            if ref and ref.get("picks"):
                tickers = [p["ticker"] for p in ref["picks"]]
                returns = [p["return"] for p in ref["picks"]]
                ret_strs = [f"{r:+.0f}%" if r is not None else "N/A" for r in returns]
                pairs = [f"{t}({r})" for t, r in zip(tickers, ret_strs)]
                print(f"    → {' | '.join(pairs)}")

    print(f"\n  Key insight: Value strategies (Graham, Templeton) need 24-36mo to mature.")
    print(f"  Momentum (Minervini) peaks at 12mo and may decay beyond that.")
    print()

    return all_results


def run_full_study(
    sample_size=400,
    top_n=10,
    max_per_sector=3,
    hold_months=12,
    max_workers=8,
    min_score=20,
):
    """Run the full multi-date accuracy study.

    Phase 1: Pre-fetch all data per ticker (1× API call per ticker)
    Phase 2: For each test date, score all tickers using cached data
    Phase 3: Pick top N, measure 12-month forward returns
    Phase 4: Report accuracy
    """
    universe = get_universe()
    step = max(1, len(universe) // sample_size)
    sample = universe[::step][:sample_size]

    print(f"\n{'='*90}")
    print(f"  LVS v5 — FULL MULTI-DATE ACCURACY STUDY")
    print(f"  {len(TEST_DATES)} quarterly entry points | {len(sample)} stocks | 12-month hold")
    print(f"  Point-in-time fundamentals | 45-day filing lag | Scored by composite")
    print(f"{'='*90}\n")

    # ── Phase 1: Pre-fetch all tickers (disk cache → bulk download → per-ticker API) ──
    print(f"Phase 1: Pre-fetching data for {len(sample)} stocks...")
    caches = _load_disk_cache(sample)

    if caches is None:
        # Bulk-download all price histories + sector ETFs in a single HTTP call
        price_data = _bulk_download_prices(sample, extra=["^GSPC"] + ALL_SECTOR_ETFS)

        def _fetch_with_prices(t):
            return t, _prefetch(t, price_data=price_data)

        caches = {}
        done = 0
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            futs = {ex.submit(_fetch_with_prices, t): t for t in sample}
            for fut in as_completed(futs):
                done += 1
                try:
                    t, cache = fut.result()
                    if cache:
                        caches[t] = cache
                except Exception:
                    pass
                if done % 20 == 0:
                    print(f"  {done}/{len(sample)} fetched, {len(caches)} valid...")

        _save_disk_cache(sample, caches)
        etf_prices = {etf: price_data[etf] for etf in ALL_SECTOR_ETFS if etf in price_data}
    else:
        # Cache hit — re-download ETFs only (lightweight: 11 symbols)
        etf_raw = _bulk_download_prices(ALL_SECTOR_ETFS, extra=["^GSPC"])
        etf_prices = {etf: etf_raw[etf] for etf in ALL_SECTOR_ETFS if etf in etf_raw}
        price_data = etf_raw  # for SPX below

    print(f"  Pre-fetched {len(caches)} tickers | {len(etf_prices)} sector ETFs\n")

    # Pre-compute price metrics for all (ticker, date) combos in one pass
    print("  Pre-computing price metrics for all ticker×date combos...")
    price_metrics = _precompute_price_metrics(caches, TEST_DATES)
    print(f"  Price metrics ready: {len(price_metrics)} entries\n")

    # SPX history — used for benchmarking AND regime detection
    _spx = price_data.get("^GSPC")
    spx_hist = _fetch_spx_hist()

    # Build dynamic regime map from SPX price data
    global DATE_REGIMES
    DATE_REGIMES = _build_regime_map(spx_hist)
    print("  Regime map (dynamic):")
    for ds, rg in sorted(DATE_REGIMES.items()):
        fallback = _DATE_REGIMES_FALLBACK.get(ds, "?")
        marker = "" if rg == fallback else f"  ← was {fallback}"
        print(f"    {ds}  {rg}{marker}")
    print()

    # ── Phase 2 + 3: Score at each test date ────────────────────────────────
    print(f"\nPhase 2: Scoring at {len(TEST_DATES)} dates and measuring forward returns...\n")

    cohorts = []
    all_scored_picks = []  # For global rank correlation

    for test_date in TEST_DATES:
        date_str = test_date.strftime("%Y-%m-%d")
        regime = _get_regime_for_date(date_str)
        weights = REGIME_WEIGHTS.get(regime, REGIME_WEIGHTS["UPTREND"])
        threshold = REGIME_MIN_SCORE.get(regime, min_score)

        # SPX return for this period
        spx_fwd = _forward_return(spx_hist, test_date, hold_months)
        if spx_fwd is None:
            print(f"  {date_str} — no SPX forward data, skipping")
            continue

        print(f"  {date_str} [{regime}] SPX +12mo: {spx_fwd:+.1f}%  (min_score={threshold})")

        # Score all tickers at this date — parallelized inner loop
        def _score_ticker(ticker_cache_pair, _test_date=test_date, _weights=weights,
                          _pm=price_metrics, _ep=etf_prices, _threshold=threshold):
            ticker, cache = ticker_cache_pair
            try:
                d = _reconstruct(cache, _test_date, price_metrics=_pm, etf_prices=_ep)
                if not d.get("valid"):
                    return None
                result = score_stock(d, weights=_weights)
                return result if result.get("valid") and result.get("composite", 0) >= _threshold else None
            except Exception:
                return None

        scored = []
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            for result in ex.map(_score_ticker, caches.items()):
                if result is not None:
                    scored.append(result)

        if len(scored) < 5:
            print(f"    Only {len(scored)} valid scores — skipping")
            continue

        # Sort by composite score (NOT by future return — this is the honest test)
        scored.sort(key=lambda x: x.get("composite", 0), reverse=True)

        # FULL universe: compute forward returns for ALL scored stocks
        # (for rank correlation — did higher scores predict higher returns?)
        # Use ALL scored (not just top 50) so weight optimization sees the full score range
        full_returns = []
        for s in scored:
            cache = caches.get(s["ticker"])
            if cache:
                fwd = _forward_return(cache["hist"], test_date, hold_months)
                if fwd is not None:
                    full_returns.append({
                        "ticker": s["ticker"],
                        "composite": s["composite"],
                        "return": fwd,
                    })
                    all_scored_picks.append({
                        "date": date_str,
                        "ticker": s["ticker"],
                        "composite": s["composite"],
                        # All module scores — needed for weight optimization
                        "relative": s.get("relative", 0),
                        "intrinsic": s.get("intrinsic", 0),
                        "piotroski": s.get("piotroski", 0),
                        "momentum": s.get("momentum", 0),
                        "quality": s.get("quality", 0),
                        "moat": s.get("moat", 0),
                        "growth": s.get("growth", 0),
                        "analyst": s.get("analyst", 0),
                        "return": fwd,
                        "regime": regime,
                    })

        # Rank correlation for this date
        if len(full_returns) >= 10:
            sc = [r["composite"] for r in full_returns]
            rt = [r["return"] for r in full_returns]
            rho, pval = stats.spearmanr(sc, rt)
        else:
            rho, pval = None, None

        # Top portfolio picks (with sector diversification)
        portfolio = _diversify(scored, max_per_sector, top_n)

        # Get forward returns for picks
        picks = []
        for s in portfolio:
            cache = caches.get(s["ticker"])
            fwd = _forward_return(cache["hist"], test_date, hold_months) if cache else None
            picks.append({
                "ticker": s["ticker"],
                "composite": s["composite"],
                "signal": s.get("signal", "?"),
                "sector": s.get("sector", "?"),
                "momentum": s.get("momentum", 0),
                "intrinsic": s.get("intrinsic", 0),
                "moat": s.get("moat_label", "?"),
                "size_weight": s.get("size_weight", 1.0),
                "return": fwd,
            })

        # Portfolio returns
        valid_picks = [p for p in picks if p["return"] is not None]
        if not valid_picks:
            continue

        eq_ret = sum(p["return"] for p in valid_picks) / len(valid_picks)
        tw = sum(p["size_weight"] for p in valid_picks)
        conv_ret = sum(p["return"] * p["size_weight"] for p in valid_picks) / tw if tw > 0 else eq_ret
        eq_wins = sum(1 for p in valid_picks if p["return"] > 0)
        spx_beats = sum(1 for p in valid_picks if p["return"] > spx_fwd)

        cohort = {
            "date": date_str,
            "regime": regime,
            "n_scored": len(scored),
            "n_full_ret": len(full_returns),
            "eq_return": round(eq_ret, 2),
            "conv_return": round(conv_ret, 2),
            "spx_return": round(spx_fwd, 2),
            "eq_alpha": round(eq_ret - spx_fwd, 2),
            "conv_alpha": round(conv_ret - spx_fwd, 2),
            "eq_win_rate": round(eq_wins / len(valid_picks) * 100),
            "beat_spx_rate": round(spx_beats / len(valid_picks) * 100),
            "spearman": round(rho, 3) if rho is not None else None,
            "spearman_p": round(pval, 3) if pval is not None else None,
            "picks": picks,
        }
        cohorts.append(cohort)

        beat = "BEAT" if cohort["conv_alpha"] > 0 else "miss"
        rho_str = f"ρ={rho:+.3f}" if rho is not None else "ρ=N/A"
        print(f"    Portfolio: EqWt {eq_ret:+.1f}% | ConvWt {conv_ret:+.1f}% | "
              f"Alpha {cohort['conv_alpha']:+.1f}% [{beat}] | {rho_str}")
        pick_strs = [f"{p['ticker']}({p['return']:+.0f}%)" if p["return"] is not None else p["ticker"] for p in picks[:6]]
        print(f"    Picks: {', '.join(pick_strs)}")

    # ── Phase 4: Report ─────────────────────────────────────────────────────
    _print_summary(cohorts, all_scored_picks)

    # ── Phase 5: Walk-forward weight optimization ────────────────────────────
    if len(all_scored_picks) >= 40:
        optimal_weights = run_weight_optimization(all_scored_picks, n_train=8)
    else:
        optimal_weights = {}

    # ── Phase 6: Comprehensive factor analysis ───────────────────────────────
    try:
        from backtest.analysis import run_analysis
        run_analysis(all_scored_picks, cohorts,
                     output_dir=str(Path(__file__).parent.parent / "output" / "reports"))
    except Exception as e:
        print(f"  Factor analysis skipped — {e}")

    return {"cohorts": cohorts, "all_picks": all_scored_picks, "optimal_weights": optimal_weights}


def run_weight_optimization(all_picks: list, n_train: int = 8) -> dict:
    """Walk-forward weight optimization using SLSQP + OLS factor analysis.

    Splits all_picks into train (first n_train periods) and test (remaining).
    1. OLS regression: return ~ modules → t-stats show which modules matter
    2. SLSQP: maximize Spearman IC on train, test OOS

    Modules: relative, intrinsic, piotroski, momentum, quality, moat, growth, analyst
    Returns: {regime: optimal_weights_dict}
    """
    import statsmodels.api as sm
    from scipy.optimize import minimize

    MODULES = ["relative", "intrinsic", "piotroski", "momentum", "quality", "moat", "growth", "analyst"]
    n_modules = len(MODULES)

    # Split by date
    all_dates = sorted(set(p["date"] for p in all_picks))
    train_dates = set(all_dates[:n_train])
    test_dates  = set(all_dates[n_train:])

    print(f"\n{'='*90}")
    print(f"  WALK-FORWARD WEIGHT OPTIMIZATION  (train={len(train_dates)} periods, test={len(test_dates)})")
    print(f"  Train: {sorted(train_dates)}")
    print(f"  Test:  {sorted(test_dates)}")
    print(f"{'='*90}\n")

    def _spearman_neg(weights, picks):
        if not picks:
            return 0.0
        scores = [sum(w * p.get(m, 0) for w, m in zip(weights, MODULES)) for p in picks]
        rets   = [p["return"] for p in picks]
        if len(set(scores)) < 2 or len(set(rets)) < 2:
            return 0.0
        rho, _ = stats.spearmanr(scores, rets)
        return -rho if not np.isnan(rho) else 0.0

    constraints = {"type": "eq", "fun": lambda w: w.sum() - 1.0}
    bounds = [(0.05, 0.60)] * n_modules

    regimes = sorted(set(p["regime"] for p in all_picks))
    optimal_weights = {}

    # ── OLS factor analysis — which modules predict returns? ─────────────────
    print(f"  OLS FACTOR ANALYSIS (full dataset, n={len(all_picks)})")
    print(f"  {'Module':<12} {'Beta':>8} {'t-stat':>8} {'p-val':>8}  Signal")
    print(f"  {'-'*52}")

    X = np.array([[p.get(m, 0) for m in MODULES] for p in all_picks])
    y = np.array([p["return"] for p in all_picks])
    X_ols = sm.add_constant(X)
    ols = sm.OLS(y, X_ols).fit()

    for i, m in enumerate(MODULES):
        beta  = ols.params[i + 1]
        tstat = ols.tvalues[i + 1]
        pval  = ols.pvalues[i + 1]
        sig   = "***" if pval < 0.01 else ("**" if pval < 0.05 else ("*" if pval < 0.1 else ""))
        arrow = "↑" if beta > 0 else "↓"
        print(f"  {m:<12} {beta:>+8.3f} {tstat:>+8.3f} {pval:>8.4f}  {arrow}{sig}")
    print(f"  R² = {ols.rsquared:.4f}  (adj R² = {ols.rsquared_adj:.4f})")

    # ── Per-regime OLS ────────────────────────────────────────────────────────
    print(f"\n  PER-REGIME OLS BETAS (train set only)")
    hdr = f"  {'Module':<12}" + "".join(f"  {r:>10}" for r in regimes)
    print(hdr)
    print(f"  {'-'*12}" + "".join(f"  {'----------':>10}" for _ in regimes))

    regime_betas = {}
    for regime in regimes:
        rpicks = [p for p in all_picks if p["regime"] == regime and p["date"] in train_dates]
        if len(rpicks) < 20:
            regime_betas[regime] = [0.0] * n_modules
            continue
        Xr = sm.add_constant(np.array([[p.get(m, 0) for m in MODULES] for p in rpicks]))
        yr = np.array([p["return"] for p in rpicks])
        try:
            r_ols = sm.OLS(yr, Xr).fit()
            regime_betas[regime] = list(r_ols.params[1:])
        except Exception:
            regime_betas[regime] = [0.0] * n_modules

    for i, m in enumerate(MODULES):
        row = f"  {m:<12}"
        for regime in regimes:
            b = regime_betas[regime][i]
            row += f"  {b:>+10.3f}"
        print(row)

    # ── SLSQP optimization ────────────────────────────────────────────────────
    print(f"\n  SLSQP WEIGHT OPTIMIZATION (maximize train Spearman IC)\n")

    for regime in regimes + ["ALL"]:
        if regime == "ALL":
            train_picks = [p for p in all_picks if p["date"] in train_dates]
            test_picks  = [p for p in all_picks if p["date"] in test_dates]
            # Initialize from global OLS betas (positive signal → higher weight)
            betas = ols.params[1:]
        else:
            train_picks = [p for p in all_picks if p["date"] in train_dates and p["regime"] == regime]
            test_picks  = [p for p in all_picks if p["date"] in test_dates  and p["regime"] == regime]
            betas = np.array(regime_betas.get(regime, np.ones(n_modules)))

        if len(train_picks) < 20:
            print(f"  {regime:<10} — insufficient train data ({len(train_picks)} picks), skipping")
            continue

        # Smart init: weight proportional to max(0, beta) + small floor
        init_w = np.maximum(betas, 0.01)
        init_w = init_w / init_w.sum()
        init_w = np.clip(init_w, 0.05, 0.60)
        init_w /= init_w.sum()

        # Equal-weight baseline IC
        x0_eq = np.ones(n_modules) / n_modules
        baseline_ic = -_spearman_neg(x0_eq, train_picks)

        # Optimize from both equal-weight and OLS-informed starts, take best
        best_result = None
        for x0 in [init_w, x0_eq]:
            r = minimize(_spearman_neg, x0, args=(train_picks,),
                         method="SLSQP", bounds=bounds, constraints=constraints,
                         options={"ftol": 1e-10, "maxiter": 1000})
            if best_result is None or r.fun < best_result.fun:
                best_result = r

        opt_w = best_result.x
        train_ic = -best_result.fun

        oos_ic      = -_spearman_neg(opt_w,  test_picks) if len(test_picks) >= 10 else None
        oos_baseline = -_spearman_neg(x0_eq, test_picks) if len(test_picks) >= 10 else None

        w_dict = {m: round(float(w), 4) for m, w in zip(MODULES, opt_w)}
        optimal_weights[regime] = w_dict

        delta_train = train_ic - baseline_ic
        print(f"  {regime:<10}  train IC: {baseline_ic:+.3f} → {train_ic:+.3f} (Δ={delta_train:+.3f})", end="")
        if oos_ic is not None:
            delta_oos = oos_ic - oos_baseline
            ok = "✓" if delta_oos >= 0 else "✗"
            print(f"  |  OOS: {oos_ic:+.3f} (vs {oos_baseline:+.3f}, Δ={delta_oos:+.3f}) {ok}")
        else:
            print(f"  |  OOS: n/a")

        ranked = sorted(w_dict.items(), key=lambda x: x[1], reverse=True)
        top3 = ", ".join(f"{m}={v:.2f}" for m, v in ranked[:3])
        bot2 = ", ".join(f"{m}={v:.2f}" for m, v in ranked[-2:])
        print(f"             weights → top: {top3}  |  low: {bot2}")

    # Full weight table
    print(f"\n  {'Module':<12}", end="")
    for regime in optimal_weights:
        print(f"  {regime:>10}", end="")
    print()
    print(f"  {'-'*12}", end="")
    for _ in optimal_weights:
        print(f"  {'----------':>10}", end="")
    print()
    for m in MODULES:
        print(f"  {m:<12}", end="")
        for regime, w_dict in optimal_weights.items():
            print(f"  {w_dict.get(m, 0):>10.3f}", end="")
        print()

    print(f"\n  Note: OLS betas show WHICH modules matter; SLSQP shows optimal portfolio weights.")
    print(f"  Only deploy weights where OOS Δ > 0 AND train IC improvement > 0.02.\n")

    return optimal_weights


def _print_summary(cohorts, all_picks):
    if not cohorts:
        print("No results.")
        return

    print(f"\n{'='*110}")
    print(f"  FULL ACCURACY STUDY — SUMMARY REPORT")
    print(f"  {len(cohorts)} periods tested | 12-month forward returns")
    print(f"{'='*110}\n")

    # Per-cohort table
    header = f"{'Date':<12} {'Regime':<10} {'Scored':>6} {'EqWt':>7} {'ConvWt':>7} {'SPX':>7} {'Alpha':>7} {'Beat':>5} {'WinRate':>8} {'Rho':>7} {'p':>6}"
    print(header)
    print("-" * 110)

    beats = 0
    total_eq = 0
    total_conv = 0
    total_spx = 0
    rho_vals = []

    for c in cohorts:
        beat = "YES" if c["conv_alpha"] > 0 else "no"
        if c["conv_alpha"] > 0:
            beats += 1
        total_eq += c["eq_return"]
        total_conv += c["conv_return"]
        total_spx += c["spx_return"]

        rho_str = f"{c['spearman']:+.3f}" if c["spearman"] is not None else "  N/A"
        p_str = f"{c['spearman_p']:.3f}" if c["spearman_p"] is not None else "   -"
        if c["spearman"] is not None:
            rho_vals.append(c["spearman"])

        print(f"{c['date']:<12} {c['regime']:<10} {c['n_scored']:>6} "
              f"{c['eq_return']:>+6.1f}% {c['conv_return']:>+6.1f}% "
              f"{c['spx_return']:>+6.1f}% {c['conv_alpha']:>+6.1f}% "
              f"{beat:>5} {c['eq_win_rate']:>6}% "
              f"{rho_str:>7} {p_str:>6}")

    n = len(cohorts)
    avg_eq = total_eq / n
    avg_conv = total_conv / n
    avg_spx = total_spx / n
    avg_alpha = avg_conv - avg_spx
    avg_rho = sum(rho_vals) / len(rho_vals) if rho_vals else None

    print("-" * 110)
    print(f"{'AVERAGE':<12} {'':<10} {'':<7} "
          f"{avg_eq:>+6.1f}% {avg_conv:>+6.1f}% "
          f"{avg_spx:>+6.1f}% {avg_alpha:>+6.1f}% "
          f"{beats}/{n}")
    if avg_rho is not None:
        print(f"\n  Average Spearman rank correlation: {avg_rho:+.3f}")

    # ── Regime breakdown ──
    print(f"\n{'='*80}")
    print(f"  ALPHA BY REGIME TYPE")
    print(f"{'='*80}\n")

    for regime_type in ["DOWNTURN", "BEAR", "RECOVERY", "UPTREND"]:
        rc = [c for c in cohorts if c["regime"] == regime_type]
        if not rc:
            continue
        r_alpha = sum(c["conv_alpha"] for c in rc) / len(rc)
        r_eq = sum(c["eq_return"] for c in rc) / len(rc)
        r_spx = sum(c["spx_return"] for c in rc) / len(rc)
        r_beats = sum(1 for c in rc if c["conv_alpha"] > 0)
        r_rho_vals = [c["spearman"] for c in rc if c["spearman"] is not None]
        r_rho = sum(r_rho_vals) / len(r_rho_vals) if r_rho_vals else None

        rho_str = f"ρ={r_rho:+.3f}" if r_rho is not None else ""
        print(f"  {regime_type:<10} ({len(rc)} periods): "
              f"avg alpha {r_alpha:>+5.1f}% | EqWt {r_eq:>+5.1f}% | SPX {r_spx:>+5.1f}% | "
              f"beat {r_beats}/{len(rc)} | {rho_str}")

    # ── Rank correlation interpretation ──
    print(f"\n{'='*80}")
    print(f"  DOES COMPOSITE SCORE PREDICT RETURNS?")
    print(f"{'='*80}\n")

    if all_picks:
        all_scores = [p["composite"] for p in all_picks]
        all_rets = [p["return"] for p in all_picks]
        global_rho, global_p = stats.spearmanr(all_scores, all_rets)

        print(f"  Global Spearman ρ = {global_rho:+.3f} (p={global_p:.4f}, n={len(all_picks)})")

        if global_rho > 0.2:
            verdict = "STRONG — composite score is a reliable predictor of 12-month returns"
        elif global_rho > 0.1:
            verdict = "MODERATE — scores have real predictive power, with noise"
        elif global_rho > 0.02:
            verdict = "WEAK — some signal, but limited reliability"
        elif global_rho > -0.02:
            verdict = "NONE — scores have no predictive power in this dataset"
        else:
            verdict = "INVERSE — higher scores predicted LOWER returns (regime issue)"

        print(f"  Verdict: {verdict}")

        # Regime-specific rank correlation
        print(f"\n  Rank correlation by regime:")
        for rt in ["DOWNTURN", "BEAR", "RECOVERY", "UPTREND"]:
            rp = [p for p in all_picks if p["regime"] == rt]
            if len(rp) >= 10:
                rr, rp_val = stats.spearmanr(
                    [p["composite"] for p in rp],
                    [p["return"] for p in rp]
                )
                sig = "***" if rp_val < 0.01 else ("**" if rp_val < 0.05 else ("*" if rp_val < 0.1 else ""))
                print(f"    {rt:<10}  ρ={rr:+.3f}{sig}  (n={len(rp)})")

    # ── Quintile analysis ──
    if len(all_picks) >= 40:
        print(f"\n{'='*80}")
        print(f"  QUINTILE ANALYSIS — Do top scores outperform?")
        print(f"{'='*80}\n")

        sorted_picks = sorted(all_picks, key=lambda x: x["composite"], reverse=True)
        q_size = len(sorted_picks) // 5

        print(f"  {'Quintile':<12} {'Avg Score':>10} {'Avg Return':>12} {'vs SPX':>10} {'Win%':>8} {'n':>5}")
        print(f"  {'-'*55}")

        # Get avg SPX return across all test dates
        spx_avg = avg_spx if cohorts else 0

        for qi in range(5):
            start = qi * q_size
            end = start + q_size if qi < 4 else len(sorted_picks)
            q = sorted_picks[start:end]
            avg_s = sum(p["composite"] for p in q) / len(q)
            avg_r = sum(p["return"] for p in q) / len(q)
            wins = sum(1 for p in q if p["return"] > 0)
            label = f"Q{qi+1}" + (" (top)" if qi == 0 else (" (bot)" if qi == 4 else ""))
            print(f"  {label:<12} {avg_s:>9.1f}% {avg_r:>+11.1f}% {avg_r - spx_avg:>+9.1f}% {wins/len(q)*100:>7.0f}% {len(q):>5}")

        q1 = sorted_picks[:q_size]
        q5 = sorted_picks[-q_size:]
        q1_r = sum(p["return"] for p in q1) / len(q1)
        q5_r = sum(p["return"] for p in q5) / len(q5)
        print(f"\n  Q1 – Q5 spread: {q1_r - q5_r:+.1f}%  ({'positive = screener works' if q1_r > q5_r else 'NEGATIVE = screener hurts'})")

    print(f"\n  Limitations:")
    print(f"  - Uses current sector/info metadata with historical price+financials")
    print(f"  - 45-day filing lag prevents look-ahead in fundamentals")
    print(f"  - Sector RS computed from cached ETF data (not peer-relative)")
    print(f"  - Survivorship bias: only current S&P 500 members tested")
    print()


if __name__ == "__main__":
    import sys
    if "--profiles" in sys.argv:
        from lvs.investor_profiles import INVESTOR_PROFILES
        all_profiles = list(INVESTOR_PROFILES.keys()) + [None]
        run_holding_period_study(
            sample_size=400,
            top_n=10,
            max_per_sector=3,
            max_workers=8,
            investor_types=all_profiles,
        )
    elif "--tech" in sys.argv:
        from lvs.universe import get_tech_universe
        from lvs.investor_profiles import INVESTOR_PROFILES
        all_profiles = list(INVESTOR_PROFILES.keys()) + [None]
        run_holding_period_study(
            tickers=get_tech_universe(),
            top_n=10,
            max_per_sector=99,   # no sector cap — all tech
            max_workers=8,
            investor_types=all_profiles,
        )
    elif "--analyze" in sys.argv:
        # Re-run analysis on a saved pickle result without re-running the backtest
        import pickle
        pkl_path = Path(__file__).parent.parent / "output" / "bt_cache" / "last_result.pkl"
        if pkl_path.exists():
            print(f"Loading saved result from {pkl_path}...")
            with open(pkl_path, "rb") as f:
                saved = pickle.load(f)
            from backtest.analysis import run_analysis
            run_analysis(saved["all_picks"], saved["cohorts"],
                         output_dir=str(Path(__file__).parent.parent / "output" / "reports"))
        else:
            print(f"No saved result found at {pkl_path}. Run full study first.")
    else:
        result = run_full_study(sample_size=400, top_n=10, max_workers=8)
        # Save result for --analyze re-runs
        import pickle
        cache_dir = Path(__file__).parent.parent / "output" / "bt_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        pkl_path = cache_dir / "last_result.pkl"
        try:
            with open(pkl_path, "wb") as f:
                pickle.dump(result, f, protocol=pickle.HIGHEST_PROTOCOL)
            print(f"  Result saved → {pkl_path} (re-analyze with --analyze)")
        except Exception as e:
            print(f"  Warning: could not save result — {e}")
