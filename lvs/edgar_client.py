"""SEC EDGAR XBRL client — authoritative point-in-time fundamentals.

EDGAR exposes every 10-Q/10-K filing's XBRL data for free. Each data point carries
its actual `filed` date, so point-in-time reconstruction is exact (no filing-lag
guessing). Full history goes back to the 1990s for most issuers.

This module is the single chokepoint for SEC HTTP calls. Rate-limited to stay
below EDGAR's 10 req/sec cap, persisted in SQLite so repeat runs are free.

Public surface:
    get_cik(ticker)                 → int CIK, cached
    get_company_facts(ticker)       → full XBRL facts dict, cached
    get_concept_entries(ticker, concept, unit=None) → list of filing entries
    point_in_time_value(entries, as_of_date, period="quarter"|"annual")
                                    → most recent value reported ON OR BEFORE as_of_date

Usage:
    from lvs.edgar_client import get_company_facts, get_concept_entries, point_in_time_value
    facts = get_company_facts("AAPL")
    revs = get_concept_entries("AAPL", "Revenues")
    val, filed, end = point_in_time_value(revs, datetime(2022, 10, 15))
"""

import json
import sqlite3
import time
import urllib.request
import urllib.error
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Optional

# ── Config ────────────────────────────────────────────────────────────────────

CACHE_DIR = Path(__file__).parent.parent / "output" / "edgar_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = CACHE_DIR / "edgar.sqlite"

# EDGAR requires an identifying User-Agent. They ban requests without one.
USER_AGENT = "LVS Research batkhuyagoch@gmail.com"

# EDGAR allows 10 req/sec. We cap at ~8 req/sec to leave headroom.
MIN_INTERVAL_SECONDS = 0.13

# Cache TTLs
CIK_TTL_DAYS = 7            # ticker→CIK map rarely changes
FACTS_TTL_DAYS = 1          # quarterly updates, refresh daily

_rate_lock = Lock()
_last_request_time = 0.0


# ── SQLite schema ─────────────────────────────────────────────────────────────

def _db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cik_map (
            ticker     TEXT PRIMARY KEY,
            cik        INTEGER NOT NULL,
            title      TEXT,
            fetched_at TEXT NOT NULL
        )""")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS company_facts (
            cik        INTEGER PRIMARY KEY,
            payload    TEXT NOT NULL,
            fetched_at TEXT NOT NULL
        )""")
    return conn


# ── HTTP ──────────────────────────────────────────────────────────────────────

def _http_get(url: str) -> bytes:
    """Throttled GET with required User-Agent. Raises on persistent failure."""
    global _last_request_time
    with _rate_lock:
        delta = time.monotonic() - _last_request_time
        if delta < MIN_INTERVAL_SECONDS:
            time.sleep(MIN_INTERVAL_SECONDS - delta)
        _last_request_time = time.monotonic()

    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    import gzip
                    raw = gzip.decompress(raw)
                return raw
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:
                time.sleep(2 ** attempt)
                continue
            raise
        except urllib.error.URLError:
            if attempt < 2:
                time.sleep(1)
                continue
            raise
    raise RuntimeError(f"EDGAR GET failed after retries: {url}")


# ── Ticker → CIK ──────────────────────────────────────────────────────────────

_TICKER_FILE_URL = "https://www.sec.gov/files/company_tickers.json"


def _refresh_cik_map() -> dict:
    """Fetch the full ticker→CIK mapping from SEC and cache every entry."""
    raw = _http_get(_TICKER_FILE_URL)
    data = json.loads(raw)
    now = datetime.utcnow().isoformat()
    conn = _db()
    try:
        with conn:
            for _, row in data.items():
                conn.execute(
                    "INSERT OR REPLACE INTO cik_map(ticker, cik, title, fetched_at) VALUES (?,?,?,?)",
                    (row["ticker"].upper(), int(row["cik_str"]), row.get("title"), now),
                )
        return {row["ticker"].upper(): int(row["cik_str"]) for row in data.values()}
    finally:
        conn.close()


