"""GEO & AEO intelligence (auditor-level).

GEO question: can AI systems understand, trust, extract and accurately cite this business's information?
AEO question: does the website give complete, accurate, useful answers to the questions customers ask?

Each analysis is kept separate. Nothing is merged into one "AI readiness" score.

GEO
  entity_names         (code)  every name the business uses for itself, per surface; variants are listed
  entity_understanding (AI)    what an AI system can state about the business, each fact quoted from a page
  claims               (AI)    claims checked against other on-site evidence; unsupported vs verified on site
  passages             (AI)    passage quality; "citable" only when self-contained, specific, entity-named and
                               supported (code-enforced), never merely because it holds a factual sentence
  differentiation      (AI)    information only this site provides vs generic copy
  source_authority     (code)  observed off-site profiles and sameAs links; off-site authority itself is
                               "not measured" without a connector; schema is never treated as authority
  crawler_access       (code)  robots/HTTP/render facts; llms.txt is informational only
  live_tests           (code)  one row per question x engine from recorded engine responses:
                               Mentioned / Cited / Not mentioned / Failed to retrieve / Not tested;
                               an API error is never a failed citation

AEO
  questions            (AI+code) one buyer-question set (legal/privacy excluded), one denominator
  evaluation           (AI)    per question: directness, completeness, specificity, evidence, buyer usefulness,
                               correctness, extractability, entity clarity, verbatim answer quote
  mapping              (code)  question | current page | gap | recommended action
  answer structure     (AI)    built only from facts quoted from the site; anything else is a fact the
                               business must supply, never invented

Code rules (not only prompt rules):
  - Every quote must appear in the crawled text of the URL given; unverified quotes are dropped.
  - An answer counts as "answered" only with a verified quote AND direct AND complete AND supported.
    Keyword overlap never counts.
  - Numbers, prices, percentages and certifications in recommended answers must already exist on the site;
    otherwise they are replaced with "[business to confirm]".
  - Claims about AI visibility ("invisible", "never cited", "will be cited") are removed unless live
    responses were recorded; even then one non-mention is reported as one observation only.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from app.orchestration.finding_ai import _call, _get, clean_text, norm_url
from app.orchestration.seo_intelligence import (
    _LEGAL_PATH,
    _norm_text,
    _page_text_corpus,
    _tokens,
    page_digest,
    quote_in_page,
)

logger = logging.getLogger(__name__)

GEO_AEO_VERSION = "geo_aeo_intelligence.v1"
MAX_QUESTIONS = 16
QUESTIONS_PER_CALL = 5
MAX_DIGESTS_PER_CALL = 8
VERIFY_PER_CALL = 8
MAX_SANDBOX_QUESTIONS = 100
CANDIDATE_PAGES = 4
GEO_PAGES = 7
MAX_CONCURRENT = 4
CALL_MAX_TOKENS = 6000
RESPONSE_KEEP_CHARS = 1800

LIVE_STATUSES = ("Cited", "Mentioned", "Not mentioned", "Failed to retrieve", "Not tested")
CORE_ENGINES = (("perplexity", "Perplexity"), ("chatgpt", "ChatGPT"), ("gemini", "Gemini"), ("claude", "Claude"))

_PROFILE_HOSTS = {
    "linkedin.com": "LinkedIn", "clutch.co": "Clutch", "g2.com": "G2", "goodfirms.co": "GoodFirms",
    "crunchbase.com": "Crunchbase", "github.com": "GitHub", "x.com": "X", "twitter.com": "X",
    "facebook.com": "Facebook", "instagram.com": "Instagram", "youtube.com": "YouTube",
    "trustpilot.com": "Trustpilot", "glassdoor.com": "Glassdoor", "wikipedia.org": "Wikipedia",
    "upwork.com": "Upwork", "medium.com": "Medium", "producthunt.com": "Product Hunt",
    "google.com/maps": "Google Business", "g.page": "Google Business",
}

_VISIBILITY_CLAIM_RE = re.compile(
    r"[^.!?]*\b(invisible|not (?:being )?cited|never cited|never mentioned|no (?:ai )?visibility|"
    r"ignored by (?:ai|llms?|chatgpt|perplexity)|will (?:\w+ ){0,2}(?:be )?cited|will (?:\w+ ){0,2}appear in (?:ai|chatgpt|perplexity|gemini|claude|answer)|"
    r"increase[sd]? (?:ai )?citations?|guarantee[sd]? citations?)\b[^.!?]*[.!?]?",
    re.I,
)
_LLMS_CLAIM_RE = re.compile(r"[^.!?]*\bllms(?:-full)?\.txt\b[^.!?]*\b(improv|increas|boost|help)\w*[^.!?]*[.!?]?", re.I)
_SCHEMA_AUTH_RE = re.compile(r"[^.!?]*\b(schema|structured data|json-ld)\b[^.!?]*\b(authority|trust(?:worth)?|credib)\w*[^.!?]*[.!?]?", re.I)
_FACT_TOKEN_RE = re.compile(
    r"(?:[$€£₹]\s?\d[\d,.]*\+?(?:\s?(?:k|m|bn))?|\b\d[\d,.]*\s?(?:%|percent|x\b|hours?|days?|weeks?|months?|years?|clients?|"
    r"customers?|projects?|engineers?|countries)|\b(?:ISO\s?\d{4,5}|SOC\s?2|HIPAA|PCI[- ]DSS|GDPR[- ]compliant|certified))",
    re.I,
)
_LEGAL_Q_RE = re.compile(r"\b(personal (?:information|data)|privacy policy|cookies?|we process your|data controller|"
                         r"what information do we collect|terms of (?:use|service))\b", re.I)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _host(url: str) -> str:
    h = urlparse(url if "://" in str(url or "") else f"https://{url}").netloc.lower()
    return h[4:] if h.startswith("www.") else h


def _path(url: str) -> str:
    return urlparse(str(url or "")).path or "/"


def _is_legal(url: str) -> bool:
    return bool(_LEGAL_PATH.search(str(url or "")))


def _txt(v: Any, limit: int = 600) -> str:
    return clean_text(v)[:limit] if v else ""


def _enum(v: Any, allowed: Iterable[str], default: str) -> str:
    s = str(v or "").strip().lower().replace(" ", "_")
    return s if s in allowed else default


def scrub_unmeasured(text: str, *, live_measured: bool, removed: List[str]) -> str:
    """Remove AI-visibility, llms.txt-benefit and schema-as-authority claims the audit cannot support."""
    if not text:
        return ""
    out = str(text)
    patterns = [_LLMS_CLAIM_RE, _SCHEMA_AUTH_RE]
    if not live_measured:
        patterns.insert(0, _VISIBILITY_CLAIM_RE)
    for rx in patterns:
        for m in list(rx.finditer(out)):
            frag = m.group(0).strip()
            if frag:
                removed.append(frag[:160])
                out = out.replace(m.group(0), " ")
    return re.sub(r"\s{2,}", " ", out).strip()


def guard_facts(text: str, site_norm: str, removed: List[str]) -> str:
    """Numbers, prices and certifications may appear only if the site already states them."""
    if not text:
        return ""

    def sub(m: re.Match) -> str:
        tok = m.group(0)
        if _norm_text(tok) and _norm_text(tok) in site_norm:
            return tok
        removed.append(tok)
        return "[business to confirm]"

    return _FACT_TOKEN_RE.sub(sub, str(text))


class _Corpus:
    def __init__(self, pages: Sequence[Any]):
        self.by_url: Dict[str, str] = {}
        self.url_of: Dict[str, str] = {}
        for p in pages:
            u = _get(p, "url")
            if not u:
                continue
            n = norm_url(u)
            self.by_url[n] = _page_text_corpus(p)
            self.url_of[n] = str(u)
        self.site = " ".join(self.by_url.values())

    def verify(self, quote: str, url: str = "") -> str:
        """Return the URL whose text contains the quote ('' if none). Prefers the URL given."""
        if not quote or len(_norm_text(quote)) < 8:
            return ""
        n = norm_url(url) if url else ""
        if n in self.by_url and quote_in_page(quote, self.by_url[n]):
            return self.url_of[n]
        for k, txt in self.by_url.items():
            if quote_in_page(quote, txt):
                return self.url_of[k]
        return ""


# ---------------------------------------------------------------------------
# GEO: deterministic layers
# ---------------------------------------------------------------------------

_COPYRIGHT_RE = re.compile(r"(?:©|\(c\)|copyright)\s*(?:\d{4}\s*[-–]?\s*\d{0,4}\s*)?([A-Z][\w&.\- ]{2,60}?)(?:\.|,|\s+all rights|\s*\||$)", re.I)


def _name_key(s: str) -> str:
    s = re.sub(r"\b(inc|llc|ltd|limited|pvt|private|corp|co|gmbh|plc)\b\.?", "", str(s or ""), flags=re.I)
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def entity_names(pages: Sequence[Any], brief: Dict[str, Any], website_url: str) -> Dict[str, Any]:
    """Every name the business uses for itself, by surface. Differences in words (not only case) are variants."""
    obs: List[Dict[str, str]] = []

    def add(surface: str, value: str, url: str) -> None:
        v = re.sub(r"\s+", " ", str(value or "")).strip(" |-–—:")
        if 2 <= len(v) <= 60:
            obs.append({"surface": surface, "value": v, "url": str(url or "")})

    home = norm_url(website_url)
    for p in pages:
        url = str(_get(p, "url") or "")
        for blk in _get(p, "raw_schema") or []:
            items = blk.get("@graph") if isinstance(blk, dict) and isinstance(blk.get("@graph"), list) else [blk]
            for it in items:
                if not isinstance(it, dict):
                    continue
                t = it.get("@type")
                types = {str(x) for x in (t if isinstance(t, list) else [t])}
                if types & {"Organization", "LocalBusiness", "ProfessionalService", "Corporation"}:
                    if it.get("name"):
                        add("Organization.name (schema)", str(it.get("name")), url)
                    if it.get("legalName"):
                        add("Organization.legalName (schema)", str(it.get("legalName")), url)
        meta = _get(p, "meta_tags") or _get(p, "open_graph") or {}
        if isinstance(meta, dict):
            site_name = meta.get("og:site_name") or meta.get("og_site_name")
            if site_name:
                add("og:site_name", str(site_name), url)
        title = str(_get(p, "title") or "")
        parts = [x.strip() for x in re.split(r"\s+[|\-–—]\s+|\s*\|\s*", title) if x.strip()]
        if len(parts) >= 2:
            # The brand segment is the one that repeats across titles; collected here, filtered below.
            for seg in (parts[0], parts[-1]):
                add("title brand segment", seg, url)
        body = str(_get(p, "body_text") or "")
        for m in _COPYRIGHT_RE.finditer(body[-3000:]):
            add("copyright line", m.group(1), url)
    if brief.get("name"):
        add("business profile", str(brief.get("name")), website_url)

    # Title segments: keep only those that repeat on 2+ pages (the brand), or appear on the home page.
    seg_count = Counter(_name_key(o["value"]) for o in obs if o["surface"] == "title brand segment")
    # A title segment is a brand name only if it starts with the first word of a known brand name.
    first = {w for o in obs if o["surface"] != "title brand segment"
             for w in [(re.findall(r"[a-z0-9]+", o["value"].lower()) or [""])[0]] if len(w) >= 3}
    kept = []
    for o in obs:
        k = _name_key(o["value"])
        if o["surface"] == "title brand segment":
            if not (seg_count[k] >= 2 or norm_url(o["url"]) == home):
                continue
            if not any(k.startswith(f) for f in first):
                continue
        kept.append(o)

    groups: Dict[str, Dict[str, Any]] = {}
    for o in kept:
        k = _name_key(o["value"])
        g = groups.setdefault(k, {"name": o["value"], "surfaces": [], "urls": []})
        if o["surface"] not in g["surfaces"]:
            g["surfaces"].append(o["surface"])
        if o["url"] and o["url"] not in g["urls"]:
            g["urls"].append(o["url"])
        if o["value"] != o["value"].upper():
            g["name"] = o["value"]
    variants = sorted(groups.values(), key=lambda g: -len(g["urls"]))
    case_only = len({k for k in groups}) <= 1
    verdict = ("not_observed" if not variants else "consistent" if len(variants) == 1 else "inconsistent")
    note = {
        "not_observed": "No business name was found in schema, Open Graph, titles or copyright lines.",
        "consistent": "One business name is used on every surface checked.",
        "inconsistent": (f"{len(variants)} different names are used for the business: "
                         + "; ".join(f"“{v['name']}” ({', '.join(v['surfaces'][:3])})" for v in variants[:5])
                         + ". An AI system may treat these as different entities or fail to connect them."),
    }[verdict]
    return {"verdict": verdict, "variants": variants[:8], "note": note, "case_only": case_only,
            "method": "Names read from Organization schema, og:site_name, repeated title brand segments, copyright lines "
                      "and the business profile; legal suffixes ignored; case differences are not variants."}


def source_authority(pages: Sequence[Any], website_url: str, external_authority: Any = None) -> Dict[str, Any]:
    site = _host(website_url)
    profiles: Dict[str, Dict[str, Any]] = {}
    same_as: List[str] = []
    for p in pages:
        for link in _get(p, "external_links") or []:
            h = _host(link)
            if not h or h == site:
                continue
            for key, label in _PROFILE_HOSTS.items():
                if key in (h + urlparse(str(link)).path):
                    profiles.setdefault(label, {"platform": label, "url": str(link), "linked_from": []})
                    lf = profiles[label]["linked_from"]
                    if _path(_get(p, "url")) not in lf and len(lf) < 4:
                        lf.append(_path(_get(p, "url")))
        for blk in _get(p, "raw_schema") or []:
            items = blk.get("@graph") if isinstance(blk, dict) and isinstance(blk.get("@graph"), list) else [blk]
            for it in items:
                if isinstance(it, dict) and it.get("sameAs"):
                    sa = it["sameAs"] if isinstance(it["sameAs"], list) else [it["sameAs"]]
                    same_as.extend(str(x) for x in sa if x and str(x) not in same_as)
    ext_measured = str(_get(external_authority, "status") or "").upper() == "MEASURED"
    return {
        "profiles_linked": list(profiles.values()),
        "same_as": same_as[:12],
        "offsite_authority": "measured" if ext_measured else "not_measured",
        "offsite_note": ("Off-site authority (independent mentions, reviews, publications) was measured by a connector."
                         if ext_measured else
                         "Off-site authority was not measured: no review, PR or backlink connector returned data. "
                         "The absence of linked profiles on the site does not prove they do not exist."),
        "schema_note": "Structured data is not treated as authority; it only describes the entity.",
    }


def crawler_access(agent_readiness: Any, crawler_matrix: Any, pages: Sequence[Any]) -> Dict[str, Any]:
    sigs = {str(_get(s, "key")): s for s in (_get(agent_readiness, "signals") or [])}
    robots = sigs.get("ai_bot_robots")
    robots_summary = str(_get(robots, "summary") or "robots.txt was not checked.")
    robots_state = ("not_blocked" if _get(robots, "status") == "PRESENT" or "no robots.txt" in robots_summary.lower()
                    else "blocked" if _get(robots, "status") == "MISSING" else "not_measured")
    statuses = Counter(int(_get(p, "status_code") or 0) for p in pages)
    empty = [str(_get(p, "url")) for p in pages
             if not str(_get(p, "body_text") or "").strip() and not (_get(p, "sections") or [])]
    llms = [{"file": f"/{k.replace('_', '-').replace('llms-full-txt', 'llms-full.txt').replace('llms-txt', 'llms.txt')}",
             "state": str(_get(s, "status") or ""), "summary": str(_get(s, "summary") or "")}
            for k, s in sigs.items() if k.startswith("llms")]
    matrix_rows = [{"signal": str(_get(x, "signal")), "status": str(_get(x, "status")), "result": str(_get(x, "result") or "")}
                   for x in (_get(crawler_matrix, "signals") or [])]
    return {
        "robots": {"state": robots_state, "summary": robots_summary},
        "http_statuses": {str(k): v for k, v in sorted(statuses.items())},
        "empty_renders": empty[:10],
        "matrix": matrix_rows,
        "llms_txt": llms,
        "llms_note": "/llms.txt is informational. There is no evidence that publishing it changes AI citations, so it is not scored.",
        "scope_note": "Crawler access says whether AI crawlers can fetch pages. It says nothing about passage quality or live visibility.",
    }


# ---------------------------------------------------------------------------
# GEO: live citation tests (recorded engine responses only)
# ---------------------------------------------------------------------------

def _failure_reason(err: str) -> str:
    e = str(err or "")
    low = e.lower()
    if "key limit" in low or "spending limit" in low or "insufficient" in low or "credit" in low or "quota" in low:
        return "API key spending limit reached"
    if "no longer available" in low or "deprecated" in low or "not a valid model" in low or "model_not_found" in low:
        return "Model retired by the provider"
    if "401" in low or "unauthor" in low or "invalid api key" in low:
        return "API key rejected"
    if "timeout" in low or "timed out" in low:
        return "Request timed out"
    if "429" in low or "rate" in low:
        return "Rate limited"
    if "key_missing" in low or "not configured" in low:
        return "No API key configured"
    return (e[:90] + "…") if len(e) > 90 else (e or "Unknown error")


def _sentences_with(text: str, needles: Sequence[str]) -> List[str]:
    out = []
    for s in re.split(r"(?<=[.!?])\s+", text or ""):
        low = s.lower()
        if any(n and n in low for n in needles):
            out.append(s.strip())
    return out


def _support_check(answer: str, brand_needles: Sequence[str], page_norm: str) -> Tuple[str, float]:
    """Does the cited page support what the answer says about the brand? Token overlap of brand sentences."""
    sents = _sentences_with(answer, brand_needles) or re.split(r"(?<=[.!?])\s+", answer or "")[:3]
    toks = set()
    for s in sents:
        toks |= {w for w in _tokens(s) if len(w) > 3}
    toks -= {n for n in brand_needles}
    if not toks or not page_norm:
        return "not_checked", 0.0
    page_toks = set(page_norm.split())
    share = len(toks & page_toks) / max(1, len(toks))
    return ("supported" if share >= 0.55 else "partly" if share >= 0.3 else "not_supported"), round(share, 2)


def build_live_tests(benchmark: Any, pages: Sequence[Any], website_url: str, brand: str,
                     services: Sequence[str] = (), competitors: Sequence[str] = (),
                     configured: Optional[Dict[str, bool]] = None) -> Dict[str, Any]:
    """One row per (question, engine), aggregating repeats. Built only from recorded responses."""
    evals = list(_get(benchmark, "evaluations") or [])
    site = _host(website_url)
    corpus = _Corpus(pages)
    brand_needles = [b for b in {str(brand or "").lower(), site.split(".")[0]} if b and len(b) > 2]
    comp_needles = [str(c).strip() for c in competitors if str(c).strip()]
    svc = [str(s).strip() for s in services if str(s).strip()][:12]

    engines: Dict[str, Dict[str, Any]] = {}
    grouped: Dict[Tuple[str, str], List[Any]] = defaultdict(list)
    for e in evals:
        eid = str(_get(e, "engine_id") or "")
        grouped[(str(_get(e, "query_text") or ""), eid)].append(e)
        en = engines.setdefault(eid, {"engine_id": eid, "engine_name": str(_get(e, "engine_name") or eid),
                                      "model": str(_get(e, "model_version") or ""), "attempted": 0, "succeeded": 0,
                                      "failed": 0, "reasons": Counter()})
        en["attempted"] += 1
        if str(_get(e, "status") or "") == "SUCCESS" and (_get(e, "raw_response") or "").strip():
            en["succeeded"] += 1
        else:
            en["failed"] += 1
            en["reasons"][_failure_reason(_get(e, "error_message") or _get(e, "status"))] += 1

    rows: List[Dict[str, Any]] = []
    for (q, eid), runs in grouped.items():
        ok = [r for r in runs if str(_get(r, "status") or "") == "SUCCESS" and (_get(r, "raw_response") or "").strip()]
        base = {"question": q, "engine_id": eid, "engine": engines[eid]["engine_name"], "model": engines[eid]["model"],
                "runs": len(runs), "successful_runs": len(ok)}
        if not ok:
            reason = Counter(_failure_reason(_get(r, "error_message") or _get(r, "status")) for r in runs).most_common(1)[0][0]
            rows.append({**base, "status": "Failed to retrieve", "reason": reason,
                         "timestamp": str(_get(runs[0], "timestamp") or ""), "note": "An API error is not a citation result."})
            continue
        # Representative run: the one that cites the site, else mentions, else the first.
        rep = next((r for r in ok if any(_host(c) == site for c in (_get(r, "citations") or []))), None) \
            or next((r for r in ok if _get(r, "was_mentioned")), ok[0])
        answer = str(_get(rep, "raw_response") or "")
        cites = [str(c) for c in (_get(rep, "citations") or [])]
        site_cites = [c for c in cites if _host(c) == site]
        mentioned_runs = sum(1 for r in ok if _get(r, "was_mentioned"))
        cited_runs = sum(1 for r in ok if any(_host(c) == site for c in (_get(r, "citations") or [])))
        status = "Cited" if cited_runs else ("Mentioned" if mentioned_runs else "Not mentioned")
        cited_page = site_cites[0] if site_cites else ""
        relevance, support, share = "not_applicable", "not_applicable", 0.0
        if cited_page:
            n = norm_url(cited_page)
            page_norm = corpus.by_url.get(n, "")
            if not page_norm:
                relevance = "not_in_crawl"
                support = "not_checked"
            else:
                q_toks = {w for w in _tokens(q) if len(w) > 3} - set(brand_needles)
                rel = len(q_toks & set(page_norm.split())) / max(1, len(q_toks))
                relevance = "relevant" if rel >= 0.5 else "partly_relevant" if rel >= 0.25 else "not_relevant"
                support, share = _support_check(answer, brand_needles, page_norm)
        low = answer.lower()
        svc_named = [s for s in svc if s.lower() in low]
        other_domains = sorted({_host(c) for c in cites if _host(c) and _host(c) != site})[:8]
        comps = [c for c in comp_needles if c.lower() in low][:8]
        if status == "Cited":
            gap = ("" if support in ("supported", "not_checked") else
                   "The cited page does not clearly support what the answer says about the business.")
        else:
            cand = _candidates(q, pages, corpus, k=1)
            qt = {w for w in _tokens(q) if len(w) > 3} - set(brand_needles)
            overlap = (len(qt & set(corpus.by_url.get(norm_url(_get(cand[0], "url")), "").split())) / max(1, len(qt))) if cand else 0
            if not cand or overlap < 0.5:
                gap = "Likely content gap: no crawled page closely addresses this question."
            else:
                gap = (f"Likely source gap: {_path(_get(cand[0], 'url'))} covers the topic but was not cited"
                       + (f"; the answer cited {', '.join(other_domains[:3])} instead." if other_domains else "."))
        rows.append({
            **base,
            "status": status,
            "likely_gap": gap,
            "mentioned_runs": mentioned_runs,
            "cited_runs": cited_runs,
            "website_cited": bool(site_cites),
            "cited_page": cited_page,
            "citation_relevance": relevance,
            "cited_page_supports_answer": support,
            "support_overlap": share,
            "services_named": svc_named,
            "services_described": ("not_applicable" if status == "Not mentioned" else
                                   "named" if svc_named else "not_named"),
            "competitors_seen": comps,
            "other_sources": other_domains,
            "citations": cites[:12],
            "timestamp": str(_get(rep, "timestamp") or ""),
            "response": answer[:RESPONSE_KEEP_CHARS],
            "response_truncated": len(answer) > RESPONSE_KEEP_CHARS,
        })

    configured = dict(configured or {})
    import os
    for eid, _ in CORE_ENGINES:
        flag = os.environ.get(f"AI_CITATION_{eid.upper()}_ACTIVE")
        if flag is not None and eid not in configured:
            configured[eid] = flag.strip().lower() in ("1", "true", "yes")
    for eid, name in CORE_ENGINES:
        if eid not in engines:
            engines[eid] = {"engine_id": eid, "engine_name": name, "model": "", "attempted": 0, "succeeded": 0,
                            "failed": 0, "reasons": Counter(),
                            "not_tested_reason": ("engine disabled in configuration" if configured.get(eid) is False
                                                  else "no engine API configured for this run")}
    eng_rows = []
    for en in engines.values():
        reasons = en.pop("reasons")
        state = ("Not tested" if en["attempted"] == 0 else "Measured" if en["succeeded"] else "Failed to retrieve")
        eng_rows.append({**en, "state": state, "failure_reasons": dict(reasons.most_common(3))})
    eng_rows.sort(key=lambda x: ({"Measured": 0, "Failed to retrieve": 1, "Not tested": 2}[x["state"]], x["engine_name"]))

    counts = Counter(r["status"] for r in rows)
    measured = [r for r in rows if r["status"] in ("Cited", "Mentioned", "Not mentioned")]
    state = "measured" if measured else ("failed" if rows else "not_tested")
    if state == "failed":
        top = Counter()
        for en in eng_rows:
            for k, v in en["failure_reasons"].items():
                top[k] += v
        headline = (f"Live AI retrieval was attempted ({sum(e['attempted'] for e in eng_rows)} requests, "
                    f"{len([e for e in eng_rows if e['attempted']])} engines) but no engine returned an answer: "
                    + "; ".join(f"{k} ({v})" for k, v in top.most_common(3))
                    + ". Live visibility is unknown for this run. It is not zero.")
    elif state == "not_tested":
        headline = "No live AI engine was queried in this run. Live visibility is unknown, not zero."
    else:
        headline = (f"{len(measured)} question-engine pair(s) returned answers: {counts.get('Cited', 0)} cited the site, "
                    f"{counts.get('Mentioned', 0)} mentioned the business without citing it, "
                    f"{counts.get('Not mentioned', 0)} did not mention it. These are observations of these answers, on "
                    "this date, through these APIs; one non-mention does not prove the business is never cited.")
    return {
        "state": state,
        "headline": headline,
        "engines": eng_rows,
        "tests": sorted(rows, key=lambda r: (LIVE_STATUSES.index(r["status"]), r["question"], r["engine"])),
        "counts": {s: counts.get(s, 0) for s in LIVE_STATUSES},
        "questions": len({r["question"] for r in rows}),
        "method": ("Each row aggregates the repeats of one question on one engine. Cited = an answer linked a page on "
                   "the site; Mentioned = the business was named without a link; Failed to retrieve = the API returned "
                   "an error (never counted as a non-mention). Cited-page support is a token-overlap check between the "
                   "answer's sentences about the business and the cited page's crawled text."),
        "surfaces_not_queried": list(_get(benchmark, "surfaces_not_queried") or [])
        or ["Google AI Overviews", "Google AI Mode", "Bing Copilot"],
    }


# ---------------------------------------------------------------------------
# GEO: AI layer
# ---------------------------------------------------------------------------

GEO_SCHEMA = (
    '{"entity_understanding":{"what_it_is":"string (one sentence an AI could state, from the pages only)",'
    '"category":"string","clarity":"clear|partial|unclear","reasoning":"string",'
    '"facts":[{"fact":"string","quote":"string (verbatim)","url":"string"}],'
    '"ambiguities":[{"issue":"string","quote":"string (verbatim)","url":"string","effect":"string"}]},'
    '"claims":[{"claim_quote":"string (verbatim)","url":"string","claim_type":"capability|outcome|scale|credential|superlative|price|other",'
    '"status":"verified_on_site|unsupported|contradicted","support_quote":"string (verbatim, a DIFFERENT passage that proves it; empty if none)",'
    '"support_url":"string","what_would_verify":"string"}],'
    '"passages":[{"url":"string","quote":"string (verbatim, 1-3 sentences)","question_it_answers":"string",'
    '"self_contained":true,"specific":true,"entity_named":true,"supported":true,'
    '"verdict":"citable|needs_work|not_citable","reasoning":"string","improvement":"string (no invented facts)"}],'
    '"differentiation":{"verdict":"differentiated|partly|generic","reasoning":"string",'
    '"unique":[{"quote":"string (verbatim)","url":"string","why":"string"}],'
    '"generic":[{"quote":"string (verbatim)","url":"string","why":"string"}]},'
    '"limitations":"string"}'
)

_GEO_RULES = (
    "AUDITOR RULES (hard):\n"
    "- Use only the page digests and the business brief. Never invent clients, numbers, certifications, awards, "
    "locations or reviews.\n"
    "- Every quote is copied verbatim from the digest of the URL you name. Unverifiable quotes are discarded.\n"
    "- Entity understanding: state only what an AI system could actually extract. Name ambiguities (several names, "
    "vague category, missing location/audience) with the quote that causes them.\n"
    "- Claims: a claim is verified_on_site only when a different passage gives concrete proof (named client, figure "
    "with context, method, certification, case study). Otherwise unsupported. Pick the 6-10 claims that matter most "
    "to a buyer.\n"
    "- Passages: choose 6-10 passages an AI might quote about this business, the strongest and the weakest. "
    "A factual sentence is NOT automatically citable. citable requires all four: self_contained (understandable "
    "alone), specific (concrete details, not slogans), entity_named (names the business or the exact service), "
    "supported (no unsupported claim). Exclude legal/privacy/job-post text.\n"
    "- Differentiation: what information exists only here (pricing, process, scope, named technologies, timelines) "
    "vs copy any vendor could publish.\n"
    "- You have no data on live AI answers. Do not say the site is invisible, not cited, or will be cited. Do not "
    "say llms.txt improves citations. Do not treat schema as authority.\n"
)


def _geo_pages(pages: Sequence[Any], website_url: str) -> List[Any]:
    home = norm_url(website_url)

    def prio(p: Any) -> Tuple[int, int]:
        u = norm_url(_get(p, "url"))
        path = _path(_get(p, "url")).lower()
        if u == home:
            return (0, 0)
        if re.search(r"about|company|who-we", path):
            return (1, len(u))
        if re.search(r"/(services?|solutions?|products?)/", path + "/"):
            return (2, len(u))
        return (3, len(u))

    ok = [p for p in pages if not _is_legal(_get(p, "url")) and int(_get(p, "status_code") or 200) < 400
          and (str(_get(p, "body_text") or "").strip() or _get(p, "sections"))]
    return sorted(ok, key=prio)[:GEO_PAGES]


def validate_geo(raw: Dict[str, Any], corpus: _Corpus, removed: List[str], live_measured: bool) -> Dict[str, Any]:
    dropped = 0

    def vq(q: Any, url: Any) -> str:
        nonlocal dropped
        got = corpus.verify(str(q or ""), str(url or ""))
        if not got:
            dropped += 1
        return got

    def s(v: Any, n: int = 500) -> str:
        return scrub_unmeasured(_txt(v, n), live_measured=live_measured, removed=removed)

    eu = raw.get("entity_understanding") or {}
    facts = []
    for f in (eu.get("facts") or [])[:10]:
        if isinstance(f, dict) and (u := vq(f.get("quote"), f.get("url"))):
            facts.append({"fact": s(f.get("fact"), 200), "quote": _txt(f.get("quote"), 300), "url": u})
    amb = []
    for a in (eu.get("ambiguities") or [])[:6]:
        if isinstance(a, dict) and (u := vq(a.get("quote"), a.get("url"))):
            amb.append({"issue": s(a.get("issue"), 200), "quote": _txt(a.get("quote"), 300), "url": u, "effect": s(a.get("effect"), 240)})
    entity = {
        "what_it_is": s(eu.get("what_it_is"), 300) if facts else "",
        "category": s(eu.get("category"), 120) if facts else "",
        "clarity": _enum(eu.get("clarity"), ("clear", "partial", "unclear"), "unclear") if facts else "unclear",
        "reasoning": s(eu.get("reasoning"), 500),
        "facts": facts,
        "ambiguities": amb,
    }
    if entity["clarity"] == "clear" and (amb or len(facts) < 3):
        entity["clarity"] = "partial"

    claims = []
    for c in (raw.get("claims") or [])[:12]:
        if not isinstance(c, dict):
            continue
        u = vq(c.get("claim_quote"), c.get("url"))
        if not u:
            continue
        st = _enum(c.get("status"), ("verified_on_site", "unsupported", "contradicted"), "unsupported")
        sup_url = corpus.verify(str(c.get("support_quote") or ""), str(c.get("support_url") or "")) if c.get("support_quote") else ""
        same = _norm_text(c.get("support_quote")) == _norm_text(c.get("claim_quote")) or \
            _norm_text(c.get("support_quote")) in _norm_text(c.get("claim_quote"))
        if st == "verified_on_site" and (not sup_url or same):
            st = "unsupported"
        claims.append({"claim": _txt(c.get("claim_quote"), 300), "url": u,
                       "type": _enum(c.get("claim_type"), ("capability", "outcome", "scale", "credential", "superlative", "price", "other"), "other"),
                       "status": st,
                       "support_quote": _txt(c.get("support_quote"), 300) if st != "unsupported" and sup_url else "",
                       "support_url": sup_url if st != "unsupported" else "",
                       "what_would_verify": guard_facts(s(c.get("what_would_verify"), 300), corpus.site, removed)})

    passages = []
    for p in (raw.get("passages") or [])[:12]:
        if not isinstance(p, dict):
            continue
        u = vq(p.get("quote"), p.get("url"))
        if not u or _is_legal(u):
            continue
        flags = {k: bool(p.get(k)) for k in ("self_contained", "specific", "entity_named", "supported")}
        verdict = _enum(p.get("verdict"), ("citable", "needs_work", "not_citable"), "needs_work")
        quote = _txt(p.get("quote"), 500)
        if verdict == "citable" and (not all(flags.values()) or len(_norm_text(quote)) < 60):
            verdict = "needs_work"
        if verdict == "citable":
            # A citable passage cannot carry a claim we marked unsupported.
            if any(c["status"] == "unsupported" and _norm_text(c["claim"]) in _norm_text(quote) for c in claims):
                verdict, flags["supported"] = "needs_work", False
        passages.append({"url": u, "quote": quote, "question_it_answers": s(p.get("question_it_answers"), 200),
                         **flags, "verdict": verdict, "reasoning": s(p.get("reasoning"), 400),
                         "improvement": guard_facts(s(p.get("improvement"), 400), corpus.site, removed)})

    d = raw.get("differentiation") or {}
    uniq = [{"quote": _txt(x.get("quote"), 300), "url": u, "why": s(x.get("why"), 240)}
            for x in (d.get("unique") or [])[:6] if isinstance(x, dict) and (u := vq(x.get("quote"), x.get("url")))]
    gen = [{"quote": _txt(x.get("quote"), 300), "url": u, "why": s(x.get("why"), 240)}
           for x in (d.get("generic") or [])[:6] if isinstance(x, dict) and (u := vq(x.get("quote"), x.get("url")))]
    dv = _enum(d.get("verdict"), ("differentiated", "partly", "generic"), "partly")
    if dv == "differentiated" and not uniq:
        dv = "partly"
    return {
        "entity_understanding": entity,
        "claims": claims,
        "passages": passages,
        "differentiation": {"verdict": dv if (uniq or gen) else "not_assessed", "reasoning": s(d.get("reasoning"), 500),
                            "unique": uniq, "generic": gen},
        "limitations": s(raw.get("limitations"), 400),
        "dropped_unverified_quotes": dropped,
    }


# ---------------------------------------------------------------------------
# AEO
# ---------------------------------------------------------------------------

QUESTION_SCHEMA = (
    '{"questions":[{"question":"string (how a buyer would ask it)","intent":"informational|commercial|transactional|'
    'comparison|trust|navigational","why_buyers_ask":"string","basis":"string (which offering or site heading it comes from)"}]}'
)

EVAL_SCHEMA = (
    '{"evaluations":[{"question":"string (copy the input question exactly)","best_url":"string (one candidate url, or empty)",'
    '"answer_quote":"string (verbatim text from best_url that answers it; empty if none)",'
    '"directness":"direct|indirect|none","completeness":"complete|partial|missing","specificity":"specific|generic|none",'
    '"evidence":"supported|unsupported|none","buyer_usefulness":"high|medium|low","correctness":"consistent|conflicting|unverifiable",'
    '"extractable":true,"entity_clear":true,"missing_elements":["string"],"gap":"string",'
    '"recommended_action":"string","recommended_structure":["string (answer outline step; no invented facts)"],'
    '"facts_available":[{"fact":"string","quote":"string (verbatim)","url":"string"}],'
    '"facts_to_supply":["string (fact only the business can provide)"],"verification":"string"}]}'
)

_AEO_RULES = (
    "AUDITOR RULES (hard):\n"
    "- Judge only from the candidate page digests. A page that mentions the keywords does NOT answer the question. "
    "It answers only if a passage directly responds to what was asked.\n"
    "- answer_quote is copied verbatim from best_url. If no passage answers, leave answer_quote and best_url empty "
    "and set directness none, completeness missing.\n"
    "- completeness=complete only when a buyer would need nothing else to act on the answer (for a price question: "
    "the price or pricing model; for a how-to-hire question: the steps and the contact route).\n"
    "- recommended_structure is the outline of a good answer. Use only facts in facts_available (quoted from the "
    "site). Anything else goes in facts_to_supply. Never invent prices, timelines, clients, certifications, "
    "capabilities or case studies.\n"
    "- Do not claim the answer will appear in AI answers or search features.\n"
)


def site_question_headings(pages: Sequence[Any]) -> List[Dict[str, str]]:
    out, seen = [], set()
    for p in pages:
        url = str(_get(p, "url") or "")
        if _is_legal(url):
            continue
        heads = list(_get(p, "h2") or []) + list(_get(p, "h3") or [])
        heads += [str(_get(s, "heading_text") or "") for s in (_get(p, "sections") or [])]
        for h in heads:
            h = re.sub(r"\s+", " ", str(h or "")).strip()
            if h.endswith("?") and 12 <= len(h) <= 160 and not _LEGAL_Q_RE.search(h):
                k = _norm_text(h)
                if k not in seen:
                    seen.add(k)
                    out.append({"question": h, "url": url})
    return out[:6]


def _candidates(question: str, pages: Sequence[Any], corpus: _Corpus, k: int = CANDIDATE_PAGES) -> List[Any]:
    qt = {w for w in _tokens(question) if len(w) > 3}
    scored = []
    for p in pages:
        u = str(_get(p, "url") or "")
        if _is_legal(u) or int(_get(p, "status_code") or 200) >= 400:
            continue
        txt = set(corpus.by_url.get(norm_url(u), "").split())
        head = _tokens(" ".join([str(_get(p, "title") or "")] + list(_get(p, "h1") or [])))
        scored.append((len(qt & txt) + 2 * len(qt & head), u, p))
    scored.sort(key=lambda x: (-x[0], len(x[1])))
    return [p for _, _, p in scored[:k]]


def _verdict(e: Dict[str, Any]) -> str:
    if not e.get("answer_quote"):
        return "unanswered"
    if (e["directness"] == "direct" and e["completeness"] == "complete" and e["evidence"] == "supported"
            and e.get("correctness") != "conflicting" and len(_norm_text(e["answer_quote"])) >= 25):
        return "answered"
    return "partial"


def validate_eval(raw: Dict[str, Any], question: Dict[str, Any], cand_urls: Dict[str, str], corpus: _Corpus,
                  removed: List[str]) -> Dict[str, Any]:
    best = str(raw.get("best_url") or "")
    nb = norm_url(best)
    quote = _txt(raw.get("answer_quote"), 600)
    url = cand_urls.get(nb, "")
    verified = bool(url and quote and quote_in_page(quote, corpus.by_url.get(nb, "")))
    if quote and not verified:
        removed.append(f"unverified answer quote: {quote[:80]}")
    e = {
        "question": question["question"],
        "intent": question.get("intent", "informational"),
        "basis": question.get("basis", ""),
        "source": question.get("source", ""),
        "topic": question.get("topic", ""),
        "best_url": url if verified else "",
        "answer_quote": quote if verified else "",
        "directness": _enum(raw.get("directness"), ("direct", "indirect", "none"), "none") if verified else "none",
        "completeness": _enum(raw.get("completeness"), ("complete", "partial", "missing"), "missing") if verified else "missing",
        "specificity": _enum(raw.get("specificity"), ("specific", "generic", "none"), "none") if verified else "none",
        "evidence": _enum(raw.get("evidence"), ("supported", "unsupported", "none"), "none") if verified else "none",
        "buyer_usefulness": _enum(raw.get("buyer_usefulness"), ("high", "medium", "low"), "low") if verified else "low",
        "correctness": _enum(raw.get("correctness"), ("consistent", "conflicting", "unverifiable"), "unverifiable"),
        "extractable": bool(raw.get("extractable")) and verified,
        "entity_clear": bool(raw.get("entity_clear")) and verified,
        "missing_elements": [_txt(x, 120) for x in (raw.get("missing_elements") or [])[:6] if x],
        "gap": _txt(raw.get("gap"), 400),
        "recommended_action": guard_facts(scrub_unmeasured(_txt(raw.get("recommended_action"), 400), live_measured=False, removed=removed), corpus.site, removed),
    }
    facts = []
    for f in (raw.get("facts_available") or [])[:8]:
        if isinstance(f, dict) and (u := corpus.verify(str(f.get("quote") or ""), str(f.get("url") or ""))):
            facts.append({"fact": _txt(f.get("fact"), 200), "quote": _txt(f.get("quote"), 300), "url": u})
    e["facts_available"] = facts
    e["recommended_structure"] = [guard_facts(scrub_unmeasured(_txt(x, 240), live_measured=False, removed=removed), corpus.site, removed)
                                  for x in (raw.get("recommended_structure") or [])[:7] if x]
    e["facts_to_supply"] = [_txt(x, 160) for x in (raw.get("facts_to_supply") or [])[:6] if x]
    e["verification"] = _txt(raw.get("verification"), 300)
    e["verdict"] = _verdict(e)
    if e["verdict"] == "unanswered" and not e["gap"]:
        e["gap"] = "No crawled page answers this question."
    return e


VERIFY_SCHEMA = (
    '{"checks":[{"id":"string (copy the input id)","answers_the_question":true,"complete_for_buyer":true,'
    '"quote_says_it":true,"reason":"string (one sentence; required when any check is false)"}]}'
)

_VERIFY_RULES = (
    "You are an independent, sceptical verifier. Another analyst claims each quote fully answers its question. "
    "For each item decide, using only the page text given:\n"
    "- answers_the_question: the quote responds to what was actually asked, not just the same topic or keywords.\n"
    "- complete_for_buyer: a buyer would need nothing else to act on it (a price question needs a price or pricing "
    "model; a how-to-start question needs the steps or contact route; a who-is-it-for question names the audience).\n"
    "- quote_says_it: the quote itself states the answer; do not credit what the page implies elsewhere.\n"
    "When in doubt, answer false. Output one JSON object only."
)

_FACET_INTENT = (
    (r"pric|packag|commercial|cost", "commercial"),
    (r"purchase|conversion|onboard|buy|contact", "transactional"),
    (r"compet|alternativ|differen|moat|versus|vs", "comparison"),
    (r"trust|secur|complian|proof|case stud|roi|review", "trust"),
)


def sandbox_questions_from(records: Sequence[Any], core: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The 100-question sandbox questions, normalised into the strict set (legal and duplicates removed)."""
    seen = [_tokens(q["question"]) for q in core]
    out: List[Dict[str, Any]] = []
    for r in list(records or [])[:MAX_SANDBOX_QUESTIONS]:
        text = re.sub(r"\s+", " ", str(_get(r, "generated_question") or _get(r, "question") or "")).strip()
        if len(text) < 10 or _LEGAL_Q_RE.search(text) or re.search(r"\b(privacy|personal (?:data|information)|cookie)", text, re.I):
            continue
        if not text.endswith("?"):
            text += "?"
        toks = _tokens(text)
        if any(len(toks & t) / max(1, len(toks | t)) >= 0.8 for t in seen):
            continue
        seen.append(toks)
        facet = str(_get(r, "facet") or "Other")
        intent = next((i for rx, i in _FACET_INTENT if re.search(rx, facet, re.I)), "informational")
        hint = str(_get(r, "evidence_url") or _get(r, "source_url") or "")
        out.append({"question": text, "intent": intent, "source": "100-question sandbox", "topic": facet,
                    "basis": _txt(_get(r, "buyer_intent"), 200), "hint_url": "" if _is_legal(hint) else hint,
                    "sandbox_id": str(_get(r, "question_id") or "")})
    return out


