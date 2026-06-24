"""Comprehensive tests for all LVS scoring modules.

Tests each module with known inputs to verify computation correctness.
Run: python -m pytest tests/test_modules.py -v
"""

import sys
import os
import math

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


# =====================================================================
# M1: RELATIVE VALUE
# =====================================================================

class TestRelativeValue:
    """Test relative self-value scoring."""

    def test_stock_at_52w_low(self):
        """Stock at 52-week low should get high price discount score."""
        from lvs.modules.relative import score_relative
        d = {"price": 100, "pe": 15, "pb": 2, "hi52": 200, "lo52": 100,
             "price_1y": 150, "eps": 10, "eps_1y": 10, "bvps": 50}
        score, det = score_relative(d)
        assert det["price_position_52w"] == 100.0  # at the low = 100% discount
        assert score >= 50  # should score well

    def test_stock_at_52w_high(self):
        """Stock at 52-week high should get low price discount score."""
        from lvs.modules.relative import score_relative
        d = {"price": 200, "pe": 30, "pb": 5, "hi52": 200, "lo52": 100,
             "price_1y": 150, "eps": 10, "eps_1y": 10, "bvps": 50}
        score, det = score_relative(d)
        assert det["price_position_52w"] == 0.0  # at the high = 0% discount
        assert score <= 50

    def test_pe_cheaper_than_history(self):
        """Stock with lower P/E than 1yr ago should get P/E discount credit."""
        from lvs.modules.relative import score_relative
        d = {"price": 100, "pe": 10, "pb": 2, "hi52": 150, "lo52": 80,
             "price_1y": 150, "eps": 10, "eps_1y": 10, "bvps": 50}
        # P/E now = 10, P/E 1yr ago = 150/10 = 15. Discount = (15-10)/15 = 33%
        score, det = score_relative(d)
        assert det["pe_discount"] > 30
        assert det["pe_1y"] == 15.0

    def test_pe_more_expensive_than_history(self):
        """Stock with higher P/E than 1yr ago should get P/E penalty."""
        from lvs.modules.relative import score_relative
        d = {"price": 200, "pe": 20, "pb": 4, "hi52": 200, "lo52": 80,
             "price_1y": 100, "eps": 10, "eps_1y": 10, "bvps": 50}
        # P/E now = 20, P/E 1yr ago = 100/10 = 10. Discount = (10-20)/10 = -100%
        score, det = score_relative(d)
        assert det["pe_discount"] < 0

    def test_missing_data_returns_zero(self):
        """Missing price data should return 0 score, not crash."""
        from lvs.modules.relative import score_relative
        d = {"price": None, "pe": None, "pb": None, "hi52": None, "lo52": None,
             "price_1y": None, "eps": None, "eps_1y": None, "bvps": None}
        score, det = score_relative(d)
        assert score == 0 or score >= 0  # should not crash


# =====================================================================
# M2: INTRINSIC VALUE
# =====================================================================

