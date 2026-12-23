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
from datetime import date, timedelta

from .bonds import Bond

BOOKS_CLOSED_DAYS = 10
HALF_YEAR_DAYS = 365 / 2


def _on(year: int, month: int, day: int) -> date:
    """Date in a given month; month-end February (day >= 28) maps to 29 Feb in leap years."""
    last_day = calendar.monthrange(year, month)[1]
    if month == 2 and day >= 28:
        return date(year, 2, last_day)
    return date(year, month, min(day, last_day))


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


def is_ex_coupon(bond: Bond, settle: date, books_closed_days: int = BOOKS_CLOSED_DAYS) -> bool:
    """True if settlement falls in the books-closed window before the next payment."""
    upcoming = coupon_dates(bond, settle)
    if not upcoming:
        return False
    return (upcoming[0] - settle).days <= books_closed_days


def accrued_interest(bond: Bond, settle: date, books_closed_days: int = BOOKS_CLOSED_DAYS) -> float:
    """Accrued interest per R100 nominal, actual/365. Negative when trading ex-coupon."""
    if settle >= bond.maturity:
        return 0.0
    if is_ex_coupon(bond, settle, books_closed_days):
        next_date = coupon_dates(bond, settle)[0]
        return -100 * bond.coupon * (next_date - settle).days / 365
    last = previous_coupon_date(bond, settle)
    return 100 * bond.coupon * (settle - last).days / 365


def all_in_price(bond: Bond, settle: date, ytm: float, books_closed_days: int = BOOKS_CLOSED_DAYS) -> float:
    """All-in (dirty) price per R100 nominal using the JSE / BESA Bond Pricing Formula."""
    if not math.isfinite(ytm) or ytm <= -2.0:
        raise ValueError(f"ytm must be finite and > -2.0 (-200%), got {ytm!r}")
    if settle >= bond.maturity:
        return 0.0

    flows = schedule(bond, settle)
    if not flows:
        return 0.0

    ex = is_ex_coupon(bond, settle, books_closed_days)
    ncd = flows[0][0]
    lcd = previous_coupon_date(bond, settle)
    n_after = len(flows) - 1

    # Final coupon period: JSE money-market simple discounting (actual/365)
    if n_after == 0:
        final_cf = 100.0 if ex else flows[0][1]
        denom = 1.0 + ytm * (ncd - settle).days / 365.0
        if denom <= 0:
            raise ValueError(f"Yield {ytm!r} produces non-positive discount denominator in final period.")
        return final_cf / denom

    # Broken-period fraction f = (NCD - settle) / (NCD - LCD)
    period_days = (ncd - lcd).days
    f = (ncd - settle).days / period_days if period_days > 0 else 1.0
    bp = 1.0 / (1.0 + ytm / 2.0)

    # First flow at NCD (dropped if ex-coupon)
    pv_ncd = 0.0 if ex else flows[0][1]

    # Remaining flows after NCD
    for idx in range(1, len(flows)):
        d, amt = flows[idx]
        if d == bond.maturity and not _is_on_coupon_cycle(bond, d):
            prev_c = flows[idx - 1][0]
            next_reg = _next_regular_coupon_date(bond, prev_c)
            stub_frac = (d - prev_c).days / (next_reg - prev_c).days
            exp = (idx - 1) + stub_frac
        else:
            exp = float(idx)
        pv_ncd += amt * (bp ** exp)

    return pv_ncd * (bp ** f)


def clean_price(bond: Bond, settle: date, ytm: float, books_closed_days: int = BOOKS_CLOSED_DAYS) -> float:
    """Clean price = all-in price minus accrued interest."""
    return all_in_price(bond, settle, ytm, books_closed_days) - accrued_interest(bond, settle, books_closed_days)


def yield_from_price(
    bond: Bond,
    settle: date,
    price: float,
    clean: bool = True,
    books_closed_days: int = BOOKS_CLOSED_DAYS,
) -> float:
    """Solve for the yield that reproduces `price` (clean by default) using bisection to <1e-12."""
    if settle >= bond.maturity:
        raise ValueError("Bond has already matured on or before the settlement date.")
    if not math.isfinite(price) or price <= 0:
        raise ValueError(f"Price must be finite and positive, got {price!r}")

    def f(y: float) -> float:
        pricer = clean_price if clean else all_in_price
        return pricer(bond, settle, y, books_closed_days) - price

    lo, hi = -0.5, 1.0
    if f(lo) * f(hi) > 0:
        hi = 5.0
        if f(lo) * f(hi) > 0:
            raise ValueError("Price is outside the range this solver can match.")
    for _ in range(200):
        mid = (lo + hi) / 2
        if f(lo) * f(mid) <= 0:
            hi = mid
        else:
            lo = mid
        if abs(hi - lo) < 1e-13:
            break
    return (lo + hi) / 2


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
