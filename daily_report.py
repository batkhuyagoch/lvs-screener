#!/usr/bin/env python3
"""Daily LVS Tech Report — emails all 8 profile picks + market brief at 9:30am.

Setup:
    1. Get a Gmail App Password: myaccount.google.com/apppasswords
    2. Run: python3 daily_report.py --setup
       (stores credentials in macOS Keychain — never touches disk as plaintext)
    3. Cron is already installed: 28 9 * * 1-5

Usage:
    python3 daily_report.py            # send today's report
    python3 daily_report.py --setup    # store Gmail credentials in Keychain
    python3 daily_report.py --preview  # print HTML to stdout, don't send
"""

import sys
import os
import subprocess
import base64
import smtplib
import logging
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from concurrent.futures import ThreadPoolExecutor, as_completed

logging.getLogger("yfinance").setLevel(logging.CRITICAL)

GMAIL_ACCOUNT = "batkhuyagoch@gmail.com"
TO_EMAIL      = "batkhuyagoch@gmail.com"
KEYCHAIN_SERVICE = "lvs-daily-report"


# ── Credentials — macOS Keychain (never plaintext on disk) ───────────────────

def setup_credentials():
    """Store Gmail app password in macOS Keychain."""
    pwd = input("Gmail App Password (16 chars, no spaces): ").strip().replace(" ", "")
    subprocess.run([
        "security", "add-internet-password",
        "-U",                        # update if exists
        "-a", GMAIL_ACCOUNT,
        "-s", KEYCHAIN_SERVICE,
        "-w", pwd,
    ], check=True)
    print(f"Saved to macOS Keychain under '{KEYCHAIN_SERVICE}' — never stored in a file.")


def load_password():
    """Read Gmail app password from macOS Keychain."""
    try:
        result = subprocess.run([
            "security", "find-internet-password",
            "-a", GMAIL_ACCOUNT,
            "-s", KEYCHAIN_SERVICE,
            "-w",   # output password only
        ], capture_output=True, text=True, check=True)
        return result.stdout.strip()
    except subprocess.CalledProcessError:
        print("No credentials found in Keychain. Run: python3 daily_report.py --setup")
        sys.exit(1)


# ── Market Brief ─────────────────────────────────────────────────────────────

def get_market_brief():
    import yfinance as yf

    today = datetime.now()
    is_monday = today.weekday() == 0
    period_label = "last week" if is_monday else "yesterday"

    symbols = {
        "S&P 500": "^GSPC",
        "Nasdaq 100": "^NDX",
        "VIX": "^VIX",
        "10Y Yield": "^TNX",
        "USD Index": "DX-Y.NYB",
    }

    rows = []
    for name, sym in symbols.items():
        try:
            hist = yf.Ticker(sym).history(period="5d")
            if len(hist) < 2:
                continue
            prev_close = float(hist["Close"].iloc[-2])
            last_close = float(hist["Close"].iloc[-1])
            chg = (last_close - prev_close) / prev_close * 100
            arrow = "▲" if chg >= 0 else "▼"
            color = "#16a34a" if chg >= 0 else "#dc2626"
            rows.append(
                f'<tr><td style="padding:4px 12px 4px 0;color:#6b7280">{name}</td>'
                f'<td style="padding:4px 8px;font-weight:600">{last_close:,.2f}</td>'
                f'<td style="padding:4px 8px;color:{color};font-weight:600">{arrow} {abs(chg):.2f}%</td></tr>'
            )
        except Exception:
            pass

    # Detect regime
    try:
        spx = yf.Ticker("^GSPC").history(period="1y")
        close = spx["Close"]
        current = float(close.iloc[-1])
        sma200 = float(close.rolling(200).mean().iloc[-1])
        mom_20d = (current - float(close.iloc[-20])) / float(close.iloc[-20]) * 100
        hi52 = float(close.tail(252).max())
        drawdown = (current - hi52) / hi52 * 100
        if current < sma200 and mom_20d < 0:
            regime = "DOWNTURN"
            regime_color = "#dc2626"
        elif drawdown < -15:
            regime = "BEAR"
            regime_color = "#7f1d1d"
        elif current < sma200 and mom_20d > 0:
            regime = "RECOVERY"
            regime_color = "#d97706"
        else:
            regime = "UPTREND"
            regime_color = "#16a34a"
    except Exception:
        regime, regime_color = "UPTREND", "#16a34a"

    table_html = f'<table style="border-collapse:collapse;font-size:14px">{"".join(rows)}</table>'

    return table_html, regime, regime_color, period_label


