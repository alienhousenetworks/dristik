"""Dristik's own backlink verifier: an independent check of links, beside the provider.

DataForSEO tells us a page links to a site. This module visits that page itself and records what
it finds, as ``DRISTIK_OBSERVED`` evidence in the warehouse (``scope='dristik'``):

* ``live``      the page loads and still links to the target (anchor text and ``rel`` recorded);
* ``missing``   the page loads but the link is gone;
* ``broken``    the linking page returns 4xx/5xx;
* ``unreachable`` network/TLS failure (state recorded, nothing assumed about the link);
* ``robots_blocked`` / ``unsafe`` are skipped and *not* recorded as link facts.

Other links to the target on the same page are recorded too, so the owned link graph grows from
pages Dristik already visits (bounded discovery; never a general web crawl).

Safety: every hop (including redirects) passes the SSRF guard, robots.txt is obeyed for our user
agent, requests are rate-limited, only HTML up to 2 MB is read.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urljoin, urlparse

import httpx

from app.core.security.ssrf import is_safe_url
from app.crawl.rate_limit import AdaptiveRateLimiter
from app.crawl.robots import evaluate_robots
from app.research import warehouse

logger = logging.getLogger(__name__)

USER_AGENT = "DristikLinkVerifier/1.0 (+https://dristik.ai/bot)"
ROBOTS_AGENT = "DristikLinkVerifier"
SOURCE = "dristik_link_verifier"
MAX_BYTES = 2_000_000
MAX_REDIRECTS = 5
DEFAULT_LIMIT = 100
CONCURRENCY = 5


def _norm(url: str) -> str:
    p = urlparse(url.strip())
    hostname = (p.hostname or "").lower().removeprefix("www.")
    path = p.path.rstrip("/") or "/"
    return f"{hostname}{path}" + (f"?{p.query}" if p.query else "")


def extract_links(html: str, page_url: str, target_domain: str) -> List[Dict[str, Any]]:
    """Every <a href> on the page pointing at ``target_domain`` (or a subdomain of it)."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    out: List[Dict[str, Any]] = []
    seen = set()
    for a in soup.find_all("a", href=True):
        href = str(a.get("href") or "").strip()
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        url = urljoin(page_url, href).split("#", 1)[0]
        h = warehouse.host(url)
        if not (h == target_domain or h.endswith("." + target_domain)):
            continue
        rel_tokens = [str(t).lower() for t in (a.get("rel") or [])]
        key = (url, " ".join(rel_tokens))
        if key in seen:
            continue
        seen.add(key)
        out.append({"url": url, "anchor": " ".join(a.get_text(" ", strip=True).split())[:500],
                    "rel": " ".join(rel_tokens) or None,
                    "dofollow": not any(t in ("nofollow", "sponsored", "ugc") for t in rel_tokens)})
    return out


class _Fetcher:
    def __init__(self, client: httpx.AsyncClient, limiter: AdaptiveRateLimiter):
        self.client, self.limiter = client, limiter
        self._robots: Dict[str, Optional[str]] = {}
        self._robots_lock = asyncio.Lock()

    async def allowed(self, url: str) -> bool:
        p = urlparse(url)
        origin = f"{p.scheme}://{p.netloc}"
        async with self._robots_lock:
            if origin not in self._robots:
                txt: Optional[str] = ""
                ok, _ = await asyncio.to_thread(is_safe_url, origin + "/robots.txt")
                if ok:
                    try:
                        await self.limiter.wait()
                        r = await self.client.get(origin + "/robots.txt", follow_redirects=False)
                        txt = r.text if r.status_code == 200 else ""  # missing robots.txt = allowed
                    except Exception:
                        txt = ""
                self._robots[origin] = txt
        return evaluate_robots(self._robots[origin] or "", url, ROBOTS_AGENT).allowed

    async def get(self, url: str, *, html_only: bool = True, max_bytes: int = MAX_BYTES) -> Tuple[Optional[int], str, str]:
        """(status, final_url, text). Follows redirects manually so each hop is SSRF-checked. Other content
        types than HTML give an empty text unless ``html_only`` is off."""
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            ok, why = await asyncio.to_thread(is_safe_url, current)
            if not ok:
                raise PermissionError(why)
            await self.limiter.wait()
            started = asyncio.get_running_loop().time()
            async with self.client.stream("GET", current, follow_redirects=False) as r:
                self.limiter.report(r.status_code, asyncio.get_running_loop().time() - started, r.headers.get("retry-after"))
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    current = urljoin(current, r.headers["location"])
                    continue
                ctype = r.headers.get("content-type", "")
                if r.status_code >= 400 or (html_only and "html" not in ctype.lower()):
                    return r.status_code, current, ""
                body = bytearray()
                async for chunk in r.aiter_bytes():
                    body.extend(chunk)
                    if len(body) >= max_bytes:
                        break
                return r.status_code, current, body.decode(r.encoding or "utf-8", errors="replace")
        return None, current, ""


