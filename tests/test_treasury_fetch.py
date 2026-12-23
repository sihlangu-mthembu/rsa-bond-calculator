"""Offline tests for scripts/fetch_treasury.py using committed data and synthetic failure cases."""

from __future__ import annotations

import datetime as dt
import importlib.util
import shutil
import sys
from pathlib import Path

import openpyxl
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "fetch_treasury.py"
DATA_DIR = REPO_ROOT / "data" / "treasury"


def _load_module():
    spec = importlib.util.spec_from_file_location("fetch_treasury", SCRIPT_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["fetch_treasury"] = mod
    spec.loader.exec_module(mod)
    return mod


ft = _load_module()


def _make_sample_xlsx(
    path: Path,
    *,
    date_label: str = "Auction date",
    bond_label: str = "Bonds auctioned",
    yield_label: str = "Clearing yield",
    auction_date: dt.date = dt.date(2025, 4, 8),
    bond: str = "R2037",
    coupon_mat: str = "(8.5%;2037)",
    offered: float | None = 1_000_000_000,
    allotted: float = 1_000_000_000,
    bids: float = 3_200_000_000,
    clearing_yield: float = 10.45,
) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "April"
    ws.cell(1, 1, "Fixed-rate government bond auction results, April 2025")
    ws.cell(2, 1, date_label)
    ws.cell(2, 2, auction_date)
    ws.cell(4, 1, bond_label)
    ws.cell(4, 2, bond)
    ws.cell(5, 1, "Bond coupon; redemption")
    ws.cell(5, 2, coupon_mat)
    if offered is not None:
        ws.cell(7, 1, "Amount on offer (R)")
        ws.cell(7, 2, offered)
    ws.cell(8, 1, "Total amount allocated (R)")
    ws.cell(8, 2, allotted)
    ws.cell(10, 1, "Total amount of bids received")
    ws.cell(10, 2, bids)
    ws.cell(12, 1, yield_label)
    ws.cell(12, 2, clearing_yield)
    wb.save(path)
    return path


def test_committed_treasury_data_and_source_md():
    """Committed raw files, auctions.csv, and SOURCE.md must exist, parse cleanly, and match."""
    raw_dir = DATA_DIR / "raw"
    csv_path = DATA_DIR / "auctions.csv"
    source_md = DATA_DIR / "SOURCE.md"

    assert raw_dir.exists(), "data/treasury/raw/ must be committed"
    assert csv_path.exists(), "data/treasury/auctions.csv must be committed"
    assert source_md.exists(), "data/treasury/SOURCE.md must be committed"

    raw_files = sorted(p for p in raw_dir.iterdir() if p.suffix.lower() in (".xls", ".xlsx"))
    assert len(raw_files) >= 30, f"Expected >= 30 yearly files, found {len(raw_files)}"

    rows = ft.load_existing_auctions(csv_path)
    assert len(rows) >= 1000, f"Expected >= 1,000 historical auctions, found {len(rows)}"

    years = sorted({r["auction_date"][:4] for r in rows})
    assert int(years[0]) <= 2011
    assert int(years[-1]) >= 2026

    # Offline rebuild from committed raw files must pass validation with zero diffs
    all_reparsed = []
    for f in raw_files:
        all_reparsed.extend(ft.parse_workbook(f))
    validated = ft.validate_auctions(all_reparsed, rows, today=dt.date(2026, 12, 31))
    assert len(validated) == len(rows)

    src_text = source_md.read_text(encoding="utf-8")
    assert "Source: National Treasury, Republic of South Africa" in src_text
    assert "No reuse terms were shown on the page when downloaded" in src_text
    for f in raw_files:
        assert ft.sha256_file(f) in src_text


def test_rejects_html_webpage_saved_as_xlsx(tmp_path: Path):
    """A SharePoint 404 or login HTML page saved with .xlsx extension must fail loudly."""
    bad = tmp_path / "Fixed-rate bond auctions - 2026-27.xlsx"
    bad.write_bytes(b"<!DOCTYPE html><html><head><title>404 Not Found</title></head><body>Oops</body></html>")
    with pytest.raises(ft.TreasuryValidationError, match="HTML web page"):
        ft.parse_workbook(bad)


def test_rejects_empty_file(tmp_path: Path):
    empty = tmp_path / "Fixed-rate bond auctions - 2026-27.xlsx"
    empty.write_bytes(b"")
    with pytest.raises(ft.TreasuryValidationError, match="empty"):
        ft.parse_workbook(empty)


def test_rejects_renamed_column(tmp_path: Path):
    """If Treasury renames 'Clearing yield' to an unrecognised label, parsing must reject the file."""
    renamed = _make_sample_xlsx(tmp_path / "renamed.xlsx", yield_label="Secret new metric")
    with pytest.raises(ft.TreasuryValidationError, match="header rows changed"):
        ft.parse_workbook(renamed)


def test_rejects_missing_year_and_fewer_auctions(tmp_path: Path):
    """Dropping a historical year or having fewer rows than last time rejects and preserves last good copy."""
    data_dir = tmp_path / "treasury"
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True)
    _make_sample_xlsx(
        raw_dir / "y2024.xlsx", auction_date=dt.date(2024, 4, 9), bond="R2035", coupon_mat="(8.875%;2035)"
    )
    _make_sample_xlsx(raw_dir / "y2025.xlsx", auction_date=dt.date(2025, 4, 8), bond="R2037", coupon_mat="(8.5%;2037)")

    res = ft.run_sync(data_dir, offline_rebuild=True, today=dt.date(2026, 12, 22))
    assert res["auctions"] == 2
    good_csv = (data_dir / "auctions.csv").read_text(encoding="utf-8")

    # Remove 2024 file (missing year & fewer auctions) -> must fail AND keep auctions.csv untouched
    (raw_dir / "y2024.xlsx").unlink()
    with pytest.raises(ft.TreasuryValidationError, match="Fewer auctions"):
        ft.run_sync(data_dir, offline_rebuild=True, today=dt.date(2026, 12, 22))
    assert (data_dir / "auctions.csv").read_text(encoding="utf-8") == good_csv

    # Replace 2024 with a second 2025 auction so total count stays 2, but year 2024 is missing!
    _make_sample_xlsx(
        raw_dir / "y2025b.xlsx", auction_date=dt.date(2025, 5, 13), bond="R2039", coupon_mat="(9.875%;2039)"
    )
    with pytest.raises(ft.TreasuryValidationError, match="Missing historical year"):
        ft.run_sync(data_dir, offline_rebuild=True, today=dt.date(2026, 12, 22))
    assert (data_dir / "auctions.csv").read_text(encoding="utf-8") == good_csv


