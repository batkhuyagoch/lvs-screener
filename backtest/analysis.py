"""Comprehensive factor analysis and risk metrics for LVS backtest results.

Produces:
1. Per-module IC analysis (Spearman rank correlation × forward return), full + by regime
2. Quintile return analysis — does Q1 beat Q5 for each factor?
3. Risk-adjusted portfolio metrics: Sharpe, Sortino, Calmar, max drawdown
4. Factor kill/keep recommendations based on statistical significance
5. Alphalens IC tear sheet (per module)
6. QuantStats HTML tear sheet (portfolio vs SPX)

Usage:
    from backtest.analysis import run_analysis
    results = run_full_study(sample_size=400)
    run_analysis(results["all_picks"], results["cohorts"])

    # Or with HTML report:
    run_analysis(results["all_picks"], results["cohorts"], output_dir="output/reports")
"""

import numpy as np
import pandas as pd
from scipy import stats
from pathlib import Path

MODULES = ["relative", "intrinsic", "piotroski", "momentum", "quality", "moat", "growth", "analyst"]
REGIMES = ["DOWNTURN", "BEAR", "RECOVERY", "UPTREND"]


# ─── Entry point ─────────────────────────────────────────────────────────────

def run_analysis(all_picks: list, cohorts: list, output_dir: str = None) -> dict:
    """Run comprehensive factor analysis on backtest results.

    Args:
        all_picks:  List of dicts from run_full_study() — all scored stocks with forward returns.
        cohorts:    List of per-period cohort dicts from run_full_study().
        output_dir: Optional path to write HTML/PNG reports.

    Returns:
        dict with keys: ic, quintiles, risk, recommendations
    """
    if not all_picks:
        print("  No picks to analyze.")
        return {}

    out_path = Path(output_dir) if output_dir else Path(__file__).parent.parent / "output" / "reports"
    out_path.mkdir(parents=True, exist_ok=True)

    print(f"\n{'='*90}")
    print(f"  COMPREHENSIVE FACTOR ANALYSIS")
    print(f"  {len(all_picks)} observations | {len(cohorts)} periods")
    print(f"  Reports → {out_path}")
    print(f"{'='*90}\n")

    ic_results       = _module_ic_analysis(all_picks)
    quintile_results = _quintile_analysis(all_picks, cohorts)
    risk_results     = _portfolio_risk_metrics(cohorts)
    recommendations  = _factor_recommendations(ic_results)

    _print_recommendations(recommendations)

    # Multi-period IC analysis (3mo / 6mo / 12mo)
    try:
        _multiperiod_ic_analysis(all_picks, out_path)
    except Exception as e:
        print(f"  Multi-period analysis skipped — {e}")

    # Optional: alphalens per-module IC plots
    try:
        _alphalens_tearsheets(all_picks, out_path)
    except Exception as e:
        print(f"  Alphalens tearsheets skipped — {e}")

    # Optional: QuantStats HTML report
    try:
        _quantstats_report(cohorts, out_path)
    except Exception as e:
        print(f"  QuantStats report skipped — {e}")

    return {
        "ic":              ic_results,
        "quintiles":       quintile_results,
        "risk":            risk_results,
        "recommendations": recommendations,
    }


# ─── 1. Per-module IC analysis ────────────────────────────────────────────────

