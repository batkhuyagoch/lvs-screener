"""Walk-forward Weight Optimizer — professional factor calibration.

What quant firms actually do:
1. Compute Information Coefficient (IC) = Spearman(factor_score, forward_return)
   per factor, per regime, across rolling historical windows
2. Weight factors proportional to their IC, regularized toward prior beliefs
3. Walk-forward validate: train on old data, test on unseen new data
   If test IC ≈ train IC → real signal. If test IC << train IC → overfit.
4. Repeat quarterly. Never refit on future data (that's cheating).

Our implementation:
- Collect module scores + forward returns from historical cohorts
- Per profile: optimize weights that maximize IC vs 24mo returns
- Regularize toward profile priors (preserves philosophical intent)
- Walk-forward: train on first N cohorts, test on last M cohorts
- Output: data-improved weights per profile + IC comparison
"""

import numpy as np
from scipy import stats
from scipy.optimize import minimize

FACTORS = ["relative", "intrinsic", "piotroski", "momentum", "quality", "moat"]


# ─── Information Coefficient ─────────────────────────────────────────────────

def compute_ic(factor_scores: list, returns: list) -> tuple:
    """Compute Information Coefficient = Spearman rank correlation.

    IC > 0.05 = weak signal worth using
    IC > 0.10 = moderate — real predictive power
    IC > 0.20 = strong — institutional-grade signal
    IC < 0    = factor is inverting — suppress or flip

    Returns (ic, p_value)
    """
    if len(factor_scores) < 5:
        return 0.0, 1.0
    rho, pval = stats.spearmanr(factor_scores, returns)
    return float(rho), float(pval)


def ic_table(records: list, regime_filter: str = None) -> dict:
    """Compute IC for each factor across all records.

    records: list of dicts with keys [relative, intrinsic, ..., return, regime]
    Returns: {factor: {"ic": float, "pval": float, "n": int}}
    """
    if regime_filter:
        records = [r for r in records if r.get("regime") == regime_filter]

    results = {}
    for f in FACTORS:
        scores = [r[f] for r in records if f in r and r.get("return") is not None]
        rets = [r["return"] for r in records if f in r and r.get("return") is not None]
        if len(scores) >= 5:
            ic, pval = compute_ic(scores, rets)
            results[f] = {"ic": round(ic, 4), "pval": round(pval, 4), "n": len(scores)}
        else:
            results[f] = {"ic": 0.0, "pval": 1.0, "n": len(scores)}
    return results


def ic_to_weight(ic: float) -> float:
    """Convert IC to a weight signal (0 to 1 scale).

    Positive IC → positive weight proportional to strength.
    Negative IC → near zero (don't invert — just suppress).
    """
    if ic > 0.20:
        return 1.0
    elif ic > 0.10:
        return 0.7
    elif ic > 0.05:
        return 0.4
    elif ic > 0.0:
        return 0.2
    elif ic > -0.05:
        return 0.1  # neutral — small weight
    else:
        return 0.05  # negative IC — suppress but don't zero out


# ─── Weight Optimizer ─────────────────────────────────────────────────────────

def _composite_from_weights(records: list, weights: np.ndarray) -> list:
    """Compute composite score for each record given weight array."""
    w = dict(zip(FACTORS, weights))
    tw = sum(w.values())
    if tw == 0:
        return [0.0] * len(records)
    return [
        sum(r.get(f, 0) * w[f] for f in FACTORS) / tw
        for r in records
    ]


def optimize_weights(
    records: list,
    prior_weights: dict,
    regularization: float = 0.3,
    bounds: tuple = (0.01, 2.0),
) -> dict:
    """Find weights that maximize IC vs forward returns.

    Uses L-BFGS-B gradient descent with:
    - Objective: -Spearman(composite, return)  [maximize IC]
    - Regularization: + λ * ||w - w_prior||²   [stay close to prior beliefs]
    - Bounds: each weight ∈ [0.01, 2.0]

    Args:
        records: list of dicts with factor scores + "return" key
        prior_weights: starting point weights (e.g. investor profile)
        regularization: λ — 0 = pure data fit, 1.0 = pure prior, 0.3 = balanced
        bounds: (min, max) for each weight

    Returns:
        Optimized weight dict
    """
    returns = [r["return"] for r in records if r.get("return") is not None]
    valid_records = [r for r in records if r.get("return") is not None]

    if len(valid_records) < 10:
        return prior_weights  # Not enough data — keep prior

    prior_arr = np.array([prior_weights.get(f, 0.3) for f in FACTORS])

    def objective(w):
        composites = _composite_from_weights(valid_records, w)
        rho, _ = stats.spearmanr(composites, returns)
        ic_term = -rho  # maximize IC → minimize negative IC
        reg_term = regularization * np.sum((w - prior_arr) ** 2)
        return ic_term + reg_term

    result = minimize(
        objective,
        x0=prior_arr.copy(),
        method="L-BFGS-B",
        bounds=[(bounds[0], bounds[1])] * len(FACTORS),
        options={"maxiter": 500, "ftol": 1e-9},
    )

    optimized = dict(zip(FACTORS, result.x))
    return {k: round(float(v), 3) for k, v in optimized.items()}


