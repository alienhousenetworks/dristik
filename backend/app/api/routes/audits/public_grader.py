"""Public grader routes.

The scan is unauthenticated, rate-limited, and cached. It returns a bounded
preliminary assessment, not a live AI visibility score.
"""
from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from typing import Any
from weakref import WeakValueDictionary

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from app.orchestration.public_grader import PublicGradeResult, normalize_public_domain, run_public_grade

router = APIRouter(prefix="/public", tags=["Public Grader"])

_WINDOW_SECONDS = 60.0
_MAX_REQUESTS = 8
_CACHE_TTL_SECONDS = 600.0
_CACHE_LIMIT = 200
_HITS_LIMIT = 10_000
_hits: dict[str, list[float]] = defaultdict(list)
_cache: dict[str, tuple[float, PublicGradeResult]] = {}
# A lock nobody holds or waits for disappears.
_domain_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


class PublicGradeRequest(BaseModel):
    domain: str = Field(..., description="Public domain or homepage URL")


def _client_key(request: Request) -> str:
    """Quota key: the client IP, trusting only TRUSTED_PROXY_HOPS proxies (see core.security.client_ip)."""
    from app.core.security.client_ip import client_ip

    return client_ip(request)


def enforce_grade_quota(client_key: str, now: float | None = None) -> None:
    moment = time.monotonic() if now is None else now
    if len(_hits) > _HITS_LIMIT:
        for key in [k for k, stamps in _hits.items() if not stamps or moment - stamps[-1] >= _WINDOW_SECONDS]:
            del _hits[key]
    recent = [stamp for stamp in _hits[client_key] if moment - stamp < _WINDOW_SECONDS]
    if len(recent) >= _MAX_REQUESTS:
        _hits[client_key] = recent
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Public grader quota reached. Try again in a minute.",
        )
    recent.append(moment)
    _hits[client_key] = recent


def reset_public_grader_limits() -> None:
    _hits.clear()
    _cache.clear()
    _domain_locks.clear()


async def _grade(domain: str) -> PublicGradeResult:
    try:
        clean = normalize_public_domain(domain)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    cached = _cache.get(clean)
    if cached and time.monotonic() - cached[0] < _CACHE_TTL_SECONDS:
        return cached[1]
    lock = _domain_locks.get(clean)
    if lock is None:
        lock = _domain_locks[clean] = asyncio.Lock()
    async with lock:
        cached = _cache.get(clean)
        if cached and time.monotonic() - cached[0] < _CACHE_TTL_SECONDS:
            return cached[1]
        try:
            result = await run_public_grade(clean)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        if len(_cache) >= _CACHE_LIMIT:
            oldest = min(_cache, key=lambda key: _cache[key][0])
            _cache.pop(oldest, None)
        _cache[clean] = (time.monotonic(), result)
        return result


@router.post("/grade", response_model=PublicGradeResult)
async def grade_public_website(req: PublicGradeRequest, request: Request):
    """Bounded homepage assessment. Live AI visibility is not measured."""
    enforce_grade_quota(_client_key(request))
    if not req.domain.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Domain is required.")
    return await _grade(req.domain)


@router.get("/grade", response_model=PublicGradeResult)
async def get_grade_public_website(request: Request, domain: str = Query(..., description="Public domain or homepage URL")):
    enforce_grade_quota(_client_key(request))
    if not domain.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Domain is required.")
    return await _grade(domain)


@router.get("/grade/{domain_slug}", response_model=PublicGradeResult)
async def get_cached_grade_by_slug(domain_slug: str, request: Request):
    enforce_grade_quota(_client_key(request))
    return await _grade(domain_slug)


# --------------------------------------------------------------------------- persistent grader (v4)
class GraderRunRequest(BaseModel):
    domain: str = Field(..., min_length=3, max_length=300, description="Public domain or homepage URL")
    topic: str | None = Field(default=None, max_length=80,
                              description="Optional category in plain words, without the brand name")
    refresh: bool = False


@router.post("/grader/runs", status_code=status.HTTP_201_CREATED)
async def create_grader_run(req: GraderRunRequest, request: Request, background: BackgroundTasks):
    """Homepage checks now; the live AI check (unbranded prompts) runs in the background.

    Results are stored and shareable for 30 days. Limits: a short burst limit per address, a daily
    limit per address, a daily limit on live AI checks per address, and a platform-wide daily AI budget.
    """
    from app.grader.service import GraderQuotaExceeded, InvalidTopic, run_ai, start_grade

    key = _client_key(request)
    enforce_grade_quota(key)
    try:
        view, needs_run = await start_grade(req.domain, key, topic=req.topic, refresh=req.refresh)
    except InvalidTopic as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except GraderQuotaExceeded as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if needs_run:
        background.add_task(run_ai, view["grade_id"])
    return view


@router.get("/grader/runs/{grade_id}")
def get_grader_run(grade_id: str):
    """A stored grade (shareable). Expired or unknown ids return 404."""
    from app.grader.service import get_grade

    if not grade_id.startswith("gr_") or len(grade_id) > 40:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grade not found.")
    view = get_grade(grade_id)
    if view is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grade not found or expired.")
    return view


# --------------------------------------------------------------------------- public llms.txt generator
class PublicLlmsRequest(BaseModel):
    domain: str = Field(..., min_length=3, max_length=300, description="Public domain or homepage URL")
    max_pages: int = Field(default=12, ge=1, le=20, description="Maximum same-host pages to inspect")


