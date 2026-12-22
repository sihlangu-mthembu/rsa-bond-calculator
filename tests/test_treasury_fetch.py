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
