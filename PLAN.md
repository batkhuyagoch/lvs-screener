# LVS Screener v5 — Master Roadmap

> Last updated: April 2026  
> Status: Production-ready core · Active development

---

## What It Does Today

The LVS (Legendary Value Screener) is a Python-based quantitative stock screener built on the philosophies of 8 legendary investors. It scores every S&P 500 stock on 6 factor modules, detects the current market regime, and selects the top picks using the investor profile best suited to the environment.

### Investor Profiles
| Profile | Philosophy | Best Regime |
|---------|-----------|-------------|
| GRAHAM | Deep value, margin of safety | BEAR / RECOVERY |
| BUFFETT | Quality moats, ROE | UPTREND |
| LYNCH | Growth at reasonable price | RECOVERY / UPTREND |
| GREENBLATT | Magic formula (ROIC + earnings yield) | UPTREND |
| MINERVINI | Momentum + RS breakouts | UPTREND |
| DIVIDEND | FCF yield, payout safety | BEAR / DOWNTURN |
| TEMPLETON | Global contrarian value | BEAR |
| REGIME-ADAPTIVE | Auto-selects weights by macro regime | ALL |

### 6 Factor Modules
1. **Intrinsic Value** — DCF, P/E, P/B, EV/EBITDA
2. **Piotroski F-Score** — 9-point financial health screen
3. **Moat Score** — ROIC, gross margin, asset turnover stability
4. **Momentum** — Price vs 50/200 SMA, 52-week range, relative strength
5. **Earnings Quality** — Accruals, cash conversion, EPS consistency
6. **Dividend/FCF** — FCF yield, payout ratio, dividend growth

### Regime Detection
Auto-classifies current market as: `BEAR` | `DOWNTURN` | `RECOVERY` | `UPTREND`  
Based on SPX price vs 200 SMA, 60-day trend, and VIX level.

---

## Backtested Performance (Empirical Results)

### Holding Period Study — 8 Profiles × 10 Quarterly Cohorts

| Profile | 12mo Alpha | Win Rate | 36mo Alpha |
|---------|-----------|----------|-----------|
| REGIME-ADAPTIVE | **+8.5%** | 7/9 | **+47.8%** |
| BUFFETT | +7.7% | 8/10 | +23.2% |
| LYNCH | +6.9% | 8/10 | +37.8% |
| DIVIDEND | +6.6% | 7/10 | +24.3% |
| GREENBLATT | +6.5% | 7/10 | +29.2% |
| MINERVINI | +4.3% | 5/7 | +21.1% |
| GRAHAM | +3.2% | 6/10 | +36.4% |
| TEMPLETON | +4.1% | 6/10 | +37.9% |

**Key insight:** Value strategies (Graham, Templeton) need 24–36 months to mature. Momentum (Minervini) peaks at 12 months.

### Tech-Only Universe (60 stocks)
REGIME-ADAPTIVE dominates at 36mo (+229% alpha, Jan 2023 entry) by catching the AI cycle bottom in semiconductors. Graham/Templeton find value traps (INTC, HPQ, STX) — classic problem of applying book-value screens to structurally declining tech.

---

## Systems Currently Running

### 1. Daily Report Email (`daily_report.py`)
- Runs weekdays at 9:28am via cron: `28 9 * * 1-5`
- Market brief: SPX, NDX, VIX, 10Y Yield, USD
- Full S&P 500 scan (all 8 profiles) + Tech-only scan
- Exit signals from active portfolio (`portfolio.json`)
- Gmail via macOS Keychain (no plaintext passwords)

### 2. Exit Signal Engine (`lvs/exit_signal.py`)
Profile-aware sell rules with urgency scoring:

| Level | Score | Action |
|-------|-------|--------|
| HARD_STOP | 100 | Sell immediately |
| SOFT_SELL | 70 | Exit within 1–2 days |
| REASSESS | 40 | Review position, tighten stops |
| HOLD | 0 | No action |

**Profile sell triggers:**
- **Minervini**: -7% from entry → hard stop; -20% from peak (chandelier)
- **Graham**: Margin of safety ≤ 0% → soft sell
- **Lynch**: PEG > 2 → reassess, PEG > 3 → soft sell
- **Greenblatt**: 12-month calendar forced exit
- **Buffett**: ROE < 15%, moat score drop ≥ 30pts
- **Dividend**: FCF payout > 80% → reassess, > 100% → hard stop
- **Templeton**: P/E > 18 (no longer contrarian)

### 3. Backtest Engine (`backtest/`)
- `full_study.py` — 8 profiles × multiple cohorts × 3 holding periods
- `strategy.py` — Cohort-level backtesting with SPX comparison
- Point-in-time data reconstruction with 45-day filing lag (see honest backtest plan)

---

## Roadmap — Planned Enhancements

### Phase 1 — Honest Backtest (Priority: Critical)

**Problem**: Current backtest selects stocks by *realized return* (look-ahead bias). The +128% alpha figure is fictional.