def _group(evals: Sequence[Dict[str, Any]], key: str) -> List[Tuple[str, List[Dict[str, Any]]]]:
    g: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for e in evals:
        g[e.get(key) or "Other"].append(e)
    return sorted(g.items(), key=lambda kv: (kv[0] != "Core buyer questions", kv[0]))


def build_mapping(evals: Sequence[Dict[str, Any]]) -> List[Dict[str, str]]:
    rows = []
    for e in evals:
        if e["verdict"] == "answered":
            gap = "None found: direct, complete and supported."
        elif e["verdict"] == "partial":
            bits = []
            if e["directness"] != "direct":
                bits.append("not answered directly")
            if e["completeness"] != "complete":
                bits.append("incomplete" + (f" (missing: {', '.join(e['missing_elements'][:3])})" if e["missing_elements"] else ""))
            if e["evidence"] != "supported":
                bits.append("no supporting evidence")
            gap = "; ".join(bits) or e["gap"]
        else:
            gap = e["gap"] or "No page answers it."
        rows.append({"question": e["question"], "current_page": _path(e["best_url"]) if e["best_url"] else "—",
                     "verdict": e["verdict"], "gap": gap,
                     "action": e["recommended_action"] or ("Keep; re-check after content changes." if e["verdict"] == "answered" else "")})
    return rows


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

