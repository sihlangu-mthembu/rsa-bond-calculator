"""Shared analyst review page for RisCura tools (Python standard library only).

Copy this file unchanged into each tool package. A drift test in each repo checks its SHA-256
against the approved version so copies never diverge.

Produces:
  - review.md   (plain-English review page for a busy analyst)
  - review.json (structured twin for downstream tools)
  - optional 'Review' first sheet in openpyxl workbooks (matching every section of review.md)

Strict rules enforced in code:
  1. Verdict is READY, READY AFTER REVIEW, or DO NOT USE.
  2. Zero planted-error self-checks (0 of 0) OR any failed self-check forces DO NOT USE.
     Human acceptance can never override DO NOT USE.
  3. Any section labelled 'Not checked' prevents a plain READY verdict.
  4. Accepted items are named explicitly in the verdict ('with N item(s) accepted by a person').
  5. Unknown rand-at-stake ranks FIRST within its priority ('Unknown' may be the biggest).
  6. evidence_hash hashes canonical exact underlying facts (never days_open, row numbers,
     file names, or rounded display text).
  7. decisions.csv supports UTF-8 with BOM, semicolon delimiters, and Windows-1252 names
     (e.g. Zoë); rejects missing evidence_hash, blank/invalid/future dates, or blank name/reason.
  8. Audit trail records relative file paths only (never full paths or user names).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import random
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

ALLOWED_TRUST = ("Proven", "Traced", "Estimate", "Judgement", "Not checked")
TRUST_GUIDANCE = {
    "Proven": "Spot-check one",
    "Traced": "Check the source is the right version",
    "Estimate": "Read the assumption. Do not quote it without the range",
    "Judgement": "Read all of it",
    "Not checked": "Check by hand, or leave it out",
}
PRIORITY_RANK = {"High": 0, "Medium": 1, "Low": 2}
ALLOWED_DECISIONS = ("accept", "reject", "fix")
MAX_QUEUE_SHOWN = 10


def self_sha256() -> str:
    """Return the LF-normalised SHA-256 of this module for cross-repo drift tests."""
    raw = Path(__file__).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()


def fmt_rand(amount: float | None, suffix: str = "") -> str:
    """Plain South African Rand string for analyst review tables."""
    if amount is None or (isinstance(amount, float) and not math.isfinite(amount)):
        return "Unknown"
    val = abs(float(amount))
    sign = "-" if amount < 0 else ""
    if val >= 1e9:
        body = f"{sign}R{val / 1e9:,.2f}bn"
    elif val >= 1e6:
        body = f"{sign}R{val / 1e6:,.1f}m"
    else:
        body = f"{sign}R{val:,.0f}"
    return f"{body} {suffix}".strip() if suffix else body


def _canonicalize(obj: Any) -> Any:
    """Normalise values into deterministic JSON-safe primitives preserving exact numeric equality.

    Equal numbers (e.g. ``1``, ``1.0``, ``Decimal("1.00")``, ``0``, ``-0.0``) always produce the
    same canonical representation, while any real difference (however small) hashes differently.
    """
    if obj is None or isinstance(obj, bool):
        return obj
    if isinstance(obj, int):
        return f"num:{obj}"
    if isinstance(obj, float):
        if math.isnan(obj):
            return "NaN"
        if math.isinf(obj):
            return "Inf" if obj > 0 else "-Inf"
        if obj == 0.0:
            return "num:0"
        if obj.is_integer():
            return f"num:{int(obj)}"
        d = Decimal(repr(float(obj))).normalize()
        return f"num:{d}"
    if isinstance(obj, Decimal):
        if obj.is_nan():
            return "NaN"
        if obj.is_infinite():
            return "Inf" if obj > 0 else "-Inf"
        if obj == 0:
            return "num:0"
        if obj == obj.to_integral_value():
            return f"num:{int(obj)}"
        return f"num:{obj.normalize()}"
    if isinstance(obj, str):
        return obj.strip()
    if isinstance(obj, dict):
        return {str(k): _canonicalize(v) for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))}
    if isinstance(obj, (list, tuple)):
        return [_canonicalize(v) for v in obj]
    return str(obj)


def make_evidence_hash(
    item_id: str,
    why_flagged: str = "",
    at_stake: str = "",
    evidence: str = "",
    *,
    evidence_facts: Any = None,
) -> str:
    """Deterministic short SHA-256 tying a human decision to the exact underlying facts.

    When ``evidence_facts`` is supplied, hashes ONLY ``item_id`` and the exact canonical
    underlying facts (ignoring days open, CSV row numbers, file names, and rounded prose).
    """
    if evidence_facts is not None:
        payload = json.dumps(
            [item_id.strip(), _canonicalize(evidence_facts)],
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    else:
        payload = json.dumps(
            [item_id.strip(), why_flagged.strip(), at_stake.strip(), evidence.strip()],
            ensure_ascii=False,
        ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def trust_label(check_ran: bool, kind: str) -> str:
    """Set a trust label programmatically from whether the check actually ran."""
    if not check_ran:
        return "Not checked"
    if kind not in ALLOWED_TRUST:
        raise ValueError(f"Trust label must be one of {ALLOWED_TRUST}, got {kind!r}")
    return kind


def _safe_relative_path(path: str | Path) -> str:
    """Return a clean relative path (folder/file) that never exposes full local paths or user names."""
    p = Path(path)
    try:
        resolved = p.resolve()
        cwd = Path.cwd().resolve()
        rel = resolved.relative_to(cwd)
        return rel.as_posix()
    except Exception:
        pass
    parts = [part for part in p.parts if part not in ("\\", "/")]
    if len(parts) >= 2:
        parent = parts[-2]
        # Avoid leaking home/drive roots or user names
        if parent.lower() not in ("users", "home", "c:", "d:") and not parent.endswith(":"):
            return f"{parent}/{parts[-1]}"
    return p.name


def file_info(role: str, path: str | Path, *, count_csv_rows: bool = True) -> InputFile:
    """Record an input file's relative path, SHA-256, and data row count for the audit trail."""
    p = Path(path)
    data = p.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    rows: int | None = None
    if count_csv_rows and p.suffix.lower() == ".csv":
        lines = [ln for ln in data.decode("utf-8", errors="replace").splitlines() if ln.strip()]
        rows = max(0, len(lines) - 1)
    return InputFile(role=role, path=_safe_relative_path(p), sha256=digest, rows=rows)