# ─── Walk-Forward Validation ──────────────────────────────────────────────────

def walk_forward_validate(
    records: list,
    prior_weights: dict,
    train_ratio: float = 0.6,
    regularization: float = 0.3,
) -> dict:
    """Walk-forward validation: train on old data, test on unseen new data.

    Professional standard: if test IC ≈ train IC → real signal.
    If test IC << train IC → overfitting to historical noise.

    Args:
        records: chronologically ordered list of factor + return dicts
        prior_weights: investor profile weights as starting point
        train_ratio: fraction of cohorts to use for training (e.g. 0.6 = 60%)
        regularization: L2 penalty toward prior weights

    Returns:
        dict with train/test IC, optimized weights, overfitting assessment
    """
    # Sort by date (ensure chronological order)
    sorted_records = sorted(records, key=lambda x: x.get("date", ""))
    n = len(sorted_records)
    split = int(n * train_ratio)

    if split < 10 or (n - split) < 5:
        return {
            "error": f"Insufficient data: {n} records, need ≥ 20",
            "train_n": split, "test_n": n - split
        }

    train = sorted_records[:split]
    test = sorted_records[split:]

    # Compute IC on train set with prior weights
    train_returns = [r["return"] for r in train if r.get("return") is not None]
    train_composites_prior = _composite_from_weights(
        [r for r in train if r.get("return") is not None],
        np.array([prior_weights.get(f, 0.3) for f in FACTORS])
    )
    prior_train_ic, _ = compute_ic(train_composites_prior, train_returns)

    # Optimize on train set
    optimized_weights = optimize_weights(train, prior_weights, regularization)
    opt_arr = np.array([optimized_weights.get(f, 0.3) for f in FACTORS])

    # Evaluate on TRAIN (in-sample)
    train_composites_opt = _composite_from_weights(
        [r for r in train if r.get("return") is not None], opt_arr
    )
    train_ic_opt, train_p = compute_ic(train_composites_opt, train_returns)

    # Evaluate on TEST (out-of-sample — the honest measure)
    test_valid = [r for r in test if r.get("return") is not None]
    test_returns = [r["return"] for r in test_valid]
    test_composites_prior = _composite_from_weights(
        test_valid, np.array([prior_weights.get(f, 0.3) for f in FACTORS])
    )
    test_composites_opt = _composite_from_weights(test_valid, opt_arr)

    prior_test_ic, _ = compute_ic(test_composites_prior, test_returns)
    opt_test_ic, test_p = compute_ic(test_composites_opt, test_returns)

    # Overfitting assessment
    ic_decay = train_ic_opt - opt_test_ic  # how much IC drops out-of-sample
    if ic_decay < 0.05:
        overfit = "LOW — out-of-sample IC holds well"
    elif ic_decay < 0.15:
        overfit = "MODERATE — some decay, still usable"
    else:
        overfit = "HIGH — optimized weights may be curve-fit to noise"

    return {
        "train_n": len(train),
        "test_n": len(test),
        "prior_weights": prior_weights,
        "optimized_weights": optimized_weights,
        # Prior performance
        "prior_train_ic": round(prior_train_ic, 4),
        "prior_test_ic": round(prior_test_ic, 4),
        # Optimized performance
        "opt_train_ic": round(train_ic_opt, 4),
        "opt_test_ic": round(opt_test_ic, 4),
        # Assessment
        "ic_improvement_train": round(train_ic_opt - prior_train_ic, 4),
        "ic_improvement_test": round(opt_test_ic - prior_test_ic, 4),
        "ic_decay": round(ic_decay, 4),
        "overfit_assessment": overfit,
        "train_p": round(train_p, 4),
        "test_p": round(test_p, 4),
    }


# ─── Full Profile Calibration Study ──────────────────────────────────────────