async def _fetch_public_text(client: Any, url: str, max_bytes: int = 400_000) -> tuple[int, str, str]:
    """``client`` must come from safe_async_client, which checks the address of every redirect hop."""
    from app.crawl.response_limits import read_response_prefix

    try:
        async with client.stream("GET", url, follow_redirects=True) as resp:
            body, _cut = await read_response_prefix(resp, max_bytes)
            return resp.status_code, body.decode(resp.encoding or "utf-8", errors="replace"), str(resp.url)
    except Exception:
        return 0, "", url


def _extract_public_page(url: str, status_code: int, html: str) -> tuple[dict, list[str]]:
    from urllib.parse import urljoin, urlsplit
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html or "", "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    meta_desc = ""
    meta_tag = soup.find("meta", attrs={"name": lambda v: bool(v and v.lower() == "description")})
    if meta_tag and meta_tag.get("content"):
        meta_desc = str(meta_tag["content"]).strip()
    robots_meta = ""
    rm = soup.find("meta", attrs={"name": lambda v: bool(v and v.lower() == "robots")})
    if rm and rm.get("content"):
        robots_meta = str(rm["content"]).strip()
    canonical = ""
    can = soup.find("link", attrs={"rel": lambda v: bool(v and "canonical" in [x.lower() for x in (v if isinstance(v, list) else [v])])})
    if can and can.get("href"):
        canonical = urljoin(url, str(can["href"]).strip())
    h1s = [h.get_text(" ", strip=True) for h in soup.find_all("h1") if h.get_text(strip=True)]
    links: list[str] = []
    base_host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    for a in soup.find_all("a", href=True):
        href = urljoin(url, str(a["href"]).strip()).split("#", 1)[0]
        parts = urlsplit(href)
        if parts.scheme in ("http", "https") and (parts.hostname or "").lower().removeprefix("www.") == base_host:
            links.append(href)
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    body_text = soup.get_text(" ", strip=True)
    words = len(body_text.split())
    return (
        {
            "url": url,
            "final_url": url,
            "status_code": status_code,
            "title": title,
            "meta_description": meta_desc,
            "robots_meta": robots_meta,
            "canonical_url": canonical or None,
            "h1": h1s,
            "body_text": body_text[:8000],
            "word_count": words,
            "schema_types": [],
        },
        links,
    )


@router.post("/llms-txt")
async def generate_public_llms_txt(req: PublicLlmsRequest, request: Request):
    """Free rate-limited llms.txt generator over live homepage, robots.txt, sitemap.xml, and top internal pages."""
    import re
    from urllib.parse import urlsplit
    from app.core.security.safe_http import safe_async_client
    from app.ai_files import llms as llms_mod
    from app.agent_pages.service import url_key

    enforce_grade_quota(_client_key(request))
    try:
        clean = normalize_public_domain(req.domain)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    origin = f"https://{clean}"
    own_hosts = {clean.removeprefix("www.")}
    headers = {"User-Agent": "Mozilla/5.0 (compatible; DristikLlmsGenerator/1.0; +https://dristik.ai/llms-txt)"}
    async with safe_async_client(timeout=4.5, headers=headers) as client:
        home_status, home_html, home_final = await _fetch_public_text(client, origin + "/")
        if home_status == 0:
            raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Could not reach {origin}.")
        robots_status, robots_txt, _ = await _fetch_public_text(client, origin + "/robots.txt", max_bytes=80_000)
        sm_status, sm_xml, _ = await _fetch_public_text(client, origin + "/sitemap.xml", max_bytes=200_000)

        home_page, nav_links = _extract_public_page(home_final or origin + "/", home_status, home_html)
        sitemap_lastmod: dict[str, str] = {}
        candidate_urls: list[str] = []
        if sm_status == 200 and sm_xml:
            for loc in re.findall(r"<loc>\s*(https?://[^<\s]+)\s*</loc>", sm_xml, re.I)[:40]:
                h = (urlsplit(loc).hostname or "").lower().removeprefix("www.")
                if h in own_hosts:
                    candidate_urls.append(loc)
                    try:
                        sitemap_lastmod[url_key(loc).split("?")[0]] = ""
                    except ValueError:
                        pass
        for u in nav_links:
            if u not in candidate_urls:
                candidate_urls.append(u)

        seen_keys = {url_key(home_page["url"])}
        to_fetch: list[str] = []
        for u in candidate_urls:
            if len(to_fetch) >= req.max_pages - 1:
                break
            try:
                k = url_key(u)
            except ValueError:
                continue
            if k in seen_keys or "?" in u:
                continue
            seen_keys.add(k)
            to_fetch.append(u)

        fetched = await asyncio.gather(*[_fetch_public_text(client, u, max_bytes=200_000) for u in to_fetch])
        pages = [home_page]
        for target_u, (st, html, final_u) in zip(to_fetch, fetched):
            if st > 0:
                p, _ = _extract_public_page(final_u or target_u, st, html)
                pages.append(p)

    selection = llms_mod.select(
        pages,
        own_hosts=own_hosts,
        brand=None,
        sitemap_lastmod=sitemap_lastmod,
        citations={},
        overrides={},
        robots_txt=robots_txt if robots_status == 200 else None,
        max_links=50,
    )
    head = llms_mod.header(
        None,
        {"primary_domain": clean, "name": home_page.get("title") or clean},
        {"description": home_page.get("meta_description") or ""},
    )
    text = llms_mod.render_llms(head, selection["rows"])
    validation = llms_mod.validate(text, own_hosts, full=False)
    return {
        "domain": clean,
        "pages_scanned": len(pages),
        "included": selection["included"],
        "excluded": selection["excluded"],
        "llms_txt": text,
        "validation": validation,
        "rows": selection["rows"],
        "signals": selection["signals"],
    }
