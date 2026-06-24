# Backtest Lookahead Audit — 2026-04-17

Audit of `backtest/strategy.py` (the "honest" path) for data leaks from the future
into historical scoring. Every `yfinance` call reachable from `score_stock(data)`
when `data` comes from `get_stock_data_as_of()` was traced.

## Findings

### 1. `d["backtest"]` flag never set — CRITICAL
- **Location:** `lvs/historical.py:305-329` (return dict of `_fetch_historical`)
- **Impact:** Three existing gates check `d.get("backtest", False)` but it's never `True` in the honest path:
  - `lvs/composite.py:202` — sector rotation boost
  - `lvs/composite.py:214` — insider signal adjustment
  - `lvs/modules/analyst.py:70` — live analyst field fetch
- **Result:** All three modules fetch today's data (XLK 60-day momentum, insider transactions,
  EPS revisions) and apply it to 2020/2022 cohorts.
- **Fix:** Added `"backtest": True` to the return dict.

### 2. `_detect_regime()` uses live SPX — CRITICAL
- **Location:** `lvs/composite.py:69-106`
- **Impact:** Fetches SPX `period="2y"` with no date parameter, then globally caches
  the result in `_cached_regime`. Every cohort in a multi-period backtest inherits
  the regime of whatever date the process starts. A 2020 backtest with today's regime
  can pick the wrong factor weights (e.g., UPTREND bias applied to a BEAR cohort).
- **Fix:** Refactored `_detect_regime()` to accept `as_of_date`, cache the SPX
  history once, and slice by date. `_get_regime_weights(d)` now passes
  `d.get("as_of_date")` through.

### 3. Live `info` fields in historical.py — MODERATE
- **Location:** `lvs/historical.py:262, 325`
- **Fields:** `info.get("dividendRate")`, `info.get("beta")` — both snapshot as of today.
- **Impact:** Dividend rate drives the DIVIDEND profile. Beta feeds ATR/sizing.
  A stock that cut its dividend in 2023 would still look like a dividend stock
  in a 2020 cohort.
- **Fix:** Set `dps=None` and `beta=None` in the backtest path. Let the dividend
  scorer degrade gracefully (already handles `None`).

## Other checks (clean)

- `lvs/modules/analyst.py:70` — correctly gates live fetch on `is_backtest`. Works once leak #1 is fixed.
- `lvs/insider.py` — gated at the composite layer. Works once leak #1 is fixed.
- `lvs/data.py` — only called from the LIVE path, not from `get_stock_data_as_of`.
- `lvs/regime_study.py` — standalone research module, not wired into scoring.
- `lvs/factor_study.py` — standalone.
- `lvs/adaptive_weights.py` — standalone.
- `lvs/peers.py` — not reachable from `score_stock`.
- `backtest/strategy.py:71` (`get_forward_return`) — uses live prices but ONLY
  to measure forward returns, never as a scoring input. Correct.

## Filing lag sanity check

`_get_available_quarters(df, as_of_date, filing_lag_days=45)` at `lvs/historical.py:38-54`
uses the closing-date of the quarter plus 45 days as the "filed" cutoff. This is
conservative for 10-Q (actual: 40 days for large accelerated filers, 45 for accelerated)
and lenient for 10-K (actual: 60-90 days). A future refinement could differentiate.

## Status after fixes

With leaks 1-3 patched, every input to `score_stock()` in the backtest path is either:
- Reconstructed from `yfinance` quarterly statements filtered by 45-day lag, OR
- Computed from price history truncated to `as_of_date`, OR
- Set to `None` when the source is only available live.

## full_study.py audit

Investigated separately — **not legacy, still valid**. Uses the same point-in-time
primitives as `strategy.py` (`_get_available_quarters`, `_row_val`, `_ttm_sum`
from `historical.py`). Differences:

