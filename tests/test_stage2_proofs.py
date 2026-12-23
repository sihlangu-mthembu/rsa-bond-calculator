"""Stage 2 proofs for rsa-bond-calculator:
- Published JSE / rbond.co.za fixed-rate examples (cum-interest, ex-interest, coupon date, final period)
- 250+ random yield -> price -> yield round-trips to <1e-8 with independent closed-form recheck
- Inflation-linked bonds (Stats SA P0141 / National Treasury March 2025 Base CPI, 3-4m lag Ref CPI)
- Hidden measure surfaced (modified_duration, DV01, +1% yield Rand move)
- Shared reviewpage.py drift check & analyst review page verification
"""

from __future__ import annotations

import json
import random
from datetime import date, timedelta
from pathlib import Path

import pytest

from rsabond import (
    BONDS,
    IL_BONDS,
    INDEX_SOURCE,
    Bond,
    accrued_interest,
    all_in_price,
    build_pricing_review,
    clean_price,
    coupon_dates,
    get_bond,
    get_ilb,
    ilb_price,
    ilb_yield_from_price,
    index_ratio,
    is_ex_coupon,
    modified_duration,
    rand_move_1pct,
    reference_cpi,
    yield_from_price,
)
from rsabond.cli import main
from rsabond.review import _independent_jse_price
from rsabond.reviewpage import render_markdown, self_sha256, write_review

APPROVED_REVIEWPAGE_SHA256 = "34dc87fc56bbdd1ff66af508b8b1630b3bf6b78826ea31b763a8633496a9a230"


def test_reviewpage_matches_approved_hash():
    assert self_sha256() == APPROVED_REVIEWPAGE_SHA256


# Published third-party JSE/BESA reference figures queried from https://rbond.co.za/api/v1/bonds/price/
# on 2026-12-23 (independent public JSE YieldX / QuantLib pricer).
PUBLISHED_JSE_EXAMPLES = [
    # (code, settle, ytm, ref_aip, ref_clean, ref_ai, ref_mod_dur, is_ex)
    ("R2032", date(2026, 11, 9), 0.0890, 98.15547, 97.25136, 0.90411, 4.216683, False),
    ("R2032", date(2027, 3, 25), 0.0890, 97.28230, 97.41792, -0.13562, 4.021701, True),   # ex-interest!
    ("R2035", date(2026, 11, 9), 0.0975, 96.78661, 95.08456, 1.70205, 5.607195, False),
    ("R2037", date(2026, 7, 24), 0.1025, 88.73222, 88.89523, -0.16301, 6.604249, True),   # ex-interest!
    ("R2032", date(2026, 9, 30), 0.0825, 100.00000, 100.00000, 0.00000, 4.350857, False),  # coupon date par!
    ("R2040", date(2026, 11, 9), 0.1050, 91.84652, 89.35611, 2.49041, 7.099599, False),
]


@pytest.mark.parametrize(
    "code,settle,ytm,ref_aip,ref_clean,ref_ai,ref_md,expect_ex",
    PUBLISHED_JSE_EXAMPLES,
)
def test_matches_published_jse_examples_including_ex_interest(
    code, settle, ytm, ref_aip, ref_clean, ref_ai, ref_md, expect_ex
):
    b = get_bond(code)
    assert is_ex_coupon(b, settle) is expect_ex
    assert all_in_price(b, settle, ytm) == pytest.approx(ref_aip, abs=1e-5)
    assert clean_price(b, settle, ytm) == pytest.approx(ref_clean, abs=1e-5)
    assert accrued_interest(b, settle) == pytest.approx(ref_ai, abs=1e-5)
    assert modified_duration(b, settle, ytm) == pytest.approx(ref_md, abs=5e-3)
    # Round-trip from published clean price matches input yield to < 1e-6 (limited only by 5-dec input)
    y_from_pub = yield_from_price(b, settle, ref_clean, clean=True)
    assert y_from_pub == pytest.approx(ytm, abs=1e-6)


