"""Deterministic de-duplication for SEO finding dictionaries backed by the canonical registry.

Delegates identity computation and lossless evidence/URL/agent/sub-issue merging
to ``app.report_finding_registry`` so SEO and cross-pillar findings share one
canonical identity without title-only matching.
"""
from __future__ import annotations

from typing import Any

from app.report_finding_registry import canonicalize_report_findings


class FindingDeduplicator:
    """Collapse exact canonical root-cause duplicates without losing URLs, evidence, or observations."""

    def deduplicate(self, findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
        for source in findings:
            if not isinstance(source, dict):
                raise TypeError("each finding must be a dictionary")
        merged = canonicalize_report_findings(findings)
        for item in merged:
            if isinstance(item, dict) and "duplicate_count" not in item:
                item["duplicate_count"] = 0
        return merged