def _module_ic_analysis(all_picks: list) -> dict:
    """Compute Spearman IC (factor score → 12mo return) for each module, overall and by regime."""

    print(f"{'='*80}")
    print(f"  FACTOR IC ANALYSIS  (Information Coefficient = Spearman rank corr)")
    print(f"{'='*80}\n")

    results = {}

    # ── Global IC ──────────────────────────────────────────────────────────────
    print(f"  {'Module':<14} {'IC (global)':>12} {'t-stat':>8} {'p-val':>8}  {'n':>5}  Signal")
    print(f"  {'-'*60}")

    rets = np.array([p["return"] for p in all_picks])

    for mod in MODULES:
        scores = np.array([p.get(mod, 0) for p in all_picks])
        rho, pval = stats.spearmanr(scores, rets)
        n = len(all_picks)
        # t-statistic for Spearman rho
        t = rho * np.sqrt(n - 2) / np.sqrt(1 - rho**2) if abs(rho) < 1.0 else float("inf")
        sig = "***" if pval < 0.01 else ("**" if pval < 0.05 else ("*" if pval < 0.1 else ""))
        arrow = "↑ KEEP" if rho > 0.02 else ("↓ KILL" if rho < -0.02 else "→ NEUTRAL")
        print(f"  {mod:<14} {rho:>+11.4f}  {t:>+7.2f}  {pval:>8.4f}  {n:>5}  {arrow}{sig}")
        results[mod] = {"global_ic": round(float(rho), 4), "global_p": round(float(pval), 4),
                        "global_t": round(float(t), 3), "n": n}

    # ── IC by regime ──────────────────────────────────────────────────────────
    print(f"\n  IC BY REGIME\n")
    header = f"  {'Module':<14}" + "".join(f"  {r:>12}" for r in REGIMES)
    print(header)
    print(f"  {'-'*14}" + "".join(f"  {'------------':>12}" for _ in REGIMES))

    for mod in MODULES:
        row = f"  {mod:<14}"
        for regime in REGIMES:
            rp = [p for p in all_picks if p["regime"] == regime]
            if len(rp) < 10:
                row += f"  {'n/a':>12}"
                continue
            sc = [p.get(mod, 0) for p in rp]
            rt = [p["return"] for p in rp]
            rho, pval = stats.spearmanr(sc, rt)
            sig = "***" if pval < 0.01 else ("**" if pval < 0.05 else ("*" if pval < 0.1 else ""))
            cell = f"{rho:+.3f}{sig}"
            row += f"  {cell:>12}"
            results[mod].setdefault("by_regime", {})[regime] = {
                "ic": round(float(rho), 4), "p": round(float(pval), 4), "n": len(rp)
            }
        print(row)

    # ── IC time series (rolling 6-period) ──────────────────────────────────────
    print(f"\n  IC TIME SERIES (per test date)\n")
    print(f"  {'Date':<12} {'Regime':<10}", end="")
    for mod in MODULES:
        print(f"  {mod[:6]:>8}", end="")
    print()
    print(f"  {'-'*12} {'-'*10}", end="")
    for _ in MODULES:
        print(f"  {'--------':>8}", end="")
    print()

    dates = sorted(set(p["date"] for p in all_picks))
    ic_ts = {mod: [] for mod in MODULES}

    for date_str in dates:
        dp = [p for p in all_picks if p["date"] == date_str]
        if len(dp) < 10:
            continue
        regime = dp[0]["regime"]
        rt = [p["return"] for p in dp]
        print(f"  {date_str:<12} {regime:<10}", end="")
        for mod in MODULES:
            sc = [p.get(mod, 0) for p in dp]
            rho, _ = stats.spearmanr(sc, rt)
            ic_ts[mod].append(rho)
            sym = "+" if rho > 0.05 else ("-" if rho < -0.05 else "~")
            print(f"  {rho:>+7.3f}{sym}", end="")
        print()

    print(f"\n  Average IC per module over time:")
    for mod in MODULES:
        ts = ic_ts[mod]
        if ts:
            avg = sum(ts) / len(ts)
            icir = avg / (np.std(ts) + 1e-9)  # IC information ratio
            print(f"    {mod:<14}  avg IC = {avg:+.4f}  |  ICIR = {icir:+.3f}")
            results[mod]["avg_ic_ts"] = round(avg, 4)
            results[mod]["icir"] = round(float(icir), 3)

    print()
    return results


# ─── 2. Quintile analysis ─────────────────────────────────────────────────────