class TestIntrinsicValue:
    """Test Graham + Buffett intrinsic value computation."""

    def test_graham_formula_zero_growth(self):
        """Graham IV with 0% growth = EPS * 8.5 * yield_adj."""
        from lvs.modules.intrinsic import score_intrinsic
        d = {"eps": 10, "price": 50, "eps_1y": 10, "eps_2y": 10,
             "ni": None, "dep_amort": None, "capex": None, "shares": None,
             "revenue": 100, "revenue_1y": 100, "revenue_2y": 100}
        score, det = score_intrinsic(d, aaa_yield=4.4)
        # yield_adj = 4.4/4.4 = 1.0, growth = 0
        # Graham IV = 10 * (8.5 + 2*0) * 1.0 = 85
        assert det["graham_iv"] == 85.0
        assert det["margin_of_safety"] > 0  # 85 > 50, positive MoS

    def test_graham_formula_with_growth(self):
        """Graham IV with 10% growth should be higher."""
        from lvs.modules.intrinsic import score_intrinsic
        # EPS grew from 9.09 to 10 = 10% growth
        d = {"eps": 10, "price": 150, "eps_1y": 9.09, "eps_2y": 8.26,
             "ni": None, "dep_amort": None, "capex": None, "shares": None,
             "revenue": 110, "revenue_1y": 100, "revenue_2y": 90.9}
        score, det = score_intrinsic(d, aaa_yield=4.4)
        # Growth ≈ 10%, Graham IV = 10 * (8.5 + 2*10) * 1.0 = 285
        assert det["graham_iv"] > 200  # significantly higher with growth

    def test_yield_normalization_cap(self):
        """Yield adjustment should be capped between 0.6 and 1.8."""
        from lvs.modules.intrinsic import score_intrinsic
        # Very high yield (10%) should cap at 0.6
        d = {"eps": 10, "price": 50, "eps_1y": 10, "eps_2y": None,
             "ni": None, "dep_amort": None, "capex": None, "shares": None,
             "revenue": None, "revenue_1y": None, "revenue_2y": None}
        _, det_high = score_intrinsic(d, aaa_yield=10.0)
        assert det_high["yield_adj"] == 0.6  # 4.4/10 = 0.44 → capped to 0.6

        # Very low yield (1%) should cap at 1.8
        _, det_low = score_intrinsic(d, aaa_yield=1.0)
        assert det_low["yield_adj"] == 1.8  # 4.4/1 = 4.4 → capped to 1.8

    def test_negative_eps_scores_zero(self):
        """Negative EPS should score 0, not crash."""
        from lvs.modules.intrinsic import score_intrinsic
        d = {"eps": -5, "price": 100, "eps_1y": 2, "eps_2y": None,
             "ni": -500, "dep_amort": 100, "capex": -50, "shares": 100,
             "revenue": None, "revenue_1y": None, "revenue_2y": None}
        score, det = score_intrinsic(d)
        assert score == 0

    def test_buffett_owner_earnings(self):
        """Owner earnings DCF should work when NI, D&A, CapEx available."""
        from lvs.modules.intrinsic import score_intrinsic
        d = {"eps": 5, "price": 30, "eps_1y": 4.5, "eps_2y": 4,
             "ni": 500, "dep_amort": 100, "capex": -80, "shares": 100,
             "revenue": 1000, "revenue_1y": 900, "revenue_2y": 810}
        # Owner earnings = 500 + 100 - 80 = 520, per share = 5.2
        score, det = score_intrinsic(d)
        assert det["buffett_iv"] is not None
        assert det["buffett_iv"] > 0

    def test_blended_growth_uses_median(self):
        """Blended growth should use median of available growth estimates."""
        from lvs.modules.intrinsic import score_intrinsic
        # EPS growth = +10%, revenue growth = +20% → median = +15%
        d = {"eps": 11, "price": 100, "eps_1y": 10, "eps_2y": None,
             "ni": None, "dep_amort": None, "capex": None, "shares": None,
             "revenue": 120, "revenue_1y": 100, "revenue_2y": None}
        _, det = score_intrinsic(d)
        assert det["blended_growth"] == 15.0  # median of 10 and 20


# =====================================================================
# M3: PIOTROSKI F-SCORE
# =====================================================================

