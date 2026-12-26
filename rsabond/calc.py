"""Coupon schedules, accrued interest, JSE pricing, yield, and duration for RSA fixed-rate bonds.

Conventions used (JSE / legacy BESA Bond Pricing Formula Specifications):
- Day count for accrued interest: actual/365.
- Books close BOOKS_CLOSED_DAYS (10) calendar days before each coupon date. A bond settling in
  that window trades ex-coupon: the buyer does not receive the next coupon, so accrued
  interest is negative.
- Regular discounting (> 1 coupon period remaining): semi-annual compounding using the exact
  broken-period fraction f = (NCD - settle) / (NCD - LCD) and integer semi-annual periods n
  thereafter, matching JSE / BESA published prices to 5 decimal places.
- Final coupon period (<= 1 coupon period remaining): JSE simple money-market discounting
  using actual/365: CF / (1 + ytm * (NCD - settle) / 365).
"""

from __future__ import annotations

import calendar
import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache

from .bonds import Bond

BOOKS_CLOSED_DAYS = 10
HALF_YEAR_DAYS = 365 / 2

# Fixed South African statutory public holidays (Public Holidays Act 36 of 1994).
# Good Friday and Family Day move with Easter and are worked out in _easter(). Days the President declares can't be
# worked out: those since 2006 are listed. Pass later ones as extra_holidays.
_DECLARED = frozenset({
    date(2006, 3, 1), date(2008, 5, 2), date(2009, 4, 22), date(2011, 5, 18), date(2011, 12, 27), date(2014, 5, 7),
    date(2016, 8, 3), date(2016, 12, 27), date(2019, 5, 8), date(2021, 11, 1), date(2022, 12, 27), date(2023, 12, 15),
    date(2024, 5, 29), date(2026, 11, 4),
})
_SA_FIXED_HOLIDAYS: tuple[tuple[int, int], ...] = (
    (1, 1),    # New Year's Day
    (3, 21),   # Human Rights Day
    (4, 27),   # Freedom Day
    (5, 1),    # Workers' Day
    (6, 16),   # Youth Day
    (8, 9),    # National Women's Day
    (9, 24),   # Heritage Day
    (12, 16),  # Day of Reconciliation
    (12, 25),  # Christmas Day
    (12, 26),  # Day of Goodwill
)


def _on(year: int, month: int, day: int) -> date:
    """Date in a given month; month-end February (day >= 28) maps to 29 Feb in leap years."""
    last_day = calendar.monthrange(year, month)[1]
    if month == 2 and day >= 28:
        return date(year, 2, last_day)
    return date(year, month, min(day, last_day))


