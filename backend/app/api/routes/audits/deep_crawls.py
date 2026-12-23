"""Tenant-scoped API for resumable deep-crawl jobs.

Quick Scan remains unchanged. The worker fetches raw HTML; a page whose HTML is an empty JavaScript
shell is rendered in headless Chromium (bounded per job), and its rendered facts and links are used.
"""
from __future__ import annotations

import asyncio
import logging
import os
import uuid
import xml.etree.ElementTree as ET
import zlib
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser
from weakref import WeakKeyDictionary

import httpx
from bs4 import BeautifulSoup
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field

from app.core.config import settings, data_path
from app.crawl.response_limits import read_response_prefix
from app.crawl_orchestration import DeepCrawlStore, is_public_http_target, is_same_origin, normalize_url
from app.identity.deps import get_current_user, require_permission
from app.identity.authorizer import UserIdentity

router = APIRouter(prefix="/deep-crawls", tags=["Deep Crawls"])


def _store() -> DeepCrawlStore:
    path = settings.AUTH_DATABASE_PATH or data_path("dristik.db")
    return DeepCrawlStore(path)


class DeepCrawlRequest(BaseModel):
    website_url: str = Field(min_length=8, max_length=2048)
    max_pages: int = Field(default=1000, ge=1, le=100000)
    max_depth: int = Field(default=8, ge=0, le=100)


CONCURRENCY = 6
MAX_SITEMAPS = 50
MAX_RENDERED_PER_JOB = int(os.getenv("DEEP_CRAWL_MAX_RENDERED", "500"))
RENDER_CONCURRENCY = 2
_render_budget: dict = {}          # job_id -> renders left
_render_sem: WeakKeyDictionary = WeakKeyDictionary()  # event loop -> semaphore
MAX_PAGE_BYTES = 8 * 1024 * 1024
MAX_SITEMAP_BYTES = 60 * 1024 * 1024
logger = logging.getLogger(__name__)


