"""Production-hardening tests for rsa-bond-calculator (real/PLAN.md canaries & upgrades)."""

from __future__ import annotations

from datetime import date

import pytest

from rsabond import (
    BONDS,
    all_in_price,
    analytical_modified_duration,
    breakeven_inflation,
    build_pricing_review,
    get_bond,
    load_auctions,
    macaulay_duration,
    modified_duration,
    price_change_summary,
    sa_settlement_date,
)


def test_load_auctions_rejects_unknown_or_misspelled_fields_loudly():
    """Fails on old e4eb0f6: passing fields=['yield'] silently let 45 suspect-yield rows leak in."""
    for bad in (["yield"], ["clearing_yeild"], ["date"], ["clearing_yield", "bogus_col"]):
        with pytest.raises(ValueError, match="Unknown auction field"):
            load_auctions(fields=bad)

    ds = load_auctions(fields=["clearing_yield"])
    assert ds.excluded_suspect_count >= 190
    assert all(
        "clearing_yield" not in {s.strip() for s in r.get("suspect_fields", "").split(",")}
        for r in ds.rows
        if r.get("quality") == "suspect"
    )


def test_analytical_duration_and_macaulay_match_bump_across_regimes():
    cases = [
        ("R2032", date(2026, 11, 9), 0.089),   # cum-coupon
        ("R2032", date(2027, 3, 25), 0.089),   # ex-coupon
        ("R2030", date(2029, 11, 15), 0.0925), # final coupon period (simple money-market discounting)
        ("R2053", date(2026, 5, 1), 0.09185),  # ultra-long 27y bond
    ]
    for code, settle, ytm in cases:
        b = get_bond(code)
        md_bump = modified_duration(b, settle, ytm)
        md_ana = analytical_modified_duration(b, settle, ytm)
        mac = macaulay_duration(b, settle, ytm)
        assert md_ana == pytest.approx(md_bump, abs=1e-5), f"{code} on {settle}"
        assert mac >= md_ana > 0.0


def test_price_change_summary_convexity_beats_duration_only():
    b = get_bond("R2037")
    s = price_change_summary(b, date(2026, 11, 9), 0.10, dy=0.04, nominal=10_000_000.0)
    assert s.actual_pct < 0.0
    assert abs(s.duration_convexity_pct - s.actual_pct) < abs(s.duration_only_pct - s.actual_pct)
    p0 = all_in_price(b, date(2026, 11, 9), 0.10)
    p1 = all_in_price(b, date(2026, 11, 9), 0.14)
    assert s.actual_pct == pytest.approx(p1 / p0 - 1.0, abs=1e-12)


def test_breakeven_inflation_fisher_and_simple():
    be = breakeven_inflation(0.10, 0.045)
    expected_fisher = 2.0 * ((1.0 + 0.10 / 2.0) / (1.0 + 0.045 / 2.0) - 1.0)
    assert be.fisher_breakeven == pytest.approx(expected_fisher, abs=1e-12)
    assert be.simple_spread == pytest.approx(0.055, abs=1e-12)
    assert be.fisher_breakeven < be.simple_spread
    with pytest.raises(ValueError):
        breakeven_inflation(float("nan"), 0.04)


def test_sa_settlement_date_skips_weekends_and_sunday_monday_holidays():
    # 2026-04-27 (Freedom Day) is a Monday; Tuesday 2026-04-21 + 3bd = Friday 2026-04-24
    assert sa_settlement_date(date(2026, 4, 21), 3) == date(2026, 4, 24)
    # Thursday 2026-04-23 + 3bd skips Sat 25, Sun 26, Mon 27 (Freedom Day) -> Wed 2026-04-29
    assert sa_settlement_date(date(2026, 4, 23), 3) == date(2026, 4, 29)
    # 2026-08-09 (National Women's Day) is a Sunday -> Monday 2026-08-10 is observed!
    # Thu 2026-08-06 + 3bd skips Sat 8, Sun 9, Mon 10 -> Wed 2026-08-12
    assert sa_settlement_date(date(2026, 8, 6), 3) == date(2026, 8, 12)


def test_review_page_hardening_on_empty_and_matured_positions_and_earned_proven():
    # Empty positions MUST be DO NOT USE, never READY
    pg_empty = build_pricing_review([], date(2026, 11, 9))
    assert pg_empty.verdict == "DO NOT USE"

    # Matured bond MUST NOT crash with IndexError, MUST raise High item and READY AFTER REVIEW
    pg_mat = build_pricing_review([("R2030", 0.09, 1_000_000.0)], date(2030, 1, 31))
    assert pg_mat.verdict == "READY AFTER REVIEW"
    assert any("already matured" in it.item for it in pg_mat.items)
    assert len(pg_mat.canaries) == 5 and all(c.caught for c in pg_mat.canaries)

    # Active bonds genuinely earn Proven on BOTH price and analytical duration cross-check
    pg_ok = build_pricing_review([(code, 0.095, 1_000_000.0) for code in sorted(BONDS)], date(2026, 11, 9))
    assert pg_ok.verdict == "READY"
    dur_sec = next(t for t in pg_ok.trust if "Modified duration" in t.section)
    assert dur_sec.label == "Proven" and "analytical -dP/dy / P" in dur_sec.basis


def test_settlement_skips_easter_and_declared_holidays():
    """Trading on the Wednesday before Easter 2026 used to settle on Family Day itself."""
    from datetime import date as d
    from rsabond.calc import _easter, sa_settlement_date as settle
    assert [_easter(y) for y in (2019, 2022, 2024, 2025, 2026, 2027)] == [d(2019, 4, 21), d(2022, 4, 17), d(2024, 3, 31), d(2025, 4, 20), d(2026, 4, 5), d(2027, 3, 28)]
    assert settle(d(2026, 4, 1)) == d(2026, 4, 8)
    assert settle(d(2024, 5, 27)) == d(2024, 5, 31)      # election day, 29 May 2024
    assert settle(d(2022, 12, 22)) == d(2022, 12, 29)    # 27 December 2022 was declared
    assert settle(d(2026, 11, 3)) == d(2026, 11, 9)      # election day, 4 November 2026
