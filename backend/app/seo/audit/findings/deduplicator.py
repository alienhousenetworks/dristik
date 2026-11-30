"""Deterministic de-duplication for SEO finding dictionaries backed by the canonical registry.

Delegates identity computation and lossless evidence/URL/agent/sub-issue merging
to ``app.report_finding_registry`` so SEO and cross-pillar findings share one
canonical identity without title-only matching.
"""
from __future__ import annotations

import re
from typing import Any

from app.report_finding_registry import canonicalize_report_findings

_SEVERITY_ORDER = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1, "INFO": 0}
_STRUCTURAL_KEYS = (
    "rule_id",
    "check_id",
    "root_cause_key",
    "root_cause_id",
    "deduplication_key",
    "root_cause_category",
    "root_cause",
    "observation_key",
    "expected_condition",
    "subcategory",
    "finding_id",
    "id",
)


def _norm_text(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def _has_structural_key(finding: dict[str, Any]) -> bool:
    return any(bool(str(finding.get(k) or "").strip()) for k in _STRUCTURAL_KEYS)


class FindingDeduplicator:
    """Collapse exact canonical root-cause duplicates without losing URLs, evidence, or observations."""

    def deduplicate(self, findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
        for source in findings:
            if not isinstance(source, dict):
                raise TypeError("each finding must be a dictionary")

        structured = [f for f in findings if _has_structural_key(f)]
        unstructured = [f for f in findings if not _has_structural_key(f)]

        merged: list[dict[str, Any]] = []
        if structured:
            for item in canonicalize_report_findings(structured):
                if isinstance(item, dict):
                    copy = dict(item)
                    copy.setdefault("duplicate_count", 0)
                    merged.append(copy)

        by_key: dict[tuple[str, str], dict[str, Any]] = {}
        for f in unstructured:
            key = (_norm_text(f.get("category")), _norm_text(f.get("title")))
            if key not in by_key:
                copy = dict(f)
                copy["affected_urls"] = list(dict.fromkeys(f.get("affected_urls") or []))
                copy["evidence_refs"] = list(dict.fromkeys(f.get("evidence_refs") or []))
                copy["duplicate_count"] = 0
                by_key[key] = copy
                merged.append(copy)
            else:
                existing = by_key[key]
                existing["duplicate_count"] = int(existing.get("duplicate_count") or 0) + 1
                cur_sev = str(existing.get("severity") or "INFO").upper()
                new_sev = str(f.get("severity") or "INFO").upper()
                if _SEVERITY_ORDER.get(new_sev, 0) > _SEVERITY_ORDER.get(cur_sev, 0):
                    existing["severity"] = f.get("severity")
                existing["affected_urls"] = list(
                    dict.fromkeys((existing.get("affected_urls") or []) + list(f.get("affected_urls") or []))
                )
                existing["evidence_refs"] = list(
                    dict.fromkeys((existing.get("evidence_refs") or []) + list(f.get("evidence_refs") or []))
                )
                for k, v in f.items():
                    if k not in existing or existing[k] in (None, "", []):
                        existing[k] = v

        return merged
