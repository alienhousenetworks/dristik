"""Source classification service: project context, corrections, enrichment and the review queue."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Tuple

from app.source_intel import classifier
from app.source_intel import store as sstore
from app.source_intel.domains import CATEGORIES

logger = logging.getLogger(__name__)

FetchFn = Callable[[str], Awaitable[Tuple[Optional[int], str, str]]]  # url -> (status, final_url, html)
PROFILE_TTL = timedelta(days=30)
ENRICH_LIMIT = 15


# ------------------------------------------------------------------------------ project context
def project_context(org_id: str, project: Dict[str, Any]) -> Dict[str, Any]:
    """Owned domains and competitor registry: the project's own lists plus manual ownership."""
    pid = project["project_id"]
    ov = sstore.overrides(org_id, pid)
    owned = [d["hostname"] for d in project.get("domains") or [] if d.get("hostname")] or [project.get("primary_domain") or ""]
    owned += [d for d, o in ov.items() if o["category"] == "OWNED"]
    comps = [{"hostname": c.get("hostname"), "name": c.get("name") or c.get("hostname")}
             for c in project.get("competitors") or [] if c.get("hostname")]
    comps += [{"hostname": d, "name": o.get("competitor_name") or d, "manual": True}
              for d, o in ov.items() if o["category"] == "COMPETITOR"]
    return {"owned": [classifier.normalize_domain(o) for o in owned if o], "competitors": comps, "overrides": ov}


def classify_domains(org_id: str, project: Dict[str, Any], domains: Iterable[str], *,
                     ctx: Optional[Dict[str, Any]] = None, actor: str = "system") -> Dict[str, Dict[str, Any]]:
    """Classify (deterministic steps) and persist; returns the stored classification per domain."""
    pid = project["project_id"]
    ctx = ctx or project_context(org_id, project)
    wanted = [d for d in dict.fromkeys(classifier.normalize_domain(x) for x in domains) if d]
    current = sstore.classes(org_id, pid, wanted)
    profs = sstore.profiles(wanted)
    out: Dict[str, Dict[str, Any]] = {}
    for d in wanted:
        res = classifier.classify(d, owned=ctx["owned"], competitors=ctx["competitors"],
                                  override=ctx["overrides"].get(d), profile=profs.get(d))
        prev = current.get(d)
        # Keep a stronger existing result (an AI result is not replaced by "UNKNOWN, not read yet").
        if prev and prev["method"] == "ai" and res["method"] in ("none", "fallback_other"):
            out[d] = prev
            continue
        if prev and (prev["category"], prev["method"], round(prev["confidence"], 2)) == (
                res["category"], res["method"], res["confidence"]) and prev.get("reason") == res["reason"]:
            out[d] = prev
            continue
        out[d] = sstore.save_class(org_id, pid, d, res, actor=actor)
    return out


def reclassify_all(org_id: str, project: Dict[str, Any], actor: str = "system") -> int:
    known = list(sstore.classes(org_id, project["project_id"]).keys())
    classify_domains(org_id, project, known, actor=actor)
    return len(known)


# ------------------------------------------------------------------------------ corrections
def correct(org_id: str, project: Dict[str, Any], domain: str, category: str, *, actor: str, note: str = "",
            competitor_name: str = "") -> Dict[str, Any]:
    category = category.upper()
    if category not in CATEGORIES:
        raise ValueError(f"Category must be one of {', '.join(CATEGORIES)}.")
    host = classifier.normalize_domain(domain)
    if not host:
        raise ValueError("A valid domain is required.")
    sstore.set_override(org_id, project["project_id"], host, category, actor=actor, note=note,
                        competitor_name=competitor_name)
    res = classify_domains(org_id, project, [host], actor=actor)[host]
    return sstore.mark_reviewed(org_id, project["project_id"], host, actor) or res


def remove_correction(org_id: str, project: Dict[str, Any], domain: str, *, actor: str) -> Dict[str, Any]:
    host = classifier.normalize_domain(domain)
    if not sstore.delete_override(org_id, project["project_id"], host):
        raise LookupError("No manual classification for this domain.")
    return classify_domains(org_id, project, [host], actor=actor)[host]


def confirm(org_id: str, project: Dict[str, Any], domain: str, *, actor: str) -> Dict[str, Any]:
    row = sstore.mark_reviewed(org_id, project["project_id"], classifier.normalize_domain(domain), actor)
    if row is None:
        raise LookupError("Domain has not been classified for this project.")
    return row


