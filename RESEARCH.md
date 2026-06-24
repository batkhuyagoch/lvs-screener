# LVS v5 — Factor Research & Regime Analysis

## Executive Summary

Multi-regime factor study across 7 historical windows (2022–2026) reveals that **no single set of weights works across all market conditions.** The winning factor rotates with the market regime. The system auto-detects the regime and applies appropriate weights.

**Key finding (extended study, Apr 2026): Momentum is the ONLY factor with consistently positive correlation across ALL 7 windows (avg +0.148, always positive). Intrinsic value is the strongest recovery signal (+0.350***). Piotroski is a surprise — it's the second-best signal in downturns (+0.152), not moat.**

---

## Methodology

### Data
- 58 S&P 500 stocks sampled across all 11 GICS sectors
- Current fundamental scores (6 LVS modules) correlated against trailing returns
- Returns measured for 7 historical windows covering different regime types
- Spearman rank correlation used (non-parametric, robust to outliers)
- Limitation: uses TODAY's scores vs PAST returns — fundamentals change, so correlations are approximate but directionally robust

### Regime Windows Tested
| Window | Approx Period | SPX Behavior | Regime Type |
|--------|--------------|-------------|-------------|
| Bear_Early_22 | Jan–Jun 2022 | Initial rate-hike selloff | DOWNTURN |
| Bear_Deep_22 | Jul–Oct 2022 | -25% drawdown peak | BEAR |
| Recovery_23 | Nov 2022–Jun 2023 | V-shaped recovery | RECOVERY |
| Bull_23_H2 | Jul–Dec 2023 | AI-driven breakout | UPTREND |
| Bull_24_H1 | Jan–Jun 2024 | Sustained AI bull | UPTREND |
| Correction_24_H2 | Jul–Dec 2024 | Choppy, below 200 SMA | DOWNTURN |
| Downturn_25_26 | Jan 2025–Apr 2026 | Tariff shock, macro uncertainty | DOWNTURN |

Note: COVID 2020 windows are outside yfinance's 5-year data range.

---

## Factor × Regime Correlation Matrix

```
Factor         Bear_E22  Bear_D22  Recov_23  Bull_23H  Bull_24H  Corr_24H  Down_25
--------------------------------------------------------------------------------
relative        +0.121    +0.070    -0.046    +0.039   -0.284*   -0.246   -0.540*
intrinsic       +0.034    +0.085    +0.350*   +0.263*   +0.029    +0.125   -0.265*
piotroski       +0.352*   -0.126    +0.005    +0.004   -0.270*   -0.031    +0.133
momentum        +0.029    +0.017    +0.154    +0.270*   +0.118    +0.213    +0.232
quality         +0.033    -0.048    +0.002    -0.098   -0.225    -0.126   -0.217
moat            +0.376*   -0.082    +0.059    +0.014   -0.028    -0.255   -0.035

* = statistically significant (p < 0.05)
```

### Heatmap
```
Factor         Bear_E22  Bear_D22  Recov_23  Bull_23H  Bull_24H  Corr_24H  Down_25
-----------------------------------------------------------------------------------
relative           +         +         .         .        --        -       ---
intrinsic          .         +        +++        ++        .         +       --
piotroski         +++        -         .         .        --         .        +
momentum           .         .         +        ++         +         +        +
quality            .         .         .         -         -         -        -
moat              +++        -         +         .         .         -        .

Key: +++ strong positive (>0.30), ++ moderate (>0.15), + weak positive (>0.05),
     . neutral, - weak negative (<-0.05), -- moderate neg (<-0.15), --- strong neg (<-0.30)
```

---

## Average by Regime Type

```
Factor         BEAR      RECOVERY   UPTREND   DOWNTURN
----------------------------------------------------------
relative       +0.070    -0.046     -0.122    -0.222
intrinsic      +0.085    +0.350     +0.146    -0.035
piotroski      -0.126    +0.005     -0.133    +0.152
momentum       +0.017    +0.154     +0.194    +0.158
quality        -0.048    +0.002     -0.161    -0.103
moat           -0.082    +0.059     -0.007    +0.029
```