# ── Profile Scans ─────────────────────────────────────────────────────────────

def run_all_scans():
    sys.path.insert(0, os.path.dirname(__file__))
    from lvs.universe import get_universe, get_tech_universe
    from lvs.scanner import scan
    from lvs.investor_profiles import INVESTOR_PROFILES

    sp500 = get_universe()
    tech  = get_tech_universe()
    profiles = list(INVESTOR_PROFILES.keys()) + [None]

    def run_sp500(p):
        r = scan(tickers=sp500, max_workers=8, top_n=10, diversify=True,
                 max_per_sector=3, investor_type=p, regime_blend=0.3)
        return ("sp500", p), r

    def run_tech(p):
        r = scan(tickers=tech, max_workers=6, top_n=10, diversify=False,
                 investor_type=p, regime_blend=0.3)
        return ("tech", p), r

    results = {}
    jobs = [run_sp500, run_tech]
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {}
        for fn in jobs:
            for p in profiles:
                futs[ex.submit(fn, p)] = None
        for fut in as_completed(futs):
            key, r = fut.result()
            results[key] = r

    return results, profiles


# ── HTML Rendering ────────────────────────────────────────────────────────────

def render_sector_leaderboard() -> str:
    """Return an HTML sector leaderboard table (60-day RS vs SPX)."""
    try:
        from lvs.sector_rotation import rank_sectors
        sectors = rank_sectors()
    except Exception:
        return ""

    rows = []
    for r in sectors:
        regime = r["regime"]
        color = {"LEADING": "#16a34a", "LAGGING": "#dc2626"}.get(regime, "#6b7280")
        arrow = "▲" if r["rs"] >= 0 else "▼"
        rows.append(
            f'<tr style="border-bottom:1px solid #f3f4f6">'
            f'<td style="padding:3px 10px 3px 0;color:#374151;font-size:12px">{r["sector"]}</td>'
            f'<td style="padding:3px 8px;color:#9ca3af;font-size:11px">{r["etf"]}</td>'
            f'<td style="padding:3px 8px;font-size:12px;font-weight:600;color:{color}">'
            f'{arrow} {r["rs"]:+.1f}%</td>'
            f'<td style="padding:3px 8px;font-size:11px;color:{color};font-weight:600">{regime}</td>'
            f'</tr>'
        )

    return f'''<div style="margin-left:40px">
      <div style="font-size:11px;color:#9ca3af;text-transform:uppercase;letter-spacing:.06em;
                  margin-bottom:6px">Sector Rotation — 60d RS vs SPX</div>
      <table style="border-collapse:collapse;font-size:12px">{"".join(rows)}</table>
      <div style="font-size:10px;color:#9ca3af;margin-top:4px">
        &#9632; Green = LEADING &nbsp; &#9632; Red = LAGGING &nbsp; Grey = NEUTRAL
      </div>
    </div>'''


SIGNAL_COLORS = {
    "STRONG BUY": "#16a34a",
    "BUY":        "#22c55e",
    "HOLD":       "#d97706",
    "AVOID":      "#dc2626",
    "DISTRESS":   "#7f1d1d",
}