- Calendar-driven (quarterly cohorts), not event-driven (SPX stress periods).
- Multi-profile: loops over all 8 investor profiles.
- Pre-fetches statements per ticker once, then reconstructs point-in-time locally
  with disk cache (`output/bt_cache/prefetch_*.pkl`).
- Already sets `"backtest": True` (line 641) and `"as_of_date"` (line 617) on
  the reconstructed dicts.
- Passes **explicit weights** to `score_stock(d, weights=_w)` (lines 810, 1058),
  bypassing `_get_regime_weights(d)` — so the pre-fix regime cache bug did NOT
  affect `full_study.py`'s numbers.

Leak found and fixed: lines 634/636 used `info.get("dividendRate")` and
`info.get("beta")` — same live-data leak as `historical.py`. Replaced with
TTM-derived DPS and `None` beta.

**Verdict:** Keep `full_study.py`. Both paths are now honest and complementary.

## Data availability ceiling — DEAL-BREAKER for historical backtests

Empirical test on 2026-04-17: `yfinance` only exposes the last **5 quarterly
statements** per ticker (back to 2024-12-31 for AAPL) and the last **5 annual
statements** (back to 2021-09-30). Anything older is unreachable.

Consequence for the honest backtest:
- For entry dates within the last ~12 months, quarterly reconstruction works.
- For anything older, `_get_available_quarters` returns an empty frame → TTM
  figures fall back to annual (coarse, lags by up to a year) → modules like
  Piotroski that depend on quarterly trend data degrade to `score=0`.
- Sanity check: scored AAPL as of 2022-10-15 → composite=0.0. Not because AAPL
  was bad, but because intrinsic/piotroski/moat/growth/analyst all came back 0
  (no quarterly data on the filing date, annual data too coarse to trigger scoring
  rules).

**What this means for headline alpha claims:** Any cohort older than ~12 months
in `full_study.py` or `strategy.py` is scoring on near-empty data. The
performance numbers in `RESEARCH.md` derived from 2022-2024 cohorts should be
considered **unreliable** until one of the following is done:

1. Switch to SEC EDGAR XBRL as the primary source (free, complete history,
   non-trivial parser work).
2. Pay for a point-in-time fundamentals feed (Financial Modeling Prep free tier
   covers ~5y, Simfin free ~3y, Compustat via academic access).
3. Start caching yfinance quarterly data forward from today — useful in 6-12
   months, not now.
4. Restrict backtests to the last 12 months and accept the smaller sample size.

**Recommendation:** Option 1 (EDGAR) is the highest-integrity path and has no
ongoing cost. Option 4 is a fine interim bridge — document the limitation, keep
producing honest numbers, expand history as EDGAR work lands.

## 2026-04-19 update — EDGAR integration LANDED

`lvs/edgar_client.py` + `lvs/historical_edgar.py` pull XBRL company facts from
SEC EDGAR directly. Full history (typically 2009-present for large caps),
authoritative filing dates (no 45-day lag approximation), SQLite-cached.

**Impact on prior findings:**

1. The yfinance 5-quarter ceiling is no longer a blocker — EDGAR provides
   full quarterly and annual history back to the issuer's first XBRL filing.
2. `backtest/strategy.py` and `backtest/calibrate_kelly.py` now import from
   `lvs.historical_edgar`, which is EDGAR-first with yfinance fallback for
   non-US / missing issuers.
3. Price data, 52-week ranges, ATR, sector info still come from yfinance
   (EDGAR doesn't carry prices). Rate-limit handled by in-process caching
   (`_price_hist_cache`, `_sector_cache` in `historical_edgar.py`).
4. Sanity check — AAPL as of 2022-10-15: composite now **56.25 (BUY)** vs.
   previous composite=0 (all-zero modules from missing quarterly data).

**Headline alpha claims in `RESEARCH.md`:** still require a multi-year EDGAR-
backed re-run before they should be trusted. The calibration harness exists
now to produce those numbers.