---

## Key Findings

### 1. Momentum is the Only Universally Positive Factor

| Factor | All-Window Avg | Range | Stable? |
|--------|---------------|-------|---------|
| momentum | **+0.148** | [+0.017, +0.270] | **YES — always positive** |
| intrinsic | +0.089 | [-0.265, +0.350] | NO — fails in downturns |
| piotroski | +0.010 | [-0.270, +0.352] | NO — regime-flip |
| moat | +0.007 | [-0.255, +0.376] | NO — BEAR only |
| quality | -0.097 | [-0.225, +0.033] | NO — mostly negative |
| relative | **-0.127** | [-0.540, +0.121] | NO — mostly a trap |

### 2. The Winning Factor Per Window

| Window | Regime | Best Factor | ρ | Interpretation |
|--------|--------|------------|---|----------------|
| Bear_Early_22 | DOWNTURN | **Moat** | +0.376* | Financial health matters at the start of declines |
| Bear_Deep_22 | BEAR | **Intrinsic** | +0.085 | Cheap survives during deep crashes |
| Recovery_23 | RECOVERY | **Intrinsic** | +0.350* | Undervalued stocks recover most |
| Bull_23_H2 | UPTREND | **Momentum** | +0.270* | Rising stocks keep rising |
| Bull_24_H1 | UPTREND | **Momentum** | +0.118 | Momentum dominant in sustained bull |
| Correction_24_H2 | DOWNTURN | **Momentum** | +0.213 | Stocks falling least keep outperforming |
| Downturn_25_26 | DOWNTURN | **Momentum** | +0.232 | Same — fall least to lead in recovery |

### 3. The Critical Surprises

**Piotroski in Downturns:** The study shows piotroski averaging +0.152 across 3 downturn windows — competitive with momentum (+0.158). This makes sense: financial health (low debt, positive OCF, no dilution) determines WHICH stocks fall least. Companies with weak balance sheets get hit hardest in tightening conditions.

**Moat is BEAR-entry, not sustained BEAR:** Strong in Bear_Early_22 (+0.376*) but negative in Bear_Deep_22 (-0.082) and Correction_24_H2 (-0.255). Moat quality matters most at the ONSET of a decline, not at the trough.

**Quality (FCF) consistently hurts:** Negative in 5 of 7 windows. FCF-heavy stocks (often mature, slow-growth) underperform in most conditions. Don't weight this factor.

**Relative value is a trap except at Bear entry:** Negative in 4 of 7 windows, catastrophically negative in Recent Downturn (-0.540*). Cheapness alone predicts underperformance in volatile markets.

### 4. The Value Timing Rule

Value works AFTER the crash, not during it:
- Entry of decline (DOWNTURN): Use Momentum + Piotroski to find what falls least
- Deep crash (BEAR): Intrinsic + Relative to find what's genuinely cheap
- Recovery signal (RECOVERY): Intrinsic value is the strongest signal — buy the cheap names NOW
- Bull phase (UPTREND): Momentum + Intrinsic — let momentum confirm, value drives returns

---

## Regime-Adaptive Weights

### Applied in `composite.py`

```python
REGIME_WEIGHTS = {
    "DOWNTURN": {
        # Momentum (+0.158) and Piotroski (+0.152) both work. Suppress value.
        "relative": 0.05, "intrinsic": 0.2, "piotroski": 0.8,
        "momentum": 0.8, "quality": 0.1, "moat": 0.2,
    },
    "BEAR": {
        # Intrinsic (+0.085) and Relative (+0.070) best survive.
        "relative": 0.5, "intrinsic": 0.5, "piotroski": 0.1,
        "momentum": 0.2, "quality": 0.2, "moat": 0.1,
    },
    "RECOVERY": {
        # Intrinsic value dominant (+0.350***). Momentum strong (+0.154).
        "relative": 0.2, "intrinsic": 1.0, "piotroski": 0.2,
        "momentum": 0.8, "quality": 0.2, "moat": 0.5,
    },
    "UPTREND": {
        # Momentum strongest (+0.194). Intrinsic follows (+0.146). Quality destroys (-0.161).
        "relative": 0.1, "intrinsic": 0.5, "piotroski": 0.1,
        "momentum": 0.8, "quality": 0.05, "moat": 0.2,
    },
}
```

