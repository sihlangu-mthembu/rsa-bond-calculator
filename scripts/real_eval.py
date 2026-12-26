"""Reproducible real-data evaluation on official SA National Treasury bond auctions (2010-2026).

Follows real/PLAN.md:
- building split: 2010-2022 usable SA Treasury auction clearing yields
- held split:     2023-2026 usable SA Treasury auction clearing yields

Usage:
    python scripts/real_eval.py building
    python scripts/real_eval.py held
"""

from __future__ import annotations

import pathlib
import sys
import time
from datetime import date

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from rsabond import (  # noqa: E402
    BONDS,
    IL_BONDS,
    accrued_interest,
    all_in_price,
    analytical_modified_duration,
    bpv,
    build_pricing_review,
    clean_price,
    convexity,
    ilb_price,
    ilb_yield_from_price,
    load_auctions,
    modified_duration,
    sa_settlement_date,
    yield_from_price,
)
from rsabond.review import _independent_jse_price  # noqa: E402


def _split_rows(split: str):
    ds = load_auctions(fields=["clearing_yield"])
    nom_rows: list[tuple[str, date, float]] = []
    ilb_rows: list[tuple[str, date, float]] = []
    for r in ds.rows:
        code = (r.get("bond") or "").strip().upper()
        raw_d = (r.get("auction_date") or "").strip()
        raw_y = (r.get("clearing_yield") or "").strip()
        if not raw_d or not raw_y:
            continue
        dt = date.fromisoformat(raw_d)
        in_split = (dt.year <= 2022) if split == "building" else (dt.year >= 2023)
        if not in_split:
            continue
        ytm = float(raw_y) / 100.0
        settle = sa_settlement_date(dt, 3)
        if code in BONDS and settle < BONDS[code].maturity:
            nom_rows.append((code, settle, ytm))
        elif code in IL_BONDS and settle < IL_BONDS[code].maturity:
            ilb_rows.append((code, settle, ytm))
    return ds, nom_rows, ilb_rows


def main() -> None:
    split = sys.argv[1]
    assert split in ("building", "held")
    ds, nom_rows, ilb_rows = _split_rows(split)
    print(
        f"Split={split}: {len(nom_rows)} SAGB rows ({len({c for c, _, _ in nom_rows})} bonds), "
        f"{len(ilb_rows)} ILB rows ({len({c for c, _, _ in ilb_rows})} ILBs); "
        f"excluded_suspect={ds.excluded_suspect_count}/{ds.total_rows}",
        flush=True,
    )

    # MARK 1: Exact JSE pricing, yield round-trip & independent analytical duration check
    max_indep_err = 0.0
    max_rt_err = 0.0
    max_dur_err = 0.0
    for code, settle, ytm in nom_rows:
        b = BONDS[code]
        aip = all_in_price(b, settle, ytm)
        cln = clean_price(b, settle, ytm)
        indep = _independent_jse_price(b, settle, ytm)
        max_indep_err = max(max_indep_err, abs(aip - indep))
        y_back = yield_from_price(b, settle, cln, clean=True)
        max_rt_err = max(max_rt_err, abs(y_back - ytm))
        md_bump = modified_duration(b, settle, ytm)
        md_ana = analytical_modified_duration(b, settle, ytm)
        max_dur_err = max(max_dur_err, abs(md_bump - md_ana))

    max_ilb_rt_err = 0.0
    for code, settle, r_ytm in ilb_rows:
        ib = IL_BONDS[code]
        px = ilb_price(ib, settle, r_ytm, ref_cpi=103.5)
        y_back = ilb_yield_from_price(ib, settle, px.clean_price, ref_cpi=103.5)
        max_ilb_rt_err = max(max_ilb_rt_err, abs(y_back - r_ytm))

    print(
        f"MARK 1 (JSE accuracy & analytical cross-check): max_indep_err={max_indep_err:.2e}, "
        f"max_sagb_rt_err={max_rt_err:.2e}, max_ilb_rt_err={max_ilb_rt_err:.2e}, max_dur_err={max_dur_err:.2e}",
        flush=True,
    )

    # MARK 2: Strict load_auctions(fields=...) rejection & 0 suspect-yield leaks
    bad_fields = (["yield"], ["clearing_yeild"], ["date"])
    rejected = 0
    for bf in bad_fields:
        try:
            load_auctions(fields=bf)
        except ValueError:
            rejected += 1
    leaks = sum(
        1
        for r in ds.rows
        if r.get("quality") == "suspect"
        and "clearing_yield" in {s.strip() for s in r.get("suspect_fields", "").split(",")}
    )
    print(
        f"MARK 2 (strict field validation): bad_rejected={rejected}/{len(bad_fields)}, "
        f"suspect_yield_leaks={leaks}",
        flush=True,
    )

    # MARK 3: Batch pricing + risk + yield-solve timing
    t0 = time.perf_counter()
    for code, settle, ytm in nom_rows:
        b = BONDS[code]
        _ = all_in_price(b, settle, ytm)
        cln = clean_price(b, settle, ytm)
        _ = accrued_interest(b, settle)
        _ = modified_duration(b, settle, ytm)
        _ = convexity(b, settle, ytm)
        _ = bpv(b, settle, ytm)
        _ = yield_from_price(b, settle, cln, clean=True)
    ms_batch = (time.perf_counter() - t0) * 1000.0
    print(f"MARK 3 (batch speed, {len(nom_rows)} SAGB rows x 7 calcs): {ms_batch:.2f}ms", flush=True)

    # MARK 4: Review-page hardening & earned Proven
    pg_empty = build_pricing_review([], date(2026, 11, 9))
    pg_mat = build_pricing_review([("R2030", 0.09, 1_000_000.0)], date(2030, 1, 31))
    # Latest 5 distinct SAGBs from this split on latest auction settle date
    latest_by_bond: dict[str, tuple[date, float]] = {}
    for code, settle, ytm in nom_rows:
        latest_by_bond[code] = (settle, ytm)
    sample_settle = min(v[0] for v in latest_by_bond.values())
    sample_pos = [(c, y, 10_000_000.0) for c, (_, y) in sorted(latest_by_bond.items())[:5]]
    pg_live = build_pricing_review(sample_pos, sample_settle)
    dur_lbl = next(t.label for t in pg_live.trust if "Modified duration" in t.section)
    px_lbl = next(t.label for t in pg_live.trust if "JSE fixed-rate" in t.section)
    print(
        f"MARK 4 (review hardening): empty={pg_empty.verdict}, matured={pg_mat.verdict}, "
        f"live={pg_live.verdict}, canaries={sum(c.caught for c in pg_live.canaries)}/{len(pg_live.canaries)}, "
        f"price_trust={px_lbl}, dur_trust={dur_lbl}",
        flush=True,
    )


if __name__ == "__main__":
    main()