async def verify_edges(edges: Sequence[Dict[str, Any]], *, transport: Optional[httpx.AsyncBaseTransport] = None,
                       rps: float = 2.0) -> Dict[str, Any]:
    """Visit each edge's source page; return per-edge outcomes (also persisted to the warehouse)."""
    limiter = AdaptiveRateLimiter(start_rps=rps, max_rps=max(rps, 4.0), min_rps=0.5)
    sem = asyncio.Semaphore(CONCURRENCY)
    results: List[Dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=15.0, headers={"User-Agent": USER_AGENT}, transport=transport) as client:
        fetcher = _Fetcher(client, limiter)

        async def one(edge: Dict[str, Any]) -> Dict[str, Any]:
            src, dst, tdom = edge["source_url"], edge["target_url"], edge["target_domain"]
            async with sem:
                ok, why = await asyncio.to_thread(is_safe_url, src)
                if not ok:
                    return {**edge, "state": "unsafe", "reason": why}
                try:
                    if not await fetcher.allowed(src):
                        return {**edge, "state": "robots_blocked"}
                    status, final_url, html = await fetcher.get(src)
                except PermissionError as exc:
                    return {**edge, "state": "unsafe", "reason": str(exc)}
                except Exception as exc:
                    return {**edge, "state": "unreachable", "reason": type(exc).__name__}
            if status is None:
                return {**edge, "state": "unreachable", "reason": "too many redirects"}
            if status >= 400:
                return {**edge, "state": "broken", "http_status": status}
            links = extract_links(html, final_url, tdom) if html else []
            match = next((l for l in links if _norm(l["url"]) == _norm(dst)), None)
            return {**edge, "state": "live" if match else "missing", "http_status": status, "match": match,
                    "page_links": links}

        results = await asyncio.gather(*(one(e) for e in edges))
    _persist(results)
    counts: Dict[str, int] = {}
    for r in results:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    return {"checked": len(results), "counts": counts,
            "results": [{k: v for k, v in r.items() if k != "page_links"} for r in results]}


def _persist(results: Sequence[Dict[str, Any]]) -> None:
    at = datetime.now(timezone.utc).isoformat()
    scope, cls = warehouse.DRISTIK_SCOPE, warehouse.DRISTIK_OBSERVED
    with warehouse.connect() as conn:
        for r in results:
            if r["state"] in ("robots_blocked", "unsafe"):
                continue  # not a fact about the link
            match = r.get("match") or {}
            rows = [(r["target_url"], r["state"], match.get("anchor"), match.get("dofollow"), match.get("rel"))]
            for extra in r.get("page_links") or []:  # bounded discovery: other links to the target on this page
                if _norm(extra["url"]) != _norm(r["target_url"]):
                    rows.append((extra["url"], "live", extra["anchor"], extra["dofollow"], extra["rel"]))
            for target_url, state, anchor, dofollow, rel in rows:
                conn.execute(warehouse._LINK_UPSERT, (
                    scope, r["source_url"], target_url, warehouse.host(r["source_url"]), r["target_domain"], anchor,
                    None if dofollow is None else int(bool(dofollow)), None, None, None, None, None,
                    1 if state in ("missing", "broken") else 0, SOURCE, cls, state, r.get("http_status"), rel, at, at, at))
                warehouse.record_link_state(conn, scope=scope, source_url=r["source_url"], target_url=target_url,
                                            target_domain=r["target_domain"], state=state, http_status=r.get("http_status"),
                                            anchor=anchor, dofollow=dofollow, rel=rel, source=SOURCE, classification=cls,
                                            at=at)


def candidate_edges(org_id: str, domains: Sequence[str], *, limit: int = DEFAULT_LIMIT) -> List[Dict[str, Any]]:
    """Links to verify for these target domains: never-verified first, then least recently verified."""
    targets = [d for d in dict.fromkeys(warehouse.host(d) for d in domains) if d]
    if not targets:
        return []
    scopes = warehouse.readable_scopes(org_id)
    with warehouse.connect() as conn:
        rows = conn.all(
            f"SELECT source_url, target_url, target_domain, source_domain_rank, last_verified FROM link_edges "
            f"WHERE scope IN ({warehouse._in(scopes)}) AND target_domain IN ({warehouse._in(targets)})",
            (*scopes, *targets))
    best: Dict[tuple, Dict[str, Any]] = {}
    for r in rows:
        k = (r["source_url"], r["target_url"])
        prev = best.get(k)
        if prev is None or (r.get("last_verified") or "") > (prev.get("last_verified") or ""):
            best[k] = {**r, "source_domain_rank": r.get("source_domain_rank") or (prev or {}).get("source_domain_rank")}
    ordered = sorted(best.values(), key=lambda r: (r.get("last_verified") or "", -(r.get("source_domain_rank") or 0)))
    return [{"source_url": r["source_url"], "target_url": r["target_url"], "target_domain": r["target_domain"]}
            for r in ordered[:max(1, min(int(limit), 1000))]]


def verify_project(org_id: str, project: Dict[str, Any], *, limit: int = DEFAULT_LIMIT,
                   include_competitors: bool = False) -> Dict[str, Any]:
    domains = [d["hostname"] for d in project.get("domains") or []] or [project["primary_domain"]]
    if include_competitors:
        domains += [c["hostname"] for c in project.get("competitors") or []]
    edges = candidate_edges(org_id, domains, limit=limit)
    if not edges:
        return {"status": "NOT_MEASURED", "checked": 0,
                "reason": "No known links to verify yet. Open Backlinks to collect links first."}
    out = asyncio.run(verify_edges(edges))
    return {"status": "OBSERVED", **out}


def verify_all_projects(per_project: int = 50) -> int:
    """Daily job: re-verify the stalest links of every active project (no provider spend)."""
    from app.workspace.store import get_registry

    total = 0
    for project in get_registry().all_active_projects(limit=500):
        try:
            total += verify_project(project["org_id"], project, limit=per_project)["checked"]
        except Exception as exc:  # one project must not stop the others
            logger.warning("Link verification failed for %s: %s", project.get("project_id"), type(exc).__name__)
    return total