def _quintile_analysis(all_picks: list, cohorts: list) -> dict:
    """For each module, rank stocks into 5 bins and compute avg 12mo return per bin."""

    print(f"{'='*80}")
    print(f"  QUINTILE RETURN ANALYSIS")
    print(f"{'='*80}\n")

    spx_avg = (sum(c["spx_return"] for c in cohorts) / len(cohorts)) if cohorts else 0.0
    results = {}

    for mod in MODULES:
        print(f"  {mod.upper()} — sorted by factor score into 5 bins")
        sorted_picks = sorted(all_picks, key=lambda p: p.get(mod, 0), reverse=True)
        q_size = max(1, len(sorted_picks) // 5)

        labels = ["Q1 (top)", "Q2", "Q3", "Q4", "Q5 (bot)"]
        q_results = []

        print(f"  {'Bin':<10} {'Avg Score':>10} {'Avg Return':>12} {'vs SPX':>10} {'Win%':>8} {'n':>5}")
        print(f"  {'-'*55}")

        for qi in range(5):
            start = qi * q_size
            end = (start + q_size) if qi < 4 else len(sorted_picks)
            q = sorted_picks[start:end]

            avg_score = sum(p.get(mod, 0) for p in q) / len(q)
            avg_ret   = sum(p["return"] for p in q) / len(q)
            wins      = sum(1 for p in q if p["return"] > 0)
            win_pct   = wins / len(q) * 100

            q_results.append({
                "bin": labels[qi], "avg_score": round(avg_score, 1),
                "avg_return": round(avg_ret, 2), "vs_spx": round(avg_ret - spx_avg, 2),
                "win_pct": round(win_pct, 1), "n": len(q),
            })
            print(f"  {labels[qi]:<10} {avg_score:>9.1f}% {avg_ret:>+11.1f}% "
                  f"{avg_ret - spx_avg:>+9.1f}% {win_pct:>7.0f}% {len(q):>5}")

        q1_r = q_results[0]["avg_return"]
        q5_r = q_results[4]["avg_return"]
        spread = q1_r - q5_r
        verdict = "✓ PREDICTIVE" if spread > 5 else ("✗ ANTI-PRED" if spread < -5 else "~ WEAK")
        print(f"  Q1-Q5 spread: {spread:+.1f}%  [{verdict}]\n")
        results[mod] = {"quintiles": q_results, "q1_q5_spread": round(spread, 2)}

    return results


# ─── 3. Portfolio risk metrics ────────────────────────────────────────────────

def _portfolio_risk_metrics(cohorts: list) -> dict:
    """Compute Sharpe, Sortino, Calmar, and max drawdown from cohort returns."""

    print(f"{'='*80}")
    print(f"  PORTFOLIO RISK METRICS")
    print(f"{'='*80}\n")

    if not cohorts:
        print("  No cohort data.")
        return {}

    # Use equally-weighted returns as the portfolio series
    port_rets = np.array([c["eq_return"] / 100 for c in cohorts])
    spx_rets  = np.array([c["spx_return"] / 100 for c in cohorts])
    alphas    = port_rets - spx_rets

    # Annualize: cohorts are ~monthly entry points → use monthly periods
    n = len(port_rets)
    ann_factor = 12  # monthly → annual

    # Mean and std
    mean_port = float(np.mean(port_rets))
    std_port  = float(np.std(port_rets, ddof=1))
    mean_spx  = float(np.mean(spx_rets))
    std_spx   = float(np.std(spx_rets, ddof=1))

    # Sharpe (risk-free ≈ 4% annual → 0.33% monthly)
    rf_monthly = 0.04 / 12
    sharpe = (mean_port - rf_monthly) / std_port * np.sqrt(ann_factor) if std_port > 0 else 0.0
    spx_sharpe = (mean_spx - rf_monthly) / std_spx * np.sqrt(ann_factor) if std_spx > 0 else 0.0

    # Sortino (downside deviation only)
    downside = port_rets[port_rets < rf_monthly] - rf_monthly
    downside_std = float(np.sqrt(np.mean(downside**2))) if len(downside) > 0 else std_port
    sortino = (mean_port - rf_monthly) / downside_std * np.sqrt(ann_factor) if downside_std > 0 else 0.0

    # Max drawdown (on cumulative returns)
    cum_ret = np.cumprod(1 + port_rets)
    rolling_max = np.maximum.accumulate(cum_ret)
    drawdowns = (cum_ret - rolling_max) / rolling_max
    max_dd = float(np.min(drawdowns))

    spx_cum = np.cumprod(1 + spx_rets)
    spx_rolling_max = np.maximum.accumulate(spx_cum)
    spx_drawdowns = (spx_cum - spx_rolling_max) / spx_rolling_max
    spx_max_dd = float(np.min(spx_drawdowns))

    # Calmar (annualized return / max drawdown)
    ann_ret = float((cum_ret[-1] ** (ann_factor / n)) - 1) if n > 0 else 0.0
    calmar = ann_ret / abs(max_dd) if max_dd < 0 else 0.0

    # Alpha metrics
    avg_alpha = float(np.mean(alphas))
    alpha_win_rate = float(np.sum(alphas > 0) / n)

    # Information ratio
    alpha_std = float(np.std(alphas, ddof=1))
    ir = avg_alpha / alpha_std * np.sqrt(ann_factor) if alpha_std > 0 else 0.0

    results = {
        "n_periods": n,
        "ann_return": round(ann_ret * 100, 2),
        "sharpe": round(sharpe, 3),
        "sortino": round(sortino, 3),
        "calmar": round(calmar, 3),
        "max_drawdown": round(max_dd * 100, 2),
        "avg_alpha": round(avg_alpha * 100, 2),
        "alpha_win_rate": round(alpha_win_rate * 100, 1),
        "ir": round(ir, 3),
        "spx_sharpe": round(spx_sharpe, 3),
        "spx_max_dd": round(spx_max_dd * 100, 2),
    }

    print(f"  Metric              Portfolio    SPX")
    print(f"  {'-'*42}")
    print(f"  Annualized return   {ann_ret*100:>+9.1f}%    {(spx_cum[-1]**(ann_factor/n)-1)*100:>+6.1f}%")
    print(f"  Sharpe ratio        {sharpe:>+9.3f}    {spx_sharpe:>+6.3f}")
    print(f"  Sortino ratio       {sortino:>+9.3f}    n/a")
    print(f"  Calmar ratio        {calmar:>+9.3f}    n/a")
    print(f"  Max drawdown        {max_dd*100:>+9.1f}%    {spx_max_dd*100:>+6.1f}%")
    print(f"  Avg monthly alpha   {avg_alpha*100:>+9.2f}%")
    print(f"  Alpha win rate      {alpha_win_rate*100:>9.1f}%")
    print(f"  Info ratio (ann)    {ir:>+9.3f}")
    print(f"  Periods tested      {n:>9}")
    print()

    # Regime-level risk metrics
    print(f"  RISK METRICS BY REGIME\n")
    print(f"  {'Regime':<12} {'n':>4}  {'Avg Ret':>8}  {'Sharpe':>7}  {'MaxDD':>7}  {'AvgAlpha':>9}  {'AlphaWin%':>10}")
    print(f"  {'-'*66}")

    for regime in REGIMES:
        rc = [c for c in cohorts if c["regime"] == regime]
        if not rc:
            continue
        rp = np.array([c["eq_return"] / 100 for c in rc])
        rs = np.array([c["spx_return"] / 100 for c in rc])
        ra = rp - rs
        r_mean = float(np.mean(rp))
        r_std = float(np.std(rp, ddof=1)) if len(rp) > 1 else 1.0
        r_sharpe = (r_mean - rf_monthly) / r_std * np.sqrt(ann_factor) if r_std > 0 else 0.0
        r_cum = np.cumprod(1 + rp)
        r_rm = np.maximum.accumulate(r_cum)
        r_dd = float(np.min((r_cum - r_rm) / r_rm)) if len(r_cum) > 0 else 0.0
        r_alpha = float(np.mean(ra))
        r_aw = float(np.sum(ra > 0) / len(ra)) * 100

        results.setdefault("by_regime", {})[regime] = {
            "n": len(rc), "avg_ret": round(r_mean * 100, 2),
            "sharpe": round(r_sharpe, 3), "max_dd": round(r_dd * 100, 2),
            "avg_alpha": round(r_alpha * 100, 2), "alpha_win_rate": round(r_aw, 1),
        }
        print(f"  {regime:<12} {len(rc):>4}  {r_mean*100:>+7.1f}%  {r_sharpe:>+6.3f}  "
              f"{r_dd*100:>+6.1f}%  {r_alpha*100:>+8.2f}%  {r_aw:>9.0f}%")

    print()
    return results


# ─── 4. Factor recommendations ───────────────────────────────────────────────

def _factor_recommendations(ic_results: dict) -> list:
    """Generate kill/keep/boost recommendations based on IC analysis."""
    recommendations = []
    for mod in MODULES:
        ic_data = ic_results.get(mod, {})
        global_ic = ic_data.get("global_ic", 0)
        global_p  = ic_data.get("global_p", 1)
        avg_ic_ts = ic_data.get("avg_ic_ts", global_ic)
        icir      = ic_data.get("icir", 0)

        if global_ic > 0.04 and global_p < 0.05:
            action = "KEEP"
            reason = f"IC={global_ic:+.3f}*** significant at 5%"
        elif global_ic > 0.02:
            action = "KEEP"
            reason = f"IC={global_ic:+.3f} (marginal positive signal)"
        elif global_ic < -0.04 and global_p < 0.05:
            action = "KILL"
            reason = f"IC={global_ic:+.3f}*** destroys alpha"
        elif global_ic < -0.02:
            action = "KILL"
            reason = f"IC={global_ic:+.3f} (marginal negative signal)"
        else:
            action = "NEUTRAL"
            reason = f"IC={global_ic:+.3f} (no reliable signal)"

        # Check regime-specific signals
        regime_signals = {}
        for regime, rdata in ic_data.get("by_regime", {}).items():
            r_ic = rdata.get("ic", 0)
            r_p  = rdata.get("p", 1)
            sig = "***" if r_p < 0.01 else ("**" if r_p < 0.05 else ("*" if r_p < 0.1 else ""))
            regime_signals[regime] = f"{r_ic:+.3f}{sig}"

        recommendations.append({
            "module": mod,
            "action": action,
            "reason": reason,
            "global_ic": global_ic,
            "icir": icir,
            "regime_signals": regime_signals,
        })

    return recommendations


def _print_recommendations(recommendations: list):
    print(f"{'='*80}")
    print(f"  FACTOR KILL/KEEP RECOMMENDATIONS")
    print(f"{'='*80}\n")

    print(f"  {'Module':<14} {'Action':<10} {'ICIR':>7}  Reason")
    print(f"  {'-'*70}")
    for r in recommendations:
        icon = "✓" if r["action"] == "KEEP" else ("✗" if r["action"] == "KILL" else "~")
        print(f"  {r['module']:<14} {icon} {r['action']:<8}  {r['icir']:>+6.3f}  {r['reason']}")

    print(f"\n  Regime-specific IC matrix:")
    header = f"  {'Module':<14}" + "".join(f"  {r:>10}" for r in REGIMES)
    print(header)
    for r in recommendations:
        row = f"  {r['module']:<14}"
        for regime in REGIMES:
            val = r["regime_signals"].get(regime, "  n/a")
            row += f"  {val:>10}"
        print(row)
    print()


# ─── 5. Alphalens IC tearsheets ───────────────────────────────────────────────

def _alphalens_tearsheets(all_picks: list, out_path: Path):
    """Build alphalens factor_data manually and produce per-module IC plots."""
    try:
        import alphalens
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        raise ImportError("alphalens-reloaded not installed: pip install alphalens-reloaded")

    print(f"  Building alphalens factor_data for {len(MODULES)} modules...")

    # Build long-form DataFrame: (date, asset) as index
    rows = []
    for p in all_picks:
        rows.append({
            "date":   pd.Timestamp(p["date"]),
            "asset":  p["ticker"],
            "return": p["return"] / 100,  # alphalens expects fractional returns
            **{mod: p.get(mod, np.nan) for mod in MODULES},
        })
    df = pd.DataFrame(rows)
    df = df.dropna(subset=["return"])

    # alphalens factor_data format:
    # MultiIndex (date, asset), columns: factor, 1D, 5D, ... (forward return periods)
    # We only have one period (12mo), so we manually construct the structure.
    # Use alphalens.utils.get_clean_factor() equivalent via manual construction.

    for mod in MODULES:
        mod_df = df[["date", "asset", mod, "return"]].dropna()
        if len(mod_df) < 50:
            print(f"    {mod}: insufficient data, skipping")
            continue

        # Build factor_data MultiIndex Series
        factor_data = mod_df.set_index(["date", "asset"])[mod]
        forward_returns = mod_df.set_index(["date", "asset"])["return"].rename("12M")

        # Combine into alphalens-compatible factor_data DataFrame
        factor_df = pd.concat([factor_data.rename("factor"), forward_returns], axis=1)
        factor_df.index.names = ["date", "asset"]

        # Quantize into 5 bins
        factor_df["factor_quantile"] = pd.qcut(
            factor_df["factor"], q=5, labels=False, duplicates="drop"
        ) + 1

        try:
            # IC Analysis
            fig, axes = plt.subplots(2, 2, figsize=(14, 10))
            fig.suptitle(f"LVS Factor Analysis — {mod.upper()} module", fontsize=14)

            # IC time series
            ax1 = axes[0, 0]
            ic_by_date = {}
            for date, grp in factor_df.groupby(level=0):
                if len(grp) < 10:
                    continue
                rho, _ = stats.spearmanr(grp["factor"].values, grp["12M"].values)
                ic_by_date[date] = rho
            ic_series = pd.Series(ic_by_date).sort_index()
            ic_series.plot(ax=ax1, kind="bar", color=["green" if v > 0 else "red" for v in ic_series])
            ax1.axhline(0, color="black", linewidth=0.8)
            ax1.set_title(f"IC by Period (mean={ic_series.mean():+.3f})")
            ax1.set_ylabel("Spearman IC")
            ax1.tick_params(axis="x", rotation=45, labelsize=7)

            # Quintile mean returns
            ax2 = axes[0, 1]
            q_means = factor_df.groupby("factor_quantile")["12M"].mean() * 100
            q_means.plot(ax=ax2, kind="bar", color="steelblue")
            ax2.axhline(0, color="black", linewidth=0.8)
            ax2.set_title("Mean 12M Return by Quintile")
            ax2.set_ylabel("Return (%)")
            ax2.set_xlabel("Quintile (1=lowest score)")

            # IC distribution
            ax3 = axes[1, 0]
            ax3.hist(ic_series.values, bins=15, color="steelblue", edgecolor="white")
            ax3.axvline(0, color="red", linewidth=1)
            ax3.axvline(ic_series.mean(), color="green", linewidth=1.5, linestyle="--",
                        label=f"Mean={ic_series.mean():+.3f}")
            ax3.set_title("IC Distribution")
            ax3.set_xlabel("Spearman IC")
            ax3.legend()

            # Cumulative IC
            ax4 = axes[1, 1]
            ic_series.cumsum().plot(ax=ax4)
            ax4.axhline(0, color="red", linewidth=0.8)
            ax4.set_title("Cumulative IC Over Time")
            ax4.set_ylabel("Cumulative IC")

            plt.tight_layout()
            fname = out_path / f"ic_{mod}.png"
            plt.savefig(fname, dpi=120, bbox_inches="tight")
            plt.close(fig)
            print(f"    {mod}: IC plot saved → {fname.name}")

        except Exception as e:
            print(f"    {mod}: plot failed — {e}")
            plt.close("all")

    print()


# ─── 6. QuantStats HTML report ───────────────────────────────────────────────

def _quantstats_report(cohorts: list, out_path: Path):
    """Generate QuantStats HTML tear sheet from cohort returns."""
    try:
        import quantstats as qs
    except ImportError:
        raise ImportError("quantstats not installed: pip install quantstats")

    if not cohorts:
        return

    # Build monthly returns series (use cohort date as period start → approximate monthly)
    port_data = {}
    bench_data = {}
    for c in cohorts:
        date = pd.Timestamp(c["date"])
        port_data[date]  = c["eq_return"] / 100
        bench_data[date] = c["spx_return"] / 100

    port_series  = pd.Series(port_data).sort_index()
    bench_series = pd.Series(bench_data).sort_index()

    # QuantStats expects daily frequency for best metrics — we have monthly
    # Still works but some metrics will be approximations
    print(f"  Generating QuantStats report...")

    # Text metrics summary
    print(f"\n  QUANTSTATS METRICS SUMMARY")
    print(f"  {'Metric':<28} {'Portfolio':>12}  {'SPX':>10}")
    print(f"  {'-'*55}")

    def _qs_metric(label, fn, series, bench=None):
        try:
            v = fn(series) if bench is None else fn(series, benchmark=bench)
            return float(v) if not isinstance(v, pd.Series) else float(v.iloc[-1])
        except Exception:
            return None

    metrics = [
        ("Sharpe Ratio",       lambda s: qs.stats.sharpe(s, rf=0.04/12, periods=12)),
        ("Sortino Ratio",      lambda s: qs.stats.sortino(s, rf=0.04/12, periods=12)),
        ("Calmar Ratio",       lambda s: qs.stats.calmar(s)),
        ("Max Drawdown",       lambda s: qs.stats.max_drawdown(s) * 100),
        ("Avg Win (%)",        lambda s: qs.stats.avg_win(s) * 100),
        ("Avg Loss (%)",       lambda s: qs.stats.avg_loss(s) * 100),
        ("Win Rate (%)",       lambda s: qs.stats.win_rate(s) * 100),
        ("Volatility (ann.)", lambda s: qs.stats.volatility(s, periods=12) * 100),
        ("CAGR (%)",           lambda s: qs.stats.cagr(s, periods=12) * 100),
        ("Omega Ratio",        lambda s: qs.stats.omega(s, rf=0.04/12)),
    ]

    for label, fn in metrics:
        p_val = _qs_metric(label, fn, port_series)
        b_val = _qs_metric(label, fn, bench_series)
        p_str = f"{p_val:>+10.3f}" if p_val is not None else "         n/a"
        b_str = f"{b_val:>+8.3f}" if b_val is not None else "       n/a"
        print(f"  {label:<28} {p_str}  {b_str}")

    # HTML full report
    try:
        html_path = out_path / "quantstats_report.html"
        qs.reports.html(
            port_series,
            benchmark=bench_series,
            rf=0.04 / 12,
            output=str(html_path),
            title="LVS Screener Performance",
            download_filename=str(html_path),
        )
        print(f"\n  QuantStats HTML report saved → {html_path}")
    except Exception as e:
        print(f"  HTML report failed (text metrics above are still valid) — {e}")

    print()


# ─── Multi-period IC analysis ─────────────────────────────────────────────────

def _multiperiod_ic_analysis(all_picks: list, out_path: Path):
    """Show IC stability over early vs late cohorts + holding period guidance."""
    print(f"{'='*80}")
    print(f"  MULTI-PERIOD IC ANALYSIS  (early vs late cohort + holding period guidance)")
    print(f"{'='*80}\n")

    if not all_picks:
        return

    dates = sorted(set(p["date"] for p in all_picks))
    early_dates = set(dates[:len(dates)//2])
    late_dates  = set(dates[len(dates)//2:])

    print(f"  Factor IC stability: early cohorts vs late cohorts")
    print(f"  {'Module':<14} {'IC global':>9} {'IC early':>9} {'IC late':>9}  {'Δ':>7}  Verdict")
    print(f"  {'-'*72}")

    for mod in MODULES:
        all_mod    = [p for p in all_picks if p.get(mod) is not None and p.get(mod, 0) != 0]
        early_mod  = [p for p in all_mod if p["date"] in early_dates]
        late_mod   = [p for p in all_mod if p["date"] in late_dates]

        def _ic(picks):
            if len(picks) < 10:
                return None
            rho, _ = stats.spearmanr([p.get(mod, 0) for p in picks], [p["return"] for p in picks])
            return float(rho) if not np.isnan(rho) else None

        ic_all   = _ic(all_mod)
        ic_early = _ic(early_mod)
        ic_late  = _ic(late_mod)

        if ic_all is None:
            continue

        delta = (ic_late - ic_early) if (ic_early is not None and ic_late is not None) else None

        if ic_all > 0.05 and delta is not None and delta > 0:
            verdict = "✓ improving"
        elif ic_all > 0.02:
            verdict = "~ weak +"
        elif ic_all < -0.05 and delta is not None and delta < 0:
            verdict = "✗ worsening"
        elif ic_all < -0.02:
            verdict = "✗ persistent -"
        else:
            verdict = "~ flat/noise"

        e_s = f"{ic_early:>+8.3f}" if ic_early is not None else "      n/a"
        l_s = f"{ic_late:>+8.3f}"  if ic_late  is not None else "      n/a"
        d_s = f"{delta:>+6.3f}"    if delta     is not None else "    n/a"
        print(f"  {mod:<14} {ic_all:>+8.3f}  {e_s}  {l_s}  {d_s}  {verdict}")

    print(f"\n  Early = {sorted(early_dates)[0]}–{sorted(early_dates)[-1]}")
    print(f"  Late  = {sorted(late_dates)[0]}–{sorted(late_dates)[-1]}")

    print(f"\n  OPTIMAL HOLDING PERIOD BY FACTOR")
    print(f"  {'Factor':<14}  Best horizon    Reasoning")
    print(f"  {'-'*68}")
    guidance = [
        ("analyst",   "1–3 months",   "Revisions front-run near-term re-ratings (fast decay after 3mo)"),
        ("momentum",  "3–6 months",   "Momentum persists ~6mo then mean-reverts to fundamentals"),
        ("growth",    "6–12 months",  "Revenue/EPS compounding takes quarters to reflect in price"),
        ("intrinsic", "12–24 months", "Value gap closes with earnings recovery or re-rating catalyst"),
        ("relative",  "6–12 months",  "Peer divergence mean-reverts across a full earnings cycle"),
        ("piotroski", "12+ months",   "Financial health improvement is slow and sticky"),
        ("quality",   "12+ months",   "Quality premium realized through lower max drawdown over time"),
        ("moat",      "3–5 years",    "Moat compounds but backtest window too short to capture it"),
    ]
    for mod, horizon, reason in guidance:
        print(f"  {mod:<14}  {horizon:<16}  {reason}")
    print()

    # Alphalens synthetic multi-period
    try:
        _alphalens_multiperiod(all_picks, out_path)
    except Exception as e:
        print(f"  Alphalens multi-period skipped — {e}\n")


def _alphalens_multiperiod(all_picks: list, out_path: Path):
    """Build synthetic price matrix and run alphalens for 3mo/6mo/12mo IC."""
    try:
        import alphalens
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return

    rows = []
    for p in all_picks:
        rows.append({
            "date": pd.Timestamp(p["date"]),
            "asset": p["ticker"],
            "composite": p.get("composite", 0),
            "return_12m": p["return"] / 100,
        })
    df = pd.DataFrame(rows).dropna()
    if len(df) < 50:
        return

    assets_all = sorted(df["asset"].unique())

    # Build synthetic price: entry = 100, exit 12mo later = 100*(1+ret)
    price_rows = {}
    for _, row in df.iterrows():
        d = row["date"]
        t = row["asset"]
        exit_d = d + pd.DateOffset(months=12)
        price_rows.setdefault(d, {})[t] = 100.0
        price_rows.setdefault(exit_d, {})[t] = 100.0 * (1 + row["return_12m"])

    prices_df = (pd.DataFrame(price_rows).T
                   .sort_index()
                   .reindex(columns=assets_all)
                   .interpolate(method="time")
                   .ffill()
                   .fillna(100))

    factor = df.set_index(["date", "asset"])["composite"]

    try:
        factor_data = alphalens.utils.get_clean_factor_and_forward_returns(
            factor=factor, prices=prices_df,
            quantiles=5, periods=(63, 126, 252),
            filter_zscore=20, max_loss=0.5,
        )

        mean_ret, _ = alphalens.performance.mean_return_by_quantile(
            factor_data, by_date=False, by_group=False, demeaned=False
        )

        fig, axes = plt.subplots(1, 3, figsize=(16, 5))
        fig.suptitle("LVS Composite — Mean Return by Quintile across Holding Periods", fontsize=13)
        period_labels = {"63D": "3 months", "126D": "6 months", "252D": "12 months"}

        for ax, col in zip(axes, mean_ret.columns):
            vals = mean_ret[col] * 100
            vals.plot(kind="bar", ax=ax, color=["green" if v > 0 else "red" for v in vals])
            ax.axhline(0, color="black", linewidth=0.8)
            ax.set_title(period_labels.get(str(col), str(col)))
            ax.set_xlabel("Quintile (1=lowest score)")
            ax.set_ylabel("Mean return (%)")
            ax.tick_params(axis="x", rotation=0)

        plt.tight_layout()
        fname = out_path / "multiperiod_quintiles.png"
        plt.savefig(fname, dpi=120, bbox_inches="tight")
        plt.close(fig)
        print(f"  Alphalens multi-period chart → {fname.name}")

        ic_table = alphalens.performance.factor_information_coefficient(factor_data)
        print(f"\n  Composite IC by holding period (alphalens):")
        print(f"  {'Period':<12} {'Mean IC':>9} {'ICIR':>9} {'t-stat':>9}")
        print(f"  {'-'*44}")
        for col in ic_table.columns:
            ic_vals = ic_table[col].dropna()
            if len(ic_vals) < 3:
                continue
            m = float(ic_vals.mean())
            s = float(ic_vals.std())
            icir = m / s if s > 0 else 0
            t = m / (s / np.sqrt(len(ic_vals))) if s > 0 else 0
            print(f"  {period_labels.get(str(col), str(col)):<12} {m:>+8.4f}  {icir:>+8.3f}  {t:>+8.2f}")
        print()

    except Exception as e:
        print(f"  Alphalens computation failed — {e}")
        plt.close("all")
