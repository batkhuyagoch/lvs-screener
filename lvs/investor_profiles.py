"""Investor profile definitions — different philosophies weight the 6 modules differently.

Each profile encodes a famous investor's approach as module weights.
At scoring time, the profile blends with the current regime weights
(default 70% profile / 30% regime) so the style is preserved but
the market condition moderates extremes.

Usage:
    from lvs.investor_profiles import INVESTOR_PROFILES, get_profile_weights, list_profiles

    # Get blended weights for Graham in current regime
    w = get_profile_weights("GRAHAM")

    # Pure profile, no regime influence
    w = get_profile_weights("GRAHAM", regime_blend=0.0)

    # List all profiles
    list_profiles()
"""

# ──────────────────────────────────────────────────────────────────────────────
# Profile definitions
# Each weight is 0–1, relative influence (not required to sum to anything).
# They get normalized at scoring time.
# ──────────────────────────────────────────────────────────────────────────────

INVESTOR_PROFILES = {

    "GRAHAM": {
        "name": "Benjamin Graham",
        "era": "1930s–1970s",
        "style": "Deep Value",
        "tagline": "Buy dollar bills for 50 cents. Margin of safety above all.",
        "description": (
            "Buys statistically cheap stocks: P/E < 15, P/B < 1.5, Graham Number > price. "
            "Requires 40%+ margin of safety. Cares about balance sheet strength (low debt, "
            "current ratio > 2). Indifferent to price momentum — actually prefers unloved stocks. "
            "Works best in RECOVERY and BEAR bottoms. Underperforms in momentum-driven markets."
        ),
        "best_regime": "RECOVERY",
        "worst_regime": "DOWNTURN",
        "weights": {
            "relative":  1.0,  # P/E, P/B, Graham number — core of Graham's method
            "intrinsic": 0.9,  # Margin of safety — the central concept
            "piotroski": 0.6,  # Balance sheet health (low debt, current ratio)
            "momentum":  0.05, # Doesn't care. Prefers stocks others have abandoned.
            "quality":   0.3,  # Some FCF stability
            "moat":      0.2,  # Asset-rich companies, not moat-focused
            "growth":    0.1,  # Static valuation; growth is irrelevant to Graham
            "analyst":   0.1,  # Ignores Wall Street consensus
            "technical": 0.05, # Ignores price action entirely
        },
        "rules": [
            "Avoid stocks with D/E > 1.0",
            "Require P/E < 15 AND P/B < 1.5 for entry",
            "Never pay more than Graham Number (√(22.5 × EPS × BVPS))",
            "Require at least 10 years of positive earnings",
            "Diversify broadly: 20–30 stocks, no single bet > 5%",
            "Sell when price reaches intrinsic value (don't hold for moat)",
        ],
    },

    "BUFFETT": {
        "name": "Warren Buffett",
        "era": "1960s–present",
        "style": "Quality at Fair Price (QAFP)",
        "tagline": "Wonderful company at a fair price. Hold forever.",
        "description": (
            "Prioritizes wide economic moats above all: durable competitive advantages "
            "that produce consistently high ROE and FCF for decades. Will pay a fair price "
            "(not a bargain price) for exceptional quality. Hates capital-intensive businesses. "
            "Seeks pricing power, brand loyalty, network effects, switching costs. "
            "Ignores short-term momentum entirely."
        ),
        "best_regime": "UPTREND",
        "worst_regime": "BEAR",
        "weights": {
            "relative":  0.2,  # Price matters but won't sacrifice quality for cheapness
            "intrinsic": 0.6,  # Fair valuation required
            "piotroski": 0.4,  # Financial health, but moat companies are usually healthy
            "momentum":  0.1,  # Ignores. "Markets are voting machines short-term."
            "quality":   0.7,  # FCF quality is essential — cash is real earnings
            "moat":      1.0,  # THE primary factor. "Never invest without a moat."
            "growth":    0.5,  # Wants consistent long-term earnings compounding
            "analyst":   0.2,  # Pays some attention to earnings estimates
            "technical": 0.05, # Ignores price action entirely
        },
        "rules": [
            "Only invest in businesses you understand completely",
            "ROE > 15% for 10+ consecutive years",
            "Gross margin stable or expanding over 5 years (pricing power)",
            "Long-term debt < 5x annual FCF",
            "Management must think like owners (low share dilution)",
            "Avoid airlines, commodities, and capital-intensive industries",
        ],
    },

    "LYNCH": {
        "name": "Peter Lynch",
        "era": "1977–1990 (Magellan Fund)",
        "style": "GARP — Growth at a Reasonable Price",
        "tagline": "Invest in what you know. PEG < 1 is the sweet spot.",
        "description": (
            "Cares most about earnings growth momentum combined with reasonable valuation. "
            "PEG ratio (P/E ÷ earnings growth rate) < 1 = undervalued growth. "
            "Loves 'tenbagger' potential: undiscovered companies growing 15–30% per year "
            "that Wall Street hasn't noticed. Sector diversification by finding growth anywhere. "
            "More tolerant of risk than Graham if growth thesis is solid."
        ),
        "best_regime": "UPTREND",
        "worst_regime": "BEAR",
        "weights": {
            "relative":  0.5,  # PEG ratio: value relative to growth rate
            "intrinsic": 0.6,  # Growth-adjusted intrinsic value
            "piotroski": 0.3,  # Basic financial health
            "momentum":  0.8,  # Earnings momentum: accelerating EPS growth
            "quality":   0.5,  # FCF supports earnings
            "moat":      0.4,  # Niche moats (category killers, local monopolies)
            "growth":    0.9,  # GARP is fundamentally about earnings growth rate
            "analyst":   0.6,  # Earnings revisions confirm the growth thesis
            "technical": 0.15, # Some price awareness for entry timing
        },
        "rules": [
            "PEG ratio < 1.0 is the primary screen",
            "Earnings growth 15–30%/yr: fast enough to grow, slow enough to sustain",
            "Avoid 'diworsification': companies expanding outside core competency",
            "Know the business: visit stores, use products, talk to competitors",
            "Small/mid-cap bias: institutions can't own them yet",
            "Sell when PEG > 2.0 or story changes",
        ],
    },

    "GREENBLATT": {
        "name": "Joel Greenblatt",
        "era": "1985–present (Gotham Capital)",
        "style": "Magic Formula — Earnings Yield + ROIC",
        "tagline": "Good companies at cheap prices. Rank everything.",
        "description": (
            "The Magic Formula ranks stocks by two metrics combined: "
            "Earnings Yield (EBIT/Enterprise Value — how cheap) and "
            "Return on Invested Capital (ROIC — how good). "
            "Buy the top-ranked companies, hold 1 year, rebalance. "
            "Systematic and quantitative: doesn't require subjective moat judgments. "
            "Works best when applied consistently across many stocks."
        ),
        "best_regime": "UPTREND",
        "worst_regime": "DOWNTURN",
        "weights": {
            "relative":  0.8,  # Earnings yield (EBIT/EV) — cheapness metric
            "intrinsic": 0.4,  # Supporting valuation
            "piotroski": 0.2,  # Basic quality screen
            "momentum":  0.2,  # Minimal — not momentum-driven
            "quality":   0.3,  # FCF quality as earnings quality check
            "moat":      0.8,  # ROIC — this IS the quality metric in Magic Formula
            "growth":    0.3,  # ROIC sustained by growth; some attention
            "analyst":   0.3,  # Systematic ranking includes consensus signals
            "technical": 0.1,  # Not technical-focused, but price confirms value
        },
        "rules": [
            "Rank all stocks by (earnings yield rank + ROIC rank)",
            "Buy top 20–30 combined-rank stocks",
            "Hold exactly 12 months for tax efficiency",
            "Rebalance systematically — don't override with subjective opinions",
            "Exclude financials and utilities (capital structure makes ROIC meaningless)",
            "Accept 1–3 years of underperformance — the strategy works over 5+ years",
        ],
    },

    "MINERVINI": {
        "name": "Mark Minervini",
        "era": "1990s–present",
        "style": "SEPA — Specific Entry Point Analysis",
        "tagline": "Only buy Stage 2 uptrends. Price and volume confirm everything.",
        "description": (
            "Pure price momentum with earnings catalysts. Buys only stocks already in "
            "confirmed Stage 2 uptrends (above rising 200 SMA, within 25% of 52-week high). "
            "Earnings acceleration + expanding margins + relative strength > 90th percentile. "
            "Strict risk management: stop loss at 7–8% below entry. "
            "Best in strong bull markets. Goes to cash in downturns — never holds through bear."
        ),
        "best_regime": "UPTREND",
        "worst_regime": "BEAR",
        "weights": {
            "relative":  0.05, # Completely irrelevant to Minervini
            "intrinsic": 0.1,  # Marginal — earnings quality check only
            "piotroski": 0.3,  # Financial health for earnings sustainability
            "momentum":  1.0,  # Everything. RS, trend, volume, price action.
            "quality":   0.2,  # Margins expanding (growth quality)
            "moat":      0.05, # Not relevant to technical momentum
            "growth":    0.7,  # EPS acceleration is a required SEPA criterion
            "analyst":   0.7,  # Analyst upgrades = institutional buying catalyst
            "technical": 1.0,  # ADX + 52wk high proximity = core SEPA criteria
        },
        "rules": [
            "Stock must be above 200 SMA (Stage 2 uptrend only)",
            "200 SMA itself must be rising (trend confirmation)",
            "Relative strength vs S&P 500 must be top 10%",
            "Price within 25% of 52-week high (not extended)",
            "Earnings accelerating for 2+ consecutive quarters",
            "Volume surge on breakout confirms institutional buying",
            "Hard stop: exit if -7% to -8% below entry price",
        ],
    },

    "DIVIDEND": {
        "name": "Dividend Growth (Neff / Lowell)",
        "era": "Classic income investing",
        "style": "Sustainable Dividend Growth",
        "tagline": "Dividends that grow. FCF is the only real metric.",
        "description": (
            "Seeks companies with durable, growing dividends funded by genuine FCF "
            "(not debt or asset sales). Piotroski health score screens out dividend traps. "
            "Economic moat protects the dividend over economic cycles. "
            "Moderate valuation discipline — won't overpay even for great dividends. "
            "Best for income-focused investors with long time horizons."
        ),
        "best_regime": "UPTREND",
        "worst_regime": "BEAR",
        "weights": {
            "relative":  0.3,  # Dividend yield relative to sector
            "intrinsic": 0.4,  # Moderate valuation discipline
            "piotroski": 0.7,  # Financial health = dividend safety
            "momentum":  0.2,  # Some price stability preferred
            "quality":   0.9,  # FCF/dividend coverage is the primary check
            "moat":      0.7,  # Moat protects dividend through cycles
            "growth":    0.4,  # Dividend growth requires earnings growth
            "analyst":   0.2,  # Some attention to consensus
            "technical": 0.1,  # Price stability signal; low volatility preferred
        },
        "rules": [
            "Dividend payout ratio < 60% of FCF (not earnings — FCF)",
            "Dividend growth for 5+ consecutive years",
            "D/E < 1.5 — leveraged dividends are fragile",
            "Piotroski F-score >= 6 (financial health minimum)",
            "Gross margin stable — pricing power protects earnings",
            "Avoid REITs, MLPs with complex cash flows",
        ],
    },

    "TEMPLETON": {
        "name": "John Templeton",
        "era": "1940s–1990s",
        "style": "Global Contrarian / Maximum Pessimism",
        "tagline": "Bull markets are born on pessimism. Buy when others are despairing.",
        "description": (
            "Extreme contrarian: buys at 'the point of maximum pessimism.' "
            "Looks globally for the cheapest assets in the most hated markets/sectors. "
            "Combines deep Graham-style cheapness with sufficient financial health to survive. "
            "Momentum is explicitly contrary signal — the worse it looks, the more interested. "
            "Very long time horizon: 5–10 years to full recovery. "
            "Works best entering RECOVERY phase from a BEAR bottom."
        ),
        "best_regime": "RECOVERY",
        "worst_regime": "UPTREND",
        "weights": {
            "relative":  0.9,  # Extreme cheapness — must be statistically cheap
            "intrinsic": 0.9,  # Maximum margin of safety
            "piotroski": 0.6,  # Must survive the pessimism (financial health)
            "momentum":  0.05, # Deliberately buys terrible momentum stocks
            "quality":   0.2,  # Moderate — survivability check
            "moat":      0.3,  # Some moat to survive the crisis
            "growth":    0.05, # Avoids high-growth / expensive; wants neglected stocks
            "analyst":   0.05, # Analyst buys = overvalued; analyst sells = interesting
            "technical": 0.05, # Bad technicals = maximum pessimism = buy signal
        },
        "rules": [
            "Only buy when news flow is maximally negative",
            "Require P/B < 1.0 or P/E < 8 for entry",
            "Diversify globally — find the most hated country/sector",
            "Never buy based on momentum or trend",
            "Hold 5+ years — recovery takes time",
            "Sell when optimism returns and P/E approaches 20",
        ],
    },

}


