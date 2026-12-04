"""Shared AI analysis engine for final findings (all four pillars: SEO, GEO, AEO, CRO).

Every pillar runs the same eight stages; each pillar brings its own specialist lens
(what evidence matters, typical root causes, how impact is framed, what can be verified).

  1. Business context   one call per audit: business model, offerings, audience, page purposes
  2. Evidence reading   what each evidence item proves (and does not prove)
  3. Diagnosis          problem, cause, symptoms vs root cause, dependencies
  4. Context            the issue against this business, page purpose and pillar
  5. Impact             observed / measured / potential, kept apart
  6. Solution           exact change: copy, code, config, UX or structured data
  7. Critique           a separate reviewer challenges the detection, diagnosis and fix
  8. Verification       an independent retest, and what cannot be verified without data

Stages 2-6 and 8 are one call per small batch of same-pillar findings; stage 7 is a second
call that receives the draft labelled as a draft, never as evidence.

Rules enforced in code, not only in prompts:
- Evidence IDs the model cites must exist in the audit; unknown IDs are removed and recorded.
- "Measured" impact needs connected measurement evidence (Search Console, GA4, CrUX, live AI
  tests); otherwise it is moved out and the gap is listed under limitations.
- Finding IDs, severity, evidence, rubric confidence and provenance are never changed.
- Priority (1-10) is computed from severity, affected pages, business relevance, confidence
  and dependencies, with the reasoning written to ``priority_rationale``.

A finding the model never answers is marked ``ai_unavailable``, not left with template text.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

ANALYSIS_VERSION = "finding_analysis.v2"
GENERIC_REC = "implement recommended architectural fix based on evidence."

DIAGNOSE_BATCH_SIZE = 3
REVIEW_BATCH_SIZE = 3
DIAGNOSE_MAX_TOKENS = 7000
REVIEW_MAX_TOKENS = 5000
CONTEXT_MAX_TOKENS = 2500
CALL_TIMEOUT_SEC = 150
MAX_CONCURRENT_BATCHES = 4
EVIDENCE_PER_FINDING = 8
EVIDENCE_SNIPPET_CHARS = 400
PAGES_PER_FINDING = 3
CONTEXT_PAGES = 8

FIX_STATUSES = ("verified", "revised", "needs_manual_check", "ai_unavailable", "unchecked")
LEVELS = ("high", "medium", "low")

# "(evidence IDs null)", "(ev: none)", "(evidence ids: n/a)": the model echoing a missing ID.
NULL_EVIDENCE_RE = re.compile(
    r"\s*\(\s*(?:evidence(?:\s+ids?)?|ev(?:_?ids?)?)\s*[:=]?\s*(?:null|none|n/?a|unavailable|missing)\s*\)",
    re.IGNORECASE,
)
# Evidence-ID shaped tokens: EV_038, ev_091, ext_005, EVD-12.
EVIDENCE_ID_RE = re.compile(r"\b(?:ev|evd|ext)[_-][A-Za-z0-9_]+\b", re.IGNORECASE)
# Evidence that counts as measured business data rather than an on-page observation.
_MEASURED_SOURCE_MARKERS = (
    "search console", "gsc", "ga4", "google analytics", "analytics", "crux", "pagespeed",
    "field data", "rum", "live ai", "citation test", "serp", "rank tracker", "dataforseo",
)

_SECURITY_HEADERS = (
    "strict-transport-security",
    "content-security-policy",
    "content-security-policy-report-only",
    "x-frame-options",
    "x-content-type-options",
    "referrer-policy",
    "permissions-policy",
)
_STACK_HEADERS = ("server", "x-powered-by", "via", "x-cache", "cf-ray", "x-vercel-id", "x-served-by", "x-nf-request-id", "x-amz-cf-id")
_URL_RE = re.compile(r"https?://[^\s'\"<>()\]]+", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Pillar specialist logic
# ---------------------------------------------------------------------------

PILLAR_GUIDES: Dict[str, Dict[str, str]] = {
    "seo": {
        "role": "Principal Technical & On-Page SEO Auditor",
        "lens": "How search engines crawl, render, index and rank these pages, whether each page satisfies the "
                "search intent of the people it is meant for, and how searchers choose a result.",
        "evidence": "HTTP status and headers, robots/canonical/hreflang, title/meta/H1/H2, internal links and depth, "
                    "rendered vs raw HTML, structured data validity, page speed lab metrics.",
        "root_causes": "A shared template or CMS field, a server/CDN rule, a sitewide plugin, a rendering dependency, "
                       "or a content process gap. One template defect usually explains many URLs.",
        "impact": "Crawl/index coverage, relevance for the queries this business needs, SERP click-through. "
                  "Rankings, impressions and CTR are only measured with Search Console; otherwise they are potential.",
        "verification": "Re-crawl the affected URLs and check the exact element/header/status; validate structured data; "
                        "Search Console URL inspection for indexing.",
        "rules": "- Judge titles, H1s and meta descriptions against the page's own intent (page_seo_context): a careers "
                 "page serves job seekers, a service page serves buyers. Never apply one formula to every page and "
                 "never recommend '<current text> Services | Brand'. 'Keep' is a valid outcome.\n"
                 "- For title/H1/meta/hero findings fill copy_recommendation: observed (exact current text), diagnosis "
                 "(what it communicates vs. what the intended searcher needs), recommended (new copy that differs from "
                 "the current text), further_content_required (what the page must contain for the copy to be true), "
                 "verification (re-crawl the rendered element and check the content now addresses the intent).\n"
                 "- Content depth is coverage of what the searcher needs, never word count. Do not prescribe a length.\n"
                 "- Recommend a schema type only when the page visibly contains what it describes; absence alone is not "
                 "a reason, and Product/Article do not fit service pages without products or articles.\n"
                 "- No keyword stuffing: do not tell the client to add keywords; tell them what to state.\n"
                 "- Without Search Console data, never claim ranking, traffic, impression or CTR gains.",
    },
    "geo": {
        "role": "Principal Generative Engine Optimisation (GEO) Analyst",
        "lens": "Whether AI systems can identify this business as an entity, trust it, and cite it when answering.",
        "evidence": "Organization/Service/Product schema and sameAs links, entity naming consistency across pages, "
                    "factual claims and their verifiability, third-party mentions, crawler access (robots, llms.txt).",
        "root_causes": "Missing or thin entity markup, inconsistent naming, claims without sources/metrics/dates, "
                       "blocked AI crawlers, weak third-party corroboration.",
        "impact": "Likelihood of being cited or named by AI answers for this business's category questions. "
                  "Actual citations are only measured by live AI answer tests; otherwise impact is potential.",
        "verification": "Re-crawl and validate the markup/claims; run the same category prompts through live AI engines "
                        "and record whether the brand is cited.",
        "rules": "- Keep crawler access, passage quality and live visibility separate; never merge them into one readiness verdict.\n"
                 "- Without recorded live engine answers, never say the site is invisible, not cited, or will be cited. "
                 "One non-mention is one observation, not proof the business is never cited. An API error is not a result.\n"
                 "- Do not claim /llms.txt improves citations; treat it as optional.\n"
                 "- Structured data describes an entity; it is not authority or trust. Do not say schema makes the site authoritative.\n"
                 "- A passage is citable only if it stands alone, is specific, names the business or service, and carries no "
                 "unsupported claim; a factual sentence alone is not enough.\n"
                 "- A missing robots.txt does not block AI crawlers.\n"
                 "- Never invent clients, certifications, figures or reviews; say what proof the business must supply.",
    },
    "aeo": {
        "role": "Principal Answer Engine Optimisation (AEO) Analyst",
        "lens": "Whether the pages answer the questions this audience asks, in passages an answer engine can lift.",
        "evidence": "Question coverage, passage structure (question heading + direct answer), FAQ/HowTo markup, "
                    "answer completeness, specificity and verifiability of statements.",
        "root_causes": "Pages written as marketing copy instead of answers, missing question intents, buried answers, "
                       "no extractable passages, vague claims.",
        "impact": "Eligibility for featured snippets, AI overviews and voice answers for the audience's questions. "
                  "Measured only with SERP/AI answer tracking; otherwise potential.",
        "verification": "Re-crawl and check that each target question has a heading and a direct, complete answer; "
                        "re-run the answer-engine tests for those questions.",
        "rules": "- A page that only mentions the keywords does not answer the question; partial answers are not answered.\n"
                 "- Judge answers by directness, completeness, specificity, evidence and buyer usefulness.\n"
                 "- Use one question set and one denominator; do not mix counts from different question sets.\n"
                 "- Without a live engine query, never claim the answer appears (or will appear) in AI answers.\n"
                 "- Never invent facts, prices, capabilities, timelines or case studies in recommended answers; list "
                 "what the business must supply instead.\n"
                 "- Ignore legal/privacy pages as answer sources for buyer questions.",
    },
    "cro": {
        "role": "Principal Conversion Rate Optimisation (CRO) & UX Analyst",
        "lens": "Whether a visitor with this page's intent understands the offer, trusts it, and can act.",
        "evidence": "Above-the-fold copy and H1, CTAs and their placement, forms and fields, trust signals, "
                    "accessibility (names, contrast, focus, keyboard), screenshots and browser test results.",
        "root_causes": "Unclear value proposition, CTA hierarchy or copy, form friction, missing trust proof, "
                       "accessibility defects in shared components.",
        "impact": "Friction for the right visitor in the enquiry journey. Conversion rate and revenue are only measured "
                  "with analytics or experiments; otherwise impact is potential and stated without numbers.",
        "verification": "Re-run the browser/accessibility test on the exact element; check the copy/CTA/form change on "
                        "the page; measure conversions with GA4 or an A/B test.",
        "rules": "- Name the stage of the enquiry journey this issue affects (landing, service evaluation, trust, CTA, "
                 "form, confirmation) and the visitor it affects.\n"
                 "- No predicted conversion-rate change, lift percentage or revenue figure. Without analytics, never say an "
                 "element is losing revenue or leads.\n"
                 "- Accessibility defects are usability and compliance issues; never present them as proof of lost conversions.\n"
                 "- A button, link or form existing is not evidence the path works; say whether it was actually tested.\n"
                 "- Do not call a form tested unless the browser filled and submitted it.\n"
                 "- CTA changes must fit the offer and the visitor's stage; never recommend generic CTA text on its own.\n"
                 "- Verification must use a test (browser re-run, rendered DOM, analytics, A/B test), not an AI opinion.",
    },
}


def pillar_of(finding: Any) -> str:
    try:
        from app.report_finding_registry import resolve_owning_chapter
        chapter = resolve_owning_chapter(finding)
    except Exception:  # noqa: BLE001
        chapter = "seo"
    return chapter if chapter in PILLAR_GUIDES else "seo"


# ---------------------------------------------------------------------------
# Page facts
# ---------------------------------------------------------------------------

def norm_url(url: Any) -> str:
    text = str(url or "").strip()
    if not text:
        return ""
    pr = urlparse(text if "://" in text else f"https://{text}")
    host = (pr.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = (pr.path or "/").rstrip("/") or "/"
    return f"{host}{path}"


def _host(url: Any) -> str:
    return norm_url(url).split("/", 1)[0]


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _lower_headers(page: Any) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for key in ("response_headers", "security_headers"):
        for k, v in (_get(page, key) or {}).items():
            if v is None or v is False:
                continue
            out[str(k).lower()] = str(v)
    return out


def build_page_index(pages: Optional[Sequence[Any]]) -> Dict[str, Any]:
    index: Dict[str, Any] = {}
    for p in pages or []:
        for key in (_get(p, "url"), _get(p, "final_url")):
            n = norm_url(key)
            if n and n not in index:
                index[n] = p
    return index


def page_facts(page: Any) -> Dict[str, Any]:
    """What the crawl actually saw on one page, trimmed to what an analysis needs."""
    headers = _lower_headers(page)
    present = {h: headers[h][:160] for h in _SECURITY_HEADERS if h in headers}
    stack = {h: headers[h][:80] for h in _STACK_HEADERS if h in headers}
    origins = _get(page, "resource_origins") or {}
    forms = []
    for f in (_get(page, "forms") or [])[:3]:
        if isinstance(f, dict):
            forms.append({
                k: f.get(k)
                for k in ("action", "method", "fields_count", "field_count", "has_labels", "labels_missing")
                if f.get(k) is not None
            })
    facts: Dict[str, Any] = {
        "url": _get(page, "url"),
        "status_code": _get(page, "status_code"),
        "page_type": _get(page, "page_type"),
        "title": (_get(page, "title") or "")[:160] or None,
        "meta_description": (_get(page, "meta_description") or "")[:220] or None,
        "h1": list(_get(page, "h1") or [])[:3],
        "h2": list(_get(page, "h2") or [])[:6],
        "ctas": list(_get(page, "ctas") or _get(page, "call_to_actions") or [])[:6],
        "word_count": _get(page, "word_count") or None,
        "canonical_url": _get(page, "canonical_url"),
        "robots_meta": _get(page, "robots_meta") or _get(page, "x_robots_tag"),
        "html_lang": _get(page, "html_lang"),
        "schema_types": list(_get(page, "schema_types") or [])[:12],
        "security_headers_present": present,
        "security_headers_missing": [h for h in _SECURITY_HEADERS if h != "content-security-policy-report-only" and h not in headers],
        "server_stack": stack,
        "third_party_script_origins": list(origins.get("script") or [])[:15],
        "third_party_style_origins": list(origins.get("style") or origins.get("stylesheet") or [])[:8],
        "inline_resource_kinds": list(_get(page, "inline_resource_kinds") or [])[:6],
        "images_without_alt": _get(page, "images_without_alt"),
        "total_images": _get(page, "total_images"),
        "forms": forms,
        "render_mode": _get(page, "render_mode"),
    }
    return {k: v for k, v in facts.items() if v not in (None, "", [], {})}


def _pages_for(finding: Any, page_index: Dict[str, Any], website_url: str) -> List[Any]:
    urls = list(_get(finding, "affected_urls") or [])
    for ev in (_get(finding, "evidence") or []):
        u = _get(ev, "url")
        if u:
            urls.append(u)
    if not urls:
        urls = [website_url]
    out: List[Any] = []
    seen: set = set()
    for u in urls:
        n = norm_url(u)
        if n in seen:
            continue
        seen.add(n)
        p = page_index.get(n)
        if p is not None:
            out.append(p)
        if len(out) >= PAGES_PER_FINDING:
            break
    return out


# ---------------------------------------------------------------------------
# Preflight: deterministic checks of a drafted fix against crawled pages
# ---------------------------------------------------------------------------

def _mentions(text: str, *needles: str) -> bool:
    low = text.lower()
    return any(n in low for n in needles)


def preflight_fix(
    finding: Any,
    pages: Sequence[Any],
    crawled_hosts: set,
    crawled_urls: set,
) -> Dict[str, Any]:
    """Check a drafted fix against what the crawl saw. Returns checks, risks and blocking problems."""
    rec = " ".join(
        [str(_get(finding, k) or "") for k in ("recommendation", "fix_prompt", "relevant_code_or_configuration_example")]
        + [str(s) for s in (_get(finding, "implementation_steps") or [])]
    )
    topic = " ".join([str(_get(finding, "title") or ""), rec])
    checks: List[str] = []
    risks: List[str] = []
    problems: List[str] = []
    headers_by_page = [(_get(p, "url"), _lower_headers(p)) for p in pages]

    # 1. URLs named in the fix must be pages that were crawled on this site (needs crawl data).
    for raw in (_URL_RE.findall(rec) if crawled_urls else []):
        u = raw.rstrip(".,;:")
        if _host(u) in crawled_hosts and norm_url(u) not in crawled_urls:
            problems.append(f"Fix names {u}, which was not crawled; confirm the URL exists before changing it.")

    if not pages:
        checks.append("No crawled page data for the affected URLs; the fix could not be checked against the page.")
        return {"checks": checks, "risks": risks, "problems": problems}

    # 2. Header fixes: is the header already sent? What does adding it put at risk?
    if _mentions(topic, "strict-transport-security", "hsts"):
        have = [u for u, h in headers_by_page if "strict-transport-security" in h]
        if have and len(have) == len(headers_by_page):
            problems.append("Every checked page already sends Strict-Transport-Security; re-check the finding before changing it.")
        else:
            checks.append(f"HSTS missing on {len(headers_by_page) - len(have)} of {len(headers_by_page)} checked page(s).")
        risks.append(
            "HSTS is cached by browsers: start with a short max-age, and add includeSubDomains or preload only "
            "after every subdomain serves valid HTTPS."
        )

    if _mentions(topic, "content-security-policy", "csp"):
        have = [u for u, h in headers_by_page if "content-security-policy" in h]
        if have and len(have) == len(headers_by_page):
            problems.append("Every checked page already sends Content-Security-Policy; review its directives instead of adding one.")
        origins = sorted({o for p in pages for o in ((_get(p, "resource_origins") or {}).get("script") or [])})
        if origins:
            risks.append(
                "A CSP must allow the third-party script origins these pages load, or they break: "
                + ", ".join(origins[:10]) + (" …" if len(origins) > 10 else "")
            )
        if any("script" in str(k).lower() for p in pages for k in (_get(p, "inline_resource_kinds") or [])):
            risks.append("Pages use inline scripts: the CSP needs nonces or hashes (or 'unsafe-inline') for them.")
        risks.append("Roll out as Content-Security-Policy-Report-Only first and watch reports before enforcing.")

    if _mentions(topic, "x-frame-options", "clickjacking", "frame-ancestors"):
        have = [u for u, h in headers_by_page if "x-frame-options" in h or "frame-ancestors" in h.get("content-security-policy", "")]
        if have and len(have) == len(headers_by_page):
            problems.append("Every checked page already restricts framing (X-Frame-Options or frame-ancestors).")

    # 3. Schema: is the type the fix asks for already on the page?
    asked = set(re.findall(r"schema\.org/([A-Za-z]+)", rec)) | set(
        re.findall(r"\b(Organization|LocalBusiness|ProfessionalService|Service|Product|Offer|FAQPage|BreadcrumbList|Article|WebSite|Review|AggregateRating)\b", rec)
    )
    if asked:
        for p in pages:
            types = {str(t).split("/")[-1] for t in (_get(p, "schema_types") or [])}
            already = sorted(asked & types)
            if already:
                checks.append(f"{_get(p, 'url')} already has schema type(s) {', '.join(already)}; extend them rather than adding duplicates.")

    # 4. Meta description: does the page have one, and is it shared with others?
    if _mentions(topic, "meta description"):
        metas = [(_get(p, "url"), (_get(p, "meta_description") or "").strip()) for p in pages]
        missing = [u for u, m in metas if not m]
        values = [m for _, m in metas if m]
        if missing:
            checks.append(f"{len(missing)} checked page(s) have no meta description.")
        if len(values) > 1 and len(set(values)) == 1:
            checks.append("Checked pages share the same meta description; each needs its own.")

    # 5. H1: count on each page.
    if _mentions(topic, " h1", "h1 ", "heading"):
        for p in pages:
            n = len(_get(p, "h1") or [])
            if n != 1:
                checks.append(f"{_get(p, 'url')} has {n} H1 heading(s).")

    # 6. noindex: the fix must not tell the site to remove a noindex that is not there.
    if _mentions(rec, "remove noindex", "remove the noindex"):
        robots = [str(_get(p, "robots_meta") or "") + " " + str(_get(p, "x_robots_tag") or "") for p in pages]
        if not any("noindex" in r.lower() for r in robots):
            problems.append("The fix removes a noindex, but none of the checked pages has one.")

    return {"checks": checks, "risks": risks, "problems": problems}


# ---------------------------------------------------------------------------
# Text and evidence helpers
# ---------------------------------------------------------------------------

def clean_text(value: Any) -> str:
    text = str(value or "").strip()
    if not text or text.lower() in ("null", "none", "n/a", "unknown"):
        return ""
    text = NULL_EVIDENCE_RE.sub("", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def cap_words(text: str, limit: int = 60) -> str:
    return " ".join(text.split()[:limit])


def _str_list(value: Any, limit: int = 6) -> List[str]:
    if isinstance(value, str):
        value = [value]
    out: List[str] = []
    for v in value or []:
        t = clean_text(v if not isinstance(v, dict) else json.dumps(v, ensure_ascii=False))
        if t and t not in out:
            out.append(t[:400])
    return out[:limit]


def _level(value: Any, default: str = "medium") -> str:
    v = str(value or "").strip().lower()
    return v if v in LEVELS else default


def finding_evidence_ids(f: Any) -> set:
    ids = set()
    for key in ("evidence_refs", "evidence_ids", "evidence_references"):
        for v in (_get(f, key) or []):
            if v:
                ids.add(str(v).strip().lower())
    for ev in (_get(f, "evidence") or []):
        eid = _get(ev, "evidence_id")
        if eid:
            ids.add(str(eid).strip().lower())
    return ids


def strip_unknown_evidence_ids(text: str, valid: set, removed: List[str]) -> str:
    """Remove evidence-ID tokens that do not exist in the audit (the model inventing proof)."""
    if not text:
        return text

    def _sub(m: "re.Match[str]") -> str:
        token = m.group(0)
        if token.lower() in valid:
            return token
        removed.append(token)
        return ""

    out = EVIDENCE_ID_RE.sub(_sub, text)
    out = re.sub(r"\(\s*(?:[,;]\s*)*\)", "", out)          # "( , )" left behind
    out = re.sub(r"\(\s*[,;]\s*", "(", out)
    out = re.sub(r"\s*[,;]\s*\)", ")", out)
    return re.sub(r"\s{2,}", " ", out).strip()


def has_measured_evidence(f: Any) -> bool:
    """True when the finding carries connected measurement data, not only on-page observation."""
    for ev in (_get(f, "evidence") or []):
        blob = " ".join(
            str(_get(ev, k) or "") for k in ("source", "test_method", "evidence_subtype", "type", "description")
        ).lower()
        if any(m in blob for m in _MEASURED_SOURCE_MARKERS):
            return True
    return False


def needs_ai_analysis(f: Any) -> bool:
    if getattr(f, "held_from_executive", False):
        return False
    fid = str(getattr(f, "finding_id", "") or "")
    why = str(getattr(f, "why_it_matters", "") or "").strip()
    rec = str(getattr(f, "recommendation", "") or "").strip()
    desc = str(getattr(f, "description", "") or "").strip()
    title = str(getattr(f, "title", "") or "").strip()
    if fid.startswith("ROOT_RC_") or not getattr(f, "agent_id", None):
        return True
    if not why or why.startswith("This canonical defect consolidates") or why == title or why == desc:
        return True
    if not rec or rec.lower() == GENERIC_REC:
        return True
    if desc and desc == title:
        return True
    if not getattr(f, "root_cause", None) or not getattr(f, "implementation_steps", None):
        return True
    return False


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

CONTEXT_SCHEMA = (
    '{"business_model":"string","offerings":["string"],"audience":"string","market":"string",'
    '"value_proposition":"string","primary_conversion":"string","business_objectives":["string"],'
    '"page_purposes":[{"url":"string (an input URL)","purpose":"string","visitor_intent":"string"}],'
    '"unknowns":["string (what the pages do not tell us)"],'
    '"basis":"string (which input facts this is based on)"}'
)

DIAGNOSE_SCHEMA = (
    '{"analyses":[{"finding_id":"string (MUST match an input finding_id)",'
    '"evidence_interpretation":[{"evidence_id":"string (an input evidence_id) or url","proves":"string (what it shows)",'
    '"does_not_prove":"string (what it cannot show)"}],'
    '"problem":"string (exactly what is wrong, one sentence)",'
    '"observation":"string (what was actually observed: element, value, URL)",'
    '"diagnosis":"string (why the problem exists, 2-3 sentences)",'
    '"root_cause":"string (the underlying cause, not the symptom)",'
    '"root_cause_type":"technical | content | semantic | experience",'
    '"symptoms":["string (symptoms that follow from the root cause)"],'
    '"depends_on":["string (input finding_ids that must be fixed first, if any)"],'
    '"business_context":"string (why this matters to THIS business, its page purpose and visitor intent)",'
    '"business_relevance":"high | medium | low",'
    '"impact":{"observed":"string (impact visible in the evidence itself)",'
    '"measured":"string (ONLY from connected measurement evidence in the input; else empty)",'
    '"potential":"string (what may happen if unresolved, labelled as potential)"},'
    '"recommendation":"string (what should change)",'
    '"implementation":{"steps":["string (ordered, exact)"],"code_or_copy":"string (exact code, config, markup or copy)"},'
    '"expected_outcome":"string (what should improve and why; no guaranteed traffic/ranking numbers)",'
    '"verification":{"retest":"string (independent re-test for this exact issue)","steps":["string"],'
    '"cannot_verify_without":"string (connector or manual review needed, if any)"},'
    '"limitations":"string (what is unknown)",'
    '"confidence":{"level":"high | medium | low","explanation":"string (which evidence makes it so)"},'
    '"ai_understanding":"string (2-3 plain-English sentences for the client)",'
    '"ai_analysis":"string (3-5 sentences: impact, root cause, confidence, what is not known)",'
    '"copy_recommendation":{"element":"h1|title|meta_description|hero|none","observed":"string (exact current text)",'
    '"diagnosis":"string","recommended":"string (new copy, must differ from observed)",'
    '"further_content_required":["string"],"verification":"string"},'
    '"fix_prompt":"string (<=60 words, paste-ready Claude Code/Cursor prompt naming the exact URL/template and change)"}]}'
)

REVIEW_SCHEMA = (
    '{"reviews":[{"finding_id":"string (MUST match an input finding_id)",'
    '"detection_verdict":"confirmed | doubtful | likely_false_positive",'
    '"detection_reasoning":"string (does the evidence really show the problem?)",'
    '"unsupported_assumptions":["string"],"alternative_explanations":["string"],"missing_context":["string"],'
    '"fix_status":"verified | revised | needs_manual_check",'
    '"checks":["string (what you checked against page_facts/evidence and what you found)"],'
    '"risks":["string (what the fix could break or must account for)"],'
    '"revised":{"recommendation":"string","steps":["string"],"code_or_copy":"string","fix_prompt":"string (<=60 words)",'
    '"retest":"string"},'
    '"confidence_after_review":"high | medium | low",'
    '"notes":"string (one sentence: why the fix is right, or what a human must confirm)"}]}'
)

_EVIDENCE_RULES = (
    "EVIDENCE RULES (hard):\n"
    "- Only the input evidence, page_facts and business brief are facts. Your own reasoning is NOT evidence: never cite "
    "an earlier explanation or draft as proof of a conclusion.\n"
    "- Cite evidence only by the evidence_id values given in the input (or the URL). Never write 'null' IDs, never "
    "invent IDs, URLs, metrics, percentages, rankings, traffic or revenue numbers.\n"
    "- 'measured' impact is allowed only when the input contains connected measurement evidence (Search Console, GA4, "
    "CrUX, live AI tests). Otherwise leave it empty and describe potential impact, labelled as potential.\n"
    "- When something cannot be known from this data, say so under limitations.\n"
)


def _brief_text(brief: Dict[str, Any]) -> str:
    keep = {k: brief.get(k) for k in (
        "business_model", "offerings", "audience", "market", "value_proposition", "primary_conversion",
        "business_objectives", "unknowns",
    ) if brief.get(k)}
    return json.dumps(keep, ensure_ascii=False)


def _diagnose_contract(website_url: str, pillar: str, brief: Dict[str, Any], payload: List[Dict[str, Any]]) -> str:
    g = PILLAR_GUIDES[pillar]
    return (
        f"WEBSITE: {website_url}\n"
        f"PILLAR: {pillar.upper()} — {g['lens']}\n"
        f"BUSINESS BRIEF (from the site itself): {_brief_text(brief)}\n"
        f"FINDINGS TO ANALYZE:\n{json.dumps(payload, ensure_ascii=False, indent=1)}\n\n"
        f"{pillar.upper()} SPECIALIST LENS:\n"
        f"- Evidence that matters: {g['evidence']}\n"
        f"- Typical root causes: {g['root_causes']}\n"
        f"- Impact framing: {g['impact']}\n"
        f"- How fixes are verified: {g['verification']}\n"
        + (f"{pillar.upper()} AUDITOR RULES:\n{g['rules']}\n" if g.get("rules") else "")
        + "\nWORK THROUGH THESE STAGES FOR EACH FINDING:\n"
        "1. Evidence interpretation: for each evidence item, state what it proves and what it does not prove.\n"
        "2. Diagnosis: what is wrong and why. Separate the root cause from its symptoms; if another input finding "
        "must be fixed first, list it in depends_on. If page_facts contradict the detection, say so.\n"
        "3. Context: judge the issue against this business, the page's purpose (page_purpose) and visitor intent. "
        "When page_seo_context is given, it is the audited search intent and content-gap analysis for that URL: "
        "use it, and say when the finding is really a symptom of an intent or content gap.\n"
        "4. Impact: observed (in the evidence), measured (connected data only), potential (labelled).\n"
        "5. Solution: the exact change — code, config, markup or copy — for the page or template that causes it. "
        "Account for page_facts (e.g. a CSP must allow the listed third_party_script_origins).\n"
        "6. Verification: an independent re-test for this exact issue, and what cannot be verified without a "
        "connector or manual review.\n"
        "7. Confidence: high/medium/low with the evidence that makes it so.\n\n"
        + _EVIDENCE_RULES
        + "Be concise: each text field 1-4 sentences. Output one JSON object only."
    )


def _review_contract(website_url: str, pillar: str, brief: Dict[str, Any], items: List[Dict[str, Any]]) -> str:
    g = PILLAR_GUIDES[pillar]
    return (
        f"WEBSITE: {website_url}\n"
        f"PILLAR: {pillar.upper()} — {g['lens']}\n"
        f"BUSINESS BRIEF: {_brief_text(brief)}\n"
        "You are an independent reviewer. Each item has the original detection, its evidence and page_facts, an "
        "automated preflight, and a DRAFT analysis written by another analyst. The draft is a claim to test, not "
        "evidence.\n"
        f"ITEMS:\n{json.dumps(items, ensure_ascii=False, indent=1)}\n\n"
        "CHALLENGE EACH ITEM:\n"
        "- Detection: does the evidence actually show the problem, or could the detector be wrong (sampling, rendering, "
        "a header set by the CDN, an intentional design choice)? Give alternative explanations.\n"
        "- Diagnosis: is the root cause supported by the evidence, or assumed? List unsupported assumptions and "
        "missing context.\n"
        "- Fix: right page/template/element? Already in place per page_facts? Would it break something visible in "
        "page_facts? Specific enough to implement? Every preflight 'problem' must be resolved in a revision or the "
        "fix_status must be needs_manual_check.\n"
        f"- Verification: is the retest independent and exact? ({g['verification']})\n"
        "fix_status: verified = correct and specific as written; revised = you corrected it (fill 'revised'); "
        "needs_manual_check = cannot be confirmed from this data (say what a human must check in notes).\n\n"
        + _EVIDENCE_RULES
        + "Output one JSON object only."
    )


# ---------------------------------------------------------------------------
# Payloads
# ---------------------------------------------------------------------------

def _finding_payload(f: Any, pages: Sequence[Any], website_url: str, page_purposes: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    ev_items = []
    for ev in (getattr(f, "evidence", None) or [])[:EVIDENCE_PER_FINDING]:
        item = {
            "evidence_id": getattr(ev, "evidence_id", None),
            "url": getattr(ev, "url", None),
            "selector": getattr(ev, "selector", None) or getattr(ev, "element", None),
            "value": str(getattr(ev, "value", "") or "")[:200] or None,
            "snippet": str(getattr(ev, "snippet", None) or "")[:EVIDENCE_SNIPPET_CHARS] or None,
            "source": getattr(ev, "source", None) or getattr(ev, "test_method", None),
            "expected": getattr(ev, "expected_condition", None),
            "status": getattr(ev, "response_status", None),
        }
        ev_items.append({k: v for k, v in item.items() if v})
    sub_obs = []
    for o in (getattr(f, "detailed_observations", None) or [])[:6]:
        item = {"title": getattr(o, "title", ""), "url": getattr(o, "url", None), "selector": getattr(o, "selector", None)}
        sub_obs.append({k: v for k, v in item.items() if v})
    cat = getattr(f, "category", None)
    sev = getattr(f, "severity", None)
    purposes = [page_purposes[n] for n in (norm_url(u) for u in (f.affected_urls or [website_url])[:4]) if n in page_purposes]
    out = {
        "finding_id": f.finding_id,
        "category": cat.value if hasattr(cat, "value") else str(cat),
        "severity": sev.value if hasattr(sev, "value") else str(sev),
        "title": (f.title or "")[:200],
        "current_description": (f.description or "")[:400],
        "affected_urls": (f.affected_urls or [website_url])[:6],
        "affected_url_count": len(f.affected_urls or []) or 1,
        "evidence": ev_items,
        "sub_observations": sub_obs,
        "page_purpose": purposes,
        "page_facts": [page_facts(p) for p in pages],
        "has_connected_measurement_data": has_measured_evidence(f),
    }
    return {k: v for k, v in out.items() if v not in (None, "", [], {})}


# ---------------------------------------------------------------------------
# Model calls
# ---------------------------------------------------------------------------

async def _call(model_router: Any, *, capability: str, role: str, contract: str, schema: str,
                site_facts: Dict[str, Any], max_tokens: int, grounding: str,
                model_tier: str = "fast_slm") -> Dict[str, Any]:
    kwargs = dict(
        capability=capability,
        agent_role=role,
        task_contract=contract,
        evidence_list=[],
        output_schema_desc=schema,
        site_facts=site_facts,
        max_claims=0,
        allow_fallback=False,
        model_tier=model_tier,
        max_tokens=max_tokens,
        timeout_sec=CALL_TIMEOUT_SEC,
        grounding_text=grounding,
    )
    try:
        raw = await model_router.generate_structured(**kwargs)
    except TypeError:
        # Older routers (and test doubles) without timeout_sec/grounding_text.
        kwargs.pop("timeout_sec", None)
        kwargs.pop("grounding_text", None)
        raw = await model_router.generate_structured(**kwargs)
    return raw if isinstance(raw, dict) else {}


def _rows(raw: Dict[str, Any], key: str, wanted: set) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for item in raw.get(key) or []:
        if isinstance(item, dict):
            fid = str(item.get("finding_id") or "").strip()
            if fid in wanted and fid not in out:
                out[fid] = item
    return out


async def _run_split(batch: List[Any], call_one: Any, key: str) -> Dict[str, Dict[str, Any]]:
    """Run a batch; findings missing from the answer are retried in halves, down to single findings."""
    if not batch:
        return {}
    wanted = {f.finding_id for f in batch}
    try:
        raw = await call_one(batch)
    except Exception as exc:  # noqa: BLE001 - one failed batch must not stop the others
        logger.warning("[FindingAI] %s batch of %d failed: %s", key, len(batch), exc)
        raw = {}
    if str(raw.get("status") or "").lower() in ("unavailable", "budget_exceeded"):
        return {}
    got = _rows(raw, key, wanted)
    missing = [f for f in batch if f.finding_id not in got]
    if missing and len(batch) > 1:
        if len(missing) == len(batch):
            mid = len(batch) // 2
            parts = [batch[:mid], batch[mid:]]
        else:
            parts = [missing]
        for part in parts:
            got.update(await _run_split(part, call_one, key))
    return got


# ---------------------------------------------------------------------------
# Stage 1: business context
# ---------------------------------------------------------------------------

def _profile_dict(business_profile: Any, website_url: str) -> Dict[str, Any]:
    keys = (
        "business_name", "industry", "niche", "business_model", "value_proposition", "positioning",
        "target_audience", "geography", "primary_cta", "secondary_cta", "products", "services",
        "personas", "pain_points", "competitors",
    )
    out: Dict[str, Any] = {}
    for k in keys:
        v = _get(business_profile, k)
        if isinstance(v, (list, tuple)):
            v = [str(x)[:120] for x in v][:8]
        elif v is not None:
            v = str(v)[:300]
        if v:
            out[k] = v
    out.setdefault("business_name", website_url)
    return out


def _context_pages(pages: Sequence[Any], website_url: str) -> List[Dict[str, Any]]:
    home = norm_url(website_url)
    ordered = sorted(pages or [], key=lambda p: (norm_url(_get(p, "url")) != home, len(str(_get(p, "url") or ""))))
    out = []
    for p in ordered[:CONTEXT_PAGES]:
        facts = {k: v for k, v in page_facts(p).items() if k in ("url", "page_type", "title", "meta_description", "h1", "h2", "ctas", "schema_types")}
        if norm_url(_get(p, "url")) == home:
            nav = [str(_get(n, "text") or _get(n, "label") or "")[:40] for n in (_get(p, "nav_items") or [])[:12]]
            nav = [n for n in nav if n]
            if nav:
                facts["nav"] = nav
        out.append(facts)
    return out


async def build_business_brief(model_router: Any, business_profile: Any, pages: Sequence[Any],
                               website_url: str, site_facts: Dict[str, Any]) -> Dict[str, Any]:
    profile = _profile_dict(business_profile, website_url)
    ctx_pages = _context_pages(pages, website_url)
    fallback = {
        "business_model": profile.get("business_model") or "",
        "offerings": list(profile.get("services") or []) + list(profile.get("products") or []),
        "audience": profile.get("target_audience") or "",
        "market": profile.get("geography") or "",
        "value_proposition": profile.get("value_proposition") or "",
        "primary_conversion": profile.get("primary_cta") or "",
        "business_objectives": [],
        "page_purposes": [],
        "unknowns": [],
        "source": "business_profile",
        "name": profile.get("business_name"),
        "industry": profile.get("industry") or "Unknown",
    }
    if not ctx_pages:
        return fallback
    contract = (
        f"WEBSITE: {website_url}\n"
        f"BUSINESS PROFILE (extracted earlier, may be incomplete): {json.dumps(profile, ensure_ascii=False)}\n"
        f"KEY PAGES (as crawled): {json.dumps(ctx_pages, ensure_ascii=False, indent=1)}\n\n"
        "Describe this business from these facts only: business model, offerings, audience, market, value "
        "proposition, the primary conversion the site wants, likely business objectives, and the purpose and "
        "visitor intent of each key page. Mark anything inferred as inferred, and list what the pages do not tell "
        "us under unknowns. Do not invent clients, figures or locations. Output one JSON object only."
    )
    try:
        raw = await _call(
            model_router, capability="business_context", role="Business & Market Context Analyst",
            contract=contract, schema=CONTEXT_SCHEMA, site_facts=site_facts, max_tokens=CONTEXT_MAX_TOKENS,
            grounding=json.dumps({"profile": profile, "pages": ctx_pages}, ensure_ascii=False),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("[FindingAI] business context failed: %s", exc)
        raw = {}
    if not raw.get("business_model") and not raw.get("value_proposition") and not raw.get("offerings"):
        return fallback
    brief = {
        "business_model": clean_text(raw.get("business_model")) or fallback["business_model"],
        "offerings": _str_list(raw.get("offerings"), 10) or fallback["offerings"],
        "audience": clean_text(raw.get("audience")) or fallback["audience"],
        "market": clean_text(raw.get("market")) or fallback["market"],
        "value_proposition": clean_text(raw.get("value_proposition")) or fallback["value_proposition"],
        "primary_conversion": clean_text(raw.get("primary_conversion")) or fallback["primary_conversion"],
        "business_objectives": _str_list(raw.get("business_objectives")),
        "page_purposes": [
            {"url": str(p.get("url")), "purpose": clean_text(p.get("purpose")), "visitor_intent": clean_text(p.get("visitor_intent"))}
            for p in (raw.get("page_purposes") or []) if isinstance(p, dict) and p.get("url")
        ][:CONTEXT_PAGES],
        "unknowns": _str_list(raw.get("unknowns")),
        "source": "ai_from_crawled_pages",
        "name": profile.get("business_name"),
        "industry": profile.get("industry") or "Unknown",
    }
    return brief


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

async def enrich_findings(
    *,
    findings: List[Any],
    model_router: Any,
    business_profile: Any,
    site_facts: Dict[str, Any],
    website_url: str,
    pages: Optional[Sequence[Any]] = None,
    batch_size: int = DIAGNOSE_BATCH_SIZE,
    seo_intelligence: Optional[Dict[str, Any]] = None,
    brief: Optional[Dict[str, Any]] = None,
) -> int:
    if not findings or not model_router or not hasattr(model_router, "generate_structured"):
        return 0
    candidates = [f for f in findings if needs_ai_analysis(f)]
    if not candidates:
        return 0

    page_index = build_page_index(pages)
    crawled_urls = set(page_index.keys())
    crawled_hosts = {u.split("/", 1)[0] for u in crawled_urls} or {_host(website_url)}
    sem = asyncio.Semaphore(MAX_CONCURRENT_BATCHES)

    # ---- Stage 1: business context (once per audit) --------------------------
    if not brief:
        brief = await build_business_brief(model_router, business_profile, list(pages or []), website_url, site_facts)
    page_purposes = {norm_url(p["url"]): p for p in brief.get("page_purposes") or []}

    valid_ids = set()
    for f in findings:
        valid_ids |= finding_evidence_ids(f)
    candidate_ids = {f.finding_id for f in candidates} | {f.finding_id for f in findings}
    pages_by_id = {f.finding_id: _pages_for(f, page_index, website_url) for f in candidates}
    payload_by_id = {f.finding_id: _finding_payload(f, pages_by_id[f.finding_id], website_url, page_purposes) for f in candidates}
    pillar_by_id = {f.finding_id: pillar_of(f) for f in candidates}
    if seo_intelligence:
        from app.orchestration.seo_intelligence import page_context_for
        for f in candidates:
            if pillar_by_id[f.finding_id] == "seo":
                ctx = page_context_for(seo_intelligence, list(f.affected_urls or [website_url]))
                if ctx:
                    payload_by_id[f.finding_id]["page_seo_context"] = ctx
    gsc_connected = bool((seo_intelligence or {}).get("search_console_connected"))

    # ---- Stages 2-6 + 8: pillar specialists, small batches --------------------
    def diagnose_for(pillar: str):
        async def diagnose(batch: List[Any]) -> Dict[str, Any]:
            payload = [payload_by_id[f.finding_id] for f in batch]
            async with sem:
                return await _call(
                    model_router,
                    capability="finding_analysis",
                    role=PILLAR_GUIDES[pillar]["role"],
                    contract=_diagnose_contract(website_url, pillar, brief, payload),
                    schema=DIAGNOSE_SCHEMA,
                    site_facts=site_facts,
                    max_tokens=DIAGNOSE_MAX_TOKENS,
                    grounding=json.dumps({"brief": brief, "findings": payload}, ensure_ascii=False),
                )
        return diagnose

    size = max(1, int(batch_size or DIAGNOSE_BATCH_SIZE))
    jobs = []
    for pillar in PILLAR_GUIDES:
        group = [f for f in candidates if pillar_by_id[f.finding_id] == pillar]
        for i in range(0, len(group), size):
            jobs.append(_run_split(group[i:i + size], diagnose_for(pillar), "analyses"))
    analyses: Dict[str, Dict[str, Any]] = {}
    for r in await asyncio.gather(*jobs):
        analyses.update(r)

    by_id = {f.finding_id: f for f in candidates}
    enriched: List[Any] = []
    for fid, item in analyses.items():
        target = by_id[fid]
        if _apply_analysis(target, item, brief, valid_ids, candidate_ids, pillar_by_id[fid], gsc_connected=gsc_connected,
                           pages=pages_by_id.get(fid) or []):
            enriched.append(target)

    for f in candidates:
        if f.finding_id not in analyses:
            f.fix_verification = {
                "status": "ai_unavailable",
                "notes": "AI analysis did not return a result for this finding; the text shown is rule-based.",
                "checks": [], "risks": [], "problems": [],
            }

    # ---- Stage 7: independent critique of detection, diagnosis and fix --------
    preflight = {f.finding_id: preflight_fix(f, pages_by_id[f.finding_id], crawled_hosts, crawled_urls) for f in enriched}

    def review_for(pillar: str):
        async def review(batch: List[Any]) -> Dict[str, Any]:
            items = [_review_item(f, payload_by_id[f.finding_id], preflight[f.finding_id]) for f in batch]
            async with sem:
                return await _call(
                    model_router,
                    capability="fix_verification",
                    role=f"Independent {pillar.upper()} Reviewer",
                    contract=_review_contract(website_url, pillar, brief, items),
                    schema=REVIEW_SCHEMA,
                    site_facts=site_facts,
                    max_tokens=REVIEW_MAX_TOKENS,
                    # Numbers may be grounded in the evidence and page facts only, never in the draft.
                    grounding=json.dumps([{k: v for k, v in it.items() if k != "draft"} for it in items], ensure_ascii=False),
                )
        return review

    rjobs = []
    for pillar in PILLAR_GUIDES:
        group = [f for f in enriched if pillar_by_id[f.finding_id] == pillar]
        for i in range(0, len(group), REVIEW_BATCH_SIZE):
            rjobs.append(_run_split(group[i:i + REVIEW_BATCH_SIZE], review_for(pillar), "reviews"))
    reviews: Dict[str, Dict[str, Any]] = {}
    for r in await asyncio.gather(*rjobs):
        reviews.update(r)

    counts: Dict[str, int] = {}
    for f in enriched:
        status = _apply_review(f, reviews.get(f.finding_id), preflight[f.finding_id], valid_ids)
        counts[status] = counts.get(status, 0) + 1

    # ---- Prioritisation (code) ------------------------------------------------
    apply_priorities(enriched, findings, crawled_count=len(crawled_urls))

    logger.info(
        "[FindingAI] Enriched %d/%d findings via AI (total=%d, brief=%s); fix checks: %s; no AI result: %d",
        len(enriched), len(candidates), len(findings), brief.get("source"),
        ", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "none",
        len(candidates) - len(analyses),
    )
    return len(enriched)


def _review_item(f: Any, payload: Dict[str, Any], pre: Dict[str, Any]) -> Dict[str, Any]:
    sa = getattr(f, "structured_analysis", None) or {}
    return {
        "finding_id": f.finding_id,
        "detection": {"title": payload.get("title"), "severity": payload.get("severity"),
                      "affected_url_count": payload.get("affected_url_count")},
        "evidence": payload.get("evidence", []),
        "page_facts": payload.get("page_facts", []),
        "page_purpose": payload.get("page_purpose", []),
        "preflight": pre,
        "draft": {
            "problem": sa.get("problem"),
            "diagnosis": sa.get("diagnosis"),
            "root_cause": sa.get("root_cause"),
            "impact": sa.get("impact"),
            "recommendation": sa.get("recommendation"),
            "implementation": sa.get("implementation"),
            "verification": sa.get("verification"),
            "confidence": sa.get("confidence"),
            "copy_recommendation": sa.get("copy_recommendation"),
        },
        "page_seo_context": payload.get("page_seo_context", []),
    }


# ---------------------------------------------------------------------------
# Applying results to the Finding (existing fields + structured_analysis)
# ---------------------------------------------------------------------------

def _seo_scrub(text: str, gsc_connected: bool, removed_claims: List[str]) -> str:
    from app.orchestration.seo_intelligence import scrub_sentences
    return scrub_sentences(text, allow_ranking=gsc_connected, removed=removed_claims) if text else text


_COPY_ELEMENTS = {"h1": "h1", "title": "title", "meta_description": "meta_description", "meta": "meta_description",
                  "hero": "h1", "headline": "h1"}


def _copy_recommendation(item: Dict[str, Any], target: Any, pages: Sequence[Any], brief: Dict[str, Any],
                         scrub: Any) -> Optional[Dict[str, Any]]:
    """Observed -> diagnosis -> recommended copy -> further content -> verification, checked in code."""
    raw = item.get("copy_recommendation")
    if not isinstance(raw, dict):
        return None
    el = _COPY_ELEMENTS.get(str(raw.get("element") or "").strip().lower())
    if not el:
        return None
    from app.orchestration.seo_intelligence import _brand_tokens, copy_rejection
    page = pages[0] if pages else None
    observed = clean_text(raw.get("observed"))
    if page is not None:
        if el == "h1":
            actual = " / ".join(str(x) for x in (_get(page, "h1") or [])[:2])
        elif el == "title":
            actual = str(_get(page, "title") or "")
        else:
            actual = str(_get(page, "meta_description") or "")
        if actual:
            observed = actual  # the crawl, not the model, says what the page shows
    rec = clean_text(raw.get("recommended"))
    rejection = copy_rejection(rec, observed, _brand_tokens(brief, str(_get(page, "url") or ""))) if observed else ("" if rec else "empty")
    out = {
        "element": el,
        "url": _get(page, "url") if page is not None else ((getattr(target, "affected_urls", None) or [None])[0]),
        "observed": observed,
        "diagnosis": scrub(clean_text(raw.get("diagnosis"))),
        "recommended": "" if rejection else rec[:300],
        "rejected": {"copy": rec[:300], "reason": rejection} if rejection and rec else None,
        "further_content_required": [scrub(x) for x in _str_list(raw.get("further_content_required"), 8) if scrub(x)],
        "verification": scrub(clean_text(raw.get("verification"))),
        "note": "Illustrative recommendation, not a claim that the suggested copy is automatically the best-performing version.",
    }
    if not (out["diagnosis"] or out["recommended"] or out["further_content_required"]):
        return None
    return out


def _apply_analysis(target: Any, item: Dict[str, Any], brief: Dict[str, Any], valid_ids: set,
                    finding_ids: set, pillar: str, *, gsc_connected: bool = False,
                    pages: Sequence[Any] = ()) -> bool:
    removed: List[str] = []
    removed_claims: List[str] = []

    def scrub(text: str) -> str:
        if pillar == "seo":
            return _seo_scrub(text, gsc_connected, removed_claims)
        if pillar in ("geo", "aeo") and text:
            from app.orchestration.geo_aeo_intelligence import scrub_unmeasured
            return scrub_unmeasured(text, live_measured=False, removed=removed_claims)
        if pillar == "cro" and text:
            from app.orchestration.cro_intelligence import scrub_cro
            return scrub_cro(text, analytics_measured=has_measured_evidence(target), removed=removed_claims)
        return text

    def txt(*keys: str) -> str:
        for k in keys:
            v = clean_text(item.get(k))
            if v:
                return scrub(strip_unknown_evidence_ids(v, valid_ids, removed))
        return ""

    impact_raw = item.get("impact") if isinstance(item.get("impact"), dict) else {}
    impl_raw = item.get("implementation") if isinstance(item.get("implementation"), dict) else {}
    ver_raw = item.get("verification") if isinstance(item.get("verification"), dict) else {}
    conf_raw = item.get("confidence") if isinstance(item.get("confidence"), dict) else {}

    # Old one-level keys are still accepted (detailed_diagnosis, why_it_matters, validation_criteria).
    problem = txt("problem")
    observation = txt("observation")
    diagnosis = txt("diagnosis", "detailed_diagnosis")
    root_cause = txt("root_cause")
    business_context = txt("business_context", "why_it_matters")
    recommendation = txt("recommendation")
    expected = txt("expected_outcome")
    limitations = txt("limitations")
    ai_und = txt("ai_understanding") or diagnosis
    ai_ana = txt("ai_analysis") or business_context
    fix_p = txt("fix_prompt") or recommendation

    impact = {
        k: scrub(strip_unknown_evidence_ids(clean_text(impact_raw.get(k)), valid_ids, removed))
        for k in ("observed", "measured", "potential")
    }
    measured_allowed = has_measured_evidence(target)
    lim_extra: List[str] = []
    if impact["measured"] and not measured_allowed:
        impact["potential"] = " ".join(x for x in (impact["potential"], impact["measured"]) if x)
        impact["measured"] = ""
        lim_extra.append("No connected measurement data (Search Console, GA4, CrUX or live AI tests) for this finding; impact is potential, not measured.")
    steps = [x for x in (scrub(strip_unknown_evidence_ids(s, valid_ids, removed)) for s in _str_list(impl_raw.get("steps"), 10)) if x]
    copy_rec = _copy_recommendation(item, target, pages, brief, scrub) if pillar == "seo" else None
    if copy_rec and copy_rec.get("rejected"):
        bad = copy_rec["rejected"]["copy"]
        # Never show copy that repeats the current text or only adds generic words.
        if bad and bad in recommendation:
            recommendation = (f"Rewrite the {copy_rec['element'].replace('_', ' ')} for the page's intended searcher. "
                              + (copy_rec.get("diagnosis") or "")).strip()
        steps = [s for s in steps if bad not in s]
    code = clean_text(impl_raw.get("code_or_copy"))
    if copy_rec and copy_rec.get("rejected") and copy_rec["rejected"]["copy"] and copy_rec["rejected"]["copy"] in code:
        code = ""
    retest = strip_unknown_evidence_ids(clean_text(ver_raw.get("retest")) or clean_text(item.get("validation_criteria")), valid_ids, removed)
    ver_steps = _str_list(ver_raw.get("steps"), 6)
    cannot_verify = clean_text(ver_raw.get("cannot_verify_without"))

    interp = []
    own_ids = finding_evidence_ids(target)
    own_urls = {norm_url(u) for u in (target.affected_urls or [])} | {norm_url(_get(e, "url")) for e in (target.evidence or [])}
    for row in item.get("evidence_interpretation") or []:
        if not isinstance(row, dict):
            continue
        ref = str(row.get("evidence_id") or "").strip()
        if ref.lower() in own_ids or (ref.startswith("http") and norm_url(ref) in own_urls):
            interp.append({"evidence_id": ref, "proves": clean_text(row.get("proves")), "does_not_prove": clean_text(row.get("does_not_prove"))})
        elif ref:
            removed.append(ref)
    if own_ids and not interp:
        lim_extra.append("The analysis did not tie its conclusions to this finding's evidence items.")

    depends_on = [d for d in _str_list(item.get("depends_on"), 6) if d in finding_ids and d != target.finding_id]
    conf_level = _level(conf_raw.get("level"))
    if own_ids and not interp and conf_level == "high":
        conf_level = "medium"
    confidence = {
        "level": conf_level,
        "explanation": strip_unknown_evidence_ids(clean_text(conf_raw.get("explanation")), valid_ids, removed),
        "rubric_confidence": round(float(getattr(target, "confidence", 0.0) or 0.0), 2),
    }

    if not any((diagnosis, recommendation, root_cause, business_context, ai_und)):
        return False

    # Existing fields keep every report and export working.
    if diagnosis:
        target.description = diagnosis
        target.detailed_diagnosis = diagnosis
        target.diagnosis = diagnosis
        target.technical_explanation = diagnosis
    if problem:
        target.concise_summary = problem[:280]
    elif diagnosis:
        target.concise_summary = diagnosis[:280]
    if observation:
        target.observed_result = observation
        target.raw_observation = observation
    if root_cause:
        target.root_cause = root_cause
        target.causal_mechanism = root_cause
    symptoms = _str_list(item.get("symptoms"), 6)
    if symptoms:
        target.secondary_symptoms = symptoms
    if business_context:
        target.business_context = business_context
        target.why_it_matters = business_context
    impact_text = _impact_text(impact)
    if impact_text:
        target.business_impact = impact_text
    if impact["potential"]:
        target.risk_of_inaction = impact["potential"]
    if recommendation:
        target.recommendation = recommendation
        target.recommended_solution = recommendation
        target.recommended_action = recommendation
    if steps:
        target.implementation_steps = steps
        target.developer_instructions = " ".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
    if code:
        target.relevant_code_or_configuration_example = code
        target.implementation_detail = code
    if depends_on:
        target.implementation_dependencies = depends_on
    if expected:
        target.expected_outcome = expected
    if retest:
        target.validation_criteria = retest
        target.acceptance_criteria = retest
        target.verification_method = retest
    if ver_steps:
        target.verification_steps = ver_steps
    lim_all = " ".join(x for x in [limitations, cannot_verify] + lim_extra if x)
    if lim_all:
        target.limitations = lim_all
        target.data_limitations = lim_all
    if ai_und:
        target.ai_understanding = ai_und
    if ai_ana:
        target.ai_analysis = ai_ana
    if fix_p:
        target.fix_prompt = cap_words(fix_p)
    try:
        from app.report_finding_registry import resolve_connector_verdict
        target.connector_effect = resolve_connector_verdict(target)
    except Exception as exc:  # noqa: BLE001
        logger.debug("[FindingAI] connector verdict failed for %s: %s", target.finding_id, exc)
    if not target.agent_id:
        target.agent_id = "ai.finding_analyst"

    target.structured_analysis = {
        "version": ANALYSIS_VERSION,
        "pillar": pillar,
        "problem": problem or target.title,
        "observation": observation,
        "evidence": interp,
        "diagnosis": diagnosis,
        "root_cause": root_cause,
        "root_cause_type": str(item.get("root_cause_type") or "").strip().lower() or None,
        "symptoms": symptoms,
        "business_context": business_context,
        "business_relevance": _level(item.get("business_relevance")),
        "impact": {**impact, "measured_data_available": measured_allowed},
        "recommendation": recommendation,
        "implementation": {"steps": steps, "code_or_copy": code},
        "expected_outcome": expected,
        "verification": {"retest": retest, "steps": ver_steps, "cannot_verify_without": cannot_verify},
        "limitations": lim_all,
        "confidence": confidence,
        "depends_on": depends_on,
        "copy_recommendation": copy_rec,
        "search_console_connected": gsc_connected,
        "integrity": {"removed_unknown_evidence_ids": sorted(set(removed))[:20],
                      "removed_unmeasured_claims": removed_claims[:10]},
        "business_brief_source": brief.get("source"),
    }
    return True


def _impact_text(impact: Dict[str, str]) -> str:
    parts = []
    if impact.get("observed"):
        parts.append(f"Observed: {impact['observed']}")
    if impact.get("measured"):
        parts.append(f"Measured: {impact['measured']}")
    if impact.get("potential"):
        parts.append(f"Potential (not measured): {impact['potential']}")
    return " ".join(parts)


def _apply_review(target: Any, review: Optional[Dict[str, Any]], pre: Dict[str, Any], valid_ids: set) -> str:
    """Merge the independent review with the preflight. Returns the final fix status."""
    problems = list(pre.get("problems") or [])
    checks = list(pre.get("checks") or [])
    risks = list(pre.get("risks") or [])
    sa = dict(getattr(target, "structured_analysis", None) or {})
    removed: List[str] = []
    critique: Dict[str, Any] = {"ran": bool(review)}

    if not review:
        status = "needs_manual_check" if problems else "unchecked"
        notes = problems[0] if problems else "The independent review did not run for this finding; treat the fix as unreviewed."
    else:
        verdict = str(review.get("detection_verdict") or "confirmed").strip().lower()
        if verdict not in ("confirmed", "doubtful", "likely_false_positive"):
            verdict = "doubtful"
        status = str(review.get("fix_status") or review.get("status") or "").strip().lower().replace(" ", "_")
        if status not in ("verified", "revised", "needs_manual_check"):
            status = "needs_manual_check"
        rchecks = _str_list(review.get("checks"), 8)
        checks = rchecks + [c for c in checks if c not in rchecks]
        risks = list(dict.fromkeys(risks + _str_list(review.get("risks"))))
        notes = strip_unknown_evidence_ids(clean_text(review.get("notes")), valid_ids, removed)
        alts = _str_list(review.get("alternative_explanations"))
        critique.update({
            "detection_verdict": verdict,
            "detection_reasoning": strip_unknown_evidence_ids(clean_text(review.get("detection_reasoning")), valid_ids, removed),
            "unsupported_assumptions": _str_list(review.get("unsupported_assumptions")),
            "alternative_explanations": alts,
            "missing_context": _str_list(review.get("missing_context")),
        })
        if alts:
            target.alternative_explanations = alts

        revised = review.get("revised") if isinstance(review.get("revised"), dict) else {}
        # Accept the flat keys of the first review format too.
        rec = clean_text(revised.get("recommendation") or review.get("revised_recommendation"))
        if sa.get("pillar") == "seo":
            _rc: List[str] = []
            rec = _seo_scrub(rec, bool(sa.get("search_console_connected")), _rc)
        elif sa.get("pillar") in ("geo", "aeo") and rec:
            from app.orchestration.geo_aeo_intelligence import scrub_unmeasured
            rec = scrub_unmeasured(rec, live_measured=False, removed=[])
        elif sa.get("pillar") == "cro" and rec:
            from app.orchestration.cro_intelligence import scrub_cro
            rec = scrub_cro(rec, analytics_measured=has_measured_evidence(target), removed=[])
        fix_p = clean_text(revised.get("fix_prompt") or review.get("revised_fix_prompt"))
        steps = _str_list(revised.get("steps"), 10)
        code = clean_text(revised.get("code_or_copy"))
        retest = clean_text(revised.get("retest") or review.get("revised_validation_criteria"))
        if status == "revised":
            if rec:
                target.recommendation = rec
                target.recommended_solution = rec
                target.recommended_action = rec
                sa["recommendation"] = rec
            if fix_p or rec:
                target.fix_prompt = cap_words(fix_p or rec)
            if steps:
                target.implementation_steps = steps
                target.developer_instructions = " ".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
            if code:
                target.relevant_code_or_configuration_example = code
                target.implementation_detail = code
            if steps or code:
                sa["implementation"] = {"steps": steps or (sa.get("implementation") or {}).get("steps", []),
                                        "code_or_copy": code or (sa.get("implementation") or {}).get("code_or_copy", "")}
            if retest:
                target.validation_criteria = retest
                target.acceptance_criteria = retest
                target.verification_method = retest
                sa.setdefault("verification", {})["retest"] = retest
            if not (rec or fix_p or steps or code):
                status = "needs_manual_check"
                notes = notes or "The reviewer flagged the fix but did not supply a correction."

        # The detection itself is in doubt: say so, never hide the finding or change its severity.
        if verdict != "confirmed":
            status = "needs_manual_check"
            label = "may be a false positive" if verdict == "likely_false_positive" else "is doubtful"
            note = f"Independent review: the detection {label}. {critique['detection_reasoning']}".strip()
            existing = str(getattr(target, "verification_notes", "") or "")
            if note not in existing:
                target.verification_notes = f"{existing} | {note}".strip(" |")
        # A preflight problem the reviewer did not resolve keeps the finding in manual review.
        if problems and status == "verified":
            status = "needs_manual_check"
            notes = notes or problems[0]

        after = _level(review.get("confidence_after_review"), default=(sa.get("confidence") or {}).get("level", "medium"))
        if verdict == "likely_false_positive":
            after = "low"
        conf = dict(sa.get("confidence") or {})
        if after != conf.get("level"):
            conf["level_before_review"] = conf.get("level")
        conf["level"] = after
        sa["confidence"] = conf

    target.fix_verification = {
        "status": status,
        "checks": checks[:8],
        "risks": risks[:6],
        "problems": problems[:4],
        "notes": notes,
    }
    target.adversarial_reviewed = bool(review) or bool(getattr(target, "adversarial_reviewed", False))
    if removed:
        integ = dict(sa.get("integrity") or {})
        integ["removed_unknown_evidence_ids"] = sorted(set(list(integ.get("removed_unknown_evidence_ids") or []) + removed))[:20]
        sa["integrity"] = integ
    sa["critique"] = critique
    sa["fix_check"] = target.fix_verification
    target.structured_analysis = sa
    return status


# ---------------------------------------------------------------------------
# Prioritisation
# ---------------------------------------------------------------------------

_SEVERITY_WEIGHT = {"CRITICAL": 1.0, "HIGH": 0.8, "MEDIUM": 0.55, "LOW": 0.3, "INFO": 0.12, "INFORMATIONAL": 0.12}
_LEVEL_WEIGHT = {"high": 1.0, "medium": 0.75, "low": 0.45}


def apply_priorities(enriched: Sequence[Any], all_findings: Sequence[Any], crawled_count: int) -> None:
    """Priority 1-10 from severity, affected pages, business relevance, confidence and dependencies."""
    blocks: Dict[str, int] = {}
    for f in all_findings:
        for dep in ((getattr(f, "structured_analysis", None) or {}).get("depends_on") or []):
            blocks[dep] = blocks.get(dep, 0) + 1
    total_pages = max(1, int(crawled_count or 0))
    for f in enriched:
        sa = getattr(f, "structured_analysis", None) or {}
        sev = str(getattr(getattr(f, "severity", None), "value", getattr(f, "severity", "")) or "").upper()
        sev_w = _SEVERITY_WEIGHT.get(sev, 0.5)
        affected = len(getattr(f, "affected_urls", None) or []) or 1
        share = min(1.0, affected / total_pages)
        scope_w = 0.5 + 0.5 * share
        rel = _level(sa.get("business_relevance"))
        conf = _level((sa.get("confidence") or {}).get("level"))
        n_blocks = blocks.get(f.finding_id, 0)
        dep_bonus = min(0.25, 0.1 * n_blocks)
        score = sev_w * scope_w * _LEVEL_WEIGHT[rel] * _LEVEL_WEIGHT[conf] + dep_bonus
        priority = max(1, min(10, round(1 + 9 * min(1.0, score))))
        parts = [
            f"severity {sev.lower() or 'unknown'}",
            f"{affected} of {total_pages} crawled page(s)" if crawled_count else f"{affected} affected URL(s)",
            f"{rel} business relevance",
            f"{conf} confidence",
        ]
        if n_blocks:
            parts.append(f"blocks {n_blocks} other finding(s)")
        deps = sa.get("depends_on") or []
        if deps:
            parts.append(f"fix after {', '.join(deps[:3])}")
        f.priority = priority
        f.priority_rationale = f"Priority {priority}/10: " + "; ".join(parts) + "."
        sa["priority"] = {"score": priority, "rationale": f.priority_rationale}
        f.structured_analysis = sa
