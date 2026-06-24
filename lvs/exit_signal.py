"""Exit signal engine — profile-aware sell rules for LVS v5.

Usage:
    from lvs.exit_signal import check_exit_signals

    entry = {
        "price": 95.00,           # entry price
        "date": "2025-01-15",     # ISO date string
        "investor_type": "MINERVINI",
        "peak_price": 112.00,     # highest price since entry (optional, defaults to entry price)
        "entry_composite": 72.5,  # composite score at entry (optional but improves decay checks)
        "entry_piotroski": 7,     # F-score at entry (optional)
        "entry_moat_score": 78.0, # moat score at entry (optional)
    }

    d     = get_stock_data("AAPL")
    score = score_stock(d, investor_type="MINERVINI")
    exit_result = check_exit_signals(d, score, entry)

Signal levels (descending urgency):
    HARD_STOP  — Exit immediately. Capital preservation. No discretion.
    SOFT_SELL  — Strong case to exit. Act within 1-2 sessions.
    REASSESS   — Thesis weakening. Decide to hold or exit.
    HOLD       — No exit signals triggered.

Sources:
    Graham: "The Intelligent Investor" — MOS, 2-year rule, P/E < 20
    Buffett: Berkshire letters — moat erosion, ROE, FCF quality
    Lynch: "One Up on Wall Street" — PEG > 2, story broken
    Greenblatt: "The Little Book That Beats the Market" — 12-month calendar
    Minervini: "Trade Like a Stock Market Wizard" — 7-8% hard stop, stage rules
    Templeton: 16 Rules for Investment Success — pessimism exhausted, 5-year rule
    Dividend: Simply Safe Dividends, CFA — FCF payout, D/E, yield trap
"""

from datetime import datetime, date
from typing import Optional

# ── Signal levels ──────────────────────────────────────────────────────────────

LEVEL_URGENCY = {
    "HARD_STOP": 100,
    "SOFT_SELL": 70,
    "REASSESS":  40,
    "HOLD":       0,
}

LEVEL_RANK = ["HARD_STOP", "SOFT_SELL", "REASSESS", "HOLD"]


def _higher(a, b):
    """Return whichever signal level is higher urgency."""
    return a if LEVEL_RANK.index(a) < LEVEL_RANK.index(b) else b


# ── Helpers ────────────────────────────────────────────────────────────────────

def _days_held(entry_date_str: str) -> int:
    try:
        entry_dt = datetime.strptime(entry_date_str, "%Y-%m-%d").date()
        return (date.today() - entry_dt).days
    except Exception:
        return 0


def _gain_loss_pct(current_price: float, entry_price: float) -> float:
    if not entry_price or entry_price <= 0:
        return 0.0
    return (current_price - entry_price) / entry_price * 100


def _safe_get(d: dict, *keys, default=None):
    for k in keys:
        if not isinstance(d, dict):
            return default
        d = d.get(k, default)
    return d


# ── Universal signals (fire for all profiles) ──────────────────────────────────

def _check_distress_override(score: dict) -> tuple:
    """Any distressed stock with composite < 40 is an immediate exit."""
    if score.get("distressed") and score.get("composite", 100) < 40:
        reason = score.get("distress_reason", "financial distress detected")
        return True, f"DISTRESS: {reason}", "HARD_STOP"
    return False, "", "HOLD"


def _check_score_decay(score: dict, entry: dict) -> tuple:
    """Composite score decayed significantly from entry."""
    entry_composite = entry.get("entry_composite")
    if entry_composite is None:
        return False, "", "HOLD"
    current = score.get("composite", 0)
    decay = entry_composite - current
    if decay >= 25:
        return True, f"Score decayed {decay:.0f}pts from entry ({entry_composite:.0f} → {current:.0f})", "SOFT_SELL"
    if decay >= 15:
        return True, f"Score decayed {decay:.0f}pts from entry ({entry_composite:.0f} → {current:.0f})", "REASSESS"
    return False, "", "HOLD"


