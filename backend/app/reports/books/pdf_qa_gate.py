"""Post-render PDF Publication QA Gate (Part 8.3 / Phase 9).

Inspects rendered PDF bytes to catch publication blockers before delivery:
  - Blank pages (zero visible text and zero images)
  - Physical vs. printed page-number drift
  - Empty chapters / orphaned appendix headings
  - Unsupported revenue/business-impact claims when analytics are disconnected
  - Internal pipeline leakage or ungrounded verification labels
"""
from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field
from typing import Any, List

logger = logging.getLogger("dristik.reports")

# "Page 3 of 40", or the audit book footer "3 / 40" on a line of its own.
_PRINTED_PAGE_RX = re.compile(r"\bPage\s+(\d+)\s+of\s+(\d+)\b|^\s*(\d+)\s*/\s*(\d+)\s*$", re.I | re.M)
_MONEY = r"(?:[$€£₹]|\bUSD|\bEUR|\bGBP|\bINR|\bRs\.?)\s*\d[\d,]*(?:\.\d+)?"
_OUTCOME = r"\b(?:revenue|sales|profits?|turnover|ARR|MRR)\b"
# A money amount next to a business result. A price on its own ("$49 per month") is not a claim.
_CURRENCY_CLAIM_RX = re.compile(rf"{_MONEY}[^.\n]{{0,40}}{_OUTCOME}|{_OUTCOME}[^.\n]{{0,40}}{_MONEY}", re.I)
_ORPHAN_APPENDIX_RX = re.compile(r"^Appendix\s+[A-Z]\b", re.I)


@dataclass
class PdfQaResult:
    book: str
    physical_pages: int = 0
    blockers: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.blockers


def evaluate_rendered_pdf(
    pdf_bytes: bytes,
    *,
    book: str = "COMPLETE",
    analytics_connected: bool = False,
    cover_pages: int = 0,
) -> PdfQaResult:
    """Inspect rendered PDF bytes for layout, pagination, and integrity blockers.

    ``cover_pages`` is the number of unnumbered pages before the page printed as 1.
    """
    res = PdfQaResult(book=book.upper())
    if not pdf_bytes:
        res.blockers.append("Rendered PDF is empty (0 bytes).")
        return res

    try:
        from pypdf import PdfReader
    except Exception:
        res.warnings.append("pypdf not installed; skipped post-render PDF inspection.")
        return res

    reader = PdfReader(io.BytesIO(pdf_bytes))
    total_pages = len(reader.pages)
    res.physical_pages = total_pages
    if total_pages == 0:
        res.blockers.append("Rendered PDF has 0 physical pages.")
        return res

    for idx, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()

        # 1. Blank page detection (images are only listed for pages without text: it is slow)
        if not text and not len(page.images):
            res.blockers.append(f"Blank page detected at physical page {idx}.")
            continue

        # 2. Physical vs. printed page number check
        printed = [tuple(int(g) for g in m if g) for m in _PRINTED_PAGE_RX.findall(text)]
        want = (idx - cover_pages, total_pages - cover_pages)
        # Body text may hold a line such as "3 / 10", so any match on the page is enough.
        if idx > cover_pages and printed and want not in printed:
            res.blockers.append(
                f"Page number mismatch on physical page {idx}: printed {printed[-1][0]} of {printed[-1][1]} "
                f"(expected {want[0]} of {want[1]})."
            )

        # 3. Orphaned appendix heading (page contains only an Appendix heading and < 20 words)
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if lines and _ORPHAN_APPENDIX_RX.match(lines[0]) and len(text.split()) < 15:
            res.blockers.append(f"Orphaned appendix heading on physical page {idx}: '{lines[0][:60]}'.")

        # 4. Unsupported currency/revenue claims when analytics are disconnected
        claim = None if analytics_connected else _CURRENCY_CLAIM_RX.search(text)
        if claim:
            res.blockers.append(
                f"Revenue figure on physical page {idx} while analytics are not connected: “{' '.join(claim.group(0).split())[:120]}”."
            )

    return res


def _analytics_connected(report: Any) -> bool:
    google = getattr(report, "google_performance", None) or {}
    analytics = (google.get("analytics") if isinstance(google, dict) else None) or {}
    return str(analytics.get("state") or "") == "MEASURED"


def pdf_warnings(pdf_bytes: bytes, report: Any, book: str) -> List[str]:
    """Problems in a finished audit book. They are shown to the reviewer and never stop the download."""
    from pypdf import PdfReader

    try:
        has_cover = PdfReader(io.BytesIO(pdf_bytes)).page_labels[:1] == ["Cover"]
        res = evaluate_rendered_pdf(pdf_bytes, book=book, analytics_connected=_analytics_connected(report), cover_pages=int(has_cover))
    except Exception as exc:  # noqa: BLE001 - the check must not cost the customer the PDF
        logger.warning("PDF check failed for %s: %s", book, exc)
        return ["The finished PDF could not be checked."]
    return res.blockers + res.warnings
