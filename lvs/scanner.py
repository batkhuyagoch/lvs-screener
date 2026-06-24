"""Full S&P 500 scanner with parallel data fetching and sector diversification."""

import json
import os
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

from .data import get_stock_data
from .composite import score_stock
from .universe import get_universe


def scan(tickers=None, max_workers=10, top_n=20, diversify=True, max_per_sector=3,
         investor_type=None, regime_blend=0.3):
    """Scan stocks and return ranked results.

    Args:
        tickers: List of tickers (default: S&P 500)
        max_workers: Parallel threads for data fetching
        top_n: Number of top results to return
        diversify: Apply sector diversification cap
        max_per_sector: Max stocks per sector in final list
        investor_type: "GRAHAM", "BUFFETT", "LYNCH", "GREENBLATT",
                       "MINERVINI", "DIVIDEND", "TEMPLETON" — or None for regime-adaptive
        regime_blend: 0.0 = pure investor style, 0.3 = default blend with regime
    """
    if tickers is None:
        tickers = get_universe()

    if investor_type:
        print(f"Scanning {len(tickers)} stocks | style: {investor_type} | threads: {max_workers}")
    else:
        print(f"Scanning {len(tickers)} stocks | style: regime-adaptive | threads: {max_workers}")

    # Parallel data fetch + scoring
    results = []
    errors = []
    completed = 0

    def process(ticker):
        data = get_stock_data(ticker)
        return score_stock(data, investor_type=investor_type, regime_blend=regime_blend)

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(process, t): t for t in tickers}
        for future in as_completed(futures):
            ticker = futures[future]
            completed += 1
            if completed % 50 == 0:
                print(f"  {completed}/{len(tickers)}...")
            try:
                result = future.result()
                if result.get("valid"):
                    results.append(result)
                else:
                    errors.append(result)
            except Exception as e:
                errors.append({"ticker": ticker, "error": str(e)})

    # Sort by composite score
    results.sort(key=lambda x: x.get("composite", 0), reverse=True)

    # Apply sector diversification
    if diversify:
        diversified = _diversify(results, max_per_sector, top_n)
    else:
        diversified = results[:top_n]

    return {
        "timestamp": datetime.now().isoformat(),
        "scanned": len(tickers),
        "valid": len(results),
        "errors": len(errors),
        "investor_type": investor_type,
        "top": diversified,
        "all": results,
    }


def _diversify(results, max_per_sector, portfolio_size):
    """Apply sector cap to top picks."""
    sector_count = {}
    selected = []
    for stock in results:
        if len(selected) >= portfolio_size:
            break
        sector = stock.get("sector", "Unknown")
        count = sector_count.get(sector, 0)
        if count < max_per_sector:
            selected.append(stock)
            sector_count[sector] = count + 1
    return selected


def print_results(scan_result, show_all=False):
    """Pretty-print scan results."""
    top = scan_result["top"]
    ts = scan_result["timestamp"]
    investor_type = scan_result.get("investor_type")

    # Get regime from first result
    regime = top[0].get("regime", "UPTREND") if top else "UPTREND"

    print(f"\n{'='*80}")
    print(f"  LVS v5 SCAN — {ts}")
    if investor_type:
        from .investor_profiles import INVESTOR_PROFILES
        profile = INVESTOR_PROFILES.get(investor_type, {})
        print(f"  Style: {investor_type} ({profile.get('name', '')} — {profile.get('style', '')})")
        print(f"  Regime: {regime} | Profile blend active")
    else:
        print(f"  Style: Regime-adaptive | Current regime: {regime}")
    print(f"  {scan_result['valid']}/{scan_result['scanned']} stocks scored | {scan_result['errors']} errors")
    print(f"{'='*80}\n")

    print(f"{'#':>3} {'Ticker':<7} {'Score':>6} {'Signal':<11} {'Sector':<20} {'Moat':<7} "
          f"{'Piot':>5} {'Mom':>5} {'FCF':>5} {'RS':>6} {'BB%':>5} {'Size':>5} {'Flags'}")
    print("-" * 110)

    for i, s in enumerate(top, 1):
        flags = []
        if s.get("distressed"): flags.append("DIST")
        if s.get("div_risk"): flags.append("DIV")
        if s.get("is_knife"): flags.append("KNIFE")
        flag_str = " ".join(flags) if flags else ""

        rs = s.get("details", {}).get("momentum", {}).get("rel_strength")
        bb = s.get("details", {}).get("quality", {}).get("buyback_yield", 0)

        print(f"{i:>3} {s['ticker']:<7} {s['composite']:>5.1f}% {s['signal']:<11} "
              f"{s.get('sector', '?'):<20} {s.get('moat_label', '?'):<7} "
              f"{s['piotroski']:>5.1f} {s['momentum']:>5.1f} {s['quality']:>5.1f} "
              f"{rs:>5.1f}% " if rs else f"{i:>3} {s['ticker']:<7} {s['composite']:>5.1f}% {s['signal']:<11} "
              f"{s.get('sector', '?'):<20} {s.get('moat_label', '?'):<7} "
              f"{s['piotroski']:>5.1f} {s['momentum']:>5.1f} {s['quality']:>5.1f} "
              f"{'N/A':>6} ",
              end="")
        print(f"{bb:>4.1f}% {s['size_weight']:>4.2f}x {flag_str}")

    if show_all:
        all_results = scan_result["all"]
        buy_count = sum(1 for s in all_results if s["signal"] in ("BUY", "STRONG BUY"))
        hold_count = sum(1 for s in all_results if s["signal"] == "HOLD")
        avoid_count = sum(1 for s in all_results if s["signal"] == "AVOID")
        dist_count = sum(1 for s in all_results if s.get("distressed"))
        print(f"\nSignal distribution: BUY {buy_count} | HOLD {hold_count} | "
              f"AVOID {avoid_count} | DISTRESS {dist_count}")


def save_results(scan_result, output_dir="output/scans"):
    """Save results to JSON and markdown files."""
    os.makedirs(output_dir, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    # JSON
    json_path = os.path.join(output_dir, f"scan_{ts}.json")
    with open(json_path, "w") as f:
        json.dump(scan_result, f, indent=2, default=str)

    # Markdown
    md_path = os.path.join(output_dir, f"scan_{ts}.md")
    with open(md_path, "w") as f:
        f.write(f"# LVS v5 Scan — {scan_result['timestamp']}\n\n")
        f.write(f"Scanned: {scan_result['scanned']} | Valid: {scan_result['valid']} | Errors: {scan_result['errors']}\n\n")
        f.write("| # | Ticker | Score | Signal | Sector | Moat | Piot | Mom | FCF | Size |\n")
        f.write("|---|--------|-------|--------|--------|------|------|-----|-----|------|\n")
        for i, s in enumerate(scan_result["top"], 1):
            f.write(f"| {i} | **{s['ticker']}** | {s['composite']:.1f}% | {s['signal']} | "
                    f"{s.get('sector', '?')} | {s.get('moat_label', '?')} | "
                    f"{s['piotroski']:.0f} | {s['momentum']:.0f} | {s['quality']:.0f} | "
                    f"{s['size_weight']}x |\n")

    print(f"\nSaved: {json_path}")
    print(f"Saved: {md_path}")
