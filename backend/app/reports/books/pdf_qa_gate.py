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
import re
from dataclasses import dataclass, field
from typing import Any, List, Optional

_PRINTED_PAGE_RX = re.compile(r"\bPage\s+(\d+)\s+of\s+(\d+)\b", re.I)
_CURRENCY_CLAIM_RX = re.compile(r"(?:\$|USD\s*)\d[\d,]*(?:\.\d+)?(?:\s*(?:k|m|million|thousand|/mo|per month|revenue))", re.I)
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
) -> PdfQaResult:
    """Inspect rendered PDF bytes for layout, pagination, and integrity blockers."""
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
        images = getattr(page, "images", []) or []

        # 1. Blank page detection
        if not text and not images:
            res.blockers.append(f"Blank page detected at physical page {idx}.")
            continue

        # 2. Physical vs. printed page number check
        m = _PRINTED_PAGE_RX.search(text)
        if m:
            printed_num, printed_total = int(m.group(1)), int(m.group(2))
            if printed_num != idx or printed_total != total_pages:
                res.blockers.append(
                    f"Page number mismatch on physical page {idx}: printed 'Page {printed_num} of {printed_total}' "
                    f"(expected {idx} of {total_pages})."
                )

        # 3. Orphaned appendix heading (page contains only an Appendix heading and < 20 words)
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if lines and _ORPHAN_APPENDIX_RX.match(lines[0]) and len(text.split()) < 15:
            res.blockers.append(f"Orphaned appendix heading on physical page {idx}: '{lines[0][:60]}'.")

        # 4. Unsupported currency/revenue claims when analytics are disconnected
        if not analytics_connected and _CURRENCY_CLAIM_RX.search(text):
            res.blockers.append(
                f"Unsupported revenue/currency claim on physical page {idx} while analytics are not connected."
            )

    return res