# ------------------------------------------------------------------------------ page profiles
def parse_profile(html: str, final_url: str, status: Optional[int]) -> Dict[str, Any]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html or "", "html.parser")

    def meta(*names: str) -> str:
        for n in names:
            tag = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
            if tag and tag.get("content"):
                return str(tag["content"]).strip()[:300]
        return ""

    types: List[str] = []
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(script.string or script.get_text() or "")
        except (ValueError, TypeError):
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                t = node.get("@type")
                for x in (t if isinstance(t, list) else [t]):
                    if isinstance(x, str) and x not in types:
                        types.append(x)
                stack.extend(v for k, v in node.items() if k in ("@graph", "publisher", "mainEntity", "itemListElement"))
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ")).strip()
    html_tag = soup.find("html")
    return {
        "status": "ok", "http_status": status, "final_url": final_url,
        "title": (soup.title.get_text(strip=True) if soup.title else "")[:300],
        "site_name": meta("og:site_name", "application-name"), "description": meta("og:description", "description"),
        "og_type": meta("og:type"), "generator": meta("generator"),
        "lang": (html_tag.get("lang") if html_tag else "") or "", "schema_types": types[:30], "text_sample": text[:4000],
    }


def default_fetch(**options: Any) -> Tuple[FetchFn, Callable[[], Awaitable[None]]]:
    """``options`` go to ``link_verifier._Fetcher.get`` (HTML pages only by default)."""
    import httpx

    from app.crawl.rate_limit import AdaptiveRateLimiter
    from app.research.link_verifier import USER_AGENT, _Fetcher

    client = httpx.AsyncClient(timeout=12.0, headers={"User-Agent": USER_AGENT})
    fetcher = _Fetcher(client, AdaptiveRateLimiter(start_rps=1.0, max_rps=3.0, min_rps=0.5))

    async def fetch(url: str) -> Tuple[Optional[int], str, str]:
        if not await fetcher.allowed(url):
            raise PermissionError("robots_blocked")
        return await fetcher.get(url, **options)

    return fetch, client.aclose


def _stale(profile: Optional[Dict[str, Any]]) -> bool:
    if not profile:
        return True
    try:
        at = datetime.fromisoformat(profile["fetched_at"])
    except (KeyError, ValueError):
        return True
    return datetime.now(timezone.utc) - at > PROFILE_TTL


async def enrich(org_id: str, project: Dict[str, Any], *, domains: Optional[Iterable[str]] = None,
                 limit: int = ENRICH_LIMIT, fetch_fn: Optional[FetchFn] = None,
                 ai_fn: Optional[classifier.AiFn] = None, actor: str = "system") -> Dict[str, Any]:
    """Steps 6-8 for domains the registries and lists could not decide: read the site, then AI."""
    pid = project["project_id"]
    current = sstore.classes(org_id, pid, domains) if domains is not None else sstore.classes(org_id, pid)
    pending = [d for d, c in current.items() if c["method"] in ("none", "fallback_other")][:limit]
    if not pending:
        return {"read": 0, "reclassified": 0, "ai": 0, "errors": []}
    profs = sstore.profiles(pending)
    close = None
    if fetch_fn is None:
        fetch_fn, close = default_fetch()
    errors: List[Dict[str, str]] = []
    read = 0
    try:
        for d in pending:
            if not _stale(profs.get(d)):
                continue
            try:
                status, final_url, html = await fetch_fn(f"https://{d}/")
                prof = parse_profile(html, final_url, status) if html else {
                    "status": "error", "http_status": status, "final_url": final_url, "error": f"HTTP {status}, no HTML"}
            except Exception as exc:  # noqa: BLE001 - recorded per domain
                prof = {"status": "error", "error": f"{type(exc).__name__}: {exc}"[:200]}
                errors.append({"domain": d, "error": prof["error"]})
            sstore.save_profile(d, prof)
            read += 1
    finally:
        if close:
            await close()
    ctx = project_context(org_id, project)
    after = classify_domains(org_id, project, pending, ctx=ctx, actor=actor)
    ai_count = 0
    if ai_fn is not None:
        profs = sstore.profiles(pending)
        for d in pending:
            if after[d]["method"] in ("none", "fallback_other"):
                res = await classifier.classify_with_ai(d, {**after[d], "evidence": after[d].get("evidence") or {}},
                                                        profs.get(d), ai_fn)
                if res["method"] == "ai":
                    after[d] = sstore.save_class(org_id, pid, d, res, actor="ai")
                    ai_count += 1
    changed = sum(1 for d in pending if after[d]["category"] != current[d]["category"])
    return {"read": read, "reclassified": changed, "ai": ai_count, "errors": errors}


# ------------------------------------------------------------------------------ review queue
def review_queue(org_id: str, project_id: str, citation_counts: Dict[str, int], limit: int = 200) -> List[Dict[str, Any]]:
    rows = [c for c in sstore.classes(org_id, project_id).values() if c["needs_review"]]
    rows.sort(key=lambda c: (-citation_counts.get(c["domain"], 0), c["confidence"], c["domain"]))
    return [{**c, "citations": citation_counts.get(c["domain"], 0)} for c in rows[:limit]]
