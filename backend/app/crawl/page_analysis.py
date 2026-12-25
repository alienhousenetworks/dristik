"""In-depth AI analysis of one page: its own AI call and token limit, separate from copywriting and reports.

The whole stored page text is sent, not an excerpt. Only when a page is larger than its limit is the
text shortened, and then the result says how many words were read.
"""
from __future__ import annotations

import json
import logging
import math
import re
from typing import Any, Dict, List, Optional

from app.core.inference.model_router import estimate_tokens
from app.domain.commercial.enterprise_packs import PAGE_CAP_POLICY
from app.domain.models import PageAnalysisIssue, PageEvidence, PageInDepthAnalysis

logger = logging.getLogger(__name__)

ANSWER_TOKENS = 6000
INSTRUCTION_TOKENS = 3000  # policy, task and output format around the page
TOKENS_PER_CREDIT = 16_000  # page text one credit covers: 8,000 English words, or fewer words in denser scripts
SMALL_CONTEXT_PROVIDERS = ("groq", "local", "ollama", "lmstudio", "llamacpp")
SMALL_CONTEXT_CHARS = 10_000

TASK = (
    "Analyse this one page in depth. The page's full text is in <additional_context> under `page_text`; read all of it.\n"
    "Cover every lens: seo (intent match, title, headings, coverage, internal links), aeo (does it answer the questions "
    "people ask, directly and early), geo (is it specific, sourced and quotable for AI engines), cro (offer, proof, "
    "objections, calls to action), content (accuracy, depth, repetition, clarity) and trust (claims without proof, "
    "missing contact, policy or author details).\n"
    "Work through the page section by section, from start to end, then judge the page as a whole. `known_findings` are "
    "already verified: do not repeat them, build on them.\n"
    "Report every real problem, most serious first. For each one give the exact words from the page in `quote` (empty "
    "only when the problem is that something is missing), why it matters to this page's visitor, and a specific fix.\n"
    "Do not write replacement copy; that is a separate step. Do not invent facts, numbers or competitors."
)
SCHEMA = (
    '{"score": 0-100, "seo_score": 0-100, "geo_score": 0-100, "cro_score": 0-100,\n'
    '"summary": "4-6 sentences: what the page is for, how well it does it, what holds it back",\n'
    '"voice": "string", "clarity": "string", "persuasion": "string", "audience_fit": "string", "cta_quality": "string",\n'
    '"insights": {"seo": "string", "aeo": "string", "geo": "string", "cro": "string", "content": "string", "trust": "string"},\n'
    '"what_works": ["string"],\n'
    '"issues": [{"pillar": "seo|aeo|geo|cro|content|trust", "area": "title|meta|h1|hero|cta|body|faq|sections", '
    '"section": "section name on this page", "severity": "HIGH|MEDIUM|LOW", "issue": "string", "quote": "exact page text", '
    '"why_it_matters": "string", "fix": "string"}]}'
)


def _page_text(page: PageEvidence) -> str:
    text = (page.body_text or "").strip()
    return text or "\n".join(f"{s.heading_text}\n{s.body_text}".strip() for s in page.sections or []).strip()


def page_credits(page: PageEvidence) -> int:
    """How many shares of the per-page limit this page gets, from its length in words and in tokens."""
    text = _page_text(page)
    by_size = math.ceil(estimate_tokens(text) / TOKENS_PER_CREDIT)
    credits = max(1, int(page.page_credits or 1), PAGE_CAP_POLICY.credits_for_words(len(text.split())), by_size)
    return min(PAGE_CAP_POLICY.max_credits_per_url, credits)


def _fit(text: str, room: int) -> str:
    """The longest start of `text` that is at most `room` tokens, cut at a word."""
    if room <= 1:
        return ""
    while (size := estimate_tokens(text)) > room:
        text = text[: int(len(text) * room / size * 0.98)].rsplit(" ", 1)[0]
    return text


def _norm(text: Any) -> str:
    return re.sub(r"[\W_]+", " ", str(text or "").lower()).strip()