# ──────────────────────────────────────────────────────────────────────────────
# Weight blending
# ──────────────────────────────────────────────────────────────────────────────

def get_profile_weights(profile_key: str, regime_weights: dict = None, regime_blend: float = 0.3) -> dict:
    """Get blended weights for an investor profile.

    Args:
        profile_key: One of the INVESTOR_PROFILES keys (e.g. "GRAHAM")
        regime_weights: Current regime weights from REGIME_WEIGHTS (auto-detected if None)
        regime_blend: 0.0 = pure profile, 1.0 = pure regime, 0.3 = default blend

    Returns:
        Blended weight dict ready for score_stock(weights=...)
    """
    profile = INVESTOR_PROFILES.get(profile_key.upper())
    if not profile:
        raise ValueError(f"Unknown profile '{profile_key}'. Options: {list(INVESTOR_PROFILES.keys())}")

    pw = profile["weights"]

    if regime_weights is None or regime_blend == 0.0:
        return dict(pw)

    # Union of all factor keys from both profile AND regime so no module is dropped
    factors = set(pw.keys()) | set(regime_weights.keys())
    blended = {}
    for f in factors:
        p = pw.get(f, 0.0)  # profile doesn't mention it → 0 (ignored by this style)
        r = regime_weights.get(f, 0.0)
        blended[f] = round(p * (1 - regime_blend) + r * regime_blend, 3)

    return blended


