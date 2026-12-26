"""Analyst review page for rsa-bond-calculator using the shared reviewpage.py contract."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from .bonds import BONDS, Bond, get_bond
from .calc import (
    accrued_interest,
    all_in_price,
    analytical_modified_duration,
    bpv,
    clean_price,
    convexity,
    coupon_dates,
    is_ex_coupon,
    modified_duration,
    previous_coupon_date,
    rand_move_1pct,
    yield_from_price,
)
from .ilb import INDEX_SOURCE, get_ilb, ilb_price, ilb_yield_from_price
from .reviewpage import (
    CanaryResult,
    Funnel,
    InputFile,
    ReviewItem,
    ReviewPage,
    SpotCheck,
    TrustSection,
    build_page,
    trust_label,
)


def _independent_jse_price(bond: Bond, settle: date, ytm: float) -> float:
    """Independent plain-Python annuity closed-form verification of JSE all-in price."""
    upcoming = coupon_dates(bond, settle)
    if not upcoming:
        return 0.0
    ncd = upcoming[0]
    lcd = previous_coupon_date(bond, settle)
    ex = is_ex_coupon(bond, settle)
    c = bond.coupon_per_period
    n = len(upcoming) - 1
    if n == 0:
        cf = 100.0 if ex else (100.0 + c)
        return cf / (1.0 + ytm * (ncd - settle).days / 365.0)
    r = ytm / 2.0
    ann = (1.0 - (1.0 + r) ** (-n)) / r if abs(r) > 1e-12 else float(n)
    pv_at_ncd = (0.0 if ex else c) + c * ann + 100.0 * ((1.0 + r) ** (-n))
    f = (ncd - settle).days / (ncd - lcd).days
    return pv_at_ncd / ((1.0 + r) ** f)


def run_canaries(
    bond: Bond,
    settle: date,
    ytm: float,
    *,
    roundtrip_tol: float = 1e-8,
    price_tol: float = 1e-5,
) -> list[CanaryResult]:
    """Run small, realistic planted-error self-checks on this run's bond, date, and yield."""
    results: list[CanaryResult] = []
    # If the supplied bond has already matured on `settle`, anchor self-checks on an active bond so
    # controls remain tested instead of crashing with IndexError.
    anchor_bond = bond
    anchor_settle = settle
    if anchor_settle >= anchor_bond.maturity:
        active = [b for b in sorted(BONDS.values(), key=lambda x: x.maturity) if b.maturity > anchor_settle]
        if active:
            anchor_bond = active[0]
        else:
            anchor_settle = anchor_bond.maturity - timedelta(days=365)

    # 1. Small 2bp yield error must move clean price by > price_tol (tests yield sensitivity)
    p0 = clean_price(anchor_bond, anchor_settle, ytm)
    p_2bp = clean_price(anchor_bond, anchor_settle, ytm + 0.0002)
    diff_2bp = abs(p_2bp - p0)
    results.append(
        CanaryResult(
            name=f"Planted +2bp yield shift on {anchor_bond.code} (smallest move > {price_tol:.0e}/R100)",
            expected=f"Price moves by > {price_tol:.5f} per R100",
            caught=diff_2bp > price_tol and p_2bp < p0,
            detail=f"moved {p_2bp - p0:+.5f} per R100",
        )
    )

    # 2. Yield -> clean price -> yield round-trip within roundtrip_tol (1e-8)
    y_back = yield_from_price(anchor_bond, anchor_settle, p0, clean=True)
    rt_err = abs(y_back - ytm)
    results.append(
        CanaryResult(
            name=f"Yield-to-price-to-yield round-trip on {anchor_bond.code} (tol {roundtrip_tol:.0e})",
            expected=f"|y_back - ytm| <= {roundtrip_tol:.0e}",
            caught=rt_err <= roundtrip_tol,
            detail=f"err={rt_err:.2e}",
        )
    )

    # 3. Ex-coupon sign flip: 5 days before next coupon must produce negative accrued interest
    ncd = coupon_dates(anchor_bond, anchor_settle)[0]
    ex_date = ncd - timedelta(days=5)
    ai_ex = accrued_interest(anchor_bond, ex_date)
    results.append(
        CanaryResult(
            name=f"Ex-coupon window check 5d before {ncd.isoformat()} on {anchor_bond.code}",
            expected="is_ex_coupon=True and accrued_interest < 0",
            caught=is_ex_coupon(anchor_bond, ex_date) and ai_ex < 0.0,
            detail=f"ai={ai_ex:+.5f}",
        )
    )

    # 4. Planted invalid yield (<= -200%) rejected loudly
    caught_bad_y = False
    try:
        all_in_price(anchor_bond, anchor_settle, -2.0)
    except ValueError:
        caught_bad_y = True
    results.append(
        CanaryResult(
            name="Planted impossible yield (-200%) rejected",
            expected="ValueError raised",
            caught=caught_bad_y,
            detail="ValueError raised" if caught_bad_y else "accepted invalid yield",
        )
    )

    # 5. ILB index-ratio scaling & round-trip check
    ilb = get_ilb("I2050")
    ilb_settle = anchor_settle if anchor_settle < ilb.maturity else ilb.maturity - timedelta(days=365)
    res_ilb = ilb_price(ilb, ilb_settle, 0.045, ref_cpi=103.5)
    y_ilb_back = ilb_yield_from_price(ilb, ilb_settle, res_ilb.clean_price, ref_cpi=103.5)
    results.append(
        CanaryResult(
            name="ILB (I2050) index-ratio scaling & real-yield round-trip (< 1e-8)",
            expected="all_in_price > real_all_in and |y_back - 0.045| <= 1e-8",
            caught=(res_ilb.all_in_price > res_ilb.real_all_in) and abs(y_ilb_back - 0.045) <= 1e-8,
            detail=f"IR={res_ilb.index_ratio:.5f}, err={abs(y_ilb_back - 0.045):.2e}",
        )
    )
    return results