def test_final_coupon_period_matches_jse_simple_money_market_convention():
    # R2030 legal offering circular dates (31 Jan / 31 Jul, maturity 2030-01-31) from rbond.co.za:
    # settle 2029-11-15 @ 9.25% -> AIP 102.00942, Clean 99.66421, AI 2.34521
    r2030_jse = Bond("R2030_JSE", 0.0800, date(2030, 1, 31), ((1, 31), (7, 31)))
    s = date(2029, 11, 15)
    assert all_in_price(r2030_jse, s, 0.0925) == pytest.approx(102.00942, abs=1e-5)
    assert clean_price(r2030_jse, s, 0.0925) == pytest.approx(99.66421, abs=1e-5)
    assert accrued_interest(r2030_jse, s) == pytest.approx(2.34521, abs=1e-5)
    assert yield_from_price(r2030_jse, s, clean_price(r2030_jse, s, 0.0925)) == pytest.approx(0.0925, abs=1e-8)


def test_250_random_yield_price_yield_roundtrips_and_independent_recheck():
    """250 random fixed-rate bonds, settlement dates (cum, ex, coupon, final period), and yields:
    yield -> price -> yield matches to < 1e-8 AND independent closed-form annuity matches to < 1e-8."""
    rng = random.Random(20261223)
    on_cycle_bonds = [b for b in BONDS.values() if b.code != "R2030"]
    ex_seen = 0
    final_period_seen = 0

    for i in range(250):
        b = rng.choice(on_cycle_bonds)
        if i % 5 == 0:
            # Deliberately sample ex-coupon window (1..10 days before a coupon)
            cds = coupon_dates(b, date(2026, 6, 1))
            target_c = rng.choice(cds[:-1] if len(cds) > 1 else cds)
            settle = target_c - timedelta(days=rng.randint(1, 10))
            ex_seen += 1
        elif i % 11 == 0:
            # Deliberately sample final coupon period
            settle = b.maturity - timedelta(days=rng.randint(15, 150))
            final_period_seen += 1
        else:
            span = (b.maturity - date(2026, 1, 1)).days - 15
            settle = date(2026, 1, 1) + timedelta(days=rng.randint(0, max(1, span)))

        ytm = rng.uniform(0.02, 0.22)
        aip = all_in_price(b, settle, ytm)
        cln = clean_price(b, settle, ytm)
        ai = accrued_interest(b, settle)

        assert aip == pytest.approx(cln + ai, abs=1e-12)
        assert aip == pytest.approx(_independent_jse_price(b, settle, ytm), abs=1e-8)
        assert yield_from_price(b, settle, cln, clean=True) == pytest.approx(ytm, abs=1e-8)
        assert yield_from_price(b, settle, aip, clean=False) == pytest.approx(ytm, abs=1e-8)

    assert ex_seen >= 40 and final_period_seen >= 15


