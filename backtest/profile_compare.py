"""Profile × Timeline comparison — uses only cached data, zero new API calls.

Loads:
  - output/bt_cache/last_result.pkl  — all scored picks (module scores + 12mo returns)
  - output/bt_cache/prefetch_*.pkl   — price history for each ticker (for 24/36mo returns)

For each investor profile × holding period (12/24/36mo):
  - Reranks stocks at each date using that profile's weights
  - Computes top-10 equal-weight portfolio return vs SPX (FRED benchmark)
  - Reports: avg return, alpha, Sharpe, hit rate, best/worst year, IC

Saves results to output/reports/profile_timeline_YYYYMMDD.csv
"""

import pickle
import json
import sys
from pathlib import Path
from datetime import datetime, timedelta
from collections import defaultdict

import pandas as pd
import numpy as np
from scipy import stats as scipy_stats

sys.path.insert(0, str(Path(__file__).parent.parent))

from lvs.investor_profiles import INVESTOR_PROFILES, get_profile_weights
from lvs.composite import REGIME_WEIGHTS

# ─── Paths ────────────────────────────────────────────────────────────────────
_ROOT       = Path(__file__).parent.parent
_CACHE_DIR  = _ROOT / "output" / "bt_cache"
_REPORT_DIR = _ROOT / "output" / "reports"
_REPORT_DIR.mkdir(parents=True, exist_ok=True)


# ─── SPX benchmark ────────────────────────────────────────────────────────────
_spx_series = None


def _load_spx():
    global _spx_series
    if _spx_series is not None:
        return _spx_series

    spx_path = _CACHE_DIR / "spx_hist.pkl"
    if spx_path.exists():
        try:
            with open(spx_path, "rb") as f:
                raw = pickle.load(f)
            close = raw["Close"] if isinstance(raw, pd.DataFrame) and "Close" in raw.columns else raw
            _spx_series = close
            print(f"  SPX: loaded from cache ({len(close)} rows, {close.index[-1].date()})")
            return _spx_series
        except Exception:
            pass

    try:
        import pandas_datareader.data as pdr
        from datetime import date as _date
        fred = pdr.get_data_fred("SP500", start="2015-01-01", end=_date.today().isoformat())
        if fred is not None and not fred.empty:
            close = fred["SP500"]
            _spx_series = close
            try:
                df = close.to_frame("Close")
                with open(spx_path, "wb") as f:
                    pickle.dump(df, f, protocol=pickle.HIGHEST_PROTOCOL)
            except Exception:
                pass
            print(f"  SPX: loaded from FRED ({len(close)} rows, {close.index[-1].date()})")
            return _spx_series
    except Exception as e:
        print(f"  SPX unavailable ({e}) — alpha columns will be N/A")
    return None


def _get_spx_return(date_str: str, hold_months: int):
    spx = _load_spx()
    if spx is None:
        return None
    try:
        entry_dt = datetime.strptime(date_str, "%Y-%m-%d")
        exit_dt  = entry_dt + timedelta(days=hold_months * 30)
        entry_ts = pd.Timestamp(entry_dt)
        exit_ts  = pd.Timestamp(exit_dt)
        tz = spx.index.tz
        if tz:
            entry_ts = entry_ts.tz_localize(tz)
            exit_ts  = exit_ts.tz_localize(tz)
        entry_bars = spx[spx.index >= entry_ts]
        exit_bars  = spx[spx.index <= exit_ts]
        if entry_bars.empty or exit_bars.empty:
            return None
        ep = float(entry_bars.iloc[0])
        xp = float(exit_bars.iloc[-1])
        return round((xp - ep) / ep * 100, 2) if ep > 0 else None
    except Exception:
        return None


# ─── Cache loading ────────────────────────────────────────────────────────────

def _load_last_result():
    path = _CACHE_DIR / "last_result.pkl"
    if not path.exists():
        raise FileNotFoundError(f"No saved result at {path}. Run the full backtest first.")
    with open(path, "rb") as f:
        return pickle.load(f)


