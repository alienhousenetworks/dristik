"""Source categorisation: OWNED, COMPETITOR, EDITORIAL, UGC, REFERENCE, OTHER, UNKNOWN.

Workflow (first decisive step wins; every result records method, confidence and reason):

1. normalize the domain;
2. manual correction for this project (persisted, always wins);
3. customer-owned domains (project domains + manual ownership);
4. competitor registry (project competitors + manual competitor domains);
5. curated editorial / UGC / reference lists, then explicit domain patterns;
6. page metadata of the domain (schema.org types, og:type, generator, site name);
7. page content signals;
8. AI classification, only when 1-7 are inconclusive and an AI function is supplied
   (never assigns OWNED/COMPETITOR, confidence capped, always queued for review);
9. otherwise OTHER (the site was read and fits no source class) or UNKNOWN (nothing to go on).
"""
from __future__ import annotations

import re
from typing import Any, Awaitable, Callable, Dict, Iterable, Optional

from app.ai_visibility.sources import host_of
from app.source_intel.domains import CATEGORIES, known_category

AiFn = Callable[[str, Dict[str, Any]], Awaitable[Optional[Dict[str, Any]]]]

CONFIDENCE = {"manual": 1.0, "owned_registry": 1.0, "competitor_registry": 1.0, "known_domain_list": 0.95,
              "domain_pattern": 0.8, "page_metadata": 0.75, "page_content": 0.6, "ai": 0.6, "fallback_other": 0.4,
              "none": 0.0}
REVIEW_BELOW = 0.75

_EDITORIAL_SCHEMA = {"newsmediaorganization", "newsarticle", "reportagenewsarticle", "analysisnewsarticle",
                     "opinionnewsarticle", "reviewnewsarticle", "backgroundnewsarticle", "periodical",
                     "publicationissue"}
_UGC_SCHEMA = {"discussionforumposting", "qapage", "socialmediaposting", "question", "answer", "userreview",
               "comment"}
_REFERENCE_SCHEMA = {"techarticle", "apireference", "dataset", "scholarlyarticle", "definedtermset", "definedterm",
                     "medicalscholarlyarticle", "governmentorganization", "educationalorganization",
                     "collegeoruniversity", "researchproject", "book"}
_VENDOR_SCHEMA = {"product", "softwareapplication", "webapplication", "offer", "aggregateoffer", "service"}
_GEN_UGC = re.compile(r"discourse|phpbb|vbulletin|xenforo|invision|flarum|nodebb|vanilla forums|khoros|lithium", re.I)
_GEN_REF = re.compile(r"mediawiki|docusaurus|gitbook|read the docs|mkdocs|sphinx|readme\.io|mintlify|confluence", re.I)
_NAME_EDITORIAL = re.compile(r"\b(news|times|journal|magazine|gazette|herald|tribune|daily|weekly|chronicle|"
                             r"observer|reporter|insider|review of|post)\b", re.I)
_NAME_UGC = re.compile(r"\b(forum|forums|community|discussions?|q&a|answers|reviews)\b", re.I)
_NAME_REF = re.compile(r"\b(docs|documentation|developer|api reference|wiki|encyclopedia|dictionary|glossary|"
                       r"knowledge base|research|institute|university|statistics)\b", re.I)
_CONTENT_UGC = re.compile(r"\b(upvotes?|downvotes?|reply|replies|posted by|joined|karma|thread|original poster|"
                          r"comments? \(\d+\)|\d+ (?:answers|replies|comments))\b", re.I)
_CONTENT_EDITORIAL = re.compile(r"\b(by [A-Z][a-z]+ [A-Z][a-z]+|staff writer|editor|published|updated|"
                                r"reporter|newsletter|subscribe)\b")
_CONTENT_VENDOR = re.compile(r"\b(pricing|free trial|request a demo|book a demo|get started|sign up|add to cart|"
                             r"buy now|plans?)\b", re.I)


def normalize_domain(value: str) -> str:
    return host_of(value or "")


def _matches(host: str, domains: Iterable[str]) -> Optional[str]:
    for d in domains:
        d = normalize_domain(d)
        if d and (host == d or host.endswith("." + d)):
            return d
    return None


def _result(category: str, method: str, reason: str, *, confidence: Optional[float] = None,
            evidence: Optional[Dict[str, Any]] = None, suggestion: Optional[str] = None) -> Dict[str, Any]:
    conf = CONFIDENCE[method] if confidence is None else confidence
    if category == "UNKNOWN":
        conf = 0.0
    return {"category": category, "method": method, "confidence": round(conf, 2), "reason": reason,
            "evidence": evidence or {}, "suggestion": suggestion,
            "needs_review": category in ("UNKNOWN", "OTHER") and method != "manual" or (
                method != "manual" and conf < REVIEW_BELOW)}