def test_rejects_changed_old_figure_and_lists_old_vs_new(tmp_path: Path):
    """If an old auction's clearing yield changes, reject, list old vs new, and preserve last good copy."""
    data_dir = tmp_path / "treasury"
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True)
    _make_sample_xlsx(raw_dir / "y2025.xlsx", auction_date=dt.date(2025, 4, 8), bond="R2037", clearing_yield=10.45)

    ft.run_sync(data_dir, offline_rebuild=True, today=dt.date(2026, 12, 22))
    good_csv = (data_dir / "auctions.csv").read_text(encoding="utf-8")

    # Mutate the old auction's clearing yield from 10.45 to 10.95
    _make_sample_xlsx(raw_dir / "y2025.xlsx", auction_date=dt.date(2025, 4, 8), bond="R2037", clearing_yield=10.95)
    with pytest.raises(ft.TreasuryValidationError) as exc_info:
        ft.run_sync(data_dir, offline_rebuild=True, today=dt.date(2026, 12, 22))
    msg = str(exc_info.value)
    assert "10.45" in msg and "10.95" in msg and "clearing_yield" in msg
    assert (data_dir / "auctions.csv").read_text(encoding="utf-8") == good_csv


def test_rejects_invalid_yield_future_date_and_maturity_before_auction(tmp_path: Path):
    # Yield > 25%
    f1 = _make_sample_xlsx(tmp_path / "bad_yield.xlsx", clearing_yield=32.5)
    with pytest.raises(ft.TreasuryValidationError, match="outside 0% to 25%"):
        ft.validate_auctions(ft.parse_workbook(f1), today=dt.date(2026, 12, 22))

    # Negative yield
    f2 = _make_sample_xlsx(tmp_path / "neg_yield.xlsx", clearing_yield=-1.5)
    with pytest.raises(ft.TreasuryValidationError, match="outside 0% to 25%"):
        ft.validate_auctions(ft.parse_workbook(f2), today=dt.date(2026, 12, 22))

    # Future auction date
    f3 = _make_sample_xlsx(tmp_path / "future.xlsx", auction_date=dt.date(2027, 6, 1))
    with pytest.raises(ft.TreasuryValidationError, match="in the future"):
        ft.validate_auctions(ft.parse_workbook(f3), today=dt.date(2026, 12, 22))

    # Maturity before auction
    f4 = _make_sample_xlsx(tmp_path / "matured.xlsx", auction_date=dt.date(2025, 4, 8), coupon_mat="(8.5%;2020)")
    with pytest.raises(ft.TreasuryValidationError, match="before auction"):
        ft.validate_auctions(ft.parse_workbook(f4), today=dt.date(2026, 12, 22))