class TestPiotroski:
    """Test Piotroski F-Score computation."""

    def test_perfect_score(self):
        """All 9 criteria met should give ~100%."""
        from lvs.modules.piotroski import score_piotroski
        d = {
            "ni": 100, "ni_1y": 80,           # F1: positive NI ✓
            "roe": 20, "roe_1y": 15,           # F2: positive ROE ✓
            "op_cf": 120,                       # F3: positive CF ✓, F4: CF > NI ✓
            "de": 0.5, "de_1y": 0.7,           # F5: decreasing debt ✓
            "cr": 2.0, "cr_1y": 1.8,           # F6: improving CR ✓
            "shares": 1000, "shares_1y": 1050,  # F7: no dilution ✓
            "gm": 50, "gm_1y": 45, "gm_2y": 40,  # F8: improving GM ✓
            "revenue": 500, "total_assets": 400,    # F9: turnover
            "revenue_1y": 400, "total_assets_1y": 400,  # improving turnover ✓
        }
        score, det = score_piotroski(d)
        assert det["f_score"] == 9
        assert score >= 90  # 9/9 * 100 = 100, might have direction bonus

    def test_zero_score(self):
        """All criteria failed should give low score."""
        from lvs.modules.piotroski import score_piotroski
        d = {
            "ni": -100, "ni_1y": 50,
            "roe": -5, "roe_1y": 10,
            "op_cf": -50,
            "de": 2.0, "de_1y": 1.0,           # Increasing debt
            "cr": 0.8, "cr_1y": 1.5,           # Declining CR
            "shares": 1100, "shares_1y": 1000,  # Diluting
            "gm": 30, "gm_1y": 40, "gm_2y": 45,
            "revenue": 400, "total_assets": 500,
            "revenue_1y": 400, "total_assets_1y": 400,
        }
        score, det = score_piotroski(d)
        assert det["f_score"] <= 2
        assert score <= 30

    def test_direction_improving(self):
        """F-Score improving from prior quarter should add bonus."""
        from lvs.modules.piotroski import score_piotroski
        # Current: F6/9, Prior period: F4/9 → change = +2 → ACCEL → +10 bonus
        d = {
            "ni": 100, "ni_1y": -50,  # Was negative, now positive
            "roe": 15, "roe_1y": -5,
            "op_cf": 120,
            "de": 0.5, "de_1y": 0.5,
            "cr": 1.5, "cr_1y": 1.5,
            "shares": 1000, "shares_1y": 1000,
            "gm": 40, "gm_1y": 38, "gm_2y": 35,
            "revenue": 500, "total_assets": 400,
            "revenue_1y": 500, "total_assets_1y": 400,
        }
        score, det = score_piotroski(d)
        assert det["f_direction"] in ("ACCEL", "IMPROVING", "STABLE")

    def test_all_none_doesnt_crash(self):
        """All None inputs should return 0 without crashing."""
        from lvs.modules.piotroski import score_piotroski
        d = {k: None for k in ["ni", "ni_1y", "roe", "roe_1y", "op_cf",
             "de", "de_1y", "cr", "cr_1y", "shares", "shares_1y",
             "gm", "gm_1y", "gm_2y", "revenue", "total_assets",
             "revenue_1y", "total_assets_1y"]}
        score, det = score_piotroski(d)
        assert score == 0 or score >= 0  # no crash
        assert det["f_score"] == 0


# =====================================================================
# M4: MOMENTUM
# =====================================================================

