"""Fetch, validate, and quality-check South African National Treasury bond auction results.

Discovers yearly spreadsheets dynamically from:
- Fixed-rate bonds:
  https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/Fixed-rate%20bonds/
- Inflation-linked bonds (discovered from Historical Results):
  https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/

Downloads only new or changed files one at a time (2 s pause, 60 s timeout, 3 tries).
Validates every file and every auction row BEFORE overwriting any committed data.
Keeps original values and marks suspect rows (quality='suspect', quality_reason) plus
writes data/treasury/suspect_rows.csv and data/treasury/archive_disagreements.csv.
"""

from __future__ import annotations

import argparse
import calendar
import csv
import datetime as dt
import hashlib
import html
import json
import math
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openpyxl
import xlrd

HISTORICAL_RESULTS_URL = (
    "https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/Historical%20Results/"
)
FIXED_RATE_URL = (
    "https://investor.treasury.gov.za/Debt%20Operations%20and%20Data/"
    "Historical%20Results/Fixed-rate%20bonds/"
)
USER_AGENT = "rsa-bond-calculator/1.0 (https://github.com/sihlangu-mthembu/rsa-bond-calculator)"

AUCTION_COLUMNS = [
    "auction_date",
    "bond",
    "coupon",
    "maturity",
    "amount_offered",
    "amount_bid",
    "amount_allotted",
    "clearing_yield",
    "source_file",
    "sheet",
    "row",
    "source_col",
    "quality",
    "quality_reason",
    "suspect_fields",
]

SUSPECT_COLUMNS = [
    "auction_date",
    "bond",
    "source_file",
    "sheet",
    "row",
    "source_col",
    "source_cell",
    "reason",
    "suggested_value",
]

DISAGREEMENT_COLUMNS = [
    "auction_date",
    "bond",
    "field",
    "single_year_file",
    "single_year_value",
    "archive_2010_13_file",
    "archive_2010_13_value",
]

HTML_SIGNATURES = (b"<!doctype", b"<html", b"<head", b"<body", b"<title", b"<script")
XLSX_MAGIC = b"PK\x03\x04"
XLS_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

REQUEST_PAUSE_SECONDS = 2.0
REQUEST_TIMEOUT_SECONDS = 60
REQUEST_MAX_TRIES = 3
STALE_AFTER_DAYS = 45

_MONTH_NAMES = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}


class TreasuryFetchError(RuntimeError):
    """Raised when the remote site refuses or fails after retries."""


class TreasuryValidationError(RuntimeError):
    """Raised when downloaded files or parsed auction rows fail safety checks."""


@dataclass(frozen=True)
class DiscoveredFile:
    filename: str
    url: str
    category: str  # "fixed-rate" | "inflation-linked"
    page_url: str


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _col_letter(col_idx_0: int) -> str:
    """Convert 0-based column index to Excel column letters (0 -> 'A', 26 -> 'AA')."""
    n = col_idx_0 + 1
    out = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def _safe_urljoin(base: str, rel: str) -> str:
    decoded = html.unescape(rel.strip())
    quoted = urllib.parse.quote(urllib.parse.unquote(decoded), safe="/:?=&%.-_~+()")
    return urllib.parse.urljoin(base, quoted)