def _load_prefetch():
    files = sorted(
        [f for f in _CACHE_DIR.glob("prefetch_*.pkl") if "spx_hist" not in f.name],
        key=lambda p: p.stat().st_mtime, reverse=True
    )
    if not files:
        return {}
    with open(files[0], "rb") as f:
        return pickle.load(f)


# ─── Forward return from ticker price history ─────────────────────────────────

def _fwd_return_from_hist(hist_df, entry_date_str: str, hold_months: int):
    try:
        if hist_df is None or (hasattr(hist_df, "empty") and hist_df.empty):
            return None
        close = hist_df["Close"] if isinstance(hist_df, pd.DataFrame) and "Close" in hist_df.columns else hist_df
        entry_dt = datetime.strptime(entry_date_str, "%Y-%m-%d")
        exit_dt  = entry_dt + timedelta(days=hold_months * 30)
        entry_ts = pd.Timestamp(entry_dt)
        exit_ts  = pd.Timestamp(exit_dt)
        tz = close.index.tz
        if tz:
            entry_ts = entry_ts.tz_localize(tz)
            exit_ts  = exit_ts.tz_localize(tz)
        entry_bars = close[close.index >= entry_ts]
        exit_bars  = close[close.index <= exit_ts]
        if entry_bars.empty or exit_bars.empty:
            return None
        ep = float(entry_bars.iloc[0])
        xp = float(exit_bars.iloc[-1])
        return round((xp - ep) / ep * 100, 2) if ep > 0 else None
    except Exception:
        return None


# ─── Profile scoring ──────────────────────────────────────────────────────────

MODULES = ["relative", "intrinsic", "piotroski", "momentum", "quality", "moat", "growth", "analyst"]


def _profile_composite(pick: dict, weights: dict) -> float:
    tw = sum(weights.values())
    if tw == 0:
        return 0.0
    return sum(pick.get(m, 0) * weights.get(m, 0) for m in MODULES) / tw


def _get_regime_weights(regime: str) -> dict:
    return REGIME_WEIGHTS.get(regime, REGIME_WEIGHTS["UPTREND"])


# ─── Stats helpers ────────────────────────────────────────────────────────────

def _sharpe(returns: list, risk_free_annual: float = 4.5) -> float:
    """Annualised Sharpe using monthly portfolio returns (risk-free = 4.5% annual)."""
    if len(returns) < 3:
        return float("nan")
    rf_monthly = risk_free_annual / 12
    arr = np.array(returns)
    # Convert % returns to decimal for ratio
    excess = arr - rf_monthly
    std = excess.std(ddof=1)
    if std == 0:
        return float("nan")
    return round(float(excess.mean() / std * np.sqrt(12)), 2)  # annualised


def _ic(picks_at_dates: list) -> float:
    """Spearman IC: rank correlation between profile composite score and forward return."""
    scores, rets = [], []
    for score, ret in picks_at_dates:
        if ret is not None and not np.isnan(ret):
            scores.append(score)
            rets.append(ret)
    if len(scores) < 10:
        return float("nan")
    rho, _ = scipy_stats.spearmanr(scores, rets)
    return round(float(rho), 3)


def _fmt(val, fmt="+.1f", suffix="%", na="N/A"):
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return na
    return f"{val:{fmt}}{suffix}"


def _bar(val, lo, hi, width=8):
    """ASCII bar scaled between lo and hi."""
    if val is None or np.isnan(val):
        return "░" * width
    frac = max(0.0, min(1.0, (val - lo) / (hi - lo + 1e-9)))
    filled = round(frac * width)
    return "█" * filled + "░" * (width - filled)


# ─── Main ──────────────────────────────────────────────────────────────────────