def from_profile(profile: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Steps 6-7: a decision from fetched page metadata/content, or None if inconclusive."""
    if not profile or profile.get("status") != "ok":
        return None
    types = {str(t).lower() for t in profile.get("schema_types") or []}
    og = str(profile.get("og_type") or "").lower()
    gen = str(profile.get("generator") or "")
    name = " ".join(str(profile.get(k) or "") for k in ("site_name", "title"))
    ev = {k: profile.get(k) for k in ("title", "site_name", "og_type", "generator", "schema_types") if profile.get(k)}
    vendor = bool(types & _VENDOR_SCHEMA) or bool(_CONTENT_VENDOR.search(str(profile.get("text_sample") or "")))
    suggestion = "possible_competitor" if vendor else None
    for cat, schema in (("EDITORIAL", _EDITORIAL_SCHEMA), ("UGC", _UGC_SCHEMA), ("REFERENCE", _REFERENCE_SCHEMA)):
        hit = sorted(types & schema)
        if hit:
            return _result(cat, "page_metadata", f"schema.org type {hit[0]} on the site", evidence=ev)
    if _GEN_UGC.search(gen):
        return _result("UGC", "page_metadata", f"site runs community software ({gen})", evidence=ev)
    if _GEN_REF.search(gen):
        return _result("REFERENCE", "page_metadata", f"site runs documentation/wiki software ({gen})", evidence=ev)
    if og == "article" and _NAME_EDITORIAL.search(name):
        return _result("EDITORIAL", "page_metadata", "article pages from a publication-style site name", evidence=ev)
    for cat, rx in (("REFERENCE", _NAME_REF), ("UGC", _NAME_UGC), ("EDITORIAL", _NAME_EDITORIAL)):
        m = rx.search(name)
        if m:
            return _result(cat, "page_content", f"site name/title says '{m.group(0)}'", evidence=ev,
                           suggestion=suggestion)
    text = str(profile.get("text_sample") or "")
    if len(_CONTENT_UGC.findall(text)) >= 3:
        return _result("UGC", "page_content", "page shows discussion signals (replies, votes, posted by)", evidence=ev)
    if len(_CONTENT_EDITORIAL.findall(text)) >= 3 and not vendor:
        return _result("EDITORIAL", "page_content", "page shows bylines and publication signals", evidence=ev)
    return _result("OTHER", "fallback_other", "site was read and matches no source class"
                   + (" (looks like a vendor site; review whether it is a competitor)" if vendor else ""),
                   evidence=ev, suggestion=suggestion)


def classify(domain: str, *, owned: Iterable[str] = (), competitors: Iterable[Dict[str, Any]] = (),
             override: Optional[Dict[str, Any]] = None, profile: Optional[Dict[str, Any]] = None,
             path: str = "") -> Dict[str, Any]:
    """Deterministic steps 1-7 (+9). AI (step 8) is applied by ``classify_with_ai``."""
    host = normalize_domain(domain)
    if not host:
        return _result("UNKNOWN", "none", "no domain")
    if override and override.get("category") in CATEGORIES:
        return _result(override["category"], "manual", override.get("note") or "manual correction",
                       evidence={"by": override.get("created_by"), "at": override.get("updated_at")})
    hit = _matches(host, owned)
    if hit:
        return _result("OWNED", "owned_registry", f"{hit} is one of the customer's domains")
    for c in competitors:
        if _matches(host, [c.get("hostname") or ""]):
            return _result("COMPETITOR", "competitor_registry",
                           f"{c.get('hostname')} is a registered competitor ({c.get('name') or c.get('hostname')})",
                           evidence={"competitor": c.get("hostname")})
    known = known_category(host, path)
    if known:
        cat, method, why = known
        return _result(cat, method, why)
    decided = from_profile(profile or {})
    if decided:
        return decided
    return _result("UNKNOWN", "none", "not in any registry or list, and the site has not been read yet")


async def classify_with_ai(domain: str, base: Dict[str, Any], profile: Optional[Dict[str, Any]],
                           ai_fn: Optional[AiFn]) -> Dict[str, Any]:
    """Step 8: AI only when deterministic steps were inconclusive (UNKNOWN or the OTHER fallback)."""
    if ai_fn is None or base["method"] not in ("none", "fallback_other"):
        return base
    try:
        out = await ai_fn(domain, profile or {})
    except Exception:  # noqa: BLE001 - AI is optional; the deterministic result stands
        return base
    cat = str((out or {}).get("category") or "").upper()
    if cat not in ("EDITORIAL", "UGC", "REFERENCE", "OTHER"):
        return base
    conf = min(float((out or {}).get("confidence") or 0.5), CONFIDENCE["ai"])
    res = _result(cat, "ai", str((out or {}).get("reason") or "AI classification")[:300], confidence=conf,
                  evidence={**base.get("evidence", {}), "ai_model": (out or {}).get("model")},
                  suggestion=base.get("suggestion"))
    res["needs_review"] = True
    return res


def model_router_ai_fn() -> Optional[AiFn]:
    """AI classifier on the platform model router (fast tier). None when no model is configured."""
    try:
        from app.core.inference.model_router import ModelRouter
    except Exception:  # noqa: BLE001
        return None
    router = ModelRouter()

    async def ai(domain: str, profile: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        import json

        facts = {k: profile.get(k) for k in ("title", "site_name", "description", "og_type", "generator",
                                             "schema_types", "text_sample") if profile.get(k)}
        raw = await router.generate_structured(
            capability="source_classification", agent_role="Source Classifier",
            task_contract=("Classify the website by what kind of source it is when AI answers cite it. "
                           "EDITORIAL = news/magazine/publisher journalism; UGC = user-generated (forums, social, "
                           "user reviews, Q&A, personal blogs); REFERENCE = encyclopedias, documentation, standards, "
                           "academic, government, data; OTHER = anything else (company/vendor/shop sites). "
                           "Use only the facts given. If they are insufficient, answer OTHER with low confidence. "
                           'Return JSON {"category": ..., "confidence": 0-1, "reason": "..."}'),
            additional_context=json.dumps({"domain": domain, "site_facts": facts}, ensure_ascii=False)[:6000],
            model_tier="fast_slm", max_tokens=300, allow_fallback=False,
            grounding_text=json.dumps(facts, ensure_ascii=False),
        )
        if not isinstance(raw, dict) or raw.get("status") in ("unavailable", "failed", "budget_exceeded"):
            return None
        body = raw.get("result") if isinstance(raw.get("result"), dict) else raw
        return {"category": body.get("category"), "confidence": body.get("confidence"), "reason": body.get("reason"),
                "model": "fast_slm"}

    return ai