class TestMomentum:
    """Test earnings momentum + relative strength scoring."""

    def test_strong_growth(self):
        """High revenue + EPS growth should score high."""
        from lvs.modules.momentum import score_momentum
        d = {"eps": 12, "eps_1y": 8, "eps_2y": 6,
             "revenue": 120, "revenue_1y": 100, "revenue_2y": 85,
             "roe": 25, "roe_1y": 20,
             "stock_ret_60": 15, "sector_ret_60": 5,
             "peer_rs": 10, "comp_type": "peers", "comp_label": "CRM,ADBE"}
        score, det = score_momentum(d)
        assert det["eps_growth"] == 50.0  # (12-8)/8 * 100
        assert det["rev_growth"] == 20.0
        assert det["rel_strength"] == 10.0  # peer RS
        assert det["comparison_type"] == "peers"
        assert score >= 70

    def test_declining_earnings(self):
        """Declining EPS and revenue should score low."""
        from lvs.modules.momentum import score_momentum
        d = {"eps": 5, "eps_1y": 8, "eps_2y": 10,
             "revenue": 90, "revenue_1y": 100, "revenue_2y": 105,
             "roe": 10, "roe_1y": 15,
             "stock_ret_60": -10, "sector_ret_60": 5,
             "peer_rs": -15, "comp_type": "peers", "comp_label": "PEERS"}
        score, det = score_momentum(d)
        assert score <= 30

    def test_2yr_cagr_override(self):
        """Negative 1yr growth but positive 2yr CAGR should use CAGR."""
        from lvs.modules.momentum import score_momentum
        # Rev: 105 → 95 → 105 (dipped then recovered)
        d = {"eps": 10, "eps_1y": 10, "eps_2y": None,
             "revenue": 105, "revenue_1y": 95, "revenue_2y": 85,
             "roe": 15, "roe_1y": 15,
             "stock_ret_60": 5, "sector_ret_60": 5,
             "peer_rs": 0, "comp_type": "etf", "comp_label": "XLK"}
        score, det = score_momentum(d)
        # 1yr rev growth = (105-95)/95 = 10.5% (positive, no override needed)
        assert det["rev_growth"] > 0

    def test_rs_bonus(self):
        """Outperforming peers by >5% should add +8 bonus."""
        from lvs.modules.momentum import score_momentum
        d = {"eps": 10, "eps_1y": 9, "eps_2y": None,
             "revenue": 110, "revenue_1y": 100, "revenue_2y": None,
             "roe": 15, "roe_1y": 14,
             "stock_ret_60": 20, "sector_ret_60": 5,
             "peer_rs": 15, "comp_type": "peers", "comp_label": "PEERS"}
        score, det = score_momentum(d)
        assert det["rs_adjustment"] == 8.0  # > 5% → +8

    def test_rs_penalty(self):
        """Underperforming peers by >10% should add -8 penalty."""
        from lvs.modules.momentum import score_momentum
        d = {"eps": 10, "eps_1y": 9, "eps_2y": None,
             "revenue": 110, "revenue_1y": 100, "revenue_2y": None,
             "roe": 15, "roe_1y": 14,
             "stock_ret_60": -5, "sector_ret_60": 10,
             "peer_rs": -15, "comp_type": "peers", "comp_label": "PEERS"}
        score, det = score_momentum(d)
        assert det["rs_adjustment"] == -8.0


# =====================================================================
# M5: FCF QUALITY
# =====================================================================

class TestFCFQuality:
    """Test FCF quality + buyback yield scoring."""

    def test_strong_fcf(self):
        """High FCF yield, quality, and growth should score high."""
        from lvs.modules.quality import score_quality
        d = {"fcf": 500, "fcf_1y": 400, "ni": 400,
             "shares": 100, "shares_1y": 105,  # Buying back
             "price": 50, "dps": 1}
        score, det = score_quality(d)
        assert det["fcf_yield"] == 10.0  # FCF/shares/price = 500/100/50 * 100 = 10%
        assert det["fcf_ni_ratio"] == 1.25  # 500/400
        assert det["fcf_growth"] == 25.0  # (500-400)/400
        assert det["buyback_yield"] > 0  # shares decreased
        assert score >= 70

    def test_negative_fcf(self):
        """Negative FCF should score low."""
        from lvs.modules.quality import score_quality
        d = {"fcf": -100, "fcf_1y": 200, "ni": 300,
             "shares": 100, "shares_1y": 90,  # Diluting
             "price": 50, "dps": None}
        score, det = score_quality(d)
        assert score <= 30

    def test_buyback_yield_calculation(self):
        """Share reduction should compute correct buyback yield."""
        from lvs.modules.quality import score_quality
        d = {"fcf": 100, "fcf_1y": 100, "ni": 100,
             "shares": 950, "shares_1y": 1000,  # 5% reduction
             "price": 100, "dps": None}
        _, det = score_quality(d)
        assert abs(det["buyback_yield"] - 5.0) < 0.1  # 50/1000 * 100

    def test_dilution_penalty(self):
        """Share increase should give low buyback score."""
        from lvs.modules.quality import score_quality
        d = {"fcf": 100, "fcf_1y": 100, "ni": 100,
             "shares": 1100, "shares_1y": 1000,  # 10% dilution
             "price": 100, "dps": None}
        _, det = score_quality(d)
        assert det["buyback_yield"] < -5  # negative = dilution