def get_cik(ticker: str) -> Optional[int]:
    """Return integer CIK for a ticker, populating cache on miss."""
    ticker = ticker.upper()
    conn = _db()
    try:
        cur = conn.execute(
            "SELECT cik, fetched_at FROM cik_map WHERE ticker = ?", (ticker,)
        )
        row = cur.fetchone()
        if row:
            cik, fetched_at = row
            age = datetime.utcnow() - datetime.fromisoformat(fetched_at)
            if age < timedelta(days=CIK_TTL_DAYS):
                return int(cik)
    finally:
        conn.close()

    # Cache miss or stale — rebuild the whole map (one HTTP call for all 10k tickers)
    mapping = _refresh_cik_map()
    return mapping.get(ticker)


# ── Company facts ─────────────────────────────────────────────────────────────

def get_company_facts(ticker: str) -> Optional[dict]:
    """Return the full XBRL facts payload for a ticker, or None if unavailable."""
    cik = get_cik(ticker)
    if cik is None:
        return None

    conn = _db()
    try:
        cur = conn.execute(
            "SELECT payload, fetched_at FROM company_facts WHERE cik = ?", (cik,)
        )
        row = cur.fetchone()
        if row:
            payload, fetched_at = row
            age = datetime.utcnow() - datetime.fromisoformat(fetched_at)
            if age < timedelta(days=FACTS_TTL_DAYS):
                return json.loads(payload)
    finally:
        conn.close()

    # Cache miss — fetch and persist
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
    try:
        raw = _http_get(url)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    payload = json.loads(raw)

    conn = _db()
    try:
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO company_facts(cik, payload, fetched_at) VALUES (?,?,?)",
                (cik, json.dumps(payload), datetime.utcnow().isoformat()),
            )
    finally:
        conn.close()
    return payload


# ── Concept resolution ────────────────────────────────────────────────────────

# Many issuers use synonymous XBRL concepts. Order = preferred → fallback.
CONCEPT_ALIASES = {
    "revenue": [
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
    ],
    "net_income":     ["NetIncomeLoss", "ProfitLoss"],
    "gross_profit":   ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "interest_expense": ["InterestExpense", "InterestExpenseDebt"],
    "eps_basic":      ["EarningsPerShareBasic"],
    "eps_diluted":    ["EarningsPerShareDiluted"],
    "assets":         ["Assets"],
    "liabilities":    ["Liabilities"],
    "equity":         ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "long_term_debt": ["LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"],
    "short_term_debt":["ShortTermBorrowings", "DebtCurrent", "LongTermDebtCurrent"],
    "cash":           ["CashAndCashEquivalentsAtCarryingValue", "Cash"],
    "current_assets": ["AssetsCurrent"],
    "current_liab":   ["LiabilitiesCurrent"],
    "shares_out":     ["CommonStockSharesOutstanding", "EntityCommonStockSharesOutstanding"],
    "op_cash_flow":   ["NetCashProvidedByUsedInOperatingActivities"],
    "capex":          ["PaymentsToAcquirePropertyPlantAndEquipment"],
    "dividends_paid": ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"],
    "buybacks":       ["PaymentsForRepurchaseOfCommonStock"],
    "dep_amort":      ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "Depreciation"],
    "ebit":           ["OperatingIncomeLoss"],  # EBIT ≈ operating income for most non-financials
}


