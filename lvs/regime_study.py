"""Regime-Aware Factor Study — How do factors perform in different market conditions?

Tests factor predictive power across 10+ historical windows spanning all major regimes
available in yfinance data (~5 years). Uses current factor scores correlated against
returns for each specific historical window.

Limitation: uses TODAY's scores against PAST returns (acknowledged in RESEARCH.md).
Fundamentals change over time, so correlations are approximate. Directional signals
are robust enough to inform regime-adaptive weights.

Windows tested:
1.  COVID Crash        Feb–Mar 2020 (if data available)
2.  COVID Recovery     Apr–Dec 2020
3.  Speculative 2021   Jan–Dec 2021
4.  Early Bear 2022    Jan–Jun 2022
5.  Deep Bear 2022     Jul–Oct 2022
6.  Recovery 2023      Nov 2022–Jun 2023
7.  Bull 2023 H2       Jul–Dec 2023
8.  Bull 2024 H1       Jan–Jun 2024
9.  Correction 2024    Jul–Dec 2024
10. Downturn 2025      Jan 2025–now
"""

import yfinance as yf
import numpy as np
from scipy import stats
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

from lvs.data import get_stock_data, clear_cache
from lvs.composite import score_stock
from lvs.universe import get_universe


# Historical regime windows — (label, start_offset_days_ago, end_offset_days_ago)
# Offset is approximate trading days from today (2026-04).
# Negative end = not yet (use 0 = today).
REGIME_WINDOWS = [
    # COVID era (~5 years ago — may be at edge of yfinance 5y range)
    ("COVID_Crash_20",     1530, 1470),  # Feb–Mar 2020: ~-25% in 5 weeks
    ("COVID_Recovery_20",  1470, 1260),  # Apr–Dec 2020: V-shape recovery
    # 2021 speculative bull
    ("Spec_Bull_2021",     1260,  882),  # Jan–Dec 2021: meme stocks, SPAC, everything up
    # 2022 bear market
    ("Bear_Early_22",       882,  693),  # Jan–Jun 2022: initial rate-hike selloff
    ("Bear_Deep_22",        693,  567),  # Jul–Oct 2022: deepest drawdown (-25%)
    # 2023 recovery and bull
    ("Recovery_23",         567,  378),  # Nov 2022–Jun 2023: V-shape recovery
    ("Bull_23_H2",          378,  252),  # Jul–Dec 2023: AI-driven breakout
    # 2024
    ("Bull_24_H1",          252,  126),  # Jan–Jun 2024: continued AI bull
    ("Correction_24_H2",    126,   63),  # Jul–Dec 2024: choppy, below 200 SMA
    # 2025-2026 downturn
    ("Downturn_25_26",       63,    0),  # Jan 2025–now: tariff shock, macro uncertainty
]

# Regime classification for each window (for color/interpretation)
WINDOW_REGIME = {
    "COVID_Crash_20":    "BEAR",
    "COVID_Recovery_20": "RECOVERY",
    "Spec_Bull_2021":    "UPTREND",
    "Bear_Early_22":     "DOWNTURN",
    "Bear_Deep_22":      "BEAR",
    "Recovery_23":       "RECOVERY",
    "Bull_23_H2":        "UPTREND",
    "Bull_24_H1":        "UPTREND",
    "Correction_24_H2":  "DOWNTURN",
    "Downturn_25_26":    "DOWNTURN",
}


def detect_current_regime():
    """Detect current market regime from SPX price action."""
    try:
        spx = yf.Ticker("^GSPC").history(period="2y")
        if spx.empty:
            return "UNKNOWN", {}

        close = spx["Close"]
        current = float(close.iloc[-1])
        sma200 = float(close.rolling(200).mean().iloc[-1])
        sma50 = float(close.rolling(50).mean().iloc[-1])

        hi52 = float(close.tail(252).max())
        drawdown = (current - hi52) / hi52 * 100

        above_200_streak = 0
        for i in range(len(close) - 1, -1, -1):
            sma_val = float(close.iloc[max(0, i - 199):i + 1].mean()) if i >= 199 else None
            if sma_val and float(close.iloc[i]) > sma_val:
                above_200_streak += 1
            else:
                break

        mom_20d = (current - float(close.iloc[-20])) / float(close.iloc[-20]) * 100

        if current < sma200 and mom_20d < 0:
            regime = "DOWNTURN"
        elif current < sma200 and mom_20d > 0:
            regime = "RECOVERY"
        elif current > sma200 and above_200_streak < 252:
            regime = "UPTREND"
        else:
            regime = "EXTENDED"

        details = {
            "spx": round(current, 2),
            "sma200": round(sma200, 2),
            "sma50": round(sma50, 2),
            "drawdown_from_high": round(drawdown, 1),
            "days_above_200": above_200_streak,
            "20d_momentum": round(mom_20d, 1),
        }

        return regime, details

    except Exception as e:
        return "UNKNOWN", {"error": str(e)}


