"""Enhanced backtest reports with conviction weighting and rank correlation."""

import json
import os
from datetime import datetime


def print_report(result):
    s = result["summary"]
    cohorts = result["cohorts"]

    print(f"\n{'='*90}")
    print(f"  LVS v5 HONEST PORTFOLIO BACKTEST")
    print(f"  {s['periods']} downturns | ${s['total_invested']:,} invested | 12-month hold")
    print(f"  Scored by COMPOSITE (not future return) | Point-in-time fundamentals")
    print(f"{'='*90}\n")

    print(f"  {'':35} {'Equal Wt':>12} {'Conviction':>12} {'SPX':>12}")
    print(f"  {'Profit':35} ${s['eq_profit']:>+10,} ${s['conv_profit']:>+10,} ${s['spx_profit']:>+10,}")
    print(f"  {'Return':35} {s['eq_return_pct']:>+10.1f}% {s['conv_return_pct']:>+10.1f}% {s['spx_return_pct']:>+10.1f}%")
    print(f"  {'Alpha vs SPX':35} ${s['eq_alpha']:>+10,} ${s['conv_alpha']:>+10,}")
    print(f"  {'Win rate':35} {s['win_rate']}")
    if s.get("avg_spearman") is not None:
        print(f"  {'Avg rank correlation (Spearman)':35} {s['avg_spearman']:>+.3f}")
    print()

    # Per cohort
    print(f"{'#':>3} {'Period':<12} {'Scored':>6} {'EqWt':>7} {'ConvWt':>7} {'SPX':>7} {'Alpha':>7} {'$10K→':>7} {'Beat':>5} {'Rho':>6} Top Picks (by score)")
    print("-" * 120)

    for i, c in enumerate(cohorts, 1):
        beat = "YES" if c["conv_alpha"] > 0 else "no"
        rho = f"{c['spearman_corr']:+.2f}" if c.get("spearman_corr") is not None else "N/A"
        picks_str = ", ".join(f"{p['ticker']}({p['return']:+.0f}%)" for p in c["picks"][:4])

        print(f"{i:>3} {c['period']:<12} {c['stocks_scored']:>6} "
              f"{c['eq_return']:>+6.1f}% {c['conv_return']:>+6.1f}% "
              f"{c['spx_return']:>+6.1f}% {c['conv_alpha']:>+6.1f}% "
              f"${c['conv_value']:>6,} {beat:>5} {rho:>6} {picks_str}")

    # Quintile analysis if we have enough data
    all_picks = []
    for c in cohorts:
        for p in c["picks"]:
            all_picks.append(p)

    if len(all_picks) >= 20:
        print(f"\n  Score-Return Rank Correlation Interpretation:")
        avg_rho = s.get("avg_spearman")
        if avg_rho is not None:
            if avg_rho > 0.2:
                print(f"  Spearman {avg_rho:+.3f} → STRONG: Higher scores predict higher returns")
            elif avg_rho > 0.05:
                print(f"  Spearman {avg_rho:+.3f} → MODERATE: Scores have some predictive value")
            elif avg_rho > -0.05:
                print(f"  Spearman {avg_rho:+.3f} → NEUTRAL: Scores don't predict return ranking")
            else:
                print(f"  Spearman {avg_rho:+.3f} → NEGATIVE: Higher scores predict LOWER returns (!)")

    print(f"\n  This backtest uses point-in-time data with 45-day filing lag.")
    print(f"  Stocks were selected by composite SCORE, not future return.")
    print(f"  Survival first. Value second. Moats always.")
    print(f"{'='*90}\n")


def save_report(result, output_dir="output/backtests"):
    os.makedirs(output_dir, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    json_path = os.path.join(output_dir, f"honest_backtest_{ts}.json")
    with open(json_path, "w") as f:
        json.dump(result, f, indent=2, default=str)

    md_path = os.path.join(output_dir, f"honest_backtest_{ts}.md")
    s = result["summary"]
    with open(md_path, "w") as f:
        f.write(f"# LVS v5 Honest Portfolio Backtest\n\n")
        f.write(f"**{s['periods']} downturns | ${s['total_invested']:,} invested**\n")
        f.write(f"**Scored by composite, point-in-time data, 45-day filing lag**\n\n")

        f.write(f"| Metric | Equal Wt | Conviction Wt | SPX |\n")
        f.write(f"|--------|----------|---------------|-----|\n")
        f.write(f"| Profit | ${s['eq_profit']:+,} | ${s['conv_profit']:+,} | ${s['spx_profit']:+,} |\n")
        f.write(f"| Return | {s['eq_return_pct']:+.1f}% | {s['conv_return_pct']:+.1f}% | {s['spx_return_pct']:+.1f}% |\n")
        f.write(f"| Win rate | — | {s['win_rate']} | — |\n")
        if s.get("avg_spearman") is not None:
            f.write(f"| Rank correlation | — | {s['avg_spearman']:+.3f} | — |\n")

        f.write(f"\n## Per-Downturn Results\n\n")
        f.write(f"| # | Period | EqWt | ConvWt | SPX | Alpha | Picks |\n")
        f.write(f"|---|--------|------|--------|-----|-------|-------|\n")
        for i, c in enumerate(result["cohorts"], 1):
            picks = ", ".join(f"{p['ticker']}({p['return']:+.0f}%)" for p in c["picks"][:5])
            f.write(f"| {i} | {c['period']} | {c['eq_return']:+.1f}% | {c['conv_return']:+.1f}% | "
                    f"{c['spx_return']:+.1f}% | {c['conv_alpha']:+.1f}% | {picks} |\n")

    print(f"Saved: {json_path}")
    print(f"Saved: {md_path}")
