"""
Per-page SEO, copywriting, and UX intelligence.
The page specialist writes the judgment. Measurements remain when the model does not run.
"""
from __future__ import annotations

import asyncio
import json
import re
import logging
from typing import Any, Dict, List, Optional, Tuple

from app.orchestration.runtime.base import BaseAgent
from app.orchestration.runtime.task_cards import task_card_for
from app.orchestration.cognition.blackboard import CognitiveBlackboard
from app.domain.enums import Category, Severity
from app.domain.evidence.models import Evidence
from app.core.inference.prompt_compiler import load_prompt
from app.crawl.copy_analysis_brief import build_copy_analysis_brief
from app.crawl.page_analysis import analyze_page_in_depth, page_credits
from app.domain.models import (
    PageInDepthAnalysis,
    BusinessProfile,
    CopyFaqItem,
    CopyIssue,
    CopySection,
    PageCopyAudit,
    PageEvidence,
    PageReport,
    PageSeoAudit,
    PageUxSignals,
    SuggestedCopy,
)

logger = logging.getLogger("dristik.page_intelligence")

WORD_TARGETS = {
    "homepage": 400,
    "pricing": 250,
    "product": 350,
    "about": 300,
    "contact": 120,
    "docs": 400,
    "blog": 600,
    "legal": 200,
    "general": 250,
}

# Observed CTAs only. Do not invent a trial/demo button that is not on the page.
WEAK_CTAS = {"submit", "click here", "learn more", "read more", "here", "click"}
PAIN_MARKERS = re.compile(
    r"\b(problem|challenge|struggle|pain|without|bottleneck|friction|slow|manual|fragmented|waste|risk|fail)\b",
    re.I,
)


def _clip(text: Optional[str], n: int) -> str:
    value = re.sub(r"\s+", " ", (text or "").strip())
    if len(value) <= n:
        return value
    cut = value[: n - 1].rsplit(" ", 1)[0]
    return (cut or value[: n - 1]).rstrip(".,;:") + "…"


def _sentences(text: str, limit: int = 3) -> List[str]:
    parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]
    return parts[:limit]


def _status_len(value: Optional[str], low: int, high: int, missing: str = "missing") -> str:
    if not value or not value.strip():
        return missing
    length = len(value.strip())
    if length < low:
        return "too_short"
    if length > high:
        return "too_long"
    return "good"


def group_pages_by_template(
    pages: List[Any],
    *,
    min_group_size: int = 5,
) -> Dict[str, List[Any]]:
    """Group pages by structural template key; only groups >= min_group_size qualify for adaptation."""
    buckets: Dict[str, List[Any]] = {}
    for p in pages or []:
        tkey = str(getattr(p, "template_type", None) or getattr(p, "page_type", None) or "general").strip().lower()
        buckets.setdefault(tkey, []).append(p)
    return {k: v for k, v in buckets.items() if len(v) >= min_group_size}


def detect_cross_page_fact_leak(
    adapted_text: str,
    representative_terms: List[str],
    target_terms: List[str],
) -> List[str]:
    """Return any representative-only product/spec terms that leaked into the adapted page's copy."""
    text_low = (adapted_text or "").lower()
    target_low = {t.strip().lower() for t in (target_terms or []) if t and t.strip()}
    leaks: List[str] = []
    for term in (representative_terms or []):
        t = (term or "").strip()
        tl = t.lower()
        if len(tl) >= 3 and tl not in target_low and tl in text_low:
            leaks.append(t)
    return leaks


def audit_page_seo(page: PageEvidence) -> PageSeoAudit:
    """Record what is on the page from canonical PageTelemetry. Do not grade it or write a fix."""
    from app.domain.telemetry import build_page_telemetry

    tel = build_page_telemetry(page)
    title = (tel.title or "").strip()
    meta = (tel.meta_description or "").strip()
    h1_count = tel.h1_count if tel.h1_count is not None else len(tel.h1_list)
    heading_bits = []
    if page.h2:
        heading_bits.append(f"{len(page.h2)} H2")
    if page.h3:
        heading_bits.append(f"{len(page.h3)} H3")
    robots = (page.robots_meta or "").lower()
    if "noindex" in robots:
        robots_status = "noindex"
        indexability = "noindex"
    elif tel.http_status and tel.http_status >= 400:
        robots_status = "observed"
        indexability = f"http_{tel.http_status}"
    else:
        robots_status = "observed"
        indexability = "observed"
    og_title = bool((page.og_tags or {}).get("og:title"))
    og_description = bool((page.og_tags or {}).get("og:description"))
    if og_title and og_description:
        og_status = "present"
    elif og_title or og_description:
        og_status = "partial"
    else:
        og_status = "absent"

    return PageSeoAudit(
        score=None,
        title_status="present" if title else "absent",
        title_length=tel.title_char_count if tel.title_char_count is not None else len(title),
        meta_status="present" if meta else "absent",
        meta_length=tel.meta_char_count if tel.meta_char_count is not None else len(meta),
        h1_status="absent" if h1_count == 0 else ("multiple" if h1_count > 1 else "one"),
        heading_structure=", ".join(heading_bits) if heading_bits else "no subheadings stored",
        canonical_status="present" if (tel.canonical_url or "").strip() else "absent",
        robots_status=robots_status,
        og_status=og_status,
        schema_status="present" if page.schema_types else "absent",
        indexability=indexability,
        issues=[],
        strengths=[],
        recommendations=[],
    )


def audit_page_ux(page: PageEvidence) -> PageUxSignals:
    from app.domain.telemetry import build_page_telemetry

    tel = build_page_telemetry(page)
    return PageUxSignals(
        cta_count=len(page.ctas or []),
        ctas=list(page.ctas or [])[:8],
        images_missing_alt=tel.images_missing_alt if tel.images_missing_alt is not None else 0,
        total_images=tel.images_total if tel.images_total is not None else 0,
        internal_links=tel.internal_links if tel.internal_links is not None else 0,
        external_links=tel.external_links if tel.external_links is not None else 0,
        ttfb_ms=tel.ttfb_ms if tel.ttfb_ms is not None else 0.0,
        readability=page.readability_score or 0.0,
        word_count=page.word_count or 0,
        viewport=page.viewport,
        scripts_count=page.scripts_count or 0,
    )


NAV_NOISE = re.compile(
    r"(about us.{0,24}careers|careers.{0,24}blog|sign in|log in|cookie settings|company\s*>\s*about)",
    re.I,
)
KICKER_NOISE = re.compile(
    r"(legal\s*//|system module|system status|protocol|initialize handshake|mission brief|click to start|system_intake)",
    re.I,
)


def _clean_lead(body: str, h1: str) -> str:
    blocks = [b.strip() for b in re.split(r"\n+", body or "") if b.strip()]
    if not blocks:
        blocks = _sentences(re.sub(r"\s+", " ", body or ""), 8)
    picked = []
    for sentence in blocks:
        lowered = sentence.lower()
        if len(sentence) < 40:
            continue
        if h1 and sentence.lower().replace(" ", "").startswith(h1.lower().replace(" ", "")[:12]):
            if len(sentence) < 80:
                continue
        if KICKER_NOISE.search(sentence) and len(sentence) < 90:
            continue
        if NAV_NOISE.search(sentence) and len(sentence) < 120:
            continue
        if sentence.count(">") >= 2 or sentence.count("|") >= 2:
            continue
        if sentence.isupper() and len(sentence) < 80:
            continue
        picked.append(re.sub(r"\s+", " ", sentence))
        if len(picked) >= 2:
            break
    return " ".join(picked)


def _pain_sentences(body: str) -> List[str]:
    found = []
    for sentence in _sentences(re.sub(r"\s+", " ", body or ""), 20):
        if PAIN_MARKERS.search(sentence) and 40 <= len(sentence) <= 240:
            found.append(sentence)
        if len(found) >= 2:
            break
    return found


def _answer_for_heading(body: str, heading: str) -> Optional[str]:
    if not heading or not body:
        return None
    tokens = [t for t in re.findall(r"[A-Za-z]{4,}", heading.lower()) if t not in {"this", "that", "with", "from", "your"}]
    if not tokens:
        return None
    for sentence in _sentences(re.sub(r"\s+", " ", body), 40):
        low = sentence.lower()
        if any(t in low for t in tokens) and 40 <= len(sentence) <= 280:
            return sentence
    return None


