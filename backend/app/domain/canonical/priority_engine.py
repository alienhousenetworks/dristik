"""Intelligent Prioritization Engine (Part 7.3 / Phase 8).

Ranks root causes and findings using 9 explicit factors:
  1. Severity
  2. Business relevance
  3. Number of affected URLs
  4. Number of affected templates
  5. Confidence
  6. Remediation effort (inverse)
  7. Cross-pillar impact
  8. Dependency (blockers boosted, blocked items demoted)
  9. Data quality

Outputs 5 distinct, customer-facing lanes:
  1. immediate_critical_fixes
  2. high_value_fixes
  3. technical_improvements
  4. content_improvements
  5. long_term_growth_opportunities
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from app.domain.canonical.root_cause_graph import RootCauseGraph, RootCauseNode

_SEV_WEIGHT = {"CRITICAL": 1.0, "HIGH": 0.78, "MEDIUM": 0.48, "LOW": 0.22, "INFO": 0.05}
_RELEVANCE_WEIGHT = {
    "CORE_REVENUE": 1.0,
    "CUSTOMER_ACQUISITION": 0.80,
    "BRAND_TRUST": 0.72,
    "COMPLIANCE": 0.75,
}
_CONF_WEIGHT = {"STRONG": 1.0, "VERIFIED": 1.0, "OBSERVED": 0.85, "LIKELY": 0.70, "UNCERTAIN": 0.40, "INCONCLUSIVE": 0.35}
_EFFORT_SCORE = {"LOW": 1.0, "MEDIUM": 0.65, "HIGH": 0.35}

_TECHNICAL_CATEGORIES = {"crawl_indexation_block", "performance_rendering", "security_trust_headers", "schema_entity_grounding"}
_CONTENT_CATEGORIES = {"content_architecture_headings"}


@dataclass
class PrioritizedAction:
    action_id: str
    root_cause_id: str
    title: str
    lane: str
    priority_score: float
    severity: str
    affected_pillars: List[str] = field(default_factory=list)
    affected_urls_count: int = 0
    affected_templates_count: int = 0
    effort: str = "MEDIUM"
    confidence: str = "LIKELY"
    blocked_by: List[str] = field(default_factory=list)
    blocks: List[str] = field(default_factory=list)
    why_first: str = ""
    recommended_action: str = ""
    success_criteria: str = ""
    factor_breakdown: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action_id": self.action_id,
            "root_cause_id": self.root_cause_id,
            "title": self.title,
            "lane": self.lane,
            "priority_score": self.priority_score,
            "severity": self.severity,
            "affected_pillars": list(self.affected_pillars),
            "affected_urls_count": self.affected_urls_count,
            "affected_templates_count": self.affected_templates_count,
            "effort": self.effort,
            "confidence": self.confidence,
            "blocked_by": list(self.blocked_by),
            "blocks": list(self.blocks),
            "why_first": self.why_first,
            "recommended_action": self.recommended_action,
            "success_criteria": self.success_criteria,
            "factor_breakdown": dict(self.factor_breakdown),
        }


@dataclass
class PriorityPlan:
    immediate_critical_fixes: List[PrioritizedAction] = field(default_factory=list)
    high_value_fixes: List[PrioritizedAction] = field(default_factory=list)
    technical_improvements: List[PrioritizedAction] = field(default_factory=list)
    content_improvements: List[PrioritizedAction] = field(default_factory=list)
    long_term_growth_opportunities: List[PrioritizedAction] = field(default_factory=list)

    @property
    def all_actions(self) -> List[PrioritizedAction]:
        return (
            self.immediate_critical_fixes
            + self.high_value_fixes
            + self.technical_improvements
            + self.content_improvements
            + self.long_term_growth_opportunities
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "immediate_critical_fixes": [a.to_dict() for a in self.immediate_critical_fixes],
            "high_value_fixes": [a.to_dict() for a in self.high_value_fixes],
            "technical_improvements": [a.to_dict() for a in self.technical_improvements],
            "content_improvements": [a.to_dict() for a in self.content_improvements],
            "long_term_growth_opportunities": [a.to_dict() for a in self.long_term_growth_opportunities],
        }


def _effort_bucket(effort_text: str) -> str:
    s = (effort_text or "").lower()
    if "day" in s or "week" in s or "high" in s:
        return "HIGH"
    if "2–4" in s or "1–2 hour" in s or "low" in s:
        return "LOW"
    return "MEDIUM"


def _assign_lane(node: RootCauseNode, score: float, effort: str) -> str:
    sev = node.highest_severity.upper()
    if sev == "CRITICAL" or (sev == "HIGH" and node.dependency_graph.get("blocks")):
        return "immediate_critical_fixes"
    if score >= 68.0 or (len(node.affected_pillars) >= 2 and sev in ("HIGH", "MEDIUM") and effort != "HIGH"):
        return "high_value_fixes"
    if node.category in _CONTENT_CATEGORIES:
        return "content_improvements"
    if node.category in _TECHNICAL_CATEGORIES:
        return "technical_improvements"
    return "long_term_growth_opportunities"


class PriorityEngine:
    """Deterministic 9-factor prioritization engine over a RootCauseGraph."""

    @classmethod
    def prioritize(
        cls,
        graph: RootCauseGraph,
        impact_by_finding: Optional[Dict[str, Any]] = None,
        *,
        data_quality: float = 0.85,
        templates_by_root_cause: Optional[Dict[str, int]] = None,
    ) -> PriorityPlan:
        impact_by_finding = impact_by_finding or {}
        templates_by_root_cause = templates_by_root_cause or {}
        dq = max(0.2, min(1.0, float(data_quality)))

        plan = PriorityPlan()
        scored: List[PrioritizedAction] = []

        for idx, node in enumerate(graph.nodes, start=1):
            sev = node.highest_severity.upper()
            sev_s = _SEV_WEIGHT.get(sev, 0.48)

            # Aggregate business relevance, confidence, and effort from linked impact profiles
            rel_s = 0.75
            conf_label = "OBSERVED" if node.primary_evidence else "LIKELY"
            effort_label = "MEDIUM"
            for fid in node.related_findings:
                imp = impact_by_finding.get(fid)
                if imp is None:
                    continue
                rel_val = str(getattr(getattr(imp, "business_relevance", None), "value", getattr(imp, "business_relevance", ""))).upper()
                rel_s = max(rel_s, _RELEVANCE_WEIGHT.get(rel_val, 0.75))
                c_val = str(getattr(getattr(imp, "confidence", None), "value", getattr(imp, "confidence", ""))).upper()
                if _CONF_WEIGHT.get(c_val, 0) > _CONF_WEIGHT.get(conf_label, 0):
                    conf_label = c_val
                effort_label = _effort_bucket(str(getattr(imp, "remediation_effort", "MEDIUM")))

            url_count = len(node.affected_urls)
            tpl_count = int(templates_by_root_cause.get(node.root_cause_id, 1 if url_count else 0))
            url_s = min(1.0, url_count / 10.0) if node.scope != "site" else 0.90
            tpl_s = min(1.0, tpl_count / 4.0) if tpl_count else 0.50
            conf_s = _CONF_WEIGHT.get(conf_label, 0.70)
            eff_s = _EFFORT_SCORE.get(effort_label, 0.65)
            xp_s = min(1.0, len(node.affected_pillars) / 4.0)
            blocks = list(node.dependency_graph.get("blocks", []))
            blocked_by = list(node.dependency_graph.get("blocked_by", []))
            dep_s = 1.0 if blocks else (0.45 if blocked_by else 0.70)

            composite = round(
                100.0
                * (
                    0.24 * sev_s
                    + 0.16 * rel_s
                    + 0.10 * url_s
                    + 0.06 * tpl_s
                    + 0.10 * conf_s
                    + 0.10 * eff_s
                    + 0.12 * xp_s
                    + 0.07 * dep_s
                    + 0.05 * dq
                ),
                1,
            )

            lane = _assign_lane(node, composite, effort_label)
            reasons = [f"{sev} severity"]
            if len(node.affected_pillars) >= 2:
                reasons.append(f"impacts {', '.join(node.affected_pillars)}")
            if blocks:
                reasons.append(f"unblocks {', '.join(blocks)}")
            if node.scope == "site":
                reasons.append("site-wide scope")
            elif url_count:
                reasons.append(f"{url_count} affected URL(s)")

            scored.append(
                PrioritizedAction(
                    action_id=f"ACT-{idx:03d}",
                    root_cause_id=node.root_cause_id,
                    title=node.title,
                    lane=lane,
                    priority_score=composite,
                    severity=sev,
                    affected_pillars=list(node.affected_pillars),
                    affected_urls_count=url_count,
                    affected_templates_count=tpl_count,
                    effort=effort_label,
                    confidence=conf_label,
                    blocked_by=blocked_by,
                    blocks=blocks,
                    why_first="; ".join(reasons),
                    recommended_action=node.recommended_remediation,
                    success_criteria=node.verification_procedure,
                    factor_breakdown={
                        "severity": sev_s,
                        "business_relevance": rel_s,
                        "affected_urls": url_s,
                        "affected_templates": tpl_s,
                        "confidence": conf_s,
                        "remediation_effort": eff_s,
                        "cross_pillar_impact": xp_s,
                        "dependency": dep_s,
                        "data_quality": dq,
                    },
                )
            )

        scored.sort(key=lambda a: (-a.priority_score, a.root_cause_id))
        for action in scored:
            getattr(plan, action.lane).append(action)
        return plan