def get_concept_entries(ticker: str, concept_key: str) -> list:
    """Return all filing entries for a named concept (resolves aliases).

    Merges entries across ALL matching aliases so issuers that switched
    concept names mid-history (e.g. AAPL Revenues → RevenueFromContract...)
    still return a complete timeline. Deduplicates on (end, fp, form).

    Each entry is a dict: {start, end, val, accn, fy, fp, form, filed, frame}
    """
    facts = get_company_facts(ticker)
    if not facts:
        return []
    us_gaap = facts.get("facts", {}).get("us-gaap", {})
    aliases = CONCEPT_ALIASES.get(concept_key, [concept_key])

    merged = []
    seen = set()
    for alias in aliases:
        if alias not in us_gaap:
            continue
        units = us_gaap[alias].get("units", {})
        series = None
        for preferred in ("USD", "USD/shares", "shares"):
            if preferred in units:
                series = units[preferred]
                break
        if series is None and units:
            series = next(iter(units.values()))
        if not series:
            continue
        for e in series:
            key = (e.get("end"), e.get("fp"), e.get("form"), e.get("start"))
            if key in seen:
                continue
            seen.add(key)
            merged.append(e)
    return merged


def _is_quarterly(entry: dict) -> bool:
    """True if the entry covers roughly one fiscal quarter (~3 months).

    XBRL flow concepts often include both quarterly and year-to-date values
    under the same fp tag. Filter by span length to isolate single-quarter values.
    """
    start = entry.get("start")
    end = entry.get("end")
    if not start or not end:
        return False
    try:
        s = datetime.strptime(start, "%Y-%m-%d")
        e = datetime.strptime(end, "%Y-%m-%d")
    except ValueError:
        return False
    days = (e - s).days
    return 60 <= days <= 110  # 2-3.5 months, tolerating fiscal-calendar drift


def _is_annual(entry: dict) -> bool:
    """True if the entry covers roughly one fiscal year (~12 months)."""
    start = entry.get("start")
    end = entry.get("end")
    if not start or not end:
        return False
    try:
        s = datetime.strptime(start, "%Y-%m-%d")
        e = datetime.strptime(end, "%Y-%m-%d")
    except ValueError:
        return False
    days = (e - s).days
    return 340 <= days <= 380


# ── Point-in-time lookup ──────────────────────────────────────────────────────

def point_in_time_value(entries: list, as_of_date: datetime,
                        form_types=("10-Q", "10-K"),
                        prefer_fp=None) -> Optional[tuple]:
    """Return the freshest entry that was public and current as of as_of_date.

    Ranking (both must hold, filed_dt <= as_of_date):
      1. Latest period `end` date (most recent fact about the business)
      2. Among equal ends, latest `filed` date (most recent restatement)
      3. If prefer_fp is given (e.g. 'FY'), that fp wins ties.

    This correctly distinguishes the current value from older comparative values
    that a new 10-K carries forward for prior years.

    Returns (val, filed_date, period_end) or None if no qualifying entry.
    """
    if not entries:
        return None

    as_of = as_of_date if isinstance(as_of_date, datetime) else datetime.combine(as_of_date, datetime.min.time())
    qualifying = []
    for e in entries:
        form = e.get("form", "")
        if form not in form_types and not any(form.startswith(f) for f in form_types):
            continue
        filed = e.get("filed")
        end = e.get("end")
        if not filed or not end:
            continue
        try:
            filed_dt = datetime.strptime(filed, "%Y-%m-%d")
            end_dt = datetime.strptime(end, "%Y-%m-%d")
        except ValueError:
            continue
        if filed_dt > as_of:
            continue
        qualifying.append((end_dt, filed_dt, e))

    if not qualifying:
        return None

    fp_rank = {prefer_fp: 0} if prefer_fp else {}
    qualifying.sort(
        key=lambda x: (x[0], x[1], -fp_rank.get(x[2].get("fp"), 1)),
        reverse=True,
    )
    end_dt, filed_dt, entry = qualifying[0]
    return entry.get("val"), filed_dt, entry.get("end")