def _get_window_return(ticker, hist_close, start_offset, end_offset):
    """Get return for a specific historical window (by trading day offsets from today).

    start_offset: days ago for window start (larger = older)
    end_offset: days ago for window end (0 = today)

    Returns None if insufficient data.
    """
    try:
        n = len(hist_close)
        # Convert offsets to indices
        # end_offset=0 → today (iloc[-1]), end_offset=63 → iloc[-63]
        end_idx = max(1, end_offset) if end_offset > 0 else 0
        start_idx = start_offset

        if start_idx >= n:
            return None  # Data doesn't go back this far

        if end_idx == 0:
            end_price = float(hist_close.iloc[-1])
        else:
            end_price = float(hist_close.iloc[-end_idx])

        start_price = float(hist_close.iloc[-min(start_idx, n)])

        if start_price <= 0:
            return None

        return round((end_price - start_price) / start_price * 100, 2)
    except Exception:
        return None


def _fetch_ticker_data(ticker):
    """Fetch stock data + historical prices in one call."""
    try:
        data = get_stock_data(ticker)
        if not data.get("valid"):
            return None
        scored = score_stock(data)
        if not scored.get("valid"):
            return None

        # Get raw price history (5 years)
        hist = yf.Ticker(ticker).history(period="5y")
        if len(hist) < 252:
            return None

        close = hist["Close"]

        # Compute return for each window
        window_returns = {}
        for label, start_off, end_off in REGIME_WINDOWS:
            ret = _get_window_return(ticker, close, start_off, end_off)
            window_returns[label] = ret

        # At least the most recent window must be available
        if window_returns.get("Downturn_25_26") is None:
            return None

        return {
            "ticker": ticker,
            "composite": scored["composite"],
            "relative": scored["relative"],
            "intrinsic": scored["intrinsic"],
            "piotroski": scored["piotroski"],
            "momentum": scored["momentum"],
            "quality": scored["quality"],
            "moat": scored["moat"],
            "sector": scored.get("sector", "?"),
            **window_returns,
        }
    except Exception:
        return None


def _correlation_symbol(rho, pval):
    """Return a display symbol for a correlation value."""
    sig = pval < 0.05
    if rho > 0.3:
        return "+++" if sig else "++"
    elif rho > 0.15:
        return "++" if sig else "+"
    elif rho > 0.05:
        return "+"
    elif rho > -0.05:
        return "."
    elif rho > -0.15:
        return "-"
    elif rho > -0.3:
        return "--" if sig else "-"
    else:
        return "---" if sig else "--"


