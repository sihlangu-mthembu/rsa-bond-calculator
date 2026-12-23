"""Stage 2 proofs for rsa-bond-calculator:
- Maturity-on-coupon-cycle check across every shipped bond in BONDS and IL_BONDS
- 27 published JSE / rbond.co.za fixed-rate examples across ALL 11 shipped bonds (22 real
  National Treasury auction settlement dates + ex-interest, leap-year Feb, coupon date, final period)
- 250 random yield -> price -> yield round-trips across ALL 11 shipped bonds (no exclusions) to <1e-8
  with independent closed-form recheck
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
from rsabond.bonds import validate_bond_schedule
from rsabond.cli import main
from rsabond.review import _independent_jse_price
from rsabond.reviewpage import render_markdown, self_sha256, write_review

APPROVED_REVIEWPAGE_SHA256 = "34dc87fc56bbdd1ff66af508b8b1630b3bf6b78826ea31b763a8633496a9a230"


def test_reviewpage_matches_approved_hash():
    assert self_sha256() == APPROVED_REVIEWPAGE_SHA256


def test_every_shipped_bond_maturity_falls_on_coupon_date():
    """Every shipped bond's maturity must fall on one of its coupon payment dates."""
    failing = [code for code, b in BONDS.items() if not validate_bond_schedule(b)]
    assert failing == [], f"Bonds whose maturity is off their coupon cycle: {failing}"
    # Explicitly confirm R2030 uses official JSE SENS dates (31 Jan / 31 Jul), not the erroneous Treasury schedule
    r2030 = get_bond("R2030")
    assert r2030.coupon_days == ((1, 31), (7, 31))
    assert r2030.maturity == date(2030, 1, 31)