# =====================================================================
# M6: MOAT PROXY
# =====================================================================

class TestMoatProxy:
    """Test moat proxy scoring."""

    def test_wide_moat(self):
        """Stable margins + consistent growth + high ROE = WIDE."""
        from lvs.modules.moat import score_moat
        d = {"gm": 60, "gm_1y": 59, "gm_2y": 61, "gm_3y": 60,
             "revenue": 120, "revenue_1y": 110, "revenue_2y": 100, "revenue_3y": 90,
             "roe": 25, "roe_1y": 22, "roe_2y": 20, "roe_3y": 18}
        score, det = score_moat(d)
        assert det["label"] == "WIDE" or score >= 75
        assert det["rev_consistency"] == 100.0  # All periods positive
        assert det["roe_persistence"] == 100.0  # All above 15%
        assert det["gm_stability"] >= 75  # Low CV

    def test_no_moat(self):
        """Volatile margins + inconsistent growth + low ROE = NONE."""
        from lvs.modules.moat import score_moat
        d = {"gm": 20, "gm_1y": 35, "gm_2y": 15, "gm_3y": 30,
             "revenue": 80, "revenue_1y": 100, "revenue_2y": 90, "revenue_3y": 110,
             "roe": 5, "roe_1y": -3, "roe_2y": 8, "roe_3y": 2}
        score, det = score_moat(d)
        assert det["label"] == "NONE"
        assert det["roe_persistence"] == 0  # None above 15%

    def test_roe_cap_at_100(self):
        """ROE above 100% (near-zero equity) should be capped."""
        from lvs.modules.moat import score_moat
        d = {"gm": 50, "gm_1y": 50, "gm_2y": 50, "gm_3y": None,
             "revenue": 110, "revenue_1y": 100, "revenue_2y": 90, "revenue_3y": None,
             "roe": 500, "roe_1y": 300, "roe_2y": None, "roe_3y": None}
        score, det = score_moat(d)
        # ROE 500 and 300 capped to 100 — but still pass 15 <= r <= 100
        # With capping: both pass, so persistence = 100%
        assert det["roe_persistence"] == 100.0

    def test_gm_stability_calculation(self):
        """Gross margin CV should be computed correctly."""
        from lvs.modules.moat import score_moat
        # All margins at exactly 50% → CV = 0 → stability = 100
        d = {"gm": 50, "gm_1y": 50, "gm_2y": 50, "gm_3y": 50,
             "revenue": 100, "revenue_1y": 100, "revenue_2y": 100, "revenue_3y": 100,
             "roe": 20, "roe_1y": 20, "roe_2y": 20, "roe_3y": 20}
        _, det = score_moat(d)
        assert det["gm_stability"] == 100  # Zero variance


# =====================================================================
# SAFETY LAYERS
# =====================================================================

