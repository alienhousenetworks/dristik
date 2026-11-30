"""
Dristik Modular Monolith: AEO (Answer Engine Optimization) Domain Agents.

Covers featured snippet extractability, conversational intent mapping,
and entity consensus across the open knowledge graph.
"""
from typing import Dict, Any, List
from app.agents.runtime.base import BaseAgent
from app.cognition.blackboard import CognitiveBlackboard


class DirectAnswerAgent(BaseAgent):
    """Audits page content readiness for Google featured snippets and voice search direct answers."""

    def __init__(self, model_router=None):
        super().__init__(
            agent_id="aeo.direct_answer.v3",
            capability="aeo_direct_answer",
            model_router=model_router,
        )

    async def run(self, blackboard: CognitiveBlackboard) -> Dict[str, Any]:
        pages = getattr(blackboard, "pages", []) or []
        faq_count = 0
        snippet_eligible_count = 0

        for p in pages:
            schemas = getattr(p, "schema_types", []) or []
            if any("faq" in s.lower() or "qa" in s.lower() for s in schemas):
                faq_count += 1
            # Check for concise definition paragraphs under H2s
            if getattr(p, "h2", None) and getattr(p, "word_count", 0) > 250:
                snippet_eligible_count += 1

        return {
            "agent_id": self.agent_id,
            "domain": "aeo",
            "specialty": "direct_answer",
            "status": "completed" if pages else "UNMEASURED",
            "observations": {
                "pages_audited": len(pages),
                "snippet_eligible_sections": snippet_eligible_count,
                "faq_sections_detected": faq_count,
                "faq_coverage_pct": round((faq_count / len(pages)) * 100.0, 1) if pages else None,
            },
            "claims": [],
        }


class ConversationalIntentAgent(BaseAgent):
    """Maps conversational queries and long-tail multi-phrase prompts to site landing pages."""

    def __init__(self, model_router=None):
        super().__init__(
            agent_id="aeo.conversational.v3",
            capability="aeo_conversational",
            model_router=model_router,
        )

    async def run(self, blackboard: CognitiveBlackboard) -> Dict[str, Any]:
        pages = getattr(blackboard, "pages", []) or []
        questions_found: List[str] = []
        interrogatives = ("what", "how", "why", "where", "when", "can", "is", "which", "does")

        for p in pages:
            headings = (getattr(p, "h2", []) or []) + (getattr(p, "h3", []) or [])
            for h in headings:
                clean = h.strip().lower()
                if clean.endswith("?") or any(clean.startswith(i + " ") for i in interrogatives):
                    if h.strip() not in questions_found:
                        questions_found.append(h.strip())

        stages = set()
        for q in questions_found:
            ql = q.lower()
            if any(k in ql for k in ("price", "pricing", "cost", "buy", "plan", "trial", "demo", "discount")):
                stages.add("Conversion")
            elif any(k in ql for k in ("vs", "versus", "compare", "best", "alternative", "better", "which")):
                stages.add("Evaluation")
            elif any(k in ql for k in ("cancel", "refund", "return", "support", "error", "fix", "troubleshoot", "setup")):
                stages.add("Support")
            else:
                stages.add("Discovery")

        return {
            "agent_id": self.agent_id,
            "domain": "aeo",
            "specialty": "conversational_intent",
            "status": "completed" if pages else "UNMEASURED",
            "observations": {
                "conversational_questions_addressed": len(questions_found),
                "sample_questions_detected": questions_found[:10],
                "journey_stages_covered": sorted(stages),
            },
            "claims": [],
        }


class EntityConsensusAgent(BaseAgent):
    """Verifies entity identity, unambiguous naming, and knowledge graph alignment."""

    def __init__(self, model_router=None):
        super().__init__(
            agent_id="aeo.entity_consensus.v3",
            capability="aeo_entity_consensus",
            model_router=model_router,
        )

    async def run(self, blackboard: CognitiveBlackboard) -> Dict[str, Any]:
        pages = getattr(blackboard, "pages", []) or []
        has_org_schema = False
        has_wikidata_link = False
        authority_domains = {
            "wikidata": ("wikidata.org/wiki/q", "wikidata.org/entity/q"),
            "wikipedia": ("wikipedia.org/wiki/",),
            "linkedin": ("linkedin.com/company/",),
            "crunchbase": ("crunchbase.com/organization/",),
            "github": ("github.com/",),
        }
        detected_authorities = set()

        for p in pages:
            schemas = getattr(p, "schema_types", []) or []
            if any("organization" in s.lower() or "corporation" in s.lower() for s in schemas):
                has_org_schema = True
            raw_schemas = getattr(p, "raw_schema", []) or []
            ext_links = getattr(p, "external_links", []) or []
            blob = f"{raw_schemas} {ext_links}".lower()
            for auth_name, needles in authority_domains.items():
                if any(n in blob for n in needles):
                    detected_authorities.add(auth_name)
                    if auth_name == "wikidata":
                        has_wikidata_link = True

        # Transparent signal-based confidence (Org schema=0.40 + up to 0.60 across 5 authority links)
        confidence = (
            round(min(1.0, (0.40 if has_org_schema else 0.0) + (0.15 * len(detected_authorities))), 2)
            if (has_org_schema or detected_authorities)
            else None
        )

        observations = {
            "entity_recognition_confidence": confidence,
            "wikidata_reconciliation_status": "LINKED_IN_DOM" if has_wikidata_link else "NOT_DETECTED",
            "organization_schema_present": has_org_schema,
            "authoritative_same_as_signals": sorted(detected_authorities),
        }

        return {
            "agent_id": self.agent_id,
            "domain": "aeo",
            "specialty": "entity_consensus",
            "status": "completed" if (has_org_schema or detected_authorities) else "UNMEASURED",
            "observations": observations,
            "claims": [],
        }


__all__ = [
    "DirectAnswerAgent",
    "ConversationalIntentAgent",
    "EntityConsensusAgent",
]
