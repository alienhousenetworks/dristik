"""Evidence-derived confidence.

Confidence is a statement about evidence, so it is computed from the evidence state of the record,
not typed in by hand. A value passed by a caller is treated as an upper bound: it can lower the
derived confidence (an author knows a check is weak) but never raise it above what the evidence
supports. The models that carry confidence apply this policy in their validators, so every call
site, including future ones, inherits it.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

# Highest confidence each diagnostic status can carry.
STATUS_CEILING = {
    "PASSED": 0.95,
    "FAILED": 0.95,
    "SAMPLED": 0.75,
    "INFERRED": 0.50,
    "UNAVAILABLE": 0.0,
    "NOT_TESTED": 0.0,
}


def _bounded(derived: float, requested: Optional[float]) -> float:
    value = derived if requested is None else min(float(requested), derived)
    return round(max(0.0, min(1.0, value)), 2)


def diagnostic_confidence(
    status: str,
    *,
    requested: Optional[float] = None,
    evidence_references: Iterable[Any] = (),
    observed_value: Any = None,
    response_status: Optional[int] = None,
    affected_count: int = 0,
) -> float:
    """Confidence for a diagnostic check from its status and the evidence attached to it."""
    ceiling = STATUS_CEILING.get(str(status or "").upper(), 0.0)
    if ceiling <= 0.0:
        return 0.0
    support = 0.60                                   # the check ran
    if list(evidence_references or []):
        support += 0.25                              # linked to stored evidence
    if observed_value is not None or response_status is not None:
        support += 0.10                              # a concrete measured value was recorded
    if affected_count:
        support += 0.05                              # specific affected URLs identified
    return _bounded(min(ceiling, support), requested)


def patch_confidence(
    *,
    requested: Optional[float] = None,
    is_blocked: bool = False,
    after_snippet: str = "",
    before_snippet: Optional[str] = None,
    verified: bool = False,
) -> float:
    """Confidence that a remediation patch is correct and applicable."""
    if is_blocked or not str(after_snippet or "").strip():
        return 0.0                                   # nothing applicable yet
    if verified:
        ceiling = 0.99                               # re-test confirmed the fix
    elif before_snippet and not str(before_snippet).lstrip().startswith("<!--"):
        ceiling = 0.90                               # written against captured live markup
    else:
        ceiling = 0.80                               # written against an observed absence (placeholder "before")
    return _bounded(ceiling, requested)


_VERIFICATION_CEILING = {
    "verified": 0.95,
    "observed": 0.95,
    "derived": 0.85,
    "partially_verified": 0.80,
    "provisional": 0.85,
    "unverified": 0.70,
    "inferred": 0.60,
    "contradicted": 0.30,
}
UNLINKED_CEILING = 0.60   # a finding with no linked evidence is an assertion, not a measurement


def _has_linked_evidence(finding: Any) -> bool:
    return any(getattr(finding, attr, None) for attr in ("evidence", "evidence_refs", "evidence_ids", "evidence_ref_objects"))


def finding_confidence(finding: Any) -> float:
    """Confidence for a pipeline Finding from its verification status and whether evidence is linked."""
    status = getattr(getattr(finding, "verification_status", None), "value", getattr(finding, "verification_status", None))
    ceiling = _VERIFICATION_CEILING.get(str(status or "provisional").lower(), 0.70)
    if not _has_linked_evidence(finding):
        ceiling = min(ceiling, UNLINKED_CEILING)
    return _bounded(ceiling, getattr(finding, "confidence", None))


def confidence_label(value: float):
    from app.domain.enums import EvidenceConfidence
    if value >= 0.95:
        return EvidenceConfidence.CONFIRMED
    if value >= 0.85:
        return EvidenceConfidence.STRONG
    if value >= 0.70:
        return EvidenceConfidence.LIKELY
    if value >= 0.50:
        return EvidenceConfidence.POTENTIAL
    return EvidenceConfidence.UNCERTAIN


def apply_finding_confidence(findings: Iterable[Any]) -> int:
    """Cap every finding's confidence by its evidence and keep its label consistent. Returns how many changed."""
    changed = 0
    for f in findings or []:
        try:
            new = finding_confidence(f)
            if new != getattr(f, "confidence", None):
                f.confidence = new
                changed += 1
            if hasattr(f, "confidence_label"):
                f.confidence_label = confidence_label(new)
        except Exception:
            continue
    return changed


def evidence_linked_confidence(requested: Optional[float], evidence_ids: Iterable[Any]) -> Optional[float]:
    """For pillar findings (CRO/GEO): without evidence IDs, confidence is capped at the unlinked ceiling."""
    if requested is None:
        return None
    if list(evidence_ids or []):
        return _bounded(0.95, requested)
    return _bounded(UNLINKED_CEILING, requested)
