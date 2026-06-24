#!/usr/bin/env python3
"""LVS v5 — Stock Screener CLI

Usage:
    python scan.py                    # Scan full S&P 500, show top 20
    python scan.py --top 10           # Show top 10 with diversification
    python scan.py --ticker AAPL      # Score a single stock
    python scan.py --sector Technology  # Filter by sector
    python scan.py --save             # Save results to output/scans/
    python scan.py --no-diversify     # Skip sector cap
    python scan.py --threads 20      # More parallel threads (faster)
"""

import argparse
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))

from lvs.scanner import scan, print_results, save_results
from lvs.data import get_stock_data, load_disk_cache, save_disk_cache
from lvs.composite import score_stock


def single_stock(ticker):
    """Score and display a single stock with full dashboard."""
    print(f"\nFetching data for {ticker}...")
    data = get_stock_data(ticker)

    if not data.get("valid"):
        print(f"Error: {data.get('error')}")
        return

    result = score_stock(data)

    print(f"\n{'='*60}")
    print(f"  LVS v5 — {ticker}")
    print(f"{'='*60}")
    print(f"  Composite:  {result['composite']:.1f}%  [{result['signal']}]")
    print(f"  Sector:     {result['sector']}")
    print(f"  Price:      ${result['price']:.2f}")
    print(f"  Moat:       {result['moat_label']} ({result['moat']:.1f}%)")
    print(f"  Size:       {result['size_weight']}x")
    print(f"{'='*60}")

    # Survival
    if result["distressed"]:
        print(f"  *** DISTRESS: {result['distress_reason']} ***")
    else:
        print(f"  Survival:   SOLVENT")
    if result["div_risk"]:
        print(f"  Dividend:   AT RISK")
    print(f"  Trend:      {'OK' if result['trend_ok'] else 'BELOW 200 SMA'}")
    if result["is_knife"]:
        print(f"  WARNING:    FALLING KNIFE")

    print(f"\n  Module Scores:")
    print(f"  {'Relative Value:':<20} {result['relative']:>5.1f}%")
    print(f"  {'Intrinsic Value:':<20} {result['intrinsic']:>5.1f}%")
    print(f"  {'Piotroski:':<20} {result['piotroski']:>5.1f}%")
    print(f"  {'Momentum+RS:':<20} {result['momentum']:>5.1f}%")
    print(f"  {'FCF+Buyback:':<20} {result['quality']:>5.1f}%")
    print(f"  {'Moat Proxy:':<20} {result['moat']:>5.1f}%")

    # Details
    d = result["details"]
    print(f"\n  Key Metrics:")
    iv = d.get("intrinsic", {})
    print(f"    Intrinsic Value: ${iv.get('intrinsic_v', 'N/A')}")
    print(f"    Margin of Safety: {iv.get('margin_of_safety', 'N/A')}%")

    p = d.get("piotroski", {})
    print(f"    Piotroski F-Score: {p.get('f_score')}/9 {p.get('f_direction', '')}")

    m = d.get("momentum", {})
    print(f"    EPS Growth: {m.get('eps_growth', 'N/A')}%")
    print(f"    Rev Growth: {m.get('rev_growth', 'N/A')}%")
    print(f"    Rel Strength: {m.get('rel_strength', 'N/A')}% vs sector")

    q = d.get("quality", {})
    print(f"    FCF Yield: {q.get('fcf_yield', 'N/A')}%")
    print(f"    Buyback Yield: {q.get('buyback_yield', 'N/A')}%")
    print(f"    Shareholder Yield: {q.get('total_shareholder_yield', 'N/A')}%")

    print(f"    Accrual Quality: {result.get('accrual_quality', 'N/A')}")

    mo = d.get("moat", {})
    print(f"    GM Stability: {mo.get('gm_stability', 'N/A')}")
    print(f"    Rev Consistency: {mo.get('rev_consistency', 'N/A')}%")
    print(f"    ROE Persistence: {mo.get('roe_persistence', 'N/A')}%")

    dist = d.get("distress", {})
    print(f"    Interest Coverage: {dist.get('int_coverage', 'N/A')}x")
    print(f"    Net Debt/EBITDA: {dist.get('nd_ebitda', 'N/A')}x")

    print(f"\n  Survival first. Value second. Moats always.")
    print(f"{'='*60}\n")


def main():
    parser = argparse.ArgumentParser(description="LVS v5 Stock Screener")
    parser.add_argument("--ticker", "-t", help="Score a single stock")
    parser.add_argument("--top", type=int, default=20, help="Number of top results (default 20)")
    parser.add_argument("--sector", help="Filter by sector")
    parser.add_argument("--save", action="store_true", help="Save results to file")
    parser.add_argument("--no-diversify", action="store_true", help="Skip sector diversification")
    parser.add_argument("--threads", type=int, default=10, help="Parallel threads (default 10)")
    parser.add_argument("--all", action="store_true", help="Show signal distribution")
    parser.add_argument("--enrich", action="store_true", help="Enrich top picks with Alpha Vantage data")
    parser.add_argument("--profile", help="Investor profile: GRAHAM, BUFFETT, LYNCH, GREENBLATT, MINERVINI, DIVIDEND, TEMPLETON")
    args = parser.parse_args()

    # Load today's disk cache — avoids re-fetching already-downloaded tickers
    cached = load_disk_cache()
    if cached:
        print(f"  Cache: loaded {cached} tickers from disk (no Yahoo calls needed for these)")

    if args.ticker:
        single_stock(args.ticker.upper())
        if args.enrich:
            from lvs.alphavantage import enrich_stock
            print("\nAlpha Vantage Enrichment:")
            av = enrich_stock(args.ticker.upper())
            for k, v in av.items():
                if k != "ticker" and v is not None:
                    print(f"  {k}: {v}")
        return

    result = scan(
        max_workers=args.threads,
        top_n=args.top,
        diversify=not args.no_diversify,
        investor_type=args.profile.upper() if args.profile else None,
    )

    if args.sector:
        result["top"] = [s for s in result["all"] if args.sector.lower() in s.get("sector", "").lower()][:args.top]

    print_results(result, show_all=args.all)

    if args.enrich:
        from lvs.alphavantage import enrich_top_picks, print_enriched
        print("\nEnriching top picks with Alpha Vantage...")
        enriched = enrich_top_picks(result["top"][:10])
        print_enriched(enriched)

    if args.save:
        save_results(result)

    # Persist everything fetched this run to disk
    saved = save_disk_cache()
    if saved:
        print(f"  Cache: saved {saved} tickers to disk")


if __name__ == "__main__":
    main()
