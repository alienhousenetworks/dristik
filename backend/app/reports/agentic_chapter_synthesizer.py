"""
Dristik Agentic Chapter Synthesizer (2026 Master Standard).

Dynamically synthesizes authoritative consultative reviews and empirical data tables
for every audit book chapter across SEO and GEO disciplines.
Replaces static canned templates and fake data with dynamic specialist agent reasoning,
real crawl telemetry, and fail-closed disclosures.
"""
from __future__ import annotations

import html
import logging
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.reports.plain_english_engine import PlainEnglishEngine

logger = logging.getLogger("dristik.agentic_chapter_synthesizer")

def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)

def _get(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)

def _sev_str(f: Any) -> str:
    raw = _get(f, "severity", "")
    if hasattr(raw, "value"):
        return str(raw.value).upper()
    if hasattr(raw, "name"):
        return str(raw.name).upper()
    s = str(raw or "").upper()
    if "." in s:
        s = s.split(".")[-1]
    return s


def _collect_chapter_evidence(defects: List[Any]) -> Tuple[List[str], List[Dict[str, str]]]:
    """Extracts unique evidence IDs and structured citation records from chapter findings."""
    seen_ids: List[str] = []
    citations: List[Dict[str, str]] = []
    for f in defects or []:
        title = str(_get(f, "title", "") or _get(f, "finding_title", "") or "").strip()
        sev = _sev_str(f) or "MEDIUM"
        urls = [str(u) for u in (_get(f, "affected_urls", []) or []) if u]
        refs: List[str] = []
        for field_name in ("evidence_refs", "evidence_ids"):
            for r in (_get(f, field_name, []) or []):
                rs = str(r).strip()
                if rs and rs not in refs:
                    refs.append(rs)
        embedded = _get(f, "evidence", []) or []
        first_snippet = ""
        for ev in embedded:
            eid = str(_get(ev, "evidence_id", "") or _get(ev, "source", "") or "").strip()
            if eid and eid not in refs:
                refs.append(eid)
            if not first_snippet:
                first_snippet = str(_get(ev, "snippet", "") or _get(ev, "value", "") or "").strip()[:140]
            if not urls and _get(ev, "url", None):
                urls.append(str(_get(ev, "url")))
        for r in refs:
            if r not in seen_ids:
                seen_ids.append(r)
        if refs or urls:
            citations.append({
                "evidence_id": refs[0] if refs else "",
                "evidence_refs": ", ".join(refs[:4]),
                "url": urls[0] if urls else "",
                "finding_title": title,
                "severity": sev,
                "snippet": first_snippet,
            })
    return seen_ids, citations[:8]


class ChapterSpecialistInput(BaseModel):
    """Structured ground-truth context passed to every chapter AI specialist (Phase 6.5)."""

    chapter_id: str = ""
    chapter_title: str = ""
    chapter_definition: str = ""
    applicable_checks: int = 0
    executed_checks: int = 0
    passed_checks: int = 0
    failed_checks: int = 0
    evidence_records: List[Dict[str, Any]] = Field(default_factory=list)
    affected_urls: List[str] = Field(default_factory=list)
    business_model_context: Dict[str, Any] = Field(default_factory=dict)
    page_telemetry: List[Dict[str, Any]] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)


class ChapterSpecialistOutput(BaseModel):
    """Required 13-field structured output for a chapter AI specialist (Phase 6.5)."""

    observed_condition: str
    expected_condition: str
    evidence_references: List[str] = Field(default_factory=list)
    root_cause_diagnosis: str
    technical_explanation: str
    business_implication: str
    severity_justification: str
    affected_scope: str
    remediation: str
    implementation_instructions: str
    acceptance_criteria: str
    independent_verification_procedure: str
    confidence_and_limitations: str


class AIChapterExplanation(BaseModel):
    """
    Structured AI output for executive and technical chapter synthesis.
    Directly answers non-technical questions for leadership while providing
    grounded architecture details for engineering teams.
    """
    executive_summary: str = Field(
        ...,
        description="2-3 sentence executive synthesis answering what was evaluated and what was found in plain, non-technical English.",
    )
    business_risk: str = Field(
        ...,
        description="Plain-English explanation of commercial, revenue, customer experience, or visibility risks.",
    )
    commercial_opportunity: str = Field(
        ...,
        description="Plain-English explanation of growth, pipeline, conversion, or citation opportunities unlocked by fixing issues.",
    )
    why_reader_should_care: str = Field(
        ...,
        description="Direct answer to 'Why does this matter to our bottom line?' for a non-technical executive.",
    )
    recommended_action: str = Field(
        ...,
        description="Clear, non-technical strategic recommendation and next steps for leadership.",
    )
    priority_tier: str = Field(
        default="P2 (TACTICAL OPTIMIZATION)",
        description="Priority classification: P0 (CRITICAL BLOCKER), P1 (HIGH BUSINESS IMPACT), P2 (TACTICAL OPTIMIZATION), or P3 (MAINTAIN & MONITOR).",
    )
    technical_mechanics: str = Field(
        ...,
        description="Technical and crawler mechanics for engineering and technical teams.",
    )
    root_cause_analysis: str = Field(
        ...,
        description="Technical root cause analysis based on observed crawl telemetry and AST attributes.",
    )
    prescriptive_fix: str = Field(
        ...,
        description="Actionable, prescriptive engineering or copy fix instructions.",
    )
    verification_protocol: str = Field(
        ...,
        description="Step-by-step verification and retest procedure to confirm the fix.",
    )


