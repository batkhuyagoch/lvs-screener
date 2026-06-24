"""Calibrate Kelly inputs from an honest backtest over the yfinance-complete window.

Samples monthly entry dates in the past 12 months, scores the S&P 500 point-in-time,
takes the top N picks, measures forward returns, and reports:
  - overall win rate
  - avg winning return, avg losing return (magnitudes)
  - per composite-decile breakdown

Use the output to refine DEFAULT_WIN_RATE / DEFAULT_AVG_WIN / DEFAULT_AVG_LOSS in
lvs/position_sizing.py, or to set score-band-specific inputs.
"""

import os
import sys
import json
import statistics
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lvs.universe import get_universe
# EDGAR-first: unlocks 5+ years of honest historical scoring.
from lvs.historical_edgar import get_stock_data_as_of
from lvs.composite import score_stock
from backtest.strategy import get_forward_return, _diversify


def monthly_dates(start: datetime, end: datetime) -> list:
    """Return a list of first-of-month entry dates between start and end inclusive."""
    dates = []
    cur = datetime(start.year, start.month, 15)  # mid-month to avoid weekends/holidays
    while cur <= end:
        dates.append(cur)
        # advance one month
        y, m = (cur.year + (cur.month == 12)), (cur.month % 12 + 1)
        cur = datetime(y, m, 15)
    return dates


def score_one(ticker: str, entry_date: datetime):
    d = get_stock_data_as_of(ticker, entry_date)
    if not d.get("valid"):
        return None
    return score_stock(d)


def run_cohort(entry_date: datetime, universe: list, hold_months: int, top_n: int,
               max_per_sector: int, max_workers: int) -> list:
    """Score universe, pick top N by composite, measure forward returns."""
    scored = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(score_one, t, entry_date): t for t in universe}
        for fut in as_completed(futs):
            try:
                r = fut.result()
                if r and r.get("valid") and r.get("composite", 0) > 0:
                    scored.append(r)
            except Exception:
                pass

    scored.sort(key=lambda x: x.get("composite", 0), reverse=True)
    top = _diversify(scored, max_per_sector=max_per_sector, top_n=top_n)

    picks = []
    for s in top:
        ret, ep, xp = get_forward_return(s["ticker"], entry_date, hold_months)
        if ret is None:
            continue
        picks.append({
            "ticker":    s["ticker"],
            "composite": s["composite"],
            "sector":    s.get("sector", "?"),
            "return":    ret,
            "entry_date": entry_date.strftime("%Y-%m-%d"),
        })
    return picks


def summarize(picks: list) -> dict:
    if not picks:
        return {"n": 0}
    returns = [p["return"] for p in picks]
    wins = [r for r in returns if r > 0]
    losses = [-r for r in returns if r < 0]  # magnitudes

    def deciles(picks):
        buckets = {i: [] for i in range(5)}  # 5 bands of 20% each
        for p in picks:
            band = min(int(p["composite"] / 20), 4)
            buckets[band].append(p["return"])
        out = {}
        for band, rets in buckets.items():
            lo, hi = band * 20, (band + 1) * 20
            if rets:
                w = [r for r in rets if r > 0]
                l = [-r for r in rets if r < 0]
                out[f"{lo}-{hi}"] = {
                    "n":         len(rets),
                    "win_rate":  round(len(w) / len(rets), 3),
                    "avg_ret":   round(statistics.mean(rets), 2),
                    "avg_win":   round(statistics.mean(w), 2) if w else None,
                    "avg_loss":  round(statistics.mean(l), 2) if l else None,
                }
        return out

    return {
        "n":         len(picks),
        "avg_ret":   round(statistics.mean(returns), 2),
        "median":    round(statistics.median(returns), 2),
        "win_rate":  round(len(wins) / len(picks), 3),
        "avg_win":   round(statistics.mean(wins), 2) if wins else None,
        "avg_loss":  round(statistics.mean(losses), 2) if losses else None,
        "best":      round(max(returns), 2),
        "worst":     round(min(returns), 2),
        "by_band":   deciles(picks),
    }


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--start", default=None, help="First entry date YYYY-MM-DD (default: today - 12mo)")
    p.add_argument("--end", default=None, help="Last entry date YYYY-MM-DD (default: today - hold_months)")
    p.add_argument("--hold-months", type=int, default=6)
    p.add_argument("--top-n", type=int, default=10)
    p.add_argument("--max-per-sector", type=int, default=3)
    p.add_argument("--max-workers", type=int, default=8)
    p.add_argument("--universe-limit", type=int, default=None,
                   help="Cap universe size for faster runs (default: full S&P 500)")
    args = p.parse_args()

    today = datetime.now()
    start = datetime.strptime(args.start, "%Y-%m-%d") if args.start else today - timedelta(days=365)
    end = datetime.strptime(args.end, "%Y-%m-%d") if args.end else today - timedelta(days=args.hold_months * 30)

    dates = monthly_dates(start, end)
    universe = get_universe()
    if args.universe_limit:
        universe = universe[:args.universe_limit]
    print(f"Calibrating over {len(dates)} monthly cohorts × universe of {len(universe)} tickers")
    print(f"Window: {dates[0].strftime('%Y-%m-%d')} → {dates[-1].strftime('%Y-%m-%d')}, hold={args.hold_months}mo\n")

    all_picks = []
    for i, d in enumerate(dates, 1):
        print(f"[{i}/{len(dates)}] {d.strftime('%Y-%m-%d')}", flush=True)
        picks = run_cohort(d, universe, args.hold_months, args.top_n,
                           args.max_per_sector, args.max_workers)
        print(f"  picks: {len(picks)} | "
              f"avg ret: {statistics.mean([p['return'] for p in picks]):+.1f}%" if picks else "  no picks")
        all_picks.extend(picks)

    summary = summarize(all_picks)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs("output/backtests", exist_ok=True)
    path = f"output/backtests/kelly_calibration_{stamp}.json"
    with open(path, "w") as f:
        json.dump({"summary": summary, "picks": all_picks}, f, indent=2)

    print("\n" + "=" * 70)
    print("  KELLY CALIBRATION SUMMARY")
    print("=" * 70)
    print(f"  Sample size:   {summary['n']} pick-events across {len(dates)} cohorts")
    if summary["n"] > 0:
        print(f"  Win rate:      {summary['win_rate']:.1%}")
        print(f"  Avg win:       +{summary['avg_win']:.2f}%")
        print(f"  Avg loss:      -{summary['avg_loss']:.2f}%")
        print(f"  Avg return:    {summary['avg_ret']:+.2f}% (median {summary['median']:+.2f}%)")
        print(f"  Best/worst:    {summary['best']:+.1f}% / {summary['worst']:+.1f}%")
        print("\n  By composite band:")
        for band, stats in summary["by_band"].items():
            print(f"    {band:>8}: n={stats['n']:3d}  win_rate={stats['win_rate']:.2f}  avg_ret={stats['avg_ret']:+.2f}%")
    print(f"\n  Full output: {path}")