def test_offline_rebuild_leaves_last_good_copy_on_bad_staging(tmp_path: Path):
    """Sanity check that a corrupt file in raw/ fails without corrupting an existing auctions.csv."""
    data_dir = tmp_path / "treasury"
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True)
    _make_sample_xlsx(raw_dir / "y2025.xlsx", auction_date=dt.date(2025, 4, 8), bond="R2037")
    ft.run_sync(data_dir, offline_rebuild=True, today=dt.date(2026, 12, 22))
    snap = (data_dir / "auctions.csv").read_text(encoding="utf-8")

    # Add a fake webpage saved as .xlsx
    (raw_dir / "y2026.xlsx").write_text("<html><body>Service unavailable</body></html>", encoding="utf-8")
    with pytest.raises(ft.TreasuryValidationError):
        ft.run_sync(data_dir, offline_rebuild=True, today=dt.date(2026, 12, 22))
    assert (data_dir / "auctions.csv").read_text(encoding="utf-8") == snap
    shutil.rmtree(tmp_path, ignore_errors=True)


# ---------------------------------------------------------------------------
# Round 2 corrections (Items 12, 13, 14)
# ---------------------------------------------------------------------------

def test_r2_12_quality_checks_mark_suspect_rows_write_suspect_csv_and_convert_march_2019_millions():
    """Item 12: auctions.csv has quality + quality_reason, suspect_rows.csv exists with source_cell &
    suggested_value, original bad values are preserved (not silently edited), March 2019 ILB millions
    are converted & recorded, and specific reviewer examples are caught."""
    import csv

    rows = ft.load_existing_auctions(DATA_DIR / "auctions.csv")
    assert "quality" in rows[0] and "quality_reason" in rows[0]

    suspect_csv = DATA_DIR / "suspect_rows.csv"
    assert suspect_csv.exists()
    with suspect_csv.open("r", encoding="utf-8") as f:
        sus_rows = list(csv.DictReader(f))
    assert len(sus_rows) > 100
    assert all(r["source_cell"] and r["reason"] for r in sus_rows)

    # Example 1: R2053 on 2025-04-22 (1.85 outside 11.76..12.00) kept untouched & marked suspect
    r2053 = [r for r in rows if r["auction_date"] == "2025-04-22" and r["bond"] == "R2053"]
    assert len(r2053) == 1
    assert r2053[0]["clearing_yield"] == "1.85"
    assert r2053[0]["quality"] == "suspect"
    assert "yield_outside_bids" in r2053[0]["quality_reason"]

    # Example 2: R2037 on 2020-03-24 (best_bid 113.89) marked suspect
    r2037 = [r for r in rows if r["auction_date"] == "2020-03-24" and r["bond"] == "R2037"]
    assert len(r2037) == 1 and r2037[0]["quality"] == "suspect"
    assert "bad_bid_range" in r2037[0]["quality_reason"]

    # Example 3: R211 on 2012-04-13 (6.30 vs neighbours ~0.6-0.7) marked suspect
    r211 = [r for r in rows if r["auction_date"] == "2012-04-13" and r["bond"] == "R211"]
    assert len(r211) == 1 and r211[0]["quality"] == "suspect"
    assert "yield_jump" in r211[0]["quality_reason"]

    # Example 4: March 2019 ILB amounts converted to ZAR (170 -> 170000000) and recorded in SOURCE.md
    mar19 = [r for r in rows if r["auction_date"] == "2019-03-01" and r["bond"] == "I2029"]
    assert len(mar19) == 1 and mar19[0]["amount_allotted"] == "170000000"
    src_md = (DATA_DIR / "SOURCE.md").read_text(encoding="utf-8")
    assert "Recorded unit conversions" in src_md

    # Example 5: R186 coupon 1050 and R2035 maturity mismatches flagged suspect
    r186_bad = [r for r in rows if r["bond"] == "R186" and r["coupon"] == "1050"]
    assert len(r186_bad) >= 1 and all("coupon_mismatch" in r["quality_reason"] for r in r186_bad)
    r2035_bad = [r for r in rows if r["bond"] == "R2035" and "maturity_mismatch" in r["quality_reason"]]
    assert len(r2035_bad) >= 1