def _http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
    tries: int = REQUEST_MAX_TRIES,
    pause: float = REQUEST_PAUSE_SECONDS,
) -> tuple[int, dict[str, str], bytes]:
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    last_err: Exception | None = None
    for attempt in range(1, tries + 1):
        req = urllib.request.Request(url, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
                body = b"" if method == "HEAD" else resp.read()
                return resp.status, hdrs, body
        except urllib.error.HTTPError as exc:
            if exc.code == 304:
                return 304, {k.lower(): v for k, v in exc.headers.items()}, b""
            if exc.code in (401, 403, 404, 429):
                if exc.code in (401, 403, 429) or attempt == tries:
                    raise TreasuryFetchError(
                        f"Site refused {method} {url} with HTTP {exc.code}: {exc.reason}"
                    ) from exc
            last_err = exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
        if attempt < tries:
            time.sleep(pause)
    raise TreasuryFetchError(f"Failed {method} {url} after {tries} tries: {last_err}") from last_err


def discover_links(
    *,
    historical_url: str = HISTORICAL_RESULTS_URL,
    fixed_rate_url: str = FIXED_RATE_URL,
    pause: float = REQUEST_PAUSE_SECONDS,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
    tries: int = REQUEST_MAX_TRIES,
) -> tuple[list[str], list[DiscoveredFile]]:
    """Dynamically discover all yearly fixed-rate and inflation-linked spreadsheet links."""
    _, _, hist_bytes = _http_request(historical_url, timeout=timeout, tries=tries, pause=pause)
    hist_html = hist_bytes.decode("utf-8", errors="replace")

    subpages: list[tuple[str, str]] = [("fixed-rate", fixed_rate_url)]
    for m in re.finditer(r'href="([^"]+)"', hist_html, re.IGNORECASE):
        href = html.unescape(m.group(1)).strip()
        if "inflation-linked" in href.lower() and not re.search(r"\.xlsx?$", href, re.I):
            ilb_url = _safe_urljoin(historical_url, href)
            if not ilb_url.endswith("/"):
                ilb_url += "/"
            if not any(u == ilb_url for _, u in subpages):
                subpages.append(("inflation-linked", ilb_url))

    if not any(cat == "inflation-linked" for cat, _ in subpages):
        raise TreasuryValidationError(
            f"Could not discover the Inflation-linked bonds page from {historical_url}"
        )

    discovered: list[DiscoveredFile] = []
    seen_names: set[str] = set()
    page_urls: list[str] = [historical_url]

    for category, page_url in subpages:
        time.sleep(pause)
        page_urls.append(page_url)
        _, _, page_bytes = _http_request(page_url, timeout=timeout, tries=tries, pause=pause)
        page_html = page_bytes.decode("utf-8", errors="replace")
        found_on_page = 0
        for m in re.finditer(r'href="([^"]+\.xlsx?)"', page_html, re.IGNORECASE):
            raw_href = html.unescape(m.group(1)).strip()
            full_url = _safe_urljoin(page_url, raw_href)
            fname = urllib.parse.unquote(Path(urllib.parse.urlparse(full_url).path).name)
            if not fname or fname in seen_names:
                continue
            seen_names.add(fname)
            discovered.append(
                DiscoveredFile(
                    filename=fname,
                    url=full_url,
                    category=category,
                    page_url=page_url,
                )
            )
            found_on_page += 1
        if found_on_page == 0:
            raise TreasuryValidationError(
                f"No .xls/.xlsx links found on {page_url}; page layout may have changed."
            )

    discovered.sort(key=lambda d: (d.category, d.filename.lower()))
    return page_urls, discovered


def validate_raw_bytes(filename: str, data: bytes) -> None:
    """Reject empty files, HTML web pages masquerading as spreadsheets, or wrong magic bytes."""
    if not data:
        raise TreasuryValidationError(f"{filename}: file is empty (0 bytes).")
    head_lower = data[:512].lstrip().lower()
    for sig in HTML_SIGNATURES:
        if head_lower.startswith(sig) or (head_lower.startswith(b"<?xml") and b"<html" in head_lower):
            raise TreasuryValidationError(
                f"{filename}: appears to be an HTML web page, not an Excel spreadsheet."
            )
    ext = Path(filename).suffix.lower()
    if ext == ".xlsx":
        if not data.startswith(XLSX_MAGIC):
            raise TreasuryValidationError(
                f"{filename}: invalid .xlsx signature (expected ZIP header PK\\x03\\x04)."
            )
    elif ext == ".xls":
        if not data.startswith(XLS_MAGIC):
            raise TreasuryValidationError(
                f"{filename}: invalid .xls signature (expected OLE2 header)."
            )
    else:
        raise TreasuryValidationError(f"{filename}: unsupported file extension '{ext}'.")


def _clean_text(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def _parse_date(val: Any, *, xlrd_datemode: int | None = None) -> dt.date | None:
    if val is None or val == "":
        return None
    if isinstance(val, dt.datetime):
        return val.date()
    if isinstance(val, dt.date):
        return val
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if val <= 1000 or not math.isfinite(val):
            return None
        if xlrd_datemode is not None:
            try:
                return xlrd.xldate_as_datetime(val, xlrd_datemode).date()
            except Exception:
                return None
        try:
            return (dt.datetime(1899, 12, 30) + dt.timedelta(days=float(val))).date()
        except Exception:
            return None
    s = _clean_text(val)
    if not s or s in ("_", "-", "n/a", "N/A"):
        return None
    s_clean = re.sub(r"\b(\d{1,2})(st|nd|rd|th)\b", r"\1", s, flags=re.I)
    s_clean = re.sub(r"\bSept\b", "Sep", s_clean, flags=re.I)
    for fmt in (
        "%Y-%m-%d",
        "%d %B %Y",
        "%d %b %Y",
        "%d-%B-%Y",
        "%d-%b-%Y",
        "%d/%m/%Y",
        "%Y/%m/%d",
        "%d.%m.%Y",
        "%B %d, %Y",
        "%b %d, %Y",
        "%d %B, %Y",
        "%d-%m-%Y",
        "%d %b %y",
        "%d-%b-%y",
        "%d/%m/%y",
    ):
        try:
            return dt.datetime.strptime(s_clean, fmt).date()
        except ValueError:
            continue
    return None


def _parse_number(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(float(val)) else None
    s = _clean_text(val)
    if not s or s in ("_", "-", "—", "–", "n/a", "N/A", "nil", "Nil", "NIL"):
        return None
    s = s.replace("R", "").replace("%", "").replace(" ", "").replace("\u00a0", "")
    if "," in s and "." in s:
        s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts) == 2 and len(parts[1]) <= 4 and parts[1].isdigit():
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def _parse_coupon_maturity(val: Any) -> tuple[str, str]:
    """Extract (coupon_pct_str, maturity_str) from e.g. '(8.5%;2037)', '(4.25% : 2031)'."""
    s = _clean_text(val)
    if not s:
        return "", ""
    coupon_str = ""
    mat_str = ""
    m_cpn = re.search(r"(\d+(?:[.,]\d+)?)\s*%", s)
    if m_cpn:
        c = _parse_number(m_cpn.group(1))
        if c is not None:
            coupon_str = f"{c:g}"
    m_date = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", s)
    if m_date:
        mat_str = m_date.group(1)
    else:
        years = re.findall(r"\b((?:19|20)\d{2})\b", s)
        if years:
            mat_str = years[-1]
    return coupon_str, mat_str


def _parse_yield(val: Any, num_fmt: str) -> str:
    """Return yield in percent (e.g. '9.28') or '' if blank. Keep out-of-range values for QA."""
    if val is None:
        return ""
    if isinstance(val, str):
        s = _clean_text(val)
        if not s or s in ("_", "-", "—", "–", "n/a", "N/A", "nil"):
            return ""
        has_pct_sign = "%" in s
        num = _parse_number(s)
        if num is None:
            return ""
        if not has_pct_sign and "%" in (num_fmt or "") and 0.0 < abs(num) < 0.30:
            num *= 100.0
        return f"{round(num, 6):g}"
    num = _parse_number(val)
    if num is None:
        return ""
    if 0.0 < num < 0.30:
        num *= 100.0
    return f"{round(num, 6):g}"


def _scale_amount(val: Any, label: str) -> tuple[str, bool]:
    """Parse ZAR amount; scale R'm / million headers only when values are small (<100_000).
    Returns (formatted_str, scaled_by_header)."""
    num = _parse_number(val)
    if num is None:
        return "", False
    lbl = label.lower()
    scaled = False
    if (
        "million" in lbl or "r'm" in lbl or "(rm)" in lbl or "(r m)" in lbl or "r m)" in lbl
    ) and 0 < abs(num) < 100_000:
        num *= 1_000_000.0
        scaled = True
    if abs(num - round(num)) < 1e-6:
        return str(int(round(num))), scaled
    return f"{round(num, 2):g}", scaled


def _fmt_int_or_float(num: float) -> str:
    if abs(num - round(num)) < 1e-6:
        return str(int(round(num)))
    return f"{round(num, 2):g}"


def _normalize_bond_code(val: Any, *, is_ilb: bool = False) -> str | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        if not math.isfinite(float(val)) or val <= 0 or abs(val - round(val)) > 1e-6:
            return None
        code_num = int(round(val))
        if 100 <= code_num <= 999:
            return f"R{code_num}"
        if 2000 <= code_num <= 2099:
            return f"{'I' if is_ilb else 'R'}{code_num}"
        return None
    s = re.sub(r"[^A-Za-z0-9]", "", _clean_text(val)).upper()
    if not s or len(s) > 16:
        return None
    if re.match(r"^[RI][A-Z]?\d{2,4}[A-Z]?$", s):
        return s
    if re.fullmatch(r"\d{3,4}", s):
        code_num = int(s)
        if 100 <= code_num <= 999:
            return f"R{code_num}"
        if 2000 <= code_num <= 2099:
            return f"{'I' if is_ilb else 'R'}{code_num}"
    return None


def _load_sheet_grid(path: Path) -> list[tuple[str, list[list[tuple[Any, str]]], int | None]]:
    ext = path.suffix.lower()
    sheets: list[tuple[str, list[list[tuple[Any, str]]], int | None]] = []
    if ext == ".xlsx":
        wb = openpyxl.load_workbook(path, data_only=True)
        try:
            for name in wb.sheetnames:
                ws = wb[name]
                max_r = ws.max_row or 0
                max_c = ws.max_column or 0
                grid: list[list[tuple[Any, str]]] = []
                for r in range(1, max_r + 1):
                    row_cells = []
                    for c in range(1, max_c + 1):
                        cell = ws.cell(r, c)
                        row_cells.append((cell.value, str(cell.number_format or "")))
                    grid.append(row_cells)
                sheets.append((name, grid, None))
        finally:
            wb.close()
    elif ext == ".xls":
        try:
            book = xlrd.open_workbook(str(path), formatting_info=True)
            has_fmt = True
        except Exception:
            book = xlrd.open_workbook(str(path))
            has_fmt = False
        for name in book.sheet_names():
            sh = book.sheet_by_name(name)
            grid = []
            for r in range(sh.nrows):
                row_cells = []
                for c in range(sh.ncols):
                    val = sh.cell_value(r, c)
                    fmt = ""
                    if has_fmt:
                        try:
                            xf = book.xf_list[sh.cell_xf_index(r, c)]
                            fmt_obj = book.format_map.get(xf.format_key)
                            if fmt_obj is not None:
                                fmt = str(fmt_obj.format_str or "")
                        except Exception:
                            fmt = ""
                    row_cells.append((val, fmt))
                grid.append(row_cells)
            sheets.append((name, grid, book.datemode))
    else:
        raise TreasuryValidationError(f"{path.name}: unsupported extension '{ext}'")
    return sheets


def _find_label_row(
    grid: list[list[tuple[Any, str]]],
    label_col: int,
    patterns: tuple[str, ...],
    *,
    exclude: tuple[str, ...] = (),
) -> tuple[int, str] | None:
    for r_idx, row in enumerate(grid):
        if label_col >= len(row):
            continue
        txt = _clean_text(row[label_col][0]).lower()
        if not txt:
            continue
        if any(ex in txt for ex in exclude):
            continue
        for pat in patterns:
            if pat in txt:
                return r_idx, _clean_text(row[label_col][0])
    return None


def _try_parse_vertical_sheet(
    path: Path,
    sheet_name: str,
    grid: list[list[tuple[Any, str]]],
    datemode: int | None,
    *,
    is_ilb: bool,
) -> list[dict[str, Any]] | None:
    header_row_idx: int | None = None
    col_map: dict[str, tuple[int, str]] = {}

    for r_idx in range(min(8, len(grid))):
        row_texts = [_clean_text(cell[0]).lower() for cell in grid[r_idx]]
        found: dict[str, tuple[int, str]] = {}
        for c_idx, txt in enumerate(row_texts):
            if not txt:
                continue
            orig_lbl = _clean_text(grid[r_idx][c_idx][0])
            if "bond" not in found and (txt == "bond" or "bond auctioned" in txt or "bond code" in txt):
                found["bond"] = (c_idx, orig_lbl)
            elif "date" not in found and (
                "auction date" in txt or txt == "issue date" or "date of auction" in txt
            ):
                found["date"] = (c_idx, orig_lbl)
            elif "coupon" not in found and "coupon" in txt:
                found["coupon"] = (c_idx, orig_lbl)
            elif "maturity" not in found and ("redemption date" in txt or "maturity" in txt):
                found["maturity"] = (c_idx, orig_lbl)
            elif "offered" not in found and (
                "offer amount" in txt or "amount offered" in txt or "amount on offer" in txt
            ):
                found["offered"] = (c_idx, orig_lbl)
            elif "allotted" not in found and (
                "allocated amount" in txt or "amount allocated" in txt or "amount allotted" in txt
            ):
                found["allotted"] = (c_idx, orig_lbl)
            elif "bid" not in found and ("bids received" in txt and ("r" in txt or "amount" in txt)):
                found["bid"] = (c_idx, orig_lbl)
            elif "yield" not in found and (
                "clearing yield" in txt or "issue yield" in txt or "auction yield" in txt
            ):
                found["yield"] = (c_idx, orig_lbl)

        if "bond" in found and "date" in found and "yield" in found:
            header_row_idx = r_idx
            col_map = found
            break

    if header_row_idx is None:
        return None

    rows_out: list[dict[str, Any]] = []
    for r_idx in range(header_row_idx + 1, len(grid)):
        row = grid[r_idx]
        bc_col = col_map["bond"][0]
        dt_col = col_map["date"][0]
        if bc_col >= len(row) or dt_col >= len(row):
            continue
        bond_code = _normalize_bond_code(row[bc_col][0], is_ilb=is_ilb)
        auc_date = _parse_date(row[dt_col][0], xlrd_datemode=datemode)
        if not bond_code or auc_date is None:
            continue

        coupon_str = ""
        if "coupon" in col_map and col_map["coupon"][0] < len(row):
            cv, cfmt = row[col_map["coupon"][0]]
            if isinstance(cv, (int, float)) and "%" in cfmt and 0 < float(cv) < 0.30:
                coupon_str = f"{round(float(cv) * 100.0, 6):g}"
            else:
                cn = _parse_number(cv)
                if cn is not None:
                    coupon_str = f"{round(cn * 100.0 if 0 < cn < 0.25 and '%' in cfmt else cn, 6):g}"

        mat_str = ""
        if "maturity" in col_map and col_map["maturity"][0] < len(row):
            mv = row[col_map["maturity"][0]][0]
            md = _parse_date(mv, xlrd_datemode=datemode)
            if md is not None:
                mat_str = md.isoformat()
            else:
                _, mat_str = _parse_coupon_maturity(mv)

        offered_str = ""
        if "offered" in col_map and col_map["offered"][0] < len(row):
            offered_str, _ = _scale_amount(row[col_map["offered"][0]][0], col_map["offered"][1])

        bid_str = ""
        if "bid" in col_map and col_map["bid"][0] < len(row):
            bid_str, _ = _scale_amount(row[col_map["bid"][0]][0], col_map["bid"][1])

        allotted_str = ""
        if "allotted" in col_map and col_map["allotted"][0] < len(row):
            allotted_str, _ = _scale_amount(row[col_map["allotted"][0]][0], col_map["allotted"][1])

        yield_str = ""
        yield_cell = f"{_col_letter(col_map['yield'][0])}{r_idx + 1}"
        if col_map["yield"][0] < len(row):
            yv, yfmt = row[col_map["yield"][0]]
            yield_str = _parse_yield(yv, yfmt)
            if yield_str == "0" and allotted_str == "0":
                yield_str = ""

        rows_out.append(
            {
                "auction_date": auc_date.isoformat(),
                "bond": bond_code,
                "coupon": coupon_str,
                "maturity": mat_str,
                "amount_offered": offered_str,
                "amount_bid": bid_str,
                "amount_allotted": allotted_str,
                "clearing_yield": yield_str,
                "source_file": path.name,
                "sheet": sheet_name,
                "row": str(r_idx + 1),
                "source_col": _col_letter(bc_col),
                "quality": "ok",
                "quality_reason": "",
                "suspect_fields": "",
                "_best_bid": "",
                "_worst_bid": "",
                "_weighted_avg_yield": "",
                "_yield_cell": yield_cell,
                "_date_cell": f"{_col_letter(dt_col)}{r_idx + 1}",
                "_bond_cell": f"{_col_letter(bc_col)}{r_idx + 1}",
                "_converted_millions": False,
            }
        )

    return rows_out


def parse_workbook(path: Path) -> list[dict[str, Any]]:
    """Parse one National Treasury .xls or .xlsx file into canonical auction rows with QA metadata."""
    raw = path.read_bytes()
    validate_raw_bytes(path.name, raw)

    is_ilb = "inflation" in path.name.lower()
    sheets = _load_sheet_grid(path)
    records: list[dict[str, Any]] = []
    auction_sheets_seen = 0

    for sheet_name, grid, datemode in sheets:
        if not grid:
            continue

        vert_rows = _try_parse_vertical_sheet(path, sheet_name, grid, datemode, is_ilb=is_ilb)
        if vert_rows is not None:
            auction_sheets_seen += 1
            records.extend(vert_rows)
            continue

        # Pick the RIGHTMOST label column in 0..3 containing both date and bond labels
        # (fixes sheets like October 2015 that have an outdated duplicate label column in col A).
        label_col: int | None = None
        fallback_col: int | None = None
        max_try = min(4, max(len(r) for r in grid))
        for col_try in range(max_try):
            has_date = _find_label_row(grid, col_try, ("auction date", "date of auction")) is not None
            has_bond = _find_label_row(
                grid, col_try, ("bonds auctioned", "bond auctioned", "bond code", "bonds issued")
            ) is not None
            if has_date and has_bond:
                label_col = col_try
            elif (has_date or has_bond) and fallback_col is None:
                fallback_col = col_try
        if label_col is None:
            label_col = fallback_col
        if label_col is None:
            continue

        date_hit = _find_label_row(grid, label_col, ("auction date", "date of auction"))
        bond_hit = _find_label_row(
            grid, label_col, ("bonds auctioned", "bond auctioned", "bond code", "bonds issued")
        )
        yield_hit = _find_label_row(
            grid, label_col, ("clearing yield", "auction yield", "cut-off yield", "issue yield")
        )
        if date_hit is None or bond_hit is None or yield_hit is None:
            raise TreasuryValidationError(
                f"{path.name} [{sheet_name}]: expected header rows changed "
                f"(date={date_hit is not None}, bonds={bond_hit is not None}, yield={yield_hit is not None})."
            )

        auction_sheets_seen += 1
        date_row_idx = date_hit[0]
        bond_row_idx = bond_hit[0]
        yield_row_idx = yield_hit[0]

        cpn_hit = _find_label_row(
            grid, label_col, ("bond coupon", "coupon; redemption", "coupon and redemption", "coupon")
        )
        mat_hit = _find_label_row(grid, label_col, ("maturity", "redemption date"))
        offer_hit = _find_label_row(
            grid, label_col, ("amount on offer", "amount offered", "total amount offered")
        )
        alloc_hit = _find_label_row(
            grid,
            label_col,
            ("total amount allocated", "amount allocated", "total allotted", "amount allotted"),
        )
        bids_hit = _find_label_row(
            grid,
            label_col,
            ("total amount of bids received", "amount of bids received", "total bids received", "bids received (r"),
            exclude=("number of", "no. of"),
        )
        best_hit = _find_label_row(grid, label_col, ("best bid",))
        worst_hit = _find_label_row(grid, label_col, ("worst bid",))
        wavg_hit = _find_label_row(grid, label_col, ("weighted average yield",))

        max_cols = max(len(grid[bond_row_idx]), len(grid[date_row_idx]))
        current_date: dt.date | None = None
        current_date_col = label_col + 1

        for c in range(label_col + 1, max_cols):
            if c < len(grid[date_row_idx]):
                maybe_d = _parse_date(grid[date_row_idx][c][0], xlrd_datemode=datemode)
                if maybe_d is not None:
                    current_date = maybe_d
                    current_date_col = c

            bond_raw = grid[bond_row_idx][c][0] if c < len(grid[bond_row_idx]) else None
            bond_code = _normalize_bond_code(bond_raw, is_ilb=is_ilb)
            if not bond_code or current_date is None:
                continue

            col_let = _col_letter(c)

            coupon_str, mat_str = "", ""
            if cpn_hit is not None and c < len(grid[cpn_hit[0]]):
                coupon_str, mat_str = _parse_coupon_maturity(grid[cpn_hit[0]][c][0])
            if not mat_str and mat_hit is not None and mat_hit[0] != (cpn_hit[0] if cpn_hit else -1):
                if c < len(grid[mat_hit[0]]):
                    md = _parse_date(grid[mat_hit[0]][c][0], xlrd_datemode=datemode)
                    if md is not None:
                        mat_str = md.isoformat()
                    else:
                        _, mat_str = _parse_coupon_maturity(grid[mat_hit[0]][c][0])

            offered_str = ""
            if offer_hit is not None and c < len(grid[offer_hit[0]]):
                offered_str, _ = _scale_amount(grid[offer_hit[0]][c][0], offer_hit[1])

            bid_str = ""
            if bids_hit is not None and c < len(grid[bids_hit[0]]):
                bid_str, _ = _scale_amount(grid[bids_hit[0]][c][0], bids_hit[1])

            allotted_str = ""
            if alloc_hit is not None and c < len(grid[alloc_hit[0]]):
                allotted_str, _ = _scale_amount(grid[alloc_hit[0]][c][0], alloc_hit[1])

            # Item 12 check 6: convert clear R-million amounts (e.g. March 2019 ILB rows
            # entered as 170 instead of 170m) when >=2 positive amounts are <100,000
            converted_millions = False
            n_off = _parse_number(offered_str)
            n_bid = _parse_number(bid_str)
            n_all = _parse_number(allotted_str)
            pos_amts = [v for v in (n_off, n_bid, n_all) if v is not None and v > 0]
            if len(pos_amts) >= 2 and all(v < 100_000 for v in pos_amts):
                converted_millions = True
                if n_off is not None and n_off > 0:
                    offered_str = _fmt_int_or_float(n_off * 1_000_000.0)
                if n_bid is not None and n_bid > 0:
                    bid_str = _fmt_int_or_float(n_bid * 1_000_000.0)
                if n_all is not None and n_all > 0:
                    allotted_str = _fmt_int_or_float(n_all * 1_000_000.0)

            yield_str = ""
            if c < len(grid[yield_row_idx]):
                yv, yfmt = grid[yield_row_idx][c]
                yield_str = _parse_yield(yv, yfmt)
                if yield_str == "0" and allotted_str == "0":
                    yield_str = ""

            best_str = ""
            if best_hit is not None and c < len(grid[best_hit[0]]):
                bv, bfmt = grid[best_hit[0]][c]
                best_str = _parse_yield(bv, bfmt)
                if best_str == "0" and allotted_str == "0":
                    best_str = ""

            worst_str = ""
            if worst_hit is not None and c < len(grid[worst_hit[0]]):
                wv, wfmt = grid[worst_hit[0]][c]
                worst_str = _parse_yield(wv, wfmt)
                if worst_str == "0" and allotted_str == "0":
                    worst_str = ""

            wavg_str = ""
            if wavg_hit is not None and c < len(grid[wavg_hit[0]]):
                av, afmt = grid[wavg_hit[0]][c]
                wavg_str = _parse_yield(av, afmt)

            records.append(
                {
                    "auction_date": current_date.isoformat(),
                    "bond": bond_code,
                    "coupon": coupon_str,
                    "maturity": mat_str,
                    "amount_offered": offered_str,
                    "amount_bid": bid_str,
                    "amount_allotted": allotted_str,
                    "clearing_yield": yield_str,
                    "source_file": path.name,
                    "sheet": sheet_name,
                    "row": str(bond_row_idx + 1),
                    "source_col": col_let,
                    "quality": "ok",
                    "quality_reason": "",
                    "suspect_fields": "",
                    "_best_bid": best_str,
                    "_worst_bid": worst_str,
                    "_weighted_avg_yield": wavg_str,
                    "_yield_cell": f"{col_let}{yield_row_idx + 1}",
                    "_date_cell": f"{_col_letter(current_date_col)}{date_row_idx + 1}",
                    "_bond_cell": f"{col_let}{bond_row_idx + 1}",
                    "_converted_millions": converted_millions,
                }
            )

    if auction_sheets_seen == 0 or not records:
        raise TreasuryValidationError(
            f"{path.name}: no recognisable auction sheets/rows found "
            "(columns or sheet layout may have changed)."
        )

    return records


def _file_fy_bounds(filename: str) -> tuple[dt.date, dt.date] | None:
    """Parse SA National Treasury financial year bounds (1 Apr start .. 31 Mar end) from filename."""
    m = re.search(r"(20\d{2})\s*[-–]\s*(\d{2,4})", filename)
    if not m:
        return None
    y1 = int(m.group(1))
    y2_raw = m.group(2)
    y2 = int(y2_raw) if len(y2_raw) == 4 else (y1 // 100) * 100 + int(y2_raw)
    return dt.date(y1, 4, 1), dt.date(y2, 3, 31)


def _sheet_expected_month(sheet_name: str, fy_bounds: tuple[dt.date, dt.date] | None) -> tuple[int, int] | None:
    """Infer (year, month) from a monthly sheet name such as 'June 2012', 'APRIL', 'September'."""
    low = _clean_text(sheet_name).lower()
    found_m: int | None = None
    for tok in re.findall(r"[a-z]+", low):
        if tok in _MONTH_NAMES:
            found_m = _MONTH_NAMES[tok]
            break
    if found_m is None:
        return None
    m_yr = re.search(r"\b(20\d{2})\b", low)
    if m_yr:
        return int(m_yr.group(1)), found_m
    if fy_bounds is not None:
        fy_start, fy_end = fy_bounds
        # Single financial year (Apr..Dec -> fy_start.year, Jan..Mar -> fy_end.year)
        if fy_end.year - fy_start.year == 1:
            yr = fy_start.year if found_m >= 4 else fy_end.year
            return yr, found_m
    return None


def _days_outside_month(d: dt.date, year: int, month: int) -> int:
    first = dt.date(year, month, 1)
    last = dt.date(year, month, calendar.monthrange(year, month)[1])
    if first <= d <= last:
        return 0
    return min(abs((d - first).days), abs((d - last).days))


def _num_differs(old_s: str, new_s: str) -> bool:
    if old_s == new_s:
        return False
    o = _parse_number(old_s)
    n = _parse_number(new_s)
    if o is not None and n is not None:
        return abs(o - n) > 1e-6
    return old_s.strip() != new_s.strip()


def _row_identity(r: dict[str, str]) -> tuple[str, str, str, str, str]:
    """Stable unique key including source_file, sheet, and source_col so duplicate dates are never dropped."""
    return (
        r["auction_date"],
        r["bond"],
        r["source_file"],
        r["sheet"],
        r.get("source_col", ""),
    )


def _public_row(r: dict[str, Any]) -> dict[str, str]:
    return {col: str(r.get(col, "")) for col in AUCTION_COLUMNS}


def _deduplicate_and_quality_check(
    raw_rows: list[dict[str, Any]],
) -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]]:
    """Resolve 2010-13 archive overlaps, preserve all same-file duplicates, and run all 8 QA checks.

    Returns (clean_rows, suspect_rows, archive_disagreements, unit_conversions).
    """
    # Step 1: Separate 2010-13 bundle overlaps from single-year files; NEVER drop same-file duplicates!
    single_year_keys: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in raw_rows:
        if "2010-13" not in r["source_file"]:
            single_year_keys.setdefault((r["auction_date"], r["bond"]), []).append(r)

    kept_rows: list[dict[str, Any]] = []
    disagreements: list[dict[str, str]] = []
    disagreement_items_by_key: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
    seen_exact: set[tuple[str, str, str, str, str]] = set()

    for r in raw_rows:
        key_db = (r["auction_date"], r["bond"])
        if "2010-13" in r["source_file"] and key_db in single_year_keys:
            # Compare against single-year file and record every disagreement
            sy = single_year_keys[key_db][0]
            for fld in ("coupon", "maturity", "amount_offered", "amount_bid", "amount_allotted", "clearing_yield"):
                v_old = str(r.get(fld, ""))
                v_new = str(sy.get(fld, ""))
                if not v_old or not v_new:
                    continue
                if fld == "maturity":
                    # Compare 4-digit year if one is YYYY-MM-DD and the other is YYYY
                    if v_old[:4] == v_new[:4]:
                        continue
                elif not _num_differs(v_old, v_new):
                    continue
                disagreements.append(
                    {
                        "auction_date": r["auction_date"],
                        "bond": r["bond"],
                        "field": fld,
                        "single_year_file": sy["source_file"],
                        "single_year_value": v_new,
                        "archive_2010_13_file": r["source_file"],
                        "archive_2010_13_value": v_old,
                    }
                )
                disagreement_items_by_key.setdefault(key_db, []).append((fld, v_new, v_old))
            continue

        ident = _row_identity(r)
        if ident in seen_exact:
            continue
        seen_exact.add(ident)
        kept_rows.append(dict(r))

    kept_rows.sort(
        key=lambda r: (r["auction_date"], r["bond"], r["source_file"], r["sheet"], r.get("source_col", ""))
    )

    # Record clear R-million conversions
    unit_conversions: list[dict[str, str]] = []
    for r in kept_rows:
        if r.get("_converted_millions"):
            unit_conversions.append(
                {
                    "auction_date": r["auction_date"],
                    "bond": r["bond"],
                    "source_file": r["source_file"],
                    "sheet": r["sheet"],
                    "source_col": r.get("source_col", ""),
                    "amount_offered": r["amount_offered"],
                    "amount_bid": r["amount_bid"],
                    "amount_allotted": r["amount_allotted"],
                }
            )

    # Step 2: Precompute modal coupon and modal maturity year per bond across all rows
    bond_coupons: dict[str, Counter[str]] = {}
    bond_mat_years: dict[str, Counter[str]] = {}
    for r in kept_rows:
        b = r["bond"]
        if r["coupon"]:
            cv = _parse_number(r["coupon"])
            if cv is not None and 0.0 < cv <= 25.0:
                bond_coupons.setdefault(b, Counter())[f"{round(cv, 4):g}"] += 1
        if r["maturity"] and len(r["maturity"]) >= 4 and r["maturity"][:4].isdigit():
            bond_mat_years.setdefault(b, Counter())[r["maturity"][:4]] += 1

    modal_coupon: dict[str, str] = {}
    for b, cnt in bond_coupons.items():
        if sum(cnt.values()) >= 2:
            modal_coupon[b] = cnt.most_common(1)[0][0]
    modal_mat_yr: dict[str, str] = {}
    for b, cnt in bond_mat_years.items():
        if sum(cnt.values()) >= 2:
            modal_mat_yr[b] = cnt.most_common(1)[0][0]

    # Map (modal_coupon, modal_mat_yr) -> list of bonds to catch swapped bond names (e.g. R2038 vs I2038)
    pair_to_bonds: dict[tuple[str, str], list[str]] = {}
    for b in sorted(set(modal_coupon) & set(modal_mat_yr)):
        pair_to_bonds.setdefault((modal_coupon[b], modal_mat_yr[b]), []).append(b)

    # Precompute same-file duplicate (source_file, auction_date, bond) counts (Item 13)
    same_file_counts = Counter((r["source_file"], r["auction_date"], r["bond"]) for r in kept_rows)

    # Step 2b: Precompute bid sanity per row so bad bids & yield_outside_bids do not poison neighbours
    row_bid_info: list[dict[str, Any]] = []
    for r in kept_rows:
        cy = _parse_number(r["clearing_yield"])
        bb = _parse_number(r.get("_best_bid", ""))
        wb = _parse_number(r.get("_worst_bid", ""))
        bad_best = bb is not None and (bb < 0.0 or bb > 25.0)
        bad_worst = wb is not None and (wb < 0.0 or wb > 25.0)
        inverted = (not bad_best and not bad_worst and bb is not None and wb is not None and bb > wb + 1e-6)
        bids_sensible = not (bad_best or bad_worst or inverted)
        inside_sensible_bids = (
            bids_sensible
            and cy is not None
            and bb is not None
            and wb is not None
            and (bb - 1e-6 <= cy <= wb + 1e-6)
        )
        yield_outside = (
            bids_sensible
            and cy is not None
            and bb is not None
            and wb is not None
            and not inside_sensible_bids
        )
        row_bid_info.append(
            {
                "cy": cy,
                "bb": bb,
                "wb": wb,
                "bad_best": bad_best,
                "bad_worst": bad_worst,
                "inverted": inverted,
                "bids_sensible": bids_sensible,
                "inside_sensible_bids": inside_sensible_bids,
                "yield_outside": yield_outside,
            }
        )

    # Precompute ordered auctions per bond for neighbour-yield check (Item 12 check 5 + Part A2/A3)
    by_bond: dict[str, list[tuple[int, dt.date, float, bool]]] = {}
    for idx, r in enumerate(kept_rows):
        yv = row_bid_info[idx]["cy"]
        if yv is not None and 0.0 <= yv <= 25.0:
            try:
                ad = dt.date.fromisoformat(r["auction_date"])
                by_bond.setdefault(r["bond"], []).append(
                    (idx, ad, yv, bool(row_bid_info[idx]["yield_outside"]))
                )
            except ValueError:
                pass

    neighbour_mid: dict[int, float] = {}
    neighbour_delta: dict[int, float] = {}
    neighbour_flags: dict[int, tuple[str, str]] = {}
    for b, seq in by_bond.items():
        seq.sort(key=lambda t: (t[1], t[0]))
        for pos, (row_idx, ad, yv, _is_out) in enumerate(seq):
            prev_cand = None
            for j in range(pos - 1, -1, -1):
                if seq[j][3]:  # skip rows already known to fail yield_outside_bids
                    continue
                if 0 < (ad - seq[j][1]).days <= 180:
                    prev_cand = seq[j][2]
                    break
            next_cand = None
            for j in range(pos + 1, len(seq)):
                if seq[j][3]:
                    continue
                if 0 < (seq[j][1] - ad).days <= 180:
                    next_cand = seq[j][2]
                    break
            if prev_cand is not None and next_cand is not None:
                mid = (prev_cand + next_cand) / 2.0
                neighbour_mid[row_idx] = mid
                neighbour_delta[row_idx] = yv - mid
                thresh = 2.0 if abs(prev_cand - next_cand) <= 1.5 else 3.0
                if abs(yv - mid) > thresh:
                    neighbour_flags[row_idx] = (
                        f"yield_jump: clearing_yield {yv:g} jumps {yv - mid:+.2f}pp vs neighbouring "
                        f"{b} auctions ({prev_cand:g} / {next_cand:g})",
                        f"{mid:.3f}",
                    )
            elif prev_cand is not None:
                neighbour_mid[row_idx] = prev_cand
                neighbour_delta[row_idx] = yv - prev_cand
                if abs(yv - prev_cand) > 3.5:
                    neighbour_flags[row_idx] = (
                        f"yield_jump: clearing_yield {yv:g} jumps {yv - prev_cand:+.2f}pp vs previous "
                        f"{b} ({prev_cand:g})",
                        f"{prev_cand:g}",
                    )
            elif next_cand is not None:
                neighbour_mid[row_idx] = next_cand
                neighbour_delta[row_idx] = yv - next_cand
                if abs(yv - next_cand) > 3.5:
                    neighbour_flags[row_idx] = (
                        f"yield_jump: clearing_yield {yv:g} jumps {yv - next_cand:+.2f}pp vs next "
                        f"{b} ({next_cand:g})",
                        f"{next_cand:g}",
                    )

    # Part A2: Confirm real market-wide crisis moves (e.g. 2020-03-24) so they are NOT thrown out.
    # A jump is confirmed when the yield lies inside sensible best/worst bids AND all other bonds
    # sold on that same date moved in the same direction (never when bonds moved opposite ways, e.g. 2020-04-28).
    by_date_cat: dict[tuple[str, bool], list[int]] = {}
    for idx, r in enumerate(kept_rows):
        is_ilb_row = "inflation" in r["source_file"].lower()
        by_date_cat.setdefault((r["auction_date"], is_ilb_row), []).append(idx)

    confirmed_large_move: dict[int, str] = {}
    for idx in list(neighbour_flags):
        r = kept_rows[idx]
        bi = row_bid_info[idx]
        if not bi["inside_sensible_bids"]:
            continue
        delta = neighbour_delta.get(idx)
        if delta is None or delta == 0.0:
            continue
        sign = 1.0 if delta > 0 else -1.0
        peers = [
            j for j in by_date_cat[(r["auction_date"], "inflation" in r["source_file"].lower())]
            if j != idx and j in neighbour_delta
        ]
        if peers and all(neighbour_delta[j] * sign > 0.25 for j in peers):
            confirmed_large_move[idx] = (
                f"large_move_confirmed: clearing_yield {bi['cy']:g} inside bids "
                f"({bi['bb']:g}..{bi['wb']:g}) and moved same way as peers on {r['auction_date']}"
            )

    # Second pass for crisis-date peers with a mistyped bid bound (e.g. R2037 on 2020-03-24 where
    # best_bid=113.89 is a typo, worst_bid=16.5 is sensible, cy=14.1<=16.5, and every other bond
    # sold on that date is already large_move_confirmed in the same direction).
    for idx in list(neighbour_flags):
        if idx in confirmed_large_move:
            continue
        r = kept_rows[idx]
        bi = row_bid_info[idx]
        delta = neighbour_delta.get(idx)
        if delta is None or delta == 0.0 or bi["cy"] is None:
            continue
        sign = 1.0 if delta > 0 else -1.0
        peers = [
            j for j in by_date_cat[(r["auction_date"], "inflation" in r["source_file"].lower())]
            if j != idx and j in neighbour_delta
        ]
        if len(peers) >= 2 and all(j in confirmed_large_move and neighbour_delta[j] * sign > 0.25 for j in peers):
            wb_ok = (not bi["bad_worst"]) and (bi["wb"] is not None) and (bi["cy"] <= bi["wb"] + 1e-6)
            bb_ok = (not bi["bad_best"]) and (bi["bb"] is not None) and (bi["cy"] >= bi["bb"] - 1e-6)
            if wb_ok or bb_ok:
                confirmed_large_move[idx] = (
                    f"large_move_confirmed: clearing_yield {bi['cy']:g} moved same way as "
                    f"confirmed peers on {r['auction_date']}"
                )

    for idx in confirmed_large_move:
        neighbour_flags.pop(idx, None)

    # Step 3: Evaluate all checks per row and emit suspect_rows.csv entries + suspect_fields
    suspect_rows: list[dict[str, str]] = []
    clean_out: list[dict[str, str]] = []

    for idx, r in enumerate(kept_rows):
        # (reason_text, source_cell, suggested_value, affected_fields)
        reasons: list[tuple[str, str, str, tuple[str, ...]]] = []
        ad = dt.date.fromisoformat(r["auction_date"])
        yield_cell = r.get("_yield_cell", f"{r.get('source_col', '')}{r['row']}")
        date_cell = r.get("_date_cell", f"{r.get('source_col', '')}{r['row']}")
        bond_cell = r.get("_bond_cell", f"{r.get('source_col', '')}{r['row']}")

        # Check 1 & 2: best/worst bid range AND clearing_yield within [best_bid, worst_bid]
        bi = row_bid_info[idx]
        cy, bb, wb = bi["cy"], bi["bb"], bi["wb"]
        wavg = _parse_number(r.get("_weighted_avg_yield", ""))

        if bi["bad_best"]:
            reasons.append((f"bad_bid_range: best_bid {bb:g} outside 0%..25%", yield_cell, "", ("best_bid",)))
        if bi["bad_worst"]:
            reasons.append((f"bad_bid_range: worst_bid {wb:g} outside 0%..25%", yield_cell, "", ("worst_bid",)))
        if bi["inverted"]:
            reasons.append(
                (f"bad_bid_range: best_bid {bb:g} > worst_bid {wb:g}", yield_cell, "", ("best_bid", "worst_bid"))
            )

        if bi["yield_outside"] and cy is not None and bb is not None and wb is not None:
            sug = ""
            if wavg is not None and bb - 1e-6 <= wavg <= wb + 1e-6:
                sug = f"{wavg:g}"
            elif bb > 0 and wb > 0:
                sug = f"{(bb + wb) / 2.0:.3f} (midpoint of {bb:g}..{wb:g})"
            reasons.append(
                (
                    f"yield_outside_bids: clearing_yield {cy:g} outside best..worst bid ({bb:g}..{wb:g})",
                    yield_cell,
                    sug,
                    ("clearing_yield",),
                )
            )

        # Check 3: Date inside file's financial year
        fy_bounds = _file_fy_bounds(r["source_file"])
        if fy_bounds is not None:
            fy_s, fy_e = fy_bounds
            if not (fy_s <= ad <= fy_e):
                sug_y = fy_s.year if ad.month >= 4 else fy_e.year
                try:
                    sug_d = ad.replace(year=sug_y).isoformat()
                except ValueError:
                    sug_d = f"{sug_y}-{ad.month:02d}-28"
                reasons.append(
                    (
                        f"date_outside_fy: auction_date {ad.isoformat()} outside file FY "
                        f"{fy_s.isoformat()}..{fy_e.isoformat()}",
                        date_cell,
                        sug_d,
                        ("auction_date",),
                    )
                )

        # Check 4: Date matches sheet month (within 7 days)
        exp_ym = _sheet_expected_month(r["sheet"], fy_bounds)
        if exp_ym is not None:
            exp_y, exp_m = exp_ym
            dist = _days_outside_month(ad, exp_y, exp_m)
            if dist > 7:
                sug_d = f"{exp_y}-{exp_m:02d}-{min(ad.day, calendar.monthrange(exp_y, exp_m)[1]):02d}"
                reasons.append(
                    (
                        f"date_sheet_month_mismatch: auction_date {ad.isoformat()} is {dist}d outside "
                        f"sheet '{r['sheet']}' ({exp_y}-{exp_m:02d})",
                        date_cell,
                        sug_d,
                        ("auction_date",),
                    )
                )

        # Helper for archive disagreements on clearing_yield: pick the candidate closest to neighbours
        dis_items = disagreement_items_by_key.get((r["auction_date"], r["bond"]), [])
        archive_yield_sug = ""
        if idx in neighbour_mid:
            ref_mid = neighbour_mid[idx]
            for fld, v_new, v_old in dis_items:
                if fld == "clearing_yield":
                    vn = _parse_number(v_new)
                    vo = _parse_number(v_old)
                    if vn is not None and vo is not None:
                        archive_yield_sug = v_old if abs(vo - ref_mid) < abs(vn - ref_mid) else v_new

        # Check 5: Yield jump vs neighbouring auctions of the same bond
        if idx in neighbour_flags:
            n_reason, n_sug = neighbour_flags[idx]
            if archive_yield_sug:
                n_sug = archive_yield_sug
            reasons.append((n_reason, yield_cell, n_sug, ("clearing_yield",)))

        # Check 6 (residual): any remaining non-zero amount < 1_000_000 that wasn't cleanly converted
        for fld in ("amount_offered", "amount_bid", "amount_allotted"):
            av = _parse_number(r[fld])
            if av is not None and 0 < av < 1_000_000:
                reasons.append((f"amount_unit_suspect: {fld}={av:g} is below R1,000,000", bond_cell, "", (fld,)))

        # Check 7: Coupon & maturity consistency per bond + swapped bond-name check (Part A3)
        b = r["bond"]
        cpn_norm = ""
        if r["coupon"]:
            cv = _parse_number(r["coupon"])
            if cv is None or cv <= 0.0 or cv > 25.0:
                reasons.append(
                    (
                        f"coupon_mismatch: coupon {r['coupon']} out of 0%..25% for {b}",
                        bond_cell,
                        modal_coupon.get(b, ""),
                        ("coupon",),
                    )
                )
            else:
                cpn_norm = f"{round(cv, 4):g}"
                if b in modal_coupon and _num_differs(r["coupon"], modal_coupon[b]):
                    reasons.append(
                        (
                            f"coupon_mismatch: coupon {r['coupon']} != modal {modal_coupon[b]} for {b}",
                            bond_cell,
                            modal_coupon[b],
                            ("coupon",),
                        )
                    )
        myr = ""
        if r["maturity"] and len(r["maturity"]) >= 4 and r["maturity"][:4].isdigit():
            myr = r["maturity"][:4]
            if b in modal_mat_yr and myr != modal_mat_yr[b]:
                reasons.append(
                    (
                        f"maturity_mismatch: maturity {r['maturity']} != modal year {modal_mat_yr[b]} for {b}",
                        bond_cell,
                        modal_mat_yr[b],
                        ("maturity",),
                    )
                )

        # Part A3: If coupon AND maturity both match a DIFFERENT bond's modal (coupon, mat_yr),
        # the bond name itself is suspect (e.g. R2038 with 2.25% coupon & 2038 maturity -> I2038).
        if cpn_norm and myr:
            own_pair = (modal_coupon.get(b, ""), modal_mat_yr.get(b, ""))
            if (cpn_norm, myr) != own_pair:
                other_bonds = [ob for ob in pair_to_bonds.get((cpn_norm, myr), []) if ob != b]
                if other_bonds:
                    sug_bond = "/".join(other_bonds)
                    reasons.append(
                        (
                            f"bond_name_suspect: coupon {cpn_norm}% and maturity {myr} match "
                            f"{sug_bond} (not {b})",
                            bond_cell,
                            sug_bond,
                            ("bond",),
                        )
                    )

        # Check 8: Amount allotted > amount bid
        n_all = _parse_number(r["amount_allotted"])
        n_bid = _parse_number(r["amount_bid"])
        if n_all is not None and n_bid is not None and n_all > n_bid + 1e-6:
            reasons.append(
                (
                    f"allotted_above_bid: amount_allotted ({r['amount_allotted']}) > amount_bid ({r['amount_bid']})",
                    bond_cell,
                    "",
                    ("amount_allotted", "amount_bid"),
                )
            )

        # Item 13a: Same-file duplicate (auction_date, bond)
        if same_file_counts[(r["source_file"], r["auction_date"], r["bond"])] > 1:
            reasons.append(
                (
                    f"duplicate_in_file: same (auction_date, bond) appears "
                    f"{same_file_counts[(r['source_file'], r['auction_date'], r['bond'])]} times in {r['source_file']}",
                    date_cell,
                    "",
                    ("auction_date", "bond"),
                )
            )

        # Item 13b + Part A3: Disagreement between 2010-13 archive and single-year file
        for fld, v_new, v_old in dis_items:
            sug = archive_yield_sug if fld == "clearing_yield" else ""
            reasons.append(
                (
                    f"archive_disagreement: disagrees with 2010-13 archive on {fld} ({v_new} vs {v_old})",
                    yield_cell if fld == "clearing_yield" else bond_cell,
                    sug,
                    (fld,),
                )
            )

        if reasons:
            r["quality"] = "suspect"
            notes = [rt for rt, _, _, _ in reasons]
            if idx in confirmed_large_move:
                notes.append(confirmed_large_move[idx])
            r["quality_reason"] = "; ".join(notes)
            sfields = sorted({f for _, _, _, flds in reasons for f in flds})
            r["suspect_fields"] = ",".join(sfields)
            for rt, scell, sug, _ in reasons:
                suspect_rows.append(
                    {
                        "auction_date": r["auction_date"],
                        "bond": r["bond"],
                        "source_file": r["source_file"],
                        "sheet": r["sheet"],
                        "row": r["row"],
                        "source_col": r.get("source_col", ""),
                        "source_cell": scell,
                        "reason": rt,
                        "suggested_value": sug,
                    }
                )
        else:
            r["quality"] = "ok"
            r["quality_reason"] = confirmed_large_move.get(idx, "")
            r["suspect_fields"] = ""

        clean_out.append(_public_row(r))

    disagreements.sort(key=lambda d: (d["auction_date"], d["bond"], d["field"]))
    return clean_out, suspect_rows, disagreements, unit_conversions


def load_existing_auctions(csv_path: Path) -> list[dict[str, str]]:
    if not csv_path.exists():
        return []
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or [])
        legacy_cols = AUCTION_COLUMNS[:11]
        prev_cols = AUCTION_COLUMNS[:14]
        if fields not in (AUCTION_COLUMNS, prev_cols, legacy_cols):
            raise TreasuryValidationError(
                f"Existing {csv_path} has unexpected columns {fields}; expected {AUCTION_COLUMNS}"
            )
        rows = []
        for r in reader:
            row_norm = {col: str(r.get(col, "")) for col in AUCTION_COLUMNS}
            if not row_norm["quality"]:
                row_norm["quality"] = "ok"
            rows.append(row_norm)
        return rows


