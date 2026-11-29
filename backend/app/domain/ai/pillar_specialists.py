"""
Declarative mapping of pillar AI investigation responsibilities to existing
SPECIALIST_AGENTS_V3 entries (Phase 6.8).

Reuses the existing specialist workforce instead of creating duplicate agents.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3

PILLAR_AI_SPECIALIST_MAP: Dict[str, Tuple[str, ...]] = {
    "SEO": (
        "business.intent.v3",
        "content.topic_coverage.v3",
        "content.depth.v3",
        "seo.crawl.v3",
        "seo.indexability.v3",
        "seo.html.v3",
        "schema.validation.v3",
    ),
    "GEO": (
        "entity.graph.v3",
        "geo.citation_readiness.v3",
        "geo.extractability.v3",
        "geo.information_gain.v3",
        "ai_search.discoverability.v3",
        "competitor.citation_gap.v3",
    ),
    "AEO": (
        "aeo.question_discovery.v3",
        "aeo.intent_classification.v3",
        "aeo.direct_answer_box.v3",
        "aeo.entity_consensus.v3",
        "aeo.conversational_intent.v3",
    ),
    "CRO": (
        "business.discovery.v3",
        "business.commercial.v3",
        "cro.conversion.v3",
        "cro.form_friction.v3",
        "cro.pricing_psychology.v3",
        "trust.authority.v3",
        "ux.experience.v3",
    ),
    "COMPETITOR": (
        "competitor.head_to_head_parity.v3",
        "competitor.answer_bakeoff.v3",
        "competitor.feature_pricing_matrix.v3",
        "competitor.citation_gap.v3",
    ),
    "COMPLETE_AUDIT": (
        "strategy.executive.v3",
        "business.semantic_strategist.v3",
        "verification.adversarial.v3",
        "verification.contradiction.v3",
    ),
}


def get_pillar_specialists(pillar: str) -> Tuple[str, ...]:
    """Return the canonical registered specialist agent IDs for a pillar."""
    return PILLAR_AI_SPECIALIST_MAP.get(str(pillar or "").strip().upper(), ())


def validate_pillar_specialist_registry() -> List[str]:
    """Return any mapped specialist IDs missing from SPECIALIST_AGENTS_V3 (empty list = valid)."""
    missing: List[str] = []
    for pillar, agent_ids in PILLAR_AI_SPECIALIST_MAP.items():
        for aid in agent_ids:
            if aid not in SPECIALIST_AGENTS_V3:
                missing.append(f"{pillar}:{aid}")
    return missing
