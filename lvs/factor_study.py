"""Factor Attribution Study — Which modules actually predict forward returns?

Tests each module individually against realized 12-month returns
to determine which factors have genuine predictive power.

This answers: "Should we equal-weight all 6 modules, or does
momentum alone predict better than the full composite?"
"""

import yfinance as yf
import numpy as np
from scipy import stats
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

from lvs.data import get_stock_data, clear_cache
from lvs.composite import score_stock
from lvs.universe import get_universe


def _get_return(ticker, months=12):
    """Get trailing N-month return for a stock."""
    try:
        hist = yf.Ticker(ticker).history(period="2y")
        if len(hist) < months * 21:
            return None
        close = hist["Close"]
        # Return from N months ago to now
        offset = months * 21  # approx trading days
        if len(close) < offset:
            return None
        old_price = float(close.iloc[-offset])
        new_price = float(close.iloc[-1])
        if old_price <= 0:
            return None
        return round((new_price - old_price) / old_price * 100, 2)
    except Exception:
        return None


def run_factor_study(sample_size=50, max_workers=5):
    """Run factor attribution study.

    Scores a sample of stocks, gets their trailing 12-month returns,
    and computes correlation between each factor and actual returns.
    """
    universe = get_universe()
    # Sample diverse stocks across the universe
    step = max(1, len(universe) // sample_size)
    sample = universe[::step][:sample_size]

    print(f"Factor Study: scoring {len(sample)} stocks...")
    clear_cache()

    # Score all stocks
    results = []

    def process(ticker):
        data = get_stock_data(ticker)
        if not data.get("valid"):
            return None
        scored = score_stock(data)
        if not scored.get("valid"):
            return None
        ret = _get_return(ticker, 12)
        if ret is None:
            return None
        return {
            "ticker": ticker,
            "return_12m": ret,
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
                result = future.result()
                if result:
                    results.append(result)
            except Exception:
                pass

    print(f"Got {len(results)} stocks with scores + returns\n")

    if len(results) < 10:
        print("Not enough data for meaningful analysis.")
        return None

    # Compute Spearman correlation for each factor vs 12-month return
    returns = [r["return_12m"] for r in results]

    factors = {
        "composite": [r["composite"] for r in results],
        "relative": [r["relative"] for r in results],
        "intrinsic": [r["intrinsic"] for r in results],
        "piotroski": [r["piotroski"] for r in results],
        "momentum": [r["momentum"] for r in results],
        "quality": [r["quality"] for r in results],
        "moat": [r["moat"] for r in results],
    }

    print(f"{'Factor':<15} {'Spearman':>10} {'p-value':>10} {'Significant':>12} {'Interpretation'}")
    print("-" * 70)

    correlations = {}
    for name, values in factors.items():
        try:
            rho, pval = stats.spearmanr(values, returns)
            sig = "YES" if pval < 0.05 else ("weak" if pval < 0.10 else "no")
            interp = ""
            if rho > 0.2:
                interp = "STRONG predictor"
            elif rho > 0.1:
                interp = "Moderate predictor"
            elif rho > 0.05:
                interp = "Weak predictor"
            elif rho > -0.05:
                interp = "No prediction"
            elif rho > -0.1:
                interp = "Weak NEGATIVE"
            else:
                interp = "CONTRARIAN signal"

            correlations[name] = {"rho": rho, "pval": pval}
            print(f"{name:<15} {rho:>+10.3f} {pval:>10.4f} {sig:>12} {interp}")
        except Exception:
            print(f"{name:<15} {'ERROR':>10}")

    # Quintile analysis for the best predictor
    best_factor = max(correlations, key=lambda k: abs(correlations[k]["rho"]))
    print(f"\n{'='*70}")
    print(f"Best predictor: {best_factor} (rho={correlations[best_factor]['rho']:+.3f})")
    print(f"{'='*70}\n")

    # Quintile analysis
    sorted_by_factor = sorted(results, key=lambda r: r[best_factor], reverse=True)
    n = len(sorted_by_factor)
    q_size = n // 5

    if q_size >= 2:
        print(f"Quintile Analysis — {best_factor}:")
        print(f"{'Quintile':<12} {'Avg Score':>10} {'Avg Return':>12} {'Win Rate':>10} {'Stocks':>8}")
        print("-" * 55)

        for qi in range(5):
            start = qi * q_size
            end = start + q_size if qi < 4 else n
            quintile = sorted_by_factor[start:end]
            avg_score = sum(r[best_factor] for r in quintile) / len(quintile)
            avg_ret = sum(r["return_12m"] for r in quintile) / len(quintile)
            wins = sum(1 for r in quintile if r["return_12m"] > 0)
            win_rate = wins / len(quintile) * 100

            label = f"Q{qi+1}" + (" (top)" if qi == 0 else (" (bottom)" if qi == 4 else ""))
            print(f"{label:<12} {avg_score:>9.1f}% {avg_ret:>+11.1f}% {win_rate:>9.0f}% {len(quintile):>8}")

        # Q1 vs Q5 spread
        q1 = sorted_by_factor[:q_size]
        q5 = sorted_by_factor[-q_size:]
        q1_ret = sum(r["return_12m"] for r in q1) / len(q1)
        q5_ret = sum(r["return_12m"] for r in q5) / len(q5)
        print(f"\nQ1-Q5 spread: {q1_ret - q5_ret:+.1f}% (positive = factor works)")

    # Recommended weights
    print(f"\n{'='*70}")
    print(f"Recommended Module Weights (based on predictive power):")
    print(f"{'='*70}")
    total_abs_rho = sum(max(abs(v["rho"]), 0.01) for v in correlations.values())
    for name in ["relative", "intrinsic", "piotroski", "momentum", "quality", "moat"]:
        if name in correlations:
            rho = correlations[name]["rho"]
            # Weight by absolute correlation, but penalize negative correlation
            raw_weight = max(abs(rho), 0.01) * (1 if rho > 0 else 0.3)
            norm_weight = raw_weight / total_abs_rho * 6  # Normalize to sum ≈ 6
            print(f"  {name:<15} weight: {norm_weight:.2f}  (rho={rho:+.3f})")

    return {"correlations": correlations, "results": results, "n": len(results)}


if __name__ == "__main__":
    run_factor_study(sample_size=50)