def ttm_value(entries: list, as_of_date: datetime,
              form_types=("10-Q", "10-K")) -> Optional[float]:
    """Trailing-twelve-months sum of a flow item (revenue, income, cash flow…).

    XBRL is noisy: a single concept can contain quarterly values, YTD cumulative
    values, and restated comparatives all side-by-side. This filters by:
      - filed_date ≤ as_of_date
      - span duration to isolate true quarters (~90d) and annuals (~365d)

    Then:
      1. Prefer the most recent annual (FY) filed ≤ as_of, if its `end` is newer
         than the latest quarterly end we have.
      2. Otherwise anchor on the latest quarterly end and sum the 4 most recent
         distinct quarterly periods. Annualize if fewer than 4 available.
    """
    as_of = as_of_date if isinstance(as_of_date, datetime) else datetime.combine(as_of_date, datetime.min.time())

    quarters = []   # (end_dt, filed_dt, entry)
    annuals  = []
    for e in entries:
        filed = e.get("filed")
        if not filed:
            continue
        form = e.get("form", "")
        if form not in form_types and not any(form.startswith(f) for f in form_types):
            continue
        try:
            filed_dt = datetime.strptime(filed, "%Y-%m-%d")
            end_dt = datetime.strptime(e["end"], "%Y-%m-%d")
        except (ValueError, KeyError):
            continue
        if filed_dt > as_of:
            continue
        if _is_quarterly(e):
            quarters.append((end_dt, filed_dt, e))
        elif _is_annual(e):
            annuals.append((end_dt, filed_dt, e))

    if not quarters and not annuals:
        return None

    latest_q_end = max((q[0] for q in quarters), default=None)
    latest_a_end = max((a[0] for a in annuals), default=None)

    # Prefer the most recent annual if it's at least as fresh as the latest quarter
    if latest_a_end and (not latest_q_end or latest_a_end >= latest_q_end):
        # Pick the latest-filed annual ending at latest_a_end
        candidates = [a for a in annuals if a[0] == latest_a_end]
        candidates.sort(key=lambda x: x[1], reverse=True)
        return float(candidates[0][2]["val"])

    # Quarterly anchor
    if not quarters:
        return None
    quarters.sort(key=lambda x: (x[0], x[1]), reverse=True)
    collected = {}
    for end_dt, _, e in quarters:
        if end_dt not in collected:
            collected[end_dt] = float(e["val"])
        if len(collected) == 4:
            break
    if not collected:
        return None
    total = sum(collected.values())
    return total if len(collected) == 4 else total * (4 / len(collected))


# ── CLI smoke test ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="EDGAR client smoke test.")
    p.add_argument("ticker")
    p.add_argument("--as-of", default=None, help="YYYY-MM-DD point-in-time lookup")
    args = p.parse_args()

    t = args.ticker.upper()
    print(f"CIK for {t}: {get_cik(t)}")
    facts = get_company_facts(t)
    if facts is None:
        print("No facts available.")
        raise SystemExit(1)
    print(f"Entity: {facts.get('entityName')}")
    print(f"us-gaap concepts: {len(facts.get('facts', {}).get('us-gaap', {}))}")

    as_of = datetime.strptime(args.as_of, "%Y-%m-%d") if args.as_of else datetime.now()
    print(f"\nPoint-in-time ({as_of.date()}):")
    for key in ["revenue", "net_income", "assets", "equity", "op_cash_flow", "shares_out"]:
        entries = get_concept_entries(t, key)
        pit = point_in_time_value(entries, as_of)
        if pit:
            val, filed, end = pit
            print(f"  {key:15s}: {val:>20,.0f}  (filed {filed.date()}, period end {end})")
        else:
            print(f"  {key:15s}: (no data)")

    print(f"\nTTM as of {as_of.date()}:")
    for key in ["revenue", "net_income", "op_cash_flow"]:
        entries = get_concept_entries(t, key)
        ttm = ttm_value(entries, as_of)
        print(f"  {key:15s}: {ttm:>20,.0f}" if ttm else f"  {key:15s}: (no data)")