**Fix**: Point-in-time fundamental reconstruction
1. `lvs/historical.py` — Reconstruct what was publicly known on any date
   - Use `yfinance.quarterly_financials` filtered by `period_end + 45 days <= as_of_date`
   - TTM = sum of last 4 available quarters
   - Historical prices for SMA/52wk/RS calculations
2. `backtest/strategy.py` — Rewrite selection logic
   - Score stocks AS OF entry date → sort by composite score → pick top 10
   - Conviction-weighted sizing (use `size_weight` from scoring)
   - Then measure forward returns
3. `backtest/report.py` — Add Spearman rank correlation (IC)
   - Quintile analysis: does Q1 (top scores) beat Q5?
   - Target: +15–25% alpha with 70%+ win rate

### Phase 2 — Insider Tracking

Track SEC Form 4 filings (insider buy/sell activity) to add conviction to picks.

**Data source**: SEC EDGAR RSS feed — free, official, real-time
```
https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&type=4&dateb=&owner=include&count=40&search_text=
```

**Implementation plan** (`lvs/insider.py`):
```python
def get_insider_activity(ticker: str, lookback_days: int = 90) -> dict:
    """Returns insider buy/sell counts and net shares for the past N days."""
    # 1. Query SEC EDGAR for Form 4 filings on ticker
    # 2. Parse XML for transaction type (P=Purchase, S=Sale)
    # 3. Compute net_insider_shares = purchases - sales
    # 4. Classify: BULLISH (net > 0), BEARISH (net < 0), NEUTRAL
    return {
        "insider_buys": int,        # Number of purchase transactions
        "insider_sells": int,       # Number of sale transactions  
        "net_shares": float,        # Net shares (positive = net buying)
        "signal": str,              # "BULLISH" | "BEARISH" | "NEUTRAL"
        "biggest_buyer": str,       # Name + role of largest buyer
        "biggest_buyer_shares": float,
    }
```

**Scoring integration**: Add +5 to composite if insider_signal == "BULLISH", -5 if "BEARISH"  
**Email integration**: Flag top picks with 🔵 (insider buying) / 🔴 (insider selling)

**Libraries**: `requests`, `xml.etree.ElementTree` (both stdlib — no new deps)

### Phase 3 — Earnings Calendar

Flag picks that have earnings within 5 days to manage binary event risk.

**Data source**: `yfinance.Ticker.calendar` — returns next earnings date  
**Alternative**: Alpha Vantage earnings calendar API (free tier: 25 req/day)

**Implementation plan** (`lvs/earnings.py`):
```python
def get_earnings_dates(tickers: list[str]) -> dict[str, date | None]:
    """Returns next earnings date for each ticker."""
    
def flag_earnings_risk(picks: list[str], days_ahead: int = 5) -> list[str]:
    """Returns list of tickers with earnings within N days."""
```

**Email integration**: Picks with upcoming earnings get a ⚠️ flag and reduced position sizing  
**Exit signal**: If holding a position and earnings < 3 days away, auto-generate REASSESS signal

### Phase 4 — Sector Rotation Module

Identify which S&P 500 sectors are in favor using relative strength vs SPX.

**Data source**: Sector ETFs (XLK, XLF, XLE, XLV, XLI, XLU, XLY, XLP, XLB, XLRE, XLC)

**Implementation** (`lvs/sector_rotation.py`):
```python
SECTOR_ETFS = {
    "Information Technology": "XLK",
    "Financials": "XLF",
    "Energy": "XLE",
    "Health Care": "XLV",
    "Industrials": "XLI",
    "Utilities": "XLU",
    "Consumer Discretionary": "XLY",
    "Consumer Staples": "XLP",
    "Materials": "XLB",
    "Real Estate": "XLRE",
    "Communication Services": "XLC",
}

def rank_sectors(lookback_days: int = 60) -> list[tuple[str, float]]:
    """Returns sectors ranked by RS vs SPX, best first."""
    
def get_sector_regime(sector: str) -> str:
    """Returns LEADING | NEUTRAL | LAGGING based on 60-day RS."""
```

**Scoring integration**: Boost composite score +3 if stock's sector is LEADING, -3 if LAGGING  
**Daily email**: Add sector leaderboard table to market brief

### Phase 5 — Portfolio Tracker (`portfolio.json`)

Structured position tracking to power exit signal monitoring.

**Schema** (`portfolio.json`):
```json
{
  "positions": [
    {
      "ticker": "NVDA",
      "entry_price": 115.00,
      "entry_date": "2025-09-15",
      "shares": 50,
      "investor_type": "MINERVINI",
      "peak_price": 142.00,
      "entry_composite": 82.5,
      "entry_piotroski": 8,
      "entry_moat_score": 85.0,
      "notes": "AI infrastructure play, RS breakout on volume"
    }
  ]
}
```

**CLI** (`python portfolio.py`):
```
python portfolio.py add NVDA --price 115 --shares 50 --profile MINERVINI
python portfolio.py check          # Run exit signals on all positions
python portfolio.py remove NVDA    # Close position
python portfolio.py summary        # P&L table
```

### Phase 6 — Web Dashboard

Replace email with an interactive dashboard (optional, post-MVP).

