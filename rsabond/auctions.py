"""Safe loader for National Treasury auctions.csv that excludes suspect rows by default."""

from __future__ import annotations

import csv
import warnings
from dataclasses import dataclass
from pathlib import Path

DEFAULT_AUCTIONS_CSV = Path(__file__).resolve().parent.parent / "data" / "treasury" / "auctions.csv"


@dataclass(frozen=True)
class AuctionDataset:
    rows: list[dict[str, str]]
    total_rows: int
    excluded_suspect_count: int
    notice: str


def load_auctions(
    csv_path: str | Path | None = None,
    *,
    include_suspect: bool = False,
    bond: str | None = None,
) -> AuctionDataset:
    """Load Treasury auction rows from ``auctions.csv``.

    Leaves out ``quality == 'suspect'`` rows by default and states how many were left out
    both in ``AuctionDataset.notice`` and via a UserWarning (when > 0 are left out).
    """
    path = Path(csv_path) if csv_path is not None else DEFAULT_AUCTIONS_CSV
    with path.open("r", encoding="utf-8", newline="") as f:
        all_rows = list(csv.DictReader(f))

    if bond:
        code = bond.strip().upper()
        all_rows = [r for r in all_rows if r.get("bond", "").strip().upper() == code]

    if include_suspect:
        notice = f"Loaded all {len(all_rows)} auction row(s) (including suspect rows)."
        return AuctionDataset(
            rows=all_rows,
            total_rows=len(all_rows),
            excluded_suspect_count=0,
            notice=notice,
        )

    ok_rows = [r for r in all_rows if r.get("quality", "ok").strip().lower() != "suspect"]
    excluded = len(all_rows) - len(ok_rows)
    notice = (
        f"Left out {excluded} suspect auction row(s) out of {len(all_rows)} "
        f"(pass include_suspect=True to include them)."
    )
    if excluded > 0:
        warnings.warn(notice, UserWarning, stacklevel=2)
    return AuctionDataset(
        rows=ok_rows,
        total_rows=len(all_rows),
        excluded_suspect_count=excluded,
        notice=notice,
    )