def run_regime_study(sample_size=60, max_workers=5):
    """Run comprehensive multi-regime factor study.

    Scores stocks NOW and correlates against returns for each historical window.
    Shows which factors predict best in each market condition.
    """
    # Detect current regime
    regime, regime_details = detect_current_regime()
    print(f"\nCurrent Market Regime: {regime}")
    for k, v in regime_details.items():
        print(f"  {k}: {v}")
    print()

    # Sample stocks
    universe = get_universe()
    step = max(1, len(universe) // sample_size)
    sample = universe[::step][:sample_size]

    print(f"Scoring {len(sample)} stocks across {len(REGIME_WINDOWS)} historical windows...")
    print("(Fetching 5 years of price history per stock — this takes ~2 minutes)\n")
    clear_cache()

    results = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_fetch_ticker_data, t): t for t in sample}
        done = 0
        for future in as_completed(futures):
            done += 1
            try:
                r = future.result()
                if r:
                    results.append(r)
            except Exception:
                pass
            if done % 10 == 0:
                print(f"  {done}/{len(sample)} processed, {len(results)} valid...")

    print(f"\nGot {len(results)} stocks with valid data\n")

    if len(results) < 15:
        print("Not enough data for meaningful analysis.")
        return None

    factors = ["relative", "intrinsic", "piotroski", "momentum", "quality", "moat"]

    # ─────────────────────────────────────────────────────────────────────────
    # 1. NUMERIC CORRELATION TABLE
    # ─────────────────────────────────────────────────────────────────────────
    print("=" * 110)
    print("  FACTOR × REGIME CORRELATION TABLE  (Spearman ρ, * = p<0.05)")
    print("=" * 110)

    # Header
    print(f"\n{'Factor':<12}", end="")
    for label, _, _ in REGIME_WINDOWS:
        short = label[:9]
        print(f"  {short:>9}", end="")
    print()
    print("-" * 110)

    all_rho = {}  # factor → {window: (rho, pval)}

    for factor in factors:
        all_rho[factor] = {}
        f_vals = [r[factor] for r in results]
        print(f"{factor:<12}", end="")

        for label, _, _ in REGIME_WINDOWS:
            valid_pairs = [(r[factor], r[label]) for r in results if r[label] is not None]
            if len(valid_pairs) >= 10:
                fv, rv = zip(*valid_pairs)
                rho, pval = stats.spearmanr(fv, rv)
                all_rho[factor][label] = (rho, pval)
                sig = "*" if pval < 0.05 else " "
                print(f"  {rho:>+7.3f}{sig}", end="")
            else:
                n_avail = sum(1 for r in results if r[label] is not None)
                all_rho[factor][label] = (None, None)
                print(f"  {'N/A':>8} ", end="")

        print()

    print()

    # ─────────────────────────────────────────────────────────────────────────
    # 2. SYMBOL HEATMAP
    # ─────────────────────────────────────────────────────────────────────────
    print("=" * 90)
    print("  HEATMAP  (+++ strong positive > 0.30, ++ > 0.15, + > 0.05,")
    print("            . neutral, - < -0.05, -- < -0.15, --- < -0.30)")
    print("=" * 90)

    # Regime type row
    print(f"\n{'':12}", end="")
    for label, _, _ in REGIME_WINDOWS:
        regime_type = WINDOW_REGIME.get(label, "?")
        short_r = regime_type[:4]
        print(f"  {short_r:>9}", end="")
    print()

    # Window label row
    print(f"{'Factor':<12}", end="")
    for label, _, _ in REGIME_WINDOWS:
        short = label[:9]
        print(f"  {short:>9}", end="")
    print()
    print("-" * 90)

    for factor in factors:
        print(f"{factor:<12}", end="")
        for label, _, _ in REGIME_WINDOWS:
            rho, pval = all_rho[factor].get(label, (None, None))
            if rho is not None:
                sym = _correlation_symbol(rho, pval)
                print(f"  {sym:>9}", end="")
            else:
                print(f"  {'?':>9}", end="")
        print()

    print()

    # ─────────────────────────────────────────────────────────────────────────
    # 3. BEST FACTOR PER REGIME
    # ─────────────────────────────────────────────────────────────────────────
    print("=" * 80)
    print("  BEST FACTOR PER HISTORICAL WINDOW")
    print("=" * 80)
    print(f"\n{'Window':<22} {'Regime':<10} {'Best Factor':<15} {'ρ':>8} {'n':>5}")
    print("-" * 65)

    for label, _, _ in REGIME_WINDOWS:
        regime_type = WINDOW_REGIME.get(label, "?")
        best_factor = None
        best_rho = -999
        n_avail = 0

        for factor in factors:
            rho, pval = all_rho[factor].get(label, (None, None))
            if rho is not None:
                n_avail += 1
                if rho > best_rho:
                    best_rho = rho
                    best_factor = factor

        if best_factor:
            direction = "↑" if best_rho > 0.05 else ("↓" if best_rho < -0.05 else "→")
            print(f"{label:<22} {regime_type:<10} {best_factor:<15} {best_rho:>+7.3f}  {direction}")
        else:
            print(f"{label:<22} {regime_type:<10} {'N/A':<15} {'':>8}")

    # ─────────────────────────────────────────────────────────────────────────
    # 4. FACTOR SUMMARY — avg by regime type
    # ─────────────────────────────────────────────────────────────────────────
    print(f"\n{'='*80}")
    print("  FACTOR PERFORMANCE BY REGIME TYPE  (average ρ across all windows of that type)")
    print("=" * 80)

    regime_types = ["BEAR", "RECOVERY", "UPTREND", "DOWNTURN"]
    regime_windows_by_type = {}
    for label, _, _ in REGIME_WINDOWS:
        rt = WINDOW_REGIME.get(label, "?")
        regime_windows_by_type.setdefault(rt, []).append(label)

    print(f"\n{'Factor':<15}", end="")
    for rt in regime_types:
        print(f"  {rt:<10}", end="")
    print()
    print("-" * 60)

    regime_avg_rho = {}  # factor → regime_type → avg_rho
    for factor in factors:
        regime_avg_rho[factor] = {}
        print(f"{factor:<15}", end="")
        for rt in regime_types:
            windows = regime_windows_by_type.get(rt, [])
            rhos = [all_rho[factor][w][0] for w in windows if all_rho[factor].get(w, (None,))[0] is not None]
            if rhos:
                avg = sum(rhos) / len(rhos)
                regime_avg_rho[factor][rt] = avg
                sym = _correlation_symbol(avg, 1.0)  # p-value not meaningful for avg
                print(f"  {avg:>+7.3f} {sym:<3}", end="")
            else:
                regime_avg_rho[factor][rt] = None
                print(f"  {'N/A':>12}", end="")
        print()

    # ─────────────────────────────────────────────────────────────────────────
    # 5. REGIME-SPECIFIC WEIGHT RECOMMENDATIONS
    # ─────────────────────────────────────────────────────────────────────────
    print(f"\n{'='*80}")
    print("  RECOMMENDED WEIGHTS BASED ON EMPIRICAL RESULTS")
    print("=" * 80)

    def _rho_to_weight(rho):
        if rho is None:
            return 0.1
        if rho > 0.3:
            return 1.0
        elif rho > 0.15:
            return 0.8
        elif rho > 0.05:
            return 0.5
        elif rho > -0.05:
            return 0.2
        elif rho > -0.15:
            return 0.1
        else:
            return 0.05

    print()
    for rt in regime_types:
        windows = regime_windows_by_type.get(rt, [])
        print(f"  {rt} regime ({len(windows)} windows):")
        w_dict = {}
        for factor in factors:
            avg = regime_avg_rho[factor].get(rt)
            w = _rho_to_weight(avg)
            w_dict[factor] = w
            bar = "█" * int(w * 10) + "░" * (10 - int(w * 10))
            rho_str = f"{avg:+.3f}" if avg is not None else "  N/A"
            print(f"    {factor:<12} {w:.2f}  {bar}  ρ={rho_str}")

        # Print as Python dict
        print(f"    → REGIME_WEIGHTS[\"{rt}\"] = {{", end="")
        items = [f'"{f}": {w_dict[f]}' for f in factors]
        print(", ".join(items) + "}")
        print()

    # ─────────────────────────────────────────────────────────────────────────
    # 6. KEY INSIGHT
    # ─────────────────────────────────────────────────────────────────────────
    print("=" * 80)
    print("  KEY INSIGHTS")
    print("=" * 80)

    n_available = {label: sum(1 for r in results if r[label] is not None) for label, _, _ in REGIME_WINDOWS}

    print(f"\n  Data coverage:")
    for label, _, _ in REGIME_WINDOWS:
        n = n_available[label]
        pct = n / len(results) * 100
        bar = "█" * int(pct / 5) + "░" * (20 - int(pct / 5))
        print(f"    {label:<22} {bar} {n:>3}/{len(results)} ({pct:.0f}%)")

    print(f"\n  Which factors are MOST CONSISTENT across all regimes?")
    for factor in factors:
        all_vals = [all_rho[factor][label][0] for label, _, _ in REGIME_WINDOWS
                    if all_rho[factor].get(label, (None,))[0] is not None]
        if all_vals:
            avg = sum(all_vals) / len(all_vals)
            min_v = min(all_vals)
            max_v = max(all_vals)
            stable = all(v > 0 for v in all_vals) or all(v < 0 for v in all_vals)
            print(f"    {factor:<12}  avg={avg:+.3f}  range=[{min_v:+.3f}, {max_v:+.3f}]  {'STABLE' if stable else 'MIXED'}")

    print(f"\n  Current regime: {regime}")
    print(f"  → Use REGIME_WEIGHTS[\"{regime}\"] weights in composite.py")
    print(f"\n  Re-run when: SPX crosses 200 SMA, major Fed shift, or quarterly")
    print(f"  Command: python3 -c 'from lvs.regime_study import run_regime_study; run_regime_study()'")
    print()

    return {
        "regime": regime,
        "regime_details": regime_details,
        "correlations": all_rho,
        "regime_avg": regime_avg_rho,
        "sample_size": len(results),
        "windows_tested": len(REGIME_WINDOWS),
    }


if __name__ == "__main__":
    run_regime_study(sample_size=60)