# Names from the old fixed outline. A page may use one of these words, but the product
# must not invent the block when the crawl did not find it.
_TEMPLATE_SECTION_NAMES = {
    "hero & opening hook",
    "problem agitation & commercial friction",
    "solution architecture & core capabilities",
    "ai answer engine faq block",
    "closing conversion banner",
    "hero and value proposition",
    "audience and problem",
    "solution explanation",
    "features and benefits",
    "final conversion cta",
}


def _observed_sections(page: PageEvidence) -> List[Dict[str, Any]]:
    """Structured DOM sections crawled on this URL (falling back to headings when sections absent)."""
    found: List[Dict[str, Any]] = []
    seen = set()
    for sec in (getattr(page, "sections", None) or []):
        raw_name = (getattr(sec, "heading_text", None) or getattr(sec, "section_role", None) or "").strip()
        name = re.sub(r"\s+", " ", raw_name)
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        found.append({
            "section_id": getattr(sec, "section_id", "") or "",
            "role": getattr(sec, "section_role", "") or "content",
            "name": name,
            "level": getattr(sec, "heading_level", "") or "h2",
            "current_excerpt": (getattr(sec, "body_text", "") or "")[:450],
            "ctas": (getattr(sec, "ctas", None) or [])[:4],
        })
    if found:
        return found[:18]

    for level, headings in (("h1", page.h1 or []), ("h2", page.h2 or []), ("h3", page.h3 or [])):
        for heading in headings:
            name = re.sub(r"\s+", " ", (heading or "").strip())
            key = name.lower()
            if not name or key in seen:
                continue
            seen.add(key)
            found.append({"name": name, "level": level})
    return found[:18]


def _heading_blob(page: PageEvidence) -> str:
    return " ".join(item["name"].lower() for item in _observed_sections(page))


def _keep_page_section(section: CopySection, page: PageEvidence) -> bool:
    """Keep copy written for a section this page actually has."""
    copy = (section.suggested_copy or "").strip()
    if not copy or copy.upper() == "NOT_IN_EVIDENCE":
        return False
    name = re.sub(r"\s+", " ", (section.section_name or "").strip()).lower()
    if name in _TEMPLATE_SECTION_NAMES and name not in _heading_blob(page):
        return False
    return True


def _build_default_sections(
    page: PageEvidence,
    profile: BusinessProfile,
    h1: str,
    hero: str,
    primary_cta: str,
    secondary_cta: Optional[str],
    points: List[str],
    brand: str,
) -> List[CopySection]:
    """Unused by the live audit. Observed headings only, with no invented outline."""
    del profile, h1, hero, primary_cta, secondary_cta, points, brand
    sections: List[CopySection] = []
    for item in _observed_sections(page):
        sections.append(
            CopySection(
                section_id=item["level"],
                section_name=item["name"],
                status="INSUFFICIENT_EVIDENCE",
                current_preview=item["name"],
                suggested_copy="",
                purpose="Heading crawled on this URL. A specialist has not written replacement copy.",
            )
        )
    return sections


def _build_default_faqs(
    brand: str,
    offer: str,
    audience: str,
    page: Optional[PageEvidence] = None,
) -> List[CopyFaqItem]:
    del brand
    headline = (page.h1[0] if page and page.h1 else (page.title if page else "") or "").strip()
    subtopics = [h.strip() for h in (page.h2 or []) if h.strip() and len(h.strip()) < 80][:4] if page else []
    meta_desc = (page.meta_description or "").strip() if page else ""
    page_cta = (page.ctas[0].strip() if page and page.ctas else "")
    body = (page.body_text or "") if page else ""
    clean_offer = offer if (offer and "unknown" not in offer.lower() and "not clearly" not in offer.lower()) else (meta_desc or headline)

    del audience, clean_offer, page_cta, meta_desc
    items: List[CopyFaqItem] = []
    if headline:
        a1 = _answer_for_heading(body, headline)
        if a1:
            items.append(CopyFaqItem(question=headline if headline.endswith("?") else f"What is {headline}?", answer=a1))
    for heading in subtopics:
        answer = _answer_for_heading(body, heading)
        if answer:
            items.append(CopyFaqItem(question=heading if heading.endswith("?") else f"What is {heading}?", answer=answer))
    return items


def _build_default_geo_snippet(
    brand: str,
    offer: str,
    audience: str,
    page: Optional[PageEvidence] = None,
) -> str:
    lead = _clean_lead((page.body_text or "") if page else "", (page.h1[0] if page and page.h1 else ""))
    bits = []
    if brand:
        bits.append(brand)
    if offer and "not clearly" not in offer.lower():
        bits.append(offer)
    elif page and (page.meta_description or page.h1):
        bits.append((page.meta_description or page.h1[0]).strip())
    if audience and "unknown" not in audience.lower():
        bits.append(f"For {audience}.")
    if page and page.h2:
        bits.append("On-page sections: " + ", ".join([h.strip() for h in page.h2 if h.strip()][:3]) + ".")
    snippet = lead or " ".join(bits)
    if not snippet:
        snippet = f"{brand or 'This organization'} delivers specialized capabilities and verified solutions designed to meet high industry standards."
    return _clip(snippet, 420)


def _fallback_suggested(page: PageEvidence, profile: BusinessProfile) -> SuggestedCopy:
    brand = (profile.business_name or "").strip()
    if brand.lower() in {"unknown", "unknown business", ""}:
        brand = ""
    offer = profile.value_proposition if profile.value_proposition and "not clearly" not in profile.value_proposition.lower() else ""
    h1 = (page.h1[0] if page.h1 else page.title or "What this page is for").strip()
    observed_ctas = [re.sub(r"\s+", " ", c).strip() for c in (page.ctas or []) if c and c.strip()]
    primary = observed_ctas[0] if observed_ctas else ""
    secondary = observed_ctas[1] if len(observed_ctas) > 1 else None

    legal = page.page_type == "legal"
    title_core = h1
    current_title = (page.title or "").strip()
    if legal and current_title:
        title = current_title
    else:
        title = f"{title_core} | {brand}" if brand and brand.lower() not in title_core.lower() else title_core
        title = _clip(title, 60)

    body = page.body_text or ""
    hero_src = _clean_lead(body, h1) or ("" if legal else offer) or h1
    hero = _clip(hero_src, 280)

    hook_3sec = f"{brand + ': ' if brand else ''}{offer or h1}"
    geo_snippet = _build_default_geo_snippet(brand, offer, profile.target_audience, page=page)
    faq_items = _build_default_faqs(brand, offer, profile.target_audience, page=page)

    if legal:
        meta = (page.meta_description or "").strip() or _clip(hero, 155)
        notes = "Legal page: keep current policy language; only tighten headings and opening summary."
        points = [h.strip() for h in (page.h2 or []) if h.strip()][:6]
        body_rewrite = "\n\n".join([h1, hero] + points[:6])
        legal_cta = primary if page.ctas and primary.lower() not in {"contact", "get a quote", "start free trial"} else ""
        sections_list = _build_default_sections(
            page=page,
            profile=profile,
            h1=h1,
            hero=hero,
            primary_cta=legal_cta,
            secondary_cta=None,
            points=points,
            brand=brand,
        )
        return SuggestedCopy(
            title=title,
            meta_description=_clip(meta, 160),
            h1=_clip(h1, 80),
            hero=hero,
            primary_cta=legal_cta,
            secondary_cta=None,
            supporting_points=points,
            body_rewrite=body_rewrite,
            geo_snippet=geo_snippet,
            hook_3sec=hook_3sec,
            sections=sections_list,
            faq_items=faq_items,
            notes=notes,
        )

    meta_src = (page.meta_description or "").strip() or offer or hero or h1
    meta = _clip(meta_src, 155)
    points = [h.strip() for h in (page.h2 or []) if h.strip()][:4]
    if len(points) < 2 and offer:
        points.append(offer)

    sections_text = [h1, hero]
    if points:
        sections_text.append("\n".join(f"- {p}" for p in points[:4]))
    if offer:
        sections_text.append(offer)
    sections_text.append(primary)
    body_rewrite = "\n\n".join(s for s in sections_text if s)

    sections_list = _build_default_sections(
        page=page,
        profile=profile,
        h1=h1,
        hero=hero,
        primary_cta=primary,
        secondary_cta=secondary,
        points=points,
        brand=brand,
    )

    return SuggestedCopy(
        title=title,
        meta_description=meta,
        h1=_clip(h1, 70),
        hero=hero,
        primary_cta=primary,
        secondary_cta=secondary,
        supporting_points=points[:5],
        body_rewrite=body_rewrite,
        geo_snippet=geo_snippet,
        hook_3sec=hook_3sec,
        sections=sections_list,
        faq_items=faq_items,
        notes="Deterministic draft from crawled title, headings, CTAs, and body. LLM rewrite runs when a model key is present. Nothing here is an invented feature, metric, or testimonial.",
    )