def _check_accrual_flag(score: dict) -> tuple:
    """Extreme accrual ratio — possible earnings manipulation."""
    accrual_ratio = score.get("accrual_ratio", 0) or 0
    if accrual_ratio > 0.15:
        return True, f"Extreme accrual ratio {accrual_ratio:.2f} — earnings quality suspect", "SOFT_SELL"
    return False, "", "HOLD"


def _check_falling_knife(score: dict) -> tuple:
    """Position has become a falling knife while held."""
    if score.get("is_knife") and score.get("momentum", 100) < 20:
        return True, "Falling knife: steep decline with low momentum — no floor detected", "SOFT_SELL"
    return False, "", "HOLD"


def _check_earnings_proximity(entry: dict) -> tuple:
    """Upcoming earnings release — binary event risk for held positions.

    Reads entry["earnings_info"] injected by check_portfolio's bulk fetch.
    Silent when absent, so ad-hoc check_exit_signals() calls still work.
    """
    info = entry.get("earnings_info")
    if not info:
        return False, "", "HOLD"
    days_out = info.get("days_out")
    when = info.get("date")
    if days_out is None:
        return False, "", "HOLD"
    if days_out <= 2:
        label = "today" if days_out == 0 else f"in {days_out}d"
        return True, f"Earnings {label} ({when}) — binary event risk, review sizing before report", "REASSESS"
    return False, "", "HOLD"


def _check_earnings_revision_reversal(score: dict) -> tuple:
    """Two consecutive earnings misses with shrinking trend."""
    rev = _safe_get(score, "details", "piotroski", default={})
    # Piotroski beat-rate proxies earnings revision quality
    f_score = rev.get("f_score", 5)
    f_direction = rev.get("f_direction", "STABLE")
    f_change = rev.get("f_change", 0) or 0
    if f_direction == "DECLINING" and f_change <= -2 and f_score < 5:
        return True, f"Piotroski declining sharply ({f_change:+d} pts, now {f_score}/9)", "REASSESS"
    return False, "", "HOLD"


# ── Price & technical signals ──────────────────────────────────────────────────

def _check_price_stops(d: dict, score: dict, entry: dict, investor_type: Optional[str]) -> list:
    """Profile-aware price stop rules. Returns list of (triggered, reason, level)."""
    results = []
    current = d.get("price") or score.get("price", 0)
    entry_price = entry.get("price", 0)
    peak_price = entry.get("peak_price") or entry_price
    if not current or not entry_price:
        return results

    gain_pct = _gain_loss_pct(current, entry_price)
    drawdown_from_peak = _gain_loss_pct(current, peak_price) if peak_price > entry_price else 0
    atr = d.get("atr_20", 0) or 0
    chandelier_stop = peak_price - 3 * atr if atr > 0 else None

    profile = (investor_type or "").upper()

    if profile == "MINERVINI":
        # Hard stop: -7% to -8%
        if gain_pct <= -7.0:
            results.append((True, f"Minervini hard stop triggered: {gain_pct:.1f}% loss (rule: max -7%)", "HARD_STOP"))

        # Breakeven stop: after +10% gain, don't give back more than -3% from peak
        elif gain_pct >= 10 and drawdown_from_peak <= -3.0:
            results.append((True, f"Breakeven stop: up {gain_pct:.1f}% at peak but pulled back {drawdown_from_peak:.1f}%", "HARD_STOP"))

        # 2R partial profit target (flag only)
        stop_pct = 7.0  # Minervini's default stop
        if gain_pct >= 2 * stop_pct:
            results.append((True, f"2R profit target reached ({gain_pct:.1f}%): consider taking half off", "REASSESS"))

        # Chandelier exit for winners
        if chandelier_stop and current < chandelier_stop:
            results.append((True, f"Chandelier exit breached (price {current:.2f} < stop {chandelier_stop:.2f})", "SOFT_SELL"))

    else:
        # For all other profiles: warn on -15% drawdown (not a hard rule)
        if gain_pct <= -15.0:
            results.append((True, f"Position down {gain_pct:.1f}% — significant loss, consider thesis review", "REASSESS"))

    # Stage 2 violation for Minervini / momentum profiles
    sma200 = d.get("sma200")
    if sma200 and current and current < sma200:
        if profile == "MINERVINI":
            results.append((True, f"Stage 2 violation: price ({current:.2f}) below 200 SMA ({sma200:.2f})", "HARD_STOP"))
        elif profile in ("REGIME", "LYNCH"):
            results.append((True, f"Price below 200 SMA ({sma200:.2f}) — trend broken", "SOFT_SELL"))

    return results