def render_profile_table(label, top, earnings_flags=None, insider_signals=None):
    earnings_flags  = earnings_flags  or {}
    insider_signals = insider_signals or {}
    rows = []
    for i, s in enumerate(top, 1):
        sig = s.get("signal", "")
        sig_color = SIGNAL_COLORS.get(sig, "#6b7280")
        moat = s.get("moat_label", "?")
        ticker = s["ticker"]

        # Earnings badge
        ef = earnings_flags.get(ticker.upper())
        if ef:
            badge_color = "#dc2626" if ef["risk"] == "HIGH" else "#d97706"
            days_label = "today" if ef["days_out"] == 0 else f"+{ef['days_out']}d"
            ef_date = ef["date"]
            earnings_badge = (
                f' <span title="Earnings {ef_date} ({days_label})" '
                f'style="font-size:10px;color:{badge_color};font-weight:700;'
                f'vertical-align:middle">&#9888; ERN</span>'
            )
        else:
            earnings_badge = ""

        # Insider badge
        ins = insider_signals.get(ticker.upper())
        ins_signal = ins["signal"] if ins else "NEUTRAL"
        if ins_signal == "BULLISH":
            buyer_tip = ins.get("biggest_buyer") or "insider"
            net = ins.get("net_shares", 0)
            net_k = f"{net/1000:.0f}k" if abs(net) >= 1000 else str(int(net))
            insider_badge = (
                f' <span title="{buyer_tip} net +{net_k} shares (90d)" '
                f'style="font-size:10px;color:#2563eb;font-weight:700;'
                f'vertical-align:middle">&#9679; INS</span>'
            )
        elif ins_signal == "BEARISH":
            net = ins.get("net_shares", 0)
            net_k = f"{abs(net)/1000:.0f}k" if abs(net) >= 1000 else str(int(abs(net)))
            insider_badge = (
                f' <span title="Insider net -{net_k} shares (90d)" '
                f'style="font-size:10px;color:#dc2626;font-weight:700;'
                f'vertical-align:middle">&#9679; INS</span>'
            )
        else:
            insider_badge = ""

        price = s.get("price")
        price_str = f"${price:,.2f}" if price else "—"
        sec_regime = s.get("sector_regime", "NEUTRAL")
        sec_color = {"LEADING": "#16a34a", "LAGGING": "#dc2626"}.get(sec_regime, "#9ca3af")
        sec_dot = f'<span style="color:{sec_color};font-size:9px" title="Sector: {sec_regime}">&#9632;</span> '

        size_pct = s.get("position_size_pct", 0) or 0
        size_str = f'{size_pct:.1f}%' if size_pct > 0 else '—'
        size_color = "#16a34a" if size_pct >= 3 else ("#6b7280" if size_pct > 0 else "#d1d5db")

        rows.append(
            f'<tr style="border-bottom:1px solid #f3f4f6">'
            f'<td style="padding:5px 8px;color:#9ca3af;font-size:12px">{i}</td>'
            f'<td style="padding:5px 8px;font-weight:700;font-size:14px">'
            f'{sec_dot}{ticker}{earnings_badge}{insider_badge}</td>'
            f'<td style="padding:5px 8px;color:#6b7280;font-size:12px">{price_str}</td>'
            f'<td style="padding:5px 8px;font-weight:600">{s["composite"]:.1f}%</td>'
            f'<td style="padding:5px 8px;color:{size_color};font-size:12px;font-weight:600">{size_str}</td>'
            f'<td style="padding:5px 8px;color:{sig_color};font-size:12px;font-weight:600">{sig}</td>'
            f'<td style="padding:5px 8px;color:#6b7280;font-size:12px">{moat}</td>'
            f'<td style="padding:5px 8px;font-size:12px">{s["piotroski"]:.0f}</td>'
            f'<td style="padding:5px 8px;font-size:12px">{s["momentum"]:.0f}</td>'
            f'<td style="padding:5px 8px;font-size:12px">{s["quality"]:.0f}</td>'
            f'</tr>'
        )
    return f'''
    <div style="margin-bottom:28px">
      <h3 style="margin:0 0 8px;font-size:15px;color:#1f2937;border-bottom:2px solid #e5e7eb;padding-bottom:4px">{label}</h3>
      <table style="width:100%;border-collapse:collapse;font-size:13px">
        <thead>
          <tr style="background:#f9fafb;color:#6b7280;font-size:11px;text-transform:uppercase">
            <th style="padding:5px 8px;text-align:left">#</th>
            <th style="padding:5px 8px;text-align:left">Ticker</th>
            <th style="padding:5px 8px;text-align:left">Price</th>
            <th style="padding:5px 8px;text-align:left">Score</th>
            <th style="padding:5px 8px;text-align:left">Size</th>
            <th style="padding:5px 8px;text-align:left">Signal</th>
            <th style="padding:5px 8px;text-align:left">Moat</th>
            <th style="padding:5px 8px;text-align:left">Piot</th>
            <th style="padding:5px 8px;text-align:left">Mom</th>
            <th style="padding:5px 8px;text-align:left">FCF</th>
          </tr>
        </thead>
        <tbody>{"".join(rows)}</tbody>
      </table>
    </div>'''


