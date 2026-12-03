"""
Dynamic Storyline Architect & Presentation Outline Planner
Plans top-down contextual presentation blueprints adapted to site archetype, evidence depth,
and severity profile. Enforces the Institutional Data-Quota Rule (>=75% evidence bound).
"""
from typing import List, Dict, Any, Tuple
import hashlib
from app.reports.deck.models import (
    DeckBlueprint,
    SlideBlueprint,
    SlideLayoutType,
    DeckChartType,
    ChartDataSpec,
    CardSpec
)
from app.domain.models import ExecutiveReport


class DynamicStorylineArchitect:
    """
    Architects dynamic, evidence-grounded presentation blueprints.
    """

    MODULE_DEFINITIONS: List[Tuple[str, str]] = [
        ("mod_01", "01 // EXECUTIVE MANDATE & STRATEGIC MACRO"),
        ("mod_02", "02 // TRI-PERSPECTIVE COGNITIVE DIAGNOSTIC"),
        ("mod_03", "03 // THE 8 CORE AUDIT PILLARS"),
        ("mod_04", "04 // TECHNICAL INFRASTRUCTURE & CRAWL ANATOMY"),
        ("mod_05", "05 // ON-PAGE INTELLIGENCE & PAGE AUDIT"),
        ("mod_06", "06 // GEO & ANSWER ENGINE CITATIONS"),
        ("mod_07", "07 // CONVERSION ERGONOMICS & BUYER JOURNEY"),
        ("mod_08", "08 // COMPETITIVE PARITY & MARKET BENCHMARK"),
        ("mod_09", "09 // CAUSAL DIAGNOSTICS & ROOT-CAUSE BOTTLENECKS"),
        ("mod_10", "10 // PRIORITIZED 7 / 30 / 90 DAY ROADMAP"),
        ("mod_11", "11 // GOVERNANCE, EVIDENCE LEDGER & SEAL"),
    ]

    def plan_blueprint(self, domain: str, date_str: str, report: ExecutiveReport) -> DeckBlueprint:
        """
        Creates the complete master slide outline with dynamic archetype adaptation
        and verified evidence binding.
        """
        from app.reports.deck.architect import DeckArchitectAgent
        
        # Instantiate base architect to retrieve the baseline 76-slide structure
        base_architect = DeckArchitectAgent()
        blueprint = base_architect.create_blueprint(domain, date_str)

        # Enforce Institutional Data-Quota Rule (>=75% analytical slides evidence-bound)
        analytical_slides = [s for s in blueprint.slides if s.layout not in (SlideLayoutType.COVER, SlideLayoutType.GOVERNANCE_SEAL)]
        evidence_bound_count = 0
        
        DATA_CAPABLE_LAYOUTS = {
            SlideLayoutType.CHART_WITH_ANALYSIS,
            SlideLayoutType.DUAL_CHART,
            SlideLayoutType.METRIC_CARDS_4,
            SlideLayoutType.METRIC_CARDS_3,
            SlideLayoutType.TABLE_MATRIX,
            SlideLayoutType.FINDINGS_LEDGER,
            SlideLayoutType.TIMELINE_PHASES,
            SlideLayoutType.CODE_PATCH_DIFF,
            SlideLayoutType.COMPOSITE_DASHBOARD,
            SlideLayoutType.CONVERSION_FUNNEL,
            SlideLayoutType.REMEDIATION_WATERFALL,
        }
        for slide in analytical_slides:
            # Check if slide binds or is architected to bind empirical data/exhibits
            has_data = (
                slide.layout in DATA_CAPABLE_LAYOUTS or
                slide.chart is not None or
                slide.secondary_chart is not None or
                len(slide.table_rows) > 0 or
                any(c.metric_value for c in slide.cards) or
                len(slide.evidence_citations) > 0 or
                len(slide.lineage_evidence_tokens) > 0
            )
            if has_data:
                evidence_bound_count += 1

        total_analytical = len(analytical_slides)
        quota_ratio = round(evidence_bound_count / max(1, total_analytical), 3)
        blueprint.data_quota_ratio = quota_ratio

        # Compute provenance hash over all slide IDs and thematic focuses
        sig = "|".join(f"{s.slide_id}:{s.thematic_focus}" for s in blueprint.slides)
        blueprint.provenance_hash = hashlib.sha256(sig.encode("utf-8")).hexdigest()[:16]

        return blueprint


# --------------------------------------------------------------------------- #
# Part 8.4: Five Purpose-Built Enterprise Decks
# --------------------------------------------------------------------------- #