def validate_auctions(
    new_rows: list[dict[str, Any]],
    existing_rows: list[dict[str, str]] | None = None,
    *,
    today: dt.date | None = None,
    accept_revisions: bool = False,
    keep_old_on_revision: bool = False,
) -> list[dict[str, str]]:
    """Validate all auction rows, run quality checks, and compare against existing committed data."""
    clean_rows, _, _, _, revisions = validate_auctions_detailed(
        new_rows,
        existing_rows,
        today=today,
        accept_revisions=accept_revisions,
        keep_old_on_revision=keep_old_on_revision,
    )
    if revisions and not accept_revisions and not keep_old_on_revision:
        shown = "\n".join(revisions[:30])
        extra = f"\n  ... and {len(revisions) - 30} more" if len(revisions) > 30 else ""
        raise TreasuryValidationError(
            f"Historical auction figures changed ({len(revisions)} field change(s)); "
            f"review old vs new values before accepting:\n{shown}{extra}"
        )
    return clean_rows


def validate_auctions_detailed(
    new_rows: list[dict[str, Any]],
    existing_rows: list[dict[str, str]] | None = None,
    *,
    today: dt.date | None = None,
    accept_revisions: bool = False,
    keep_old_on_revision: bool = False,
) -> tuple[
    list[dict[str, str]],
    list[dict[str, str]],
    list[dict[str, str]],
    list[dict[str, str]],
    list[str],
]:
    """Full validation returning (clean_rows, suspect_rows, archive_disagreements, unit_conversions, revisions)."""
    ref_today = today or dt.date.today()
    if not new_rows:
        raise TreasuryValidationError("Parsed 0 auction rows; refusing to overwrite data.")

    clean_rows, suspect_rows, disagreements, conversions = _deduplicate_and_quality_check(new_rows)

    errors: list[str] = []
    for r in clean_rows:
        loc = f"{r['source_file']} [{r['sheet']}] {r['auction_date']} {r['bond']}"
        try:
            ad = dt.date.fromisoformat(r["auction_date"])
        except ValueError:
            errors.append(f"{r['source_file']} [{r['sheet']}] row {r['row']}: bad date '{r['auction_date']}'")
            continue
        if ad > ref_today:
            errors.append(f"{loc}: auction_date {ad.isoformat()} is in the future (>{ref_today.isoformat()})")
        if r["clearing_yield"] != "":
            yv = _parse_number(r["clearing_yield"])
            if yv is None or yv < 0.0 or yv > 25.0:
                errors.append(f"{loc}: clearing_yield '{r['clearing_yield']}' outside 0% to 25%")
        if r["maturity"] != "":
            ms = r["maturity"]
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", ms):
                md = dt.date.fromisoformat(ms)
                if md < ad:
                    errors.append(f"{loc}: maturity {ms} is before auction date")
            elif re.fullmatch(r"\d{4}", ms):
                if int(ms) < ad.year:
                    errors.append(f"{loc}: maturity year {ms} is before auction year {ad.year}")

    if errors:
        preview = "\n  ".join(errors[:20])
        more = f"\n  ... and {len(errors) - 20} more" if len(errors) > 20 else ""
        raise TreasuryValidationError(f"Row validation failed ({len(errors)} error(s)):\n  {preview}{more}")

    revisions: list[str] = []
    if existing_rows:
        if len(clean_rows) < len(existing_rows):
            raise TreasuryValidationError(
                f"Fewer auctions than last time: got {len(clean_rows)}, previously had {len(existing_rows)}."
            )
        old_years = {r["auction_date"][:4] for r in existing_rows if len(r["auction_date"]) >= 4}
        new_years = {r["auction_date"][:4] for r in clean_rows if len(r["auction_date"]) >= 4}
        missing_years = sorted(old_years - new_years)
        if missing_years:
            raise TreasuryValidationError(
                f"Missing historical year(s) compared to previous dataset: {', '.join(missing_years)}"
            )

        # Match old vs new by full source key (or fallback if upgrading legacy CSV)
        has_sc = all(bool(r.get("source_col")) for r in existing_rows)
        if has_sc:
            key_fn = _row_identity
        else:
            def key_fn(r: dict[str, str]) -> tuple[str, str, str, str, str]:
                return (r["auction_date"], r["bond"], r["source_file"], r["sheet"], "")
        old_map = {key_fn(r): r for r in existing_rows}
        new_map = {key_fn(r): r for r in clean_rows}

        removed_keys = sorted(set(old_map) - set(new_map))
        if removed_keys and not accept_revisions:
            sample = ", ".join(f"{k[0]} {k[1]}" for k in removed_keys[:10])
            raise TreasuryValidationError(
                f"{len(removed_keys)} previously recorded auction(s) disappeared: {sample}"
            )

        compare_fields = ("coupon", "maturity", "amount_offered", "amount_bid", "amount_allotted", "clearing_yield")
        for key, old_r in sorted(old_map.items()):
            new_r = new_map.get(key)
            if new_r is None:
                continue
            row_changed = False
            for fld in compare_fields:
                if _num_differs(old_r.get(fld, ""), new_r.get(fld, "")):
                    row_changed = True
                    revisions.append(
                        f"  {key[0]} {key[1]} {fld}: old={old_r.get(fld, '')!r} -> new={new_r.get(fld, '')!r} "
                        f"({new_r['source_file']} [{new_r['sheet']}] col {new_r['source_col']})"
                    )
            if row_changed and keep_old_on_revision and not accept_revisions:
                # Item 14: preserve old figures for revised rows while keeping any brand-new auctions!
                for fld in compare_fields:
                    new_r[fld] = old_r.get(fld, "")

    return clean_rows, suspect_rows, disagreements, conversions, revisions


