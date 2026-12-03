"""Live AI visibility metrics beyond the base rates (remediation plan §4.5).

Mention, citation and recommendation rates come from ``visibility_metrics``;
this module adds the per-query audit log, share of voice, citation accuracy,
answer accuracy, citation persistence and query coverage.

Every rate here is computed from recorded live answers: query, intent, engine,
model, timestamp, answer, citations. Nothing is inferred from on-site readiness.
A metric whose inputs are missing stays ``None`` (unmeasured), never 0.

Metrics
-------
brand mention rate    answers mentioning the brand / successful answers
citation rate         answers citing the brand's domain / successful answers
share of voice        brand mentions / (brand + competitor mentions), same answers
citation accuracy     cited first-party URLs whose crawled page supports the answer /
                      cited first-party URLs that could be checked
answer accuracy       claims about the brand judged ACCURATE / claims judged
recommendation rate   recommendation-intent answers recommending the brand / such answers
citation persistence  (query, engine) pairs that mentioned the brand last run and
                      still do / pairs that mentioned it last run
query coverage        distinct queries with a brand mention on any engine / distinct queries

Competitor comparisons use the same answers to the same queries, so they are
equivalent by construction (§4.7).
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _pct(num: int, den: int) -> Optional[float]:
    return round(num / den * 100.0, 1) if den > 0 else None


def _host(url: str) -> str:
    try:
        host = urlparse(url if "://" in url else f"https://{url}").netloc.lower()
    except Exception:
        return ""
    return host[4:] if host.startswith("www.") else host


def _norm_url(url: str) -> str:
    try:
        parsed = urlparse(url)
    except Exception:
        return url
    path = parsed.path.rstrip("/") or "/"
    return f"{_host(url)}{path}"


_WORD = re.compile(r"[a-z0-9]{4,}")
_STOP = frozenset({
    "that", "this", "with", "from", "they", "their", "have", "will", "your", "about", "which", "when",
    "what", "also", "into", "more", "most", "such", "than", "then", "them", "these", "those", "were",
    "been", "being", "here", "there", "some", "other", "only", "very", "offers", "provides", "company",
})


def _tokens(text: str) -> set:
    return {w for w in _WORD.findall((text or "").lower()) if w not in _STOP}


def _brand_sentences(answer: str, brand: str) -> List[str]:
    brand_low = brand.lower()
    return [s for s in re.split(r"(?<=[.!?])\s+", answer or "") if brand_low and brand_low in s.lower()]


def page_supports_answer(answer: str, brand: str, page_text: str, threshold: float = 0.3) -> Optional[bool]:
    """Does the cited page contain what the answer says about the brand?

    Compares the content words of the answer's brand sentences with the page text.
    ``None`` when the answer makes no statement about the brand to check.
    """
    sentences = _brand_sentences(answer, brand)
    claim_tokens = set().union(*(_tokens(s) for s in sentences)) - _tokens(brand) if sentences else set()
    if not claim_tokens:
        return None
    page_tokens = _tokens(page_text)
    if not page_tokens:
        return None
    return len(claim_tokens & page_tokens) / len(claim_tokens) >= threshold


def _recommended(record: Any) -> bool:
    prominence = str(_get(record, "position_prominence", "") or "").upper()
    framing = str(_get(record, "sentiment_framing", "") or "").upper()
    return prominence == "PRIMARY_RECOMMENDATION" or (
        bool(_get(record, "brand_mentioned")) and framing == "ENDORSED"
    )


def build_query_log(evaluations: Iterable[Any], observatory_records: Iterable[Any]) -> List[Dict[str, Any]]:
    """One row per recorded live answer: the audit trail behind every rate."""
    obs = {(_get(r, "query_id"), _get(r, "engine_id"), _get(r, "timestamp")): r for r in observatory_records or []}
    rows: List[Dict[str, Any]] = []
    for ev in evaluations or []:
        if str(_get(ev, "status", "")) != "SUCCESS" or not _get(ev, "is_live", False):
            continue
        answer = str(_get(ev, "raw_response", "") or "")
        rec = obs.get((_get(ev, "query_id"), _get(ev, "engine_id"), _get(ev, "timestamp")))
        rows.append({
            "query_id": _get(ev, "query_id"),
            "query": _get(ev, "query_text"),
            "intent": _get(ev, "category"),
            "engine_id": _get(ev, "engine_id"),
            "engine": _get(ev, "engine_name"),
            "model": _get(ev, "model_version"),
            "timestamp": _get(ev, "timestamp"),
            "run_index": _get(ev, "run_index", 1),
            "answer": answer,
            "answer_sha256": hashlib.sha256(answer.encode("utf-8")).hexdigest() if answer else "",
            "citations": list(_get(ev, "citations") or []),
            "brand_mentioned": bool(_get(ev, "was_mentioned", False)),
            "brand_cited": bool(_get(ev, "was_first_party_cited", False)),
            "recommended": _recommended(rec) if rec is not None else None,
            "competitors_mentioned": list(_get(rec, "competitors_mentioned") or []) if rec is not None else [],
            "claim_accuracy": _get(rec, "claim_accuracy") if rec is not None else None,
        })
    return rows


def compute_live_visibility(
    query_log: List[Dict[str, Any]],
    *,
    brand: str,
    target_domain: str,
    competitors: Optional[List[str]] = None,
    page_text_by_url: Optional[Dict[str, str]] = None,
    previous_query_log: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    from app.geo.visibility_metrics import compute_visibility_metrics

    n = len(query_log)
    out: Dict[str, Any] = {
        "brand_mention_rate_pct": None,
        "citation_rate_pct": None,
        "share_of_voice_pct": None,
        "citation_accuracy_pct": None,
        "citations_checked": 0,
        "citation_checks": [],
        "answer_accuracy_pct": None,
        "recommendation_rate_pct": None,
        "citation_persistence_pct": None,
        "query_coverage_pct": None,
        "competitor_basis": None,
    }
    if n == 0:
        return out

    base = compute_visibility_metrics(
        [{**r, "brand_recommended": r.get("recommended")} if r.get("recommended") is not None else r for r in query_log]
    )
    out["brand_mention_rate_pct"] = base["mention_rate_pct"]
    out["citation_rate_pct"] = base["citation_rate_pct"]
    out["recommendation_rate_pct"] = base["recommendation_rate_pct"]
    out["recommendation_responses"] = base["recommendation_responses"]

    # Share of voice: same answers, same queries, brand vs each named competitor.
    comps = [c.strip().lower() for c in (competitors or []) if c and c.strip()]
    if comps:
        brand_hits = 0
        comp_hits = 0
        for r in query_log:
            text = (r.get("answer") or "").lower()
            brand_hits += 1 if r["brand_mentioned"] else 0
            comp_hits += sum(1 for c in comps if c in text)
        out["share_of_voice_pct"] = _pct(brand_hits, brand_hits + comp_hits)
        out["competitor_basis"] = (
            f"{len(comps)} competitor(s) counted in the same {n} answer(s) to the same queries."
        )

    # Answer accuracy: only claims that were actually judged.
    acc = [str(r.get("claim_accuracy") or "").upper() for r in query_log]
    acc = [a for a in acc if a in {"ACCURATE", "DISTORTED", "HALLUCINATED"}]
    if acc:
        out["answer_accuracy_pct"] = _pct(sum(1 for a in acc if a == "ACCURATE"), len(acc))

    # Query coverage.
    queries: Dict[str, bool] = {}
    for r in query_log:
        key = str(r.get("query_id") or r.get("query"))
        queries[key] = queries.get(key, False) or bool(r["brand_mentioned"])
    out["query_coverage_pct"] = _pct(sum(1 for v in queries.values() if v), len(queries))

    # Citation accuracy: each cited first-party URL is checked against its crawled page.
    target = _host(target_domain or "")
    pages = {_norm_url(u): t for u, t in (page_text_by_url or {}).items()}
    checks: List[Dict[str, Any]] = []
    for r in query_log:
        for url in r.get("citations") or []:
            if not target or not (_host(url) == target or _host(url).endswith("." + target)):
                continue
            page = pages.get(_norm_url(url))
            if page is None:
                checks.append({"url": url, "query": r.get("query"), "engine": r.get("engine"),
                               "supported": None, "reason": "cited page was not crawled"})
                continue
            verdict = page_supports_answer(r.get("answer") or "", brand, page)
            checks.append({"url": url, "query": r.get("query"), "engine": r.get("engine"), "supported": verdict,
                           "reason": "no statement about the brand to check" if verdict is None
                           else "page supports the answer" if verdict else "page does not contain the answer's claim"})
    decided = [c for c in checks if c["supported"] is not None]
    out["citation_checks"] = checks
    out["citations_checked"] = len(decided)
    if decided:
        out["citation_accuracy_pct"] = _pct(sum(1 for c in decided if c["supported"]), len(decided))

    # Persistence over time: needs a previous run of the same queries.
    if previous_query_log:
        before = {(str(p.get("query_id") or p.get("query")), p.get("engine_id")) for p in previous_query_log if p.get("brand_mentioned")}
        now = {(str(r.get("query_id") or r.get("query")), r.get("engine_id")) for r in query_log if r["brand_mentioned"]}
        asked_now = {(str(r.get("query_id") or r.get("query")), r.get("engine_id")) for r in query_log}
        comparable = before & asked_now
        if comparable:
            out["citation_persistence_pct"] = _pct(len(comparable & now), len(comparable))
    return out
