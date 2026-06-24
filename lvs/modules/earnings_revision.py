"""Earnings Estimate Revision Module — The Missing Forward-Looking Signal.

Scores based on:
1. Earnings beat rate (how often does the company beat estimates?)
2. Average surprise magnitude (by how much?)
3. Surprise trend (accelerating or decelerating surprises?)

Academic basis: Glushkov (2009), Chan et al. (1996) — estimate revisions
are the strongest predictor of 3-12 month forward returns.

Uses Alpha Vantage EARNINGS endpoint (1 API call per stock).
"""

import urllib.request
import json
import time

_AV_KEY = "UL5Y1PKKC2BXSWT4"
_CACHE = {}


def _fetch_earnings(ticker):
    """Fetch quarterly earnings history from Alpha Vantage."""
    if ticker in _CACHE:
        return _CACHE[ticker]

    url = f"https://www.alphavantage.co/query?function=EARNINGS&symbol={ticker}&apikey={_AV_KEY}"
    try:
        resp = urllib.request.urlopen(url, timeout=15)
        data = json.loads(resp.read())
        time.sleep(2.5)  # AV rate limit

        if "quarterlyEarnings" not in data:
            return None

        _CACHE[ticker] = data
        return data
    except Exception:
        return None


def score_earnings_revision(d: dict, lookback_quarters: int = 8) -> tuple:
    """Score based on earnings surprise history.

    Returns (score 0-100, details dict)
    """
    ticker = d.get("ticker")
    if not ticker:
        return 0, {"error": "no ticker"}

    data = _fetch_earnings(ticker)
    if not data:
        return 0, {"error": "no earnings data"}

    quarters = data.get("quarterlyEarnings", [])[:lookback_quarters]
    if len(quarters) < 2:
        return 0, {"error": "insufficient quarters"}

    # Parse surprises
    surprises = []
    for q in quarters:
        reported = _safe_float(q.get("reportedEPS"))
        estimated = _safe_float(q.get("estimatedEPS"))
        surprise_pct = _safe_float(q.get("surprisePercentage"))

        if reported is not None and estimated is not None:
            surprises.append({
                "date": q.get("fiscalDateEnding"),
                "reported": reported,
                "estimated": estimated,
                "surprise_pct": surprise_pct if surprise_pct is not None else (
                    ((reported - estimated) / abs(estimated) * 100) if estimated != 0 else 0
                ),
                "beat": reported > estimated,
            })

    if not surprises:
        return 0, {"error": "no parseable surprises"}

    # 1. Beat rate — what % of quarters beat estimates?
    beats = sum(1 for s in surprises if s["beat"])
    beat_rate = (beats / len(surprises)) * 100

    # 2. Average surprise magnitude
    avg_surprise = sum(s["surprise_pct"] for s in surprises) / len(surprises)

    # 3. Surprise trend — are recent surprises bigger or smaller than older ones?
    # Compare avg of first half vs second half
    mid = len(surprises) // 2
    if mid > 0 and len(surprises) > mid:
        recent_avg = sum(s["surprise_pct"] for s in surprises[:mid]) / mid
        older_avg = sum(s["surprise_pct"] for s in surprises[mid:]) / (len(surprises) - mid)
        trend = recent_avg - older_avg
    else:
        recent_avg = avg_surprise
        older_avg = avg_surprise
        trend = 0

    # Trend direction
    if trend > 3:
        trend_label = "EXPANDING"
    elif trend > 0:
        trend_label = "STABLE+"
    elif trend > -3:
        trend_label = "STABLE-"
    else:
        trend_label = "SHRINKING"

    # 4. Consecutive beats streak
    streak = 0
    for s in surprises:
        if s["beat"]:
            streak += 1
        else:
            break

    # Score components
    # Beat rate: 100% = 100, 75% = 75, 50% = 50, <50% = 25
    beat_score = min(beat_rate, 100)

    # Avg surprise: >5% = 100, >3% = 80, >1% = 60, >0% = 40, negative = 10
    if avg_surprise > 5:
        surprise_score = 100
    elif avg_surprise > 3:
        surprise_score = 80
    elif avg_surprise > 1:
        surprise_score = 60
    elif avg_surprise > 0:
        surprise_score = 40
    else:
        surprise_score = 10

    # Trend: expanding surprises = bonus, shrinking = penalty
    trend_score = 100 if trend > 3 else (70 if trend > 0 else (40 if trend > -3 else 10))

    # Composite: 40% beat rate, 30% surprise magnitude, 30% trend
    score = beat_score * 0.4 + surprise_score * 0.3 + trend_score * 0.3

    return round(score, 1), {
        "beat_rate": round(beat_rate, 1),
        "avg_surprise": round(avg_surprise, 2),
        "recent_surprise_avg": round(recent_avg, 2),
        "trend": round(trend, 2),
        "trend_label": trend_label,
        "consecutive_beats": streak,
        "quarters_analyzed": len(surprises),
        "last_surprise": surprises[0]["surprise_pct"] if surprises else None,
        "last_beat": surprises[0]["beat"] if surprises else None,
    }


def _safe_float(val):
    if val is None or val == "None" or val == "-":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None