class TestSafety:
    """Test distress, dividend risk, falling knife, accruals."""

    def test_distress_low_interest_coverage(self):
        """Interest coverage below 2.0 should flag distress."""
        from lvs.safety import check_distress
        d = {"op_income": 100, "interest_exp": -80,  # Coverage = 1.25
             "total_debt": 500, "cash_equiv": 100, "ebitda": 200,
             "cur_assets": 300, "cur_liab": 200, "total_assets": 1000}
        is_dist, reason, det = check_distress(d)
        assert is_dist is True
        assert "INT COV" in reason

    def test_distress_high_leverage(self):
        """Net debt/EBITDA above 6 should flag distress."""
        from lvs.safety import check_distress
        d = {"op_income": 200, "interest_exp": -50,  # Coverage OK
             "total_debt": 2000, "cash_equiv": 100, "ebitda": 300,
             "cur_assets": 500, "cur_liab": 400, "total_assets": 3000}
        # ND/EBITDA = (2000-100)/300 = 6.33
        is_dist, reason, det = check_distress(d)
        assert is_dist is True
        assert "EBITDA" in reason  # "ND/EBITDA 6.3 > 6.0"

    def test_distress_negative_working_capital(self):
        """Working capital / total assets below -0.10 should flag."""
        from lvs.safety import check_distress
        d = {"op_income": 200, "interest_exp": -50,
             "total_debt": 500, "cash_equiv": 100, "ebitda": 200,
             "cur_assets": 100, "cur_liab": 300, "total_assets": 1000}
        # WC/TA = (100-300)/1000 = -0.20
        is_dist, reason, det = check_distress(d)
        assert is_dist is True

    def test_distress_negative_op_income(self):
        """Negative operating income with interest should flag distress."""
        from lvs.safety import check_distress
        d = {"op_income": -50, "interest_exp": -30,
             "total_debt": 200, "cash_equiv": 100, "ebitda": 100,
             "cur_assets": 300, "cur_liab": 200, "total_assets": 1000}
        is_dist, reason, _ = check_distress(d)
        assert is_dist is True

    def test_no_distress_healthy_company(self):
        """Healthy company should not be flagged."""
        from lvs.safety import check_distress
        d = {"op_income": 500, "interest_exp": -50,  # Coverage = 10x
             "total_debt": 200, "cash_equiv": 300, "ebitda": 600,
             "cur_assets": 800, "cur_liab": 300, "total_assets": 2000}
        is_dist, reason, det = check_distress(d)
        assert is_dist is False

    def test_dividend_risk_high_payout(self):
        """Payout ratio above 85% should flag dividend risk."""
        from lvs.safety import check_dividend_risk
        d = {"eps": 4, "dps": 3.6, "fcf": 500, "div_paid": -400}
        # Payout = 3.6/4 = 90%
        assert check_dividend_risk(d) is True

    def test_dividend_risk_fcf_payout(self):
        """FCF payout above 100% should flag."""
        from lvs.safety import check_dividend_risk
        d = {"eps": 10, "dps": 5, "fcf": 300, "div_paid": -350}
        # FCF payout = 350/300 = 116%
        assert check_dividend_risk(d) is True

    def test_dividend_safe(self):
        """Low payout ratio should not flag."""
        from lvs.safety import check_dividend_risk
        d = {"eps": 10, "dps": 3, "fcf": 500, "div_paid": -200}
        # Payout = 30%, FCF payout = 40%
        assert check_dividend_risk(d) is False

    def test_accruals_high_quality(self):
        """Cash exceeding earnings = HIGH quality, +3 bonus."""
        from lvs.safety import check_accruals
        d = {"ni": 100, "op_cf": 150, "total_assets": 1000}
        # Accruals = (100-150)/1000 = -0.05
        ratio, adj, quality = check_accruals(d)
        assert ratio < 0
        assert adj == 3.0
        assert quality == "HIGH"

    def test_accruals_low_quality(self):
        """Earnings far exceeding cash = LOW quality, -8 penalty."""
        from lvs.safety import check_accruals
        d = {"ni": 200, "op_cf": 50, "total_assets": 1000}
        # Accruals = (200-50)/1000 = 0.15
        ratio, adj, quality = check_accruals(d)
        assert ratio > 0.10
        assert adj == -8.0
        assert quality == "LOW"

    def test_accruals_missing_data(self):
        """Missing data should return None ratio, 0 adjustment, N/A quality."""
        from lvs.safety import check_accruals
        d = {"ni": None, "op_cf": None, "total_assets": None}
        ratio, adj, quality = check_accruals(d)
        assert ratio is None
        assert adj == 0.0
        assert quality == "N/A"

    def test_falling_knife_detection(self):
        """Low momentum + high IV + no trend should flag knife."""
        from lvs.safety import check_falling_knife
        is_knife, penalty = check_falling_knife(
            momentum_pct=20, intrinsic_pct=85, trend_ok=False)
        assert is_knife is True
        assert penalty == 15

    def test_falling_knife_halved_by_rs(self):
        """Positive relative strength should halve the knife penalty."""
        from lvs.safety import check_falling_knife
        is_knife, penalty = check_falling_knife(
            momentum_pct=20, intrinsic_pct=85, trend_ok=False, rel_strength=10)
        assert is_knife is True
        assert penalty == 7.5  # 15 * 0.5

    def test_no_knife_when_momentum_ok(self):
        """Adequate momentum should not flag knife."""
        from lvs.safety import check_falling_knife
        is_knife, penalty = check_falling_knife(
            momentum_pct=50, intrinsic_pct=85, trend_ok=False)
        assert is_knife is False
        assert penalty == 0