def build_pricing_review(
    positions: list[tuple[str, float, float]],  # (bond_code, ytm_decimal, nominal_rand)
    settle: date,
    *,
    decisions_path: str | Path | None = None,
    roundtrip_tol: float = 1e-8,
) -> ReviewPage:
    """Build a complete analyst review page for a set of RSA bond valuations."""
    from . import __version__
    from .calc import _is_on_coupon_cycle

    items: list[ReviewItem] = []
    cleared: list[SpotCheck] = []
    table_lines = [
        "Valuation summary showing modified duration and Rand price impact of a +1% (+100bp) yield shift "
        "(used by fixed-income PMs to size duration risk and hedge ratios):",
        "",
        "| Bond | Settle | Yield | Ex-coupon | Accrued | Clean | All-in | Mod duration | "
        "Rand move (+1% yield) | Nominal |",
        "|---|---|---:|---|---:|---:|---:|---:|---:|---:|",
    ]

    all_proven = bool(positions)
    dur_proven = bool(positions)
    max_indep_err = 0.0
    max_dur_err = 0.0
    flagged_n = 0
    active_first: tuple[Bond, float] | None = None

    for code, ytm, nom in positions:
        b = get_bond(code)
        if settle >= b.maturity:
            all_proven = False
            dur_proven = False
            flagged_n += 1
            table_lines.append(
                f"| {b.code} | {settle.isoformat()} | {ytm:.3%} | matured | "
                f"0.00000 | 0.00000 | 0.00000 | 0.0000 | R0 | R{nom:,.0f} |"
            )
            items.append(
                ReviewItem(
                    item_id=f"bond:{b.code}:matured",
                    priority="High",
                    item=f"{b.code} already matured on {settle.isoformat()}",
                    why_flagged=(
                        f"Settlement date {settle.isoformat()} is on or after maturity {b.maturity.isoformat()}"
                    ),
                    at_stake=f"R{nom:,.0f} nominal",
                    evidence=f"{b.code} maturity {b.maturity.isoformat()} (rsabond/bonds.py)",
                    what_to_check="Remove matured bond or correct the valuation settlement date.",
                    what_would_clear="Active bond or settlement date prior to maturity.",
                    who="Fixed Income Operations",
                    rand_at_stake=nom,
                    evidence_facts={"bond": b.code, "settle": settle.isoformat(), "maturity": b.maturity.isoformat()},
                )
            )
            continue

        if active_first is None:
            active_first = (b, ytm)
        ai = accrued_interest(b, settle)
        cln = clean_price(b, settle, ytm)
        aip = all_in_price(b, settle, ytm)
        md = modified_duration(b, settle, ytm)
        ana_md = analytical_modified_duration(b, settle, ytm)
        dur_err = abs(md - ana_md)
        max_dur_err = max(max_dur_err, dur_err)
        if dur_err > 1e-4:
            dur_proven = False

        dv01_100 = bpv(b, settle, ytm)
        conv = convexity(b, settle, ytm)
        move_1pct = rand_move_1pct(b, settle, ytm, nominal=nom)
        ex = is_ex_coupon(b, settle)

        # Independent closed-form check (only exact when maturity is on regular coupon cycle)
        if _is_on_coupon_cycle(b, b.maturity):
            indep_aip = _independent_jse_price(b, settle, ytm)
            err = abs(aip - indep_aip)
            max_indep_err = max(max_indep_err, err)
            if err > 1e-8:
                all_proven = False
        else:
            all_proven = False

        y_rt = yield_from_price(b, settle, cln, clean=True)
        rt_err = abs(y_rt - ytm)

        table_lines.append(
            f"| {b.code} | {settle.isoformat()} | {ytm:.3%} | {'yes' if ex else 'no'} | "
            f"{ai:+.5f} | {cln:.5f} | {aip:.5f} | {md:.4f} | "
            f"R{move_1pct:,.0f} | R{nom:,.0f} |"
        )

        row_flagged = False
        if rt_err > roundtrip_tol:
            row_flagged = True
            items.append(
                ReviewItem(
                    item_id=f"bond:{b.code}:roundtrip",
                    priority="High",
                    item=f"{b.code} yield round-trip mismatch",
                    why_flagged=f"Solved yield differs by {rt_err:.2e} (> {roundtrip_tol:.0e})",
                    at_stake=f"R{abs(dv01_100 * (rt_err / 0.0001) * nom / 100):,.0f}",
                    evidence=f"{b.code} at {ytm:.4%} on {settle.isoformat()}",
                    what_to_check="Check yield bounds and cash-flow schedule for this bond.",
                    what_would_clear=f"Round-trip error <= {roundtrip_tol:.0e}.",
                    who="Fixed Income Quant",
                    rand_at_stake=abs(dv01_100 * (rt_err / 0.0001) * nom / 100),
                    evidence_facts={"bond": b.code, "ytm": ytm, "rt_err": rt_err},
                )
            )
        if not _is_on_coupon_cycle(b, b.maturity):
            row_flagged = True
            items.append(
                ReviewItem(
                    item_id=f"bond:{b.code}:off_cycle_maturity",
                    priority="Medium",
                    item=f"{b.code} off-cycle final maturity date",
                    why_flagged=f"Maturity {b.maturity.isoformat()} is not on printed coupon cycle {b.coupon_days}",
                    at_stake=f"R{abs(move_1pct):,.0f} per +1% yield",
                    evidence=f"rsabond/bonds.py ({b.code}); National Treasury Schedule (31 July 2025)",
                    what_to_check="Confirm the legal offering circular coupon payment dates for final stub.",
                    what_would_clear="Offering circular dates confirmed by Fixed Income Operations.",
                    who="Fixed Income Operations",
                    rand_at_stake=abs(move_1pct),
                    evidence_facts={"bond": b.code, "maturity": b.maturity.isoformat()},
                )
            )

        if row_flagged:
            flagged_n += 1
        else:
            cleared.append(
                SpotCheck(
                    item=f"{b.code} @ {ytm:.3%}",
                    result=f"Clean {cln:.5f}, All-in {aip:.5f}, ModDur {md:.4f}",
                    working=(
                        f"AI={ai:+.5f}, Convexity={conv:.2f}, "
                        f"+1% yield move=R{move_1pct:,.0f}, RT err={rt_err:.1e}"
                    ),
                )
            )

    if active_first is not None:
        first_bond, first_ytm = active_first
    elif positions:
        first_bond, first_ytm = get_bond(positions[0][0]), positions[0][1]
    else:
        first_bond, first_ytm = next(iter(BONDS.values())), 0.095
    canaries = run_canaries(first_bond, settle, first_ytm, roundtrip_tol=roundtrip_tol)

    trust = [
        TrustSection(
            section="JSE fixed-rate bond price, accrued interest & yield round-trip",
            label=trust_label(all_proven, "Proven") if all_proven else "Traced",
            basis=(
                f"Independent closed-form annuity formula matched cash-flow sum to {max_indep_err:.1e}."
                if all_proven
                else "No active on-cycle bonds verified against closed-form annuity."
            ),
        ),
        TrustSection(
            section="Modified duration, BPV, and Rand +1% yield move",
            label=trust_label(dur_proven, "Proven") if dur_proven else "Not checked",
            basis=(
                f"Central +/-1bp bump matched exact analytical -dP/dy / P to {max_dur_err:.1e}."
                if dur_proven
                else "Could not verify duration against analytical derivative for all supplied positions."
            ),
        ),
        TrustSection(
            section="ILB Reference CPI & Index Ratio",
            label="Traced",
            basis=INDEX_SOURCE,
        ),
    ]

    cannot_see = [
        "Intraday JSE YieldX bid-offer spreads or dealer liquidity concessions.",
        "T+3 settlement calendar shifts across South African public holidays (uses supplied settle date).",
        "Staggered-redemption bonds (e.g. R186) that split principal across multiple dates.",
        "Future Stats SA CPI releases beyond the monthly CPI series supplied for ILBs.",
    ]

    funnel = Funnel(
        received=len(positions),
        checked=len(positions),
        cleared=len(positions) - flagged_n,
        flagged=flagged_n,
        dropped=0,
        changed=0,
    )

    return build_page(
        tool="rsa-bond-calculator",
        title=f"RSA Bond Valuation & Risk Review ({settle.isoformat()})",
        as_of=settle.isoformat(),
        tool_version=__version__,
        items=items,
        trust=trust,
        cannot_see=cannot_see,
        funnel=funnel,
        cleared_candidates=cleared,
        inputs=[InputFile(role="static_schedule", path="rsabond/bonds.py", sha256="", rows=len(BONDS))],
        settings={
            "books_closed_days": 10,
            "day_count": "actual/365",
            "roundtrip_tol": roundtrip_tol,
        },
        canaries=canaries,
        decisions_path=decisions_path,
        extra_sections=[("Bond pricing & duration risk", "\n".join(table_lines))],
        fatal_reason="" if positions else "no bond positions supplied",
    )
