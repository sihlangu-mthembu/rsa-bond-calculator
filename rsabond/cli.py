"""Command-line interface.

Examples:
    rsabond list
    rsabond schedule R2032 --settle 2026-11-09
    rsabond price R2032 --settle 2026-11-09 --ytm 8.95 --nominal 1000000
    rsabond yield R2032 --settle 2026-11-09 --price 97.50
    rsabond ilb I2050 --settle 2026-11-09 --ytm 4.50 --ref-cpi 106.25
    rsabond review R2032:8.90 R2035:9.75 --settle 2026-11-09 --out-dir review_out
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from .bonds import BONDS, get_bond
from .calc import (
    accrued_interest,
    all_in_price,
    bpv,
    clean_price,
    is_ex_coupon,
    modified_duration,
    rand_move_1pct,
    schedule,
    yield_from_price,
)
from .ilb import IL_BONDS, get_ilb, ilb_price
from .review import build_pricing_review
from .reviewpage import write_review


def _date(s: str) -> date:
    return date.fromisoformat(s)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rsabond", description="RSA government bond calculator")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="list available fixed-rate and inflation-linked bonds")

    for name, help_text in [
        ("schedule", "remaining cash flows"),
        ("price", "price, duration, and 1%% yield rand move from yield"),
        ("yield", "yield from clean price"),
    ]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("bond", help="bond code, e.g. R2032")
        p.add_argument("--settle", type=_date, default=date.today(), help="settlement date YYYY-MM-DD")
        if name == "price":
            p.add_argument("--ytm", type=float, required=True, help="yield in percent, e.g. 8.95")
            p.add_argument("--nominal", type=float, default=1_000_000.0, help="nominal in Rand (default R1,000,000)")
        if name == "yield":
            p.add_argument("--price", type=float, required=True, help="clean price per R100")

    p_ilb = sub.add_parser("ilb", help="price an inflation-linked bond from real yield and Reference CPI")
    p_ilb.add_argument("bond", help="ILB code, e.g. I2050")
    p_ilb.add_argument("--settle", type=_date, default=date.today(), help="settlement date YYYY-MM-DD")
    p_ilb.add_argument("--ytm", type=float, required=True, help="real yield in percent, e.g. 4.50")
    p_ilb.add_argument("--ref-cpi", type=float, required=True, help="Reference CPI on settlement date (Dec 2024=100)")

    p_rev = sub.add_parser("review", help="write analyst review.md and review.json for a bond list")
    p_rev.add_argument("items", nargs="+", help="BOND:YTM_PCT pairs, e.g. R2032:8.90 R2035:9.75")
    p_rev.add_argument("--settle", type=_date, default=date.today(), help="settlement date YYYY-MM-DD")
    p_rev.add_argument("--nominal", type=float, default=1_000_000.0, help="nominal per bond in Rand")
    p_rev.add_argument("--out-dir", type=Path, required=True, help="output folder for review.md and review.json")
    p_rev.add_argument("--decisions", type=Path, default=None, help="optional decisions.csv")

    args = parser.parse_args(argv)

    if args.command == "list":
        print("Fixed-rate bonds:")
        print(f"{'Bond':<7}{'Coupon':>8}  {'Maturity':<12}Coupon dates")
        for b in sorted(BONDS.values(), key=lambda b: b.maturity):
            days = " & ".join(f"{d:02d}/{m:02d}" for m, d in b.coupon_days)
            print(f"{b.code:<7}{b.coupon:>8.3%}  {b.maturity.isoformat():<12}{days}")
        print("\nInflation-linked bonds (Base CPI rebased Dec 2024 = 100):")
        print(f"{'Bond':<7}{'RealCpn':>8}  {'Maturity':<12}{'Base CPI':>14}")
        for b in sorted(IL_BONDS.values(), key=lambda b: b.maturity):
            print(f"{b.code:<7}{b.real_coupon:>8.3%}  {b.maturity.isoformat():<12}{b.base_cpi:>14.6f}")
        return 0

    if args.command == "ilb":
        ib = get_ilb(args.bond)
        res = ilb_price(ib, args.settle, args.ytm / 100.0, args.ref_cpi)
        print(f"{ib.code} settling {args.settle} at real yield {args.ytm:.3f}% (Ref CPI {res.ref_cpi:.4f})")
        print(f"  Index ratio:        {res.index_ratio:.6f} (Base CPI {res.base_cpi:.6f})")
        print(f"  Index source:       {res.index_source}")
        print(f"  Ex-coupon:          {'yes' if res.ex_coupon else 'no'}")
        print(f"  Accrued interest:   {res.accrued_interest:.5f}")
        print(f"  Clean price:        {res.clean_price:.5f}")
        print(f"  All-in price:       {res.all_in_price:.5f}")
        print(f"  Real mod duration:  {res.real_modified_duration:.4f}")
        return 0

    if args.command == "review":
        parsed = []
        for spec in args.items:
            code, y_str = spec.split(":", 1)
            parsed.append((code.strip(), float(y_str) / 100.0, args.nominal))
        page = build_pricing_review(parsed, args.settle, decisions_path=args.decisions)
        write_review(page, args.out_dir)
        print(f"Verdict: {page.verdict} — {page.verdict_reason}")
        return 0 if page.verdict != "DO NOT USE" else 2

    bond = get_bond(args.bond)
    if args.command == "schedule":
        print(f"{bond.code} cash flows per R100 nominal after {args.settle}:")
        for d, amount in schedule(bond, args.settle):
            print(f"  {d.isoformat()}  {amount:>10.4f}")
    elif args.command == "price":
        y = args.ytm / 100
        ai = accrued_interest(bond, args.settle)
        md = modified_duration(bond, args.settle, y)
        dv01_nom = bpv(bond, args.settle, y) * (args.nominal / 100.0)
        move_1pct = rand_move_1pct(bond, args.settle, y, nominal=args.nominal)
        print(f"{bond.code} settling {args.settle} at {args.ytm:.3f}% (nominal R{args.nominal:,.0f})")
        print(f"  Ex-coupon:          {'yes' if is_ex_coupon(bond, args.settle) else 'no'}")
        print(f"  Accrued interest:   {ai:.5f}")
        print(f"  Clean price:        {clean_price(bond, args.settle, y):.5f}")
        print(f"  All-in price:       {all_in_price(bond, args.settle, y):.5f}")
        print(f"  Modified duration:  {md:.4f} years")
        print(f"  DV01 (1bp move):    R{dv01_nom:,.2f}")
        print(f"  +1% yield move:     R{move_1pct:,.2f}")
    elif args.command == "yield":
        y = yield_from_price(bond, args.settle, args.price)
        print(f"{bond.code} settling {args.settle} at clean price {args.price:.4f}: yield {y:.4%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