# 27 published third-party JSE/BESA reference prices queried from https://rbond.co.za/api/v1/bonds/price/{bond}
# on 2026-12-23 covering EVERY bond in BONDS (11/11), 22 real National Treasury auction T+3 settlements,
# leap-year February ex-interest (R214 2012-02-24 -> ncd 2012-02-29), ex-interest, coupon date par, and final period.
PUBLISHED_JSE_EXAMPLES = [
    # (code, settle, ytm, ref_aip, ref_clean, ref_ai, ref_mod_dur, label)
    ("R213", date(2013, 5, 17), 0.074200, 97.35661, 95.86072, 1.49589, 9.760973, "auction 2013-05-14"),
    ("R213", date(2025, 4, 4), 0.095150, 89.48812, 88.81688, 0.67123, 4.612708, "auction 2025-04-01"),
    ("R2030", date(2016, 4, 22), 0.092100, 92.44276, 90.64550, 1.79726, 7.794787, "auction 2016-04-19"),
    ("R2030", date(2023, 3, 3), 0.100800, 90.49056, 89.81111, 0.67945, 5.054731, "auction 2023-02-28"),
    ("R2032", date(2018, 1, 26), 0.090600, 96.25909, 93.59197, 2.66712, 7.829030, "auction 2018-01-23"),
    ("R2032", date(2025, 8, 1), 0.091750, 98.21549, 95.43535, 2.78014, 4.852080, "auction 2025-07-29"),
    ("R2033", date(2024, 12, 6), 0.097450, 103.24369, 101.40807, 1.83562, 5.487854, "auction 2024-12-03"),
    ("R2033", date(2026, 9, 18), 0.087500, 110.78677, 106.10184, 4.68493, 4.591068, "auction 2026-09-15"),
    ("R2035", date(2018, 6, 8), 0.092800, 98.97943, 96.54792, 2.43151, 8.286042, "auction 2018-06-05"),
    ("R2035", date(2025, 8, 8), 0.096500, 99.10147, 95.18674, 3.91473, 6.013053, "auction 2025-08-05"),
    ("R209", date(2012, 6, 1), 0.088600, 75.31762, 74.25598, 1.06164, 10.364706, "auction 2012-05-29"),
    ("R209", date(2018, 9, 14), 0.098450, 73.09457, 70.23498, 2.85959, 8.735912, "auction 2018-09-11"),
    ("R2037", date(2016, 9, 9), 0.094150, 92.67768, 91.74618, 0.93151, 9.076337, "auction 2016-09-06"),
    ("R2037", date(2026, 9, 18), 0.091200, 97.01207, 95.87098, 1.14110, 6.632806, "auction 2026-09-15"),
    ("R2038", date(2025, 3, 14), 0.109050, 104.71103, 99.79494, 4.91610, 6.557125, "auction 2025-03-11"),
    ("R2038", date(2026, 10, 2), 0.092100, 111.71471, 111.65512, 0.05959, 6.768000, "auction 2026-09-29"),
    ("R2040", date(2018, 9, 7), 0.098400, 93.46830, 92.53132, 0.93699, 8.911520, "auction 2018-09-04"),
    ("R2040", date(2026, 9, 18), 0.094400, 97.87551, 96.66729, 1.20822, 7.490796, "auction 2026-09-15"),
    ("R214", date(2012, 2, 24), 0.087550, 76.29973, 76.38877, -0.08904, 10.969870, "auction 2012-02-21 leap-ex"),
    ("R214", date(2018, 8, 31), 0.096700, 71.13426, 71.13426, 0.00000, 9.786156, "auction 2018-08-28 coupon-dt"),
    ("R2053", date(2023, 12, 8), 0.122100, 97.50859, 95.31099, 2.19760, 7.794343, "auction 2023-12-05"),
    ("R2053", date(2026, 5, 1), 0.091850, 125.16231, 124.17498, 0.98733, 9.541968, "auction 2026-04-28"),
    ("R2030", date(2029, 11, 15), 0.092500, 102.00942, 99.66421, 2.34521, 0.206921, "final_period"),
    ("R2030", date(2026, 7, 24), 0.089500, 97.03398, 97.18741, -0.15342, 2.999793, "ex_interest"),
    ("R2032", date(2027, 3, 25), 0.089000, 97.28230, 97.41792, -0.13562, 4.021701, "ex_interest"),
    ("R2037", date(2026, 7, 24), 0.102500, 88.73222, 88.89523, -0.16301, 6.604249, "ex_interest"),
    ("R2032", date(2026, 9, 30), 0.082500, 100.00000, 100.00000, 0.00000, 4.350857, "coupon_date_par"),
]


def test_published_jse_examples_cover_every_bond_in_registry():
    tested_codes = {row[0] for row in PUBLISHED_JSE_EXAMPLES}
    assert tested_codes == set(BONDS.keys())
    assert len(PUBLISHED_JSE_EXAMPLES) >= 20


@pytest.mark.parametrize(
    "code,settle,ytm,ref_aip,ref_clean,ref_ai,ref_md,label",
    PUBLISHED_JSE_EXAMPLES,
)
def test_matches_published_jse_examples_all_11_bonds(
    code, settle, ytm, ref_aip, ref_clean, ref_ai, ref_md, label
):
    b = get_bond(code)
    assert all_in_price(b, settle, ytm) == pytest.approx(ref_aip, abs=1e-5), f"{code} {label} AIP"
    assert clean_price(b, settle, ytm) == pytest.approx(ref_clean, abs=1e-5), f"{code} {label} Clean"
    assert accrued_interest(b, settle) == pytest.approx(ref_ai, abs=1e-5), f"{code} {label} AI"
    assert modified_duration(b, settle, ytm) == pytest.approx(ref_md, abs=5e-3), f"{code} {label} MD"
    assert is_ex_coupon(b, settle) is (ref_ai < 0.0)
    # Round-trip from published clean price matches input yield to < 1e-6 (limited only by 5-dec input)
    y_from_pub = yield_from_price(b, settle, ref_clean, clean=True)
    assert y_from_pub == pytest.approx(ytm, abs=1e-6)


