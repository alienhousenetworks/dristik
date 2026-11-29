"""
Cross-pillar analysis brief for the page copywriter.

The copywriter must understand what the audit found before it writes. This module
collects, per URL, the verified findings from SEO / AEO / GEO / CRO / trust /
competitor analysis plus unanswered AEO questions, weak AI buyer-query answers and
the competitive gap summary, in a compact form that fits one LLM call.

Only copy-addressable evidence is included: purely technical defects (TTFB, status
codes, crawl errors) are excluded because rewriting copy cannot fix them.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

# Finding category -> pillar label shown to the copywriter and the UI.
_CATEGORY_PILLAR: Dict[str, str] = {
    "ON_PAGE_SEO": "seo",
    "SCHEMA": "seo",
    "CONTENT": "content",
    "GEO": "geo",
    "AI_SEARCH": "geo",
    "UX_CONVERSION": "cro",
    "TRUST_AUTHORITY": "trust",
    "EXTERNAL_AUTHORITY": "trust",
    "COMPETITIVE": "competitor",
}

INSIGHT_SOURCES = {"seo", "aeo", "geo", "cro", "content", "trust", "competitor"}

_SEVERITY_RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}

MAX_PAGE_FINDINGS = 20
MAX_SITEWIDE_FINDINGS = 5
MAX_AEO_QUESTIONS = 12
MAX_AI_ANSWER_GAPS = 8


def _norm_url(url: Any) -> str:
    return str(url or "").rstrip("/").lower()


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value) or "")


def _finding_entry(f: Any, scope: str) -> Optional[Dict[str, Any]]:
    pillar = _CATEGORY_PILLAR.get(_enum_value(getattr(f, "category", None)).upper())
    if not pillar:
        return None
    title = getattr(f, "title", None) or getattr(f, "finding_title", "") or ""
    if not title:
        return None
    why = getattr(f, "why_it_matters", "") or getattr(f, "description", "") or ""
    return {
        "id": str(getattr(f, "finding_id", "") or ""),
        "pillar": pillar,
        "severity": _enum_value(getattr(f, "severity", "")).upper() or "MEDIUM",
        "title": str(title)[:160],
        "why": str(why)[:220],
        "recommendation": str(getattr(f, "recommendation", "") or "")[:220],
        "scope": scope,  # "page" (mapped to this URL) or "site" (site-wide)
    }


def _page_findings(findings: List[Any], page_url: str, is_homepage: bool) -> List[Dict[str, Any]]:
    page_items: List[Dict[str, Any]] = []
    site_items: List[Dict[str, Any]] = []
    for f in findings or []:
        if getattr(f, "held_from_executive", False):
            continue
        urls = [_norm_url(u) for u in (getattr(f, "affected_urls", None) or [])]
        if page_url and page_url in urls:
            entry = _finding_entry(f, "page")
            if entry:
                page_items.append(entry)
        elif not urls:
            entry = _finding_entry(f, "site")
            if entry:
                site_items.append(entry)

    def _rank(e: Dict[str, Any]) -> int:
        return _SEVERITY_RANK.get(e["severity"], 5)

    page_items.sort(key=_rank)
    site_items.sort(key=_rank)
    # Homepage owns site-wide messaging; other pages only get the most severe site-wide items.
    site_cap = MAX_PAGE_FINDINGS if is_homepage else MAX_SITEWIDE_FINDINGS
    if not is_homepage:
        site_items = [e for e in site_items if e["severity"] in ("CRITICAL", "HIGH")]
    combined = page_items[:MAX_PAGE_FINDINGS] + site_items[:site_cap]
    return combined[:MAX_PAGE_FINDINGS]


def _aeo_questions(evaluations: List[Any], page_url: str, is_homepage: bool) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    for q in evaluations or []:
        status = str(getattr(q, "answerability_status", "") or "").upper()
        if getattr(q, "is_answerable", False) and status == "ANSWERABLE":
            continue
        tgt = _norm_url(getattr(q, "target_update_page", ""))
        src = _norm_url(getattr(q, "source_url", ""))
        if not (page_url and (tgt == page_url or src == page_url or (is_homepage and not tgt))):
            continue
        text = str(getattr(q, "generated_question", "") or "").strip()
        if text:
            out.append({"question": text[:200], "gap": str(getattr(q, "gap_analysis", "") or "")[:160]})
        if len(out) >= MAX_AEO_QUESTIONS:
            break
    return out


def _ai_answer_gaps(evaluations: List[Any], page_url: str, is_homepage: bool) -> List[Dict[str, Any]]:
    """Buyer queries where AI answer engines could not ground a good answer from the site."""
    out: List[Dict[str, Any]] = []
    for ev in evaluations or []:
        status = str(getattr(ev, "before_evidence_status", "") or "").upper()
        score = getattr(ev, "before_score", None)
        weak = status in ("MISSING", "AMBIGUOUS") or (isinstance(score, (int, float)) and score <= 5)
        if not weak:
            continue
        tgt = _norm_url(getattr(ev, "target_url", ""))
        if tgt and tgt != page_url:
            continue
        if not tgt and not is_homepage:
            continue
        query = getattr(ev, "buyer_query", None) or getattr(ev, "query", None)
        if not query:
            continue
        out.append(
            {
                "buyer_query": str(query)[:200],
                "evidence_status": status or "UNKNOWN",
                "score_1_10": score,
                "gap": str(getattr(ev, "gap_analysis", "") or "")[:200],
            }
        )
        if len(out) >= MAX_AI_ANSWER_GAPS:
            break
    return out


def compact_competitive_brief(report: Any) -> Dict[str, Any]:
    """Reduce a DristikCompetitiveReport to what a copywriter can act on."""
    if report is None:
        return {}
    competitors = [
        {"name": getattr(c, "company_name", "") or getattr(c, "canonical_domain", ""), "domain": getattr(c, "canonical_domain", "")}
        for c in (getattr(report, "competitors", None) or [])[:6]
    ]
    gaps_behind: List[Dict[str, Any]] = []
    for g in getattr(report, "gap_matrix", None) or []:
        deltas = {d: v for d, v in (getattr(g, "deltas", None) or {}).items() if isinstance(v, (int, float))}
        if not deltas:
            continue
        worst_domain, worst_delta = min(deltas.items(), key=lambda kv: kv[1])
        if worst_delta >= 0:
            continue
        gaps_behind.append(
            {
                "dimension": getattr(g, "dimension_name", "") or getattr(g, "dimension_key", ""),
                "target_score": getattr(g, "target_score", None),
                "leading_competitor": worst_domain,
                "competitor_score": (getattr(g, "competitor_scores", None) or {}).get(worst_domain),
                "verdict": str(getattr(g, "verdict", "") or "")[:200],
            }
        )
    why_they_win: List[Dict[str, Any]] = []
    target_wins: List[str] = []
    for c in (getattr(report, "causal_explanations", None) or [])[:4]:
        reasons = [str(r)[:200] for r in (getattr(c, "reasons_they_outperform", None) or [])[:3]]
        if reasons:
            why_they_win.append({"competitor": getattr(c, "competitor_name", "") or getattr(c, "competitor_domain", ""), "reasons": reasons})
        target_wins.extend(str(a)[:160] for a in (getattr(c, "areas_target_wins", None) or [])[:2])
    brief = {
        "competitors": competitors,
        "gaps_behind": gaps_behind[:8],
        "why_competitors_outperform": why_they_win,
        "areas_target_wins": list(dict.fromkeys(target_wins))[:6],
    }
    return brief if (competitors or gaps_behind or why_they_win) else {}


def build_copy_analysis_brief(page: Any, blackboard: Any, is_homepage: bool) -> Dict[str, Any]:
    page_url = _norm_url(getattr(page, "url", ""))
    if blackboard is None:
        return {"findings": [], "aeo_unanswered_questions": [], "ai_answer_gaps": [], "competitor_brief": {}}
    state = getattr(blackboard, "blackboard_state", None) or {}
    return {
        "findings": _page_findings(getattr(blackboard, "findings", None) or [], page_url, is_homepage),
        "aeo_unanswered_questions": _aeo_questions(
            getattr(blackboard, "dynamic_sandbox_evaluations", None) or [], page_url, is_homepage
        ),
        "ai_answer_gaps": _ai_answer_gaps(getattr(blackboard, "commercial_evaluations", None) or [], page_url, is_homepage),
        "competitor_brief": state.get("copy_competitive_brief") or {},
    }


def summarize_brief_inputs(brief: Dict[str, Any]) -> Dict[str, Any]:
    """Counts of what the copywriter actually received; shown to users for transparency."""
    by_pillar: Dict[str, int] = {}
    for f in brief.get("findings") or []:
        by_pillar[f["pillar"]] = by_pillar.get(f["pillar"], 0) + 1
    comp = brief.get("competitor_brief") or {}
    return {
        "findings_total": len(brief.get("findings") or []),
        "findings_by_pillar": by_pillar,
        "findings": [
            {k: f.get(k) for k in ("id", "pillar", "severity", "title", "scope")} for f in brief.get("findings") or []
        ],
        "aeo_unanswered_questions": len(brief.get("aeo_unanswered_questions") or []),
        "ai_answer_gaps": len(brief.get("ai_answer_gaps") or []),
        "competitors_considered": [c.get("name") for c in comp.get("competitors") or []],
        "competitive_gaps": len(comp.get("gaps_behind") or []),
    }