def test_r2_13_keeps_same_file_duplicate_auctions_and_lists_2010_13_archive_disagreements():
    """Item 13: Duplicate (date, bond) rows within one file (e.g. I2025 on 2019-04-12 at 2.07 & 3.07)
    are ALL kept with source_col in the key and marked suspect; 2010-13 disagreements are listed."""
    import csv

    rows = ft.load_existing_auctions(DATA_DIR / "auctions.csv")
    # I2025 on 2019-04-12 must appear TWICE (2.07 and 3.07), both marked suspect!
    i2025_dup = [r for r in rows if r["auction_date"] == "2019-04-12" and r["bond"] == "I2025"]
    assert len(i2025_dup) == 2
    assert {r["clearing_yield"] for r in i2025_dup} == {"2.07", "3.07"}
    assert all(r["quality"] == "suspect" and "duplicate_in_file" in r["quality_reason"] for r in i2025_dup)
    assert len({r["source_col"] for r in i2025_dup}) == 2

    # Disagreements between 2010-13 and single-year files must be listed (including R2048 2012-08-21: 8.4 vs 9.5)
    dis_csv = DATA_DIR / "archive_disagreements.csv"
    assert dis_csv.exists()
    with dis_csv.open("r", encoding="utf-8") as f:
        dis_rows = list(csv.DictReader(f))
    assert len(dis_rows) >= 15
    assert any(
        d["auction_date"] == "2012-08-21" and d["bond"] == "R2048" and d["field"] == "clearing_yield"
        for d in dis_rows
    )


