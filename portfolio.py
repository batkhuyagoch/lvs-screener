#!/usr/bin/env python3
"""Portfolio tracker CLI for LVS v5.

Stores positions in portfolio.json and runs exit signals on demand.

Usage:
    python portfolio.py add NVDA --price 115.00 --shares 50 --profile MINERVINI
    python portfolio.py add AAPL --price 195.00 --shares 30 --profile BUFFETT --notes "AI services play"
    python portfolio.py check              # run exit signals on all positions
    python portfolio.py check NVDA         # check one position
    python portfolio.py remove NVDA        # close / remove a position
    python portfolio.py summary            # P&L table
    python portfolio.py list               # show all positions (raw)
"""

import argparse
import json
import os
import sys
from datetime import date, datetime

PORTFOLIO_FILE = os.path.join(os.path.dirname(__file__), "portfolio.json")

# ── Persistence ───────────────────────────────────────────────────────────────

def _load() -> list:
    if not os.path.exists(PORTFOLIO_FILE):
        return []
    with open(PORTFOLIO_FILE) as f:
        data = json.load(f)
    # Support both bare list and {"positions": [...]}
    if isinstance(data, list):
        return data
    return data.get("positions", [])


def _save(positions: list):
    with open(PORTFOLIO_FILE, "w") as f:
        json.dump({"positions": positions}, f, indent=2, default=str)


def _find(positions: list, ticker: str) -> int:
    """Return index of ticker in positions, or -1."""
    ticker = ticker.upper()
    for i, p in enumerate(positions):
        if p["ticker"].upper() == ticker:
            return i
    return -1


# ── Commands ──────────────────────────────────────────────────────────────────

def cmd_add(args):
    ticker = args.ticker.upper()
    positions = _load()

    idx = _find(positions, ticker)
    if idx >= 0:
        print(f"  {ticker} already in portfolio. Use 'remove' first to replace it.")
        sys.exit(1)

    entry = {
        "ticker":       ticker,
        "entry_price":  args.price,
        "entry_date":   args.date or date.today().isoformat(),
        "shares":       args.shares,
        "investor_type": (args.profile.upper() if args.profile else None),
        "peak_price":   args.peak or args.price,
        "notes":        args.notes or "",
    }

    positions.append(entry)
    _save(positions)
    profile_label = entry["investor_type"] or "REGIME-ADAPTIVE"
    print(f"  Added {ticker} @ ${args.price:.2f} × {args.shares} shares  [{profile_label}]")
    print(f"  Entry date: {entry['entry_date']}")
    if args.notes:
        print(f"  Notes: {args.notes}")
    print(f"  Portfolio: {len(positions)} position(s) — {PORTFOLIO_FILE}")


def cmd_remove(args):
    ticker = args.ticker.upper()
    positions = _load()
    idx = _find(positions, ticker)
    if idx < 0:
        print(f"  {ticker} not found in portfolio.")
        sys.exit(1)

    removed = positions.pop(idx)
    _save(positions)
    print(f"  Removed {ticker} (entered {removed.get('entry_date', '?')} @ ${removed.get('entry_price', 0):.2f})")
    print(f"  Portfolio: {len(positions)} position(s) remaining")


def cmd_check(args):
    sys.path.insert(0, os.path.dirname(__file__))
    from lvs.exit_signal import check_portfolio, print_exit_report

    positions = _load()
    if not positions:
        print("  Portfolio is empty. Use 'add' to add positions.")
        return

    # Filter to one ticker if specified
    if args.ticker:
        ticker = args.ticker.upper()
        positions = [p for p in positions if p["ticker"].upper() == ticker]
        if not positions:
            print(f"  {ticker} not found in portfolio.")
            sys.exit(1)

    print(f"  Checking {len(positions)} position(s)...")
    results = check_portfolio(positions)
    print_exit_report(results)

    # Summary line
    hard = sum(1 for r in results if r["signal"] == "HARD_STOP")
    soft = sum(1 for r in results if r["signal"] == "SOFT_SELL")
    reas = sum(1 for r in results if r["signal"] == "REASSESS")
    if hard or soft or reas:
        print(f"  Action needed: {hard} HARD_STOP  {soft} SOFT_SELL  {reas} REASSESS")
    else:
        print("  All positions: HOLD — no exit signals triggered.")