def git_commit(repo_hint: str | Path | None = None) -> str:
    """Return the short git commit SHA, or 'unknown' if outside a git repo."""
    cwd = str(Path(repo_hint).resolve()) if repo_hint else str(Path(__file__).resolve().parent)
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=cwd,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        return out.strip() or "unknown"
    except Exception:
        return "unknown"


@dataclass
class ReviewItem:
    item_id: str
    priority: str                      # High | Medium | Low
    item: str
    why_flagged: str
    at_stake: str
    evidence: str
    what_to_check: str
    what_would_clear: str
    who: str
    rand_at_stake: float | None = None
    evidence_facts: Any = None
    evidence_hash: str = ""
    decision_status: str = ""
    decision_by: str = ""
    decision_reason: str = ""
    decision_date: str = ""
    decision_history: list[dict[str, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.priority not in PRIORITY_RANK:
            raise ValueError(f"priority must be High, Medium or Low, got {self.priority!r}")
        if not self.item_id or not self.item_id.strip():
            raise ValueError("item_id must be non-empty")
        if self.rand_at_stake is not None and isinstance(self.rand_at_stake, float) and not math.isfinite(self.rand_at_stake):
            self.rand_at_stake = None
        if not self.evidence_hash:
            self.evidence_hash = make_evidence_hash(
                self.item_id,
                self.why_flagged,
                self.at_stake,
                self.evidence,
                evidence_facts=self.evidence_facts,
            )


@dataclass
class TrustSection:
    section: str
    label: str
    basis: str
    what_to_do: str = ""

    def __post_init__(self) -> None:
        if self.label not in ALLOWED_TRUST:
            raise ValueError(f"label must be one of {ALLOWED_TRUST}, got {self.label!r}")
        if not self.what_to_do:
            self.what_to_do = TRUST_GUIDANCE[self.label]


@dataclass
class RowAdjustment:
    kind: str                          # dropped | changed
    source: str
    detail: str

    def __post_init__(self) -> None:
        if self.kind not in ("dropped", "changed"):
            raise ValueError(f"RowAdjustment.kind must be 'dropped' or 'changed', got {self.kind!r}")


@dataclass
class Funnel:
    received: int
    checked: int
    cleared: int
    flagged: int
    dropped: int = 0
    changed: int = 0
    adjustments: list[RowAdjustment] = field(default_factory=list)

    def __post_init__(self) -> None:
        for name, v in (
            ("received", self.received),
            ("checked", self.checked),
            ("cleared", self.cleared),
            ("flagged", self.flagged),
            ("dropped", self.dropped),
            ("changed", self.changed),
        ):
            if v < 0:
                raise ValueError(f"Funnel.{name} cannot be negative, got {v}")
        if self.received != self.checked + self.dropped:
            raise ValueError(
                f"Funnel does not add up: received ({self.received}) != checked ({self.checked}) + dropped ({self.dropped})"
            )
        if self.checked != self.cleared + self.flagged:
            raise ValueError(
                f"Funnel does not add up: checked ({self.checked}) != cleared ({self.cleared}) + flagged ({self.flagged})"
            )


@dataclass
class SpotCheck:
    item: str
    result: str
    working: str


@dataclass
class InputFile:
    role: str
    path: str
    sha256: str
    rows: int | None = None


@dataclass
class CanaryResult:
    name: str
    expected: str
    caught: bool
    detail: str = ""


@dataclass
class ReviewPage:
    tool: str
    title: str
    as_of: str
    run_id: str
    run_time: str
    tool_version: str
    git_commit: str
    items: list[ReviewItem]
    accepted_items: list[ReviewItem]
    invalid_decisions: list[str]
    trust: list[TrustSection]
    cannot_see: list[str]
    funnel: Funnel
    spot_checks: list[SpotCheck]
    spot_seed: int
    inputs: list[InputFile]
    settings: dict[str, Any]
    canaries: list[CanaryResult]
    extra_sections: list[tuple[str, str]] = field(default_factory=list)
    fatal_reason: str = ""
    decisions_warning: str = ""
    verdict: str = ""
    verdict_reason: str = ""

    def __post_init__(self) -> None:
        if not self.canaries:
            self.verdict = "DO NOT USE"
            self.verdict_reason = "No planted-error self-checks ran (0 of 0); controls are unverified"
            return

        failed_canaries = [c for c in self.canaries if not c.caught]
        if failed_canaries:
            names = ", ".join(c.name for c in failed_canaries[:3])
            self.verdict = "DO NOT USE"
            self.verdict_reason = (
                f"Planted-error self-check missed {len(failed_canaries)} of {len(self.canaries)} "
                f"planted error(s): {names}"
            )
            return

        if self.fatal_reason:
            self.verdict = "DO NOT USE"
            self.verdict_reason = self.fatal_reason
            return

        unchecked = [t.section for t in self.trust if t.label == "Not checked"]

        if self.items:
            high_n = sum(1 for i in self.items if i.priority == "High")
            self.verdict = "READY AFTER REVIEW"
            parts = [f"{len(self.items)} item(s) need analyst review"]
            if high_n:
                parts[0] += f" ({high_n} high priority)"
            if self.accepted_items:
                parts.append(f"{len(self.accepted_items)} item(s) accepted by a person")
            if unchecked:
                parts.append(f"section(s) not checked: {', '.join(unchecked)}")
            self.verdict_reason = "; ".join(parts)
            return

        if unchecked:
            self.verdict = "READY AFTER REVIEW"
            parts = [f"Not all checks ran — section(s) not checked: {', '.join(unchecked)}"]
            if self.accepted_items:
                acc_names = ", ".join(it.item for it in self.accepted_items[:5])
                more = f" (+{len(self.accepted_items) - 5} more)" if len(self.accepted_items) > 5 else ""
                parts.append(f"{len(self.accepted_items)} item(s) accepted by a person: {acc_names}{more}")
            self.verdict_reason = "; ".join(parts)
            return

        if self.accepted_items:
            acc_names = ", ".join(it.item for it in self.accepted_items[:5])
            more = f" (+{len(self.accepted_items) - 5} more)" if len(self.accepted_items) > 5 else ""
            self.verdict = "READY"
            self.verdict_reason = (
                f"with {len(self.accepted_items)} item(s) accepted by a person: {acc_names}{more}"
            )
            return

        self.verdict = "READY"
        self.verdict_reason = (
            f"All checks ran cleanly; 0 open items; all {len(self.canaries)} planted errors caught"
        )


def rank_items(items: list[ReviewItem]) -> list[ReviewItem]:
    """Sort by priority (High > Medium > Low), then UNKNOWN rand_at_stake FIRST, then largest rand descending."""
    def _key(it: ReviewItem) -> tuple[int, int, float, str]:
        unknown_first = 0 if it.rand_at_stake is None else 1
        mag = -abs(float(it.rand_at_stake)) if it.rand_at_stake is not None else 0.0
        return (PRIORITY_RANK[it.priority], unknown_first, mag, it.item_id)
    return sorted(items, key=_key)


def _decode_csv_bytes(raw: bytes) -> str:
    """Decode Excel-saved CSVs cleanly: UTF-8 with optional BOM first, then Windows-1252."""
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _detect_delimiter(text: str) -> str:
    """Detect comma vs semicolon delimiter (South African Windows Excel defaults to ';')."""
    for line in text.splitlines():
        s = line.strip()
        if s:
            return ";" if s.count(";") > s.count(",") else ","
    return ","


def _parse_decision_date(raw: str) -> date | None:
    s = raw.strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def apply_decisions(
    items: list[ReviewItem],
    decisions_path: str | Path | None,
    *,
    reference_date: date | None = None,
) -> tuple[list[ReviewItem], list[ReviewItem], list[str], str]:
    """Apply analyst decisions from decisions.csv.

    Returns (open_items, accepted_items, invalid_decisions, decisions_warning).
    - Reads UTF-8 BOM, semicolon-delimited, and Windows-1252 Excel CSVs cleanly.
    - Rejects any row missing item_id, valid decision verb, name, reason, evidence_hash,
      or with a blank/invalid/future date.
    - Ties every acceptance strictly to evidence_hash; if evidence changes, the acceptance
      expires and the item returns to open_items marked 'changed since accepted'.
    - Never writes back to decisions.csv.
    """
    if decisions_path is None:
        return rank_items(items), [], [], ""
    dpath = Path(decisions_path)
    if not dpath.exists():
        return rank_items(items), [], [], ""

    today_ref = reference_date or date.today()
    text = _decode_csv_bytes(dpath.read_bytes())
    delim = _detect_delimiter(text)

    rows_by_id: dict[str, list[dict[str, Any]]] = {}
    refused_by_id: dict[str, list[dict[str, Any]]] = {}
    invalid: list[str] = []
    total_data_rows = 0

    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delim)
    for idx, raw in enumerate(reader, start=2):
        row = {
            str(k).lstrip("\ufeff").strip().lower(): (str(v).strip() if v is not None else "")
            for k, v in raw.items()
            if k is not None
        }
        if not any(row.values()):
            continue
        total_data_rows += 1
        item_id = row.get("item_id", "")
        decision = row.get("decision", "").lower()
        reason = row.get("reason", "")
        name = row.get("name", "")
        dt_str = row.get("date", "")
        ev_hash = row.get("evidence_hash", "")

        if not item_id:
            invalid.append(f"decisions.csv row {idx}: missing item_id")
            continue
        parsed_dt = _parse_decision_date(dt_str)
        if decision not in ALLOWED_DECISIONS:
            why = f"decision {decision!r} must be one of accept, reject, fix"
            invalid.append(f"decisions.csv row {idx} ({item_id}): {why}")
            refused_by_id.setdefault(item_id, []).append({"parsed_date": parsed_dt, "why": why})
            continue
        if not name or not reason:
            missing = [k for k, v in (("name", name), ("reason", reason)) if not v]
            why = f"{' and '.join(missing)} is blank"
            invalid.append(f"decisions.csv row {idx} ({item_id}): rejected because {why}")
            refused_by_id.setdefault(item_id, []).append({"parsed_date": parsed_dt, "why": why})
            continue
        if not ev_hash:
            why = "evidence_hash is missing — copy the hash from review.md"
            invalid.append(f"decisions.csv row {idx} ({item_id}): rejected because {why}")
            refused_by_id.setdefault(item_id, []).append({"parsed_date": parsed_dt, "why": why})
            continue
        if parsed_dt is None:
            why = f"date {dt_str!r} is blank or invalid (use YYYY-MM-DD)"
            invalid.append(f"decisions.csv row {idx} ({item_id}): rejected because {why}")
            refused_by_id.setdefault(item_id, []).append({"parsed_date": None, "why": why})
            continue
        if parsed_dt > today_ref:
            why = f"date {parsed_dt.isoformat()} is in the future"
            invalid.append(f"decisions.csv row {idx} ({item_id}): rejected because {why}")
            refused_by_id.setdefault(item_id, []).append({"parsed_date": parsed_dt, "why": why})
            continue

        rows_by_id.setdefault(item_id, []).append({
            "row_num": idx,
            "decision": decision,
            "reason": reason,
            "name": name,
            "date": parsed_dt.isoformat(),
            "parsed_date": parsed_dt,
            "evidence_hash": ev_hash,
        })

    known_ids = {it.item_id for it in items}
    for unknown_id, recs in sorted(rows_by_id.items()):
        if unknown_id not in known_ids:
            for r in recs:
                invalid.append(
                    f"decisions.csv row {r['row_num']} ({unknown_id}): not used: no open item with this id"
                )

    used_count = sum(len(recs) for uid, recs in rows_by_id.items() if uid in known_ids)

    warning = ""
    if total_data_rows > 0 and used_count == 0:
        warning = (
            f"Warning: {dpath.name} contained {total_data_rows} row(s), but none could be used "
            f"({len(invalid)} rejected or unmatched; check item_id, delimiter, column headers, evidence_hash, and date)."
        )

    open_items: list[ReviewItem] = []
    accepted: list[ReviewItem] = []

    for it in items:
        recs = rows_by_id.get(it.item_id)
        if not recs:
            open_items.append(it)
            continue

        # Sort full decision history chronologically (by date, then row order)
        ordered = sorted(recs, key=lambda r: (r["parsed_date"], r["row_num"]))
        it.decision_history = [
            {
                "date": r["date"],
                "decision": r["decision"],
                "name": r["name"],
                "reason": r["reason"],
                "evidence_hash": r["evidence_hash"],
            }
            for r in ordered
        ]

        # Latest date always wins, regardless of row order in decisions.csv
        max_dt = max(r["parsed_date"] for r in ordered)
        latest_on_date = [r for r in ordered if r["parsed_date"] == max_dt]
        distinct_decs = sorted({r["decision"] for r in latest_on_date})

        if len(distinct_decs) > 1:
            # Same date with conflicting decisions: use neither, leave open and explain why
            it.decision_status = "conflict"
            it.decision_by = ", ".join(r["name"] for r in latest_on_date)
            it.decision_date = max_dt.isoformat()
            it.decision_reason = (
                f"conflicting decisions on {max_dt.isoformat()} ({', '.join(distinct_decs)}); neither used"
            )
            it.why_flagged = (
                f"[CONFLICTING DECISIONS on {max_dt.isoformat()}: {', '.join(distinct_decs)} — "
                f"neither used; resolve in decisions.csv] {it.why_flagged}"
            )
            open_items.append(it)
            continue

        rec = latest_on_date[-1]
        dec = rec["decision"]
        if dec == "accept":
            blocking = [
                rf for rf in refused_by_id.get(it.item_id, [])
                if rf["parsed_date"] is None or rf["parsed_date"] >= rec["parsed_date"]
            ]
            if blocking:
                why_joined = "; ".join(rf["why"] for rf in blocking)
                it.decision_status = "reopened"
                it.decision_by = rec["name"]
                it.decision_date = rec["date"]
                it.decision_reason = f"a later decision could not be read: {why_joined}"
                it.why_flagged = f"[a later decision could not be read: {why_joined}] {it.why_flagged}"
                open_items.append(it)
            elif rec["evidence_hash"] == it.evidence_hash:
                it.decision_status = "accepted"
                it.decision_by = rec["name"]
                it.decision_reason = rec["reason"]
                it.decision_date = rec["date"]
                accepted.append(it)
            else:
                it.decision_status = "changed since accepted"
                it.decision_by = rec["name"]
                it.decision_reason = rec["reason"]
                it.decision_date = rec["date"]
                it.why_flagged = (
                    f"[CHANGED SINCE ACCEPTED by {rec['name']} on {rec['date'] or 'unknown date'}] "
                    f"{it.why_flagged}"
                )
                open_items.append(it)
        else:
            it.decision_status = dec
            it.decision_by = rec["name"]
            it.decision_reason = rec["reason"]
            it.decision_date = rec["date"]
            open_items.append(it)

    return rank_items(open_items), rank_items(accepted), invalid, warning


def pick_spot_checks(candidates: list[SpotCheck], seed: int, count: int = 3) -> list[SpotCheck]:
    """Deterministically sample up to ``count`` cleared items for manual spot-checking."""
    if not candidates or count <= 0:
        return []
    ordered = sorted(candidates, key=lambda c: (c.item, c.result))
    rng = random.Random(seed)
    k = min(count, len(ordered))
    return rng.sample(ordered, k)


def build_page(
    *,
    tool: str,
    title: str,
    as_of: str,
    tool_version: str,
    items: list[ReviewItem],
    trust: list[TrustSection],
    cannot_see: list[str],
    funnel: Funnel,
    cleared_candidates: list[SpotCheck],
    inputs: list[InputFile],
    settings: dict[str, Any],
    canaries: list[CanaryResult],
    decisions_path: str | Path | None = None,
    spot_seed: int | None = None,
    repo_hint: str | Path | None = None,
    extra_sections: list[tuple[str, str]] | None = None,
    fatal_reason: str = "",
    reference_date: date | None = None,
) -> ReviewPage:
    now = datetime.now(timezone.utc)
    run_id = now.strftime("%Y%m%dT%H%M%SZ")
    seed = spot_seed if spot_seed is not None else int(hashlib.sha256(f"{tool}:{as_of}".encode()).hexdigest()[:8], 16)
    open_items, accepted_items, invalid, dec_warning = apply_decisions(
        items, decisions_path, reference_date=reference_date
    )
    spots = pick_spot_checks(cleared_candidates, seed=seed, count=3)
    return ReviewPage(
        tool=tool,
        title=title,
        as_of=as_of,
        run_id=run_id,
        run_time=now.isoformat(timespec="seconds"),
        tool_version=tool_version,
        git_commit=git_commit(repo_hint),
        items=open_items,
        accepted_items=accepted_items,
        invalid_decisions=invalid,
        trust=trust,
        cannot_see=cannot_see,
        funnel=funnel,
        spot_checks=spots,
        spot_seed=seed,
        inputs=inputs,
        settings=settings,
        canaries=canaries,
        extra_sections=list(extra_sections or ()),
        fatal_reason=fatal_reason,
        decisions_warning=dec_warning,
    )


def _md_cell(text: Any) -> str:
    return str(text).replace("|", "/").replace("\n", " ").strip()


def render_markdown(page: ReviewPage) -> str:
    lines: list[str] = []
    # 1. Verdict, one line
    lines.append(f"# Review: {page.title}")
    lines.append("")
    lines.append(f"**Verdict: {page.verdict}** — {page.verdict_reason} (as of {page.as_of}).")
    lines.append("")
    if page.decisions_warning:
        lines.append(f"> **{page.decisions_warning}**")
        lines.append("")

    # 2. Check these first
    lines.append("## Check these first")
    lines.append("")
    if not page.items:
        lines.append("No open items to review.")
    else:
        shown = page.items[:MAX_QUEUE_SHOWN]
        if len(page.items) > MAX_QUEUE_SHOWN:
            lines.append(
                f"Showing the top {MAX_QUEUE_SHOWN} of {len(page.items)} open items, ranked by priority and rand at stake "
                f"(unknown amounts ranked first within each priority). The full list is in `review.json`."
            )
            lines.append("")
        lines.append("| Priority | Item | Why flagged | At stake | Evidence | What to check | What would clear it | Who |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for it in shown:
            why = it.why_flagged
            if it.decision_status in ("reject", "fix"):
                why = f"[{it.decision_status.upper()} by {it.decision_by}: {it.decision_reason}] {why}"
            lines.append(
                f"| {_md_cell(it.priority)} | {_md_cell(it.item)} | {_md_cell(why)} | "
                f"{_md_cell(it.at_stake)} | {_md_cell(it.evidence)} | {_md_cell(it.what_to_check)} | "
                f"{_md_cell(it.what_would_clear)} | {_md_cell(it.who)} |"
            )
        lines.append("")
        lines.append("To record a decision, add a row to `decisions.csv` (`item_id,decision,reason,name,date,evidence_hash`):")
        for it in shown:
            lines.append(f"- `{it.item_id}` (evidence hash `{it.evidence_hash}`)")

    if page.accepted_items:
        lines.append("")
        lines.append("### Accepted by a person")
        lines.append("")
        lines.append("| Item | Item ID | Accepted by | Date | Reason | Evidence hash |")
        lines.append("|---|---|---|---|---|---|")
        for it in page.accepted_items:
            lines.append(
                f"| {_md_cell(it.item)} | `{_md_cell(it.item_id)}` | {_md_cell(it.decision_by)} | "
                f"{_md_cell(it.decision_date)} | {_md_cell(it.decision_reason)} | `{it.evidence_hash}` |"
            )

    history_items = [it for it in (*page.items, *page.accepted_items) if it.decision_history]
    if history_items:
        lines.append("")
        lines.append("### Decision history")
        lines.append("")
        lines.append("| Item | Item ID | Date | Decision | By | Reason | Evidence hash |")
        lines.append("|---|---|---|---|---|---|---|")
        for it in history_items:
            for h in it.decision_history:
                lines.append(
                    f"| {_md_cell(it.item)} | `{_md_cell(it.item_id)}` | {_md_cell(h['date'])} | "
                    f"{_md_cell(h['decision'])} | {_md_cell(h['name'])} | {_md_cell(h['reason'])} | "
                    f"`{_md_cell(h['evidence_hash'])}` |"
                )

    if page.invalid_decisions:
        lines.append("")
        lines.append("### Decisions rejected or not used")
        lines.append("")
        for msg in page.invalid_decisions:
            lines.append(f"- {msg}")

    for heading, body in page.extra_sections:
        lines.append("")
        lines.append(f"## {heading}")
        lines.append("")
        lines.append(body.rstrip())

    # 3. How far to trust each part
    lines.append("")
    lines.append("## How far to trust each part")
    lines.append("")
    lines.append("| Section | Label | What to do | Basis |")
    lines.append("|---|---|---|---|")
    for t in page.trust:
        lines.append(
            f"| {_md_cell(t.section)} | **{_md_cell(t.label)}** | {_md_cell(t.what_to_do)} | {_md_cell(t.basis)} |"
        )

    # 4. What this tool cannot see
    lines.append("")
    lines.append("## What this tool cannot see")
    lines.append("")
    for bullet in page.cannot_see:
        lines.append(f"- {bullet}")

    # 5. The funnel
    f = page.funnel
    lines.append("")
    lines.append("## The funnel")
    lines.append("")
    lines.append("| Received | Checked | Cleared | Flagged | Dropped | Changed |")
    lines.append("|---:|---:|---:|---:|---:|---:|")
    lines.append(f"| {f.received} | {f.checked} | {f.cleared} | {f.flagged} | {f.dropped} | {f.changed} |")
    lines.append("")
    lines.append(
        f"Check: received ({f.received}) = checked ({f.checked}) + dropped ({f.dropped}); "
        f"checked ({f.checked}) = cleared ({f.cleared}) + flagged ({f.flagged})."
    )
    if f.adjustments:
        lines.append("")
        lines.append("Dropped or changed rows:")
        for adj in f.adjustments[:25]:
            lines.append(f"- **{adj.kind}** ({adj.source}): {adj.detail}")
        if len(f.adjustments) > 25:
            lines.append(f"- ... and {len(f.adjustments) - 25} more (see `review.json`).")

    # 6. Spot-check
    lines.append("")
    lines.append(f"## Spot-check (seed {page.spot_seed})")
    lines.append("")
    if not page.spot_checks:
        lines.append("No cleared items were available to spot-check.")
    else:
        for sc in page.spot_checks:
            lines.append(f"- **{sc.item}** — {sc.result}. Working: {sc.working}")

    # 7. Audit trail
    lines.append("")
    lines.append("## Audit trail")
    lines.append("")
    lines.append(
        f"- **Run ID:** `{page.run_id}` · **Run time (UTC):** `{page.run_time}` · "
        f"**Tool:** `{page.tool}` `{page.tool_version}` · **Git commit:** `{page.git_commit}`"
    )
    lines.append("")
    lines.append("| Role | File | Rows | SHA-256 |")
    lines.append("|---|---|---:|---|")
    for inp in page.inputs:
        rows_s = "" if inp.rows is None else str(inp.rows)
        lines.append(f"| {_md_cell(inp.role)} | `{_md_cell(inp.path)}` | {rows_s} | `{inp.sha256[:16]}...` |")

    if page.settings:
        lines.append("")
        lines.append("Settings and rules:")
        for k, v in sorted(page.settings.items()):
            lines.append(f"- `{k}`: `{v}`")

    caught_n = sum(1 for c in page.canaries if c.caught)
    lines.append("")
    lines.append(f"Planted-error self-check: **{caught_n} of {len(page.canaries)} caught**.")
    if page.canaries:
        lines.append("")
        lines.append("| Planted error | Expected | Result |")
        lines.append("|---|---|---|")
        for c in page.canaries:
            res_txt = "**CAUGHT**" if c.caught else f"**MISSED** ({c.detail})"
            lines.append(f"| {_md_cell(c.name)} | {_md_cell(c.expected)} | {res_txt} |")

    lines.append("")
    return "\n".join(lines)


def to_dict(page: ReviewPage) -> dict[str, Any]:
    return asdict(page)


def write_review(page: ReviewPage, out_dir: str | Path) -> tuple[Path, Path]:
    """Write review.md and review.json into ``out_dir`` and return both paths."""
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    md_path = d / "review.md"
    json_path = d / "review.json"
    md_path.write_text(render_markdown(page), encoding="utf-8")
    json_path.write_text(json.dumps(to_dict(page), indent=2, default=str), encoding="utf-8")
    return md_path, json_path


def write_excel_sheet(page: ReviewPage, wb: Any, sheet_name: str = "Review") -> None:
    """Add a complete 'Review' first sheet to an openpyxl Workbook matching every section of review.md."""
    if sheet_name in wb.sheetnames:
        del wb[sheet_name]
    ws = wb.create_sheet(title=sheet_name, index=0)

    # 1. Verdict & optional decisions warning
    ws.append([f"Review: {page.title}"])
    ws.append(["Verdict", page.verdict, page.verdict_reason, f"As of {page.as_of}"])
    if page.decisions_warning:
        ws.append(["Decisions warning", page.decisions_warning])
    ws.append([])

    # 2. Check these first
    ws.append(["Check these first"])
    ws.append([
        "Priority", "Item", "Why flagged", "At stake", "Evidence",
        "What to check", "What would clear it", "Who", "Item ID", "Evidence hash",
    ])
    if not page.items:
        ws.append(["No open items to review."])
    else:
        for it in page.items[:MAX_QUEUE_SHOWN]:
            ws.append([
                it.priority, it.item, it.why_flagged, it.at_stake, it.evidence,
                it.what_to_check, it.what_would_clear, it.who, it.item_id, it.evidence_hash,
            ])
        if len(page.items) > MAX_QUEUE_SHOWN:
            ws.append([f"Showing top {MAX_QUEUE_SHOWN} of {len(page.items)} open items. Full list in review.json."])
    ws.append([])

    # Accepted items, decision history & rejected/unused decisions
    if page.accepted_items:
        ws.append(["Accepted by a person"])
        ws.append(["Item", "Item ID", "Accepted by", "Date", "Reason", "Evidence hash"])
        for it in page.accepted_items:
            ws.append([it.item, it.item_id, it.decision_by, it.decision_date, it.decision_reason, it.evidence_hash])
        ws.append([])

    history_items = [it for it in (*page.items, *page.accepted_items) if it.decision_history]
    if history_items:
        ws.append(["Decision history"])
        ws.append(["Item", "Item ID", "Date", "Decision", "By", "Reason", "Evidence hash"])
        for it in history_items:
            for h in it.decision_history:
                ws.append([it.item, it.item_id, h["date"], h["decision"], h["name"], h["reason"], h["evidence_hash"]])
        ws.append([])

    if page.invalid_decisions:
        ws.append(["Decisions rejected or not used"])
        for msg in page.invalid_decisions:
            ws.append([msg])
        ws.append([])

    # Extra sections (e.g. cure trades, net-alpha skill table)
    for heading, body in page.extra_sections:
        ws.append([heading])
        for line in body.splitlines():
            s = line.strip()
            if not s:
                continue
            if s.startswith("|") and s.endswith("|"):
                cells = [c.strip() for c in s.strip("|").split("|")]
                # Skip markdown separator rows like |---|---|
                if all(set(c) <= set("-: ") for c in cells):
                    continue
                ws.append(cells)
            else:
                ws.append([s])
        ws.append([])

    # 3. How far to trust each part
    ws.append(["How far to trust each part"])
    ws.append(["Section", "Label", "What to do", "Basis"])
    for t in page.trust:
        ws.append([t.section, t.label, t.what_to_do, t.basis])
    ws.append([])

    # 4. What this tool cannot see
    ws.append(["What this tool cannot see"])
    for bullet in page.cannot_see:
        ws.append([bullet])
    ws.append([])

    # 5. The funnel
    f = page.funnel
    ws.append(["The funnel"])
    ws.append(["Received", "Checked", "Cleared", "Flagged", "Dropped", "Changed"])
    ws.append([f.received, f.checked, f.cleared, f.flagged, f.dropped, f.changed])
    if f.adjustments:
        ws.append(["Dropped or changed rows", "Source", "Detail"])
        for adj in f.adjustments:
            ws.append([adj.kind, adj.source, adj.detail])
    ws.append([])

    # 6. Spot-check
    ws.append([f"Spot-check (seed {page.spot_seed})"])
    ws.append(["Item", "Result", "Working"])
    if not page.spot_checks:
        ws.append(["No cleared items were available to spot-check."])
    else:
        for sc in page.spot_checks:
            ws.append([sc.item, sc.result, sc.working])
    ws.append([])

    # 7. Audit trail + Planted-error self-check
    ws.append(["Audit trail"])
    ws.append(["Run ID", page.run_id, "Run time (UTC)", page.run_time, "Tool", f"{page.tool} {page.tool_version}", "Git commit", page.git_commit])
    ws.append(["Role", "File", "Rows", "SHA-256"])
    for inp in page.inputs:
        ws.append([inp.role, inp.path, "" if inp.rows is None else inp.rows, inp.sha256])
    if page.settings:
        ws.append(["Setting", "Value"])
        for k, v in sorted(page.settings.items()):
            ws.append([k, str(v)])
    ws.append([])
    caught_n = sum(1 for c in page.canaries if c.caught)
    ws.append(["Planted-error self-check", f"{caught_n} of {len(page.canaries)} caught"])
    ws.append(["Planted error", "Expected", "Result", "Detail"])
    for c in page.canaries:
        ws.append([c.name, c.expected, "CAUGHT" if c.caught else "MISSED", c.detail])
