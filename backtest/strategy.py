"""Honest portfolio-level backtest engine.

For each historical downturn:
1. Reconstruct point-in-time fundamental data
2. Score all stocks using LVS composite AS OF that date
3. Pick top 10 by SCORE (not by future return)
4. Hold 12 months, measure actual return
5. Compare to SPX return
"""

import yfinance as yf
import pandas as pd
import numpy as np
import time
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from scipy import stats

# Allow `python3 backtest/strategy.py` as well as `python3 -m backtest.strategy`
if __name__ == "__main__" and __package__ is None:
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lvs.universe import get_universe
# EDGAR-first historical data: full XBRL history with exact filing dates,
# falls back to yfinance for non-US issuers and price snapshots.
from lvs.historical_edgar import get_stock_data_as_of
from lvs.composite import score_stock


def _yf_retry(func, retries=2, delay=10):
    for i in range(retries):
        try:
            return func()
        except Exception as e:
            if "Rate" in str(e) or "429" in str(e) or "Too Many" in str(e):
                wait = delay * (i + 1)
                print(f"  Rate limited, waiting {wait}s...")
                time.sleep(wait)
            else:
                raise
    return func()


def get_spx_stress_periods(threshold=-7.0, min_gap_days=90):
    """Identify periods where SPX dropped >threshold% from 252-day high."""
    spx = yf.Ticker("^GSPC")
    hist = _yf_retry(lambda: spx.history(period="10y"))
    if hist.empty:
        return []

    close = hist["Close"]
    rolling_high = close.rolling(252).max()
    drawdown = (close - rolling_high) / rolling_high * 100

    stress_starts = []
    prev_end = None
    for date, stressed in (drawdown <= threshold).items():
        if stressed:
            if prev_end is None or (date - prev_end).days > min_gap_days:
                stress_starts.append({
                    "date": date.to_pydatetime().replace(tzinfo=None),
                    "spx_price": float(close.loc[date]),
                    "drawdown": float(drawdown.loc[date]),
                })
                prev_end = date
            else:
                prev_end = date

    return stress_starts


def get_forward_return(ticker, entry_date, hold_months=12):
    """Get actual realized return for a stock from entry_date."""
    try:
        start = (entry_date - timedelta(days=5)).strftime("%Y-%m-%d")
        end = (entry_date + timedelta(days=hold_months * 31 + 10)).strftime("%Y-%m-%d")
        hist = yf.Ticker(ticker).history(start=start, end=end)
        if hist.empty or len(hist) < 10:
            return None, None, None

        close = hist["Close"]
        # Find entry: closest bar to entry_date
        entry_ts = pd.Timestamp(entry_date).tz_localize(close.index.tz) if close.index.tz else pd.Timestamp(entry_date)
        entry_idx = close.index.searchsorted(entry_ts)
        entry_idx = min(entry_idx, len(close) - 1)
        entry_price = float(close.iloc[entry_idx])

        # Find exit: ~12 months later
        target_exit = entry_date + timedelta(days=hold_months * 30)
        exit_ts = pd.Timestamp(target_exit).tz_localize(close.index.tz) if close.index.tz else pd.Timestamp(target_exit)
        exit_idx = close.index.searchsorted(exit_ts)
        exit_idx = min(exit_idx, len(close) - 1)
        exit_price = float(close.iloc[exit_idx])

        if entry_price <= 0:
            return None, None, None

        ret = (exit_price - entry_price) / entry_price * 100
        return round(ret, 2), round(entry_price, 2), round(exit_price, 2)
    except Exception as e:
        return None, None, None


def _diversify(scored_stocks, max_per_sector=3, top_n=10):
    """Apply sector cap to top picks."""
    sector_count = {}
    selected = []
    for stock in scored_stocks:
        if len(selected) >= top_n:
            break
        sector = stock.get("sector", "Unknown")
        count = sector_count.get(sector, 0)
        if count < max_per_sector:
            selected.append(stock)
            sector_count[sector] = count + 1
    return selected