def test_250_random_yield_price_yield_roundtrips_all_shipped_bonds():
    """250 random tests across ALL 11 shipped bonds (zero exclusions), settlement dates (cum, ex,
    coupon, final period), and yields: yield -> price -> yield matches to < 1e-8 AND independent
    closed-form annuity matches to < 1e-8."""
    rng = random.Random(20261223)
    all_bonds = list(BONDS.values())
    ex_seen = 0
    final_period_seen = 0
    seen_codes: set[str] = set()

    for i in range(250):
        b = all_bonds[i % len(all_bonds)] if i < len(all_bonds) else rng.choice(all_bonds)
        seen_codes.add(b.code)
        if i % 5 == 0:
            cds = coupon_dates(b, date(2026, 6, 1))
            target_c = rng.choice(cds[:-1] if len(cds) > 1 else cds)
            settle = target_c - timedelta(days=rng.randint(1, 10))
            ex_seen += 1
        elif i % 11 == 0:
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

    assert seen_codes == set(BONDS.keys())
    assert ex_seen >= 40 and final_period_seen >= 15


def test_ilb_reference_cpi_interpolation_pricing_roundtrip_and_index_source():
    """Verify SA 3-4 month lag Stats SA CPI interpolation, National Treasury March 2025 Base CPIs,
    inflation-adjusted clean/all-in pricing, redemption floor, and < 1e-8 real-yield round-trip."""
    cpi = {
        (2026, 7): 106.0,   # m - 4 for Nov 2026
        (2026, 8): 106.6,   # m - 3 for Nov 2026
    }
    assert reference_cpi(date(2026, 11, 1), cpi) == pytest.approx(106.0, abs=1e-12)
    ref_mid = reference_cpi(date(2026, 11, 16), cpi)
    assert ref_mid == pytest.approx(106.3, abs=1e-12)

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
        assert ilb_yield_from_price(ib, date(2026, 11, 16), res.clean_price, ref_mid, clean=True) == pytest.approx(
            0.045, abs=1e-8
        )
        assert ilb_yield_from_price(ib, date(2026, 11, 16), res.all_in_price, ref_mid, clean=False) == pytest.approx(
            0.045, abs=1e-8
        )
        for _ in range(10):
            y = rng.uniform(0.005, 0.09)
            s = date(2026, 1, 1) + timedelta(days=rng.randint(0, 700))
            p = ilb_price(ib, s, y, ref_mid)
            assert ilb_yield_from_price(ib, s, p.clean_price, ref_mid) == pytest.approx(y, abs=1e-8)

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

    b = get_bond("R2032")
    m1 = rand_move_1pct(b, date(2026, 11, 9), 0.089, nominal=1_000_000.0)
    assert m1 == pytest.approx(-41389.0, abs=50.0)

    assert main(["ilb", "I2050", "--settle", "2026-11-16", "--ytm", "4.50", "--ref-cpi", "106.3"]) == 0
    ilb_out = capsys.readouterr().out
    assert "Index source:" in ilb_out and "Statistics South Africa" in ilb_out

    rev_dir = tmp_path / "rev"
    rc_rev = main([
        "review", "R2030:9.25", "R2032:8.90", "R2035:9.75", "R2040:10.50",
        "--settle", "2026-11-09", "--out-dir", str(rev_dir),
    ])
    assert rc_rev == 0
    md = (rev_dir / "review.md").read_text(encoding="utf-8")
    j = json.loads((rev_dir / "review.json").read_text(encoding="utf-8"))
    assert j["verdict"] == "READY"
    assert "Mod duration" in md
    assert "Rand move (+1% yield)" in md
    assert "Planted-error self-check: **5 of 5 caught**" in md
    assert "Proven" in md

    # Corrected shipped R2030 now passes cleanly as READY with Proven independent annuity check
    page_r2030 = build_pricing_review([("R2030", 0.0925, 1_000_000.0)], date(2029, 11, 15))
    assert page_r2030.verdict == "READY"
    write_review(page_r2030, tmp_path / "rev30")
    assert "102.00942" in render_markdown(page_r2030)