def test_r2_14_revisions_preserve_old_save_new_freshness_in_source_md_and_loader_excludes_suspect(tmp_path: Path):
    """Item 14: keep_old_on_revision still saves new auctions while keeping old figures and reporting
    revisions; SOURCE.md records Latest auction; treasury-data.yml has accept_revisions & stale check;
    rsabond.load_auctions leaves out suspect rows by default and reports how many were left out."""
    from rsabond import load_auctions

    # 1. Partial save on revision (save new auction, keep old value, report revision)
    data_dir = tmp_path / "treasury"
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True)
    _make_sample_xlsx(
        raw_dir / "Fixed-rate bond auctions - 2024-25.xlsx",
        auction_date=dt.date(2024, 4, 9), bond="R2035", coupon_mat="(8.875%;2035)", clearing_yield=10.50,
    )
    ft.run_sync(data_dir, offline_rebuild=True, today=dt.date(2026, 12, 23))

    # Treasury revises 2024-04-09 yield to 10.75 AND adds a brand-new 2025-04-08 auction
    _make_sample_xlsx(
        raw_dir / "Fixed-rate bond auctions - 2024-25.xlsx",
        auction_date=dt.date(2024, 4, 9), bond="R2035", coupon_mat="(8.875%;2035)", clearing_yield=10.75,
    )
    _make_sample_xlsx(
        raw_dir / "Fixed-rate bond auctions - 2025-26.xlsx",
        auction_date=dt.date(2025, 4, 8), bond="R2037", coupon_mat="(8.5%;2037)", clearing_yield=10.20,
    )
    summary = ft.run_sync(
        data_dir, offline_rebuild=True, keep_old_on_revision=True, today=dt.date(2026, 12, 23)
    )
    assert summary["auctions"] == 2  # New auction WAS saved!
    assert len(summary["revisions"]) == 1  # Revision reported!
    saved = ft.load_existing_auctions(data_dir / "auctions.csv")
    r_old = next(r for r in saved if r["auction_date"] == "2024-04-09")
    assert r_old["clearing_yield"] == "10.5"  # Old figure preserved!

    # 2. SOURCE.md has 'Latest auction:' & workflow has accept_revisions tick box + stale issue
    src_md = (DATA_DIR / "SOURCE.md").read_text(encoding="utf-8")
    assert "Latest auction:" in src_md
    wf_yml = (REPO_ROOT / ".github" / "workflows" / "treasury-data.yml").read_text(encoding="utf-8")
    assert "accept_revisions:" in wf_yml and "Treasury auction data is stale" in wf_yml

    # 3. rsabond.load_auctions excludes suspect rows by default and states how many were left out
    with pytest.warns(UserWarning, match="Left out"):
        ds_clean = load_auctions(DATA_DIR / "auctions.csv")
    ds_all = load_auctions(DATA_DIR / "auctions.csv", include_suspect=True)
    assert ds_clean.excluded_suspect_count > 100
    assert len(ds_clean.rows) + ds_clean.excluded_suspect_count == len(ds_all.rows)
    assert all(r["quality"] == "ok" for r in ds_clean.rows)
    assert str(ds_clean.excluded_suspect_count) in ds_clean.notice


# ---------------------------------------------------------------------------
# Stage 1 closing fixes (Part A2 & A3)
# ---------------------------------------------------------------------------

def test_a2_march_2020_crisis_confirmed_while_april_2020_swap_stays_suspect():
    """Part A2: 2020-03-24 crisis yields (R186 12.00, R2030 13.40, R2037 14.10) are not thrown
    out as yield_jump (marked large_move_confirmed; R186 is ok, R2037 stays suspect only for
    mistyped best_bid 113.89 and maturity 2048). 2020-04-28 (R186 down, R2023 up) stays suspect."""
    rows = ft.load_existing_auctions(DATA_DIR / "auctions.csv")

    mar24 = {r["bond"]: r for r in rows if r["auction_date"] == "2020-03-24"}
    assert set(mar24) == {"R186", "R2030", "R2037"}

    # R186: clean bids + peers moved same way -> quality='ok', large_move_confirmed
    assert mar24["R186"]["quality"] == "ok"
    assert "large_move_confirmed" in mar24["R186"]["quality_reason"]
    assert "yield_jump" not in mar24["R186"]["quality_reason"]

    # R2030: yield jump confirmed; suspect ONLY for maturity
    assert "large_move_confirmed" in mar24["R2030"]["quality_reason"]
    assert "yield_jump" not in mar24["R2030"]["quality_reason"]
    assert mar24["R2030"]["suspect_fields"] == "maturity"

    # R2037: yield jump confirmed; suspect ONLY for mistyped best_bid (113.89) and maturity
    assert mar24["R2037"]["quality"] == "suspect"
    assert "bad_bid_range" in mar24["R2037"]["quality_reason"]
    assert "maturity_mismatch" in mar24["R2037"]["quality_reason"]
    assert "yield_jump" not in mar24["R2037"]["quality_reason"]
    assert mar24["R2037"]["suspect_fields"] == "best_bid,maturity"

    # 2020-04-28: R186 fell while R2023 rose -> opposite directions -> BOTH stay suspect
    apr28 = {r["bond"]: r for r in rows if r["auction_date"] == "2020-04-28"}
    assert apr28["R186"]["quality"] == "suspect"
    assert "yield_jump" in apr28["R186"]["quality_reason"]
    assert "clearing_yield" in apr28["R186"]["suspect_fields"]
    assert apr28["R2023"]["quality"] == "suspect"
    assert "yield_jump" in apr28["R2023"]["quality_reason"]
    assert "clearing_yield" in apr28["R2023"]["suspect_fields"]


