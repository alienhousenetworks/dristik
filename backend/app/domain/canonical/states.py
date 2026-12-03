"""One evidence vocabulary and one lifecycle vocabulary.

``Finding`` carries nine overlapping status-like fields (``status``, ``classification``,
``verification_status``, ``release_status``, ``resolution_status``, ``scope_classification``,
``root_cause_status``, ``verified_state``, ``scope_status``), and "verified" means at least
three different things across them:

* ``verified_state == "VERIFIED"``: the finding's evidence IDs resolve in the ledger
  (set by ``narrative_validator``). That is evidence *integrity*, not corroboration.
* ``classification == VERIFIED_DEFECT``: the model default, so every finding gets it.
* ``FindingStatus.VERIFIED``: a fix was retested.

The legacy fields stay on the model for compatibility. Every consumer that needs to *say*
something about a finding calls these resolvers instead of reading the raw fields.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Optional, Set


class EvidenceState(str, Enum):
    """How well the *claim* in a finding is supported. Ordered strongest → weakest support."""

    VERIFIED = "VERIFIED"                      # corroborated by an independent deterministic source
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"  # corroborated on part of its scope
    OBSERVED = "OBSERVED"                      # directly captured, evidence resolves, single source
    INCONCLUSIVE = "INCONCLUSIVE"              # interpretation without resolvable evidence
    REQUIRES_HUMAN_REVIEW = "REQUIRES_HUMAN_REVIEW"
    UNMEASURED = "UNMEASURED"                  # check could not run in this scope
    DATA_UNAVAILABLE = "DATA_UNAVAILABLE"      # needed source/connector not available
    CONTRADICTED = "CONTRADICTED"              # rejected by critic or contradicted by measurement


class LifecycleState(str, Enum):
    """Where a finding is in remediation. Independent of EvidenceState."""

    DETECTED = "DETECTED"
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    FIXED = "FIXED"                # developer says fixed; NEVER closes a finding by itself
    RETESTED = "RETESTED"          # retest ran, awaiting a pass
    VERIFIED_FIXED = "VERIFIED_FIXED"
    REOPENED = "REOPENED"
    ACCEPTED_RISK = "ACCEPTED_RISK"


# States a reader can act on. CONTRADICTED is never published as a defect.
PUBLISHABLE_STATES = frozenset({
    EvidenceState.VERIFIED,
    EvidenceState.PARTIALLY_VERIFIED,
    EvidenceState.OBSERVED,
    EvidenceState.INCONCLUSIVE,
    EvidenceState.REQUIRES_HUMAN_REVIEW,
})

# Human labels used in every deliverable.
EVIDENCE_LABELS = {
    EvidenceState.VERIFIED: "Verified",
    EvidenceState.PARTIALLY_VERIFIED: "Partially verified",
    EvidenceState.OBSERVED: "Observed",
    EvidenceState.INCONCLUSIVE: "Inconclusive",
    EvidenceState.REQUIRES_HUMAN_REVIEW: "Needs human review",
    EvidenceState.UNMEASURED: "Unmeasured",
    EvidenceState.DATA_UNAVAILABLE: "Data unavailable",
    EvidenceState.CONTRADICTED: "Contradicted",
}


def _v(finding: Any, key: str) -> str:
    val = finding.get(key) if isinstance(finding, dict) else getattr(finding, key, None)
    val = getattr(val, "value", val)
    return str(val or "").strip()


def evidence_ids_of(finding: Any) -> set:
    ids: set = set()
    for key in ("evidence_refs", "evidence_ids"):
        val = finding.get(key) if isinstance(finding, dict) else getattr(finding, key, None)
        for e in val or []:
            if isinstance(e, str) and e.strip():
                ids.add(e.strip())
    for key in ("evidence", "evidence_ref_objects"):
        val = finding.get(key) if isinstance(finding, dict) else getattr(finding, key, None)
        for ev in val or []:
            eid = (ev.get("evidence_id") or ev.get("id")) if isinstance(ev, dict) else (
                getattr(ev, "evidence_id", None) or getattr(ev, "id", None))
            if eid and str(eid).strip():
                ids.add(str(eid).strip())
    return ids


def _has_inline_evidence(finding: Any) -> bool:
    for key in ("evidence", "evidence_ref_objects"):
        val = finding.get(key) if isinstance(finding, dict) else getattr(finding, key, None)
        if val:
            return True
    return False


# Sources that count as deterministic corroboration. An AI critic agreeing with an AI
# detector is never enough on its own (blueprint §2.2).
_DETERMINISTIC_VERIFIERS = {
    "code_check", "deterministic", "rule_engine", "retest", "browser_test", "http_probe",
    "human_review",  # a named reviewer's adjudication is independent of the detecting agent
}


def resolve_evidence_state(finding: Any, known_evidence_ids: Optional[Set[str]] = None) -> EvidenceState:
    """Resolve the single evidence state for a finding.

    ``known_evidence_ids`` is the run's evidence ledger. When given, evidence integrity is
    checked directly (at least one referenced ID must resolve) instead of trusting the
    legacy ``verified_state`` field, which no production code path sets to VERIFIED.
    """
    vstat = _v(finding, "verification_status").lower()
    vstate = _v(finding, "verified_state").upper()
    cls = _v(finding, "classification").upper()
    verified_by = _v(finding, "verified_by").lower()
    scope_cls = (_v(finding, "scope_classification") or _v(finding, "scope_status")).upper()

    if vstat in {"contradicted", "conflicted", "conflicting", "rejected", "failed"}:
        return EvidenceState.CONTRADICTED
    if vstat == "contested":
        return EvidenceState.REQUIRES_HUMAN_REVIEW
    if vstat == "insufficient_evidence":
        return EvidenceState.INCONCLUSIVE
    if cls == "INSUFFICIENT_DATA":
        return EvidenceState.DATA_UNAVAILABLE
    if vstate == "UNMEASURED" or scope_cls == "NOT_MEASURED" or cls == "AUDIT_SCOPE_LIMITATION":
        return EvidenceState.UNMEASURED

    ids = evidence_ids_of(finding)
    if known_evidence_ids is not None and ids:
        evidence_ok = bool(ids & known_evidence_ids) or _has_inline_evidence(finding)
    else:
        evidence_ok = bool(ids) or _has_inline_evidence(finding)
    if not evidence_ok:
        return EvidenceState.INCONCLUSIVE

    if vstat == "partially_verified":
        return EvidenceState.PARTIALLY_VERIFIED
    if verified_by in _DETERMINISTIC_VERIFIERS and vstat in {"verified", ""}:
        return EvidenceState.VERIFIED
    return EvidenceState.OBSERVED


def resolve_lifecycle_state(finding: Any) -> LifecycleState:
    status = _v(finding, "status").upper()
    resolution = _v(finding, "resolution_status").upper()
    if status in {"VERIFIED", "VERIFIED_FIXED"} or resolution == "RESOLVED":
        return LifecycleState.VERIFIED_FIXED
    if status in {"REOPENED", "RETEST_FAILED", "VERIFICATION_FAILED"} or resolution == "REGRESSED":
        return LifecycleState.REOPENED
    if status in {"READY_FOR_RETEST", "VERIFICATION_PENDING"} or resolution == "VERIFYING":
        return LifecycleState.RETESTED
    if status in {"FIXED", "FIX_APPLIED"}:
        return LifecycleState.FIXED
    if status in {"IN_PROGRESS", "REMEDIATION_PROPOSED"}:
        return LifecycleState.IN_PROGRESS
    if status in {"APPROVED", "TRIAGED"}:
        return LifecycleState.ASSIGNED
    if status in {"ACCEPTED_RISK", "WONT_FIX"}:
        return LifecycleState.ACCEPTED_RISK
    return LifecycleState.DETECTED
