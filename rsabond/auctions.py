"""Safe loader for National Treasury auctions.csv that excludes suspect rows by default."""

from __future__ import annotations

import csv
import warnings
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

DEFAULT_AUCTIONS_CSV = Path(__file__).resolve().parent.parent / "data" / "treasury" / "auctions.csv"
ALWAYS_REQUIRED_FIELDS = frozenset({"auction_date", "bond"})
VALID_AUCTION_FIELDS = frozenset({
    "auction_date",
    "bond",
    "bond_type",
    "coupon",
    "maturity",
    "amount_offered",
    "amount_bid",
    "amount_allotted",
    "clearing_yield",
    "best_bid",
    "worst_bid",
    "bid_to_cover",
    "source_file",
    "sheet",
    "quality",
    "quality_reason",
    "suspect_fields",
})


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
    fields: Iterable[str] | None = None,
) -> AuctionDataset:
    """Load Treasury auction rows from ``auctions.csv``.

    - With ``include_suspect=True``, returns all rows.
    - With ``fields=None`` (default), leaves out every row where ``quality == 'suspect'``.
    - With ``fields=[...]``, validates every field name against the CSV schema (failing loudly on
      unknown or misspelled names like ``"yield"`` instead of ``"clearing_yield"``) and leaves out
      a row only if any requested field (or ``auction_date`` / ``bond``, which always count as
      asked for) appears in ``suspect_fields`` (or if a suspect row has no ``suspect_fields``
      metadata).
    """
    path = Path(csv_path) if csv_path is not None else DEFAULT_AUCTIONS_CSV
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        header_fields = frozenset(reader.fieldnames or ()) | VALID_AUCTION_FIELDS
        all_rows = list(reader)

    if fields is not None:
        cleaned = [str(f).strip() for f in fields if str(f).strip()]
        unknown = sorted(set(cleaned) - header_fields)
        if unknown:
            raise ValueError(
                f"Unknown auction field(s): {', '.join(unknown)}. "
                f"Valid fields include: {', '.join(sorted(VALID_AUCTION_FIELDS))}"
            )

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

    if fields is None:
        ok_rows = [r for r in all_rows if r.get("quality", "ok").strip().lower() != "suspect"]
        excluded = len(all_rows) - len(ok_rows)
        notice = (
            f"Left out {excluded} suspect auction row(s) out of {len(all_rows)} "
            f"(pass include_suspect=True to include them)."
        )
    else:
        req = ALWAYS_REQUIRED_FIELDS | {str(f).strip() for f in fields if str(f).strip()}
        ok_rows = []
        for r in all_rows:
            if r.get("quality", "ok").strip().lower() != "suspect":
                ok_rows.append(r)
                continue
            sf = {s.strip() for s in r.get("suspect_fields", "").split(",") if s.strip()}
            # Fail safe: if a suspect row has no suspect_fields recorded, leave it out
            if sf and not (sf & req):
                ok_rows.append(r)
        excluded = len(all_rows) - len(ok_rows)
        req_str = ", ".join(sorted(req))
        notice = (
            f"Left out {excluded} auction row(s) with suspect {req_str} out of {len(all_rows)} "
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