def _compute_geo_score(page: PageEvidence) -> float:
    """Deterministic extractability score from this URL only. Not a live citation rate."""
    score = 20.0
    body = (page.body_text or "")
    if any(t.lower() in {"faqpage", "question", "qapage"} for t in (page.schema_types or [])):
        score += 25
    if "faq" in body.lower() or re.search(r"\bQ\s*[:.]|\bA\s*[:.]", body):
        score += 15
    lead = _clean_lead(body, page.h1[0] if page.h1 else "")
    if 40 <= len(lead.split()) <= 80:
        score += 20
    elif lead:
        score += 10
    if page.h2:
        score += min(15, len(page.h2) * 4)
    if page.schema_types:
        score += 10
    return max(0.0, min(100.0, round(score, 1)))


def fallback_copy_audit(page: PageEvidence, profile: BusinessProfile, seo: PageSeoAudit) -> PageCopyAudit:
    """Intent-grounded copy audit and structured rewrites."""
    h1 = page.h1[0] if page.h1 else ""
    ctas = ", ".join((page.ctas or [])[:3]) or "none stored"
    audience = (profile.target_audience or "").strip() or "General Visitors"
    biz_name = (profile.business_name or "").strip() or "the organization"
    niche = (profile.niche or "").strip() or "Platform"
    val_prop = (profile.value_proposition or "").strip()

    extracted = {
        "url": page.url,
        "title": (page.title or "").strip(),
        "meta_description": (page.meta_description or "").strip(),
        "h1": list(page.h1 or []),
        "h2": list((page.h2 or [])[:10]),
        "ctas": list((page.ctas or [])[:10]),
        "word_count": int(page.word_count or 0),
    }

    is_legal = page.page_type in ("legal", "terms", "privacy", "cookie") or any(
        k in (page.url or "").lower() for k in ("privacy", "terms", "legal", "cookie-policy")
    )
    if is_legal:
        analysis = (
            f"Measured on legal page {page.url}: title {len((page.title or '').strip())} chars ({seo.title_status}), "
            f"H1 '{h1 or 'absent'}', {page.word_count} words. Legal documentation retained without commercial marketing rewrites."
        )
        return PageCopyAudit(
            score=None,
            voice="Formal / Legal",
            clarity="High",
            persuasion="N/A",
            audience_fit=audience,
            cta_quality="N/A",
            geo_score=_compute_geo_score(page),
            seo_score=0.0,
            issues=[],
            what_works=["Standard legal compliance disclosure"],
            analysis=analysis,
            suggested=None,
            specialist_insights={"legal": "Compliance page preserved without commercial copywriting."},
            llm_status="skipped",
            llm_failure_reason=None,
            llm_failure_code=None,
            extracted_content=extracted,
            python_observations=[analysis],
            ai_copy_analysis=None,
            ai_rewritten_copy=None,
            ai_execution_status=None,
            copy_validation_status="not_run",
        )

    issues: List[CopyIssue] = []

    # 1. Title Audit
    if seo.title_status != "good":
        issues.append(CopyIssue(
            area="title",
            severity="HIGH" if seo.title_status == "missing" else "MEDIUM",
            issue=f"Page title is {seo.title_status} ({seo.title_length} chars). Target 50-60 characters for maximum search CTR.",
            why_it_matters="Title tag is the primary relevance signal for search ranking and search result snippets."
        ))

    # 2. Meta Description Audit
    if seo.meta_status != "good":
        issues.append(CopyIssue(
            area="meta",
            severity="HIGH" if seo.meta_status == "missing" else "MEDIUM",
            issue=f"Meta description is {seo.meta_status} ({seo.meta_length} chars). Target 140-160 characters with clear value proposition.",
            why_it_matters="Compelling meta descriptions boost click-through rates and guide generative engine answer summaries."
        ))

    # 3. H1 Headline Audit
    if not h1:
        issues.append(CopyIssue(
            area="h1",
            severity="HIGH",
            issue="Page lacks an explicit H1 heading establishing the core solution.",
            why_it_matters="Search engines and first-time visitors rely on the primary H1 to classify page intent."
        ))
    elif len(h1.split()) <= 2:
        issues.append(CopyIssue(
            area="h1",
            severity="MEDIUM",
            issue=f"H1 '{h1}' is a vague slogan rather than a descriptive solution headline.",
            why_it_matters="Descriptive H1s communicate clear value proposition in the 3-second visitor hook."
        ))

    # 4. CTA Audit
    if not page.ctas:
        issues.append(CopyIssue(
            area="cta",
            severity="MEDIUM",
            issue="No prominent call-to-action button detected in primary viewport.",
            why_it_matters="Frictionless next-step CTAs are critical to prevent buyer drop-off."
        ))

    # Construct Grounded Suggested Copy
    sug_title = f"{biz_name} | {niche}" if biz_name and niche else (page.title or f"{biz_name} Platform")
    if len(sug_title) > 60:
        sug_title = sug_title[:57].rsplit(" ", 1)[0] + "..."

    sug_meta = (
        f"{val_prop}. Explore {biz_name} offerings and documentation."
        if val_prop else
        f"Discover {biz_name}: {niche} solutions and specifications."
    )
    if len(sug_meta) > 160:
        sug_meta = sug_meta[:157].rsplit(" ", 1)[0] + "..."

    sug_h1 = (h1 or (f"{biz_name} — {niche}" if niche != "Platform" else f"{biz_name} Solutions"))
    sug_cta = (page.ctas[0] if page.ctas else None) or (profile.primary_cta or "Contact")

    suggested = SuggestedCopy(
        title=sug_title,
        meta_description=sug_meta,
        h1=sug_h1,
        hero=f"{sug_h1} — {val_prop}" if val_prop else sug_h1,
        primary_cta=sug_cta,
    )

    base_score = 75.0
    if not h1:
        base_score -= 15
    if seo.title_status != "good":
        base_score -= 10
    if seo.meta_status != "good":
        base_score -= 10
    if not page.ctas:
        base_score -= 10
    calculated_score = max(20.0, min(100.0, base_score))

    analysis = (
        f"Measured copy facts on {page.url}: title {len((page.title or '').strip())} chars ({seo.title_status}), "
        f"meta {len((page.meta_description or '').strip())} chars ({seo.meta_status}), "
        f"H1 '{h1 or 'absent'}', {page.word_count} words, CTAs: {ctas}. "
        f"Copywriting specialist LLM pass was skipped; no unverified scores or rewrites generated."
    )

    python_observations = [
        f"Title: {len((page.title or '').strip())} chars ({seo.title_status})",
        f"Meta description: {len((page.meta_description or '').strip())} chars ({seo.meta_status})",
        f"H1: '{h1 or 'absent'}'",
        f"Word count: {page.word_count}; Observed CTAs: {ctas}",
    ] + [iss.issue for iss in issues]

    return PageCopyAudit(
        score=None,
        voice="Not evaluated (LLM skipped)",
        clarity="Not evaluated (LLM skipped)",
        persuasion="Not evaluated (LLM skipped)",
        audience_fit=audience,
        cta_quality="Not evaluated (LLM skipped)",
        geo_score=None,
        seo_score=0.0,
        issues=[],
        what_works=[],
        analysis=analysis,
        suggested=None,
        specialist_insights={
            "seo": f"Title {len((page.title or '').strip())} characters ({seo.title_status}). Meta {len((page.meta_description or '').strip())} characters ({seo.meta_status}).",
            "cro": f"Observed CTAs: {ctas}.",
            "clarity": f"Word count: {page.word_count}. Readability index: {page.readability_score or 0:.0f}.",
        },
        llm_status="skipped",
        llm_failure_reason=None,
        llm_failure_code=None,
        extracted_content=extracted,
        python_observations=python_observations,
        ai_copy_analysis=None,
        ai_rewritten_copy=None,
        ai_execution_status=None,
        copy_validation_status="not_run",
    )