def test_a3_suspect_fields_loader_bond_name_swap_and_archive_neighbour_suggestion():
    """Part A3: suspect_fields allows load_auctions(fields=['clearing_yield']) to keep rows with
    clean yields/dates/bonds even when maturity or coupon is mistyped; swapped bond names (e.g.
    R2038 with 2.25% in 2012 -> I2038) mark bond suspect; archive disagreements pick the
    neighbour-fitting value as suggested_value (R211 2012-04-13 -> 0.63, not 0.68)."""
    import csv

    from rsabond import load_auctions

    rows = ft.load_existing_auctions(DATA_DIR / "auctions.csv")
    assert "suspect_fields" in rows[0]

    # 1. R2038 with 2.25% coupon in 2012 -> bond name itself is suspect (matches I2038)
    r2038_2012 = [r for r in rows if r["auction_date"] == "2012-06-29" and r["bond"] == "R2038"]
    assert len(r2038_2012) == 1
    assert "bond_name_suspect" in r2038_2012[0]["quality_reason"]
    assert "I2038" in r2038_2012[0]["quality_reason"]
    assert "bond" in r2038_2012[0]["suspect_fields"].split(",")

    # 2. Archive disagreement suggested_value fits neighbours (R211 2012-04-13 -> 0.63, not 0.68)
    with (DATA_DIR / "suspect_rows.csv").open("r", encoding="utf-8") as f:
        sus = list(csv.DictReader(f))
    r211_sus = [s for s in sus if s["auction_date"] == "2012-04-13" and s["bond"] == "R211"]
    assert len(r211_sus) >= 2
    assert all(s["suggested_value"] == "0.63" for s in r211_sus)

    # 3. load_auctions(fields=['clearing_yield']) recovers >100 usable rows, includes 2020-03-24
    #    R186/R2030/R2037, and STILL excludes suspect date/bond/clearing_yield rows (e.g. R2038 2012,
    #    2020-04-28 R186/R2023, 2025-04-22 R2053).
    with pytest.warns(UserWarning, match="Left out"):
        ds_def = load_auctions(DATA_DIR / "auctions.csv")
    with pytest.warns(UserWarning, match="Left out"):
        ds_yld = load_auctions(DATA_DIR / "auctions.csv", fields=["clearing_yield"])
    assert len(ds_yld.rows) >= len(ds_def.rows) + 100

    yld_keys = {(r["auction_date"], r["bond"]) for r in ds_yld.rows}
    assert ("2020-03-24", "R186") in yld_keys
    assert ("2020-03-24", "R2030") in yld_keys
    assert ("2020-03-24", "R2037") in yld_keys
    assert ("2012-06-29", "R2038") not in yld_keys  # bond is suspect
    assert ("2020-04-28", "R186") not in yld_keys   # clearing_yield is suspect
    assert ("2020-04-28", "R2023") not in yld_keys  # clearing_yield is suspect
    assert ("2025-04-22", "R2053") not in yld_keys  # clearing_yield is suspect