# ── Time-based signals ─────────────────────────────────────────────────────────

def _check_time_rules(entry: dict, investor_type: Optional[str]) -> tuple:
    """Calendar-based exit rules (Greenblatt, Templeton)."""
    profile = (investor_type or "").upper()
    days = _days_held(entry.get("date", ""))
    gain_pct = _gain_loss_pct(
        entry.get("current_price_hint", entry.get("price", 0)),
        entry.get("price", 0)
    )

    if profile == "GREENBLATT":
        # Sell losers at day 355 (before 1-year for tax), winners at day 371 (after 1-year)
        if days >= 355 and gain_pct < 0:
            return True, f"Greenblatt calendar exit: {days}d held, loss position — sell before 1-year mark for tax", "SOFT_SELL"
        if days >= 371 and gain_pct >= 0:
            return True, f"Greenblatt calendar exit: {days}d held, gain position — 1-year hold complete, reassess ranking", "SOFT_SELL"

    if profile == "TEMPLETON":
        if days >= 1825:  # 5 years
            return True, f"Templeton 5-year rule: {days}d held ({days//365}yrs) — is the thesis still intact?", "REASSESS"

    if profile == "GRAHAM":
        if days >= 730:
            return True, f"Graham 2-year rule: {days}d held — if thesis hasn't played out, reassess", "REASSESS"

    return False, "", "HOLD"


# ── Valuation signals ──────────────────────────────────────────────────────────

def _check_valuation_erosion(d: dict, score: dict, entry: dict, investor_type: Optional[str]) -> list:
    """Valuation-based exit signals for Graham, Lynch, Templeton, Buffett."""
    results = []
    profile = (investor_type or "").upper()
    iv_detail = _safe_get(score, "details", "intrinsic", default={})
    mos = iv_detail.get("margin_of_safety")  # e.g. 0.30 = 30% MOS
    pe = d.get("pe") or _safe_get(score, "details", "relative", "pe")
    eps_growth = _safe_get(score, "details", "momentum", "eps_growth") or 0

    if profile in ("GRAHAM", "TEMPLETON"):
        if mos is not None:
            if mos < -0.20:
                results.append((True, f"Price exceeds intrinsic value by {abs(mos)*100:.0f}% — thesis fully played out", "SOFT_SELL"))
            elif mos < 0.0:
                results.append((True, f"Margin of safety gone (MOS = {mos*100:.0f}%) — fair value reached", "REASSESS"))

        if pe and pe > 20:
            results.append((True, f"P/E {pe:.1f}x exceeds Graham's ceiling of 20x — overvalued", "SOFT_SELL"))

        if profile == "TEMPLETON" and pe and pe > 18:
            results.append((True, f"P/E {pe:.1f}x — maximum pessimism thesis exhausted (entry was deep value)", "REASSESS"))

    if profile == "LYNCH":
        # PEG ratio: sell above 2.0
        if pe and eps_growth and eps_growth > 0:
            peg = pe / eps_growth
            if peg > 3.0:
                results.append((True, f"PEG ratio {peg:.2f} — severely overpriced for growth (Lynch sells at PEG > 2)", "HARD_STOP"))
            elif peg > 2.0:
                results.append((True, f"PEG ratio {peg:.2f} exceeds Lynch's 2.0 ceiling — growth fully priced in", "SOFT_SELL"))
        elif eps_growth is not None and eps_growth <= 0:
            results.append((True, "EPS growth turned negative — Lynch story broken (growth required)", "SOFT_SELL"))

        # Revenue growth stall
        rev_growth = _safe_get(score, "details", "momentum", "rev_growth")
        if rev_growth is not None and rev_growth < 5:
            results.append((True, f"Revenue growth stalled ({rev_growth:.1f}%) — Lynch story weakening", "REASSESS"))

    if profile == "BUFFETT":
        # ROE check — Buffett requires ROE > 15%
        roe = d.get("roe") or _safe_get(score, "details", "quality", "roe")
        if roe is not None and roe < 15:
            results.append((True, f"ROE {roe:.1f}% below Buffett's 15% floor — structural quality declining", "REASSESS"))
        if roe is not None and roe < 10:
            results.append((True, f"ROE {roe:.1f}% critical — well below Buffett's standard", "SOFT_SELL"))

    return results