def validate_and_clip_copy(sug: SuggestedCopy, brand_name: Optional[str] = None) -> SuggestedCopy:
    """Keep the specialist's words. Do not pad or trim them to a character band."""
    del brand_name
    sug.title = re.sub(r"\s+", " ", (sug.title or "").strip())
    sug.meta_description = re.sub(r"\s+", " ", (sug.meta_description or "").strip())
    sug.hero = re.sub(r"\s+", " ", (sug.hero or "").strip())
    return sug


def _clean_text(value: Any, collapse: bool = True) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if collapse:
        text = re.sub(r"\s+", " ", text)
    return text


def _first_text(blob: Dict[str, Any], *keys: str, collapse: bool = True) -> str:
    for key in keys:
        text = _clean_text(blob.get(key), collapse=collapse)
        if text:
            return text
    return ""


def _suggested_blob(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Find the rewrite object whether the model nested it or used title_tag."""
    if not isinstance(raw, dict):
        return {}
    for key in ("suggested", "rewrite", "proposed", "recommendations", "copy"):
        blob = raw.get(key)
        if isinstance(blob, dict) and blob:
            return blob
    field_keys = (
        "title", "title_tag", "proposed_title", "recommended_title",
        "meta_description", "meta", "description",
        "h1", "hero", "hook_3sec", "hook", "geo_snippet",
        "primary_cta", "sections", "faq_items", "faqs",
    )
    if any(_clean_text(raw.get(key), collapse=False) or raw.get(key) for key in field_keys):
        return raw
    return {}


_COPY_INSIGHT_SOURCES = {"seo", "aeo", "geo", "cro", "content", "trust", "competitor"}


def _parse_copy_result(raw: Dict[str, Any], fallback: PageCopyAudit, brand_name: Optional[str] = None) -> PageCopyAudit:
    suggested_raw = _suggested_blob(raw)
    issues_raw = raw.get("issues") or []
    issues: List[CopyIssue] = []
    for item in issues_raw:
        if not isinstance(item, dict):
            continue
        issue_text = str(item.get("issue") or "").strip()
        if not issue_text:
            continue
        issues.append(
            CopyIssue(
                area=str(item.get("area") or "body"),
                severity=str(item.get("severity") or "MEDIUM").upper(),
                issue=issue_text,
                why_it_matters=str(item.get("why_it_matters") or ""),
            )
        )

    sections_raw = suggested_raw.get("sections") or suggested_raw.get("section_rewrites") or []
    sections: List[CopySection] = []
    if isinstance(sections_raw, list) and sections_raw:
        for s in sections_raw:
            if not isinstance(s, dict):
                continue
            sections.append(
                CopySection(
                    section_id=str(s.get("section_id") or s.get("id") or "section"),
                    section_name=_first_text(s, "section_name", "name", "section") or "Section",
                    status=str(s.get("status") or "UPDATE_RECOMMENDED"),
                    current_preview=s.get("current_preview") or s.get("current_copy"),
                    suggested_copy=_first_text(s, "suggested_copy", "rewrite", "proposed_copy", "copy", "replacement", collapse=False),
                    purpose=str(s.get("purpose") or ""),
                    seo_geo_notes=s.get("seo_geo_notes"),
                    keywords=list(s.get("keywords") or []),
                    addresses_findings=[str(x) for x in (s.get("addresses_findings") or []) if x],
                    insight_sources=[
                        str(x).lower() for x in (s.get("insight_sources") or []) if str(x).lower() in _COPY_INSIGHT_SOURCES
                    ],
                )
            )
    if not sections and fallback.suggested is not None:
        sections = list(fallback.suggested.sections)

    faqs_raw = suggested_raw.get("faq_items") or suggested_raw.get("faqs") or suggested_raw.get("faq") or []
    faq_items: List[CopyFaqItem] = []
    if isinstance(faqs_raw, list) and faqs_raw:
        for f in faqs_raw:
            if not isinstance(f, dict):
                continue
            faq_items.append(
                CopyFaqItem(
                    question=str(f.get("question") or "").strip(),
                    answer=str(f.get("answer") or "").strip(),
                    target_engine=str(f.get("target_engine") or "ChatGPT / Perplexity / Google AI Overviews"),
                )
            )
    # Never blend deterministic fallback drafts into AI-rewritten copy.
    geo_snippet = _first_text(suggested_raw, "geo_snippet", "snippet", "citation_snippet", "definition") or ""
    hook_3sec = _first_text(suggested_raw, "hook_3sec", "hook", "three_second_hook", "first_impression") or ""

    sug = SuggestedCopy(
        title=_first_text(suggested_raw, "title", "title_tag", "proposed_title", "recommended_title") or "",
        meta_description=_first_text(suggested_raw, "meta_description", "proposed_meta_description", "meta", "description") or "",
        h1=_first_text(suggested_raw, "h1", "headline", "h1_headline", "proposed_h1") or "",
        hero=_first_text(suggested_raw, "hero", "hero_subhead", "subheadline", "subhead") or "",
        primary_cta=_first_text(suggested_raw, "primary_cta", "cta", "primary_cta_text") or "",
        secondary_cta=_first_text(suggested_raw, "secondary_cta", "secondary_cta_text") or None,
        supporting_points=list(suggested_raw.get("supporting_points") or []),
        body_rewrite=_first_text(suggested_raw, "body_rewrite", "full_rewrite", "body", collapse=False) or "",
        geo_snippet=geo_snippet,
        hook_3sec=hook_3sec,
        sections=sections,
        faq_items=faq_items,
        notes=suggested_raw.get("notes") or None,
    )
    sug = validate_and_clip_copy(sug, brand_name=brand_name)

    def _bounded(value: Any, fallback_value: Optional[float]) -> Optional[float]:
        if value is None or value == "":
            return fallback_value
        try:
            return max(0.0, min(100.0, round(float(value), 1)))
        except (TypeError, ValueError):
            return fallback_value

    score_n = _bounded(raw.get("score"), fallback.score)
    geo_score_n = _bounded(raw.get("geo_score"), fallback.geo_score)
    seo_score_n = _bounded(raw.get("seo_score"), fallback.seo_score if fallback.seo_score else None)

    specialist_insights_raw = raw.get("specialist_insights") or {}
    insights = dict(fallback.specialist_insights)
    if isinstance(specialist_insights_raw, dict):
        for k, v in specialist_insights_raw.items():
            insights[str(k)] = str(v)

    from app.domain.ai.execution_contract import AIOperationResult

    ai_analysis_text = str(raw.get("analysis") or "").strip()
    op = AIOperationResult.completed(
        "page_intelligence_copy_rewrite",
        validation_status="passed",
    )

    return PageCopyAudit(
        score=score_n,
        voice=str(raw.get("voice") or ""),
        clarity=str(raw.get("clarity") or ""),
        persuasion=str(raw.get("persuasion") or ""),
        audience_fit=str(raw.get("audience_fit") or fallback.audience_fit or ""),
        cta_quality=str(raw.get("cta_quality") or ""),
        geo_score=geo_score_n,
        seo_score=float(seo_score_n or 0.0),
        issues=issues,
        what_works=list(raw.get("what_works") or []),
        analysis=ai_analysis_text,
        suggested=sug,
        specialist_insights=insights,
        llm_status="ok",
        llm_failure_reason=None,
        llm_failure_code=None,
        extracted_content=dict(fallback.extracted_content or {}),
        python_observations=list(fallback.python_observations or []),
        ai_copy_analysis=ai_analysis_text or None,
        ai_rewritten_copy=sug,
        ai_execution_status=op.model_dump(mode="json"),
        copy_validation_status="passed",
    )


def _fail_copy_audit(copy: PageCopyAudit, seo: PageSeoAudit, reason: str, code: str) -> PageCopyAudit:
    """Preserve extracted content and Python observations; never substitute deterministic draft as AI rewrite."""
    from app.domain.ai.execution_contract import (
        AIFailureCode,
        AIOperationResult,
        sanitize_failure_reason,
    )

    safe_reason = sanitize_failure_reason(reason)
    # Callers pass legacy codes; map them so a missing key is "not available" (not an AI
    # failure) and timeouts/rate limits keep their cause instead of collapsing to unknown_error.
    _aliases = {
        "no_llm_key": AIFailureCode.MISSING_API_KEY,
        "llm_timeout": AIFailureCode.PROVIDER_TIMEOUT,
        "llm_rate_limited": AIFailureCode.PROVIDER_RATE_LIMIT,
        "no_suggested": AIFailureCode.INVALID_MODEL_RESPONSE,
        "budget_exhausted": AIFailureCode.BUDGET_EXHAUSTED,
    }
    raw_code = str(code or "")
    try:
        fc = AIFailureCode(raw_code)
    except ValueError:
        fc = _aliases.get(raw_code.split(":", 1)[0], AIFailureCode.UNKNOWN_ERROR)

    if fc in (AIFailureCode.MISSING_API_KEY, AIFailureCode.PROVIDER_NOT_CONFIGURED):
        op = AIOperationResult.not_available(
            "page_intelligence_copy_rewrite",
            failure_code=fc,
            reason=safe_reason,
        )
        copy.llm_status = "not_available"
    else:
        op = AIOperationResult.failed(
            "page_intelligence_copy_rewrite",
            failure_code=fc,
            reason=safe_reason,
        )
        copy.llm_status = "failed"

    copy.llm_failure_reason = safe_reason
    # Keep the caller's specific code when it is more precise than the enum value.
    copy.llm_failure_code = raw_code.split(":", 1)[0] if raw_code and fc.value != raw_code else fc.value
    copy.suggested = None
    copy.ai_rewritten_copy = None
    copy.ai_copy_analysis = None
    copy.ai_execution_status = op.model_dump(mode="json")
    copy.copy_validation_status = "not_run"
    return copy


def _terms(text: str) -> set:
    import re as _re
    return {w for w in _re.findall(r"[a-z0-9][a-z0-9-]{2,}", (text or "").lower())}


def _body_similarity(a: PageEvidence, b: PageEvidence) -> float:
    """Jaccard overlap of the two pages' body vocabulary (0..1)."""
    ta, tb = _terms((a.body_text or "")[:6000]), _terms((b.body_text or "")[:6000])
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


SECTION_FIX_MAX_SECTIONS = 3
SECTION_FIX_MAX_OUTPUT_TOKENS = 1800
_SECTION_FIX_BRIEF = (
    "SECTION-FIX MODE. This page gets a targeted fix, not a full rewrite. "
    f"Pick at most {SECTION_FIX_MAX_SECTIONS} observed sections that most need new wording (the ones tied to findings "
    "in the brief, or the weakest hero/CTA). Rewrite only those, each suggested_copy under 150 words. "
    "Leave body_rewrite, supporting_points and hook_3sec empty. Keep analysis to 2 sentences and issues to the "
    "sections you rewrite. Title, meta description and H1 only if they are clearly broken.\n\n"
)


def _adaptation_brief(adapt_from: Tuple[PageEvidence, PageCopyAudit]) -> str:
    rep_page, rep_copy = adapt_from
    rep_json = rep_copy.suggested.model_dump_json() if rep_copy.suggested else "{}"
    return (
        "ADAPTATION MODE. This page uses the same template as a representative page whose copy was "
        f"already written and reviewed ({rep_page.url}). Adapt that copy to THIS page: keep its structure, "
        "tone and fixes, but replace every page-specific fact (names, products, specifications, prices, "
        "places, numbers) with this page's own facts from <site_facts>, <evidence> and <additional_context>. "
        "Never carry a fact over from the representative page. Representative copy:\n"
        f"{rep_json[:6000]}\n\n"
    )


def _foreign_terms_in_copy(parsed: PageCopyAudit, page: PageEvidence, rep_page: PageEvidence) -> set:
    """Distinctive words of the representative page (title/H1) that appear in the adapted copy but not on this page."""
    if not parsed.suggested:
        return set()
    def _h1(p: PageEvidence) -> str:
        h = getattr(p, "h1", None) or []
        return h if isinstance(h, str) else " ".join(str(x) for x in h)

    rep_terms = _terms(f"{rep_page.title or ''} {_h1(rep_page)}")
    own = _terms(f"{page.title or ''} {_h1(page)} {page.body_text or ''} {page.meta_description or ''}")
    distinctive = {t for t in rep_terms - own if len(t) >= 4}
    if not distinctive:
        return set()
    return distinctive & _terms(parsed.suggested.model_dump_json())


def _is_homepage(page: PageEvidence) -> bool:
    return (page.url or "").rstrip("/").count("/") <= 2 or page.page_type == "homepage"


_ANALYSIS_DONE_BRIEF = (
    "This page has already been analysed; the result is in `page_analysis`. Use it: the copy must fix the problems it "
    "lists. Do not analyse or score the page again. Return only the `suggested` object.\n"
)


class PageIntelligenceAgent(BaseAgent):
    def __init__(self, model_router):
        super().__init__(agent_id="agent_page_intelligence", capability="content_intelligence", model_router=model_router)

    async def run(self, blackboard: CognitiveBlackboard) -> Dict[str, Any]:
        from app.core.config import settings
        pages = blackboard.pages or []
        profile = blackboard.business_profile or BusinessProfile()
        reports: List[PageReport] = []
        semaphore = asyncio.Semaphore(8)  # the AI client limits calls in flight per provider

        # Priority: Homepage (0), Pricing (1), Product/Services (2), About/Contact/FAQ (3), Other (4)
        def _page_priority(p: PageEvidence) -> int:
            u = (p.url or "").lower()
            if u.rstrip("/").count("/") <= 2 or p.page_type == "homepage":
                return 0
            if any(k in u for k in ("pricing", "plans", "tier", "price")):
                return 1
            if any(k in u for k in ("product", "features", "solutions", "services", "shop", "collection")):
                return 2
            if any(k in u for k in ("about", "contact", "faq", "demo", "book", "case-stud")):
                return 3
            return 4

        budget_plan = (blackboard.blackboard_state or {}).get("budget_plan") or {}
        depth_mode = (
            (budget_plan.get("depth_mode") or "")
            or getattr(settings, "AI_DEPTH_MODE", "tiered_frontier")
            or "tiered_frontier"
        ).strip().lower()
        if (getattr(settings, "AI_DEPTH_MODE", "") or "").strip().lower() == "frontier_all":
            depth_mode = "frontier_all"
        frontier_cap = int(budget_plan.get("frontier_copy_page_cap") or (len(pages) if depth_mode == "frontier_all" else 20))

        analysis_tokens = int(budget_plan.get("page_analysis_token_cap") or 0)
        copy_tokens = int(budget_plan.get("page_copy_token_cap") or 0)

        indexed_pages = list(enumerate(pages))
        prioritized = sorted(indexed_pages, key=lambda pair: (_page_priority(pair[1]), pair[0]))
        frontier_indices = {orig_idx for orig_idx, _ in prioritized[:frontier_cap]}
        # Enterprise packs split the Sonnet quota: the highest-priority pages get a full rewrite,
        # the rest of the quota gets a section fix (only the weakest sections, much cheaper).
        full_rewrite_cap = int(budget_plan.get("frontier_full_rewrite_cap") or 0)
        full_rewrite_indices = (
            {orig_idx for orig_idx, _ in prioritized[:full_rewrite_cap]} if full_rewrite_cap > 0 else set(frontier_indices)
        )

        # Optional template-cluster deduplication ONLY on large (>20 page) sites when explicitly enabled
        dedup_templates = bool(getattr(settings, "AI_DEDUPLICATE_TEMPLATES", False)) and len(pages) > 20
        cluster_counts: Dict[tuple, int] = {}
        inherited_cluster_of: Dict[int, tuple] = {}
        if dedup_templates:
            for orig_idx, p in prioritized:
                sec_sig = tuple(getattr(s, "section_role", "c") for s in (getattr(p, "sections", None) or [])[:6])
                sig = (p.page_type or "general", sec_sig)
                cnt = cluster_counts.get(sig, 0)
                if orig_idx not in frontier_indices and cnt >= 3 and len(sec_sig) >= 2:
                    inherited_cluster_of[orig_idx] = sig
                else:
                    cluster_counts[sig] = cnt + 1

        # COPY_TEMPLATE_ADAPT: for groups of 5+ pages sharing a template, write 2 representatives in
        # full, then adapt their copy to each other page (homepage and pricing are always written in full).
        adapt_plan: Dict[int, int] = {}
        # Enterprise page packs include N template slots (L4 copy): Sonnet writes the representatives,
        # the rest of the template's pages are adapted from them.
        template_slots = int(budget_plan.get("template_copy_slots") or 0)
        global_adapt = bool(getattr(settings, "COPY_TEMPLATE_ADAPT", False))
        if (global_adapt or template_slots > 0) and len(pages) >= 10:
            groups: Dict[tuple, List[int]] = {}
            for orig_idx, p in prioritized:
                sec_sig = tuple(getattr(s, "section_role", "c") for s in (getattr(p, "sections", None) or [])[:6])
                if len(sec_sig) >= 2:
                    groups.setdefault((p.page_type or "general", sec_sig), []).append(orig_idx)
            eligible_groups = [m for m in groups.values() if len(m) >= 5]
            if not global_adapt:
                eligible_groups = sorted(eligible_groups, key=len, reverse=True)[:template_slots]
            for members in eligible_groups:
                if template_slots > 0:
                    # Template representatives are written by the copy model (Sonnet); Luna adapts the rest.
                    frontier_indices.update(members[:2])
                reps = members[:2]
                for idx in members[2:]:
                    if _page_priority(pages[idx]) > 1 and idx not in inherited_cluster_of:
                        adapt_plan[idx] = reps[0]

        async def one(orig_idx: int, page: PageEvidence, adapt_from: Optional[Tuple[PageEvidence, PageCopyAudit]] = None) -> PageReport:
            tier = "reasoning_model" if (depth_mode == "frontier_all" or orig_idx in frontier_indices) else "fast_slm"
            copy_mode = "full"
            if (
                tier == "reasoning_model"
                and depth_mode != "frontier_all"
                and full_rewrite_cap > 0
                and orig_idx not in full_rewrite_indices
                and adapt_from is None
            ):
                copy_mode = "sections"
            credits = page_credits(page)
            async with semaphore:
                return await self._analyze_page(
                    page,
                    profile,
                    blackboard,
                    enable_llm_copy=(orig_idx not in inherited_cluster_of),
                    model_tier=tier,
                    adapt_from=adapt_from,
                    copy_mode=copy_mode,
                    analysis_token_cap=analysis_tokens * credits or None,
                    copy_token_cap=copy_tokens * credits or None,
                )

        if pages:
            first = [i for i in range(len(pages)) if i not in adapt_plan]
            by_idx: Dict[int, PageReport] = dict(zip(first, await asyncio.gather(*[one(i, pages[i]) for i in first])))
            if adapt_plan:
                async def adapted(i: int) -> PageReport:
                    rep_report = by_idx.get(adapt_plan[i])
                    rep_copy = rep_report.copywriting if rep_report else None
                    if rep_copy is None or rep_copy.llm_status != "ok" or not rep_copy.suggested:
                        return await one(i, pages[i])
                    return await one(i, pages[i], adapt_from=(pages[adapt_plan[i]], rep_copy))
                later = list(adapt_plan)
                by_idx.update(dict(zip(later, await asyncio.gather(*[adapted(i) for i in later]))))
            reports = [by_idx[i] for i in range(len(pages))]
            if inherited_cluster_of:
                # Attach representative template notes transparently (never pretending an LLM call ran)
                rep_by_sig: Dict[tuple, PageReport] = {}
                for i, p in enumerate(pages):
                    if i in inherited_cluster_of:
                        continue
                    sec_sig = tuple(getattr(s, "section_role", "c") for s in (getattr(p, "sections", None) or [])[:6])
                    sig = (p.page_type or "general", sec_sig)
                    if sig not in rep_by_sig and reports[i].copywriting.llm_status == "ok":
                        rep_by_sig[sig] = reports[i]
                for i, sig in inherited_cluster_of.items():
                    rep = rep_by_sig.get(sig)
                    if rep:
                        reports[i].copywriting.llm_status = "template_cluster_inherited"
                        if reports[i].copywriting.suggested:
                            reports[i].copywriting.suggested.notes = (
                                f"template_cluster_inherited from representative page {rep.url}."
                            )

        blackboard.page_reports = reports

        for report in reports:
            copy_ok = report.copywriting.llm_status == "ok"
            if report.ai_analysis.status == "ok":
                page_issues: List[Any] = list(report.ai_analysis.issues[:6])
            elif copy_ok:
                page_issues = list(report.copywriting.issues[:4])
            else:
                continue
            clean_rep_url = (report.url or "").rstrip("/").lower()
            page_ev_ids = [
                ev.id for ev in blackboard.evidence_store.get_all()
                if getattr(ev, "url", None) and getattr(ev, "url", "").rstrip("/").lower() == clean_rep_url
            ][:3]
            if not page_ev_ids:
                page_ev_ids = [ev.id for ev in blackboard.evidence_store.get_all()[:1]]
            if not page_ev_ids:
                continue
            for copy_issue in page_issues:
                sev = Severity.HIGH if copy_issue.severity == "HIGH" else Severity.MEDIUM
                area_l = (copy_issue.area or "").lower()
                sugg = report.copywriting.suggested if copy_ok else None
                extra_sugg = ""
                page_obj = next((pg for pg in pages if (pg.url or "").rstrip("/").lower() == clean_rep_url), None)

                def _usable(new: Optional[str], current: Any) -> bool:
                    # Never suggest the current copy back, or the current copy plus generic words only.
                    from app.orchestration.seo_intelligence import copy_rejection
                    cur = " / ".join(current) if isinstance(current, (list, tuple)) else str(current or "")
                    return bool(new) and not copy_rejection(str(new), cur, set())

                if sugg:
                    if ("h1" in area_l or "hero" in area_l or "headline" in area_l) and _usable(getattr(sugg, "h1", None), getattr(page_obj, "h1", None)):
                        extra_sugg = f" Suggested H1: {sugg.h1}"
                    elif "title" in area_l and _usable(getattr(sugg, "title", None), getattr(page_obj, "title", None)):
                        extra_sugg = f" Suggested Title: {sugg.title}"
                    elif ("meta" in area_l or "description" in area_l) and _usable(getattr(sugg, "meta_description", None), getattr(page_obj, "meta_description", None)):
                        extra_sugg = f" Suggested Meta Description: {sugg.meta_description}"
                    elif "cta" in area_l and getattr(sugg, "primary_cta", None):
                        extra_sugg = f" Suggested CTA: {sugg.primary_cta}"
                self.register_claim(
                    blackboard=blackboard,
                    statement=f"{report.url} copy — {copy_issue.area}: {copy_issue.issue}",
                    category=Category.CONTENT,
                    severity=sev,
                    confidence=0.9,
                    evidence_refs=page_ev_ids,
                    recommendation=(getattr(copy_issue, "fix", "") or f"Replace {copy_issue.area} copy.") + extra_sugg,
                    impact=8,
                    effort=3,
                )

        scores = [r.overall_score for r in reports if r.overall_score is not None]
        avg_score = round(sum(scores) / len(scores), 1) if scores else 0.0
        blackboard.log_step(
            "Per-page SEO and copy reports completed",
            self.agent_id,
            {"pages": len(reports), "avg_score": avg_score},
        )
        return {"page_reports": len(reports)}

    def _page_to_evidence(self, page: PageEvidence, blackboard: Optional[CognitiveBlackboard] = None) -> List[Evidence]:
        slices: List[Evidence] = []
        n = 0

        def add(kind: str, text: Optional[str], sel: Optional[str] = None) -> None:
            nonlocal n
            value = (text or "").strip()
            if not value:
                return
            n += 1
            slices.append(
                Evidence(
                    id=f"ev_pg_{n:03d}",
                    source_type=kind,
                    analyzer="page_intelligence",
                    hash=f"pg_{n}_{kind}",
                    url=page.url,
                    text=value[:800],
                    selector=sel,
                )
            )

        add("title", page.title)
        add("meta", page.meta_description)
        for h in page.h1[:3]:
            add("h1", h)
        for h in page.h2[:8]:
            add("h2", h)
        for c in (page.ctas or [])[:6]:
            add("cta", c)
        add("body", (page.body_text or "")[:4000])
        if page.schema_types:
            add("schema", ", ".join(page.schema_types))

        if blackboard and getattr(blackboard, "evidence_store", None):
            try:
                for ev in blackboard.evidence_store.get_all()[:40]:
                    if ev.url and page.url and ev.url.rstrip("/") == page.url.rstrip("/"):
                        slices.append(ev)
            except Exception:
                logger.debug("Could not merge blackboard evidence for %s", page.url)
        return slices

    async def _analyze_page(
        self,
        page: PageEvidence,
        profile: BusinessProfile,
        blackboard: Optional[CognitiveBlackboard] = None,
        enable_llm_copy: bool = True,
        model_tier: str = "reasoning_model",
        adapt_from: Optional[Tuple[PageEvidence, PageCopyAudit]] = None,
        copy_mode: str = "full",
        analysis_token_cap: Optional[int] = None,
        copy_token_cap: Optional[int] = None,
    ) -> PageReport:
        seo = audit_page_seo(page)
        ux = audit_page_ux(page)
        copy = fallback_copy_audit(page, profile, seo)
        analysis = PageInDepthAnalysis()
        try:
            analysis = await analyze_page_in_depth(
                self.model_router,
                page,
                business={
                    "business_name": profile.business_name,
                    "audience": profile.target_audience,
                    "value_proposition": profile.value_proposition,
                },
                brief=build_copy_analysis_brief(page, blackboard, _is_homepage(page)),
                sections=_observed_sections(page),
                model_tier=model_tier,
                token_cap=analysis_token_cap,
            )
        except Exception as exc:
            from app.domain.ai.execution_contract import classify_ai_exception

            code, safe_reason = classify_ai_exception(exc)
            logger.warning("Page analysis failed for %s (%s): %s", page.url, code.value, safe_reason)
            analysis.status, analysis.reason = "failed", safe_reason
        if enable_llm_copy:
            try:
                copy = await self._llm_copy(
                    page, profile, copy, blackboard, model_tier=model_tier, adapt_from=adapt_from, copy_mode=copy_mode,
                    token_cap=copy_token_cap, analysis=analysis if analysis.status == "ok" else None,
                )
            except Exception as exc:
                from app.domain.ai.execution_contract import classify_ai_exception

                code, safe_reason = classify_ai_exception(exc)
                logger.warning("LLM page copy failed for %s (%s): %s", page.url, code.value, safe_reason)
                copy = _fail_copy_audit(copy, seo, safe_reason, code.value)
        overall = round(copy.score, 1) if copy.llm_status == "ok" and copy.score is not None else None
        findings = [i.issue for i in copy.issues[:6]] if copy.llm_status == "ok" else []
        if analysis.status == "ok":
            overall = analysis.score if analysis.score is not None else overall
            findings = [i.issue for i in analysis.issues]
        return PageReport(
            url=page.url,
            page_type=page.page_type,
            title=page.title,
            overall_score=overall,
            seo=seo,
            ai_analysis=analysis,
            copywriting=copy,
            ux=ux,
            findings=findings[:8],
        )

    async def _llm_copy(
        self,
        page: PageEvidence,
        profile: BusinessProfile,
        fallback: PageCopyAudit,
        blackboard: Optional[CognitiveBlackboard] = None,
        model_tier: str = "reasoning_model",
        adapt_from: Optional[Tuple[PageEvidence, PageCopyAudit]] = None,
        copy_mode: str = "full",
        token_cap: Optional[int] = None,
        analysis: Optional[PageInDepthAnalysis] = None,
    ) -> PageCopyAudit:
        intent = profile.primary_intent.value if hasattr(profile.primary_intent, "value") else str(profile.primary_intent)
        is_homepage = _is_homepage(page)

        # Step 1 — understand the audit: cross-pillar analysis brief for THIS URL
        # (verified SEO/AEO/GEO/CRO/trust/competitor findings, unanswered AEO questions,
        # weak AI buyer-query answers and the competitive gap summary).
        from app.crawl.copy_analysis_brief import summarize_brief_inputs

        analysis_brief = build_copy_analysis_brief(page, blackboard, is_homepage)
        known_finding_ids = {f["id"] for f in analysis_brief["findings"] if f.get("id")}

        # COPY_TEMPLATE_ADAPT: adapt the representative page's approved copy instead of writing from
        # scratch, unless this page has findings of its own or reads differently from the representative.
        if adapt_from is not None:
            rep_page, _rep_copy = adapt_from
            own_findings = [f for f in analysis_brief.get("findings") or [] if f.get("scope") == "page"]
            if own_findings or _body_similarity(page, rep_page) < 0.30:
                adapt_from = None

        observed = _observed_sections(page)
        context = {
            "url": page.url,
            "page_type": page.page_type,
            "title": page.title,
            "meta_description": page.meta_description,
            "h1": page.h1,
            "h2": page.h2[:12],
            "h3": (page.h3 or [])[:12],
            "observed_sections": observed,
            "ctas": page.ctas,
            "word_count": page.word_count,
            "readability": page.readability_score,
            # Section-fix mode works from the per-section excerpts only (observed_sections).
            "body": (page.body_text or "")[: (0 if copy_mode == "sections" else 3000 if adapt_from is not None else 10000)],
            "business_name": profile.business_name,
            "audience": profile.target_audience,
            "value_proposition": profile.value_proposition,
            "intent": intent,
            "analysis_brief": analysis_brief,
        }
        if analysis is not None:
            context["page_analysis"] = {
                "summary": analysis.summary,
                "issues": [i.model_dump(exclude={"why_it_matters"}, exclude_defaults=True) for i in analysis.issues[:15]],
            }
        evidence_list = self._page_to_evidence(page, blackboard)
        page_prompt = load_prompt("page_intel")
        observed_names = ", ".join(item["name"] for item in observed) or "no headings were stored"
        # With prompt caching on, the site-wide part of the brief is the shared (cached) prompt
        # prefix and everything about this URL moves to the per-call part, so every page reuses
        # the cache. The model receives the same information either way.
        from app.core.config import settings

        split_for_cache = bool(getattr(settings, "LLM_PROMPT_CACHING", False))
        copy_site_facts: Dict[str, Any] = context
        copy_page_context: Optional[str] = None
        cache_note = ""
        if split_for_cache:
            copy_site_facts = {
                "business_name": context.get("business_name"),
                "audience": context.get("audience"),
                "value_proposition": context.get("value_proposition"),
                "site_brief": {
                    "ai_answer_gaps": analysis_brief.get("ai_answer_gaps") or [],
                    "competitor_brief": analysis_brief.get("competitor_brief") or {},
                },
            }
            page_part = {k: v for k, v in context.items() if k not in ("business_name", "audience", "value_proposition", "analysis_brief")}
            page_part["analysis_brief"] = {
                "findings": analysis_brief.get("findings") or [],
                "aeo_unanswered_questions": analysis_brief.get("aeo_unanswered_questions") or [],
            }
            copy_page_context = json.dumps(page_part, ensure_ascii=False, default=str)
            cache_note = (
                "\nWhere things are: this page's data and its `analysis_brief` (findings, aeo_unanswered_questions) "
                "are in <additional_context>; the site-wide `site_brief` (ai_answer_gaps, competitor_brief) and "
                "business facts are in <site_facts>.\n"
            )
        result = await self.model_router.generate_structured(
            capability="content_intelligence",
            agent_role="Page copywriter. Write for this URL's own sections. Evidence only.",
            task_contract=(
                _adaptation_brief(adapt_from) if adapt_from is not None else ""
            ) + (
                _SECTION_FIX_BRIEF if copy_mode == "sections" else ""
            ) + (
                _ANALYSIS_DONE_BRIEF if analysis is not None else ""
            ) + (
                (page_prompt + "\n\n") if page_prompt else ""
            ) + (
                "Write copy for THIS URL only. Use <evidence> and <site_facts>.\n"
                + cache_note +
                f"Observed sections on this page: {observed_names}.\n"
                "STEP 1 — UNDERSTAND THE AUDIT FIRST. Read `analysis_brief` in <site_facts> before writing:\n"
                "  • findings: verified SEO / AEO / GEO / CRO / content / trust / competitor issues for this URL (each has an id).\n"
                "  • aeo_unanswered_questions: questions AI answer engines could not answer from this page.\n"
                "  • ai_answer_gaps: buyer queries where AI answers were weak or ungrounded for this site.\n"
                "  • competitor_brief: where competitors lead and why, and where this brand wins.\n"
                + ("" if analysis is not None else "In `analysis`, state in 2-4 sentences which of these problems the copy must solve on this page.\n") +
                "STEP 2 — WRITE SECTION BY SECTION. Each rewrite must solve specific problems from the brief. "
                "For every sections[] item set `addresses_findings` to the ids of the findings it fixes (only ids from the brief) "
                "and `insight_sources` to the pillars that drove the change (seo, aeo, geo, cro, content, trust, competitor). "
                "Use competitor_brief to sharpen differentiation and lean on areas_target_wins, never by naming or "
                "disparaging competitors and never by claiming capabilities not on the site.\n"
                "Use ONLY facts already observed on the site (never invent pricing, certifications, or features).\n"
                "Every company has a different page structure. Do not reuse a hero, problem, solution, "
                "features, FAQ, or closing-banner outline unless that block is one of the observed sections.\n"
                "For each observed section that needs new wording, add one sections[] item. "
                "section_name must be that section's name from this page. suggested_copy is the replacement "
                "for that section only.\n"
                "Omit a section that does not need a change. Do not invent a section the crawl did not find.\n"
                "Write a title, meta description, H1, or call to action only when this page has that element "
                "and it should change. Leave the field empty otherwise.\n"
                "A question and answer belongs in faq_items only when this page already asks it and the answer "
                "is in the crawled text.\n"
                "Do not apply a character quota. Do not add features, metrics, customers, timelines, or offers "
                "that are not already on the page."
            ),
            task_card=task_card_for("copywriting.section.v3"),
            evidence_list=evidence_list,
            site_facts=copy_site_facts,
            additional_context=copy_page_context,
            allow_fallback=False,
            model_tier=model_tier,
            max_tokens=(SECTION_FIX_MAX_OUTPUT_TOKENS if copy_mode == "sections" else None),
            total_token_cap=token_cap,
            rubric=(
                "Judge only this URL. Name sections the way this page names them.\n"
                "Write replacement copy only for a section that needs it.\n"
                "Leave a field empty rather than filling a template or a character band.\n"
                "Do not invent features, metrics, customers, or calls to action that are not on the page."
            ),
            output_schema_desc=(
                "{\n"
                + ("" if analysis is not None else (
                '  "score": 0-100,\n'
                '  "seo_score": 0-100,\n'
                '  "geo_score": 0-100,\n'
                '  "voice": "string",\n'
                '  "clarity": "string",\n'
                '  "persuasion": "string",\n'
                '  "audience_fit": "string",\n'
                '  "cta_quality": "string",\n'
                '  "specialist_insights": {\n'
                '    "seo": "string",\n'
                '    "geo": "string",\n'
                '    "cro": "string",\n'
                '    "clarity": "string",\n'
                '    "sections": "string"\n'
                '  },\n'
                '  "what_works": ["string"],\n'
                '  "analysis": "2-4 sentence critique",\n'
                '  "issues": [{"area": "title|meta|h1|hero|cta|body|faq|sections", "severity": "HIGH|MEDIUM|LOW", "issue": "string", "why_it_matters": "string"}],\n'
                )) +
                '  "suggested": {\n'
                '    "title": "string",\n'
                '    "meta_description": "string",\n'
                '    "h1": "string",\n'
                '    "hero": "string",\n'
                '    "hook_3sec": "string",\n'
                '    "geo_snippet": "string",\n'
                '    "primary_cta": "string",\n'
                '    "secondary_cta": "string",\n'
                '    "supporting_points": ["string"],\n'
                '    "body_rewrite": "string",\n'
                '    "sections": [\n'
                '      {\n'
                '        "section_id": "string",\n'
                '        "section_name": "string",\n'
                '        "status": "CHANGE_RECOMMENDED|NO_CHANGE_NEEDED|INSUFFICIENT_EVIDENCE",\n'
                '        "current_preview": "string",\n'
                '        "suggested_copy": "string",\n'
                '        "purpose": "string",\n'
                '        "seo_geo_notes": "string",\n'
                '        "keywords": ["string"],\n'
                '        "addresses_findings": ["finding id from analysis_brief"],\n'
                '        "insight_sources": ["seo|aeo|geo|cro|content|trust|competitor"]\n'
                '      }\n'
                '    ],\n'
                '    "faq_items": [\n'
                '      {\n'
                '        "question": "string",\n'
                '        "answer": "string",\n'
                '        "target_engine": "string"\n'
                '      }\n'
                '    ],\n'
                '    "notes": "string"\n'
                '  }\n'
                "}"
            ),
        )
        if not isinstance(result, dict):
            return _fail_copy_audit(fallback, PageSeoAudit(score=fallback.seo_score), "LLM returned no copy", "no_suggested")
        # "failed" (attempted, errored) must stop here too, not be parsed as copy.
        if str(result.get("status") or "").lower() in ("unavailable", "failed") or result.get("unavailable_reason") == "no_llm_key":
            reason = str(result.get("unavailable_reason") or result.get("status") or "LLM returned no copy")
            code = str(result.get("unavailable_reason") or result.get("status") or "no_suggested")
            return _fail_copy_audit(fallback, PageSeoAudit(score=fallback.seo_score), reason, code)
        blob = _suggested_blob(result)
        payload = dict(result)
        if blob and not (isinstance(payload.get("suggested"), dict) and payload.get("suggested")):
            payload["suggested"] = blob
        no_change_needed = analysis is not None and isinstance(payload.get("suggested"), dict)
        if not blob and not no_change_needed and not str(payload.get("analysis") or "").strip() and not payload.get("issues"):
            reason = str(payload.get("unavailable_reason") or payload.get("status") or "LLM returned no copy")
            code = str(payload.get("unavailable_reason") or payload.get("status") or "no_suggested")
            return _fail_copy_audit(fallback, PageSeoAudit(score=fallback.seo_score), reason, code)
        if analysis is not None:
            payload.update(
                analysis.model_dump(include={
                    "score", "seo_score", "geo_score", "voice", "clarity", "persuasion", "audience_fit", "cta_quality",
                    "what_works", "issues",
                }),
                analysis=analysis.summary,
                specialist_insights=analysis.insights,
            )
        parsed = _parse_copy_result(payload, fallback, brand_name=profile.business_name)
        if parsed.suggested:
            parsed.suggested.sections = [
                section for section in parsed.suggested.sections if _keep_page_section(section, page)
            ]
            # Only keep finding ids the copywriter was actually given (no fabricated traceability).
            for section in parsed.suggested.sections:
                section.addresses_findings = [fid for fid in section.addresses_findings if fid in known_finding_ids]
        parsed.analysis_inputs = summarize_brief_inputs(analysis_brief)
        parsed.llm_status = "ok"
        if adapt_from is not None:
            leaked = _foreign_terms_in_copy(parsed, page, adapt_from[0])
            if leaked:
                logger.info("Template-adapted copy for %s carried %s from %s; writing it in full.", page.url, sorted(leaked)[:5], adapt_from[0].url)
                return await self._llm_copy(
                    page, profile, fallback, blackboard, model_tier=model_tier, adapt_from=None, token_cap=token_cap, analysis=analysis
                )
            if parsed.suggested:
                parsed.suggested.notes = (
                    (parsed.suggested.notes or "") + f" template_adapted from representative page {adapt_from[0].url}."
                )
        if parsed.suggested:
            if copy_mode == "sections":
                parsed.suggested.body_rewrite = ""
                parsed.suggested.sections = parsed.suggested.sections[:SECTION_FIX_MAX_SECTIONS]
            parsed.suggested.notes = (
                (parsed.suggested.notes or "")
                + (" Section fix: only the weakest sections were rewritten." if copy_mode == "sections" else "")
                + " LLM rewrite grounded in crawled evidence for this URL."
            ).strip()
        parsed.copy_mode = copy_mode
        return parsed