def cmd_summary(args):
    import yfinance as yf

    positions = _load()
    if not positions:
        print("  Portfolio is empty.")
        return

    RESET  = "\033[0m"
    GREEN  = "\033[92m"
    RED    = "\033[91m"
    GREY   = "\033[90m"
    BOLD   = "\033[1m"

    print(f"\n{'='*80}")
    print(f"  PORTFOLIO SUMMARY — {len(positions)} positions  ({date.today()})")
    print(f"{'='*80}\n")
    print(f"  {'Ticker':<8} {'Profile':<12} {'Entry':>8} {'Current':>8} "
          f"{'P&L%':>7} {'Shares':>7} {'Value':>10}  {'Days':>5}  Notes")
    print(f"  {'-'*80}")

    total_cost  = 0.0
    total_value = 0.0

    for p in positions:
        ticker      = p["ticker"]
        entry_price = p.get("entry_price", 0)
        shares      = p.get("shares", 0)
        profile     = p.get("investor_type") or "REGIME"
        entry_date  = p.get("entry_date", "")
        notes       = (p.get("notes") or "")[:30]

        days = 0
        if entry_date:
            try:
                ed = datetime.strptime(entry_date, "%Y-%m-%d").date()
                days = (date.today() - ed).days
            except Exception:
                pass

        # Fetch current price
        current = None
        try:
            current = float(yf.Ticker(ticker).fast_info.last_price)
        except Exception:
            pass

        cost  = entry_price * shares
        value = (current * shares) if current else cost
        pnl   = ((current - entry_price) / entry_price * 100) if current and entry_price else 0

        total_cost  += cost
        total_value += value

        color = GREEN if pnl > 0 else (RED if pnl < 0 else GREY)
        cur_str = f"${current:,.2f}" if current else "N/A"
        print(f"  {ticker:<8} {profile:<12} ${entry_price:>7,.2f} {cur_str:>8} "
              f"{color}{pnl:>+6.1f}%{RESET} {shares:>7} "
              f"${value:>9,.0f}  {days:>4}d  {notes}")

    print(f"  {'-'*80}")
    total_pnl = (total_value - total_cost) / total_cost * 100 if total_cost else 0
    color = GREEN if total_pnl > 0 else (RED if total_pnl < 0 else GREY)
    print(f"  {BOLD}{'TOTAL':<8} {'':12} ${total_cost:>7,.0f} {'':>8} "
          f"{color}{total_pnl:>+6.1f}%{RESET} {'':>7} "
          f"${total_value:>9,.0f}{RESET}")
    print()


def cmd_list(args):
    positions = _load()
    if not positions:
        print("  Portfolio is empty.")
        return
    print(json.dumps({"positions": positions}, indent=2, default=str))


# ── CLI entry point ───────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        prog="portfolio",
        description="LVS Portfolio Tracker — manage positions and check exit signals",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # add
    p_add = sub.add_parser("add", help="Add a position")
    p_add.add_argument("ticker",                   help="Stock symbol (e.g. NVDA)")
    p_add.add_argument("--price",  "-p", type=float, required=True, help="Entry price")
    p_add.add_argument("--shares", "-s", type=float, required=True, help="Number of shares")
    p_add.add_argument("--profile", "-P", default=None,
                       help="Investor profile: GRAHAM BUFFETT LYNCH GREENBLATT MINERVINI DIVIDEND TEMPLETON")
    p_add.add_argument("--date",   "-d", default=None, help="Entry date YYYY-MM-DD (default: today)")
    p_add.add_argument("--peak",          type=float, default=None, help="Highest price since entry")
    p_add.add_argument("--notes",  "-n", default="", help="Free-text notes")

    # remove
    p_rm = sub.add_parser("remove", help="Remove a position")
    p_rm.add_argument("ticker", help="Stock symbol to remove")

    # check
    p_chk = sub.add_parser("check", help="Run exit signals on positions")
    p_chk.add_argument("ticker", nargs="?", default=None,
                        help="Check a single ticker (default: all)")

    # summary
    sub.add_parser("summary", help="Show P&L table for all positions")

    # list
    sub.add_parser("list", help="Print raw portfolio.json")

    args = parser.parse_args()

    dispatch = {
        "add":     cmd_add,
        "remove":  cmd_remove,
        "check":   cmd_check,
        "summary": cmd_summary,
        "list":    cmd_list,
    }
    dispatch[args.command](args)


if __name__ == "__main__":
    main()