# ── Piotroski / fundamental health ────────────────────────────────────────────

def _check_piotroski_decline(score: dict, entry: dict) -> tuple:
    """Significant F-Score deterioration from entry or in absolute terms."""
    piot_detail = _safe_get(score, "details", "piotroski", default={})
    f_score = piot_detail.get("f_score")
    f_direction = piot_detail.get("f_direction", "STABLE")
    f_change = piot_detail.get("f_change", 0) or 0
    entry_piotroski = entry.get("entry_piotroski")

    if f_score is None:
        return False, "", "HOLD"

    # Absolute collapse
    if f_score <= 2:
        return True, f"Piotroski F-Score critically low ({f_score}/9) — financial distress signal", "SOFT_SELL"

    # Decay from entry
    if entry_piotroski is not None:
        decay = entry_piotroski - f_score
        if decay >= 3 and f_score <= 4:
            return True, f"Piotroski declined {decay} pts from entry ({entry_piotroski} → {f_score}) — deteriorating", "SOFT_SELL"
        if decay >= 3:
            return True, f"Piotroski declined {decay} pts from entry ({entry_piotroski} → {f_score})", "REASSESS"

    # Directional decline
    if f_direction == "DECLINING" and f_change <= -2 and f_score < 5:
        return True, f"Piotroski declining ({f_change:+d} pts, now {f_score}/9)", "REASSESS"

    return False, "", "HOLD"


# ── Moat erosion ──────────────────────────────────────────────────────────────

def _check_moat_erosion(score: dict, entry: dict, investor_type: Optional[str]) -> tuple:
    """Moat score collapsed from WIDE to lower — critical for Buffett."""
    profile = (investor_type or "").upper()
    current_moat_score = score.get("moat", 0) or 0
    current_moat_label = score.get("moat_label", "")
    entry_moat_score = entry.get("entry_moat_score")

    if profile not in ("BUFFETT", "DIVIDEND", "REGIME"):
        return False, "", "HOLD"

    # Decay from WIDE entry
    if entry_moat_score is not None:
        decay = entry_moat_score - current_moat_score
        if decay >= 30 and current_moat_score < 50:
            return True, f"Moat eroded {decay:.0f}pts from entry (now {current_moat_label} at {current_moat_score:.0f}) — competitive advantage weakening", "SOFT_SELL"
        if decay >= 30:
            return True, f"Moat declined {decay:.0f}pts — monitor for further erosion", "REASSESS"

    # Absolute collapse (no entry context)
    if current_moat_score < 30 and current_moat_label in ("NONE", ""):
        return True, f"Moat collapsed — no competitive advantage detected ({current_moat_score:.0f})", "SOFT_SELL"

    return False, "", "HOLD"


# ── Dividend safety ────────────────────────────────────────────────────────────

