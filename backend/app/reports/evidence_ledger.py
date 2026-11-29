"""Copy finding-attached observations into the report evidence ledger."""
from __future__ import annotations

from typing import Any, Dict, Optional

from app.domain.evidence.serializer import serialize_evidence_item


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return " · ".join(str(item) for item in value if item is not None)
    return str(value)


def ledger_entry_for_evidence(
    evidence: Any,
    *,
    audit_id: Optional[str] = None,
) -> Optional[tuple[str, Dict[str, Any]]]:
    """Return a canonical ledger row for evidence attached to a finding."""
    item = serialize_evidence_item(evidence, audit_id=audit_id, default_source_type="finding")
    evidence_id = _text(item.get("evidence_id")).strip()
    if not evidence_id:
        return None
    raw_ref = item.get("raw_evidence_ref") or {}
    return evidence_id, {
        "id": evidence_id,
        "evidence_id": evidence_id,
        "audit_id": item.get("audit_id"),
        "page_id": item.get("page_id"),
        "source_type": _text(item.get("source_type")) or "finding",
        "analyzer": _text(item.get("collection_method")),
        "collection_method": item.get("collection_method"),
        "url": _text(item.get("url")),
        "selector": _text(item.get("element_or_selector")),
        "element_or_selector": item.get("element_or_selector"),
        "text": _text(item.get("observed_value")),
        "value": _text(item.get("observed_value")),
        "observed_value": item.get("observed_value"),
        "expected_condition": item.get("expected_condition"),
        "hash": _text(raw_ref.get("evidence_hash")),
        "content_sha256": _text(raw_ref.get("content_sha256")),
        "raw_snapshot_id": _text(raw_ref.get("raw_snapshot_id")),
        "raw_evidence_ref": raw_ref or None,
        "fetched_at": _text(item.get("timestamp")),
        "timestamp": item.get("timestamp"),
        "metadata": {"attached_to_finding": True},
    }


def merge_finding_evidence(
    ledger: Dict[str, Dict[str, Any]],
    findings: Any,
    *,
    audit_id: Optional[str] = None,
) -> Dict[str, Dict[str, Any]]:
    """Add finding evidence that the crawl store did not already index."""
    for finding in findings or []:
        f_audit_id = (
            finding.get("audit_id") if isinstance(finding, dict) else getattr(finding, "audit_id", None)
        ) or audit_id
        evidence_items = (
            finding.get("evidence") if isinstance(finding, dict) else getattr(finding, "evidence", None)
        )
        for evidence in evidence_items or []:
            entry = ledger_entry_for_evidence(evidence, audit_id=f_audit_id)
            if entry is None:
                continue
            evidence_id, payload = entry
            ledger.setdefault(evidence_id, payload)
    return ledger