def _render_exit_alerts(exit_results: list) -> str:
    if not exit_results:
        return ""
    SIG_COLOR = {
        "HARD_STOP": "#dc2626", "SOFT_SELL": "#d97706",
        "REASSESS": "#2563eb",  "HOLD": "#16a34a", "ERROR": "#9ca3af",
    }
    rows = []
    for r in exit_results:
        sig = r.get("signal", "HOLD")
        if sig == "HOLD":
            continue
        color = SIG_COLOR.get(sig, "#6b7280")
        pnl = r.get("gain_loss_pct", 0)
        pnl_str = f"{pnl:+.1f}%" if pnl else "—"
        pnl_color = "#16a34a" if pnl >= 0 else "#dc2626"
        rows.append(
            f'<tr style="border-bottom:1px solid #fef2f2">'
            f'<td style="padding:6px 10px;font-weight:700">{r["ticker"]}</td>'
            f'<td style="padding:6px 10px;color:{color};font-weight:700">{sig}</td>'
            f'<td style="padding:6px 10px;color:{pnl_color}">{pnl_str}</td>'
            f'<td style="padding:6px 10px">{r.get("days_held",0)}d</td>'
            f'<td style="padding:6px 10px;color:#6b7280;font-size:12px">{r.get("primary_reason","")[:70]}</td>'
            f'</tr>'
        )
    if not rows:
        return ""
    return f"""
  <div style="padding:20px 32px;background:#fff5f5;border-bottom:3px solid #dc2626">
    <div style="font-size:13px;font-weight:700;color:#dc2626;text-transform:uppercase;
                letter-spacing:.06em;margin-bottom:12px">⚠ Exit Alerts — Portfolio</div>
    <table style="width:100%;border-collapse:collapse;font-size:13px">
      <thead>
        <tr style="background:#fee2e2;color:#7f1d1d;font-size:11px;text-transform:uppercase">
          <th style="padding:5px 10px;text-align:left">Ticker</th>
          <th style="padding:5px 10px;text-align:left">Signal</th>
          <th style="padding:5px 10px;text-align:left">P&amp;L</th>
          <th style="padding:5px 10px;text-align:left">Held</th>
          <th style="padding:5px 10px;text-align:left">Reason</th>
        </tr>
      </thead>
      <tbody>{"".join(rows)}</tbody>
    </table>
  </div>"""


def render_section(title, universe_key, scan_results, profiles,
                   earnings_flags=None, insider_signals=None):
    from lvs.investor_profiles import INVESTOR_PROFILES as IP
    blocks = []
    for p in profiles:
        r = scan_results.get((universe_key, p))
        if not r or not r.get("top"):
            continue
        label_key = p or "REGIME"
        name = IP.get(p, {}).get("name", "Regime-Adaptive") if p else "Regime-Adaptive"
        blocks.append(render_profile_table(
            f"{label_key} — {name}", r["top"], earnings_flags, insider_signals,
        ))
    left  = "".join(blocks[::2])
    right = "".join(blocks[1::2])
    return f"""
  <div style="padding:24px 32px">
    <div style="font-size:13px;font-weight:700;color:#111827;text-transform:uppercase;
                letter-spacing:.06em;margin-bottom:16px;padding-bottom:8px;
                border-bottom:3px solid #111827">{title}</div>
    <table style="width:100%;border-collapse:collapse">
      <tr style="vertical-align:top">
        <td style="width:50%;padding-right:16px">{left}</td>
        <td style="width:50%;padding-left:16px">{right}</td>
      </tr>
    </table>
  </div>"""


def build_html(market_table, regime, regime_color, period_label, scan_results, profiles,
               exit_alerts_html="", earnings_flags=None, insider_signals=None):
    date_str = datetime.now().strftime("%A, %B %-d %Y")
    ts = datetime.now().strftime("%H:%M")
    sector_leaderboard = render_sector_leaderboard()

    sp500_section = render_section("S&P 500 — All Profiles", "sp500", scan_results, profiles,
                                   earnings_flags, insider_signals)
    tech_section  = render_section("Tech Universe — All Profiles", "tech",  scan_results, profiles,
                                   earnings_flags, insider_signals)

    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#f3f4f6;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif">
<div style="max-width:960px;margin:24px auto;background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 1px 4px rgba(0,0,0,.1)">

  <!-- Header -->
  <div style="background:#111827;padding:24px 32px;color:#fff">
    <div style="display:flex;justify-content:space-between;align-items:center">
      <div>
        <div style="font-size:11px;color:#9ca3af;letter-spacing:.08em;text-transform:uppercase">LVS Daily Report</div>
        <div style="font-size:22px;font-weight:700;margin-top:4px">{date_str}</div>
      </div>
      <div style="text-align:right">
        <div style="font-size:11px;color:#9ca3af">Market Regime</div>
        <div style="font-size:20px;font-weight:800;color:{regime_color}">{regime}</div>
      </div>
    </div>
  </div>

  <!-- Market Brief -->
  <div style="padding:20px 32px;background:#f9fafb;border-bottom:1px solid #e5e7eb">
    <div style="font-size:11px;color:#9ca3af;text-transform:uppercase;letter-spacing:.08em;margin-bottom:10px">
      Market Brief — {period_label.title()} · Scanned at {ts}
    </div>
    <div style="display:flex;gap:40px;align-items:flex-start;flex-wrap:wrap">
      {market_table}
      {sector_leaderboard}
    </div>
  </div>

  <!-- Exit Alerts (only shown if portfolio.json exists and has alerts) -->
  {exit_alerts_html}

  <!-- S&P 500 Section -->
  {sp500_section}

  <!-- Divider -->
  <div style="height:8px;background:#f3f4f6"></div>

  <!-- Tech Section -->
  {tech_section}

  <!-- Footer -->
  <div style="padding:16px 32px;background:#f9fafb;border-top:1px solid #e5e7eb;font-size:11px;color:#9ca3af">
    LVS v5 · S&P 500 (~500 stocks, sector-diversified) + Tech universe (60 stocks) · 8 investor profiles + regime-adaptive
  </div>