def _easter(year: int) -> date:
    """Easter Sunday (Gregorian calendar, Butcher's method)."""
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    n = h + k - 7 * ((a + 11 * h + 22 * k) // 451) + 114
    return date(year, n // 31, n % 31 + 1)


def sa_fixed_holidays(year: int) -> frozenset[date]:
    """Fixed statutory SA public holidays in `year`, applying the Sunday->Monday observance rule."""
    days: set[date] = set()
    for m, d in _SA_FIXED_HOLIDAYS:
        hol = date(year, m, d)
        days.add(hol)
        if hol.weekday() == 6:  # Sunday -> following Monday is also a public holiday
            days.add(hol + timedelta(days=1))
    return frozenset(days)


def sa_settlement_date(
    trade_date: date,
    days: int = 3,
    *,
    extra_holidays: Iterable[date] = (),
) -> date:
    """Advance `days` South African business days (JSE T+3 default), skipping weekends and SA public holidays.

    Easter is worked out. Days declared by the President are listed up to 4 November 2026; pass later ones as ``extra_holidays``.
    """
    if days < 0:
        raise ValueError(f"days must be non-negative, got {days!r}")
    extra = frozenset(extra_holidays)
    cur = trade_date
    cached_year: int | None = None
    hols: frozenset[date] = frozenset()
    remaining = days
    while remaining > 0:
        cur += timedelta(days=1)
        if cur.year != cached_year:
            cached_year = cur.year
            easter = _easter(cur.year)
            moving = {easter - timedelta(days=2), easter + timedelta(days=1)}
            hols = sa_fixed_holidays(cur.year) | moving | _DECLARED
        if cur.weekday() < 5 and cur not in hols and cur not in extra:
            remaining -= 1
    return cur


def coupon_dates(bond: Bond, start: date, end: date | None = None) -> list[date]:
    """All regular coupon dates strictly after `start`, up to and including the maturity date.

    The maturity date is always the final payment date. If a printed coupon date falls after
    maturity in the final year, it is dropped.
    """
    end = end or bond.maturity
    dates = []
    for year in range(start.year, bond.maturity.year + 1):
        for month, day in bond.coupon_days:
            d = _on(year, month, day)
            if start < d < bond.maturity and d <= end:
                dates.append(d)
    if start < bond.maturity <= end:
        dates.append(bond.maturity)
    return sorted(set(dates))


def previous_coupon_date(bond: Bond, settle: date) -> date:
    """Most recent regular coupon date on or before settlement."""
    candidates = [
        _on(y, m, d)
        for y in (settle.year - 1, settle.year)
        for m, d in bond.coupon_days
    ]
    return max(d for d in candidates if d <= settle)


def _next_regular_coupon_date(bond: Bond, ref: date) -> date:
    """Earliest regular coupon date strictly after `ref` (ignoring maturity)."""
    candidates = [
        _on(y, m, d)
        for y in (ref.year, ref.year + 1)
        for m, d in bond.coupon_days
    ]
    return min(d for d in candidates if d > ref)


def _is_on_coupon_cycle(bond: Bond, d: date) -> bool:
    return any(d == _on(d.year, m, day) for m, day in bond.coupon_days)


def schedule(bond: Bond, settle: date) -> list[tuple[date, float]]:
    """Remaining cash flows per R100 nominal after `settle`: (payment date, amount).

    Regular coupons pay coupon/2. The final payment at maturity includes the redemption of
    100 plus a coupon: a full half-coupon if maturity falls on a coupon date, otherwise a
    coupon accrued actual/365 since the last regular coupon date.
    """
    flows = []
    dates = coupon_dates(bond, settle)
    for d in dates:
        if d == bond.maturity:
            if _is_on_coupon_cycle(bond, d):
                coupon = bond.coupon_per_period
            else:
                last = previous_coupon_date(bond, d - timedelta(days=1))
                coupon = 100 * bond.coupon * (d - last).days / 365
            flows.append((d, coupon + 100))
        else:
            flows.append((d, bond.coupon_per_period))
    return flows


@dataclass(frozen=True)
class _PriceInputs:
    matured: bool
    ex: bool
    ai: float
    n_after: int
    final_cf: float
    final_t: float
    # Precomputed (cash_flow_amount, total_half_year_exponent) pairs for n_after >= 1
    terms: tuple[tuple[float, float], ...]


@lru_cache(maxsize=4096)
def _price_inputs(bond: Bond, settle: date, books_closed_days: int = BOOKS_CLOSED_DAYS) -> _PriceInputs:
    """Precompute and cache calendar-only pricing inputs for `(bond, settle, books_closed_days)`."""
    if settle >= bond.maturity:
        return _PriceInputs(True, False, 0.0, 0, 0.0, 0.0, ())
    flows = schedule(bond, settle)
    if not flows:
        return _PriceInputs(True, False, 0.0, 0, 0.0, 0.0, ())

    ncd = flows[0][0]
    lcd = previous_coupon_date(bond, settle)
    ex = (ncd - settle).days <= books_closed_days
    ai = (-100.0 * bond.coupon * (ncd - settle).days / 365.0) if ex else (
        100.0 * bond.coupon * (settle - lcd).days / 365.0
    )
    n_after = len(flows) - 1
    if n_after == 0:
        final_cf = 100.0 if ex else flows[0][1]
        final_t = (ncd - settle).days / 365.0
        return _PriceInputs(False, ex, ai, 0, final_cf, final_t, ())

    period_days = (ncd - lcd).days
    f = (ncd - settle).days / period_days if period_days > 0 else 1.0
    terms: list[tuple[float, float]] = []
    if not ex:
        terms.append((flows[0][1], f))
    for idx in range(1, len(flows)):
        d, amt = flows[idx]
        if d == bond.maturity and not _is_on_coupon_cycle(bond, d):
            prev_c = flows[idx - 1][0]
            next_reg = _next_regular_coupon_date(bond, prev_c)
            stub_frac = (d - prev_c).days / (next_reg - prev_c).days
            exp = (idx - 1) + stub_frac
        else:
            exp = float(idx)
        terms.append((amt, exp + f))
    return _PriceInputs(False, ex, ai, n_after, 0.0, 0.0, tuple(terms))


def _eval_price_and_deriv(inp: _PriceInputs, ytm: float) -> tuple[float, float]:
    """Return `(all_in_price, dP_dy)` from cached `_PriceInputs`."""
    if inp.matured:
        return 0.0, 0.0
    if inp.n_after == 0:
        denom = 1.0 + ytm * inp.final_t
        if denom <= 0.0:
            raise ValueError(f"Yield {ytm!r} produces non-positive discount denominator in final period.")
        aip = inp.final_cf / denom
        dp_dy = -aip * inp.final_t / denom
        return aip, dp_dy

    half_denom = 1.0 + ytm / 2.0
    bp = 1.0 / half_denom
    aip = 0.0
    weighted = 0.0
    for amt, exp in inp.terms:
        pv = amt * (bp ** exp)
        aip += pv
        weighted += (exp * 0.5) * pv
    dp_dy = -weighted * bp
    return aip, dp_dy


def is_ex_coupon(bond: Bond, settle: date, books_closed_days: int = BOOKS_CLOSED_DAYS) -> bool:
    """True if settlement falls in the books-closed window before the next payment."""
    return _price_inputs(bond, settle, books_closed_days).ex


def accrued_interest(bond: Bond, settle: date, books_closed_days: int = BOOKS_CLOSED_DAYS) -> float:
    """Accrued interest per R100 nominal, actual/365. Negative when trading ex-coupon."""
    return _price_inputs(bond, settle, books_closed_days).ai


def all_in_price(bond: Bond, settle: date, ytm: float, books_closed_days: int = BOOKS_CLOSED_DAYS) -> float:
    """All-in (dirty) price per R100 nominal using the JSE / BESA Bond Pricing Formula."""
    if not math.isfinite(ytm) or ytm <= -2.0:
        raise ValueError(f"ytm must be finite and > -2.0 (-200%), got {ytm!r}")
    inp = _price_inputs(bond, settle, books_closed_days)
    if inp.matured:
        return 0.0
    if inp.n_after == 0:
        denom = 1.0 + ytm * inp.final_t
        if denom <= 0.0:
            raise ValueError(f"Yield {ytm!r} produces non-positive discount denominator in final period.")
        return inp.final_cf / denom
    bp = 1.0 / (1.0 + ytm / 2.0)
    return sum(amt * (bp ** exp) for amt, exp in inp.terms)


def clean_price(bond: Bond, settle: date, ytm: float, books_closed_days: int = BOOKS_CLOSED_DAYS) -> float:
    """Clean price = all-in price minus accrued interest."""
    inp = _price_inputs(bond, settle, books_closed_days)
    if inp.matured:
        if not math.isfinite(ytm) or ytm <= -2.0:
            raise ValueError(f"ytm must be finite and > -2.0 (-200%), got {ytm!r}")
        return 0.0
    return all_in_price(bond, settle, ytm, books_closed_days) - inp.ai


def yield_from_price(
    bond: Bond,
    settle: date,
    price: float,
    clean: bool = True,
    books_closed_days: int = BOOKS_CLOSED_DAYS,
) -> float:
    """Solve for the yield that reproduces `price` (clean by default) to <1e-12.

    Uses exact closed-form inversion in the final coupon period and safeguarded Newton-Raphson
    over cached schedule inputs for multi-period bonds.
    """
    if settle >= bond.maturity:
        raise ValueError("Bond has already matured on or before the settlement date.")
    if not math.isfinite(price) or price <= 0:
        raise ValueError(f"Price must be finite and positive, got {price!r}")

    inp = _price_inputs(bond, settle, books_closed_days)
    target_aip = (price + inp.ai) if clean else price
    if target_aip <= 0:
        raise ValueError("Price is outside the range this solver can match.")

    # Exact closed-form money-market inversion in the final coupon period
    if inp.n_after == 0:
        y = (inp.final_cf / target_aip - 1.0) / inp.final_t
        if y < -0.5 or y > 5.0:
            raise ValueError("Price is outside the range this solver can match.")
        return y

    lo, hi = -0.5, 1.0
    p_lo, _ = _eval_price_and_deriv(inp, lo)
    p_hi, _ = _eval_price_and_deriv(inp, hi)
    if (p_lo - target_aip) * (p_hi - target_aip) > 0:
        hi = 5.0
        p_hi, _ = _eval_price_and_deriv(inp, hi)
        if (p_lo - target_aip) * (p_hi - target_aip) > 0:
            raise ValueError("Price is outside the range this solver can match.")

    # Safeguarded Newton-Raphson starting near the bond's coupon rate
    y = min(max(bond.coupon, lo + 1e-6), hi - 1e-6)
    for _ in range(100):
        p_y, dp_dy = _eval_price_and_deriv(inp, y)
        err = p_y - target_aip
        if abs(err) < 1e-13:
            return y
        if err > 0.0:
            lo = y
        else:
            hi = y
        if abs(hi - lo) < 1e-13:
            return (lo + hi) / 2.0
        if dp_dy != 0.0:
            cand = y - err / dp_dy
            if lo < cand < hi:
                y = cand
                continue
        y = (lo + hi) / 2.0
    return (lo + hi) / 2.0


def macaulay_duration(bond: Bond, settle: date, ytm: float, books_closed_days: int = BOOKS_CLOSED_DAYS) -> float:
    """Exact analytical Macaulay duration in years under JSE discounting."""
    if not math.isfinite(ytm) or ytm <= -2.0:
        raise ValueError(f"ytm must be finite and > -2.0 (-200%), got {ytm!r}")
    inp = _price_inputs(bond, settle, books_closed_days)
    if inp.matured:
        return 0.0
    if inp.n_after == 0:
        denom = 1.0 + ytm * inp.final_t
        if denom <= 0.0:
            raise ValueError(f"Yield {ytm!r} produces non-positive discount denominator in final period.")
        return inp.final_t
    bp = 1.0 / (1.0 + ytm / 2.0)
    aip = 0.0
    weighted = 0.0
    for amt, exp in inp.terms:
        pv = amt * (bp ** exp)
        aip += pv
        weighted += (exp * 0.5) * pv
    if aip <= 0.0:
        raise ValueError(f"All-in price must be positive, got {aip}")
    return weighted / aip


def analytical_modified_duration(
    bond: Bond,
    settle: date,
    ytm: float,
    books_closed_days: int = BOOKS_CLOSED_DAYS,
) -> float:
    """Exact analytical modified duration -(1/P) * dP/dy under JSE discounting."""
    if not math.isfinite(ytm) or ytm <= -2.0:
        raise ValueError(f"ytm must be finite and > -2.0 (-200%), got {ytm!r}")
    inp = _price_inputs(bond, settle, books_closed_days)
    if inp.matured:
        return 0.0
    aip, dp_dy = _eval_price_and_deriv(inp, ytm)
    if aip <= 0.0:
        raise ValueError(f"All-in price must be positive, got {aip}")
    return -dp_dy / aip


def bpv(bond: Bond, settle: date, ytm: float, books_closed_days: int = BOOKS_CLOSED_DAYS) -> float:
    """Basis-point value (Rand price change per R100 nominal for a -1bp yield drop, positive)."""
    if settle >= bond.maturity:
        return 0.0
    p_up = all_in_price(bond, settle, ytm + 0.0001, books_closed_days)
    p_dn = all_in_price(bond, settle, ytm - 0.0001, books_closed_days)
    return (p_dn - p_up) / 2.0


def modified_duration(bond: Bond, settle: date, ytm: float, books_closed_days: int = BOOKS_CLOSED_DAYS) -> float:
    """Modified duration via central 1bp yield bump on all-in price."""
    if settle >= bond.maturity:
        return 0.0
    p0 = all_in_price(bond, settle, ytm, books_closed_days)
    if p0 <= 0:
        raise ValueError(f"All-in price must be positive, got {p0}")
    return bpv(bond, settle, ytm, books_closed_days) / (p0 * 0.0001)


def convexity(bond: Bond, settle: date, ytm: float, books_closed_days: int = BOOKS_CLOSED_DAYS) -> float:
    """Convexity via central 1bp yield bump on all-in price."""
    if settle >= bond.maturity:
        return 0.0
    p0 = all_in_price(bond, settle, ytm, books_closed_days)
    p_up = all_in_price(bond, settle, ytm + 0.0001, books_closed_days)
    p_dn = all_in_price(bond, settle, ytm - 0.0001, books_closed_days)
    return (p_up + p_dn - 2.0 * p0) / (p0 * (0.0001 ** 2))


def rand_move_1pct(
    bond: Bond,
    settle: date,
    ytm: float,
    nominal: float = 1_000_000.0,
    books_closed_days: int = BOOKS_CLOSED_DAYS,
) -> float:
    """First-order Rand price move for a +100bp (+1%) rise in yield (negative number)."""
    if settle >= bond.maturity:
        return 0.0
    p0 = all_in_price(bond, settle, ytm, books_closed_days)
    md = modified_duration(bond, settle, ytm, books_closed_days)
    return -(md * 0.01) * (p0 / 100.0) * nominal


@dataclass(frozen=True)
class PriceChangeSummary:
    bond: str
    settle: date
    ytm: float
    dy: float
    nominal: float
    actual_pct: float
    duration_only_pct: float
    duration_convexity_pct: float
    actual_rand: float
    duration_only_rand: float
    duration_convexity_rand: float


def price_change_summary(
    bond: Bond,
    settle: date,
    ytm: float,
    dy: float,
    nominal: float = 1_000_000.0,
    books_closed_days: int = BOOKS_CLOSED_DAYS,
) -> PriceChangeSummary:
    """Compare exact JSE full revaluation against duration-only and duration+convexity for shift `dy`."""
    p0 = all_in_price(bond, settle, ytm, books_closed_days)
    if p0 <= 0.0:
        raise ValueError(f"Cannot compute shock summary for matured bond {bond.code} on {settle}")
    p1 = all_in_price(bond, settle, ytm + dy, books_closed_days)
    md = modified_duration(bond, settle, ytm, books_closed_days)
    conv = convexity(bond, settle, ytm, books_closed_days)
    act_pct = p1 / p0 - 1.0
    dur_pct = -md * dy
    dc_pct = -md * dy + 0.5 * conv * (dy ** 2)
    mv0 = (p0 / 100.0) * nominal
    return PriceChangeSummary(
        bond=bond.code,
        settle=settle,
        ytm=ytm,
        dy=dy,
        nominal=nominal,
        actual_pct=act_pct,
        duration_only_pct=dur_pct,
        duration_convexity_pct=dc_pct,
        actual_rand=act_pct * mv0,
        duration_only_rand=dur_pct * mv0,
        duration_convexity_rand=dc_pct * mv0,
    )