def run_backtest(investment=10000, hold_months=12, top_n=10, max_per_sector=3,
                 stress_threshold=-7.0, max_workers=5,
                 min_date=None, max_date=None):
    """Run the HONEST portfolio backtest.

    At each stress period:
    1. Score stocks using point-in-time data (get_stock_data_as_of)
    2. Pick top N by composite score
    3. Apply sector diversification
    4. Measure forward returns
    5. Calculate conviction-weighted AND equal-weight returns

    min_date / max_date: optional datetime objects to restrict the cohort window.
    Useful to stay within the yfinance ~12-month complete-data ceiling.
    """
    print("Finding stress periods...")
    stress_periods = get_spx_stress_periods(stress_threshold)
    if min_date is not None:
        stress_periods = [p for p in stress_periods if p["date"] >= min_date]
    if max_date is not None:
        stress_periods = [p for p in stress_periods if p["date"] <= max_date]
    print(f"Found {len(stress_periods)} stress periods in window\n")

    universe = get_universe()
    results = []

    for i, period in enumerate(stress_periods):
        entry_date = period["date"]
        entry_str = entry_date.strftime("%Y-%m-%d")
        print(f"[{i+1}/{len(stress_periods)}] {entry_str} (SPX dd: {period['drawdown']:.1f}%)")

        # Step 1: Score all stocks AS OF entry_date
        print(f"  Scoring {len(universe)} stocks with point-in-time data...")
        scored = []
        errors = 0

        def score_at_date(ticker):
            data = get_stock_data_as_of(ticker, entry_date)
            if not data.get("valid"):
                return None
            return score_stock(data)

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(score_at_date, t): t for t in universe}
            for future in as_completed(futures):
                try:
                    result = future.result()
                    if result and result.get("valid"):
                        scored.append(result)
                    else:
                        errors += 1
                except Exception:
                    errors += 1

        print(f"  {len(scored)} scored, {errors} errors")

        # Step 2: Sort by COMPOSITE SCORE (not by return!)
        scored.sort(key=lambda x: x.get("composite", 0), reverse=True)

        # Step 3: Apply sector diversification
        top = _diversify(scored, max_per_sector, top_n)

        if not top:
            print(f"  No stocks scored — skipping")
            continue

        # Step 4: Get FORWARD returns for the picks
        print(f"  Getting 12-month forward returns for top {len(top)}...")
        picks = []
        for stock in top:
            ret, ep, xp = get_forward_return(stock["ticker"], entry_date, hold_months)
            picks.append({
                "ticker": stock["ticker"],
                "composite": stock["composite"],
                "signal": stock["signal"],
                "sector": stock.get("sector", "?"),
                "moat_label": stock.get("moat_label", "?"),
                "size_weight": stock.get("size_weight", 1.0),
                "return": ret,  # None if data unavailable — excluded from calcs
                "entry_price": ep,
                "exit_price": xp,
            })

        # Step 5: Calculate portfolio returns
        # Equal weight
        valid_returns = [p["return"] for p in picks if p["return"] is not None]
        eq_avg = sum(valid_returns) / len(valid_returns) if valid_returns else 0
        eq_wins = sum(1 for r in valid_returns if r > 0)

        # Conviction weighted (only valid returns)
        valid_picks = [p for p in picks if p["return"] is not None]
        total_weight = sum(p["size_weight"] for p in valid_picks)
        if total_weight > 0:
            conv_avg = sum(p["return"] * p["size_weight"] for p in valid_picks) / total_weight
        else:
            conv_avg = eq_avg

        # SPX return
        spx_ret, _, _ = get_forward_return("^GSPC", entry_date, hold_months)
        spx_ret = spx_ret or 0

        # Portfolio values
        eq_value = investment * (1 + eq_avg / 100)
        conv_value = investment * (1 + conv_avg / 100)
        spx_value = investment * (1 + spx_ret / 100)

        # Rank correlation: does higher score predict higher return?
        if len(picks) >= 5:
            scores_list = [p["composite"] for p in picks]
            returns_list = [p["return"] for p in picks]
            spearman, p_val = stats.spearmanr(scores_list, returns_list)
        else:
            spearman, p_val = None, None

        cohort = {
            "period": entry_str,
            "spx_drawdown": round(period["drawdown"], 1),
            "stocks_scored": len(scored),
            "top_n": len(picks),
            # Equal weight
            "eq_return": round(eq_avg, 2),
            "eq_win_rate": round(eq_wins / len(valid_returns) * 100) if valid_returns else 0,
            "eq_value": round(eq_value),
            "eq_profit": round(eq_value - investment),
            # Conviction weighted
            "conv_return": round(conv_avg, 2),
            "conv_value": round(conv_value),
            "conv_profit": round(conv_value - investment),
            # SPX
            "spx_return": round(spx_ret, 2),
            "spx_value": round(spx_value),
            "spx_profit": round(spx_value - investment),
            # Alpha
            "eq_alpha": round(eq_avg - spx_ret, 2),
            "conv_alpha": round(conv_avg - spx_ret, 2),
            # Quality metrics
            "spearman_corr": round(spearman, 3) if spearman is not None else None,
            "spearman_pval": round(p_val, 3) if p_val is not None else None,
            # Picks
            "picks": picks,
            "investment": investment,
        }

        results.append(cohort)

        beat = "YES" if cohort["conv_alpha"] > 0 else "no"
        print(f"  EqWt: {eq_avg:+.1f}% | ConvWt: {conv_avg:+.1f}% | SPX: {spx_ret:+.1f}% | Alpha: {cohort['conv_alpha']:+.1f}% [{beat}]")
        print(f"  Picks: {', '.join(p['ticker'] + '(' + str(p['composite']) + '%)' for p in picks[:5])}")
        if spearman is not None:
            print(f"  Rank correlation: {spearman:.3f} (p={p_val:.3f})")
        print()

    # Summary
    total_eq = sum(c["eq_profit"] for c in results)
    total_conv = sum(c["conv_profit"] for c in results)
    total_spx = sum(c["spx_profit"] for c in results)
    total_invested = len(results) * investment
    beats = sum(1 for c in results if c["conv_alpha"] > 0)

    # Average Spearman
    spearman_vals = [c["spearman_corr"] for c in results if c["spearman_corr"] is not None]
    avg_spearman = sum(spearman_vals) / len(spearman_vals) if spearman_vals else None

    return {
        "cohorts": results,
        "summary": {
            "periods": len(results),
            "total_invested": total_invested,
            "eq_profit": total_eq,
            "conv_profit": total_conv,
            "spx_profit": total_spx,
            "eq_alpha": total_eq - total_spx,
            "conv_alpha": total_conv - total_spx,
            "eq_return_pct": round(total_eq / total_invested * 100, 1) if total_invested else 0,
            "conv_return_pct": round(total_conv / total_invested * 100, 1) if total_invested else 0,
            "spx_return_pct": round(total_spx / total_invested * 100, 1) if total_invested else 0,
            "win_rate": f"{beats}/{len(results)}",
            "win_pct": round(beats / len(results) * 100) if results else 0,
            "avg_spearman": round(avg_spearman, 3) if avg_spearman is not None else None,
        }
    }


