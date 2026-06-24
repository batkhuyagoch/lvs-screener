"""Position sizing — fractional Kelly Criterion, volatility-adjusted.

Kelly Criterion: f* = (p * b - q) / b
    p = win probability
    q = 1 - p = loss probability
    b = avg_win / avg_loss (odds)

Full Kelly is notoriously aggressive for equity strategies — real-world noise in
win rate and payoff estimates makes it bet too much and blow up. Practitioners
use fractional Kelly (0.25× to 0.5×) to trade off growth for drawdown tolerance.

This module exposes:
    kelly_size(...)         → single-position sizing
    normalize_portfolio(...) → scale position list so it fits capital budget

Calibration defaults (win_rate, avg_win, avg_loss) are conservative factor-portfolio
literature priors. Replace with backtest-derived stats per composite decile once
enough history is available.
"""

# Calibrated from EDGAR-backed 3-year honest backtest (backtest/calibrate_kelly.py):
#   34 monthly cohorts, Jan 2023 → Oct 2025, 50-ticker universe, 3-month hold, 252 pick-events.
#   Win rate 61.5%, avg win +16.09%, avg loss -9.24%. Avg return +6.34% (median +4.93%).
#   By band: 20-40 (n=136) win 60% +6.3%; 40-60 (n=90) win 62% +6.8%; 60-80 (n=1) 100% +11.4%.
#   Refresh periodically by rerunning calibrate_kelly.py.
DEFAULT_WIN_RATE = 0.615
DEFAULT_AVG_WIN  = 0.161
DEFAULT_AVG_LOSS = 0.092


def kelly_size(
    score: float,
    volatility_pct: float = None,
    win_rate: float = DEFAULT_WIN_RATE,
    avg_win: float = DEFAULT_AVG_WIN,
    avg_loss: float = DEFAULT_AVG_LOSS,
    max_position: float = 0.05,
    kelly_fraction: float = 0.25,
    min_score: float = 50.0,
    ref_volatility_pct: float = 1.5,
) -> dict:
    """Compute position size for a single pick.

    score:            composite score 0-100. Positions below min_score get 0.
    volatility_pct:   ATR/price * 100 (daily %). None → treat as reference.
    win_rate:         P(win) from backtest calibration.
    avg_win:          avg winning return (e.g. 0.15 = +15%).
    avg_loss:         avg losing return magnitude (e.g. 0.10 = -10%).
    max_position:     hard cap on fraction of portfolio (default 5%).
    kelly_fraction:   fractional Kelly multiplier (default 0.25).
    ref_volatility_pct: reference daily vol for vol-adjustment (default 1.5%).

    Returns dict with:
      fraction:     final sizing as fraction of portfolio (0.0 to max_position)
      kelly_raw:    unadjusted Kelly fraction (edge / odds)
      score_tilt:   score-based multiplier (0 if below threshold, else linear to 1)
      vol_adjust:   vol-based multiplier (ref_vol / vol)
      edge:         expected value per dollar bet
      reason:       short explanation
    """
    if avg_loss <= 0 or avg_win <= 0:
        return {"fraction": 0.0, "kelly_raw": 0.0, "score_tilt": 0.0,
                "vol_adjust": 1.0, "edge": 0.0, "reason": "invalid win/loss params"}

    # Kelly formula
    b = avg_win / avg_loss
    edge = win_rate * avg_win - (1 - win_rate) * avg_loss
    kelly_raw = (win_rate * b - (1 - win_rate)) / b

    if kelly_raw <= 0:
        return {"fraction": 0.0, "kelly_raw": kelly_raw, "score_tilt": 0.0,
                "vol_adjust": 1.0, "edge": edge, "reason": "negative Kelly edge"}

    # Score tilt: below min_score → 0; above → linear from 0.5 at min_score to 1.0 at 100
    if score < min_score:
        score_tilt = 0.0
    else:
        score_tilt = 0.5 + 0.5 * (score - min_score) / (100 - min_score)
        score_tilt = min(score_tilt, 1.0)

    # Volatility adjustment: size inversely with vol
    if volatility_pct is None or volatility_pct <= 0:
        vol_adjust = 1.0
    else:
        vol_adjust = ref_volatility_pct / volatility_pct
        # Bound the adjustment so illiquid noise doesn't blow sizing
        vol_adjust = max(0.4, min(vol_adjust, 1.6))

    fraction = kelly_raw * kelly_fraction * score_tilt * vol_adjust
    fraction = min(fraction, max_position)
    fraction = max(fraction, 0.0)

    reason = (
        f"kelly {kelly_raw:.2%} × frac {kelly_fraction:.2f} × "
        f"score {score_tilt:.2f} × vol {vol_adjust:.2f}"
    )

    return {
        "fraction":   round(fraction, 4),
        "kelly_raw":  round(kelly_raw, 4),
        "score_tilt": round(score_tilt, 3),
        "vol_adjust": round(vol_adjust, 3),
        "edge":       round(edge, 4),
        "reason":     reason,
    }


def normalize_portfolio(positions: list, capital_budget: float = 1.0) -> list:
    """Scale a list of position dicts so the fractions fit the capital budget.

    positions: list of dicts with a "fraction" key.
    capital_budget: total fraction of portfolio to deploy (default 1.0 = 100%).

    - If total > capital_budget: scale proportionally down.
    - If total < capital_budget: leave the remainder in cash (don't inflate sizes).
    - Returns the same list with "fraction" updated in place.
    """
    total = sum(p.get("fraction", 0.0) for p in positions)
    if total <= 0:
        return positions
    if total > capital_budget:
        scale = capital_budget / total
        for p in positions:
            p["fraction"] = round(p.get("fraction", 0.0) * scale, 4)
    return positions
