"""Static data for RSA conventional (fixed-rate) government bonds.

Source: National Treasury, "Schedule of domestic government bonds as at 31 July 2025"
(investor.treasury.gov.za), cross-checked against JSE SENS interest payment notices and
rbond.co.za (JSE YieldX).

Note on R2030: National Treasury's printed 31 July 2025 bond schedule prints R2030 interest
payment dates as 28/02 and 31/08, which is an error in the printed schedule itself.
National Treasury's official JSE SENS interest payment notices (e.g. R2030 interest payments
due 31 January 2025, 31 July 2025, 31 January 2026, and 31 July 2026; ISIN ZAG000106998)
and the JSE listing confirm that R2030 pays on 31 January and 31 July (matching its
31 January 2030 maturity).

Note on February coupons (R213, R2035, R214): SA government bonds with February coupon dates
pay on the last calendar day of February (28 February in common years, 29 February in leap
years), as confirmed against JSE / rbond.co.za leap-year settlements (2012-02-24, 2024-02-23).

Bonds marked with an asterisk in the schedule (staggered or special redemptions, e.g. R186)
are deliberately left out, because a single maturity date does not describe them.
Always check static data against the current Treasury schedule or the JSE listing before use.
"""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Bond:
    code: str
    coupon: float                      # annual coupon rate, e.g. 0.08 for 8.00%
    maturity: date
    coupon_days: tuple                 # ((month, day), (month, day)) interest payment dates

    @property
    def coupon_per_period(self) -> float:
        """Coupon paid each half-year per R100 nominal."""
        return 100 * self.coupon / 2


BONDS = {
    b.code: b
    for b in [
        Bond("R213", 0.0700, date(2031, 2, 28), ((2, 28), (8, 31))),
        Bond("R2030", 0.0800, date(2030, 1, 31), ((1, 31), (7, 31))),
        Bond("R2032", 0.0825, date(2032, 3, 31), ((3, 31), (9, 30))),
        Bond("R2033", 0.1000, date(2033, 3, 31), ((3, 31), (9, 30))),
        Bond("R2035", 0.08875, date(2035, 2, 28), ((2, 28), (8, 31))),
        Bond("R209", 0.0625, date(2036, 3, 31), ((3, 31), (9, 30))),
        Bond("R2037", 0.0850, date(2037, 1, 31), ((1, 31), (7, 31))),
        Bond("R2038", 0.10875, date(2038, 3, 31), ((3, 31), (9, 30))),
        Bond("R2040", 0.0900, date(2040, 1, 31), ((1, 31), (7, 31))),
        Bond("R214", 0.0650, date(2041, 2, 28), ((2, 28), (8, 31))),
        Bond("R2053", 0.11625, date(2053, 3, 31), ((3, 31), (9, 30))),
    ]
}


def validate_bond_schedule(bond: Bond) -> bool:
    """Return True if the bond's maturity date falls on one of its semi-annual coupon dates."""
    import calendar

    for m, d in bond.coupon_days:
        eff_day = calendar.monthrange(bond.maturity.year, m)[1] if (m == 2 and d >= 28) else min(
            d, calendar.monthrange(bond.maturity.year, m)[1]
        )
        if bond.maturity == date(bond.maturity.year, m, eff_day):
            return True
    return False


def get_bond(code: str) -> Bond:
    try:
        return BONDS[code.upper()]
    except KeyError:
        raise KeyError(f"Unknown bond {code!r}. Available: {', '.join(sorted(BONDS))}") from None