**Stack**: FastAPI + Jinja2 templates + htmx (no JavaScript build step)  
**Pages**:
- `/` — Current picks for each profile
- `/portfolio` — Positions + exit signals
- `/backtest` — Run and view backtest results
- `/research` — Factor research (RESEARCH.md rendered)

**Auth**: Simple HTTP Basic auth with env var credentials

---

## Architecture Overview

```
lvs-screener/
├── lvs/
│   ├── composite.py        # Main scoring engine — 6 modules → composite score
│   ├── regime.py           # Market regime detection (BEAR/DOWNTURN/RECOVERY/UPTREND)
│   ├── investor_profiles.py # 8 profile weight configs + sector filters
│   ├── universe.py         # Stock universes: S&P 500, TECH (60 stocks)
│   ├── exit_signal.py      # ✅ Exit signal engine — profile-aware sell rules
│   ├── historical.py       # 🔲 Point-in-time data reconstruction (Phase 1)
│   ├── insider.py          # 🔲 SEC Form 4 insider activity (Phase 2)
│   ├── earnings.py         # 🔲 Earnings calendar flags (Phase 3)
│   └── sector_rotation.py  # 🔲 Sector RS ranking (Phase 4)
├── backtest/
│   ├── full_study.py       # ✅ Multi-profile holding period study
│   ├── strategy.py         # ⚠️  Needs honest backtest fix (Phase 1)
│   └── report.py           # 🔲 Enhanced reporting with Spearman IC (Phase 1)
├── daily_report.py         # ✅ Daily email — market brief + all profile picks
├── portfolio.py            # 🔲 Portfolio tracker CLI (Phase 5)
├── RESEARCH.md             # ✅ Factor IC study — regime weights methodology
├── PLAN.md                 # This file
└── output/
    ├── scans/              # Daily scan results (markdown)
    ├── backtests/          # Backtest outputs
    └── positions/          # Individual position analysis
```

**Legend**: ✅ Complete | ⚠️ Needs fix | 🔲 Planned

---

## Data Sources & Dependencies

| Source | What | Cost | Rate Limit |
|--------|------|------|-----------|
| `yfinance` | Prices, fundamentals, financials | Free | ~2000 req/day |
| SEC EDGAR | Form 4 insider filings | Free | Polite crawling |
| `yfinance.calendar` | Earnings dates | Free | Included above |
| Sector ETFs (yfinance) | XLK, XLF, etc. | Free | 11 tickers |

**Core Python deps**: `yfinance`, `pandas`, `numpy`, `scipy`  
**No paid APIs required for core functionality.**

---

## Key Research Findings

From `RESEARCH.md` — Spearman IC study across 7 market regimes (2022–2026):

| Factor | BEAR | DOWNTURN | RECOVERY | UPTREND | Avg |
|--------|------|----------|----------|---------|-----|
| Momentum | +0.09 | +0.12 | +0.18 | +0.22 | **+0.148** |
| Intrinsic Value | +0.28 | +0.05 | **+0.35** | +0.08 | +0.190 |
| Piotroski | +0.11 | **+0.15** | +0.09 | +0.07 | +0.105 |
| Moat | +0.08 | +0.09 | +0.12 | +0.18 | +0.118 |
| Earnings Quality | +0.06 | +0.08 | +0.10 | +0.14 | +0.095 |
| Dividend/FCF | +0.12 | +0.14 | +0.05 | +0.04 | +0.088 |

**Key findings**:
1. Momentum is the ONLY factor positive in ALL regimes — never zero it out
2. Intrinsic value is the strongest RECOVERY signal — maximum weight when SPX recovers from bear
3. Piotroski is the best DOWNTURN/BEAR defensive screen — better than moat in stress
4. Regime-adaptive weighting beats any fixed-weight strategy across full cycle

---

## Risk & Limitations

1. **Data staleness**: yfinance `.info` is today's snapshot — historical fundamental scoring requires point-in-time reconstruction (Phase 1 fix)
2. **Universe bias**: Screening S&P 500 survivors introduces survivorship bias — pre-2020 inclusions are missing companies that were delisted
3. **Sector concentration**: Tech-only universe collapses relative momentum signals — all stocks look similar to each other
4. **Filing lag**: Quarterly financials filed 30–45 days after period end; using recent data introduces forward-looking bias of up to 45 days
5. **yfinance reliability**: Rate limiting, schema changes, and missing fields for small caps — needs graceful fallbacks
6. **No transaction costs**: All backtest alphas are gross; real-world friction (spreads, slippage, taxes) would reduce by ~1–2%/year

---

## Quick Start

```bash
# Daily scan — all 8 profiles
python3 -m lvs.composite

# Tech-only backtest
PYTHONPATH=/Users/hugo/lvs-screener python3 backtest/full_study.py --tech

# Full holding period study
PYTHONPATH=/Users/hugo/lvs-screener python3 backtest/full_study.py

# Check exit signals on portfolio
python3 -m lvs.exit_signal portfolio.json

# Setup daily email (one-time)
python3 daily_report.py --setup

# Send test email
python3 daily_report.py --test
```