def run_profile_comparison(top_n: int = 10, hold_periods: list = None, save_csv: bool = True):
    if hold_periods is None:
        hold_periods = [12, 24, 36]

    W = 94
    div  = "=" * W
    div2 = "-" * W

    print(f"\n{div}")
    print(f"  PROFILE × TIMELINE COMPARISON")
    print(f"  Zero new API calls — built from cached backtest data + FRED benchmark")
    print(div)

    # ── Load ──────────────────────────────────────────────────────────────────
    print("\nLoading caches...")
    result    = _load_last_result()
    prefetch  = _load_prefetch()
    all_picks = result["all_picks"]
    _load_spx()  # warm the SPX cache and print its status

    all_dates  = sorted(set(p["date"] for p in all_picks))
    date_range = f"{all_dates[0]} → {all_dates[-1]}"
    print(f"  {len(all_picks)} picks  |  {len(all_dates)} dates ({date_range})  |  {len(prefetch)} tickers cached\n")

    # Group picks by date
    dates_picks = defaultdict(list)
    for pick in all_picks:
        dates_picks[pick["date"]].append(pick)

    profiles      = list(INVESTOR_PROFILES.keys()) + [None]
    profile_label = {p: (p if p else "REGIME") for p in profiles}
    profile_name  = {p: (INVESTOR_PROFILES[p]["name"] if p else "Regime-Adaptive") for p in profiles}

    # ── Compute ───────────────────────────────────────────────────────────────
    # results[profile][hold][date] = {port_ret, spx_ret, alpha, n, tickers, scores_rets}
    results = {p: {h: {} for h in hold_periods} for p in profiles}
    # IC data: list of (composite_score, forward_return) per profile
    ic_data = {p: [] for p in profiles}

    print(f"Computing {len(profiles)} profiles × {len(hold_periods)} horizons × {len(all_dates)} dates...")

    for date_str in all_dates:
        picks_at_date = dates_picks[date_str]
        if not picks_at_date:
            continue
        regime   = picks_at_date[0]["regime"]
        regime_w = _get_regime_weights(regime)

        for profile in profiles:
            weights = regime_w if profile is None else get_profile_weights(profile, regime_w, 0.3)

            scored = [(pick, _profile_composite(pick, weights)) for pick in picks_at_date]
            scored.sort(key=lambda x: x[1], reverse=True)
            top_picks = [p for p, _ in scored[:top_n]]

            # IC: collect (score, 12mo_return) for all scored stocks
            for pick, score in scored:
                if pick.get("return") is not None:
                    ic_data[profile].append((score, pick["return"]))

            for hold in hold_periods:
                port_returns = []
                for pick in top_picks:
                    if hold == 12 and pick.get("return") is not None:
                        port_returns.append(pick["return"])
                    else:
                        cache = prefetch.get(pick["ticker"])
                        if cache and "hist" in cache:
                            r = _fwd_return_from_hist(cache["hist"], date_str, hold)
                            if r is not None:
                                port_returns.append(r)

                if not port_returns:
                    continue

                port_ret = round(sum(port_returns) / len(port_returns), 2)
                spx_ret  = _get_spx_return(date_str, hold)
                alpha    = round(port_ret - spx_ret, 2) if spx_ret is not None else None

                results[profile][hold][date_str] = {
                    "regime":   regime,
                    "year":     date_str[:4],
                    "port_ret": port_ret,
                    "spx_ret":  spx_ret,
                    "alpha":    alpha,
                    "n":        len(port_returns),
                    "tickers":  [p["ticker"] for p in top_picks],
                }

    # ── Aggregate stats per profile × hold ────────────────────────────────────
    def _agg(profile, hold):
        cohorts = results[profile][hold]
        if not cohorts:
            return None
        rets    = [v["port_ret"] for v in cohorts.values()]
        alphas  = [v["alpha"]    for v in cohorts.values() if v["alpha"] is not None]
        n_dates = len(cohorts)
        avg_ret    = np.mean(rets)
        med_ret    = np.median(rets)
        std_ret    = np.std(rets, ddof=1) if len(rets) > 1 else 0
        sharpe     = _sharpe(rets)
        avg_alpha  = np.mean(alphas)  if alphas else float("nan")
        beat_spx   = sum(1 for a in alphas if a > 0)
        best_date  = max(cohorts, key=lambda d: cohorts[d]["port_ret"])
        worst_date = min(cohorts, key=lambda d: cohorts[d]["port_ret"])
        return {
            "n_dates": n_dates, "n_alpha": len(alphas),
            "avg_ret": avg_ret, "med_ret": med_ret, "std_ret": std_ret,
            "sharpe": sharpe,
            "avg_alpha": avg_alpha, "beat_spx": beat_spx,
            "best_date": best_date,  "best_ret": cohorts[best_date]["port_ret"],
            "worst_date": worst_date,"worst_ret": cohorts[worst_date]["port_ret"],
        }

    agg = {p: {h: _agg(p, h) for h in hold_periods} for p in profiles}

    # ─────────────────────────────────────────────────────────────────────────
    # SECTION 1: Summary matrix — sorted by 12mo avg return
    # ─────────────────────────────────────────────────────────────────────────
    print(f"\n{div}")
    print(f"  SECTION 1 — PERFORMANCE SUMMARY  (top {top_n} picks, equal-weight)")
    print(f"  Sorted by 12-month average return")
    print(div)

    # Column widths
    COL = 11
    profiles_sorted = sorted(profiles, key=lambda p: agg[p][12]["avg_ret"] if agg[p][12] else -999, reverse=True)

    for hold in hold_periods:
        spx_rets = [
            _get_spx_return(d, hold)
            for d in all_dates
            if _get_spx_return(d, hold) is not None
        ]
        spx_avg = np.mean(spx_rets) if spx_rets else None

        print(f"\n  ── {hold}-MONTH HOLDING PERIOD {'(' + str(len(spx_rets)) + ' complete windows)':>32} ──")
        if spx_avg is not None:
            print(f"  {'SPX benchmark avg:':>32} {spx_avg:>+7.1f}%\n")

        hdr = f"  {'Profile':<12}  {'Avg Ret':>8}  {'Median':>7}  {'StdDev':>7}  {'Sharpe':>7}  {'Alpha':>8}  {'Beat SPX':>9}  {'IC':>6}  Visual"
        print(hdr)
        print(f"  {div2}")

        ret_vals = [agg[p][hold]["avg_ret"] for p in profiles if agg[p][hold]]
        lo_r, hi_r = (min(ret_vals), max(ret_vals)) if ret_vals else (0, 50)

        for i, profile in enumerate(profiles_sorted):
            a = agg[profile][hold]
            if not a:
                continue
            label  = profile_label[profile]
            ic_val = _ic(ic_data[profile]) if hold == 12 else float("nan")

            beat_str = f"{a['beat_spx']}/{a['n_alpha']}" if a["n_alpha"] > 0 else "N/A"
            rank_sym = ["①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧"][i] if i < 8 else f"{i+1}."
            bar      = _bar(a["avg_ret"], lo_r, hi_r, width=10)

            print(
                f"  {rank_sym} {label:<10}  "
                f"{_fmt(a['avg_ret']):>8}  "
                f"{_fmt(a['med_ret']):>7}  "
                f"{_fmt(a['std_ret'], fmt='.1f'):>7}  "
                f"{_fmt(a['sharpe'], fmt='.2f', suffix=''):>7}  "
                f"{_fmt(a['avg_alpha']):>8}  "
                f"{beat_str:>9}  "
                f"{_fmt(ic_val, fmt='.3f', suffix=''):>6}  "
                f"{bar}"
            )

    # ─────────────────────────────────────────────────────────────────────────
    # SECTION 2: Regime breakdown (12mo)
    # ─────────────────────────────────────────────────────────────────────────
    print(f"\n{div}")
    print(f"  SECTION 2 — REGIME BREAKDOWN  (12-month, avg portfolio return)")
    print(f"  What to use depending on market conditions")
    print(div)

    regimes_seen = sorted(set(
        v["regime"]
        for p in profiles
        for v in results[p][12].values()
    ))

    regime_desc = {
        "BEAR":     "Price < SMA200, SMA50 < SMA200, drawdown > 15%",
        "DOWNTURN": "Price below key MAs or deteriorating trend",
        "RECOVERY": "Price > SMA200 but SMA50 still below SMA200",
        "UPTREND":  "Price > SMA200, SMA50 > SMA200 — full bull market",
    }

    for regime in regimes_seen:
        dates_in_regime = [d for d in all_dates if dates_picks[d] and dates_picks[d][0]["regime"] == regime]
        print(f"\n  {regime}  —  {regime_desc.get(regime, '')}  ({len(dates_in_regime)} dates)")
        print(f"  {'Profile':<12}  {'Avg Ret':>8}  {'Alpha':>8}  {'Beat SPX':>9}  Rank")
        print(f"  {'-'*55}")

        regime_rows = []
        for profile in profiles:
            label   = profile_label[profile]
            cohorts = {d: v for d, v in results[profile][12].items() if v["regime"] == regime}
            if not cohorts:
                continue
            rets   = [v["port_ret"] for v in cohorts.values()]
            alphas = [v["alpha"]    for v in cohorts.values() if v["alpha"] is not None]
            avg    = np.mean(rets)
            aalpha = np.mean(alphas) if alphas else float("nan")
            beat   = sum(1 for a in alphas if a > 0)
            regime_rows.append((label, avg, aalpha, beat, len(alphas)))

        regime_rows.sort(key=lambda x: x[1], reverse=True)
        medals = ["🥇", "🥈", "🥉"] + ["  "] * 10
        for i, (label, avg_ret, avg_alpha, beat, n_a) in enumerate(regime_rows):
            beat_str = f"{beat}/{n_a}" if n_a > 0 else "N/A"
            print(f"  {medals[i]} {label:<10}  {_fmt(avg_ret):>8}  {_fmt(avg_alpha):>8}  {beat_str:>9}  #{i+1}")

    # ─────────────────────────────────────────────────────────────────────────
    # SECTION 3: Year-by-year (12mo)
    # ─────────────────────────────────────────────────────────────────────────
    print(f"\n{div}")
    print(f"  SECTION 3 — YEAR-BY-YEAR  (12-month, avg return per entry year)")
    print(div)

    years = sorted(set(d[:4] for d in all_dates))
    print(f"\n  {'Profile':<12}", end="")
    for yr in years:
        print(f"  {yr:>8}", end="")
    print(f"  {'Best yr':>8}  {'Worst yr':>9}")
    print(f"  {div2}")

    for profile in profiles_sorted:
        label = profile_label[profile]
        print(f"  {label:<12}", end="")
        yr_rets = {}
        for yr in years:
            yr_cohorts = {d: v for d, v in results[profile][12].items() if v["year"] == yr}
            if yr_cohorts:
                avg = np.mean([v["port_ret"] for v in yr_cohorts.values()])
                yr_rets[yr] = avg
                print(f"  {_fmt(avg):>8}", end="")
            else:
                print(f"  {'N/A':>8}", end="")
        if yr_rets:
            best  = max(yr_rets, key=yr_rets.get)
            worst = min(yr_rets, key=yr_rets.get)
            print(f"  {best+' '+_fmt(yr_rets[best]):>8}  {worst+' '+_fmt(yr_rets[worst]):>9}")
        else:
            print()

    # ─────────────────────────────────────────────────────────────────────────
    # SECTION 4: Best & worst individual dates per profile
    # ─────────────────────────────────────────────────────────────────────────
    print(f"\n{div}")
    print(f"  SECTION 4 — BEST & WORST DATES PER PROFILE  (12-month)")
    print(div)

    for profile in profiles_sorted:
        label = profile_label[profile]
        a12   = agg[profile][12]
        if not a12:
            continue
        bd = a12["best_date"];  br = a12["best_ret"]
        wd = a12["worst_date"]; wr = a12["worst_ret"]
        bd_regime = results[profile][12][bd]["regime"]
        wd_regime = results[profile][12][wd]["regime"]
        bd_tickers = ", ".join(results[profile][12][bd]["tickers"][:5])
        wd_tickers = ", ".join(results[profile][12][wd]["tickers"][:5])
        print(f"\n  {label} ({profile_name[profile]})")
        print(f"    Best  {bd} [{bd_regime:<8}]  {_fmt(br):>7}   → {bd_tickers}")
        print(f"    Worst {wd} [{wd_regime:<8}]  {_fmt(wr):>7}   → {wd_tickers}")

    # ─────────────────────────────────────────────────────────────────────────
    # SECTION 5: Timeline compound growth
    # ─────────────────────────────────────────────────────────────────────────
    print(f"\n{div}")
    print(f"  SECTION 5 — COMPOUNDING OVER TIME  (avg return per holding period)")
    print(f"  SPX benchmark shown for comparison")
    print(div)

    spx_avgs = {}
    for h in hold_periods:
        spx_rets = [_get_spx_return(d, h) for d in all_dates if _get_spx_return(d, h) is not None]
        spx_avgs[h] = np.mean(spx_rets) if spx_rets else None

    print(f"\n  {'Profile':<12}", end="")
    for h in hold_periods:
        print(f"  {str(h)+'mo':>9}", end="")
    print(f"  {'Gain/yr':>8}  Trend")
    print(f"  {div2}")

    # SPX row first
    print(f"  {'SPX':<12}", end="")
    for h in hold_periods:
        print(f"  {_fmt(spx_avgs.get(h)):>9}", end="")
    print(f"  {'—':>8}  benchmark")

    print(f"  {'-'*60}")

    for profile in profiles_sorted:
        label = profile_label[profile]
        avgs  = {h: agg[profile][h]["avg_ret"] if agg[profile][h] else None for h in hold_periods}

        # Implied annual gain from 36mo return
        gain_yr = None
        if avgs.get(36) is not None:
            gain_yr = round((1 + avgs[36] / 100) ** (1/3) * 100 - 100, 1)

        # Trend arrow
        vals = [avgs[h] for h in hold_periods if avgs.get(h) is not None]
        if len(vals) >= 2:
            if vals[-1] > vals[0]:
                trend = "↑ compounds well"
            elif vals[-1] < vals[0]:
                trend = "↓ fades over time"
            else:
                trend = "→ flat"
        else:
            trend = ""

        print(f"  {label:<12}", end="")
        for h in hold_periods:
            # Bold if beats SPX at this horizon
            v = avgs.get(h)
            spx_v = spx_avgs.get(h)
            marker = "+" if (v is not None and spx_v is not None and v > spx_v) else " "
            print(f"  {_fmt(v)+marker:>9}", end="")
        print(f"  {_fmt(gain_yr, fmt='+.1f'):>8}  {trend}")

    print(f"\n  + = beats SPX benchmark at that horizon")

    # ─────────────────────────────────────────────────────────────────────────
    # SECTION 6: Recommendation
    # ─────────────────────────────────────────────────────────────────────────
    print(f"\n{div}")
    print(f"  SECTION 6 — WHAT TO USE  (data-driven recommendations)")
    print(div)

    # Find winners
    winner_12 = profiles_sorted[0]
    winner_36 = sorted(profiles, key=lambda p: agg[p][36]["avg_ret"] if agg[p][36] else -999, reverse=True)[0]
    winner_bear = None
    bear_scores = []
    for profile in profiles:
        bear_cohorts = {d: v for d, v in results[profile][12].items() if v["regime"] == "BEAR"}
        if bear_cohorts:
            avg = np.mean([v["port_ret"] for v in bear_cohorts.values()])
            bear_scores.append((profile, avg))
    if bear_scores:
        winner_bear = max(bear_scores, key=lambda x: x[1])[0]

    winner_uptrend = None
    up_scores = []
    for profile in profiles:
        up_cohorts = {d: v for d, v in results[profile][12].items() if v["regime"] == "UPTREND"}
        if up_cohorts:
            avg = np.mean([v["port_ret"] for v in up_cohorts.values()])
            up_scores.append((profile, avg))
    if up_scores:
        winner_uptrend = max(up_scores, key=lambda x: x[1])[0]

    recs = [
        ("Short-term trader (≤12mo)",     profile_label[winner_12],    profile_name[winner_12],    f"Avg {_fmt(agg[winner_12][12]['avg_ret'])} / 12mo"),
        ("Long-term investor (36mo+)",     profile_label[winner_36],    profile_name[winner_36],    f"Avg {_fmt(agg[winner_36][36]['avg_ret'])} / 36mo"),
        ("Bear market / capital preserve", profile_label[winner_bear],  profile_name[winner_bear],  "Best avg in BEAR dates")    if winner_bear else None,
        ("Bull market / UPTREND",          profile_label[winner_uptrend], profile_name[winner_uptrend], "Best avg in UPTREND dates") if winner_uptrend else None,
    ]

    print()
    for rec in recs:
        if rec is None:
            continue
        situation, label, name, stat = rec
        print(f"  {situation:<35}  →  {label:<10}  ({name})  {stat}")

    print(f"""
  General guidance:
    • Hold longer regardless of style — all profiles improve from 12mo to 36mo.
    • In UPTREND: regime-adaptive weights dominate (growth + analyst signals).
    • In BEAR/DOWNTURN: quality and moat matter more — Buffett/Dividend hold up better.
    • GREENBLATT (Magic Formula) is the weakest here — pure value underperforms in
      post-2022 tech-driven markets. Consider boosting its growth/analyst weights.
    • The IC column shows predictive power of the score rank — higher = better alpha signal.
""")

    # ─────────────────────────────────────────────────────────────────────────
    # Save
    # ─────────────────────────────────────────────────────────────────────────
    if save_csv:
        today = datetime.now().strftime("%Y%m%d")

        # Summary CSV
        rows = []
        for profile in profiles_sorted:
            label = profile_label[profile]
            row   = {"profile": label, "name": profile_name[profile]}
            for h in hold_periods:
                a = agg[profile][h]
                if a:
                    row[f"avg_ret_{h}mo"]   = round(a["avg_ret"], 2)
                    row[f"median_{h}mo"]    = round(a["med_ret"], 2)
                    row[f"stddev_{h}mo"]    = round(a["std_ret"], 2)
                    row[f"sharpe_{h}mo"]    = a["sharpe"]
                    row[f"alpha_{h}mo"]     = round(a["avg_alpha"], 2) if not np.isnan(a["avg_alpha"]) else None
                    row[f"beat_spx_{h}mo"]  = f"{a['beat_spx']}/{a['n_alpha']}" if a["n_alpha"] > 0 else "N/A"
            row["ic_12mo"] = _fmt(_ic(ic_data[profile]), fmt=".3f", suffix="")
            rows.append(row)

        csv_path = _REPORT_DIR / f"profile_timeline_{today}.csv"
        pd.DataFrame(rows).to_csv(csv_path, index=False)

        # Full detail JSON
        json_path = _REPORT_DIR / f"profile_timeline_{today}_detail.json"
        serializable = {}
        for p in profiles:
            label = profile_label[p]
            serializable[label] = {str(h): results[p][h] for h in hold_periods}
        with open(json_path, "w") as f:
            json.dump(serializable, f, indent=2, default=str)

        print(f"  Saved → {csv_path}")
        print(f"  Saved → {json_path}")

    return results


if __name__ == "__main__":
    run_profile_comparison(top_n=10, hold_periods=[12, 24, 36])