def run_calibration_study(
    records: list,
    hold_months: int = 24,
    regularization: float = 0.3,
    train_ratio: float = 0.6,
):
    """Full walk-forward calibration across all investor profiles + regimes.

    This is the professional workflow:
    1. IC table: which factors actually predict returns (by regime)?
    2. Per-profile walk-forward: does optimizing improve out-of-sample IC?
    3. Regime-conditional: separate calibration for each market regime
    4. Suggested updated weights: data-anchored, philosophy-constrained

    Args:
        records: output of run_full_study() all_picks list (with all 6 module scores)
        hold_months: which return window to optimize for (12, 24, or 36)
        regularization: 0.3 = 70% data / 30% prior (professional default)
        train_ratio: 0.6 = 60% train, 40% test

    Usage:
        from backtest.full_study import run_full_study
        from lvs.weight_optimizer import run_calibration_study

        result = run_full_study(sample_size=80)
        run_calibration_study(result["all_picks"], hold_months=24)
    """
    from lvs.investor_profiles import INVESTOR_PROFILES

    print(f"\n{'='*90}")
    print(f"  PROFESSIONAL WEIGHT CALIBRATION STUDY")
    print(f"  IC-based walk-forward optimization | {hold_months}mo returns | λ={regularization}")
    print(f"  Train/test split: {int(train_ratio*100)}% / {int((1-train_ratio)*100)}%")
    print(f"{'='*90}\n")

    # ── 1. Global IC table ─────────────────────────────────────────────────
    valid = [r for r in records if r.get("return") is not None and all(f in r for f in FACTORS)]
    print(f"  Dataset: {len(valid)} stock×date observations\n")

    print(f"  INFORMATION COEFFICIENT TABLE — Which factors predict {hold_months}mo returns?")
    print(f"  (IC > 0.10 = usable signal | IC > 0.20 = strong | IC < 0 = harmful)\n")

    regimes = [None, "DOWNTURN", "BEAR", "RECOVERY", "UPTREND"]
    regime_labels = ["ALL", "DOWNTURN", "BEAR", "RECOVERY", "UPTREND"]

    # Header
    print(f"  {'Factor':<12}", end="")
    for label in regime_labels:
        print(f"  {label:>12}", end="")
    print()
    print(f"  {'-'*80}")

    global_ics = {}  # factor → ic
    for f in FACTORS:
        print(f"  {f:<12}", end="")
        for regime in regimes:
            subset = [r for r in valid if regime is None or r.get("regime") == regime]
            if len(subset) >= 5:
                scores = [r[f] for r in subset]
                rets = [r["return"] for r in subset]
                ic, pval = compute_ic(scores, rets)
                sig = "***" if pval < 0.01 else ("**" if pval < 0.05 else ("*" if pval < 0.1 else " "))
                print(f"  {ic:>+7.3f}{sig:1}", end="")
                if regime is None:
                    global_ics[f] = ic
            else:
                print(f"  {'N/A':>8} ", end="")
        print()

    print(f"\n  *** p<0.01  ** p<0.05  * p<0.10\n")

    # IC-implied weights (data-only, no priors)
    print(f"  IC-implied weights (pure data, no philosophical prior):")
    ic_weights = {f: ic_to_weight(global_ics.get(f, 0)) for f in FACTORS}
    for f in FACTORS:
        w = ic_weights[f]
        ic = global_ics.get(f, 0)
        bar = "█" * int(w * 10) + "░" * (10 - int(w * 10))
        print(f"    {f:<12} {w:.2f}  {bar}  IC={ic:>+.3f}")

    # ── 2. Per-profile walk-forward calibration ────────────────────────────
    print(f"\n{'='*90}")
    print(f"  WALK-FORWARD CALIBRATION PER INVESTOR PROFILE")
    print(f"  Optimizes weights on TRAIN set, validates on UNSEEN TEST set")
    print(f"{'='*90}\n")

    profile_results = {}

    for profile_key, profile in INVESTOR_PROFILES.items():
        prior_w = profile["weights"]

        wf = walk_forward_validate(valid, prior_w, train_ratio, regularization)
        profile_results[profile_key] = wf

        if "error" in wf:
            print(f"  {profile_key}: {wf['error']}")
            continue

        opt_w = wf["optimized_weights"]
        improvement = wf["ic_improvement_test"]

        print(f"  {profile_key} ({profile['name']})")
        print(f"    Train IC:  prior={wf['prior_train_ic']:>+.3f} → optimized={wf['opt_train_ic']:>+.3f}  "
              f"(+{wf['ic_improvement_train']:.3f} in-sample)")
        print(f"    Test IC:   prior={wf['prior_test_ic']:>+.3f} → optimized={wf['opt_test_ic']:>+.3f}  "
              f"({improvement:>+.3f} out-of-sample)")
        print(f"    Overfitting: {wf['overfit_assessment']}")

        # Show weight changes
        print(f"    Weight changes (prior → optimized):")
        for f in FACTORS:
            old = prior_w.get(f, 0.3)
            new = opt_w.get(f, 0.3)
            delta = new - old
            direction = "↑" if delta > 0.1 else ("↓" if delta < -0.1 else "→")
            print(f"      {f:<12} {old:.2f} → {new:.2f}  {direction} ({delta:>+.2f})")
        print()

    # ── 3. Regime-conditional calibration ─────────────────────────────────
    print(f"{'='*90}")
    print(f"  REGIME-CONDITIONAL IC (what actually predicts in each market condition)")
    print(f"{'='*90}\n")

    regime_optimal_weights = {}
    for regime in ["DOWNTURN", "BEAR", "RECOVERY", "UPTREND"]:
        subset = [r for r in valid if r.get("regime") == regime]
        if len(subset) < 10:
            print(f"  {regime}: insufficient data ({len(subset)} records)")
            continue

        # IC for each factor in this regime
        regime_ics = {}
        for f in FACTORS:
            scores = [r[f] for r in subset]
            rets = [r["return"] for r in subset]
            ic, pval = compute_ic(scores, rets)
            regime_ics[f] = (ic, pval)

        # IC-implied weights for this regime
        r_weights = {f: ic_to_weight(regime_ics[f][0]) for f in FACTORS}
        regime_optimal_weights[regime] = r_weights

        print(f"  {regime} ({len(subset)} observations):")
        for f in FACTORS:
            ic, pval = regime_ics[f]
            w = r_weights[f]
            sig = "***" if pval < 0.01 else ("**" if pval < 0.05 else ("*" if pval < 0.1 else ""))
            bar = "█" * int(w * 10) + "░" * (10 - int(w * 10))
            print(f"    {f:<12} IC={ic:>+.3f}{sig}  → weight {w:.2f}  {bar}")
        print()

    # ── 4. Practical recommendations ──────────────────────────────────────
    print(f"{'='*90}")
    print(f"  WHAT TO DO WITH THESE RESULTS")
    print(f"{'='*90}\n")

    print(f"  1. REGIME_WEIGHTS in composite.py — update to data-calibrated values:")
    for regime, w in regime_optimal_weights.items():
        items = ", ".join(f'"{f}": {w[f]}' for f in FACTORS)
        print(f"     \"{regime}\": {{{items}}}")

    print(f"\n  2. Profile weight suggestions (test IC improvement > 0):")
    for key, wf in profile_results.items():
        if "error" in wf or wf["ic_improvement_test"] <= 0:
            continue
        opt_w = wf["optimized_weights"]
        items = ", ".join(f'"{f}": {opt_w[f]}' for f in FACTORS)
        print(f"     \"{key}\": {{{items}}}  # +{wf['ic_improvement_test']:.3f} test IC vs prior")

    print(f"\n  3. Factors to suppress (negative IC in current regime):")
    current_subset = [r for r in valid if r.get("regime") == "DOWNTURN"]
    if current_subset:
        for f in FACTORS:
            scores = [r[f] for r in current_subset]
            rets = [r["return"] for r in current_subset]
            if len(scores) >= 5:
                ic, _ = compute_ic(scores, rets)
                if ic < -0.05:
                    print(f"     {f}: IC={ic:>+.3f} in DOWNTURN → weight ≤ 0.1")

    print(f"\n  4. Re-run quarterly or when regime changes.")
    print(f"     More data = better calibration. Target: 200+ observations per regime.")
    print()

    return {
        "ic_table": global_ics,
        "profile_results": profile_results,
        "regime_optimal_weights": regime_optimal_weights,
        "ic_weights": ic_weights,
        "n_records": len(valid),
    }


# ─── Quick IC study (no backtest needed) ─────────────────────────────────────

def quick_ic_study(records: list):
    """Print IC table only — fast version for spot-checking."""
    valid = [r for r in records if r.get("return") is not None and all(f in r for f in FACTORS)]
    print(f"\nIC Table ({len(valid)} observations):")
    print(f"{'Factor':<12} {'IC':>8} {'p':>8} {'Signal':>12} {'Suggested weight':>16}")
    print("-" * 60)
    for f in FACTORS:
        scores = [r[f] for r in valid]
        rets = [r["return"] for r in valid]
        ic, pval = compute_ic(scores, rets)
        sig = "***" if pval < 0.01 else ("**" if pval < 0.05 else ("*" if pval < 0.1 else "no sig"))
        w = ic_to_weight(ic)
        interp = "STRONG" if ic > 0.2 else ("USE" if ic > 0.05 else ("SUPPRESS" if ic < -0.05 else "NEUTRAL"))
        print(f"{f:<12} {ic:>+8.3f} {pval:>8.4f} {sig:>12} {w:>10.2f} ({interp})")