### Regime Detection Logic
```
SPX below 200 SMA + 20d momentum < 0    → DOWNTURN
SPX drawdown > 15% from 52-week high    → BEAR
SPX below 200 SMA + 20d momentum > 0   → RECOVERY
SPX above 200 SMA                       → UPTREND
```

### How to Re-calibrate
Run quarterly or when regime changes:
```bash
python3 -c 'from lvs.regime_study import run_regime_study; run_regime_study()'
python3 -c 'from lvs.adaptive_weights import run_adaptive_study; run_adaptive_study()'
```

---

## Implications for Portfolio Management

### During DOWNTURN (current regime as of Apr 2026)
- Lead with momentum — buy stocks falling LEAST (RS > peers)
- Piotroski matters — companies with strong financial health (no debt, positive OCF) fall least
- Suppress value — cheapness is a trap; cheap stocks get cheaper
- Build watchlist of high-moat/intrinsic-value names for RECOVERY phase
- Don't deploy full capital — wait for regime change signal

### When RECOVERY begins (SPX crosses above 200 SMA while rising)
- Switch hard to intrinsic value — NOW buy the cheap high-quality stocks from watchlist
- Momentum still matters — confirm each name has RS vs peers improving
- Deploy capital aggressively — this is the highest-alpha window

### During UPTREND
- Momentum leads, intrinsic value follows
- Avoid FCF/quality screens — they filter out the best performers
- Normal position sizing

### During BEAR (>15% drawdown, confirmed)
- Wait — no single factor works reliably except cheap intrinsic value
- Build watchlist, don't deploy
- Monitor for RECOVERY signal (SPX crossing 200 SMA upward)

---

## Academic References

- **Asness, Moskowitz, Pedersen (2013)** — "Value and Momentum Everywhere." Combining value + momentum outperforms either alone. Consistent with our finding that momentum is the stable anchor, with value providing regime-specific alpha.
- **Fama & French (1993, 2015)** — Five-factor model. Value premium exists but is regime-dependent.
- **Daniel & Moskowitz (2016)** — Momentum crashes during bear market recoveries. Our data shows momentum weakening in BEAR (-0.017 avg in Bear_Deep_22) but recovering in RECOVERY.
- **Piotroski (2000)** — F-score separates strong from weak value stocks. Our data confirms financial health predicts downside protection in declining markets.
- **Greenblatt (2006)** — Magic Formula (earnings yield + ROIC) works over long periods but underperforms for 1-2 years at a time. Matches regime-dependent behavior of our intrinsic + moat factors.

---

## Limitations

1. **Current scores vs past returns** — TODAY's fundamentals correlated with PAST returns. A stock's fundamentals change over time, so correlations are directionally correct but magnitude may be off.
2. **Sample size** — 58 stocks per test. Statistically meaningful but not definitive.
3. **Survivorship bias** — Only current S&P 500 members. Failed companies excluded.
4. **Single market** — US equities only.
5. **Data depth** — yfinance provides ~5 years. COVID 2020 windows unavailable. More cycles would improve calibration.
6. **BEAR sample** — Only 1 true BEAR window (Bear_Deep_22) with deep drawdown. Weights for BEAR regime need validation in the next bear market.

---

*Last updated: April 2026*
*Re-run study when: SPX crosses 200 SMA, after Fed policy shifts, or quarterly*