async def build_geo_aeo_intelligence(
    *,
    model_router: Any,
    pages: Sequence[Any],
    website_url: str,
    brief: Dict[str, Any],
    site_facts: Optional[Dict[str, Any]] = None,
    blackboard_state: Optional[Dict[str, Any]] = None,
    agent_readiness: Any = None,
    geo_readiness: Any = None,
    competitors: Sequence[str] = (),
    run_geo: bool = True,
    run_aeo: bool = True,
    sandbox_questions: Optional[Sequence[Any]] = None,
    model_tier: str = "reasoning_model",
    search_console: Optional[Dict[str, Any]] = None,
    ai_search_surfaces: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    site_facts = site_facts or {}
    bb = blackboard_state or {}
    pages = [p for p in (pages or []) if _get(p, "url")]
    corpus = _Corpus(pages)
    brand = str(brief.get("name") or "") or _host(website_url)
    services = [str(x) for x in (brief.get("offerings") or [])][:12]
    removed: List[str] = []
    sem = asyncio.Semaphore(MAX_CONCURRENT)

    live = build_live_tests(bb.get("geo_benchmark_report"), pages, website_url, brand, services, competitors)
    live_measured = live["state"] == "measured"
    brief_small = {k: brief.get(k) for k in ("name", "business_model", "offerings", "audience", "market",
                                             "value_proposition", "primary_conversion", "unknowns") if brief.get(k)}

    async def call(capability: str, role: str, contract: str, schema: str, grounding: Any, key: str) -> Dict[str, Any]:
        for tier in (model_tier, "fast_slm"):
            try:
                async with sem:
                    raw = await _call(model_router, capability=capability, role=role, contract=contract, schema=schema,
                                      site_facts=site_facts, max_tokens=CALL_MAX_TOKENS,
                                      grounding=json.dumps(grounding, ensure_ascii=False), model_tier=tier)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[GeoAeoIntel] %s call failed on %s: %s", key, tier, exc)
                raw = {}
            if raw.get(key):
                return raw
        return {}

    out: Dict[str, Any] = {"version": GEO_AEO_VERSION, "live": live}

    # ---------------- GEO ----------------
    if run_geo:
        geo: Dict[str, Any] = {
            "entity_names": entity_names(pages, brief, website_url),
            "source_authority": source_authority(pages, website_url, bb.get("external_authority")),
            "crawler_access": crawler_access(agent_readiness, _get(geo_readiness, "crawler_policy_matrix"), pages),
        }
        gp = _geo_pages(pages, website_url)
        digests = [page_digest(p) for p in gp]
        contract = (
            f"WEBSITE: {website_url}\nBUSINESS BRIEF: {json.dumps(brief_small, ensure_ascii=False)}\n"
            f"NAMES USED FOR THE BUSINESS (measured): {json.dumps(geo['entity_names']['variants'][:5], ensure_ascii=False)}\n"
            f"PAGE DIGESTS: {json.dumps(digests, ensure_ascii=False)}\n\n"
            "Audit whether an AI system can understand, trust, extract and accurately cite this business's information. "
            "Produce entity understanding, claim verification, passage quality and source differentiation.\n"
            + _GEO_RULES + "Output one JSON object only."
        )
        raw = await call("geo_analysis", "Senior GEO (Generative Engine) Auditor", contract, GEO_SCHEMA, digests, "passages") if digests else {}
        if raw:
            geo.update(validate_geo(raw, corpus, removed, live_measured))
            geo["status"] = "analysed"
        else:
            geo["status"] = "ai_unavailable" if digests else "no_pages"
        geo["pages_analysed"] = [_path(_get(p, "url")) for p in gp]
        out["geo"] = geo

    # ---------------- AEO ----------------
    if run_aeo:
        heads = site_question_headings(pages)
        gsc = search_console or {"status": "NOT_CONNECTED", "reason": "Search Console was not checked.", "questions": []}
        gsc_qs = [q for q in gsc.get("questions") or [] if q.get("question")][:MAX_QUESTIONS // 2]
        page_list = [{"url": _get(p, "url"), "title": (_get(p, "title") or "")[:80],
                      "h1": (list(_get(p, "h1") or [""]) or [""])[0][:80]} for p in pages if not _is_legal(_get(p, "url"))][:30]
        q_contract = (
            f"WEBSITE: {website_url}\nBUSINESS BRIEF: {json.dumps(brief_small, ensure_ascii=False)}\n"
            f"CRAWLED PAGES: {json.dumps(page_list, ensure_ascii=False)}\n"
            f"QUESTIONS THE SITE ALREADY ASKS (headings): {json.dumps([h['question'] for h in heads], ensure_ascii=False)}\n"
            f"REAL SEARCHES ALREADY INCLUDED (Search Console): {json.dumps([q['question'] for q in gsc_qs], ensure_ascii=False)}\n\n"
            f"List the {max(4, MAX_QUESTIONS - len(heads) - len(gsc_qs))} most important questions a real buyer of THIS business asks before "
            "buying: what it does, who it is for, each main offering, price or pricing model, process and timeline, "
            "proof and trust, comparison with alternatives, and how to start. Tie each to an offering or page. "
            "Do not ask about privacy, cookies or legal terms. Do not invent offerings.\nOutput one JSON object only."
        )
        qraw = await call("content_intelligence", "Buyer Research Analyst", q_contract, QUESTION_SCHEMA,
                          {"brief": brief_small, "pages": page_list}, "questions")
        questions: List[Dict[str, Any]] = []
        seen = set()
        for h in heads:
            k = _norm_text(h["question"])
            seen.add(k)
            questions.append({"question": h["question"], "intent": "informational", "source": "site heading",
                              "topic": "Core buyer questions", "basis": f"heading on {_path(h['url'])}",
                              "hint_url": h["url"]})
        for q in gsc_qs:
            k = _norm_text(q["question"])
            if not k or k in seen or _LEGAL_Q_RE.search(q["question"]):
                continue
            seen.add(k)
            questions.append({"question": q["question"][:200],
                              "intent": "informational" if q.get("question_form") else "commercial",
                              "source": "search console", "topic": "Real searches (Search Console)",
                              "basis": f"{q.get('impressions') or 0} impressions, {q.get('clicks') or 0} clicks in 28 days"})
        n_gsc = sum(1 for q in questions if q["source"] == "search console")
        for q in (qraw.get("questions") or []):
            if not isinstance(q, dict) or len(questions) >= MAX_QUESTIONS:
                continue
            text = _txt(q.get("question"), 200)
            k = _norm_text(text)
            if not text or k in seen or _LEGAL_Q_RE.search(text):
                continue
            seen.add(k)
            questions.append({"question": text, "intent": _enum(q.get("intent"), ("informational", "commercial", "transactional",
                                                                                   "comparison", "trust", "navigational"), "informational"),
                              "source": "buyer model", "topic": "Core buyer questions", "basis": _txt(q.get("basis"), 160),
                              "why": _txt(q.get("why_buyers_ask"), 200)})
        n_core = len(questions)
        questions += sandbox_questions_from(sandbox_questions or [], questions)
        evals: List[Dict[str, Any]] = []
        page_by = {norm_url(_get(p, "url")): p for p in pages}

        def cands_for(q: Dict[str, Any]) -> List[Any]:
            cs = _candidates(q["question"], pages, corpus, k=3)
            hint = page_by.get(norm_url(q.get("hint_url") or "")) if q.get("hint_url") else None
            if hint is not None and all(norm_url(_get(c, "url")) != norm_url(_get(hint, "url")) for c in cs):
                cs = [hint] + cs[:2]
            return cs

        async def eval_batch(batch: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            cands: Dict[str, Any] = {}
            per_q = {}
            for q in batch:
                cs = cands_for(q)
                per_q[q["question"]] = [str(_get(p, "url")) for p in cs]
                for p in cs:
                    if len(cands) < MAX_DIGESTS_PER_CALL or norm_url(_get(p, "url")) in cands:
                        cands.setdefault(norm_url(_get(p, "url")), p)
            for q in batch:
                per_q[q["question"]] = [u for u in per_q[q["question"]] if norm_url(u) in cands]
            digests = [page_digest(p) for p in cands.values()]
            contract = (
                f"WEBSITE: {website_url}\nBUSINESS BRIEF: {json.dumps(brief_small, ensure_ascii=False)}\n"
                f"QUESTIONS (with candidate urls): {json.dumps([{'question': q['question'], 'intent': q['intent'], 'candidate_urls': per_q[q['question']]} for q in batch], ensure_ascii=False)}\n"
                f"CANDIDATE PAGE DIGESTS: {json.dumps(digests, ensure_ascii=False)}\n\n"
                "For each question, find the passage that answers it (if any) and evaluate the answer as a buyer would: "
                "directness, completeness, specificity, evidence, buyer usefulness, correctness against other pages, "
                "extractability (understandable when quoted alone) and entity clarity (names the business/service). "
                "Then give the gap, the action, and a recommended answer structure.\n" + _AEO_RULES +
                "Output one JSON object only."
            )
            raw = await call("content_intelligence", "Senior AEO (Answer Engine) Auditor", contract, EVAL_SCHEMA,
                             digests, "evaluations")
            by_q = {_norm_text(r.get("question")): r for r in (raw.get("evaluations") or []) if isinstance(r, dict)}
            cand_urls = {norm_url(u): str(u) for u in (str(_get(p, "url")) for p in cands.values())}
            res = []
            for q in batch:
                r = by_q.get(_norm_text(q["question"]))
                if r is None:
                    res.append({"question": q["question"], "intent": q["intent"], "basis": q.get("basis", ""),
                                "source": q.get("source", ""), "topic": q.get("topic", ""),
                                "verdict": "not_evaluated", "best_url": "", "answer_quote": "",
                                "gap": "The model did not return an evaluation for this question."})
                else:
                    res.append(validate_eval(r, q, cand_urls, corpus, removed))
            return res

        def batches_of(qs: List[Dict[str, Any]], size: int) -> List[List[Dict[str, Any]]]:
            # Questions that share their best candidate page go together, so digests are shared.
            keyed = sorted(qs, key=lambda q: (q.get("source") == "100-question sandbox",
                                              norm_url(_get((cands_for(q) or [{}])[0], "url") or "")))
            return [keyed[i:i + size] for i in range(0, len(keyed), size)]

        if questions:
            for chunk in await asyncio.gather(*[eval_batch(b) for b in batches_of(questions, QUESTIONS_PER_CALL)]):
                evals.extend(chunk)
            # One retry, in small batches, for questions the model skipped.
            missing = [e for e in evals if e.get("verdict") == "not_evaluated"]
            if missing:
                qmap = {_norm_text(q["question"]): q for q in questions}
                retry_qs = [qmap[_norm_text(e["question"])] for e in missing if _norm_text(e["question"]) in qmap]
                redo = {}
                for chunk in await asyncio.gather(*[eval_batch(b) for b in batches_of(retry_qs, 2)]):
                    for e in chunk:
                        redo[_norm_text(e["question"])] = e
                evals = [redo.get(_norm_text(e["question"]), e) if e.get("verdict") == "not_evaluated" else e for e in evals]

            # Independent verification: every "answered" verdict must be confirmed by a second, sceptical
            # check against the page text, otherwise it is counted as partial.
            answered = [e for e in evals if e.get("verdict") == "answered"]

            async def verify(batch: List[Tuple[str, Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
                pages_needed = {norm_url(e["best_url"]): page_by.get(norm_url(e["best_url"])) for _, e in batch}
                digests = [page_digest(p) for p in pages_needed.values() if p is not None]
                items = [{"id": i, "question": e["question"], "url": e["best_url"], "quote": e["answer_quote"]} for i, e in batch]
                contract = (f"ITEMS: {json.dumps(items, ensure_ascii=False)}\nPAGE TEXT: {json.dumps(digests, ensure_ascii=False)}\n\n"
                            + _VERIFY_RULES)
                raw = await call("fix_verification", "Independent Answer Verifier", contract, VERIFY_SCHEMA,
                                 {"items": items, "pages": digests}, "checks")
                return {str(c.get("id")): c for c in (raw.get("checks") or []) if isinstance(c, dict)}

            tagged = [(f"A{i}", e) for i, e in enumerate(answered)]
            checks: Dict[str, Dict[str, Any]] = {}
            for res in await asyncio.gather(*[verify(tagged[i:i + VERIFY_PER_CALL]) for i in range(0, len(tagged), VERIFY_PER_CALL)]):
                checks.update(res)
            for tid, e in tagged:
                c = checks.get(tid)
                if c is None:
                    e["independent_check"] = "unavailable"
                    e["verdict"] = "partial"
                    e["gap"] = "Not counted as answered: the independent check did not complete."
                elif c.get("answers_the_question") is True and c.get("complete_for_buyer") is True and c.get("quote_says_it") is True:
                    e["independent_check"] = "confirmed"
                else:
                    e["independent_check"] = "rejected"
                    e["verdict"] = "partial"
                    if c.get("complete_for_buyer") is not True:
                        e["completeness"] = "partial"
                    if c.get("answers_the_question") is not True:
                        e["directness"] = "indirect"
                    e["gap"] = "Independent check: " + (_txt(c.get("reason"), 300) or "the quote does not fully answer the question.")
        # Live results for the same questions (verbatim match only).
        by_q_live: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for t in live["tests"]:
            by_q_live[_norm_text(t["question"])].append(t)
        for e in evals:
            tests = by_q_live.get(_norm_text(e["question"]), [])
            e["live"] = [{"engine": t["engine"], "status": t["status"], "cited_page": t.get("cited_page", "")} for t in tests]
        judged = [e for e in evals if e.get("verdict") in ("answered", "partial", "unanswered")]
        counts = Counter(e["verdict"] for e in judged)
        out["aeo"] = {
            "status": "analysed" if judged else ("ai_unavailable" if questions or qraw == {} else "no_questions"),
            "questions_total": len(judged),
            "answered": counts.get("answered", 0),
            "partial": counts.get("partial", 0),
            "unanswered": counts.get("unanswered", 0),
            "not_evaluated": sum(1 for e in evals if e.get("verdict") == "not_evaluated"),
            "evaluations": evals,
            "mapping": build_mapping(judged),
            "question_sources": {"site headings phrased as questions": len(heads),
                                 "Search Console (real searches)": n_gsc if gsc.get("status") == "MEASURED" else "not connected",
                                 "buyer model (from the business brief and crawled pages)": n_core - len(heads) - n_gsc,
                                 "100-question sandbox (after removing legal questions and duplicates)": len(questions) - n_core},
            "by_topic": [{"topic": t, "total": len(es), "answered": sum(1 for e in es if e["verdict"] == "answered"),
                          "partial": sum(1 for e in es if e["verdict"] == "partial"),
                          "unanswered": sum(1 for e in es if e["verdict"] == "unanswered")}
                         for t, es in _group(judged, "topic")],
            "search_console": {"status": gsc.get("status"), "reason": gsc.get("reason"), "questions_used": n_gsc,
                               "queries_available": gsc.get("queries_available")},
            "independent_check": dict(Counter(e.get("independent_check") for e in evals if e.get("independent_check"))),
            "denominator_note": (f"All AEO counts in this section use one set of {len(judged)} buyer questions. "
                                 "Answered = a quote verified on the page that answers directly, completely and with support, "
                                 "confirmed by a second independent check. "
                                 "Partial answers and keyword matches are not counted as answered. Legal and "
                                 "privacy pages are excluded."),
        }

    if ai_search_surfaces is not None:
        out["ai_search_surfaces"] = ai_search_surfaces
    out["integrity"] = {"removed_unsupported_items": len(removed), "examples": removed[:12]}
    logger.info("[GeoAeoIntel] live=%s geo=%s aeo=%s removed=%d", live["state"],
                (out.get("geo") or {}).get("status"), (out.get("aeo") or {}).get("status"), len(removed))
    return out
