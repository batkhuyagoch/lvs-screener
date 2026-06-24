#!/usr/bin/env python3
"""LVS v5 — Portfolio Backtest CLI

Usage:
    python backtest.py                        # Full backtest, $10K per downturn
    python backtest.py --investment 10000     # Custom investment amount
    python backtest.py --hold 12             # Hold period in months
    python backtest.py --threshold -10       # SPX stress threshold %
    python backtest.py --save                # Save results to file
    python backtest.py --threads 20          # More parallel threads
"""

import argparse
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))

from backtest.strategy import run_backtest
from backtest.report import print_report, save_report


def main():
    parser = argparse.ArgumentParser(description="LVS v5 Portfolio Backtest")
    parser.add_argument("--investment", type=int, default=10000, help="$ per downturn (default 10000)")
    parser.add_argument("--hold", type=int, default=12, help="Hold period in months (default 12)")
    parser.add_argument("--threshold", type=float, default=-7.0, help="SPX stress threshold %% (default -7)")
    parser.add_argument("--top", type=int, default=10, help="Top N picks per downturn (default 10)")
    parser.add_argument("--save", action="store_true", help="Save results to file")
    parser.add_argument("--threads", type=int, default=10, help="Parallel threads (default 10)")
    args = parser.parse_args()

    print(f"\nLVS v5 Portfolio Backtest")
    print(f"  Investment: ${args.investment:,} per downturn")
    print(f"  Hold period: {args.hold} months")
    print(f"  Stress threshold: SPX {args.threshold}%")
    print(f"  Top picks: {args.top}")
    print()

    result = run_backtest(
        investment=args.investment,
        hold_months=args.hold,
        top_n=args.top,
        stress_threshold=args.threshold,
        max_workers=args.threads,
    )

    print_report(result)

    if args.save:
        save_report(result)


if __name__ == "__main__":
    main()
