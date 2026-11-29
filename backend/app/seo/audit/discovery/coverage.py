"""Canonical Reproducible Crawl Coverage Calculator.

Never applies artificial minimum floors such as ``max(0.1, ...)``. Preserves the
exact numerator, denominator, and denominator type (discovered_urls, eligible_urls,
crawled_urls, or measured_urls).
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict

CoverageDenominatorType = Literal[
    "discovered_urls",
    "eligible_urls",
    "crawled_urls",
    "measured_urls",
]

_DENOM_LABELS = {
    "discovered_urls": "discovered URLs",
    "eligible_urls": "eligible URLs",
    "crawled_urls": "crawled URLs",
    "measured_urls": "successfully measured URLs",
}


class CrawlCoverageMetric(BaseModel):
    model_config = ConfigDict(frozen=True)

    numerator: int
    denominator: Optional[int]
    denominator_type: CoverageDenominatorType
    coverage_pct: Optional[float]
    display: str


def calculate_crawl_coverage(crawled: int, discovered: int) -> float:
    """Calculate exact reproducible crawl coverage percentage without artificial floors.

    - Returns ``0.0`` when ``discovered <= 0`` or ``crawled <= 0``.
    - Caps at ``100.0``.
    - Preserves 2-decimal precision for small ratios (``< 1.0%``) so e.g.
      ``1 / 2000`` is ``0.05%`` and ``1 / 10000`` is ``0.01%`` instead of being
      inflated to an artificial ``0.1%`` floor.
    """
    if discovered <= 0 or crawled <= 0:
        return 0.0
    raw = min(100.0, (crawled / float(discovered)) * 100.0)
    if raw < 0.1:
        return round(raw, 2)
    return round(raw, 1)


def format_coverage_pct(pct: Optional[float]) -> str:
    if pct is None:
        return "Not measured"
    if 0.0 < pct < 0.1:
        return f"{pct:.2f}%"
    return f"{pct:.1f}%"


def compute_crawl_coverage_metric(
    numerator: int,
    denominator: Optional[int],
    *,
    denominator_type: CoverageDenominatorType,
) -> CrawlCoverageMetric:
    """Compute reproducible coverage preserving numerator, denominator, and denominator type."""
    label = _DENOM_LABELS.get(denominator_type, denominator_type)
    if denominator is None or denominator <= 0:
        return CrawlCoverageMetric(
            numerator=max(0, int(numerator)),
            denominator=denominator,
            denominator_type=denominator_type,
            coverage_pct=None,
            display=f"{max(0, int(numerator))} / Not measured ({label})",
        )
    num = max(0, int(numerator))
    den = int(denominator)
    pct = calculate_crawl_coverage(num, den)
    return CrawlCoverageMetric(
        numerator=num,
        denominator=den,
        denominator_type=denominator_type,
        coverage_pct=pct,
        display=f"{num} / {den} ({format_coverage_pct(pct)}) — {label}",
    )
