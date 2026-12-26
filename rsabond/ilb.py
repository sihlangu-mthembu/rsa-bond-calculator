"""South African Government Inflation-Linked Bond (ILB) pricing under JSE / BESA conventions.

Index source (stated explicitly so every calculation is traceable):
- Headline Consumer Price Index (CPI), All Urban Areas, Statistical Release P0141,
  published monthly by Statistics South Africa (Stats SA), rebased December 2024 = 100.
- Bond Base CPI values are from National Treasury Media Statement (7 March 2025):
  "Impact of the CPI rebasing and re-weighting on inflation-linked government bonds"
  (https://www.treasury.gov.za/ and https://www.gov.za/).

Pricing rules (JSE / BESA Pricing Methodology for Inflation-Linked Bonds):
- Reference CPI on the 1st of month m equals Headline CPI for month (m - 4).
- On day d of a month with D calendar days, Reference CPI linearly interpolates:
      RefCPI(d) = CPI(m - 4) + ((d - 1) / D) * (CPI(m - 3) - CPI(m - 4))
- Unrounded Index Ratio = RefCPI(settle) / BaseCPI (floored at 1.0 only at final redemption).
- Real (unadjusted) all-in price, accrued interest, and clean price are calculated from the
  real yield using the standard JSE bond pricing formula, then multiplied by the unrounded
  Index Ratio to obtain Rand settlement prices per R100 nominal.
"""

from __future__ import annotations

import calendar
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from .bonds import Bond
from .calc import (
    BOOKS_CLOSED_DAYS,
    accrued_interest,
    all_in_price,
    bpv,
    clean_price,
    is_ex_coupon,
    modified_duration,
    yield_from_price,
)

INDEX_SOURCE = (
    "Statistics South Africa Headline CPI (All Urban Areas, Release P0141, Dec 2024 = 100); "
    "Base CPIs per National Treasury Media Statement (7 March 2025)"
)


@dataclass(frozen=True)
class ILBond:
    code: str
    real_coupon: float               # annual real coupon rate, e.g. 0.025 for 2.50%
    maturity: date
    coupon_days: tuple[tuple[int, int], tuple[int, int]]
    base_cpi: float                  # rebased Dec 2024 = 100 Base CPI
    base_cpi_basis: str = "Dec 2024 = 100 (National Treasury, 7 March 2025)"
    index_source: str = INDEX_SOURCE

    def as_real_bond(self) -> Bond:
        return Bond(self.code, self.real_coupon, self.maturity, self.coupon_days)


# Rebased Base CPIs (Dec 2024 = 100) from National Treasury Media Statement (7 March 2025)
IL_BONDS: dict[str, ILBond] = {
    b.code: b
    for b in [
        ILBond("I2029", 0.01875, date(2029, 3, 31), ((3, 31), (9, 30)), 67.3137857673794),
        ILBond("I2033", 0.01875, date(2033, 2, 28), ((2, 28), (8, 31)), 63.1499539682726),
        ILBond("I2038", 0.02250, date(2038, 1, 31), ((1, 31), (7, 31)), 53.8350297509551),
        ILBond("I2046", 0.02500, date(2046, 3, 31), ((3, 31), (9, 30)), 57.1185870968389),
        ILBond("I2050", 0.02500, date(2050, 12, 31), ((6, 30), (12, 31)), 53.8845872597342),
    ]
}


def get_ilb(code: str) -> ILBond:
    try:
        return IL_BONDS[code.upper()]
    except KeyError:
        raise KeyError(f"Unknown ILB {code!r}. Available: {', '.join(sorted(IL_BONDS))}") from None