def list_profiles(verbose=False):
    """Print all investor profiles."""
    print(f"\n{'='*80}")
    print(f"  LVS INVESTOR PROFILES  ({len(INVESTOR_PROFILES)} styles)")
    print(f"{'='*80}\n")

    factors = ["relative", "intrinsic", "piotroski", "momentum", "quality", "moat"]

    print(f"  {'Profile':<12} {'Name':<22} {'Style':<28} Best Regime")
    print(f"  {'-'*80}")

    for key, p in INVESTOR_PROFILES.items():
        print(f"  {key:<12} {p['name']:<22} {p['style']:<28} {p['best_regime']}")

    if verbose:
        print(f"\n  Weight comparison across profiles:")
        print(f"\n  {'Profile':<12}", end="")
        for f in factors:
            print(f"  {f[:6]:>7}", end="")
        print()
        print(f"  {'-'*70}")

        for key, p in INVESTOR_PROFILES.items():
            w = p["weights"]
            print(f"  {key:<12}", end="")
            for f in factors:
                val = w.get(f, 0)
                bar = "█" * int(val * 5) + "░" * (5 - int(val * 5))
                print(f"  {bar:>7}", end="")
            print()

        print(f"\n  Legend: █████ = 1.0 (max), ░░░░░ = 0.0 (suppressed)")

    print()


