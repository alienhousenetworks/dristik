"""Shared models for specialized enterprise audit verticals (Part 9)."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class VerticalProfile(str, Enum):
    ECOMMERCE = "ECOMMERCE"
    SAAS = "SAAS"
    LOCAL_BUSINESS = "LOCAL_BUSINESS"
    GENERAL = "GENERAL"


@dataclass
class VerticalSelection:
    selected_profile: VerticalProfile
    auto_detected_profile: VerticalProfile
    override_applied: bool = False
    selection_reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "selected_profile": self.selected_profile.value,
            "auto_detected_profile": self.auto_detected_profile.value,
            "override_applied": self.override_applied,
            "selection_reason": self.selection_reason,
        }


@dataclass
class VerticalCheckResult:
    check_id: str
    name: str
    status: str  # PASS | FAIL | PARTIAL | NOT_CONNECTED | UNMEASURED
    severity: str = "MEDIUM"
    evidence: str = ""
    affected_urls: List[str] = field(default_factory=list)
    recommendation: str = ""
    unlock_hint: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "check_id": self.check_id,
            "name": self.name,
            "status": self.status,
            "severity": self.severity,
            "evidence": self.evidence,
            "affected_urls": list(self.affected_urls),
            "recommendation": self.recommendation,
            "unlock_hint": self.unlock_hint,
        }


@dataclass
class VerticalAuditReport:
    profile: VerticalProfile
    selection: VerticalSelection
    checks: List[VerticalCheckResult] = field(default_factory=list)

    @property
    def summary(self) -> Dict[str, int]:
        counts = {"PASS": 0, "FAIL": 0, "PARTIAL": 0, "NOT_CONNECTED": 0, "UNMEASURED": 0}
        for c in self.checks:
            counts[c.status] = counts.get(c.status, 0) + 1
        return counts

    def to_dict(self) -> Dict[str, Any]:
        return {
            "profile": self.profile.value,
            "selection": self.selection.to_dict(),
            "total_checks": len(self.checks),
            "summary": self.summary,
            "checks": [c.to_dict() for c in self.checks],
        }