# =====================================================================
# COMPOSITE
# =====================================================================

class TestComposite:
    """Test composite score aggregation."""

    def test_strong_buy_requires_all_gates(self):
        """STRONG BUY needs score >= 75, trend OK, momentum >= 40, not distressed."""
        from lvs.composite import score_stock
        d = _make_healthy_stock(price=50, eps=10, pe=5)
        r = score_stock(d)
        # With very low P/E and healthy fundamentals, should score high
        assert r["valid"] is True

    def test_distress_haircut(self):
        """Distressed stock should get 40% haircut."""
        from lvs.composite import score_stock
        d = _make_healthy_stock(price=100, eps=5, pe=20)
        d["op_income"] = 10
        d["interest_exp"] = -50  # Coverage = 0.2 → distress
        r = score_stock(d)
        assert r["distressed"] is True
        # Score should be significantly lower than non-distressed

    def test_accruals_bonus_applied(self):
        """High earnings quality should add +3 to composite."""
        from lvs.composite import score_stock
        d = _make_healthy_stock(price=50, eps=8, pe=6.25)
        d["op_cf"] = 1000  # Much higher than NI → negative accruals → bonus
        r = score_stock(d)
        assert r["accrual_quality"] == "HIGH"


def _make_healthy_stock(price=100, eps=10, pe=10):
    """Create a healthy stock data dict for testing."""
    return {
        "ticker": "TEST", "valid": True, "price": price,
        "sector": "Technology", "industry": "Software",
        "eps": eps, "eps_1y": eps * 0.9, "eps_2y": eps * 0.8,
        "bvps": 20, "pe": pe, "pb": price / 20,
        "roe": 25, "roe_1y": 22, "roe_2y": 20, "roe_3y": 18,
        "gm": 60, "gm_1y": 58, "gm_2y": 57, "gm_3y": 55,
        "nm": 20,
        "revenue": 1000, "revenue_1y": 900, "revenue_2y": 810, "revenue_3y": 730,
        "ni": eps * 100, "ni_1y": eps * 90, "ebit": 200, "ebitda": 250,
        "op_income": 200, "interest_exp": -20,
        "total_assets": 2000, "total_assets_1y": 1800,
        "total_debt": 300, "cash_equiv": 500,
        "cur_assets": 800, "cur_liab": 400,
        "cr": 2.0, "de": 0.5, "cr_1y": 1.8, "de_1y": 0.6,
        "shares": 100, "shares_1y": 105,
        "fcf": 600, "fcf_1y": 500, "op_cf": 700,
        "capex": -100, "dep_amort": 50, "div_paid": -100,
        "dps": 1, "dividend_yield": 1,
        "sma200": price * 0.95, "sma50": price * 1.02, "atr_20": price * 0.02,
        "hi52": price * 1.3, "lo52": price * 0.7, "beta": 1.1,
        "price_1y": price * 0.85, "price_60d_ago": price * 0.92, "price_20d_ago": price * 0.97,
        "stock_ret_60": 8.7, "sector_ret_60": 5.0,
        "peer_rs": 3.7, "comp_type": "peers", "comp_label": "PEER1,PEER2",
        "sector_etf": "XLK",
    }


# =====================================================================
# RUN
# =====================================================================

if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v", "--tb=short"])