def _check_dividend_safety(d: dict, score: dict, entry: dict, investor_type: Optional[str]) -> list:
    """Dividend-specific exit rules."""
    results = []
    profile = (investor_type or "").upper()
    if profile not in ("DIVIDEND", "GRAHAM", "TEMPLETON"):
        return results

    qual = _safe_get(score, "details", "quality", default={})
    div_risk = score.get("div_risk", False)
    fcf_yield = qual.get("fcf_yield", 0) or 0
    payout_ratio = qual.get("payout_ratio")  # earnings payout

    if div_risk:
        results.append((True, "Dividend at risk — FCF coverage or payout ratio flagged", "SOFT_SELL"))

    if payout_ratio and payout_ratio > 0.85:
        results.append((True, f"Earnings payout ratio {payout_ratio*100:.0f}% — unsustainable for dividend growers", "SOFT_SELL"))
    elif payout_ratio and payout_ratio > 1.0:
        results.append((True, f"Payout ratio {payout_ratio*100:.0f}% exceeds 100% — dividend likely funded by debt", "HARD_STOP"))

    # High yield = market pricing in a cut
    div_yield = d.get("dividend_yield") or _safe_get(score, "details", "quality", "dividend_yield") or 0
    f_score = _safe_get(score, "details", "piotroski", "f_score") or 5
    if div_yield > 7 and f_score < 6:
        results.append((True, f"Yield trap: {div_yield:.1f}% yield + Piotroski {f_score}/9 — market pricing in a cut", "SOFT_SELL"))

    return results


# ── Momentum collapse ──────────────────────────────────────────────────────────

def _check_momentum_collapse(score: dict, entry: dict, investor_type: Optional[str]) -> tuple:
    """Momentum has reversed — important for all profiles, critical for Minervini/Regime."""
    profile = (investor_type or "").upper()
    mom_score = score.get("momentum", 50) or 50
    rel_strength = _safe_get(score, "details", "momentum", "rel_strength") or 0

    if mom_score < 20:
        level = "HARD_STOP" if profile in ("MINERVINI", "REGIME") else "SOFT_SELL"
        return True, f"Momentum collapsed ({mom_score:.0f}/100) — negative price trend across all windows", level

    if mom_score < 30 and rel_strength < -10:
        level = "SOFT_SELL" if profile in ("MINERVINI", "REGIME") else "REASSESS"
        return True, f"Weak momentum ({mom_score:.0f}) + underperforming sector by {abs(rel_strength):.1f}% — distribution signal", level

    return False, "", "HOLD"


# ── Main aggregator ────────────────────────────────────────────────────────────

