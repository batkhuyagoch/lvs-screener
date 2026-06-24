"""Safety layers: distress, dividend risk, falling knife, accruals."""


def check_distress(d: dict, ic_threshold=2.0, nd_threshold=6.0, wc_threshold=-0.10) -> tuple:
    """Returns (is_distressed: bool, reason: str)."""
    op_income = d.get("op_income")
    interest_exp = d.get("interest_exp")
    total_debt = d.get("total_debt")
    cash_equiv = d.get("cash_equiv")
    ebitda = d.get("ebitda")
    cur_assets = d.get("cur_assets")
    cur_liab = d.get("cur_liab")
    total_assets = d.get("total_assets")

    # Interest coverage
    int_cov = None
    if op_income is not None and interest_exp is not None and abs(interest_exp) > 0:
        int_cov = op_income / abs(interest_exp)
    # Flag if operating income can't cover interest, or if operating income is negative
    ic_fail = (int_cov is not None and int_cov < ic_threshold) or (op_income is not None and op_income < 0 and interest_exp is not None and abs(interest_exp) > 0)

    # Net debt / EBITDA
    net_debt = None
    if total_debt is not None:
        net_debt = total_debt - (cash_equiv or 0)
    nd_ebitda = None
    if net_debt is not None and ebitda and ebitda > 0:
        nd_ebitda = net_debt / ebitda
    nd_fail = nd_ebitda is not None and nd_ebitda > nd_threshold

    # Working capital / total assets
    wc = None
    if cur_assets is not None and cur_liab is not None:
        wc = cur_assets - cur_liab
    wc_ta = None
    if wc is not None and total_assets and total_assets > 0:
        wc_ta = wc / total_assets
    wc_fail = wc_ta is not None and wc_ta < wc_threshold

    is_distressed = ic_fail or nd_fail or wc_fail
    reason = ""
    if ic_fail:
        reason = f"INT COV {int_cov:.1f} < {ic_threshold}" if int_cov is not None else "NEG OP INCOME"
    elif nd_fail:
        reason = f"ND/EBITDA {nd_ebitda:.1f} > {nd_threshold}"
    elif wc_fail:
        reason = f"WC/TA {wc_ta:.2f} < {wc_threshold}"

    return is_distressed, reason, {
        "int_coverage": round(int_cov, 2) if int_cov else None,
        "nd_ebitda": round(nd_ebitda, 2) if nd_ebitda else None,
        "wc_ta": round(wc_ta, 3) if wc_ta else None,
    }


def check_dividend_risk(d: dict) -> bool:
    """Returns True if dividend is at risk of being cut."""
    eps = d.get("eps")
    dps = d.get("dps")
    fcf = d.get("fcf")
    div_paid = d.get("div_paid")

    payout = (dps / eps) if dps and eps and eps > 0 else None
    fcf_payout = (abs(div_paid) / fcf) if div_paid and fcf and fcf > 0 else None

    return (
        (payout is not None and payout > 0.85) or
        (fcf_payout is not None and fcf_payout > 1.0) or
        (eps is not None and eps < 0 and dps is not None and dps > 0)
    )


def check_falling_knife(momentum_pct, intrinsic_pct, trend_ok, rel_strength=None,
                        min_momentum=40, penalty=15) -> tuple:
    """Returns (is_knife: bool, adjusted_penalty: float)."""
    is_knife = momentum_pct < min_momentum and intrinsic_pct >= 70 and not trend_ok
    reduction = 0.5 if (is_knife and rel_strength is not None and rel_strength > 0) else 1.0
    adj_penalty = penalty * reduction if is_knife else 0
    return is_knife, adj_penalty


def check_accruals(d: dict) -> tuple:
    """Sloan accruals ratio. Returns (ratio, adjustment -8 to +3)."""
    ni = d.get("ni")
    op_cf = d.get("op_cf")
    total_assets = d.get("total_assets")

    if ni is None or op_cf is None or total_assets is None or total_assets == 0:
        return None, 0.0, "N/A"

    accruals = (ni - op_cf) / total_assets
    if accruals > 0.10:
        adj = -8.0
        quality = "LOW"
    elif accruals > 0.05:
        adj = -3.0
        quality = "MED"
    elif accruals < 0:
        adj = 3.0
        quality = "HIGH"
    else:
        adj = 0.0
        quality = "OK"

    return round(accruals, 4), adj, quality