async def _get(client: httpx.AsyncClient, url: str, max_bytes: int, headers: Optional[dict] = None) -> httpx.Response:
    """GET that keeps at most ``max_bytes`` of the body, so a hostile page cannot fill the server's memory."""
    async with client.stream("GET", url, headers=headers) as resp:
        body, _cut = await read_response_prefix(resp, max_bytes)
        kept = [(k, v) for k, v in resp.headers.multi_items()
                if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")]
        return httpx.Response(resp.status_code, headers=kept, content=body, request=resp.request)


def _gunzip(content: bytes) -> bytes:
    """Decompress at most MAX_SITEMAP_BYTES (a small file can expand to gigabytes)."""
    return zlib.decompressobj(wbits=31).decompress(content, MAX_SITEMAP_BYTES)


def _needs_render(html: str, signals: dict) -> bool:
    from app.crawl.analyzers.dynamic_content import needs_js_render

    try:
        return needs_js_render(BeautifulSoup(html, "html.parser"), int(signals.get("word_count") or 0))
    except Exception:
        return False


async def _render(url: str) -> tuple:
    """(html, error) from headless Chromium; (None, reason) when no browser is available or rendering failed."""
    from app.crawl.browser import BrowserRenderService

    if not BrowserRenderService.is_available():
        return None, "browser_unavailable"
    loop = asyncio.get_running_loop()
    sem = _render_sem.setdefault(loop, asyncio.Semaphore(RENDER_CONCURRENCY))
    async with sem:
        html, status, _ttfb, _headers, err, _text, _perf = await BrowserRenderService.render_page(url)
    if not html or err or (status and status >= 400):
        return None, err or f"render_http_{status}"
    return html, None
_UA = "DristikBot/1.0 (+https://dristik.ai/bot)"


def _sitemap_entries(content: bytes) -> tuple:
    """(page entries [(url, lastmod)], nested sitemap URLs) from a sitemap or sitemap index."""
    root = ET.fromstring(content)
    kind = root.tag.rsplit("}", 1)[-1]
    pages, nested = [], []
    for node in root:
        if node.tag.rsplit("}", 1)[-1] not in ("url", "sitemap"):
            continue
        loc = lastmod = None
        for child in node:
            name = child.tag.rsplit("}", 1)[-1]
            if name == "loc" and child.text:
                loc = child.text.strip()
            elif name == "lastmod" and child.text:
                lastmod = child.text.strip()
        if loc:
            (nested if kind == "sitemapindex" else pages).append((loc, lastmod) if kind != "sitemapindex" else loc)
    return pages, nested


async def _discover_sitemaps(client: httpx.AsyncClient, store: DeepCrawlStore, job_id: str, org_id: str,
                             origin: str, robots_text: str) -> int:
    from app.crawl import site_index

    queue = [line.split(":", 1)[1].strip() for line in robots_text.splitlines() if line.lower().startswith("sitemap:")]
    queue.append(urljoin(origin, "/sitemap.xml"))
    seen, entries = set(), []
    while queue and len(seen) < MAX_SITEMAPS:
        sm = normalize_url(queue.pop(0))
        if not sm or sm in seen or not is_same_origin(sm, origin) or not await asyncio.to_thread(is_public_http_target, sm):
            continue
        seen.add(sm)
        try:
            resp = await _get(client, sm, MAX_SITEMAP_BYTES)
            if resp.status_code != 200:
                continue
            content = resp.content
            if sm.endswith(".gz") or content[:2] == b"\x1f\x8b":
                content = await asyncio.to_thread(_gunzip, content)
            pages, nested = await asyncio.to_thread(_sitemap_entries, content)
        except (httpx.HTTPError, ET.ParseError, ValueError, OSError, zlib.error):
            continue
        queue.extend(nested)
        for loc, lastmod in pages:
            n = normalize_url(loc)
            if n and is_same_origin(n, origin):
                entries.append((n, lastmod))
    with store._connect() as db:
        site_index.reset_sitemap_flags(db, org_id, origin)
        site_index.mark_sitemap(db, org_id, origin, entries)
    if entries:
        store.enqueue_discovered(job_id, org_id, [u for u, _ in entries], origin, 0)
    return len(entries)


def _same_origin_links(html: str, url: str, origin: str) -> list:
    links = []
    for anchor in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        normalized = normalize_url(anchor.get("href", ""), url)
        if normalized and is_same_origin(normalized, origin):
            links.append(normalized)
    return links


async def _crawl_one(client: httpx.AsyncClient, store: DeepCrawlStore, job_id: str, org_id: str, origin: str,
                     robots: RobotFileParser, item: dict) -> None:
    from app.crawl import site_index

    url = item["normalized_url"]
    if not await asyncio.to_thread(is_public_http_target, url):
        store.finish_url(job_id, org_id, url, "EXCLUDED", error_code="SSRF_TARGET_BLOCKED")
        return
    if not robots.can_fetch("DristikBot", url):
        store.finish_url(job_id, org_id, url, "EXCLUDED", error_code="ROBOTS_DISALLOW")
        return
    with store._connect() as db:
        cond = site_index.conditional_headers(db, org_id, origin, url)
    result = None
    error_code = "HTTP_ERROR"
    for attempt in range(2):
        try:
            result = await _get(client, url, MAX_PAGE_BYTES, headers=cond)
            break
        except httpx.TimeoutException:
            error_code = "TIMEOUT"
        except httpx.HTTPError:
            error_code = "NETWORK_ERROR"
        if attempt == 0:
            await asyncio.sleep(0.5)
    if result is None:
        store.finish_url(job_id, org_id, url, "FAILED", error_code=error_code)
        return
    if result.status_code == 304:
        # Unchanged since the last crawl: stored facts stay current; follow the links it had last time.
        with store._connect() as db:
            links = site_index.mark_unchanged(db, org_id, origin, job_id, url)
        store.finish_url(job_id, org_id, url, "CRAWLED", http_status=304, final_url=url, error_code="NOT_MODIFIED")
        if links and item["depth"] < int(store.get_job(job_id, org_id).get("max_depth", 8)):
            store.enqueue_discovered(job_id, org_id, links, url, int(item["depth"]))
        return
    if result.status_code in {301, 302, 303, 307, 308}:
        target = normalize_url(urljoin(url, result.headers.get("location", "")))
        with store._connect() as db:
            site_index.record_page(db, org_id, origin, job_id, url, http_status=result.status_code, final_url=target)
        if not target or not is_same_origin(target, origin):
            store.finish_url(job_id, org_id, url, "EXCLUDED", http_status=result.status_code, final_url=target, error_code="REDIRECT_OUT_OF_SCOPE")
        else:
            store.enqueue_discovered(job_id, org_id, [target], url, int(item["depth"]))
            store.finish_url(job_id, org_id, url, "CRAWLED", http_status=result.status_code, final_url=target)
        return
    content_type = result.headers.get("content-type", "").lower()
    is_html = "text/html" in content_type
    signals = await asyncio.to_thread(site_index.extract_signals, result.text) if is_html and result.status_code < 400 else None
    page_html = result.text if is_html else ""
    render_mode, raw_words = "static", (signals or {}).get("word_count")
    if signals is not None and await asyncio.to_thread(_needs_render, result.text, signals):
        # An empty JavaScript shell: the raw facts describe nothing a person sees. Render it (bounded per
        # job) and use what the browser shows; keep the raw word count, which is what AI crawlers read.
        left = _render_budget.setdefault(job_id, MAX_RENDERED_PER_JOB)
        if left > 0:
            _render_budget[job_id] = left - 1
            rendered, _err = await _render(url)
            if rendered:
                signals = await asyncio.to_thread(site_index.extract_signals, rendered)
                page_html, render_mode = rendered, "rendered"
            else:
                render_mode = "render_failed"
    with store._connect() as db:
        site_index.record_page(db, org_id, origin, job_id, url, http_status=result.status_code, final_url=str(result.url),
                               content_type=content_type, headers=dict(result.headers), signals=signals,
                               render_mode=render_mode, raw_word_count=raw_words)
    if result.status_code >= 400:
        store.finish_url(job_id, org_id, url, "FAILED", http_status=result.status_code, error_code=f"HTTP_{result.status_code}")
        return
    store.finish_url(job_id, org_id, url, "CRAWLED", http_status=result.status_code, final_url=str(result.url))
    if not is_html:
        return
    # Links from the rendered page when it was rendered: a JavaScript app's navigation exists only there.
    links = await asyncio.to_thread(_same_origin_links, page_html or result.text, url, origin)
    with store._connect() as db:
        site_index.record_links(db, job_id, url, links)
    state = store.get_job(job_id, org_id)
    if item["depth"] < int(state.get("max_depth", 8)):
        store.enqueue_discovered(job_id, org_id, links, url, int(item["depth"]))


async def _worker(job_id: str, org_id: str) -> None:
    """Run one crawl to a final status, whatever happens on the way."""
    try:
        await _run_crawl(job_id, org_id)
    except Exception:
        logger.exception("Deep crawl %s stopped early", job_id)
        with _store()._connect() as db:
            db.execute(
                "UPDATE deep_crawl_jobs SET status=CASE WHEN cancel_requested=1 THEN 'CANCELLED' ELSE 'PARTIAL' END, updated_at=? "
                "WHERE job_id=? AND org_id=?",
                (datetime.now(timezone.utc).isoformat(), job_id, org_id),
            )


async def _run_crawl(job_id: str, org_id: str) -> None:
    store = _store()
    snapshot = store.get_job(job_id, org_id)
    origin = snapshot["origin_url"]
    robots = RobotFileParser()
    if not await asyncio.to_thread(is_public_http_target, origin):
        store.finish_url(job_id, org_id, origin, "FAILED", error_code="SSRF_TARGET_BLOCKED")
        with store._connect() as db:
            db.execute("UPDATE deep_crawl_jobs SET status='PARTIAL',updated_at=? WHERE job_id=? AND org_id=?", (datetime.now(timezone.utc).isoformat(), job_id, org_id))
        return
    robots_text = ""
    async with httpx.AsyncClient(timeout=httpx.Timeout(15.0), follow_redirects=False, headers={"User-Agent": _UA}) as client:
        try:
            response = await _get(client, urljoin(origin, "/robots.txt"), 2 * 1024 * 1024)
            if response.status_code < 400:
                robots_text = response.text
                robots.parse(robots_text.splitlines())
            else:
                # A missing robots file means no published robots rules.
                robots.parse(["User-agent: *", "Allow: /"])
        except httpx.HTTPError:
            # Fail closed when robots policy cannot be fetched.
            robots.parse(["User-agent: *", "Disallow: /"])
        await _discover_sitemaps(client, store, job_id, org_id, origin, robots_text)

        # Politeness: honour Crawl-delay; otherwise a bounded number of parallel fetches.
        delay = robots.crawl_delay("DristikBot") or 0
        workers = 1 if delay else CONCURRENCY

        async def run() -> None:
            idle = 0
            while True:
                state = store.get_job(job_id, org_id)
                if state["cancel_requested"]:
                    return
                item = store.claim_next(job_id, org_id)
                if item is None:
                    # Another worker may still be discovering links; wait briefly before giving up.
                    if state["in_progress"] == 0 or idle >= 20:
                        return
                    idle += 1
                    await asyncio.sleep(0.25)
                    continue
                idle = 0
                try:
                    await _crawl_one(client, store, job_id, org_id, origin, robots, item)
                except Exception:  # one bad page must not end the crawl
                    store.finish_url(job_id, org_id, item["normalized_url"], "FAILED", error_code="PARSE_ERROR")
                if delay:
                    await asyncio.sleep(float(delay))

        try:
            await asyncio.gather(*(run() for _ in range(workers)))
        finally:
            _render_budget.pop(job_id, None)

        with store._connect() as db:
            job = db.execute("SELECT cancel_requested FROM deep_crawl_jobs WHERE job_id=? AND org_id=?", (job_id, org_id)).fetchone()
            if job and job["cancel_requested"]:
                db.execute("UPDATE deep_crawl_jobs SET status='CANCELLED',updated_at=? WHERE job_id=? AND org_id=?", (datetime.now(timezone.utc).isoformat(), job_id, org_id))
            else:
                remaining = db.execute("SELECT COUNT(*) FROM deep_crawl_urls WHERE job_id=? AND status IN ('DISCOVERED','IN_PROGRESS')", (job_id,)).fetchone()[0]
                failed = db.execute("SELECT COUNT(*) FROM deep_crawl_urls WHERE job_id=? AND status='FAILED'", (job_id,)).fetchone()[0]
                status = "PARTIAL" if remaining or failed else "COMPLETED"
                db.execute("UPDATE deep_crawl_jobs SET status=?,updated_at=? WHERE job_id=? AND org_id=?", (status, datetime.now(timezone.utc).isoformat(), job_id, org_id))


@router.post("", status_code=202)
def create_deep_crawl(
    payload: DeepCrawlRequest,
    background_tasks: BackgroundTasks,
    user: UserIdentity = Depends(require_permission("mission:create")),
):
    origin = normalize_url(payload.website_url)
    if not origin:
        raise HTTPException(status_code=422, detail="website_url must be a valid HTTP(S) URL")
    if not is_public_http_target(origin):
        raise HTTPException(status_code=422, detail="Deep crawl targets must resolve exclusively to public IP addresses.")
    job_id = "crawl_" + uuid.uuid4().hex
    try:
        _store().create_job(job_id, user.org_id, origin, payload.max_pages, payload.max_depth)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    background_tasks.add_task(_worker, job_id, user.org_id)
    return _store().get_job(job_id, user.org_id)


@router.get("")
def list_deep_crawls(limit: int = 50, user: UserIdentity = Depends(get_current_user)):
    """This organization's deep crawls, newest first."""
    return {"crawls": _store().list_jobs(user.org_id, limit)}


@router.get("/{job_id}")
def get_deep_crawl(job_id: str, user: UserIdentity = Depends(get_current_user)):
    try:
        return _store().get_job(job_id, user.org_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Deep crawl not found") from exc


@router.post("/{job_id}/cancel")
def cancel_deep_crawl(job_id: str, user: UserIdentity = Depends(require_permission("mission:create"))):
    try:
        _store().request_cancel(job_id, user.org_id)
        return _store().get_job(job_id, user.org_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Active deep crawl not found") from exc


@router.get("/{job_id}/findings")
def deep_crawl_findings(job_id: str, user: UserIdentity = Depends(get_current_user)):
    """Site-wide defects across every crawled page, highest traffic at stake first."""
    from app.crawl import site_index

    store = _store()
    try:
        job = store.get_job(job_id, user.org_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Deep crawl not found") from exc
    demand = {}
    try:
        from app.monitoring.outcome_measurement import page_search_demand

        demand = page_search_demand(user.org_id, job["origin_url"])
    except Exception:
        demand = {}
    with store._connect() as db:
        out = site_index.site_findings(db, user.org_id, job["origin_url"], job_id, demand)
    out["crawl"] = job
    return out


@router.get("/{job_id}/changes")
def deep_crawl_changes(job_id: str, since: str, user: UserIdentity = Depends(get_current_user)):
    """Pages new or changed since an ISO time: the set to re-analyse in depth."""
    from app.crawl import site_index

    store = _store()
    try:
        job = store.get_job(job_id, user.org_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Deep crawl not found") from exc
    with store._connect() as db:
        return site_index.changes(db, user.org_id, job["origin_url"], since)


async def scheduled_recrawl(every_days: int = 7, max_sites: int = 20) -> int:
    """Re-crawl each site whose latest deep crawl is older than ``every_days`` (incremental: unchanged pages
    answer 304). Runs sites one after another so the scheduler never floods a customer's server."""
    store = _store()
    cutoff = datetime.now(timezone.utc).timestamp() - every_days * 86400
    with store._connect() as db:
        latest = db.execute(
            "SELECT j.* FROM deep_crawl_jobs j JOIN (SELECT org_id, origin_url, MAX(created_at) AS m FROM deep_crawl_jobs "
            "GROUP BY org_id, origin_url) x ON j.org_id=x.org_id AND j.origin_url=x.origin_url AND j.created_at=x.m"
        ).fetchall()
    due = [r for r in latest if r["status"] in ("COMPLETED", "PARTIAL")
           and datetime.fromisoformat(r["created_at"]).timestamp() < cutoff][:max_sites]
    for r in due:
        job_id = "crawl_" + uuid.uuid4().hex
        store.create_job(job_id, r["org_id"], r["origin_url"], r["max_pages"], r["max_depth"])
        try:
            await _worker(job_id, r["org_id"])
        except Exception:
            continue
    return len(due)