def _write_csv(path: Path, columns: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        writer = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_auctions_csv(path: Path, rows: list[dict[str, str]]) -> None:
    _write_csv(path, AUCTION_COLUMNS, rows)


def write_source_md(
    path: Path,
    *,
    page_urls: list[str],
    manifest: dict[str, dict[str, Any]],
    rows: list[dict[str, str]],
    suspect_rows: list[dict[str, str]],
    disagreements: list[dict[str, str]],
    conversions: list[dict[str, str]],
    today: dt.date,
) -> None:
    years = sorted({r["auction_date"][:4] for r in rows if len(r["auction_date"]) >= 4})
    yr_span = f"{years[0]} to {years[-1]}" if years else "none"
    latest_date = max((r["auction_date"] for r in rows), default="")
    age_days = (today - dt.date.fromisoformat(latest_date)).days if latest_date else None
    ok_n = sum(1 for r in rows if r.get("quality") == "ok")
    sus_n = sum(1 for r in rows if r.get("quality") == "suspect")

    reason_counts = Counter(sr["reason"].split(":", 1)[0] for sr in suspect_rows)

    lines = [
        "# South African National Treasury Bond Auction Data",
        "",
        "Source: National Treasury, Republic of South Africa",
        "",
        "No reuse terms were shown on the page when downloaded.",
        "",
        "## Source pages",
        "",
    ]
    for u in page_urls:
        lines.append(f"- {u}")
    latest_line = (
        f"- Latest auction: {latest_date} ({age_days} days old as of {today.isoformat()})"
        if latest_date
        else "- Latest auction: none"
    )
    lines += [
        "",
        "## Summary",
        "",
        f"- Files collected: {len(manifest)}",
        f"- Auctions parsed: {len(rows)} (`ok`: {ok_n}, `suspect`: {sus_n})",
        f"- Years covered: {yr_span} ({len(years)} calendar years)",
        latest_line,
        "",
        "## Quality check summary",
        "",
        "Original values from Treasury spreadsheets are kept untouched (never silently corrected), "
        "except for clear unit conversions where amounts were entered in R millions instead of ZAR "
        "(recorded below). Suspect rows are listed with source cells in `suspect_rows.csv` and left "
        "out of calculations by default.",
        "",
        "| Quality flag | Rows flagged |",
        "|---|---:|",
    ]
    for rk, rv in sorted(reason_counts.items()):
        lines.append(f"| `{rk}` | {rv} |")

    if conversions:
        lines += [
            "",
            f"## Recorded unit conversions (R millions -> ZAR: {len(conversions)} row(s))",
            "",
            "| Auction date | Bond | Source file | Sheet | Col | Offered (ZAR) | Bid (ZAR) | Allotted (ZAR) |",
            "|---|---|---|---|---|---:|---:|---:|",
        ]
        for cv in conversions:
            lines.append(
                f"| {cv['auction_date']} | {cv['bond']} | `{cv['source_file']}` | {cv['sheet']} | "
                f"{cv['source_col']} | {cv['amount_offered']} | {cv['amount_bid']} | {cv['amount_allotted']} |"
            )

    if disagreements:
        lines += [
            "",
            f"## Disagreements between 2010-13 archive and single-year files ({len(disagreements)} field(s))",
            "",
            "Full table in `archive_disagreements.csv`. "
            "The single-year file row is kept in `auctions.csv` and marked `suspect`.",
            "",
            "| Auction date | Bond | Field | Single-year value | 2010-13 archive value | Single-year file |",
            "|---|---|---|---|---|---|",
        ]
        for dg in disagreements:
            lines.append(
                f"| {dg['auction_date']} | {dg['bond']} | {dg['field']} | {dg['single_year_value']} | "
                f"{dg['archive_2010_13_value']} | `{dg['single_year_file']}` |"
            )

    lines += [
        "",
        "## Downloaded files",
        "",
        "| File | Category | Downloaded (UTC) | SHA-256 | Link |",
        "|---|---|---|---|---|",
    ]
    for fname in sorted(manifest):
        m = manifest[fname]
        cat = m.get("category", "")
        dl_at = m.get("downloaded_at", "")
        digest = m.get("sha256", "")
        url = m.get("url", "")
        lines.append(f"| `{fname}` | {cat} | {dl_at} | `{digest}` | [link]({url}) |")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def run_sync(
    data_dir: Path,
    *,
    offline_rebuild: bool = False,
    accept_revisions: bool = False,
    keep_old_on_revision: bool = False,
    today: dt.date | None = None,
    pause: float = REQUEST_PAUSE_SECONDS,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
    tries: int = REQUEST_MAX_TRIES,
) -> dict[str, Any]:
    ref_today = today or dt.date.today()
    raw_dir = data_dir / "raw"
    csv_path = data_dir / "auctions.csv"
    suspect_path = data_dir / "suspect_rows.csv"
    disagree_path = data_dir / "archive_disagreements.csv"
    manifest_path = data_dir / "manifest.json"
    source_md_path = data_dir / "SOURCE.md"

    existing_rows = load_existing_auctions(csv_path)
    existing_manifest: dict[str, dict[str, Any]] = {}
    if manifest_path.exists():
        existing_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory(prefix="treasury_stage_") as tmp_str:
        stage_raw = Path(tmp_str) / "raw"
        stage_raw.mkdir(parents=True, exist_ok=True)
        if raw_dir.exists():
            for existing_file in raw_dir.iterdir():
                if existing_file.is_file() and existing_file.suffix.lower() in (".xls", ".xlsx"):
                    shutil.copy2(existing_file, stage_raw / existing_file.name)

        new_manifest = dict(existing_manifest)
        downloaded_count = 0
        skipped_count = 0

        if offline_rebuild:
            page_urls = [
                HISTORICAL_RESULTS_URL,
                FIXED_RATE_URL,
                urllib.parse.urljoin(HISTORICAL_RESULTS_URL, "Inflation-linked%20bonds/"),
            ]
        else:
            page_urls, discovered = discover_links(pause=pause, timeout=timeout, tries=tries)
            for item in discovered:
                local_existing = stage_raw / item.filename
                prev_meta = existing_manifest.get(item.filename, {})

                need_download = True
                if local_existing.exists() and prev_meta.get("sha256") == sha256_file(local_existing):
                    time.sleep(pause)
                    try:
                        _, head_hdrs, _ = _http_request(
                            item.url, method="HEAD", timeout=timeout, tries=tries, pause=pause
                        )
                        remote_etag = head_hdrs.get("etag", "")
                        remote_lm = head_hdrs.get("last-modified", "")
                        remote_len = head_hdrs.get("content-length", "")
                        if remote_etag and prev_meta.get("etag") == remote_etag:
                            need_download = False
                        elif (
                            remote_lm
                            and remote_len
                            and prev_meta.get("last_modified") == remote_lm
                            and prev_meta.get("content_length") == remote_len
                        ):
                            need_download = False
                    except TreasuryFetchError:
                        need_download = True

                if not need_download:
                    skipped_count += 1
                    continue

                cond_hdrs: dict[str, str] = {}
                if local_existing.exists():
                    if prev_meta.get("etag"):
                        cond_hdrs["If-None-Match"] = prev_meta["etag"]
                    if prev_meta.get("last_modified"):
                        cond_hdrs["If-Modified-Since"] = prev_meta["last_modified"]

                time.sleep(pause)
                status, resp_hdrs, body = _http_request(
                    item.url, method="GET", headers=cond_hdrs, timeout=timeout, tries=tries, pause=pause
                )
                if status == 304 and local_existing.exists():
                    skipped_count += 1
                    continue

                validate_raw_bytes(item.filename, body)
                (stage_raw / item.filename).write_bytes(body)
                downloaded_count += 1
                new_manifest[item.filename] = {
                    "url": item.url,
                    "category": item.category,
                    "page_url": item.page_url,
                    "sha256": sha256_bytes(body),
                    "etag": resp_hdrs.get("etag", ""),
                    "last_modified": resp_hdrs.get("last-modified", ""),
                    "content_length": resp_hdrs.get("content-length", str(len(body))),
                    "downloaded_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
                }

        staged_files = sorted(
            p for p in stage_raw.iterdir() if p.is_file() and p.suffix.lower() in (".xls", ".xlsx")
        )
        if not staged_files:
            raise TreasuryValidationError("No spreadsheet files staged in raw directory.")

        all_rows: list[dict[str, Any]] = []
        for fpath in staged_files:
            all_rows.extend(parse_workbook(fpath))

        clean_rows, suspect_rows, disagreements, conversions, revisions = validate_auctions_detailed(
            all_rows,
            existing_rows,
            today=ref_today,
            accept_revisions=accept_revisions,
            keep_old_on_revision=keep_old_on_revision,
        )

        if revisions and not accept_revisions and not keep_old_on_revision:
            shown = "\n".join(revisions[:30])
            extra = f"\n  ... and {len(revisions) - 30} more" if len(revisions) > 30 else ""
            raise TreasuryValidationError(
                f"Historical auction figures changed ({len(revisions)} field change(s)); "
                f"review old vs new values before accepting:\n{shown}{extra}"
            )

        raw_dir.mkdir(parents=True, exist_ok=True)
        for fpath in staged_files:
            target = raw_dir / fpath.name
            if not target.exists() or sha256_file(target) != sha256_file(fpath):
                # If keeping old figures on revision, do not overwrite raw file for revised history until accepted
                if not (revisions and keep_old_on_revision and not accept_revisions and target.exists()):
                    shutil.copy2(fpath, target)
            if fpath.name not in new_manifest:
                new_manifest[fpath.name] = {
                    "url": "",
                    "category": "inflation-linked" if "inflation" in fpath.name.lower() else "fixed-rate",
                    "page_url": "",
                    "sha256": sha256_file(fpath),
                    "downloaded_at": ref_today.isoformat(),
                }

        write_auctions_csv(csv_path, clean_rows)
        _write_csv(suspect_path, SUSPECT_COLUMNS, suspect_rows)
        _write_csv(disagree_path, DISAGREEMENT_COLUMNS, disagreements)
        manifest_path.write_text(
            json.dumps(dict(sorted(new_manifest.items())), indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        write_source_md(
            source_md_path,
            page_urls=page_urls,
            manifest=new_manifest,
            rows=clean_rows,
            suspect_rows=suspect_rows,
            disagreements=disagreements,
            conversions=conversions,
            today=ref_today,
        )

        years = sorted({r["auction_date"][:4] for r in clean_rows})
        latest_auction = max((r["auction_date"] for r in clean_rows), default="")
        age_days = (ref_today - dt.date.fromisoformat(latest_auction)).days if latest_auction else 0
        ok_n = sum(1 for r in clean_rows if r["quality"] == "ok")
        sus_n = sum(1 for r in clean_rows if r["quality"] == "suspect")
        reason_counts = dict(sorted(Counter(sr["reason"].split(":", 1)[0] for sr in suspect_rows).items()))

        return {
            "files": len(staged_files),
            "downloaded": downloaded_count,
            "skipped": skipped_count,
            "auctions": len(clean_rows),
            "ok_rows": ok_n,
            "suspect_rows": sus_n,
            "reason_counts": reason_counts,
            "archive_disagreements": len(disagreements),
            "unit_conversions": len(conversions),
            "years": years,
            "latest_auction": latest_auction,
            "age_days": age_days,
            "is_stale": age_days > STALE_AFTER_DAYS,
            "revisions": revisions,
        }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--data-dir",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "data" / "treasury",
        help="Directory holding raw/, auctions.csv, suspect_rows.csv, manifest.json, and SOURCE.md",
    )
    ap.add_argument(
        "--offline-rebuild",
        action="store_true",
        help="Rebuild and validate from committed raw/ files only",
    )
    ap.add_argument(
        "--accept-revisions",
        action="store_true",
        help="Accept reviewed changes to historical auction figures",
    )
    ap.add_argument(
        "--keep-old-on-revision",
        action="store_true",
        help="On a historical revision, keep old figures, still save brand-new auctions, and report revisions",
    )
    ap.add_argument(
        "--status-json",
        type=Path,
        default=None,
        help="Optional path to write machine-readable sync status (freshness + revisions) for CI",
    )
    ap.add_argument(
        "--pause",
        type=float,
        default=REQUEST_PAUSE_SECONDS,
        help="Seconds to pause between HTTP requests",
    )
    args = ap.parse_args(argv)

    try:
        summary = run_sync(
            args.data_dir,
            offline_rebuild=args.offline_rebuild,
            accept_revisions=args.accept_revisions,
            keep_old_on_revision=args.keep_old_on_revision,
            pause=args.pause,
        )
    except (TreasuryFetchError, TreasuryValidationError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.status_json is not None:
        args.status_json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")

    yr_str = f"{summary['years'][0]}..{summary['years'][-1]}" if summary["years"] else "none"
    print(
        f"OK: {summary['files']} files ({summary['downloaded']} downloaded, "
        f"{summary['skipped']} unchanged), {summary['auctions']} auctions "
        f"(ok={summary['ok_rows']}, suspect={summary['suspect_rows']}) "
        f"across {len(summary['years'])} years ({yr_str}); "
        f"latest={summary['latest_auction']} ({summary['age_days']}d old)."
    )
    if summary["revisions"]:
        print(f"REVISIONS PRESERVED ({len(summary['revisions'])} field change(s)) — review required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
