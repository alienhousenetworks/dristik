"""
Dristik Modular DAG Execution Engine & Activity Streamer
Defines formal Sections and Sub-sections (Nodes), resolves dependency prerequisites,
supports independent node execution, cooperative pause/stop, durable step-level resumption,
and structured real-time semantic activity logging.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set

from app.cognition.blackboard import CognitiveBlackboard

logger = logging.getLogger("dristik.pipeline_dag")

# A RUNNING step not updated for this long belongs to a worker that stopped (crash or restart).
STALE_RUNNING_AFTER = timedelta(hours=2)


def _store():
    from app.orchestration.pipeline_state_store import pipeline_state_store
    return pipeline_state_store


def _trace(analysis_id: str, kind: str, node_id: str, payload: Dict[str, Any]) -> None:
    try:
        from app.orchestration.pipeline_trace import record
        record(analysis_id, kind, node_id=node_id, payload=payload)
    except Exception:
        pass


class GraphNodeStatus(str, Enum):
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    PAUSED = "paused"
    SKIPPED = "skipped"


class ActivityEvent:
    def __init__(
        self,
        section_id: str,
        section_title: str,
        node_id: str,
        node_title: str,
        agent_name: str,
        status: str,
        action: str,
        summary: str,
        details: Optional[Dict[str, Any]] = None,
        cost_delta_usd: float = 0.0,
        evidence_count: int = 0,
    ):
        self.id = f"act_{uuid.uuid4().hex[:8]}"
        self.timestamp = datetime.now(timezone.utc).isoformat()
        self.section_id = section_id
        self.section_title = section_title
        self.node_id = node_id
        self.node_title = node_title
        self.agent_name = agent_name
        self.status = status  # running | success | warning | error | info
        self.action = action
        self.summary = summary
        self.details = details or {}
        self.cost_delta_usd = cost_delta_usd
        self.evidence_count = evidence_count

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ActivityEvent":
        ev = cls(
            section_id=data.get("section_id", ""),
            section_title=data.get("section_title", ""),
            node_id=data.get("node_id", ""),
            node_title=data.get("node_title", ""),
            agent_name=data.get("agent_name", ""),
            status=data.get("status", "info"),
            action=data.get("action", ""),
            summary=data.get("summary", ""),
            details=data.get("details") or {},
            cost_delta_usd=float(data.get("cost_delta_usd") or 0.0),
            evidence_count=int(data.get("evidence_count") or 0),
        )
        ev.id = data.get("id") or ev.id
        ev.timestamp = data.get("timestamp") or ev.timestamp
        return ev

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "timestamp": self.timestamp,
            "section_id": self.section_id,
            "section_title": self.section_title,
            "node_id": self.node_id,
            "node_title": self.node_title,
            "agent_name": self.agent_name,
            "status": self.status,
            "action": self.action,
            "summary": self.summary,
            "details": self.details,
            "cost_delta_usd": self.cost_delta_usd,
            "evidence_count": self.evidence_count,
        }


class DAGNode:
    def __init__(
        self,
        node_id: str,
        section_id: str,
        section_title: str,
        title: str,
        description: str,
        agent_name: str,
        dependencies: Optional[List[str]] = None,
    ):
        self.node_id = node_id
        self.section_id = section_id
        self.section_title = section_title
        self.title = title
        self.description = description
        self.agent_name = agent_name
        self.dependencies = dependencies or []


class GraphSectionDef:
    def __init__(self, section_id: str, title: str, description: str, order: int, node_ids: List[str]):
        self.section_id = section_id
        self.title = title
        self.description = description
        self.order = order
        self.node_ids = node_ids

    def to_dict(self) -> Dict[str, Any]:
        return {
            "section_id": self.section_id,
            "title": self.title,
            "description": self.description,
            "order": self.order,
            "node_ids": self.node_ids,
        }


# Canonical mapping from pillar abbreviation to section ID
PILLAR_TO_SECTION: Dict[str, str] = {
    "seo": "sec_seo",
    "geo": "sec_geo",
    "aeo": "sec_aeo",
    "cro": "sec_cro",
}

SECTION_TO_PILLAR: Dict[str, str] = {
    "sec_seo": "seo",
    "sec_geo": "geo",
    "sec_aeo": "aeo",
    "sec_cro": "cro",
    # Page copywriting is part of the SEO pillar (the full pipeline skips it when SEO is excluded).
    "sec_copywriting": "seo",
}

# Canonical registry of all 11 sections, in pipeline order: foundation, business, the four
# pillars, then the work that consumes them (copywriting, verification, remediation, reporting,
# monitoring).
SECTIONS_REGISTRY: List[GraphSectionDef] = [
    GraphSectionDef(
        section_id="sec_ingestion",
        title="1. Ingestion & Multi-Page Crawl",
        description="Plans the mission, crawls the target domain, extracts clean HTML, and populates raw DOM and external evidence.",
        order=1,
        node_ids=["node_mission_planning", "node_crawl", "node_dom_extraction", "node_dns_ssl_headers"],
    ),
    GraphSectionDef(
        section_id="sec_business_identity",
        title="2. Business Understanding & Entity Grounding",
        description="Resolves canonical entity, industry classification, ICP, value proposition and the competitive landscape.",
        order=2,
        node_ids=["node_entity_resolution", "node_icp_offer_profile", "node_competitive_intelligence"],
    ),
    GraphSectionDef(
        section_id="sec_seo",
        title="3. Search Engine Optimization (SEO)",
        description="Technical crawlability, indexability, on-page architecture and schema AST.",
        order=3,
        node_ids=[
            "node_schema_ld_json",
            "node_seo_crawl_indexing",
            "node_seo_technical_health",
            "node_seo_onpage_content",
            "node_seo_schema_ast",
        ],
    ),
    GraphSectionDef(
        section_id="sec_geo",
        title="4. Generative Engine Optimization (GEO)",
        description="Entity knowledge graphs, Wikidata grounding, local signals, LLM footprint and live AI visibility.",
        order=4,
        node_ids=[
            "node_geo_entity_grounding",
            "node_geo_local_signals",
            "node_geo_llm_footprint",
            "node_geo_live_visibility",
        ],
    ),
    GraphSectionDef(
        section_id="sec_aeo",
        title="5. Answer Engine Optimization (AEO)",
        description="AI answer engine citability, conversational query simulation, FAQ schema, and direct answer readiness.",
        order=5,
        node_ids=[
            "node_aeo_citability_matrix",
            "node_aeo_qa_readiness",
            "node_aeo_search_simulation",
        ],
    ),
    GraphSectionDef(
        section_id="sec_cro",
        title="6. Conversion Rate Optimization (CRO & UX)",
        description="Funnel friction, CTA hierarchy, value clarity, trust proof, form ergonomics, visual UX and live conversion tests.",
        order=6,
        node_ids=[
            "node_cro_cta_visibility",
            "node_cro_value_clarity",
            "node_cro_trust_and_forms",
            "node_cro_visual_ux",
            "node_cro_conversion_lab",
        ],
    ),
    GraphSectionDef(
        section_id="sec_synthesis",
        title="7. Verification, Scoring & Narrative",
        description="Adversarial verification of every claim, integrity gate, root causes, honest multi-pillar scores and the executive narrative.",
        order=7,
        node_ids=[
            "node_adversarial_critic",
            "node_integrity_gate",
            "node_causal_bottlenecks",
            "node_honest_scoring",
            "node_executive_narrative",
        ],
    ),
    GraphSectionDef(
        section_id="sec_copywriting",
        title="8. Copywriting & Page Intelligence",
        description="Turns the verified findings and executive strategy into rewritten copy: five specialist copywriters, plus page-by-page SEO and copy reports.",
        order=8,
        node_ids=["node_copywriting_fleet", "node_seo_page_intelligence"],
    ),
    GraphSectionDef(
        section_id="sec_remediation",
        title="9. Remediation & Action Roadmaps",
        description="AI remediation plan, ready-to-install code patches, and the 7/30/90-day roadmap with the top 10 actions.",
        order=9,
        node_ids=["node_ai_remediation", "node_code_patch_pack", "node_action_roadmap"],
    ),
    GraphSectionDef(
        section_id="sec_reporting",
        title="10. Reporting, Validation & Sealing",
        description="Claim ledger, report books and decks, the validation gate, and the cryptographic seal of the published report.",
        order=10,
        node_ids=["node_claim_ledger", "node_report_documents", "node_final_report_assembly", "node_manifest_seal"],
    ),
    GraphSectionDef(
        section_id="sec_monitoring",
        title="11. Monitoring & Outcomes",
        description="Regression against earlier runs, lifecycle revenue signals, and outcome rechecks scheduled at 30, 60 and 90 days.",
        order=11,
        node_ids=["node_regression_check", "node_lifecycle_revenue", "node_outcome_monitoring"],
    ),
]

NODES_REGISTRY: Dict[str, DAGNode] = {
    # --- 1. Foundation & Ingestion ---
    "node_crawl": DAGNode(
        node_id="node_crawl",
        section_id="sec_ingestion",
        section_title="1. Ingestion & Multi-Page Crawl",
        title="Multi-Page HTTP Crawler",
        description="Fetches target domain pages, checks status codes, TTFB, and response headers.",
        agent_name="CrawlerService",
        dependencies=[],
    ),
    "node_dom_extraction": DAGNode(
        node_id="node_dom_extraction",
        section_id="sec_ingestion",
        section_title="1. Ingestion & Multi-Page Crawl",
        title="DOM AST & Element Ingestion",
        description="Parses HTML structure, headings (H1/H2), word counts, CTAs, and internal/external link graphs.",
        agent_name="DomExtractor",
        dependencies=["node_crawl"],
    ),
    "node_dns_ssl_headers": DAGNode(
        node_id="node_dns_ssl_headers",
        section_id="sec_ingestion",
        section_title="1. Ingestion & Multi-Page Crawl",
        title="DNS, SSL/TLS & Security Headers",
        description="Inspects A/AAAA DNS records, SSL certificate issuer, HSTS, CSP, and transport security.",
        agent_name="ExternalEvidenceEnricher",
        dependencies=["node_dom_extraction"],
    ),

    # --- 2. Business Identity & Grounding ---
    "node_entity_resolution": DAGNode(
        node_id="node_entity_resolution",
        section_id="sec_business_identity",
        section_title="2. Business Understanding & Entity Grounding",
        title="Brand & Canonical Entity Resolver",
        description="Resolves legal and commercial brand identity, official domain, and industry category.",
        agent_name="UniversalEntityResolver",
        dependencies=["node_dom_extraction"],
    ),
    "node_icp_offer_profile": DAGNode(
        node_id="node_icp_offer_profile",
        section_id="sec_business_identity",
        section_title="2. Business Understanding & Entity Grounding",
        title="ICP & Value Proposition Profiler",
        description="Identifies target audience, core buyer pain points, and commercial value propositions.",
        agent_name="BusinessUnderstandingOrchestrator",
        dependencies=["node_entity_resolution"],
    ),

    # --- 3. SEO Pillar ---
    "node_seo_crawl_indexing": DAGNode(
        node_id="node_seo_crawl_indexing",
        section_id="sec_seo",
        section_title="3. Search Engine Optimization (SEO)",
        title="Crawlability, Status Codes & Indexation",
        description="Audits robots.txt, XML sitemaps, canonical links, HTTP codes, redirect chains, and index coverage.",
        agent_name="TechnicalSeoSpecialists",
        dependencies=["node_dom_extraction", "node_entity_resolution"],
    ),
    "node_seo_technical_health": DAGNode(
        node_id="node_seo_technical_health",
        section_id="sec_seo",
        section_title="3. Search Engine Optimization (SEO)",
        title="Core Web Vitals & Transport Health",
        description="Audits LCP, INP, CLS field diagnostics, TTFB, asset caching, compression, and mobile rendering.",
        agent_name="PerformanceSecuritySpecialists",
        dependencies=["node_seo_crawl_indexing"],
    ),
    "node_seo_onpage_content": DAGNode(
        node_id="node_seo_onpage_content",
        section_id="sec_seo",
        section_title="3. Search Engine Optimization (SEO)",
        title="On-Page Hierarchy & Semantic Content",
        description="Audits title tags, meta descriptions, H1-H6 heading trees, word counts, and semantic landmarks.",
        agent_name="OnPageContentSpecialists",
        dependencies=["node_seo_crawl_indexing", "node_icp_offer_profile"],
    ),
    "node_seo_schema_ast": DAGNode(
        node_id="node_seo_schema_ast",
        section_id="sec_seo",
        section_title="3. Search Engine Optimization (SEO)",
        title="Schema.org JSON-LD Structured Data",
        description="Extracts JSON-LD script blocks, parses Schema AST, validates entity types, and checks graph links.",
        agent_name="SchemaAstValidator",
        dependencies=["node_dom_extraction"],
    ),
    "node_seo_page_intelligence": DAGNode(
        node_id="node_seo_page_intelligence",
        section_id="sec_seo",
        section_title="3. Search Engine Optimization (SEO)",
        title="Page-by-Page SEO & Copywriting Rewrites",
        description="Generates per-URL action reports, title tag upgrades, and character-safe hero copy rewrites.",
        agent_name="PageIntelligenceAgent",
        dependencies=["node_seo_onpage_content"],
    ),

    # --- 4. GEO Pillar ---
    "node_geo_entity_grounding": DAGNode(
        node_id="node_geo_entity_grounding",
        section_id="sec_geo",
        section_title="4. Generative Engine Optimization (GEO)",
        title="Wikidata & Entity Knowledge Graph",
        description="Grounds entity identity across Wikidata triples, brand knowledge panels, and authoritative sources.",
        agent_name="GeoEntityGraphSpecialists",
        dependencies=["node_entity_resolution"],
    ),
    "node_geo_local_signals": DAGNode(
        node_id="node_geo_local_signals",
        section_id="sec_geo",
        section_title="4. Generative Engine Optimization (GEO)",
        title="Local Grounding & Regional Authority",
        description="Audits multi-location NAP consistency, GBP signals, regional relevance, and geographic grounding.",
        agent_name="GeoLocalSpecialists",
        dependencies=["node_geo_entity_grounding", "node_icp_offer_profile"],
    ),
    "node_geo_llm_footprint": DAGNode(
        node_id="node_geo_llm_footprint",
        section_id="sec_geo",
        section_title="4. Generative Engine Optimization (GEO)",
        title="Generative Citability & Brand Footprint",
        description="Evaluates LLM parsability, semantic chunking, factual grounding, and brand presence in AI models.",
        agent_name="GeoCitabilitySpecialists",
        dependencies=["node_geo_entity_grounding"],
    ),

    # --- 5. AEO Pillar ---
    "node_aeo_citability_matrix": DAGNode(
        node_id="node_aeo_citability_matrix",
        section_id="sec_aeo",
        section_title="5. Answer Engine Optimization (AEO)",
        title="AI Answer Citability & Readability Matrix",
        description="Tests AI answer readiness across ChatGPT, Perplexity, Claude, and Gemini with hallucination defense.",
        agent_name="AeoCitabilitySpecialists",
        dependencies=["node_dom_extraction", "node_icp_offer_profile"],
    ),
    "node_aeo_qa_readiness": DAGNode(
        node_id="node_aeo_qa_readiness",
        section_id="sec_aeo",
        section_title="5. Answer Engine Optimization (AEO)",
        title="Direct Q&A & Semantic FAQ Readiness",
        description="Audits direct answer sentence density, FAQPage schema markup, and conversational query resolution.",
        agent_name="AeoFaqSpecialists",
        dependencies=["node_aeo_citability_matrix"],
    ),
    "node_aeo_search_simulation": DAGNode(
        node_id="node_aeo_search_simulation",
        section_id="sec_aeo",
        section_title="5. Answer Engine Optimization (AEO)",
        title="Synthetic Commercial Query Simulation",
        description="Simulates realistic commercial buyer inquiries across AI answer engines to measure recommendation share.",
        agent_name="AISearchSimulationEngine",
        dependencies=["node_icp_offer_profile", "node_aeo_citability_matrix"],
    ),

    # --- 6. CRO Pillar ---
    "node_cro_cta_visibility": DAGNode(
        node_id="node_cro_cta_visibility",
        section_id="sec_cro",
        section_title="6. Conversion Rate Optimization (CRO & UX)",
        title="Primary CTA Hierarchy & Friction",
        description="Evaluates primary CTA visibility, above-the-fold prominence, layout distraction, and conversion pathways.",
        agent_name="CroCtaSpecialists",
        dependencies=["node_dom_extraction", "node_icp_offer_profile"],
    ),
    "node_cro_value_clarity": DAGNode(
        node_id="node_cro_value_clarity",
        section_id="sec_cro",
        section_title="6. Conversion Rate Optimization (CRO & UX)",
        title="Value Proposition & Commercial Clarity",
        description="Measures 5-second headline comprehension, ICP alignment, offer transparency, and pricing access.",
        agent_name="CroValuePropSpecialists",
        dependencies=["node_icp_offer_profile"],
    ),
    "node_cro_trust_and_forms": DAGNode(
        node_id="node_cro_trust_and_forms",
        section_id="sec_cro",
        section_title="6. Conversion Rate Optimization (CRO & UX)",
        title="Social Proof, Trust Proof & Form Usability",
        description="Audits customer testimonials, trust badges, security seals, return policies, and form input friction.",
        agent_name="CroTrustFormSpecialists",
        dependencies=["node_cro_cta_visibility"],
    ),

    # --- 7. Executive Synthesis & Verification ---
    "node_adversarial_critic": DAGNode(
        node_id="node_adversarial_critic",
        section_id="sec_synthesis",
        section_title="7. Executive Synthesis, Scoring & Patches",
        title="Adversarial Critic & Contradiction Detection",
        description="Runs once all four pillars (SEO, GEO, AEO, CRO) have reported: cross-examines every specialist claim against ground-truth DOM evidence and flags unbacked assertions.",
        agent_name="CriticAgent",
        # Waits for the last step of every pillar chain, so verification starts only when SEO, GEO,
        # AEO and CRO have all produced their claims. Only original steps are listed, so audits
        # recorded before the newer steps existed can still run verification.
        dependencies=[
            "node_seo_technical_health",
            "node_seo_onpage_content",
            "node_seo_schema_ast",
            "node_geo_local_signals",
            "node_geo_llm_footprint",
            "node_aeo_qa_readiness",
            "node_aeo_search_simulation",
            "node_cro_value_clarity",
            "node_cro_trust_and_forms",
        ],
    ),
    "node_integrity_gate": DAGNode(
        node_id="node_integrity_gate",
        section_id="sec_synthesis",
        section_title="7. Executive Synthesis, Scoring & Patches",
        title="Zero-Fake Evidence Integrity Gate",
        description="Verifies that all claims link to measured cryptographic evidence hashes and enforces strict provenance.",
        agent_name="IntegrityGate",
        dependencies=["node_adversarial_critic"],
    ),
    "node_causal_bottlenecks": DAGNode(
        node_id="node_causal_bottlenecks",
        section_id="sec_synthesis",
        section_title="7. Executive Synthesis, Scoring & Patches",
        title="Causal Graph & Bottleneck Isolation",
        description="Identifies the single highest-leverage growth blocker holding back organic traffic and conversions.",
        agent_name="CausalReasoningEngine",
        dependencies=["node_integrity_gate"],
    ),
    "node_honest_scoring": DAGNode(
        node_id="node_honest_scoring",
        section_id="sec_synthesis",
        section_title="7. Executive Synthesis, Scoring & Patches",
        title="Honest Multi-Pillar Scoring Engine",
        description="Computes 0-100 scores for Human Ease of Use, Google Search Code, and AI Citability Readiness.",
        agent_name="ScoringEngine",
        dependencies=["node_causal_bottlenecks"],
    ),
    "node_executive_narrative": DAGNode(
        node_id="node_executive_narrative",
        section_id="sec_synthesis",
        section_title="7. Executive Synthesis, Scoring & Patches",
        title="C-Suite Executive Narrative Synthesis",
        description="Compiles high-level strategic narrative, trade-offs, strengths, blockers, and what to ignore.",
        agent_name="NarrativeGenerator",
        dependencies=["node_honest_scoring"],
    ),
    "node_code_patch_pack": DAGNode(
        node_id="node_code_patch_pack",
        section_id="sec_synthesis",
        section_title="7. Executive Synthesis, Scoring & Patches",
        title="Ready-to-Install Code Patch Pack",
        description="Generates production schema.jsonld, semantic FAQ code, and drop-in developer copy patches.",
        agent_name="PatchPackGenerator",
        dependencies=["node_executive_narrative"],
    ),
    "node_final_report_assembly": DAGNode(
        node_id="node_final_report_assembly",
        section_id="sec_synthesis",
        section_title="7. Executive Synthesis, Scoring & Patches",
        title="Report Packaging & Validation Gate",
        description="Assembles executive report, validates integrity schema, and finalizes audit state.",
        agent_name="ValidationGate",
        dependencies=["node_executive_narrative", "node_code_patch_pack"],
    ),

    # --- Backward-Compatibility Aliases ---
    "node_schema_ld_json": DAGNode(
        node_id="node_schema_ld_json",
        section_id="sec_seo",
        section_title="3. Search Engine Optimization (SEO)",
        title="Schema.org JSON-LD Parser",
        description="Legacy alias for Schema.org JSON-LD parser.",
        agent_name="SchemaAstValidator",
        dependencies=["node_dom_extraction"],
    ),
    "node_specialist_wave_1": DAGNode(
        node_id="node_specialist_wave_1",
        section_id="sec_seo",
        section_title="3. Search Engine Optimization (SEO)",
        title="Technical SEO & Crawlability (Wave 1)",
        description="Legacy alias for Wave 1 Technical SEO specialists.",
        agent_name="TechnicalSeoSpecialists",
        dependencies=["node_dom_extraction"],
    ),
    "node_specialist_wave_2": DAGNode(
        node_id="node_specialist_wave_2",
        section_id="sec_seo",
        section_title="3. Search Engine Optimization (SEO)",
        title="Schema AST & On-Page Content (Wave 2)",
        description="Legacy alias for Wave 2 On-Page Content specialists.",
        agent_name="OnPageSchemaSpecialists",
        dependencies=["node_specialist_wave_1"],
    ),
    "node_specialist_wave_3": DAGNode(
        node_id="node_specialist_wave_3",
        section_id="sec_cro",
        section_title="6. Conversion Rate Optimization (CRO & UX)",
        title="CRO, UX Conversion & Trust Proof (Wave 3)",
        description="Legacy alias for Wave 3 CRO specialists.",
        agent_name="CroExperienceSpecialists",
        dependencies=["node_specialist_wave_2"],
    ),
    "node_specialist_wave_4": DAGNode(
        node_id="node_specialist_wave_4",
        section_id="sec_aeo",
        section_title="5. Answer Engine Optimization (AEO)",
        title="GEO & Answer Engine Citability (Wave 4)",
        description="Legacy alias for Wave 4 GEO/AEO specialists.",
        agent_name="GeoAeoSpecialists",
        dependencies=["node_specialist_wave_3"],
    ),
    "node_page_intelligence": DAGNode(
        node_id="node_page_intelligence",
        section_id="sec_seo",
        section_title="3. Search Engine Optimization (SEO)",
        title="Page-by-Page SEO & Copywriting Rewrites",
        description="Legacy alias for PageIntelligenceAgent.",
        agent_name="PageIntelligenceAgent",
        dependencies=["node_specialist_wave_4"],
    ),
    "node_ai_search_simulation": DAGNode(
        node_id="node_ai_search_simulation",
        section_id="sec_aeo",
        section_title="5. Answer Engine Optimization (AEO)",
        title="Synthetic Commercial Query Simulation",
        description="Legacy alias for AISearchSimulationEngine.",
        agent_name="AISearchSimulationEngine",
        dependencies=["node_icp_offer_profile"],
    ),
}


# ---------------------------------------------------------------------------
# Standalone (manual) execution contract
# ---------------------------------------------------------------------------


def _node(node_id: str, title: str, description: str, agent_name: str, dependencies: List[str]) -> DAGNode:
    return DAGNode(node_id=node_id, section_id="", section_title="", title=title, description=description,
                   agent_name=agent_name, dependencies=dependencies)


# Steps that the full pipeline always ran but that had no node of their own. Their section is set
# from SECTIONS_REGISTRY below. Only new steps depend on them, so audits recorded before they
# existed keep every original step runnable.
NODES_REGISTRY.update({
    "node_mission_planning": _node(
        "node_mission_planning", "Mission Planning & Hypotheses",
        "Sets the audit objective, budget and capability lists, then pre-registers testable hypotheses from the crawled pages.",
        "MissionDirector", []),
    "node_competitive_intelligence": _node(
        "node_competitive_intelligence", "Competitive Intelligence Layer",
        "Builds the competitive evidence graph and competitive report from the business profile, crawled pages and observatory records.",
        "CompetitiveIntelligenceEngine", ["node_icp_offer_profile"]),
    "node_geo_live_visibility": _node(
        "node_geo_live_visibility", "Live AI Visibility & Citation Tracking",
        "Asks live AI engines unbranded buyer questions and measures how often the brand is cited; computes the AI visibility index.",
        "AiCitationTracker", ["node_icp_offer_profile"]),
    "node_cro_visual_ux": _node(
        "node_cro_visual_ux", "Visual UX Inspection",
        "Inspects rendered pages across desktop, tablet and mobile viewports for layout and usability problems.",
        "VisualUxInspector", ["node_dom_extraction"]),
    "node_cro_conversion_lab": _node(
        "node_cro_conversion_lab", "Conversion Lab & Tag Manager",
        "Static conversion discovery on every page, authorised live Playwright tests on key pages, and inspection of published tag containers.",
        "ConversionLab", ["node_cro_cta_visibility"]),
    "node_copywriting_fleet": _node(
        "node_copywriting_fleet", "Specialist Copywriting Fleet",
        "Five copywriters (SEO, GEO, CRO, clarity, section) rewrite copy from the verified findings, the executive strategy and the business profile.",
        "CopywritingSpecialists", ["node_icp_offer_profile", "node_seo_onpage_content", "node_executive_narrative"]),
    "node_ai_remediation": _node(
        "node_ai_remediation", "AI Remediation Plan",
        "Synthesises tech-stack-aware fixes for every strategic finding across SEO, GEO, AEO, CRO and competitors, with deterministic fallbacks.",
        "AiRemediationSynthesizer", ["node_executive_narrative"]),
    "node_action_roadmap": _node(
        "node_action_roadmap", "7/30/90-Day Roadmap & Top 10 Actions",
        "Sequences the fixes into 7, 30 and 90-day roadmaps and a top-10 action plan ranked by impact.",
        "RoadmapBuilder", ["node_ai_remediation"]),
    "node_claim_ledger": _node(
        "node_claim_ledger", "Claim Ledger",
        "Records every published claim with its source provenance so each statement in the report is traceable.",
        "ClaimLedgerBuilder", ["node_honest_scoring"]),
    "node_report_documents": _node(
        "node_report_documents", "Report Books & Decks",
        "Writes chapter narratives for the audit books and the five PDF reports and slide decks (deck agents).",
        "ReportDocumentAgents", ["node_executive_narrative"]),
    "node_manifest_seal": _node(
        "node_manifest_seal", "Cryptographic Seal",
        "Seals the evidence manifest and canonical scorecard so any later edit, insertion or removal is detectable.",
        "ManifestSealer", ["node_final_report_assembly"]),
    "node_regression_check": _node(
        "node_regression_check", "Regression Check",
        "Compares this run with earlier snapshots of the domain and flags regressions.",
        "RegressionDetector", ["node_honest_scoring"]),
    "node_lifecycle_revenue": _node(
        "node_lifecycle_revenue", "Lifecycle Revenue Signals",
        "Synthesises lifecycle revenue intelligence using the real connection state of GSC, GA4 and CRM.",
        "LifecycleService", ["node_honest_scoring"]),
    "node_outcome_monitoring": _node(
        "node_outcome_monitoring", "Outcome Monitoring (30/60/90 days)",
        "Schedules rechecks of this audit's findings at 30, 60 and 90 days to measure what changed after fixes.",
        "OutcomeScheduler", ["node_final_report_assembly"]),
})

# Every sectioned step takes its section id and title from SECTIONS_REGISTRY (single source of truth).
for _sec in SECTIONS_REGISTRY:
    for _nid in _sec.node_ids:
        NODES_REGISTRY[_nid].section_id = _sec.section_id
        NODES_REGISTRY[_nid].section_title = _sec.title


# Steps whose output only becomes customer-visible through the full pipeline's
# report assembly, validation gate and cryptographic seal. Running them in
# isolation would mark them "completed" without changing the published report,
# so they are refused outside a full pipeline run ("Run All").
PIPELINE_ONLY_NODES: Set[str] = {
    "node_executive_narrative",
    "node_code_patch_pack",
    "node_final_report_assembly",
    # Steps whose output only exists inside a full run (live engine queries, report assembly,
    # sealing). Running them alone could not change the published report.
    "node_mission_planning",
    "node_competitive_intelligence",
    "node_geo_live_visibility",
    "node_cro_visual_ux",
    "node_cro_conversion_lab",
    "node_ai_remediation",
    "node_action_roadmap",
    "node_claim_ledger",
    "node_report_documents",
    "node_manifest_seal",
    "node_regression_check",
    "node_lifecycle_revenue",
}

# Every runtime specialist in SPECIALIST_AGENTS_V3 is owned by exactly one
# section step, so running all seven sections exercises the whole workforce.
# Within a step, agents execute in global dependency (topological) order.
# Enforced by tests/test_pipeline_node_contract.py.
NODE_AGENT_MAP: Dict[str, List[str]] = {
    # 2. Business identity
    "node_icp_offer_profile": [
        "business.master_router.v3",
        "business.discovery.v3",
        "business.offering.v3",
        "business.icp.v3",
        "business.intent.v3",
        "business.commercial.v3",
        "business.semantic_strategist.v3",
    ],
    # 3. SEO
    "node_seo_crawl_indexing": [
        "seo.crawl.v3",
        "seo.indexability.v3",
        "seo.drift.v3",
        "crawl.rendering_hydration.v3",
        "crawl.international_hreflang.v3",
        "seo.specialized.programmatic.v3",
    ],
    "node_seo_technical_health": [
        "seo.security.v3",
        "seo.performance.v3",
        "seo.assets.v3",
        "seo.specialized.accessibility.v3",
        "seo.specialized.policy_compliance.v3",
        "seo.specialized.governance.v3",
        "competitor.head_to_head_parity.v3",
    ],
    "node_seo_onpage_content": [
        "seo.html.v3",
        "seo.internal_links.v3",
        "content.depth.v3",
        "content.eeat.v3",
        "content.quality.v3",
        "content.topic_coverage.v3",
        "content.cannibalization.v3",
        "seo.cluster.v3",
        "seo.sxo.v3",
        "seo.specialized.news.v3",
        "seo.specialized.video.v3",
        "seo.specialized.saas_b2b.v3",
        "seo.specialized.forecasting.v3",
    ],
    "node_seo_schema_ast": [
        "schema.validation.v3",
        "entity.graph.v3",
        "seo.ecommerce.v3",
        "seo.specialized.ecommerce.v3",
        "seo.specialized.local.v3",
        "seo.specialized.international.v3",
        "seo.specialized.app.v3",
    ],
    # 4. GEO
    "node_geo_entity_grounding": [
        "entity.knowledge_graph.v3",
        "geo.entity_consistency.v3",
        "geo.brand_mention.v3",
        "geo.brand_hallucination.v3",
        "geo.offsite_evidence.v3",
    ],
    "node_geo_local_signals": [
        "geo.extractability.v3",
        "geo.information_gain.v3",
        "seo.maps_intelligence.v3",
        "geo.technical_auditor.v3",
        "geo.crawler_diagnostics.v3",
    ],
    "node_geo_llm_footprint": [
        "geo.structure.v3",
        "seo.agentic_readiness.v3",
        "geo.multimodal_citation.v3",
        "geo.source_freshness.v3",
        "geo.prompt_discovery.v3",
        "geo.benchmark_orchestrator.v3",
        "geo.recommendation_intelligence.v3",
        "geo.measurement_analyst.v3",
        "geo.competitive_analyst.v3",
        "geo.citation_gap.v3",
        "geo.referral_analyst.v3",
    ],
    # 5. AEO
    "node_aeo_citability_matrix": [
        "geo.citation_readiness.v3",
        "aeo.direct_answer_box.v3",
        "aeo.entity_consensus.v3",
        "competitor.citation_gap.v3",
        "aeo.answer_quality.v3",
        "aeo.factual_verification.v3",
        "aeo.passage_analysis.v3",
        "aeo.technical_eligibility.v3",
        "aeo.source_attribution.v3",
        "aeo.citation_analysis.v3",
        "aeo.brand_accuracy.v3",
        "geo.citation_intelligence.v3",
        "geo.remediation_planner.v3",
    ],
    "node_aeo_qa_readiness": [
        "ai_search.discoverability.v3",
        "ai_search.chatgpt.v3",
        "ai_search.perplexity.v3",
        "ai_search.google.v3",
        "ai_search.cross_engine.v3",
        "aeo.conversational_intent.v3",
        "competitor.answer_bakeoff.v3",
        "aeo.question_discovery.v3",
        "aeo.intent_classification.v3",
        "aeo.question_clustering.v3",
        "aeo.live_benchmark.v3",
        "aeo.competitive_intelligence.v3",
        "aeo.business_attribution.v3",
        "aeo.remediation_planner.v3",
    ],
    # 6. CRO
    "node_cro_cta_visibility": [
        "cro.three_second_hook.v3",
        "cro.conversion.v3",
        "ux.experience.v3",
    ],
    "node_cro_value_clarity": [
        "cro.pricing_psychology.v3",
        "competitor.feature_pricing_matrix.v3",
    ],
    "node_cro_trust_and_forms": [
        "cro.form_friction.v3",
        "cro.social_proof_depth.v3",
        "trust.authority.v3",
    ],
    # 7. Synthesis
    "node_adversarial_critic": ["verification.adversarial.v3", "geo.verification_engine.v3"],
    "node_causal_bottlenecks": ["verification.contradiction.v3"],
    # Copywriters depend on the executive strategy, so they share its step. Like the narrative,
    # their output is only published through a full pipeline run.
    "node_executive_narrative": [
        "strategy.executive.v3",
    ],
    # 7. Copywriting
    "node_copywriting_fleet": [
        "copywriting.seo.v3",
        "copywriting.geo.v3",
        "copywriting.cro.v3",
        "copywriting.clarity.v3",
        "copywriting.section.v3",
    ],
}


class WorkerDef:
    """An engine, gate or agent the pipeline runs inside a step that is not a runtime specialist."""

    def __init__(self, worker_id: str, name: str, mode: str, description: str):
        self.worker_id = worker_id  # trace id: "worker.<name>"
        self.name = name
        self.mode = mode  # "code" | "ai" | "hybrid"
        self.description = description

    def to_dict(self) -> Dict[str, Any]:
        return {"worker_id": self.worker_id, "name": self.name, "mode": self.mode, "description": self.description}


def _w(key: str, name: str, mode: str, description: str) -> WorkerDef:
    return WorkerDef(f"worker.{key}", name, mode, description)


# Workers per step, in the order the pipeline runs them. Traced with pipeline_trace.worker_run.
WORKERS_REGISTRY: Dict[str, List[WorkerDef]] = {
    "node_mission_planning": [
        _w("mission_director", "Mission Director", "code", "Creates the mission: objective, page budget and the capability lists for this audit type."),
        _w("hypothesis_seed", "Hypothesis Engine", "code", "Pre-registers testable hypotheses from the crawled pages before any reasoning starts."),
    ],
    "node_crawl": [
        _w("crawler", "Crawler Service", "code", "SSRF-checked crawl with httpx; Playwright or Firecrawl when HTML is thin. Fetches robots.txt and sitemaps."),
    ],
    "node_dom_extraction": [
        _w("evidence_graph", "Evidence Graph Builder", "code", "Writes site, page and heading nodes; every observation is stored with a SHA-256 hash and selector."),
    ],
    "node_dns_ssl_headers": [
        _w("external_evidence", "External Evidence Enricher", "code", "DNS, TLS, security headers and CrUX field data for the domain."),
    ],
    "node_schema_ld_json": [
        _w("capability_wave", "Tier-1 Capability Wave", "code", "Code-only pre-pass: discovery, indexability, links, performance, security, assets, mobile, schema, Open Graph, readability."),
        _w("deterministic_analyzers", "Deterministic Analyzers", "code", "18 Python analyzers producing raw findings for the AI specialists to review."),
    ],
    "node_entity_resolution": [
        _w("entity_resolver", "Universal Entity Resolver", "code", "Sets the canonical business name and industry from the crawled pages."),
    ],
    "node_icp_offer_profile": [
        _w("business_understanding", "Business Understanding Orchestrator", "ai", "Compares the declared site type with the detected one and can raise an identity contradiction."),
        _w("business_intelligence_layer", "Business Intelligence Layer", "ai", "One AI pass that profiles business model, ICP, offering and intent for the business specialists. Runs when this step is run on its own; a full run uses Business Understanding only."),
    ],
    "node_competitive_intelligence": [
        _w("competitive_graph", "Competitive Evidence Graph", "code", "Links your pages and claims to competitor evidence and observatory records."),
        _w("competitive_report", "Competitive Intelligence Engine", "hybrid", "Builds the competitive report: positioning, gaps and where competitors win."),
    ],
    "node_geo_live_visibility": [
        _w("ai_visibility_monitor", "Live AI Visibility Monitor", "ai", "Runs unbranded buyer questions on live AI engines and measures the citation rate."),
        _w("visibility_index", "AI Visibility Index Calculator", "code", "Combines measured citations and on-page readiness into the AI visibility index."),
    ],
    "node_aeo_qa_readiness": [
        _w("question_sandbox", "Dynamic Question Sandbox", "ai", "Generates and evaluates the buyer-question set used for AEO coverage."),
    ],
    "node_aeo_search_simulation": [
        _w("search_simulator", "AI Search Simulator", "ai", "Simulates six commercial buyer questions against your content (simulation, not live measurement)."),
    ],
    "node_cro_visual_ux": [
        _w("visual_ux", "Visual UX Inspector", "code", "Renders key pages in three viewports and checks layout, tap targets and visual hierarchy."),
    ],
    "node_cro_conversion_lab": [
        _w("conversion_lab", "Conversion Lab", "hybrid", "Static conversion discovery on every page, authorised live form and checkout tests on the key pages, and Tag Manager container inspection for tracking gaps."),
    ],
    "node_seo_page_intelligence": [
        _w("page_intelligence", "Page Intelligence Agent", "ai", "Writes a per-URL SEO report and runs the five copywriting cards on each page."),
    ],
    "node_adversarial_critic": [
        _w("critic", "Adversarial Critic", "ai", "Cross-examines every specialist, AEO and copywriting claim; rejects or deflates unsupported ones."),
        _w("contradiction_engine", "Contradiction Engine", "code", "Finds claims that contradict each other and routes them for resolution."),
        _w("gap_detector", "Evidence Gap Detector", "code", "Flags marketing claims on the site that have no corroborating evidence."),
    ],
    "node_integrity_gate": [
        _w("integrity_gate", "Zero-Fake Integrity Gate", "code", "Purges dangling evidence references and holds guessing-but-critical claims."),
    ],
    "node_causal_bottlenecks": [
        _w("causal_engine", "Causal Reasoning Engine", "ai", "Isolates the primary root-cause growth bottlenecks behind the findings."),
        _w("hypothesis_evaluator", "Hypothesis Evaluator", "code", "Scores the pre-registered hypotheses against the evidence now collected."),
        _w("opportunity_detector", "Opportunity Detector", "code", "Surfaces growth opportunities from the verified findings."),
    ],
    "node_honest_scoring": [
        _w("decision_engine", "Decision Engine", "code", "Merges specialist claims and deterministic rules into deduplicated findings."),
        _w("scoring_engine", "Scoring Engine", "code", "Computes category scores and the honest Human / Google / AI-readiness views."),
        _w("confidence_engine", "Confidence Engine", "code", "Attaches coverage and model confidence to the scores."),
    ],
    "node_executive_narrative": [
        _w("synthesizer", "Synthesizer", "ai", "Writes the C-suite story from verified claims only."),
        _w("narrative_generator", "Narrative Generator", "hybrid", "Assembles the report narrative over the final finding set."),
    ],
    "node_ai_remediation": [
        _w("ai_remediation", "AI Remediation Synthesizer", "ai", "Writes tech-stack-aware code and content fixes for each strategic finding."),
        _w("remediation_planner", "Remediation Planner", "code", "Deterministic remediation plan used for any finding the AI did not cover."),
    ],
    "node_code_patch_pack": [
        _w("patch_engine", "Patch Engine", "code", "Generates installable patches (schema, metadata, FAQ, llms.txt, robots.txt) and learns from past outcomes."),
    ],
    "node_action_roadmap": [
        _w("roadmap_ai", "AI Roadmap Synthesizer", "ai", "Sequences fixes into 7/30/90-day roadmaps and a top-10 plan."),
        _w("roadmap_builder", "Roadmap Builder", "code", "Deterministic roadmap and top-10 actions when the AI roadmap is unavailable."),
    ],
    "node_claim_ledger": [
        _w("claim_ledger", "Claim Ledger Builder", "code", "Builds the claim ledger with strict source provenance."),
    ],
    "node_report_documents": [
        _w("book_narratives", "Book Chapter Writer", "ai", "Pre-writes chapter narratives for the enterprise audit book."),
        _w("deck_agents", "Report & Deck Agents", "ai", "Writes the five PDF reports and slide decks (deck architect, slide writer, reviewer)."),
    ],
    "node_final_report_assembly": [
        _w("validation_gate", "Validation Gate", "code", "Certifies the report against the zero-fake checks; can fail the run."),
    ],
    "node_manifest_seal": [
        _w("manifest_seal", "Manifest Sealer", "code", "Seals the evidence manifest and canonical scorecard."),
    ],
    "node_regression_check": [
        _w("regression_detector", "Regression Detector", "code", "Evaluates this run against historical snapshots of the domain."),
    ],
    "node_lifecycle_revenue": [
        _w("lifecycle", "Lifecycle Revenue Service", "code", "Lifecycle revenue intelligence with the real GSC, GA4 and CRM connection states."),
    ],
    "node_outcome_monitoring": [
        _w("outcome_scheduler", "Outcome Scheduler", "code", "Schedules 30/60/90-day rechecks of the original finding ids."),
    ],
}

# Legacy wave steps (not part of any section) run the real dependency waves
# computed from SPECIALIST_AGENTS_V3: (first_wave_index, last_wave_index), 0-based inclusive.
LEGACY_WAVE_NODE_RANGES: Dict[str, tuple] = {
    "node_specialist_wave_1": (0, 0),
    "node_specialist_wave_2": (1, 1),
    "node_specialist_wave_3": (2, 5),
    "node_specialist_wave_4": (6, None),
}


class NodeExecutionState:
    def __init__(self, node_id: str):
        self.node_id = node_id
        self.status = GraphNodeStatus.PENDING
        self.started_at: Optional[str] = None
        self.completed_at: Optional[str] = None
        self.duration_ms: float = 0.0
        self.error_message: Optional[str] = None
        self.evidence_count: int = 0
        self.claims_count: int = 0
        self.findings_count: int = 0
        self.output_summary: Optional[str] = None
        self.updated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "node_id": self.node_id,
            "status": self.status.value,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "duration_ms": self.duration_ms,
            "error_message": self.error_message,
            "evidence_count": self.evidence_count,
            "claims_count": self.claims_count,
            "findings_count": self.findings_count,
            "output_summary": self.output_summary,
        }


class PipelineExecutionController:
    """Controls lifecycle (run, pause, stop, resume, run-single-node) for an analysis run."""

    def __init__(self, analysis_id: str):
        self.analysis_id = analysis_id
        self.nodes_state: Dict[str, NodeExecutionState] = {
            node_id: NodeExecutionState(node_id) for node_id in NODES_REGISTRY
        }
        self.activity_log: List[ActivityEvent] = []
        self._pause_requested = False
        self._stop_requested = False
        self._lock = asyncio.Lock()
        # Hydrate from the shared store so any worker (or a restarted one) sees the true state.
        self.refresh_from_store()
        stored_activity = _store().load_activity(self.analysis_id)
        if stored_activity:
            self.activity_log = [ActivityEvent.from_dict(e) for e in stored_activity]

    # ------------------------------------------------------------ shared-state sync
    def refresh_from_store(self) -> None:
        """Merge newer step state written by any worker; mark long-abandoned RUNNING steps as interrupted."""
        stale_before = (datetime.now(timezone.utc) - STALE_RUNNING_AFTER).isoformat()
        for row in _store().load_nodes(self.analysis_id):
            nid = row["node_id"]
            st = self.nodes_state.setdefault(nid, NodeExecutionState(nid))
            if str(row.get("updated_at") or "") <= st.updated_at:
                continue
            try:
                st.status = GraphNodeStatus(row["status"])
            except ValueError:
                continue
            st.started_at = row.get("started_at")
            st.completed_at = row.get("completed_at")
            st.duration_ms = float(row.get("duration_ms") or 0.0)
            st.error_message = row.get("error_message")
            st.evidence_count = int(row.get("evidence_count") or 0)
            st.claims_count = int(row.get("claims_count") or 0)
            st.findings_count = int(row.get("findings_count") or 0)
            st.output_summary = row.get("output_summary")
            st.updated_at = str(row.get("updated_at") or "")
            if st.status == GraphNodeStatus.RUNNING and st.updated_at and st.updated_at < stale_before:
                # The worker that owned this step stopped without finishing it (crash or restart).
                self.mark_node_status(nid, GraphNodeStatus.FAILED, error_message="Interrupted: the worker running this step stopped.")
        controls = _store().get_controls(self.analysis_id)
        if controls is not None:
            self._pause_requested = controls["pause"]
            self._stop_requested = controls["stop"]

    def reload_from_store(self) -> None:
        """Take the shared state as it is, including steps another process has reset to pending."""
        if not _store().available():
            return
        self.nodes_state = {node_id: NodeExecutionState(node_id) for node_id in NODES_REGISTRY}
        self.refresh_from_store()

    def _persist_controls(self) -> None:
        _store().set_controls(self.analysis_id, pause=self._pause_requested, stop=self._stop_requested)

    def request_pause(self) -> None:
        self._pause_requested = True
        self._persist_controls()

    def request_stop(self) -> None:
        self._stop_requested = True
        self._pause_requested = True
        self._persist_controls()

    def clear_pause(self) -> None:
        self._pause_requested = False
        self._stop_requested = False
        self._persist_controls()

    def is_pause_requested(self) -> bool:
        # A pause sent to another worker must reach the pipeline running here.
        controls = _store().get_controls(self.analysis_id)
        if controls is not None:
            self._pause_requested = controls["pause"]
            self._stop_requested = controls["stop"]
        return self._pause_requested

    def is_stop_requested(self) -> bool:
        self.is_pause_requested()
        return self._stop_requested

    def log_activity(
        self,
        node_id: str,
        status: str,
        action: str,
        summary: str,
        details: Optional[Dict[str, Any]] = None,
        cost_delta_usd: float = 0.0,
        evidence_count: int = 0,
    ) -> ActivityEvent:
        node = NODES_REGISTRY.get(node_id)
        sec_id = node.section_id if node else "sec_unknown"
        sec_title = node.section_title if node else "Unknown Section"
        n_title = node.title if node else node_id
        agent = node.agent_name if node else "Agent"

        event = ActivityEvent(
            section_id=sec_id,
            section_title=sec_title,
            node_id=node_id,
            node_title=n_title,
            agent_name=agent,
            status=status,
            action=action,
            summary=summary,
            details=details,
            cost_delta_usd=cost_delta_usd,
            evidence_count=evidence_count,
        )
        self.activity_log.append(event)
        _store().append_activity(self.analysis_id, event.to_dict())
        _trace(self.analysis_id, "node.log", node_id, {
            "level": status, "action": action, "message": summary,
            "details": details or {}, "cost_delta_usd": cost_delta_usd,
        })
        # Limit in-memory rolling buffer to 250 items
        if len(self.activity_log) > 250:
            self.activity_log = self.activity_log[-250:]
        return event

    def reset_all(self, reason: str = "") -> None:
        """Return every step to PENDING ahead of a fresh full pipeline execution."""
        self.nodes_state = {node_id: NodeExecutionState(node_id) for node_id in NODES_REGISTRY}
        self._pause_requested = False
        self._stop_requested = False
        _store().clear_nodes(self.analysis_id)
        self._persist_controls()
        if reason:
            self.log_activity("node_crawl", "info", "pipeline.reset", reason)

    def get_node_status(self, node_id: str) -> GraphNodeStatus:
        st = self.nodes_state.get(node_id)
        return st.status if st else GraphNodeStatus.PENDING

    def mark_node_status(
        self,
        node_id: str,
        status: GraphNodeStatus,
        error_message: Optional[str] = None,
        output_summary: Optional[str] = None,
        evidence_count: int = 0,
        claims_count: int = 0,
        findings_count: int = 0,
    ) -> None:
        st = self.nodes_state.setdefault(node_id, NodeExecutionState(node_id))
        st.status = status
        now_iso = datetime.now(timezone.utc).isoformat()
        if status == GraphNodeStatus.RUNNING:
            st.started_at = now_iso
            st.error_message = None
        elif status in (GraphNodeStatus.COMPLETED, GraphNodeStatus.FAILED, GraphNodeStatus.PAUSED):
            st.completed_at = now_iso
            if st.started_at:
                try:
                    s_dt = datetime.fromisoformat(st.started_at)
                    c_dt = datetime.fromisoformat(st.completed_at)
                    st.duration_ms = max(0.0, (c_dt - s_dt).total_seconds() * 1000.0)
                except Exception:
                    pass
            if error_message:
                st.error_message = error_message
            if output_summary:
                st.output_summary = output_summary
            if evidence_count:
                st.evidence_count = evidence_count
            if claims_count:
                st.claims_count = claims_count
            if findings_count:
                st.findings_count = findings_count
        st.updated_at = now_iso
        self._trace_node_status(node_id, st)
        _store().save_node(self.analysis_id, {
            "node_id": node_id,
            "status": st.status.value,
            "started_at": st.started_at,
            "completed_at": st.completed_at,
            "duration_ms": st.duration_ms,
            "error_message": st.error_message,
            "evidence_count": st.evidence_count,
            "claims_count": st.claims_count,
            "findings_count": st.findings_count,
            "output_summary": st.output_summary,
        })

    def _trace_node_status(self, node_id: str, st: "NodeExecutionState") -> None:
        """Record a step's input when it starts and its output when it ends (Pipeline Canvas replay)."""
        if st.status == GraphNodeStatus.RUNNING:
            node = NODES_REGISTRY.get(node_id)
            upstream = []
            for dep in (node.dependencies if node else []):
                dep_st = self.nodes_state.get(dep)
                upstream.append({
                    "node_id": dep,
                    "title": NODES_REGISTRY[dep].title if dep in NODES_REGISTRY else dep,
                    "status": dep_st.status.value if dep_st else "pending",
                    "output_summary": dep_st.output_summary if dep_st else None,
                    "evidence_count": dep_st.evidence_count if dep_st else 0,
                    "claims_count": dep_st.claims_count if dep_st else 0,
                })
            _trace(self.analysis_id, "node.started", node_id, {"input": {
                "upstream": upstream,
                "agents": list(NODE_AGENT_MAP.get(node_id, [])),
                "executor": node.agent_name if node else None,
            }})
        elif st.status in (GraphNodeStatus.COMPLETED, GraphNodeStatus.FAILED, GraphNodeStatus.SKIPPED, GraphNodeStatus.PAUSED):
            _trace(self.analysis_id, "node.finished", node_id, {
                "status": st.status.value,
                "duration_ms": st.duration_ms,
                "output": {
                    "output_summary": st.output_summary,
                    "error_message": st.error_message,
                    "evidence_count": st.evidence_count,
                    "claims_count": st.claims_count,
                    "findings_count": st.findings_count,
                },
            })

    def are_dependencies_met(self, node_id: str) -> bool:
        """Returns True if every required dependency for node_id is in COMPLETED state."""
        node = NODES_REGISTRY.get(node_id)
        if not node:
            return False
        for dep_id in node.dependencies:
            dep_st = self.nodes_state.get(dep_id)
            if not dep_st or dep_st.status != GraphNodeStatus.COMPLETED:
                return False
        return True

    def get_missing_dependencies(self, node_id: str) -> List[str]:
        node = NODES_REGISTRY.get(node_id)
        if not node:
            return []
        missing = []
        for dep_id in node.dependencies:
            dep_st = self.nodes_state.get(dep_id)
            if not dep_st or dep_st.status != GraphNodeStatus.COMPLETED:
                missing.append(dep_id)
        return missing

    def get_full_graph_state(self) -> Dict[str, Any]:
        """Returns complete serializable graph topology, statuses, and recent activity events."""
        self.refresh_from_store()
        stored_activity = _store().load_activity(self.analysis_id, limit=60)
        if stored_activity:
            self.activity_log = [ActivityEvent.from_dict(e) for e in stored_activity]
        nodes_dict: Dict[str, Any] = {}
        for nid, node in NODES_REGISTRY.items():
            st = self.nodes_state.get(nid, NodeExecutionState(nid))
            can_run = self.are_dependencies_met(nid)
            missing = self.get_missing_dependencies(nid)
            pipeline_only = nid in PIPELINE_ONLY_NODES
            nodes_dict[nid] = {
                "node_id": node.node_id,
                "section_id": node.section_id,
                "section_title": node.section_title,
                "title": node.title,
                "description": node.description,
                "agent_name": node.agent_name,
                "dependencies": node.dependencies,
                "status": st.status.value,
                "can_run_separately": can_run and st.status != GraphNodeStatus.RUNNING and not pipeline_only,
                "pipeline_only": pipeline_only,
                "missing_dependencies": missing,
                "started_at": st.started_at,
                "completed_at": st.completed_at,
                "duration_ms": st.duration_ms,
                "error_message": st.error_message,
                "evidence_count": st.evidence_count,
                "claims_count": st.claims_count,
                "findings_count": st.findings_count,
                "output_summary": st.output_summary,
            }

        sections_list = [s.to_dict() for s in SECTIONS_REGISTRY]
        # Calculate completion percentage
        completed_count = sum(1 for n in self.nodes_state.values() if n.status == GraphNodeStatus.COMPLETED)
        total_count = len(NODES_REGISTRY)
        progress_pct = int((completed_count / total_count) * 100) if total_count > 0 else 0

        return {
            "analysis_id": self.analysis_id,
            "progress_percentage": progress_pct,
            "completed_nodes": completed_count,
            "total_nodes": total_count,
            "is_paused": self._pause_requested,
            "sections": sections_list,
            "nodes": nodes_dict,
            "activity_events": [e.to_dict() for e in self.activity_log[-60:]],
        }


# Process-wide store of controllers
_controllers: Dict[str, PipelineExecutionController] = {}
_MAX_CONTROLLERS = 200


def get_pipeline_controller(analysis_id: str) -> PipelineExecutionController:
    controller = _controllers.pop(analysis_id, None) or PipelineExecutionController(analysis_id)
    _controllers[analysis_id] = controller  # newest last
    if len(_controllers) > _MAX_CONTROLLERS and _store().available():
        # Everything a controller holds is in the store, so an evicted one is rebuilt on its next use.
        for aid, old in list(_controllers.items())[: len(_controllers) - _MAX_CONTROLLERS]:
            if not any(st.status == GraphNodeStatus.RUNNING for st in old.nodes_state.values()):
                _controllers.pop(aid, None)
    return controller


def remove_pipeline_controller(analysis_id: str) -> None:
    _controllers.pop(analysis_id, None)
    _store().forget(analysis_id)


# worker_id -> definition, and worker_id -> the step it runs in.
WORKER_INDEX: Dict[str, WorkerDef] = {w.worker_id: w for ws in WORKERS_REGISTRY.values() for w in ws}
WORKER_NODE: Dict[str, str] = {w.worker_id: nid for nid, ws in WORKERS_REGISTRY.items() for w in ws}