def test_ilb_reference_cpi_interpolation_pricing_roundtrip_and_index_source():
    """Verify SA 3-4 month lag Stats SA CPI interpolation, National Treasury March 2025 Base CPIs,
    inflation-adjusted clean/all-in pricing, redemption floor, and < 1e-8 real-yield round-trip."""
    # Monthly CPI series (Dec 2024 = 100 basis)
    cpi = {
        (2026, 7): 106.0,   # m - 4 for Nov 2026
        (2026, 8): 106.6,   # m - 3 for Nov 2026
    }
    # 1 Nov 2026 -> exactly CPI(Jul 2026) = 106.0
    assert reference_cpi(date(2026, 11, 1), cpi) == pytest.approx(106.0, abs=1e-12)
    # 16 Nov 2026 -> day 16 of 30-day month -> 106.0 + (15/30)*(106.6 - 106.0) = 106.3
    ref_mid = reference_cpi(date(2026, 11, 16), cpi)
    assert ref_mid == pytest.approx(106.3, abs=1e-12)

    # Check all 5 National Treasury rebased ILBs
    assert set(IL_BONDS) == {"I2029", "I2033", "I2038", "I2046", "I2050"}
    assert "Statistics South Africa" in INDEX_SOURCE
    assert "National Treasury" in INDEX_SOURCE

    rng = random.Random(20260307)
    for _code, ib in IL_BONDS.items():
        res = ilb_price(ib, date(2026, 11, 16), 0.045, ref_mid)
        assert res.index_ratio == pytest.approx(ref_mid / ib.base_cpi, abs=1e-12)
        assert res.all_in_price == pytest.approx(res.real_all_in * res.index_ratio, abs=1e-10)
        assert res.clean_price == pytest.approx(res.all_in_price - res.accrued_interest, abs=1e-10)
        assert "Statistics South Africa" in res.index_source
        # Real-yield round-trip across clean & all-in to < 1e-8
        assert ilb_yield_from_price(ib, date(2026, 11, 16), res.clean_price, ref_mid, clean=True) == pytest.approx(
            0.045, abs=1e-8
        )
        assert ilb_yield_from_price(ib, date(2026, 11, 16), res.all_in_price, ref_mid, clean=False) == pytest.approx(
            0.045, abs=1e-8
        )
        # Random real yields & dates (including ex-coupon)
        for _ in range(10):
            y = rng.uniform(0.005, 0.09)
            s = date(2026, 1, 1) + timedelta(days=rng.randint(0, 700))
            p = ilb_price(ib, s, y, ref_mid)
            assert ilb_yield_from_price(ib, s, p.clean_price, ref_mid) == pytest.approx(y, abs=1e-8)

    # Redemption floor protects principal against deflation (IR < 1.0 floored at 1.0)
    i2050 = get_ilb("I2050")
    assert index_ratio(i2050, 40.0, apply_redemption_floor=False) < 1.0
    assert index_ratio(i2050, 40.0, apply_redemption_floor=True) == 1.0


def test_hidden_measure_modified_duration_and_review_page(tmp_path: Path, capsys):
    """Modified duration and Rand move for +1% yield shift appear in CLI output and review page."""
    rc = main(["price", "R2032", "--settle", "2026-11-09", "--ytm", "8.90", "--nominal", "1000000"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Modified duration:" in out
    assert "+1% yield move:" in out
    assert "DV01" in out

    # Rand move for +1% matches -mod_dur * 1% * all_in_value
    b = get_bond("R2032")
    m1 = rand_move_1pct(b, date(2026, 11, 9), 0.089, nominal=1_000_000.0)
    assert m1 == pytest.approx(-41389.0, abs=50.0)

    # CLI ilb command runs and states index source
    assert main(["ilb", "I2050", "--settle", "2026-11-16", "--ytm", "4.50", "--ref-cpi", "106.3"]) == 0
    ilb_out = capsys.readouterr().out
    assert "Index source:" in ilb_out and "Statistics South Africa" in ilb_out

    # Review page generation
    rev_dir = tmp_path / "rev"
    rc_rev = main([
        "review", "R2032:8.90", "R2035:9.75", "R2040:10.50",
        "--settle", "2026-11-09", "--out-dir", str(rev_dir),
    ])
    assert rc_rev == 0
    md = (rev_dir / "review.md").read_text(encoding="utf-8")
    j = json.loads((rev_dir / "review.json").read_text(encoding="utf-8"))
    assert j["verdict"] == "READY"
    assert "Modified duration" in md or "Mod duration" in md
    assert "Rand move (+1% yield)" in md
    assert "Planted-error self-check: **5 of 5 caught**" in md
    assert "Proven" in md

    # Off-cycle R2030 surfaces a Medium review item and cannot be plain READY
    page_r2030 = build_pricing_review([("R2030", 0.0925, 1_000_000.0)], date(2026, 11, 9))
    assert page_r2030.verdict == "READY AFTER REVIEW"
    assert any("off-cycle" in it.item.lower() for it in page_r2030.items)
    write_review(page_r2030, tmp_path / "rev30")
    assert "off-cycle" in render_markdown(page_r2030).lower()
