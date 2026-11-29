"""Shared Structured Evidence Serializer.

Single source of truth for serializing evidence records across SEO, GEO, AEO,
CRO, and complete-audit reports. Never emits raw Python object representations
such as ``str(list_of_evidence_objects)``.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

from pydantic import BaseModel, Field


_PY_REPR_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:FindingEvidence|EvidenceRef|Evidence|MachineObservation|CroFindingRecord)\s*\("),
    re.compile(r"<(?:built-in|bound)\s+method\b"),
    re.compile(r"<[A-Za-z_][A-Za-z0-9_.]*\s+object\s+at\s+0x[0-9a-fA-F]+>"),
)


def contains_python_object_repr(text: Any) -> bool:
    """Return True if *text* contains a leaked Python object/method repr."""
    if not text:
        return False
    raw = str(text)
    return any(pat.search(raw) for pat in _PY_REPR_PATTERNS)


class SerializedEvidenceItem(BaseModel):
    """Canonical structured evidence representation for all audit outputs."""

    evidence_id: Optional[str] = None
    audit_id: Optional[str] = None
    page_id: Optional[str] = None
    url: Optional[str] = None
    element_or_selector: Optional[str] = None
    observed_value: Optional[Any] = None
    expected_condition: Optional[str] = None
    collection_method: Optional[str] = None
    timestamp: Optional[str] = None
    source_type: str = "unknown"
    raw_evidence_ref: Optional[Dict[str, Any]] = None


def _pick(obj: Any, *keys: str) -> Any:
    for key in keys:
        if isinstance(obj, dict):
            val = obj.get(key)
        else:
            val = getattr(obj, key, None)
        if val is not None and val != "":
            return val
    return None


def _iso_timestamp(val: Any) -> Optional[str]:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val.isoformat()
    return str(val)


def _normalize_scalar_or_json(val: Any) -> Any:
    if val is None or isinstance(val, (str, int, float, bool)):
        return val
    if isinstance(val, datetime):
        return val.isoformat()
    if hasattr(val, "value") and not isinstance(val, (dict, list, BaseModel)):
        return getattr(val, "value")
    if isinstance(val, BaseModel):
        return val.model_dump(mode="json")
    if isinstance(val, dict):
        return {str(k): _normalize_scalar_or_json(v) for k, v in val.items()}
    if isinstance(val, (list, tuple, set)):
        return [_normalize_scalar_or_json(v) for v in val]
    return str(val)


def _extract_raw_ref(obj: Any) -> Optional[Dict[str, Any]]:
    nested = _pick(obj, "raw_evidence_ref", "evidence_ref")
    if isinstance(nested, BaseModel):
        return nested.model_dump(mode="json")
    if isinstance(nested, dict) and nested:
        return _normalize_scalar_or_json(nested)

    ref_payload: Dict[str, Any] = {}
    for src_key, out_key in (
        ("source_id", "source_id"),
        ("evidence_hash", "evidence_hash"),
        ("integrity_hash", "evidence_hash"),
        ("hash", "evidence_hash"),
        ("content_sha256", "content_sha256"),
        ("raw_snapshot_id", "raw_snapshot_id"),
        ("storage_uri", "storage_uri"),
        ("methodology_version", "methodology_version"),
    ):
        val = _pick(obj, src_key)
        if val is not None and out_key not in ref_payload:
            ref_payload[out_key] = _normalize_scalar_or_json(val)
    return ref_payload or None


def serialize_evidence_item(
    item: Any,
    *,
    audit_id: Optional[str] = None,
    page_id: Optional[str] = None,
    default_source_type: str = "unknown",
) -> Dict[str, Any]:
    """Convert any evidence model, dict, or string into a canonical structured dict.

    Preserves:
    - evidence_id, audit_id, page_id, url, element_or_selector, observed_value,
      expected_condition, collection_method, timestamp, source_type, raw_evidence_ref.
    """
    if item is None:
        return SerializedEvidenceItem(
            audit_id=audit_id,
            page_id=page_id,
            source_type=default_source_type,
        ).model_dump()

    if isinstance(item, str):
        text = item.strip()
        is_id = bool(re.fullmatch(r"(?:EV|ev|obs|ref|page|gap|snap)[_-][A-Za-z0-9_.:-]+", text))
        return SerializedEvidenceItem(
            evidence_id=text if is_id else None,
            audit_id=audit_id,
            page_id=page_id,
            observed_value=None if is_id else text,
            source_type="reference" if is_id else default_source_type,
        ).model_dump()

    if isinstance(item, SerializedEvidenceItem):
        data = item.model_dump()
        if audit_id and not data.get("audit_id"):
            data["audit_id"] = audit_id
        if page_id and not data.get("page_id"):
            data["page_id"] = page_id
        return data

    ev_id = _pick(item, "evidence_id", "id", "source_id")
    resolved_audit_id = _pick(item, "audit_id", "audit_run_id") or audit_id
    resolved_page_id = _pick(item, "page_id") or page_id
    url = _pick(item, "url", "page_url", "source_url", "source_reference")
    element_or_selector = _pick(item, "element_or_selector", "selector", "element")
    observed_value = _pick(
        item,
        "observed_value",
        "value",
        "snippet",
        "excerpt",
        "normalized_observation",
        "raw_observation",
        "text",
        "description",
    )
    expected_condition = _pick(item, "expected_condition", "expected_or_reference_behavior")
    collection_method = _pick(
        item,
        "collection_method",
        "test_method",
        "capture_method",
        "collector_or_analyzer",
        "analyzer",
        "source_method",
    )
    timestamp = _iso_timestamp(
        _pick(item, "timestamp", "collection_timestamp", "captured_at", "observed_at", "fetched_at")
    )
    source_type_raw = _pick(item, "source_type", "evidence_type", "source", "type")
    if hasattr(source_type_raw, "value"):
        source_type_raw = source_type_raw.value
    source_type = str(source_type_raw).strip() if source_type_raw else default_source_type

    meta = _pick(item, "metadata")
    if isinstance(meta, dict):
        if not resolved_audit_id and meta.get("audit_id"):
            resolved_audit_id = str(meta["audit_id"])
        if not resolved_page_id and meta.get("page_id"):
            resolved_page_id = str(meta["page_id"])

    record = SerializedEvidenceItem(
        evidence_id=str(ev_id).strip() if ev_id is not None else None,
        audit_id=str(resolved_audit_id).strip() if resolved_audit_id is not None else None,
        page_id=str(resolved_page_id).strip() if resolved_page_id is not None else None,
        url=str(url).strip() if url is not None else None,
        element_or_selector=str(element_or_selector).strip() if element_or_selector is not None else None,
        observed_value=_normalize_scalar_or_json(observed_value),
        expected_condition=str(expected_condition).strip() if expected_condition is not None else None,
        collection_method=str(collection_method).strip() if collection_method is not None else None,
        timestamp=timestamp,
        source_type=source_type,
        raw_evidence_ref=_extract_raw_ref(item),
    )
    return record.model_dump()


def serialize_evidence_list(
    items: Any,
    *,
    audit_id: Optional[str] = None,
    page_id: Optional[str] = None,
    default_source_type: str = "unknown",
) -> List[Dict[str, Any]]:
    """Normalize a single item, list, tuple, or None into structured evidence dicts."""
    if items is None:
        return []
    if isinstance(items, (str, dict, BaseModel)):
        seq: Sequence[Any] = [items]
    elif isinstance(items, (list, tuple, set)):
        seq = list(items)
    else:
        seq = [items]

    out: List[Dict[str, Any]] = []
    for entry in seq:
        if entry is None:
            continue
        if isinstance(entry, str) and not entry.strip():
            continue
        out.append(
            serialize_evidence_item(
                entry,
                audit_id=audit_id,
                page_id=page_id,
                default_source_type=default_source_type,
            )
        )
    return out


def format_evidence_summary(
    items: Any,
    *,
    max_items: int = 3,
    max_value_chars: int = 160,
    audit_id: Optional[str] = None,
) -> str:
    """Format evidence into a concise human-readable string for HTML/PDF tables.

    Never calls ``str(list_of_evidence_objects)`` and never emits Python reprs.
    """
    serialized = serialize_evidence_list(items, audit_id=audit_id)
    if not serialized:
        return ""

    parts: List[str] = []
    for item in serialized[:max_items]:
        chunks: List[str] = []
        if item.get("evidence_id"):
            chunks.append(f"[{item['evidence_id']}]")
        if item.get("url"):
            chunks.append(str(item["url"]))
        if item.get("element_or_selector"):
            chunks.append(f"({item['element_or_selector']})")
        obs = item.get("observed_value")
        if obs is not None and obs != "":
            obs_str = str(obs).strip()
            if len(obs_str) > max_value_chars:
                obs_str = obs_str[: max_value_chars - 1].rstrip() + "…"
            chunks.append(obs_str)
        if item.get("expected_condition"):
            chunks.append(f"expected: {item['expected_condition']}")
        if item.get("collection_method"):
            chunks.append(f"via {item['collection_method']}")
        if chunks:
            parts.append(" ".join(chunks))

    extra = len(serialized) - len(parts)
    summary = "; ".join(parts)
    if extra > 0:
        summary = f"{summary} (+{extra} more)" if summary else f"+{extra} evidence item(s)"
    return summary