def check_exit_signals(
    d: dict,
    score: dict,
    entry: dict,
    investor_type: Optional[str] = None,
) -> dict:
    """
    Evaluate all exit signals for a held position.

    Args:
        d:             Stock data dict from get_stock_data()
        score:         Scoring result from score_stock()
        entry:         Entry context dict — see module docstring for fields
        investor_type: Investor profile key (e.g. "MINERVINI") or None for regime-adaptive

    Returns:
        {
            "ticker": str,
            "signal": "HARD_STOP" | "SOFT_SELL" | "REASSESS" | "HOLD",
            "urgency": 0-100,
            "primary_reason": str,
            "secondary_reasons": [str, ...],
            "gain_loss_pct": float,
            "days_held": int,
            "profile": str,
            "triggered_checks": [{"check": str, "level": str, "reason": str}, ...],
            "metrics": {...},
        }
    """
    ticker = d.get("ticker") or score.get("ticker", "?")
    current_price = d.get("price") or score.get("price", 0)
    entry_price = entry.get("price", 0)
    profile = (investor_type or "REGIME").upper()

    gain_loss_pct = _gain_loss_pct(current_price, entry_price)
    days = _days_held(entry.get("date", ""))

    # Inject current price hint for time-rule checks
    entry["current_price_hint"] = current_price

    triggered = []  # list of {check, level, reason}

    # ── Run all checks ──
    checks = []

    # Universal
    checks.append(("distress_override",     _check_distress_override(score)))
    checks.append(("score_decay",           _check_score_decay(score, entry)))
    checks.append(("accrual_flag",          _check_accrual_flag(score)))
    checks.append(("falling_knife",         _check_falling_knife(score)))
    checks.append(("earnings_deterioration",_check_earnings_revision_reversal(score)))
    checks.append(("earnings_proximity",    _check_earnings_proximity(entry)))
    checks.append(("piotroski_decline",     _check_piotroski_decline(score, entry)))
    checks.append(("momentum_collapse",     _check_momentum_collapse(score, entry, investor_type)))
    checks.append(("time_rules",            _check_time_rules(entry, investor_type)))
    checks.append(("moat_erosion",          _check_moat_erosion(score, entry, investor_type)))

    for name, (trig, reason, level) in checks:
        if trig:
            triggered.append({"check": name, "level": level, "reason": reason})

    # Price stops (returns list)
    for trig, reason, level in _check_price_stops(d, score, entry, investor_type):
        if trig:
            triggered.append({"check": "price_stops", "level": level, "reason": reason})

    # Valuation (returns list)
    for trig, reason, level in _check_valuation_erosion(d, score, entry, investor_type):
        if trig:
            triggered.append({"check": "valuation", "level": level, "reason": reason})

    # Dividend safety (returns list)
    for trig, reason, level in _check_dividend_safety(d, score, entry, investor_type):
        if trig:
            triggered.append({"check": "dividend_safety", "level": level, "reason": reason})

    # ── Aggregate result ──
    if not triggered:
        overall_signal = "HOLD"
        urgency = 0
        primary_reason = "No exit signals triggered"
        secondary_reasons = []
    else:
        # Sort by urgency (HARD_STOP first)
        triggered.sort(key=lambda x: LEVEL_RANK.index(x["level"]))
        overall_signal = triggered[0]["level"]
        primary_reason = triggered[0]["reason"]
        secondary_reasons = [t["reason"] for t in triggered[1:]]

        # Urgency: base from top signal, +5 per additional signal
        base_urgency = LEVEL_URGENCY[overall_signal]
        bonus = min(20, (len(triggered) - 1) * 5)
        urgency = min(100, base_urgency + bonus)

    # ── Key metrics snapshot ──
    piot_detail = _safe_get(score, "details", "piotroski", default={})
    iv_detail = _safe_get(score, "details", "intrinsic", default={})
    mom_detail = _safe_get(score, "details", "momentum", default={})
    metrics = {
        "current_composite":   score.get("composite"),
        "entry_composite":     entry.get("entry_composite"),
        "composite_decay":     (entry.get("entry_composite", 0) or 0) - (score.get("composite") or 0),
        "piotroski_f":         piot_detail.get("f_score"),
        "piotroski_direction": piot_detail.get("f_direction"),
        "moat_score":          score.get("moat"),
        "moat_label":          score.get("moat_label"),
        "momentum_score":      score.get("momentum"),
        "rel_strength":        mom_detail.get("rel_strength"),
        "margin_of_safety":    iv_detail.get("margin_of_safety"),
        "eps_growth":          mom_detail.get("eps_growth"),
        "gain_loss_pct":       round(gain_loss_pct, 2),
        "days_held":           days,
    }

    return {
        "ticker":             ticker,
        "signal":             overall_signal,
        "urgency":            urgency,
        "primary_reason":     primary_reason,
        "secondary_reasons":  secondary_reasons,
        "gain_loss_pct":      round(gain_loss_pct, 2),
        "days_held":          days,
        "profile":            profile,
        "triggered_checks":   triggered,
        "metrics":            metrics,
    }


# ── Portfolio checker ──────────────────────────────────────────────────────────