def get_profile(key: str) -> dict:
    """Get a single profile by key."""
    key = key.upper()
    if key not in INVESTOR_PROFILES:
        raise ValueError(f"Unknown profile '{key}'. Options: {list(INVESTOR_PROFILES.keys())}")
    return INVESTOR_PROFILES[key]


def describe_profile(key: str):
    """Print detailed description of one profile."""
    p = get_profile(key)
    factors = ["relative", "intrinsic", "piotroski", "momentum", "quality", "moat"]

    print(f"\n{'='*70}")
    print(f"  {p['name']}  ({p['era']})")
    print(f"  Style: {p['style']}")
    print(f"  \"{p['tagline']}\"")
    print(f"{'='*70}\n")
    print(f"  {p['description']}\n")

    print(f"  Factor weights:")
    for f in factors:
        w = p["weights"].get(f, 0)
        bar = "█" * int(w * 10) + "░" * (10 - int(w * 10))
        print(f"    {f:<12} {w:.2f}  {bar}")

    print(f"\n  Best regime: {p['best_regime']} | Worst: {p['worst_regime']}")
    print(f"\n  Key rules:")
    for rule in p["rules"]:
        print(f"    • {rule}")
    print()


if __name__ == "__main__":
    list_profiles(verbose=True)
    describe_profile("GRAHAM")
    describe_profile("BUFFETT")