def _shift_months(year: int, month: int, delta_months: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + delta_months
    y, m0 = divmod(total, 12)
    return y, m0 + 1


def reference_cpi(settle: date, monthly_cpi: Mapping[tuple[int, int], float]) -> float:
    """Daily Reference CPI using SA 3-to-4-month lag linear interpolation."""
    ym_4 = _shift_months(settle.year, settle.month, -4)
    ym_3 = _shift_months(settle.year, settle.month, -3)
    if ym_4 not in monthly_cpi or ym_3 not in monthly_cpi:
        raise KeyError(
            f"Monthly CPI required for {ym_4[0]}-{ym_4[1]:02d} and {ym_3[0]}-{ym_3[1]:02d} "
            f"to compute Reference CPI on {settle.isoformat()}"
        )
    c4 = float(monthly_cpi[ym_4])
    c3 = float(monthly_cpi[ym_3])
    if not (math.isfinite(c4) and math.isfinite(c3) and c4 > 0 and c3 > 0):
        raise ValueError(f"CPI values must be finite and positive, got {c4!r} and {c3!r}")
    days_in_month = calendar.monthrange(settle.year, settle.month)[1]
    return c4 + ((settle.day - 1) / days_in_month) * (c3 - c4)


def index_ratio(
    bond: ILBond,
    ref_cpi: float,
    *,
    apply_redemption_floor: bool = False,
) -> float:
    """Unrounded Index Ratio = RefCPI / BaseCPI (floored at 1.0 when redeeming principal)."""
    if not math.isfinite(ref_cpi) or ref_cpi <= 0:
        raise ValueError(f"ref_cpi must be finite and positive, got {ref_cpi!r}")
    if not math.isfinite(bond.base_cpi) or bond.base_cpi <= 0:
        raise ValueError(f"base_cpi must be finite and positive, got {bond.base_cpi!r}")
    ir = ref_cpi / bond.base_cpi
    return max(1.0, ir) if apply_redemption_floor else ir


@dataclass(frozen=True)
class ILBPrice:
    bond: str
    settle: date
    real_ytm: float
    ref_cpi: float
    base_cpi: float
    index_ratio: float
    ex_coupon: bool
    real_accrued: float
    real_clean: float
    real_all_in: float
    accrued_interest: float          # inflation-adjusted per R100 nominal
    clean_price: float               # inflation-adjusted per R100 nominal
    all_in_price: float              # inflation-adjusted per R100 nominal
    real_modified_duration: float
    nominal_bpv: float               # Rand price change per R100 nominal for -1bp real yield drop
    index_source: str


def ilb_price(
    bond: ILBond,
    settle: date,
    real_ytm: float,
    ref_cpi: float,
    books_closed_days: int = BOOKS_CLOSED_DAYS,
) -> ILBPrice:
    """Price an RSA Inflation-Linked Bond per R100 nominal under JSE / BESA conventions."""
    rb = bond.as_real_bond()
    ir = index_ratio(bond, ref_cpi, apply_redemption_floor=(settle >= bond.maturity))
    ex = is_ex_coupon(rb, settle, books_closed_days)
    r_ai = accrued_interest(rb, settle, books_closed_days)
    r_aip = all_in_price(rb, settle, real_ytm, books_closed_days)
    r_cln = clean_price(rb, settle, real_ytm, books_closed_days)
    r_md = modified_duration(rb, settle, real_ytm, books_closed_days)
    r_bpv = bpv(rb, settle, real_ytm, books_closed_days)

    aip = r_aip * ir
    ai = r_ai * ir
    cln = aip - ai
    return ILBPrice(
        bond=bond.code,
        settle=settle,
        real_ytm=real_ytm,
        ref_cpi=ref_cpi,
        base_cpi=bond.base_cpi,
        index_ratio=ir,
        ex_coupon=ex,
        real_accrued=r_ai,
        real_clean=r_cln,
        real_all_in=r_aip,
        accrued_interest=ai,
        clean_price=cln,
        all_in_price=aip,
        real_modified_duration=r_md,
        nominal_bpv=r_bpv * ir,
        index_source=bond.index_source,
    )


def ilb_yield_from_price(
    bond: ILBond,
    settle: date,
    price: float,
    ref_cpi: float,
    *,
    clean: bool = True,
    books_closed_days: int = BOOKS_CLOSED_DAYS,
) -> float:
    """Solve for the real yield reproducing an inflation-adjusted clean or all-in price (<1e-12)."""
    if not math.isfinite(price) or price <= 0:
        raise ValueError(f"price must be finite and positive, got {price!r}")
    ir = index_ratio(bond, ref_cpi)
    real_px = price / ir
    return yield_from_price(bond.as_real_bond(), settle, real_px, clean=clean, books_closed_days=books_closed_days)


@dataclass(frozen=True)
class BreakevenInflation:
    nominal_ytm: float
    real_ytm: float
    simple_spread: float
    fisher_breakeven: float


def breakeven_inflation(nominal_ytm: float, real_ytm: float) -> BreakevenInflation:
    """Implied semi-annual breakeven inflation between a nominal SAGB yield and a matched-maturity ILB real yield.

    Uses the exact semi-annual Fisher relation: ``2 * ((1 + y_nom/2) / (1 + y_real/2) - 1)``.
    """
    if not (math.isfinite(nominal_ytm) and math.isfinite(real_ytm)):
        raise ValueError("nominal_ytm and real_ytm must be finite")
    if real_ytm <= -2.0 or nominal_ytm <= -2.0:
        raise ValueError("yields must be > -2.0 (-200%)")
    fisher = 2.0 * ((1.0 + nominal_ytm / 2.0) / (1.0 + real_ytm / 2.0) - 1.0)
    return BreakevenInflation(
        nominal_ytm=nominal_ytm,
        real_ytm=real_ytm,
        simple_spread=nominal_ytm - real_ytm,
        fisher_breakeven=fisher,
    )