def check_portfolio(positions: list, max_workers: int = 8) -> list:
    """
    Run exit signals across a portfolio of positions.

    positions: list of dicts, each with:
        {
            "ticker": "AAPL",
            "entry_price": 178.50,
            "entry_date": "2024-08-15",
            "investor_type": "BUFFETT",        # optional
            "peak_price": 195.00,              # optional
            "entry_composite": 72.5,           # optional
            "entry_piotroski": 7,              # optional
            "entry_moat_score": 78.0,          # optional
        }

    Returns list of exit signal results sorted by urgency (HARD_STOP first).
    """
    import sys, os
    sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
    from lvs.data import get_stock_data
    from lvs.composite import score_stock
    from concurrent.futures import ThreadPoolExecutor, as_completed

    # Bulk-fetch earnings calendar once for all portfolio tickers
    earnings_map: dict = {}
    try:
        from lvs.earnings import flag_earnings_risk
        earnings_map = flag_earnings_risk([p["ticker"] for p in positions], days_ahead=5)
    except Exception:
        pass

    def process(pos):
        ticker = pos["ticker"]
        investor_type = pos.get("investor_type")
        entry = {
            "price":           pos["entry_price"],
            "date":            pos["entry_date"],
            "peak_price":      pos.get("peak_price"),
            "entry_composite": pos.get("entry_composite"),
            "entry_piotroski": pos.get("entry_piotroski"),
            "entry_moat_score":pos.get("entry_moat_score"),
            "earnings_info":   earnings_map.get(ticker.upper()),
        }
        d = get_stock_data(ticker)
        if not d.get("valid"):
            return {"ticker": ticker, "signal": "ERROR", "urgency": 0,
                    "primary_reason": d.get("error", "data unavailable")}
        score = score_stock(d, investor_type=investor_type)
        return check_exit_signals(d, score, entry, investor_type)

    results = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(process, pos): pos for pos in positions}
        for fut in as_completed(futs):
            try:
                results.append(fut.result())
            except Exception as e:
                pos = futs[fut]
                results.append({"ticker": pos.get("ticker", "?"), "signal": "ERROR",
                                 "urgency": 0, "primary_reason": str(e)})

    results.sort(key=lambda x: -x.get("urgency", 0))
    return results


# ── Pretty printer ─────────────────────────────────────────────────────────────

def print_exit_report(results: list):
    """Print a formatted exit signal report for a portfolio."""
    COLORS = {
        "HARD_STOP": "\033[91m",  # red
        "SOFT_SELL": "\033[93m",  # yellow
        "REASSESS":  "\033[94m",  # blue
        "HOLD":      "\033[92m",  # green
        "ERROR":     "\033[90m",  # grey
    }
    RESET = "\033[0m"

    print(f"\n{'='*80}")
    print(f"  EXIT SIGNAL REPORT — {len(results)} positions")
    print(f"{'='*80}\n")
    print(f"  {'Ticker':<8} {'Signal':<12} {'Urgency':>7} {'P&L':>8} {'Days':>6}  Primary Reason")
    print(f"  {'-'*75}")

    for r in results:
        sig = r.get("signal", "?")
        color = COLORS.get(sig, "")
        pnl = r.get("gain_loss_pct", 0)
        pnl_str = f"{pnl:+.1f}%" if pnl else "N/A"
        print(f"  {r['ticker']:<8} {color}{sig:<12}{RESET} {r.get('urgency',0):>6}%  "
              f"{pnl_str:>7} {r.get('days_held',0):>5}d  {r.get('primary_reason','')[:55]}")

        for sec in (r.get("secondary_reasons") or [])[:2]:
            print(f"  {'':8} {'':12} {'':7}  {'':7} {'':5}  ↳ {sec[:55]}")

    print()


# ── CLI ────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import json, sys

    if len(sys.argv) < 2:
        print("Usage:")
        print("  python -m lvs.exit_signal positions.json")
        print()
        print("positions.json example:")
        print(json.dumps([
            {"ticker": "AAPL", "entry_price": 178.50, "entry_date": "2024-08-15",
             "investor_type": "BUFFETT", "entry_composite": 72.5},
            {"ticker": "NVDA", "entry_price": 450.00, "entry_date": "2024-11-01",
             "investor_type": "MINERVINI", "peak_price": 620.00},
        ], indent=2))
        sys.exit(0)

    with open(sys.argv[1]) as f:
        positions = json.load(f)

    print(f"Checking {len(positions)} positions...")
    results = check_portfolio(positions)
    print_exit_report(results)
