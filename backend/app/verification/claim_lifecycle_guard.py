"""
End-to-End Claim Lifecycle Enforcement Guard.
Guarantees that claims rejected, contested, conflicted, or lacking evidence during
adversarial verification can never leak into executive reports as verified factual statements.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Tuple

BLOCKED_REPORT_STATUSES = frozenset({
    "REJECTED",
    "CONTESTED",
    "CONFLICTED",
    "INSUFFICIENT_EVIDENCE",
    "UNSUPPORTED",
    "HALLUCINATED",
})

ALLOWED_FACTUAL_STATUSES = frozenset({
    "VERIFIED",
    "PARTIALLY_VERIFIED",
    "OBSERVED",
    "CALCULATED",
})


def _extract_status(claim: Any) -> str:
    if isinstance(claim, dict):
        raw = claim.get("verification_status") or claim.get("status") or ""
    else:
        raw = getattr(claim, "verification_status", None) or getattr(claim, "status", None) or ""
    return str(raw).strip().upper()


def partition_claims_for_report(claims: Iterable[Any]) -> Tuple[List[Any], List[Any]]:
    """
    Split claims into (verified_for_report, quarantined_claims).
    Any claim in BLOCKED_REPORT_STATUSES is strictly quarantined and cannot surface as fact.
    """
    verified: List[Any] = []
    quarantined: List[Any] = []
    for claim in claims:
        status = _extract_status(claim)
        if status in BLOCKED_REPORT_STATUSES:
            quarantined.append(claim)
        elif not status or status in ALLOWED_FACTUAL_STATUSES:
            verified.append(claim)
        else:
            # Unknown or unverified states are quarantined rather than silently promoted.
            quarantined.append(claim)
    return verified, quarantined


def assert_no_blocked_claims_in_report(claims: Iterable[Any]) -> None:
    """Fail-closed gate used before finalizing executive reports."""
    leaked = [c for c in claims if _extract_status(c) in BLOCKED_REPORT_STATUSES]
    if leaked:
        raise ValueError(
            f"Claim lifecycle violation: {len(leaked)} rejected/contested claim(s) attempted to enter executive report."
        )