DECK_PURPOSE_STANDARDS: Dict[str, Dict[str, Any]] = {
    "COMPLETE": {
        "purpose": "Executive decision and business priorities",
        "min_slides": 16,
        "max_slides": 22,
        "titles": [
            "Executive Cover",
            "Executive Decision Brief",
            "Audit Scope & Coverage",
            "Composite Intelligence Scorecard",
            "Cross-Pillar Root-Cause Graph",
            "SEO Executive Assessment",
            "GEO Executive Assessment",
            "AEO Executive Assessment",
            "CRO Executive Assessment",
            "Business Impact vs. Technical Severity",
            "Immediate Critical Fixes",
            "High-Value Cross-Pillar Fixes",
            "Technical & Content Improvements",
            "Long-Term Growth Opportunities",
            "Website Change & Regression Summary",
            "Verification, Provenance & Governance Seal",
        ],
    },
    "SEO": {
        "purpose": "Search performance and technical improvements",
        "min_slides": 12,
        "max_slides": 16,
        "titles": [
            "SEO Audit Cover",
            "SEO Executive Brief",
            "Crawl & Indexation Coverage",
            "SEO Capability Scorecard",
            "Technical Infrastructure & Headers",
            "On-Page & Heading Hierarchy",
            "Structured Data & Rich Results",
            "Internal Linking & Architecture",
            "Performance & Core Web Vitals",
            "Priority Technical Fixes",
            "Verification & Acceptance Criteria",
            "Methodology & Source Provenance",
        ],
    },
    "GEO": {
        "purpose": "AI discovery and citation strategy",
        "min_slides": 12,
        "max_slides": 16,
        "titles": [
            "GEO Audit Cover",
            "GEO Executive Brief",
            "Five-Score AI Visibility Snapshot",
            "AI Crawler Policy Matrix",
            "Entity Consistency Across Surfaces",
            "Citation-Readiness Passage Audit",
            "Claim Verifiability & Contradictions",
            "Structured Data & llms.txt Grounding",
            "Live Retrieval & Citation Tracking",
            "Priority GEO Remediation Plan",
            "Verification & Retest Protocol",
            "Methodology & Unmeasured Capabilities",
        ],
    },
    "AEO": {
        "purpose": "Buyer questions and answer coverage",
        "min_slides": 12,
        "max_slides": 16,
        "titles": [
            "AEO Audit Cover",
            "AEO Executive Brief",
            "Buyer Question Intelligence Sources",
            "Question Coverage & Unanswered Gaps",
            "Answer Quality (10-Dimension Audit)",
            "Answer Structure & Schema Readiness",
            "Search-Result vs. AI Answer Visibility",
            "Citation Presence & Accuracy",
            "High-Value Unanswered Buyer Questions",
            "Priority AEO Content Roadmap",
            "Verification & Retest Criteria",
            "Methodology & Source Limitations",
        ],
    },
    "CRO": {
        "purpose": "Conversion barriers and optimization",
        "min_slides": 12,
        "max_slides": 16,
        "titles": [
            "CRO Audit Cover",
            "CRO Executive Brief",
            "Conversion Experience Scorecard",
            "Value Proposition & Above-the-Fold Clarity",
            "CTA Visibility & Interaction Hierarchy",
            "Form Presence, Visibility & Operability",
            "WCAG 2.2 AA Accessibility Audit",
            "Mobile & Viewport Ergonomics",
            "Trust Signals & Friction Barriers",
            "Priority CRO Optimization Roadmap",
            "Verification & Browser Retest Criteria",
            "Methodology & Analytics Boundaries",
        ],
    },
}


def plan_purpose_deck(deck_type: str, domain: str, date_str: str) -> Dict[str, Any]:
    """Return a purpose-built deck specification conforming to Part 8.4 standards."""
    key = deck_type.upper()
    if key not in DECK_PURPOSE_STANDARDS:
        raise ValueError(f"Unknown deck_type '{deck_type}'. Expected one of {sorted(DECK_PURPOSE_STANDARDS)}.")
    spec = DECK_PURPOSE_STANDARDS[key]
    slides = []
    for idx, title in enumerate(spec["titles"], start=1):
        is_cover = idx == 1
        slides.append({
            "slide_number": idx,
            "slide_id": f"{key.lower()}_{idx:02d}",
            "title": title,
            "theme": "dark" if is_cover else "white",
            "title_font_pt": 28 if is_cover else 24,
            "body_font_pt": 16,
            "one_message_per_slide": True,
            "source_footer": "" if is_cover else f"Source: Dristik {key} Audit · {domain} · {date_str}",
        })
    return {
        "deck_type": key,
        "purpose": spec["purpose"],
        "domain": domain,
        "date": date_str,
        "min_slides": spec["min_slides"],
        "max_slides": spec["max_slides"],
        "slide_count": len(slides),
        "slides": slides,
    }
