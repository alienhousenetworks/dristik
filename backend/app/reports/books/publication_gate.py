"""Book publication gate (Phase 2, blueprint G-11 / §8.3).

The book build auto-corrects what it safely can: it withholds contradicted findings, falls
back from contradicting AI prose, and discloses both in Appendix J. This gate blocks what
cannot be auto-corrected, before a PDF leaves the system:

  * count invariants broken after the build (pillar totals, register reconciliation, IDs)
  * internal pipeline wording anywhere in the final rendered book, including chapter-level
    AI text that the summary reconciler does not see
  * a missing or future run date (G-12)

A blocked book can still be previewed as HTML so a reviewer can inspect it. A reviewer with
``findings:approve`` may record an override. The override is bound to the exact set of
blockers it accepted: if new blockers appear, it no longer applies.
"""

from __future__ import annotations

import hashlib
import html as _html
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

PILLARS = ("SEO", "GEO", "AEO", "CRO")
# Narrower than the narrative reconciler: the whole book contains legitimate findings about
# "placeholder text" or capability states, so only unambiguous pipeline vocabulary blocks.
_BOOK_LEAKAGE = re.compile(
    r"cited_finding_ids|evidence pack|post-critic|findings registry|scorecard_vars|\{\{\s*[a-z_]+\.[a-z_]+\s*\}\}|"
    r"Deterministic fallback|requires a live model",
    re.I,
)
_CODE = re.compile(r"<(pre|code)\b.*?</\1>", re.S | re.I)
_TAGS = re.compile(r"<(script|style)\b.*?</\1>|<[^>]+>", re.S | re.I)
_INTERNAL_IDS = re.compile(r"\b(?:find|det|clm)_[0-9a-f]{6,}\b")


@dataclass
class GateResult:
    book: str
    blockers: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def blocked(self) -> bool:
        return bool(self.blockers)

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256("\n".join(sorted(self.blockers)).encode("utf-8")).hexdigest()[:16]


def _visible_text(markup: str) -> str:
    return _html.unescape(_TAGS.sub(" ", _CODE.sub(" ", markup or "")))


def _parse_date(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    s = str(raw).strip()
    for cand in (s, s.replace("Z", "+00:00")):
        try:
            dt = datetime.fromisoformat(cand)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    for fmt in ("%B %d, %Y - %H:%M UTC", "%B %d, %Y %H:%M UTC", "%Y-%m-%d %H:%M UTC", "%d %b %Y", "%d %B %Y", "%B %d, %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def evaluate_book(d: Any, book: str, markup: str, *, now: Optional[datetime] = None) -> GateResult:
    book = book.upper()
    res = GateResult(book=book)
    now = now or datetime.now(timezone.utc)

    # 1. Count invariants: every finding is owned by exactly one pillar.
    owned_total = sum(len([f for f in d.findings if f.pillar == p]) for p in PILLARS)
    if owned_total != len(d.findings):
        res.blockers.append(
            f"Pillar ownership does not reconcile: {owned_total} owned findings vs {len(d.findings)} in the register."
        )
    ids = [f.display_id for f in d.findings]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        res.blockers.append(f"Duplicate finding IDs in the register: {', '.join(dupes)}.")
    reg = getattr(d, "register", None)
    if reg is not None:
        for row in getattr(reg, "recon", []) or []:
            if row.source == "Confirmed findings" and row.measured != len(d.findings):
                res.blockers.append(
                    f"Issue register lists {row.measured} confirmed findings but the book has {len(d.findings)}."
                )
            if not getattr(row, "balanced", True):
                res.warnings.append(f"Completeness reconciliation mismatch for source “{row.source}”.")

    # 2. Internal wording anywhere in the rendered book.
    text = _visible_text(markup)
    leaks = sorted({m.group(0) for m in _BOOK_LEAKAGE.finditer(text)})
    if leaks:
        res.blockers.append(f"Internal pipeline wording in the rendered book: {', '.join(leaks[:5])}.")
    raw_ids = sorted({m.group(0) for m in _INTERNAL_IDS.finditer(text)})
    if raw_ids:
        res.warnings.append(f"Internal record IDs visible to readers: {', '.join(raw_ids[:5])}.")

    # 3. Evidence ledger unchanged since it was sealed (Phase 3).
    qgr = (rep.get("quality_gate_results") if isinstance(rep, dict) else getattr(rep, "quality_gate_results", None)) if (rep := getattr(d, "report", None)) is not None else None
    root = (qgr or {}).get("evidence_ledger_root")
    if root:
        from app.domain.evidence.ledger_seal import verify_ledger

        ledger = (rep.get("evidence_ledger") if isinstance(rep, dict) else getattr(rep, "evidence_ledger", None)) or {}
        lv = verify_ledger(ledger, root)
        if not lv.ok:
            res.blockers.append(
                f"Evidence ledger changed after sealing ({len(lv.tampered)} modified entr{'y' if len(lv.tampered) == 1 else 'ies'}"
                f"{', root mismatch' if lv.root_matches is False else ''})."
            )
        if lv.stale:
            res.warnings.append(f"{len(lv.stale)} evidence record(s) are older than the freshness window.")

    # 4. Crawl accounting (§3.5): unexplained omissions are disclosed as warnings.
    if rep is not None:
        from app.seo.crawl_accounting import account_crawl

        manifest = (rep.get("crawl_manifest") if isinstance(rep, dict) else getattr(rep, "crawl_manifest", None))
        if manifest is not None:
            for p in account_crawl(manifest).problems:
                res.warnings.append(f"Crawl accounting: {p}")

    # 5. Run date (G-12).
    rep = getattr(d, "report", None)
    raw_ts = (rep.get("generated_at") if isinstance(rep, dict) else getattr(rep, "generated_at", None)) if rep is not None else None
    dt = _parse_date(raw_ts)
    if dt is None:
        res.blockers.append("Audit execution date is missing or unreadable.")
    elif dt > now + timedelta(days=1):
        res.blockers.append(f"Audit execution date {dt.date()} is in the future.")

    return res


def evaluate_report_book(report: Any, book: str) -> GateResult:
    from app.reports.books.data import build_book_data
    from app.reports.books.render import build_html

    d = build_book_data(report, embed_screens=False)
    return evaluate_book(d, book, build_html(d, book.upper(), for_pdf=True))


# --------------------------------------------------------------------------- #
# Human override (bound to the exact blockers that were reviewed)
# --------------------------------------------------------------------------- #

OVERRIDE_KEY = "publication_overrides"


def override_for(report: Any, result: GateResult) -> Optional[Dict[str, Any]]:
    qgr = getattr(report, "quality_gate_results", None) if not isinstance(report, dict) else report.get("quality_gate_results")
    entry = ((qgr or {}).get(OVERRIDE_KEY) or {}).get(result.book)
    if entry and entry.get("fingerprint") == result.fingerprint:
        return entry
    return None


def record_override(report: Any, result: GateResult, *, user_id: str, reason: str) -> Dict[str, Any]:
    entry = {
        "fingerprint": result.fingerprint,
        "blockers": list(result.blockers),
        "approved_by": user_id,
        "reason": reason.strip(),
        "approved_at": datetime.now(timezone.utc).isoformat(),
    }
    qgr = dict(getattr(report, "quality_gate_results", None) or {})
    overrides = dict(qgr.get(OVERRIDE_KEY) or {})
    overrides[result.book] = entry
    qgr[OVERRIDE_KEY] = overrides
    report.quality_gate_results = qgr
    return entry