class AgenticChapterSynthesizer:
    """
    Centralized agentic synthesis engine for audit book chapters.
    Binds chapters directly to Dristik's 105 specialist agents across 12 domains and empirical crawl evidence.
    """

    # Authoritative Specialist Agent Registry for SEO Chapters (01-55 & Appendices)
    SEO_AGENT_MAP: Dict[str, Tuple[str, str, str]] = {
        "01": ("strategy.executive.v3", "Executive Strategy Specialist", "Overall Organic Synthesis & Enterprise Prioritization"),
        "02": ("strategy.executive.v3", "SEO Scorecard & Measurement Specialist", "Multi-Disciplinary SEO Scoring & Assurance"),
        "03": ("business.discovery.v3", "Business Discovery Specialist", "Commercial Model, Revenue Streams & Persona Mapping"),
        "04": ("verification.adversarial.v3", "Risk & Policy Verification Specialist", "Algorithmic Vulnerability & Organic Risk Assessment"),
        "05": ("competitor.head_to_head_parity.v3", "Competitor Intelligence Specialist", "Organic Search Competitors, Keyword Overlap & Gaps"),
        "06": ("strategy.executive.v3", "Prioritization & Roadmap Specialist", "30/60/90-Day Engineering Prioritization & Business Impact"),
        "07": ("seo.crawl.v3", "Crawl Infrastructure Specialist", "Crawler Access, Robots Directives, Traps & Discovery"),
        "08": ("seo.indexability.v3", "Indexation & Index Coverage Specialist", "Indexable vs Excluded URLs, Soft 404s & Canonical Conflicts"),
        "09": ("seo.indexability.v3", "URL Architecture & Normalization Specialist", "URL Depth, Trailing Slash, Parameter & Case Normalization"),
        "10": ("seo.indexability.v3", "Canonicalization & Duplicate Control Specialist", "Canonical Tag Routing, Chains, Self-Referencing & Cross-Domain"),
        "11": ("seo.crawl.v3", "Redirect & Broken Link Specialist", "3xx Hop Chains, Loops, 404/410 Handling & Equity Preservation"),
        "12": ("seo.crawl.v3", "XML Sitemap Architecture Specialist", "Sitemap Index Validation, Status Codes & Indexable Parity"),
        "13": ("seo.internal_links.v3", "Site Architecture & Internal Links Specialist", "Information Architecture, Click Depth & Hub-and-Spoke Topology"),
        "14": ("seo.performance.v3", "HTTP & Server Reliability Specialist", "Status Codes, TTFB, Server Latency, CDN & Transport Integrity"),
        "15": ("crawl.rendering_hydration.v3", "JavaScript & DOM Rendering Specialist", "Raw HTML vs Rendered DOM, Client Hydration & Prerendering"),
        "16": ("ux.experience.v3", "Core Web Vitals & Page Speed Specialist", "LCP, INP, CLS Performance, Render-Blocking Assets & Main Thread"),
        "17": ("ux.experience.v3", "Mobile SEO & Responsive Behavior Specialist", "Mobile Viewport, Tap Target Ergonomics & Mobile-Desktop Parity"),
        "18": ("seo.security.v3", "HTTPS & Security Integrity Specialist", "TLS Certificates, Mixed Content, Security Headers & Domain Integrity"),
        "19": ("schema.validation.v3", "Structured Data & Schema Specialist", "JSON-LD Entity Graph, Rich Result Eligibility & Schema Validation"),
        "20": ("seo.html.v3", "Title Tag & Snippet Copywriting Specialist", "Title Length, Intent Targeting, Snippet Rewrites & CTR Ergonomics"),
        "21": ("content.depth.v3", "Heading & Document Outline Specialist", "H1 Alignment, H2/H3 Semantic Outlines & Section Discoverability"),
        "22": ("business.intent.v3", "Keyword Research & Search Intent Specialist", "Commercial Intent Mapping, Long-Tail Queries & Cannibalization"),
        "23": ("content.depth.v3", "Content Quality & Usefulness Specialist", "Topic Completeness, Original Value, EEAT & Information Depth"),
        "24": ("business.intent.v3", "Intent Alignment & Query Mapping Specialist", "Query-to-Page Relevance, Decision Support & Format Expectations"),
        "25": ("content.eeat.v3", "Topical Authority & Semantic Graph Specialist", "Topic Cluster Completeness, Entity Relationships & Semantic Coverage"),
        "26": ("geo.source_freshness.v3", "Duplication & Content Decay Specialist", "Near-Duplicates, Keyword Cannibalization, Stale Content & Consolidation"),
        "27": ("content.depth.v3", "Internal Linking & Anchor Text Specialist", "Contextual Anchor Text, Link Equity Distribution & Topic Siloing"),
        "28": ("content.quality.v3", "Visual & Image SEO Specialist", "Image Discoverability, Descriptive Alt Text, Modern Formats & Compression"),
        "29": ("seo.specialized.video.v3", "Video & Multimodal SEO Specialist", "VideoObject Schema, Thumbnail Discoverability & Transcripts"),
        "30": ("seo.specialized.governance.v3", "Content Governance & Editorial Specialist", "Editorial Quality Workflow, Content Freshness & Lifecycle Policies"),
        "31": ("trust.authority.v3", "Backlink Profile & Link Graph Specialist", "Referring Domains, Anchor Distribution & Link Equity Quality"),
        "32": ("trust.authority.v3", "Digital PR & Brand Authority Specialist", "Brand Citations, Unlinked Mentions & Entity Authority Signals"),
        "33": ("competitor.head_to_head_parity.v3", "Competitor Benchmarking Specialist", "SERP Overlap, Content Velocity & Competitive Gaps"),
        "34": ("competitor.answer_bakeoff.v3", "SERP Visibility & Ranking Specialist", "Branded vs Non-Branded Queries, Featured Snippets & Map Packs"),
        "35": ("seo.specialized.local.v3", "Local SEO & GBP Specialist", "NAP Consistency, GBP Optimization, Location Pages & Map Pack Visibility"),
        "36": ("seo.specialized.international.v3", "International & Hreflang Specialist", "Reciprocal Hreflang, Country/Language URL Structure & Localization"),
        "37": ("seo.specialized.policy_compliance.v3", "Search Policy & Anti-Spam Specialist", "Google Search Essentials Adherence, Cloaking & Spam Risk Review"),
        "38": ("seo.specialized.ecommerce.v3", "E-Commerce & Merchant Feed Specialist", "Product/Offer Schema, Faceted Navigation & Variant URL Indexing"),
        "39": ("seo.specialized.news.v3", "Publisher & News SEO Specialist", "NewsArticle Schema, Editorial Freshness & News Sitemap Eligibility"),
        "40": ("seo.specialized.programmatic.v3", "Programmatic SEO & Scale Specialist", "Template Differentiation, Index Bloat & Parameterized Crawl Traps"),
        "41": ("seo.specialized.saas_b2b.v3", "SaaS & B2B Lead-Gen SEO Specialist", "Solution Landing Pages, Comparison Hubs & Organic Lead Attribution"),
        "42": ("seo.specialized.app.v3", "App Discovery & Mobile Deep-Link Specialist", "Universal Links, App Banners, App Landing Pages & Store Optimization"),
        "43": ("seo.specialized.accessibility.v3", "Accessibility & Semantic UX Specialist", "Semantic HTML Landmarks, Heading Accessibility & Contrast Diagnostics"),
        "44": ("aeo.conversational_intent.v3", "Voice & Multimodal Query Specialist", "Natural Language Query Coverage & Speech-Friendly Answer Passages"),
        "45": ("aeo.direct_answer_box.v3", "Answer Engine Optimization (AEO) Specialist", "Direct Answer Quality, Definition Passages & Q&A Extractability"),
        "46": ("geo.extractability.v3", "Generative Engine Optimization (GEO) Specialist", "RAG Retrieval Eligibility, Passage Extractability & Entity Clarity"),
        "47": ("ai_search.discoverability.v3", "AI Search & Citation Specialist", "Google AI Overviews, ChatGPT Search, Perplexity & Copilot Visibility"),
        "48": ("seo.indexability.v3", "Google Search Console Intelligence Specialist", "Query-Level Performance, CTR by Device & Indexation Diagnostics"),
        "49": ("cro.conversion.v3", "Analytics & Conversion Tracking Specialist", "GA4 Event Integrity, Organic Landing Sessions & Attribution Modeling"),
        "50": ("cro.conversion.v3", "Conversion Rate Optimization (CRO) Specialist", "Landing Page Intent Match, CTA Visibility & Mobile Conversion Friction"),
        "51": ("business.commercial.v3", "Organic Revenue & Attribution Specialist", "Pipeline Contribution, Revenue per Organic Session & Assisted Conversions"),
        "52": ("seo.specialized.forecasting.v3", "Opportunity Modeling & Forecasting Specialist", "Demand Scenarios (Conservative, Base, Upside) & Addressable Reach"),
        "53": ("seo.specialized.governance.v3", "Issue Register & Remediation Specialist", "Finding Severity Matrix, Effort Estimates & Remediation Roadmap"),
        "54": ("seo.specialized.governance.v3", "Post-Fix Verification Specialist", "Before-and-After Verification, Staging Retesting & CI Gates"),
        "55": ("seo.specialized.governance.v3", "Monitoring & Operations Specialist", "Scheduled Crawl Monitoring, Technical Regression Alerts & SLAs"),
        "A": ("strategy.executive.v3", "Audit Scope Specialist", "Crawl Limits, URL Inclusions & Tested Hostnames"),
        "B": ("verification.adversarial.v3", "Audit Methodology Specialist", "Evidence Standard, Deterministic Har & Scoring Rules"),
        "C": ("seo.crawl.v3", "URL Inventory Specialist", "Discovered, Crawled, Indexable & Excluded Inventory"),
        "D": ("seo.indexability.v3", "Page-Level Diagnostics Specialist", "Individual Page Evidence Ledger & Findings"),
        "E": ("business.intent.v3", "Keyword Inventory Specialist", "Search Intent, Query Volume & Mapped URLs"),
        "F": ("competitor.head_to_head_parity.v3", "Competitor Inventory Specialist", "Organic Search Competitors & Justification"),
        "G": ("trust.authority.v3", "Backlink Inventory Specialist", "Referring Domains, Anchor Texts & Backlink Provenance"),
        "H": ("schema.validation.v3", "Structured Data Inventory Specialist", "JSON-LD Entity Graph & Rich Result Validations"),
        "I": ("ux.experience.v3", "Core Web Vitals Evidence Specialist", "Lab vs Field Timings, Device Split & Regression Data"),
        "J": ("seo.indexability.v3", "Search Console Evidence Specialist", "GSC Connection State, Coverage & Query Reports"),
        "K": ("ai_search.discoverability.v3", "AI Search Benchmark Specialist", "Tested Engine Prompts, Run Timestamps & Citations"),
        "L": ("seo.specialized.governance.v3", "Remediation Backlog Specialist", "Actionable Jira/Dev Backlog with Prioritized Effort"),
        "M": ("seo.specialized.governance.v3", "Change Log Specialist", "Prior Audit Delta & Historical Baseline Comparison"),
        "N": ("verification.adversarial.v3", "Audit Limitations Specialist", "Unmeasured Data Sources, Sample Exclusions & Epistemic Boundaries"),
        "O": ("strategy.executive.v3", "SEO Glossary Specialist", "Enterprise Taxonomy & Scoring Definitions"),
    }

    # Authoritative Specialist Agent Registry for GEO Chapters (01-50 & Appendices)
    GEO_AGENT_MAP: Dict[str, Tuple[str, str, str]] = {
        "01": ("geo.benchmark_orchestrator.v3", "GEO Benchmark Orchestrator", "Multi-Engine Benchmark Synthesis & Executive Overview"),
        "02": ("geo.measurement_analyst.v3", "Generative Visibility Specialist", "AI Search Visibility Scorecard & Statistical Tracking"),
        "03": ("geo.remediation_planner.v3", "GEO Opportunity & Risk Strategist", "High-Impact Displacements, Bottlenecks & Validation Plans"),
        "04": ("geo.benchmark_orchestrator.v3", "Multi-Platform Coverage Specialist", "AI Overviews, ChatGPT Search, Perplexity, Copilot & Gemini"),
        "05": ("geo.prompt_discovery.v3", "Prompt Discovery Specialist", "Query Universe Harvesting, Intent Classification & Sampling"),
        "06": ("geo.prompt_discovery.v3", "Query-to-Intent Specialist", "8-Stage Buyer Journey Mapping & Funnel Stage Alignment"),
        "07": ("geo.benchmark_orchestrator.v3", "Prompt Benchmark Design Specialist", "Standardized Prompt Harness, Versioning & Reproducibility"),
        "08": ("geo.brand_mention.v3", "Brand Mention Analyzer", "Explicit Brand Presence, Recognition & Contextual Framing"),
        "09": ("geo.recommendation_intelligence.v3", "Recommendation & Shortlist Specialist", "Vendor Shortlists, 'Best Of' Nominations & Rationales"),
        "10": ("geo.entity_consistency.v3", "Brand Positioning & Entity Specialist", "Category Classification, Offerings & Entity Attributes"),
        "11": ("geo.brand_hallucination.v3", "Brand Accuracy & Hallucination Auditor", "Fabricated Features, False Pricing & Model Misconceptions"),
        "12": ("geo.brand_mention.v3", "Narrative Consistency & Sentiment Specialist", "Tone, Recurring Narratives & Framing Reliability"),
        "13": ("geo.citation_intelligence.v3", "AI Citation Performance Specialist", "Citation Rates, Distribution & Source Panel Prominence"),
        "14": ("geo.measurement_analyst.v3", "Citation Share & Voice Specialist", "Share of Model, Competitive Citation Share & Uncertainty"),
        "15": ("geo.citation_intelligence.v3", "Cited-Source & URL Intelligence Specialist", "Brand Pages Cited vs Uncited & Source Health"),
        "16": ("geo.citation_gap.v3", "Citation Gap & Source Strategist", "Competitor Reference Corroboration & Primary Source Gaps"),
        "17": ("geo.offsite_evidence.v3", "Source Reliability & Evidence Specialist", "Primary vs Secondary Evidence & Publisher Authority"),
        "18": ("geo.offsite_evidence.v3", "Third-Party Footprint Specialist", "Industry Publications, Directory Citations & PR Echo"),
        "19": ("geo.competitive_analyst.v3", "Competitor Discovery Specialist", "Search Competitors, AI Alternatives & Category Leaders"),
        "20": ("geo.competitive_analyst.v3", "Competitor Visibility Benchmark Specialist", "Head-to-Head Multi-Engine Benchmark & Voice Metrics"),
        "21": ("geo.citation_gap.v3", "Competitor Content & Citation Gap Specialist", "Topic Overlap, Evidence Depth & Content Format Differences"),
        "22": ("geo.competitive_analyst.v3", "Competitive Narrative Specialist", "Recommendation Reasons, Differentiator Omissions & Claims"),
        "23": ("geo.competitive_analyst.v3", "Competitive Displacement Specialist", "High-Intent Displacement Targets & Weak Competitor Sources"),
        "24": ("geo.extractability.v3", "Content Extractability Specialist", "Passage Clarity, Definition Blocks & Answer Usability"),
        "25": ("geo.extractability.v3", "Topical Coverage & Entity Completeness Specialist", "Core Topics, Subtopics, Use Cases & Knowledge Graph"),
        "26": ("geo.information_gain.v3", "Information Gain & Originality Specialist", "Proprietary Data, First-Party Insights & Fluff Removal"),
        "27": ("geo.brand_hallucination.v3", "Factual Support & Claim Verifiability Specialist", "Claim-to-Evidence Traceability, Citations & Source Checks"),
        "28": ("geo.extractability.v3", "Content Freshness & Maintenance Specialist", "Temporal Relevance, Timestamps & Stale Content Auditing"),
        "29": ("geo.extractability.v3", "Content Format & GEO Suitability Specialist", "Comparison Tables, Modular FAQs & Structured References"),
        "30": ("geo.technical_auditor.v3", "Internal Linking & Contextual Discovery Specialist", "Entity Connection Topology, Breadcrumbs & Siloing"),
        "31": ("geo.technical_auditor.v3", "Crawlability & Indexability Specialist", "Robots Directives, Sitemap Parity & Canonical Integrity"),
        "32": ("geo.technical_auditor.v3", "Rendering & DOM Accessibility Specialist", "Raw HTML vs Rendered DOM, JavaScript Hydration & Shells"),
        "33": ("geo.technical_auditor.v3", "Structured Data & Schema Specialist", "JSON-LD Entity Graph, Rich Results & Attribute Alignment"),
        "34": ("geo.entity_consistency.v3", "Entity Identity & Disambiguation Specialist", "Stable URI Identifiers, SameAs Links & Cross-Web Identity"),
        "35": ("geo.technical_auditor.v3", "HTTP Reliability & Security Specialist", "Transport Security, TTFB, Edge Performance & Server Health"),
        "36": ("geo.crawler_diagnostics.v3", "AI Crawler & Bot Diagnostics Specialist", "GPTBot, ClaudeBot, PerplexityBot Directives & WAF Traps"),
        "37": ("geo.offsite_evidence.v3", "External Reputation & Corroboration Specialist", "Third-Party Authority, Independent Coverage & Brand Sentiment"),
        "38": ("geo.offsite_evidence.v3", "Customer Reviews & Social Proof Specialist", "G2/Capterra/Trustpilot Verification & Customer Quotes"),
        "39": ("geo.offsite_evidence.v3", "Digital PR & Citation Acquisition Specialist", "Authoritative Outreach, Industry Data Releases & Media PR"),
        "40": ("geo.entity_consistency.v3", "Web-Wide NAP & Information Consistency Specialist", "Business Details Across Registries, Directories & Profiles"),
        "41": ("geo.measurement_analyst.v3", "GEO Visibility Metric Formulation Specialist", "Formula Rigor, Denominators & Measurement Integrity"),
        "42": ("geo.measurement_analyst.v3", "Cross-Engine & Cross-Query Specialist", "Platform Disparities, Intent Breakdown & Query Categories"),
        "43": ("geo.measurement_analyst.v3", "Statistical Confidence & Variance Specialist", "Sample Sizes, Error Bounds & Repeatability Benchmarks"),
        "44": ("geo.referral_analyst.v3", "AI Referral Traffic Attribution Specialist", "GA4/Server Referral Sessions, Landing Engagement & Funnels"),
        "45": ("geo.referral_analyst.v3", "GEO-to-Revenue & Pipeline Specialist", "Commercial Intent Traffic, Lead Value & CAC Economics"),
        "46": ("geo.remediation_planner.v3", "Evidence Ledger & Audit Register Specialist", "Granular Traceability, Finding Identifiers & Observation Logs"),
        "47": ("geo.remediation_planner.v3", "Prioritized GEO Remediation Roadmap Specialist", "30/60/90-Day Engineering Epics, Owners & Effort Points"),
        "48": ("geo.remediation_planner.v3", "Content Brief & Technical Spec Specialist", "Actionable Engineering Specs & LLM-Optimized Copy Briefs"),
        "49": ("geo.verification_engine.v3", "Experimentation & Validation Specialist", "A/B Query Testing, Pre/Post-Change Delta & Assurance"),
        "50": ("geo.verification_engine.v3", "Continuous Monitoring & Governance Specialist", "Automated Benchmark Scheduling, Regression SLAs & Alerts"),
        "A": ("geo.prompt_discovery.v3", "Full Prompt & Query Inventory Specialist", "Deterministic Harvest of All Tested Prompt Strings"),
        "B": ("geo.benchmark_orchestrator.v3", "Raw Multi-Engine Response Specialist", "Verbatim LLM Response Captures & Source Snapshots"),
        "C": ("geo.citation_intelligence.v3", "Citation URL & Domain Inventory Specialist", "Complete Domain & Path Ledger for Cited Sources"),
        "D": ("geo.competitive_analyst.v3", "Competitor Benchmark Methodology Specialist", "Head-to-Head Testing Rules, Normalization & Scopes"),
        "E": ("geo.brand_hallucination.v3", "Factual Accuracy Case Registry Specialist", "Verified Ground Truth Claims vs Hallucinated Statements"),
        "F": ("geo.technical_auditor.v3", "Crawl & Technical Inventory Specialist", "DOM Manifest, HTTP Headers & Discovered URIs"),
        "G": ("geo.offsite_evidence.v3", "External Source & Corroboration Inventory Specialist", "Independent Directory, Review & Digital PR Manifest"),
        "H": ("geo.measurement_analyst.v3", "Metric Formulation & Formulas Specialist", "Exact Formula Numerators, Denominators & Weightings"),
        "I": ("geo.measurement_analyst.v3", "Statistical Confidence & Sampling Specialist", "Variance Calculations, Confidence Intervals & Error Bands"),
        "J": ("geo.referral_analyst.v3", "AI Referral Analytics Limitations Specialist", "Attribution Boundaries, Dark Traffic & Tracking Gaps"),
        "K": ("geo.remediation_planner.v3", "Master Finding Ledger Specialist", "Immutable Finding Identifiers (GEO-xxx) & Evidence Hashes"),
        "L": ("geo.remediation_planner.v3", "Engineering Backlog & Ownership Specialist", "Sprint Story Points, Code Ownership & Dependencies"),
        "M": ("geo.verification_engine.v3", "Post-Remediation Verification Manifest Specialist", "Before-and-After Evidence Verification & Diff Logs"),
        "N": ("geo.benchmark_orchestrator.v3", "Platform Limitations & Epistemic Boundaries Specialist", "Unmeasured Search Engines, API Limits & Regional Gates"),
        "O": ("geo.benchmark_orchestrator.v3", "GEO Glossary & Reproducibility Manifest Specialist", "Industry Terminology, Scoring Weights & Run Provenance"),
    }

    @classmethod
    def get_seo_agent(cls, number: str) -> Tuple[str, str, str]:
        return cls.SEO_AGENT_MAP.get(
            number,
            ("seo.crawl.v3", "Technical SEO Specialist", "General Search Engine Optimization & Site Diagnostics")
        )

    @classmethod
    def get_geo_agent(cls, number: str) -> Tuple[str, str, str]:
        return cls.GEO_AGENT_MAP.get(
            number,
            ("geo.benchmark_orchestrator.v3", "GEO Benchmark Orchestrator", "Generative Engine Optimization Specialist")
        )

    @classmethod
    async def synthesize_chapter_narrative_ai(
        cls,
        book: Any,
        number: str,
        section: Dict[str, Any],
        findings: List[Any],
        is_geo: bool = False,
        client: Optional[Any] = None,
        chapter_input: Optional[ChapterSpecialistInput] = None,
        tier_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Asynchronously synthesizes an AI-driven consultative review for a chapter (Phase 6.5).

        Separates `python_result` (factual Python measurements/findings) from `ai_analysis`
        (AIOperationResult + validated 13-field output). When AI is not included, unavailable,
        fails, or fails validation, `ai_analysis["analysis"]` is None and no generic fallback
        narrative is disguised as completed AI output.
        """
        from app.domain.ai.execution_contract import (
            AIFailureCode,
            AIOperationResult,
            classify_ai_exception,
            utc_iso_now,
        )

        agent_id, agent_name, agent_role = cls.get_geo_agent(number) if is_geo else cls.get_seo_agent(number)
        domain = str(_get(book, "domain", "audited domain"))
        pages = list(_get(book, "pages", []))
        crawled_count = len(pages)
        sec_title = section.get("title", f"Chapter {number}")
        op_id = f"chapter_specialist:{agent_id}:ch_{number}"

        defects = [
            f for f in (findings or [])
            if _sev_str(f) in {"CRITICAL", "HIGH", "MEDIUM", "LOW"}
            and str(_get(f, "confidence_rubric", "")).upper() != "GUESSING"
        ]
        ev_ids, ev_citations = _collect_chapter_evidence(defects)
        affected_urls = list(
            dict.fromkeys(
                str(u)
                for f in defects
                for u in (_get(f, "affected_urls", []) or [])
                if u
            )
        )

        python_result = {
            "status": "completed",
            "agent_id": agent_id,
            "agent_name": agent_name,
            "chapter_number": number,
            "chapter_title": sec_title,
            "crawled_pages": crawled_count,
            "defect_count": len(defects),
            "affected_urls": affected_urls,
            "evidence_ids": ev_ids,
            "evidence_citations": ev_citations,
        }

        def _pack(op: AIOperationResult, analysis: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
            return {
                "agent_id": agent_id,
                "agent_name": agent_name,
                "agent_role": agent_role,
                "python_result": python_result,
                "ai_analysis": {
                    "status": op.status.value,
                    "failure_code": op.failure_code.value if op.failure_code else None,
                    "failure_reason": op.failure_reason,
                    "operation": op.model_dump(mode="json"),
                    "analysis": analysis,
                },
                "evidence_ids": ev_ids,
                "evidence_citations": ev_citations,
            }

        # Check tier entitlement (Basic Scan -> NOT_INCLUDED)
        if tier_id:
            from app.domain.commercial.tiers import get_tier_spec

            spec = get_tier_spec(tier_id)
            if spec.features.ai_depth_mode == "deterministic_only" or spec.features.specialist_limit <= 0:
                return _pack(
                    AIOperationResult.not_included(
                        op_id,
                        reason=f"Tier '{spec.id}' is deterministic-only and does not include AI chapter synthesis.",
                    )
                )

        # Resolve LLM client
        if client is None:
            try:
                from app.core.inference.llm_client import LLMClient

                client = LLMClient()
            except Exception as exc:
                code, reason = classify_ai_exception(exc)
                return _pack(AIOperationResult.not_available(op_id, failure_code=code, reason=reason))

        provider = getattr(client, "provider", None) or "configured_provider"
        model = getattr(client, "model", None) or "gpt-4o-mini"
        if not getattr(client, "available", True):
            return _pack(
                AIOperationResult.not_available(
                    op_id,
                    failure_code=AIFailureCode.MISSING_API_KEY,
                    reason="Required provider API key is not configured.",
                    provider=provider,
                    model=model,
                )
            )

        ctx = chapter_input or ChapterSpecialistInput(
            chapter_id=str(section.get("id") or f"ch_{number}"),
            chapter_title=sec_title,
            chapter_definition=str(section.get("introduction") or agent_role),
            failed_checks=len(defects),
            evidence_records=ev_citations,
            affected_urls=affected_urls,
        )

        defect_summaries = []
        for f in defects[:6]:
            t = str(_get(f, "title", "") or _get(f, "finding_title", "")).strip()
            sev = _sev_str(f) or "MEDIUM"
            why = str(_get(f, "why_it_matters", "") or _get(f, "description", "")).strip()
            refs = [str(r) for r in (_get(f, "evidence_refs", []) or _get(f, "evidence_ids", []) or []) if r][:3]
            urls = [str(u) for u in (_get(f, "affected_urls", []) or []) if u][:2]
            ref_tag = f" [Evidence: {', '.join(refs)}]" if refs else ""
            url_tag = f" [URLs: {', '.join(urls)}]" if urls else ""
            defect_summaries.append(f"- [{sev}] {t}{ref_tag}{url_tag}: {why[:150]}")

        discipline = "Generative Engine Optimization (GEO)" if is_geo else "Technical Search Engine Optimization (SEO)"
        system_prompt = (
            f"You are {agent_name} ({agent_id}), an authoritative domain specialist auditor in {discipline}.\n"
            f"Role: {agent_role}.\n"
            "Return valid JSON ONLY with all 13 required fields:\n"
            '{"observed_condition", "expected_condition", "evidence_references", "root_cause_diagnosis", '
            '"technical_explanation", "business_implication", "severity_justification", "affected_scope", '
            '"remediation", "implementation_instructions", "acceptance_criteria", '
            '"independent_verification_procedure", "confidence_and_limitations"}\n'
            "Zero-Fabrication Contract: Never invent metrics, URLs, or evidence IDs not in the input. "
            "Never claim compliance for unmeasured checks."
        )

        user_prompt = (
            f"Website: {domain}\n"
            f"Chapter: {number} — {ctx.chapter_title}\n"
            f"Definition: {ctx.chapter_definition}\n"
            f"Checks: applicable={ctx.applicable_checks}, executed={ctx.executed_checks}, "
            f"passed={ctx.passed_checks}, failed={ctx.failed_checks}\n"
            f"Business Model Context: {ctx.business_model_context}\n"
            f"Affected URLs: {', '.join(ctx.affected_urls[:8]) or 'None'}\n"
            f"Evidence IDs: {', '.join(ev_ids[:12]) or 'None'}\n"
            f"Limitations: {'; '.join(ctx.limitations) or 'None stated'}\n"
            f"Defects:\n{chr(10).join(defect_summaries) if defect_summaries else 'None recorded'}\n"
        )

        started_at = utc_iso_now()
        try:
            if hasattr(client, "generate_chat_completion"):
                response = await client.generate_chat_completion(
                    model=model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=0.2,
                    max_tokens=900,
                    response_format="DEFAULT",
                )
                raw_text = (response.get("content") or response.get("text") or "") if isinstance(response, dict) else str(response)
            elif hasattr(client, "complete"):
                raw_text = await client.complete(prompt=f"{system_prompt}\n\n{user_prompt}", max_tokens=900)
            else:
                return _pack(
                    AIOperationResult.not_available(
                        op_id,
                        failure_code=AIFailureCode.PROVIDER_NOT_CONFIGURED,
                        reason="Configured AI client does not support completion calls.",
                        provider=provider,
                        model=model,
                    )
                )

            from app.core.inference.json_repair import repair_and_parse_json

            parsed = repair_and_parse_json(raw_text)
            if not parsed or not isinstance(parsed, dict):
                return _pack(
                    AIOperationResult.failed_validation(
                        op_id,
                        failure_code=AIFailureCode.INVALID_MODEL_RESPONSE,
                        reason="Chapter specialist AI returned non-JSON or unparseable output.",
                        provider=provider,
                        model=model,
                        started_at=started_at,
                    )
                )

            try:
                validated = ChapterSpecialistOutput.model_validate(parsed)
            except Exception as val_exc:
                return _pack(
                    AIOperationResult.failed_validation(
                        op_id,
                        failure_code=AIFailureCode.INVALID_OUTPUT_SCHEMA,
                        reason=f"Chapter specialist output missing required 13-field schema: {val_exc}",
                        provider=provider,
                        model=model,
                        started_at=started_at,
                    )
                )

            # Overclaim guard (regressed when the 13-field schema replaced the old narrative):
            # drop sentences claiming a defect freezes SEO, design, buyers, conversion or citations.
            from app.domain.scoring.calibration import rewrite_outcome_overclaims

            analysis = validated.model_dump()
            for _k, _v in list(analysis.items()):
                if isinstance(_v, str):
                    analysis[_k], _ = rewrite_outcome_overclaims(_v, "")
            op = AIOperationResult.completed(
                op_id,
                provider=provider,
                model=model,
                started_at=started_at,
                output_id=f"ch_ai_{number}",
                validation_status="passed",
            )
            return _pack(op, analysis=analysis)
        except Exception as exc:
            code, reason = classify_ai_exception(exc)
            logger.warning("Chapter AI synthesis failed for Chapter %s (%s): %s", number, sec_title, reason)
            return _pack(
                AIOperationResult.failed(
                    op_id,
                    failure_code=code,
                    reason=reason,
                    provider=provider,
                    model=model,
                    started_at=started_at,
                )
            )

    @classmethod
    def synthesize_narrative(
        cls,
        book: Any,
        number: str,
        section: Dict[str, Any],
        findings: List[Any],
        is_geo: bool = False,
    ) -> Dict[str, str]:
        """
        Dynamically synthesizes an evidence-grounded consultative review.
        Directly answers non-technical questions for executive leadership while
        providing grounded architecture details for engineering teams.
        Eliminates robotic mad-libs strings in favor of domain-specialist reasoning.
        """
        agent_id, agent_name, agent_role = cls.get_geo_agent(number) if is_geo else cls.get_seo_agent(number)
        domain = str(_get(book, "domain", "audited domain"))
        pages = list(_get(book, "pages", []))
        crawled_count = len(pages)
        sec_title = section.get("title", f"Chapter {number}")

        profile = _get(book, "business_profile", None)
        biz_name = domain
        raw_biz = _get(profile, "business_name", None)
        if isinstance(raw_biz, str) and not raw_biz.startswith("<MagicMock") and raw_biz.strip():
            biz_name = raw_biz.strip()

        audience = "target customers"
        raw_aud = _get(profile, "target_audience", None)
        if isinstance(raw_aud, str) and not raw_aud.startswith("<MagicMock") and raw_aud.strip():
            audience = raw_aud.strip()

        # Filter real defects vs notes
        defects = [
            f for f in (findings or [])
            if _sev_str(f) in {"CRITICAL", "HIGH", "MEDIUM", "LOW"}
            and str(_get(f, "confidence_rubric", "")).upper() != "GUESSING"
        ]
        crit_defects = [f for f in defects if _sev_str(f) == "CRITICAL"]
        high_defects = [f for f in defects if _sev_str(f) == "HIGH"]

        # Priority Tier
        if crit_defects:
            p_tier = "P0 (CRITICAL BLOCKER)"
        elif high_defects:
            p_tier = "P1 (HIGH BUSINESS IMPACT)"
        elif defects:
            p_tier = "P2 (TACTICAL OPTIMIZATION)"
        else:
            p_tier = "P3 (MAINTAIN & MONITOR)"

        # Extract top defect context
        top_defect_titles: List[str] = []
        affected_url_samples: List[str] = []
        top_whys: List[str] = []
        for f in defects[:4]:
            raw_t = str(_get(f, "title", "") or _get(f, "finding_title", "")).strip()
            t = PlainEnglishEngine._clean_internal_text(raw_t) if raw_t else ""
            if t and t not in top_defect_titles:
                top_defect_titles.append(t)
            raw_w = str(_get(f, "why_it_matters", "") or _get(f, "description", "")).strip()
            w = PlainEnglishEngine._clean_internal_text(raw_w) if raw_w else ""
            if w and w not in top_whys:
                top_whys.append(w)
            for u in (_get(f, "affected_urls", []) or []):
                if u and str(u) not in affected_url_samples:
                    affected_url_samples.append(str(u))

        # 1. Executive Summary (Non-Technical)
        agent_lower = f"{agent_id} {agent_name} {sec_title}".lower()
        if defects:
            exec_summary = (
                f"The {agent_name} audit of {biz_name} ({domain}) identified {len(defects)} verified defect(s) "
                f"({len(crit_defects)} critical, {len(high_defects)} high severity) across {crawled_count} representative page(s). "
                f"Primary executive attention is required on: {'; '.join(top_defect_titles[:2])}."
            )
        elif crawled_count == 0:
            exec_summary = (
                f"The {agent_name} evaluation of {biz_name} ({domain}) could not verify live page telemetry for "
                f"{sec_title} because 0 pages were crawled in this run."
            )
        else:
            # Never emit generic compliance conclusions merely because defects is empty.
            exec_summary = (
                f"No defects were recorded by {agent_name} for {sec_title} on {biz_name} ({domain}) "
                f"across {crawled_count} sampled page(s). Absence of findings does not by itself "
                f"establish VERIFIED_PASS unless all applicable checks executed and passed."
            )

        # 2. Business Risk (Grounded directly in verified defects & business context)
        if not defects:
            risk = (
                f"No verified defects were recorded for {sec_title} on {biz_name} in the evaluated sample; "
                f"unmeasured checks or uninspected routes remain outside verified coverage."
            )
        elif "security" in agent_lower or "https" in agent_lower:
            risk = (
                f"Missing security directives do not prevent search robots from indexing your pages on {biz_name}, "
                f"but leave client connections vulnerable to transport downgrade attacks and risk triggering browser security badges that undermine buyer trust. "
                f"Primary defect: {top_defect_titles[0]}."
            )
        elif "speed" in agent_lower or "experience" in agent_lower or "vitals" in agent_lower:
            risk = (
                f"Elevated server response times or visual layout shifts on {biz_name} frustrate mobile visitors, increasing bounce rates and "
                f"dampening search visibility across Google mobile ranking algorithms. Affected: {top_defect_titles[0]}."
            )
        elif "cro" in agent_lower or "conversion" in agent_lower:
            risk = (
                f"Ambiguous calls-to-action or friction in layout ergonomics allow high-intent visitors to leave {biz_name} without taking action, "
                f"suppressing lead generation from current traffic. Identified: {top_defect_titles[0]}."
            )
        else:
            primary_why = top_whys[0] if top_whys else f"Defects in {sec_title} degrade technical health and crawl fidelity."
            risk = f"On {biz_name}, {top_defect_titles[0]}: {primary_why}"

        # 3. Commercial Opportunity (Grounded in domain & verified scope)
        if not defects:
            opp = (
                f"Confirm that all applicable checks for {sec_title} executed with evidence on {biz_name} "
                f"before prioritizing further expansion."
            )
        elif "cro" in agent_lower or "conversion" in agent_lower:
            opp = (
                f"Clarifying value propositions and calls-to-action immediately lifts visitor conversion velocity, "
                f"generating more inquiries from existing organic and paid traffic across {biz_name}."
            )
        elif "security" in agent_lower:
            opp = f"Enforcing strict transport encryption on {biz_name} builds corporate buyer confidence and satisfies enterprise security reviews."
        else:
            opp = (
                f"Remediating the {len(defects)} recorded defect(s) in {sec_title} directly improves visibility and user experience "
                f"for {biz_name}, protecting engagement across {audience}."
            )

        # 4. Why Reader Should Care
        if defects:
            why_care = (
                f"Resolving these {len(defects)} defect(s) protects customer trust, avoids crawler inefficiency, "
                f"and ensures prospective {audience} find and convert on {biz_name}."
            )
        else:
            why_care = (
                f"Confirming executed check coverage in {sec_title} on {biz_name} ensures "
                f"unmeasured areas are not mistaken for verified compliance."
            )

        # 5. Recommended Action
        if crit_defects:
            top_rec = str(_get(crit_defects[0], "recommendation", "") or _get(crit_defects[0], "suggested_fix", "")).strip()
            recommended_action = f"Prioritize critical sprint fix: {top_rec or top_defect_titles[0]}."
        elif high_defects:
            top_rec = str(_get(high_defects[0], "recommendation", "") or _get(high_defects[0], "suggested_fix", "")).strip()
            recommended_action = f"Schedule high-priority remediation: {top_rec or top_defect_titles[0]}."
        elif defects:
            top_rec = str(_get(defects[0], "recommendation", "") or _get(defects[0], "suggested_fix", "")).strip()
            recommended_action = f"Incorporate tactical optimization into regular maintenance: {top_rec or top_defect_titles[0]}."
        else:
            if any(k in agent_lower for k in ["crawl", "index", "robot", "sitemap", "redirect"]):
                recommended_action = "Re-validate edge redirects and XML sitemap endpoints whenever deployment routes are altered."
            elif any(k in agent_lower for k in ["security", "https", "ssl"]):
                recommended_action = "Maintain automated SSL/TLS certificate expiry alerting and review security headers quarterly."
            elif any(k in agent_lower for k in ["speed", "vital", "ttfb", "performance"]):
                recommended_action = "Continuously monitor real-user Core Web Vitals (INP, LCP, CLS) as front-end dependencies are updated."
            elif any(k in agent_lower for k in ["schema", "entity"]):
                recommended_action = "Expand entity graphs to include author credentials, organization contact points, and detailed offer specifications."
            elif any(k in agent_lower for k in ["content", "heading"]):
                recommended_action = "Enforce semantic heading structure and information depth policies across newly published service pages."
            elif any(k in agent_lower for k in ["cro", "conversion"]):
                recommended_action = "Run iterative A/B tests on headline clarity and CTA contrast to optimize inquiry rates from current traffic."
            else:
                recommended_action = f"Incorporate periodic review of {sec_title.lower()} into quarterly engineering and organic growth cycles."

        # Technical Lens: Mechanics Explanation
        sec_l = f"{sec_title} {agent_role} {agent_id}".lower()
        if any(k in sec_l for k in ["image", "media", "webp", "alt"]):
            mechanics = (
                f"{agent_role} inspects image compression formats (WebP/AVIF), responsive picture tags, "
                f"and descriptive alt attributes for accessibility and Google Image search indexation."
            )
        elif any(k in sec_l for k in ["crawl", "index", "robot", "sitemap", "redirect", "status", "canonical"]):
            mechanics = (
                f"{agent_role} evaluates HTTP response status codes, robots.txt crawl permissions, "
                f"canonical link tag consistency, and internal hyperlink graph traversal across target endpoints."
            )
        elif any(k in sec_l for k in ["speed", "vital", "ttfb", "lcp", "performance", "latency"]):
            mechanics = (
                f"{agent_role} measures server response latency (TTFB), Largest Contentful Paint (LCP), "
                f"and layout stability (CLS) against established Google Core Web Vitals performance thresholds."
            )
        elif any(k in sec_l for k in ["schema", "structured data", "json-ld", "entity", "semantic"]):
            mechanics = (
                f"{agent_role} validates JSON-LD entity graph syntax, schema.org vocabulary conformance, "
                f"and Google Rich Results feature eligibility across evaluated templates."
            )
        elif any(k in sec_l for k in ["cro", "conversion", "strategy", "cta", "business"]):
            mechanics = (
                f"{agent_role} assesses call-to-action visibility, value proposition clarity, "
                f"and friction points along primary visitor conversion pathways."
            )
        elif any(k in sec_l for k in ["security", "https", "hsts", "header", "ssl"]):
            mechanics = (
                f"{agent_role} audits TLS protocol encryption, Strict-Transport-Security (HSTS), "
                f"and Content Security Policy headers to ensure compliant transport security."
            )
        else:
            discipline = "Generative Engine Optimization (GEO)" if is_geo else "Technical Search Engine Optimization (SEO)"
            mechanics = (
                f"{agent_role} audits {sec_title} against objective {discipline} standards. "
                f"Unmeasured dimensions remain explicitly designated as DATA_UNAVAILABLE."
            )

        # Technical Lens: Root Cause Analysis
        if defects:
            causes = []
            for f in defects[:3]:
                rc = str(_get(f, "root_cause", "") or "").strip()
                if rc and rc not in causes:
                    causes.append(rc)
            if causes:
                root_cause = "Verified Root Causes: " + " ".join(causes)
            else:
                root_cause = (
                    f"Template divergence or configuration omissions on affected endpoints "
                    f"({', '.join(affected_url_samples[:2]) if affected_url_samples else 'sampled templates'})."
                )
        else:
            root_cause = "No structural failure or architectural defect was recorded in the baseline sample."

        # Technical Lens: Prescriptive Fix
        if defects:
            recs = []
            for f in defects[:2]:
                rec = str(_get(f, "recommendation", "") or _get(f, "suggested_fix", "")).strip()
                if not rec or "implement recommended architectural fix" in rec.lower():
                    rec = "No specific change was written for this finding."
                if rec and rec not in recs:
                    recs.append(rec)
            if recs:
                remediation = " ".join(recs)
            else:
                remediation = (
                    f"Apply recommended architectural patches to the affected endpoints: "
                    f"{', '.join(affected_url_samples[:3]) if affected_url_samples else 'template source files'}."
                )
        else:
            remediation = (
                "No defect-driven remediation was triggered from recorded findings; "
                "verify check execution ledger for any unmeasured checks."
            )

        # Technical Lens: Verification Protocol
        if defects:
            verification = (
                f"Execute regression re-crawl targeting affected URLs ({len(affected_url_samples)} identified). "
                f"Verify that HTTP status codes, DOM AST nodes, and response headers pass automated assertion gates."
            )
        else:
            verification = "Schedule bi-weekly automated crawl surveillance to ensure new template updates maintain clean status."

        ev_ids, ev_citations = _collect_chapter_evidence(defects)
        if defects and ev_ids:
            evidence_basis = (
                f"Backed by {len(ev_ids)} verified evidence artifact(s) ({', '.join(ev_ids[:5])}) "
                f"across {len(affected_url_samples)} affected URL(s) in {crawled_count} crawled page(s)."
            )
        elif defects:
            evidence_basis = (
                f"Derived from {len(defects)} chapter finding(s) across {len(affected_url_samples)} affected URL(s) "
                f"in {crawled_count} crawled page(s)."
            )
        elif crawled_count == 0:
            evidence_basis = "DATA_UNAVAILABLE: 0 pages crawled; no empirical evidence artifacts collected for this chapter."
        else:
            evidence_basis = f"Verified across {crawled_count} crawled sample page(s) with 0 defects recorded."

        return {
            "agent_id": agent_id,
            "agent_name": agent_name,
            "agent_role": agent_role,
            "executive_summary": exec_summary,
            "diagnostic_overview": exec_summary,
            "overview": exec_summary,
            "business_risk": risk,
            "risk": risk,
            "commercial_opportunity": opp,
            "opp": opp,
            "why_reader_should_care": why_care,
            "why_care": why_care,
            "recommended_action": recommended_action,
            "priority_tier": p_tier,
            "technical_mechanics": mechanics,
            "mechanics": mechanics,
            "root_cause_analysis": root_cause,
            "root_cause": root_cause,
            "prescriptive_fix": remediation,
            "remediation": remediation,
            "verification_protocol": verification,
            "verification": verification,
            "evidence_basis": evidence_basis,
            "evidence_citations": ev_citations,
        }

    @classmethod
    def render_empirical_table(
        cls,
        book: Any,
        number: str,
        is_geo: bool = False,
    ) -> str:
        """
        Generates an authoritative, factual HTML empirical data table from real crawl telemetry.
        Never fabricates placeholder numbers (e.g. 145 ms) or mock competitors.
        If data is not measured, outputs explicit fail-closed DATA_UNAVAILABLE disclosures.
        """
        pages = list(_get(book, "pages", []))
        domain = str(_get(book, "domain", "audited domain"))
        report = getattr(book, "report", None)
        findings = list(_get(book, "findings", []))
        sample_pages = pages[:10]

        # 1. Defect Backlog Table (For remediation sections)
        if number in {"53", "L", "46", "47", "48", "K"}:
            header = "<tr><th>Finding ID</th><th>Issue Title</th><th>Severity</th><th>Responsible Team</th><th>Remediation SLA</th></tr>"
            if findings:
                rows = []
                for f in findings[:15]:
                    fid = str(_get(f, "finding_id", "TECH-001"))
                    title = str(_get(f, "title", "Issue"))
                    sev = str(_get(f, "severity", "HIGH")).upper()
                    badge = f"<span class=\"badge-sm {sev.lower()}\">{sev}</span>"
                    team = "Engineering (DevOps)" if "SEO" in str(_get(f, "category", "")) else "Content / Engineering"
                    sla = "48 Hours" if sev == "CRITICAL" else ("5 Business Days" if sev == "HIGH" else "Sprint Backlog")
                    rows.append(f"<tr><td><code>{_esc(fid)}</code></td><td>{_esc(title)}</td><td>{badge}</td><td>{team}</td><td>{sla}</td></tr>")
                return f"<div class=\"data-table-wrap\"><table><thead>{header}</thead><tbody>{''.join(rows)}</tbody></table></div>"
            return "<div class=\"data-table-wrap\"><p class=\"text-xs text-ink-500\">No defect findings stored in the finding register.</p></div>"

        # 2. Competitor / Third-Party Data Table (Fail-Closed Zero-Fake)
        if number in {"05", "33", "34", "F", "19", "20", "21", "22", "23", "D"}:
            bakeoff = _get(report, "competitor_bakeoff") or _get(report, "competitor_seo_parity")
            if bakeoff and isinstance(bakeoff, dict) and bakeoff.get("competitors"):
                comps = bakeoff.get("competitors", [])
                header = "<tr><th>Competitor Domain</th><th>Relationship</th><th>Status</th><th>Observed Parity</th></tr>"
                rows = []
                for c in comps[:5]:
                    c_name = str(_get(c, "domain") or _get(c, "name") or "Competitor")
                    c_rel = str(_get(c, "relationship", "Category Peer"))
                    c_stat = str(_get(c, "status", "EVALUATED"))
                    c_notes = str(_get(c, "notes", "SERP competitor"))
                    rows.append(f"<tr><td><strong>{_esc(c_name)}</strong></td><td>{_esc(c_rel)}</td><td><span class=\"badge-sm clean\">{_esc(c_stat)}</span></td><td>{_esc(c_notes)}</td></tr>")
                return f"<div class=\"data-table-wrap\"><table><thead>{header}</thead><tbody>{''.join(rows)}</tbody></table></div>"
            return (
                "<div class=\"data-table-wrap\"><p class=\"text-xs text-ink-500\">"
                "<strong>DATA_UNAVAILABLE:</strong> Competitor intelligence module was not linked for this run. "
                "In accordance with Dristik's Zero-Fabrication standard, competitor names and market share are not simulated."
                "</p></div>"
            )

        # 3. Search Console / Analytics (Fail-Closed Zero-Fake)
        if number in {"48", "49", "51", "J"}:
            gsc = _get(report, "search_console") or (_get(report, "google_performance", {}) or {}).get("search_console")
            gsc_state = str(_get(gsc, "state", "NOT_CONNECTED"))
            if gsc_state == "MEASURED":
                header = "<tr><th>Dimension</th><th>Metric Value</th><th>Measurement Status</th></tr>"
                clicks = _get(gsc, "clicks", 0)
                impressions = _get(gsc, "impressions", 0)
                rows = [
                    f"<tr><td>Google Search Clicks</td><td>{clicks}</td><td><span class=\"badge-sm clean\">MEASURED</span></td></tr>",
                    f"<tr><td>Google Search Impressions</td><td>{impressions}</td><td><span class=\"badge-sm clean\">MEASURED</span></td></tr>",
                ]
                return f"<div class=\"data-table-wrap\"><table><thead>{header}</thead><tbody>{''.join(rows)}</tbody></table></div>"
            return (
                f"<div class=\"data-table-wrap\"><p class=\"text-xs text-ink-500\">"
                f"<strong>DATA_UNAVAILABLE:</strong> Google Search Console / Analytics telemetry is {gsc_state}. "
                "Traffic, clicks, and revenue figures are excluded under Dristik's evidence governance protocol."
                "</p></div>"
            )

        # 4. Standard Empirical Crawl Inventory Table (Real Measured AST Telemetry)
        if sample_pages:
            header = "<tr><th>#</th><th>Audited URL</th><th>HTTP Status</th><th>Measured TTFB</th><th>Title Length</th><th>Canonical Directives</th></tr>"
            rows = []
            for idx, p in enumerate(sample_pages, 1):
                u = str(_get(p, "url", ""))
                sc = int(_get(p, "status_code", 200) or 200)
                ttfb_raw = _get(p, "ttfb_ms")
                ttfb_str = f"{int(ttfb_raw)} ms" if ttfb_raw is not None and ttfb_raw > 0 else "Unmeasured"
                t = str(_get(p, "title", "") or "")
                c_url = str(_get(p, "canonical_url", "") or "")
                can_label = "Self-Referencing" if (c_url and (c_url == u or c_url == u.rstrip("/"))) else ("Declared" if c_url else "Missing")
                rows.append(
                    f"<tr><td>{idx}</td><td><code>{_esc(u)}</code></td>"
                    f"<td>HTTP {sc}</td><td>{ttfb_str}</td><td>{len(t)} chars</td>"
                    f"<td><span class=\"badge-sm clean\">{can_label}</span></td></tr>"
                )
            return f"<div class=\"data-table-wrap\"><table><thead>{header}</thead><tbody>{''.join(rows)}</tbody></table></div>"

        # 5. Fail-Closed Empty Crawl Notice (Never fake 145 ms!)
        return (
            "<div class=\"data-table-wrap\"><p class=\"text-xs text-ink-500\">"
            "<strong>DATA_UNAVAILABLE:</strong> No pages were crawled on this run. "
            "Zero simulated metrics or placeholder responses are generated."
            "</p></div>"
        )