def _score(value: Any) -> Optional[float]:
    try:
        return max(0.0, min(100.0, round(float(value), 1)))
    except (TypeError, ValueError):
        return None


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _issues(raw: Any, page_words: str) -> List[PageAnalysisIssue]:
    out: List[PageAnalysisIssue] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or not _text(item.get("issue")):
            continue
        quote = _text(item.get("quote"))
        if quote and not all(_norm(part) in page_words for part in re.split(r"\.{3}|…", quote)):
            continue  # it quotes words the page does not contain
        severity = _text(item.get("severity")).upper()
        out.append(PageAnalysisIssue(
            pillar=_text(item.get("pillar")).lower() or "content", area=_text(item.get("area")) or "body",
            section=_text(item.get("section")), severity=severity if severity in ("HIGH", "MEDIUM", "LOW") else "MEDIUM",
            issue=_text(item["issue"]), quote=quote, why_it_matters=_text(item.get("why_it_matters")), fix=_text(item.get("fix")),
        ))
    return sorted(out, key=lambda i: ("HIGH", "MEDIUM", "LOW").index(i.severity))


async def analyze_page_in_depth(
    router: Any,
    page: PageEvidence,
    *,
    business: Dict[str, Any],
    brief: Dict[str, Any],
    sections: List[Dict[str, Any]],
    model_tier: str,
    token_cap: Optional[int],
) -> PageInDepthAnalysis:
    body = _page_text(page)
    if not body:
        return PageInDepthAnalysis(status="failed", reason="No readable text was stored for this page")
    facts = {
        "url": page.url, "page_type": page.page_type, "title": page.title, "meta_description": page.meta_description,
        "h1": page.h1, "h2": (page.h2 or [])[:40], "h3": (page.h3 or [])[:40], "ctas": (page.ctas or [])[:20],
        "schema_types": page.schema_types, "sections": [s.get("name") for s in sections],
        "known_findings": brief.get("findings") or [], "unanswered_questions": brief.get("aeo_unanswered_questions") or [],
    }
    facts_json = json.dumps(facts, ensure_ascii=False, default=str)
    provider = str(getattr(getattr(router, "client", None), "provider", "") or "").lower()
    sent = body[:SMALL_CONTEXT_CHARS] if provider in SMALL_CONTEXT_PROVIDERS else body
    if token_cap:
        overhead = INSTRUCTION_TOKENS + ANSWER_TOKENS + estimate_tokens(facts_json, json.dumps(business, default=str, ensure_ascii=False))
        sent = _fit(sent, token_cap - overhead)
    over_cap = int((page.capped_fields or {}).get("words_over_cap") or 0)
    result = PageInDepthAnalysis(words_read=len(sent.split()), words_total=len(body.split()) + over_cap, token_limit=token_cap)

    used = 0
    for _ in range(2):  # one more try when the provider timed out or answered badly
        usage: Dict[str, int] = {}
        raw = await router.generate_structured(
            capability="page_analysis",
            agent_role="Senior SEO, AI-search and conversion analyst. One page, evidence only.",
            task_contract=TASK,
            task_card="Audit only the page you are given. Quote it exactly. Invent nothing.",
            evidence_list=[],
            site_facts=business,
            additional_context=f"{facts_json}\n\npage_text:\n{sent}",
            grounding_text=f"{facts_json} {sent}",
            output_schema_desc=SCHEMA,
            allow_fallback=False,
            model_tier=model_tier,
            max_tokens=ANSWER_TOKENS,
            total_token_cap=(token_cap - used) if token_cap else None,
            usage=usage,
        )
        used += int(usage.get("tokens") or 0)
        raw = raw if isinstance(raw, dict) else {}
        reason = str(raw.get("unavailable_reason") or "")
        if raw.get("status") != "failed" or "rate" in reason.lower():
            break
    result.tokens_used = used

    summary = _text(raw.get("summary")) or _text(raw.get("analysis"))
    if reason or not summary:
        from app.domain.ai.execution_contract import sanitize_failure_reason

        result.status = "not_included" if "tier_has_no_ai_budget" in reason else "not_available" if reason == "no_llm_key" else "failed"
        result.reason = sanitize_failure_reason(reason or "The AI returned no analysis")
        return result
    insights = raw.get("insights") or raw.get("specialist_insights")
    result.status = "ok"
    result.summary = summary
    result.score, result.seo_score = _score(raw.get("score")), _score(raw.get("seo_score"))
    result.geo_score, result.cro_score = _score(raw.get("geo_score")), _score(raw.get("cro_score"))
    for key in ("voice", "clarity", "persuasion", "audience_fit", "cta_quality"):
        setattr(result, key, _text(raw.get(key)))
    result.insights = {str(k): _text(v) for k, v in insights.items() if _text(v)} if isinstance(insights, dict) else {}
    result.what_works = [_text(w) for w in raw.get("what_works") or [] if _text(w)] if isinstance(raw.get("what_works"), list) else []
    result.issues = _issues(raw.get("issues"), _norm(f"{facts_json} {body}"))
    return result
