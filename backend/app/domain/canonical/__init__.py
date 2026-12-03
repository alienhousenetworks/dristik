"""Canonical finding layer (Phase 1 of docs/ENTERPRISE_REMEDIATION_PLAN.md).

One place answers, for every consumer (books, decks, narrators, API):
  * what evidence state a finding is in   -> ``resolve_evidence_state``
  * where it is in its fix lifecycle      -> ``resolve_lifecycle_state``
  * which pillar owns it                  -> ``owner_pillar``
  * whether it may be published           -> ``publishable_findings``
  * every count printed anywhere          -> ``canonical_counts``
"""

from app.domain.canonical.states import (
    EvidenceState,
    LifecycleState,
    resolve_evidence_state,
    resolve_lifecycle_state,
)
from app.domain.canonical.ownership import PILLARS, classify_pillars, owner_pillar
from app.domain.canonical.publishable import (
    CanonicalCounts,
    PublishableFinding,
    canonical_counts,
    finding_scope,
    publishable_findings,
)

__all__ = [
    "EvidenceState",
    "LifecycleState",
    "resolve_evidence_state",
    "resolve_lifecycle_state",
    "PILLARS",
    "classify_pillars",
    "owner_pillar",
    "CanonicalCounts",
    "PublishableFinding",
    "canonical_counts",
    "finding_scope",
    "publishable_findings",
]