if __name__ == "__main__":
    import argparse
    import json
    import os
    from datetime import datetime

    parser = argparse.ArgumentParser(
        description="Honest portfolio-level backtest — scores stocks point-in-time and measures forward returns."
    )
    parser.add_argument("--investment", type=float, default=10000,
                        help="Per-cohort capital (default: 10000)")
    parser.add_argument("--hold-months", type=int, default=12,
                        help="Holding period in months (default: 12)")
    parser.add_argument("--top-n", type=int, default=10,
                        help="Picks per cohort after diversification (default: 10)")
    parser.add_argument("--max-per-sector", type=int, default=3,
                        help="Sector cap (default: 3)")
    parser.add_argument("--stress-threshold", type=float, default=-7.0,
                        help="SPX drawdown %% to trigger a cohort (default: -7)")
    parser.add_argument("--max-workers", type=int, default=5,
                        help="Parallel scoring threads (default: 5)")
    parser.add_argument("--output-dir", default="output/backtests",
                        help="Directory for JSON/MD output (default: output/backtests)")
    parser.add_argument("--min-date", default=None,
                        help="Earliest cohort entry date YYYY-MM-DD (use to stay within the yfinance ~12-month data ceiling)")
    parser.add_argument("--max-date", default=None,
                        help="Latest cohort entry date YYYY-MM-DD")
    args = parser.parse_args()

    min_dt = datetime.strptime(args.min_date, "%Y-%m-%d") if args.min_date else None
    max_dt = datetime.strptime(args.max_date, "%Y-%m-%d") if args.max_date else None

    result = run_backtest(
        investment=args.investment,
        hold_months=args.hold_months,
        top_n=args.top_n,
        max_per_sector=args.max_per_sector,
        stress_threshold=args.stress_threshold,
        max_workers=args.max_workers,
        min_date=min_dt,
        max_date=max_dt,
    )

    os.makedirs(args.output_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = os.path.join(args.output_dir, f"honest_backtest_{stamp}.json")
    with open(json_path, "w") as f:
        json.dump(result, f, indent=2, default=str)

    summary = result["summary"]
    print("\n" + "=" * 70)
    print(f"  HONEST BACKTEST SUMMARY — {summary['periods']} cohorts")
    print("=" * 70)
    print(f"  Equal weight:        {summary['eq_return_pct']:+.1f}% (alpha vs SPX: ${summary['eq_alpha']:+,})")
    print(f"  Conviction weighted: {summary['conv_return_pct']:+.1f}% (alpha vs SPX: ${summary['conv_alpha']:+,})")
    print(f"  SPX benchmark:       {summary['spx_return_pct']:+.1f}%")
    print(f"  Cohort win rate:     {summary['win_rate']} ({summary['win_pct']}%)")
    if summary.get("avg_spearman") is not None:
        print(f"  Avg rank correlation (score→return): {summary['avg_spearman']:.3f}")
    print(f"\n  Full results: {json_path}")