</div>
</body>
</html>"""


# ── Send Email ────────────────────────────────────────────────────────────────

def send_email(html):
    msg = MIMEMultipart("alternative")
    date_str = datetime.now().strftime("%b %-d")
    msg["Subject"] = f"LVS Daily Report — {date_str}"
    msg["From"] = GMAIL_ACCOUNT
    msg["To"] = TO_EMAIL
    msg.attach(MIMEText(html, "html"))

    password = load_password()
    with smtplib.SMTP("smtp.gmail.com", 587) as s:
        s.ehlo()
        s.starttls()          # TLS from here — everything encrypted in transit
        s.ehlo()
        # AUTH LOGIN: two-step base64 exchange over the already-encrypted TLS channel
        # Workaround for Python 3.9 smtplib bytes/str concatenation bug
        s.docmd("AUTH LOGIN")
        s.docmd(base64.b64encode(GMAIL_ACCOUNT.encode()).decode())
        code, resp = s.docmd(base64.b64encode(password.encode()).decode())
        if code != 235:
            raise smtplib.SMTPAuthenticationError(code, resp)
        s.sendmail(GMAIL_ACCOUNT, TO_EMAIL, msg.as_string())
    print(f"Sent to {TO_EMAIL}")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    if "--setup" in sys.argv:
        setup_credentials()
        return

    preview = "--preview" in sys.argv

    print("Fetching market data...")
    market_table, regime, regime_color, period_label = get_market_brief()

    # Optional: load portfolio for exit signal alerts
    portfolio_file = os.path.join(os.path.dirname(__file__), "portfolio.json")
    exit_alerts_html = ""
    if os.path.exists(portfolio_file):
        print("Checking exit signals on portfolio...")
        import json
        from lvs.exit_signal import check_portfolio
        with open(portfolio_file) as f:
            positions = json.load(f)
        exit_results = check_portfolio(positions)
        exit_alerts_html = _render_exit_alerts(exit_results)

    print("Running profile scans...")
    scan_results, profiles = run_all_scans()

    # Collect all unique top-pick tickers across every profile/universe
    all_pick_tickers = list({
        s["ticker"]
        for r in scan_results.values()
        for s in (r.get("top") or [])
    })

    print(f"Checking earnings calendar for {len(all_pick_tickers)} tickers...")
    from lvs.earnings import flag_earnings_risk
    earnings_flags = flag_earnings_risk(all_pick_tickers, days_ahead=5)
    if earnings_flags:
        flagged = ", ".join(
            f"{t}({v['days_out']}d)" for t, v in sorted(earnings_flags.items())
        )
        print(f"  Earnings within 5 days: {flagged}")
    else:
        print("  No earnings within 5 days for top picks.")

    print(f"Fetching insider signals for {len(all_pick_tickers)} tickers...")
    from lvs.insider import get_insider_signals_batch
    insider_signals = get_insider_signals_batch(all_pick_tickers, lookback_days=90)
    bullish = [t for t, v in insider_signals.items() if v["signal"] == "BULLISH"]
    bearish = [t for t, v in insider_signals.items() if v["signal"] == "BEARISH"]
    if bullish or bearish:
        print(f"  Insider buying: {', '.join(sorted(bullish)) or 'none'}")
        print(f"  Insider selling: {', '.join(sorted(bearish)) or 'none'}")
    else:
        print("  No notable insider activity in top picks.")

    print("Building report...")
    html = build_html(market_table, regime, regime_color, period_label,
                      scan_results, profiles, exit_alerts_html, earnings_flags, insider_signals)

    if preview:
        print(html)
        return

    send_email(html)


if __name__ == "__main__":
    main()
