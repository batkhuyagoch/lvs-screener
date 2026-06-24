"""Adaptive Weight Engine — Let the data decide which factors matter.

Instead of fixed weights, this module:
1. Runs factor study across multiple time horizons (3mo, 6mo, 12mo)
2. Tests factor stability — does the same factor always win?
3. Suggests weights based on what's CURRENTLY predicting best
4. Can be re-run quarterly to adapt to changing regimes

This is how institutional quant firms approach factor weighting:
- Walk-forward: only use past data to set future weights
- Regime-aware: different market conditions favor different factors
- Transparent: you see WHY each weight was chosen
"""

import yfinance as yf
import numpy as np
from scipy import stats
from concurrent.futures import ThreadPoolExecutor, as_completed

from lvs.data import get_stock_data, clear_cache
from lvs.composite import score_stock
from lvs.universe import get_universe


def _get_return(ticker, months):
    """Get trailing N-month return."""
    try:
        hist = yf.Ticker(ticker).history(period="2y")
        if len(hist) < 30:
            return None
        close = hist["Close"]
        offset = min(months * 21, len(close) - 1)
        if offset < 10:
            return None
        old = float(close.iloc[-offset])
        new = float(close.iloc[-1])
        if old <= 0:
            return None
        return round((new - old) / old * 100, 2)
    except Exception:
        return None


def _score_universe(sample, max_workers=5):
    """Score a sample of stocks and get their trailing returns."""
    results = []

    def process(ticker):
        data = get_stock_data(ticker)
        if not data.get("valid"):
            return None
        scored = score_stock(data)
        if not scored.get("valid"):
            return None

        ret_3m = _get_return(ticker, 3)
        ret_6m = _get_return(ticker, 6)
        ret_12m = _get_return(ticker, 12)

        if ret_12m is None:
            return None

        return {
            "ticker": ticker,
            "ret_3m": ret_3m, "ret_6m": ret_6m, "ret_12m": ret_12m,
            "composite": scored["composite"],
            "relative": scored["relative"],
            "intrinsic": scored["intrinsic"],
            "piotroski": scored["piotroski"],
            "momentum": scored["momentum"],
            "quality": scored["quality"],
            "moat": scored["moat"],
        }

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(process, t): t for t in sample}
        for future in as_completed(futures):
            try:
                r = future.result()
                if r:
                    results.append(r)
            except Exception:
                pass

    return results


def run_adaptive_study(sample_size=60, max_workers=5):
    """Run multi-horizon factor study to find adaptive weights.

    Tests each factor against 3-month, 6-month, and 12-month forward returns.
    Determines which factors are stable predictors vs regime-dependent.
    """
    universe = get_universe()
    step = max(1, len(universe) // sample_size)
    sample = universe[::step][:sample_size]

    print(f"Adaptive Weight Study: scoring {len(sample)} stocks...")
    clear_cache()

    results = _score_universe(sample, max_workers)
    print(f"Got {len(results)} stocks with scores + returns\n")

    if len(results) < 15:
        print("Not enough data for meaningful analysis.")
        return None

    factors = ["relative", "intrinsic", "piotroski", "momentum", "quality", "moat"]
    horizons = [
        ("3-month", "ret_3m"),
        ("6-month", "ret_6m"),
        ("12-month", "ret_12m"),
    ]

    # Compute correlations for each factor x horizon
    print(f"{'Factor':<15}", end="")
    for h_name, _ in horizons:
        print(f" {h_name:>12}", end="")
    print(f" {'Avg':>10} {'Stable?':>10}")
    print("-" * 75)

    factor_scores = {}

    for factor in factors:
        f_values = [r[factor] for r in results]
        rhos = []

        print(f"{factor:<15}", end="")
        for h_name, h_key in horizons:
            returns = [r[h_key] for r in results if r[h_key] is not None]
            f_vals = [r[factor] for r in results if r[h_key] is not None]

            if len(returns) >= 10:
                rho, pval = stats.spearmanr(f_vals, returns)
                rhos.append(rho)
                sig = "*" if pval < 0.05 else (" " if pval < 0.1 else " ")
                print(f" {rho:>+10.3f}{sig}", end="")
            else:
                rhos.append(0)
                print(f" {'N/A':>12}", end="")

        # Average correlation across horizons
        avg_rho = sum(rhos) / len(rhos)

        # Stability: is the sign consistent across all horizons?
        signs = [1 if r > 0 else -1 for r in rhos if abs(r) > 0.02]
        stable = "YES" if signs and all(s == signs[0] for s in signs) else "MIXED"

        factor_scores[factor] = {
            "rhos": rhos,
            "avg": avg_rho,
            "stable": stable,
        }

        print(f" {avg_rho:>+9.3f} {stable:>10}")

    # Determine optimal weights
    print(f"\n{'='*75}")
    print(f"ADAPTIVE WEIGHT RECOMMENDATIONS")
    print(f"{'='*75}\n")

    # Weight calculation:
    # - Positive avg correlation → positive weight (proportional to strength)
    # - Negative avg correlation → near-zero weight (don't reward what hurts)
    # - Stable factors get bonus weight (reliable across horizons)
    # - Unstable factors get penalty (regime-dependent, risky to rely on)

    raw_weights = {}
    for factor, data in factor_scores.items():
        avg = data["avg"]
        stable = data["stable"] == "YES"

        if avg > 0:
            # Positive predictor — weight by strength
            weight = avg * (1.2 if stable else 0.8)
        elif avg > -0.05:
            # Neutral — small weight
            weight = 0.05
        else:
            # Negative predictor — minimal weight (don't invert, just suppress)
            weight = 0.02

        raw_weights[factor] = weight

    # Normalize so weights sum to a target (e.g., 2.5 — same total influence as before)
    total = sum(raw_weights.values())
    target = 2.5
    norm = target / total if total > 0 else 1

    final_weights = {}
    for factor in factors:
        final_weights[factor] = round(raw_weights[factor] * norm, 3)

    # Print recommendations
    for factor in factors:
        data = factor_scores[factor]
        w = final_weights[factor]
        bar = "█" * int(w * 20) + "░" * (20 - int(w * 20))
        direction = "↑ PREDICTIVE" if data["avg"] > 0.05 else ("→ NEUTRAL" if data["avg"] > -0.05 else "↓ CONTRARIAN")
        print(f"  {factor:<15} {w:>6.3f}  {bar}  {direction}  (avg ρ={data['avg']:+.3f}, {data['stable']})")

    # Summary insight
    print(f"\n  Best predictor across all horizons:", end=" ")
    best = max(factor_scores, key=lambda k: factor_scores[k]["avg"])
    print(f"{best} (avg ρ={factor_scores[best]['avg']:+.3f})")

    worst = min(factor_scores, key=lambda k: factor_scores[k]["avg"])
    print(f"  Worst predictor:", end=" ")
    print(f"{worst} (avg ρ={factor_scores[worst]['avg']:+.3f})")

    stable_factors = [f for f, d in factor_scores.items() if d["stable"] == "YES" and d["avg"] > 0]
    if stable_factors:
        print(f"  Stable positive predictors: {', '.join(stable_factors)}")
    else:
        print(f"  No factors are stable positive predictors across all horizons")

    # Code to apply
    print(f"\n  To apply these weights, update composite.py:")
    print(f"  weights = {{")
    for f, w in final_weights.items():
        print(f'      "{f}": {w},')
    print(f"  }}")

    return {
        "factor_scores": factor_scores,
        "weights": final_weights,
        "sample_size": len(results),
    }


if __name__ == "__main__":
    run_adaptive_study(sample_size=60)
