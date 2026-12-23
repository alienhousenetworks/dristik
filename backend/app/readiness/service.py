"""Readiness and citation workflows: grade a URL, a site or a draft; assess a page for a prompt; compare
with the pages AI engines cited; train and use the citation model; run the improvement queue.

Real content only: pages are fetched live (SSRF-checked, redirects recorded) or read from the latest audit
crawl. Drafts are graded as written. Nothing here calls an AI model, so every score is reproducible.
"""
from __future__ import annotations
from app.db.compat import connect as db_connect

import asyncio
import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urljoin, urlsplit

import httpx

from app.agent_pages.service import own_hosts, url_key
from app.readiness import citation as cit
from app.readiness import grader, model as mdl, recommend, store
from app.readiness.extract import extract, from_text, hamming

logger = logging.getLogger(__name__)
UA = "Mozilla/5.0 (compatible; DristikReadiness/1.0; +https://dristik.ai/bot)"
MAX_BYTES = 3_000_000
MAX_BULK = 500
MAX_WAIT_BULK = 25
COMPETITOR_PAGES = 3
COMPETITOR_FRESH_DAYS = 14
FetchResult = Tuple[Optional[int], str, str, Dict[str, str], List[Dict[str, Any]], Optional[str]]
_TASKS: Dict[str, "asyncio.Task[Any]"] = {}


class Conflict(Exception):
    """Not allowed in the current state (HTTP 409)."""


# ------------------------------------------------------------------------------ fetching
async def fetch_page(url: str) -> FetchResult:
    """(status, final_url, body, headers, redirect_chain, error). Never raises."""
    from app.core.security.safe_http import safe_async_client
    from app.core.security.ssrf import is_safe_url

    chain: List[Dict[str, Any]] = []
    current = url
    try:
        async with safe_async_client(timeout=25, follow_redirects=False,
                                     headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"}) as client:
            for _ in range(8):
                ok, why = await asyncio.to_thread(is_safe_url, current)
                if not ok:
                    return None, current, "", {}, chain, f"Refused to fetch {current}: {why}"
                async with client.stream("GET", current) as r:
                    if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                        chain.append({"url": current, "status": r.status_code})
                        nxt = urljoin(current, r.headers["location"])
                        if any(h["url"] == nxt for h in chain):
                            return r.status_code, nxt, "", {}, chain, "Redirect loop."
                        current = nxt
                        continue
                    body = b""
                    async for chunk in r.aiter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            break
                    return (r.status_code, str(r.url), body.decode(r.encoding or "utf-8", "replace"),
                            {k.lower(): v for k, v in r.headers.items()}, chain, None)
        return None, current, "", {}, chain, "Too many redirects."
    except Exception as exc:  # noqa: BLE001 - a network failure is a result
        return None, current, "", {}, chain, f"{exc.__class__.__name__}: {str(exc)[:160]}"


_fetch: Callable[[str], Awaitable[FetchResult]] = fetch_page


async def site_context(base: str) -> Dict[str, Any]:
    """robots.txt and sitemap URL keys for a site, read once per grading run."""
    from app.ai_files.livecheck import read_sitemaps

    st, _f, body, headers, _c, err = await _fetch(urljoin(base, "/robots.txt"))
    if st == 200 and "html" not in (headers.get("content-type") or "").lower():
        robots, note = body, None
    elif st in (404, 410):
        robots, note = "", "No robots.txt (HTTP 404): everything is allowed."
    else:
        robots, note = None, f"robots.txt could not be read ({err or f'HTTP {st}'})."

    async def simple(u: str):
        s, final, b, h, _c2, e = await _fetch(u)
        if s is None:
            raise RuntimeError(e or "fetch failed")
        return s, final, b, h

    try:
        sm = await read_sitemaps(base, robots or "", simple)
        urls = sorted(sm.get("urls", {}).keys()) if sm.get("urls") else None
        sm_note = None if urls else "No sitemap could be read."
    except Exception as exc:  # noqa: BLE001
        urls, sm_note = None, f"Sitemap could not be read ({exc.__class__.__name__})."
    return {"robots_txt": robots, "robots_note": note, "sitemap_urls": urls, "sitemap_note": sm_note,
            "robots_sha256": hashlib.sha256((robots or "").encode()).hexdigest() if robots is not None else None}


# ------------------------------------------------------------------------------ project inputs
def _crawl(org: str, project: Dict[str, Any]) -> Dict[str, Any]:
    from app.ai_files.service import _crawl as crawl

    return crawl(org, project)


def _citations(org: str, pid: str) -> Dict[str, int]:
    from app.ai_files.service import _citations as c

    return c(org, pid)


def _prompts(org: str, pid: str) -> List[Dict[str, Any]]:
    try:
        from app.workspace.prompts import list_prompts

        return list_prompts(org, pid)
    except Exception:  # noqa: BLE001
        return []


def _runs(org: str, pid: str, *, prompt_id: Optional[str] = None, prompt_text: Optional[str] = None,
          since_days: int = 365, limit: int = 5000) -> List[Dict[str, Any]]:
    """Observed AI answers, newest first, from both sources: Prompt Lab runs (live, without error) and the AI
    Visibility tracker's successful observations. Each carries the engine, topic, market and cited URLs."""
    since = (datetime.now(timezone.utc) - timedelta(days=since_days)).isoformat()
    out = _lab_runs(org, pid, prompt_id, prompt_text, since, limit) + _tracker_runs(org, pid, prompt_id, prompt_text, since, limit)
    out.sort(key=lambda r: r["observed_at"], reverse=True)
    return out[:limit]


def _finish(d: Dict[str, Any], urls: List[str]) -> Dict[str, Any]:
    d["cited_urls"] = [u for u in dict.fromkeys(urls) if isinstance(u, str) and u.startswith("http")]
    keys = set()
    for u in d["cited_urls"]:
        try:
            keys.add(url_key(u).split("?")[0])
        except ValueError:
            continue
    d["cited"] = sorted(keys)
    return d


def _lab_runs(org: str, pid: str, prompt_id: Optional[str], prompt_text: Optional[str], since: str, limit: int) -> List[Dict[str, Any]]:
    from app.workspace.prompts import _db

    q = ("SELECT r.run_id, r.prompt_id, r.prompt_text, r.engine_id, r.engine_name, r.cited_urls_json, r.observed_at, "
         "p.category, p.market FROM project_prompt_runs r LEFT JOIN project_prompts p ON p.prompt_id = r.prompt_id "
         "WHERE r.org_id=? AND r.project_id=? AND r.is_live=1 AND (r.error IS NULL OR r.error='') AND r.observed_at >= ?")
    a: List[Any] = [org, pid, since]
    if prompt_id:
        q += " AND r.prompt_id=?"
        a.append(prompt_id)
    elif prompt_text:
        q += " AND lower(r.prompt_text)=lower(?)"
        a.append(prompt_text)
    q += " ORDER BY r.observed_at DESC LIMIT ?"
    a.append(limit)
    conn = _db()
    try:
        rows = conn.execute(q, a).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = {k: r[k] for k in ("run_id", "prompt_id", "prompt_text", "engine_id", "engine_name", "observed_at", "category", "market")}
        d["source"] = "prompt_lab"
        try:
            urls = json.loads(r["cited_urls_json"] or "[]")
        except ValueError:
            urls = []
        out.append(_finish(d, urls if isinstance(urls, list) else []))
    return out


def _tracker_runs(org: str, pid: str, prompt_id: Optional[str], prompt_text: Optional[str], since: str, limit: int) -> List[Dict[str, Any]]:
    import sqlite3

    from app.workspace.store import get_registry

    q = ("SELECT o.observation_id, o.prompt_id, o.prompt_text, o.engine_key, o.category, o.req_country, o.location_key, o.observed_at, "
         "GROUP_CONCAT(c.url, char(31)) AS urls FROM ai_visibility_observations o "
         "LEFT JOIN ai_visibility_citations c ON c.observation_id = o.observation_id "
         "WHERE o.org_id=? AND o.project_id=? AND o.status='SUCCESS' AND o.observed_at >= ?")
    a: List[Any] = [org, pid, since]
    if prompt_id:
        q += " AND o.prompt_id=?"
        a.append(prompt_id)
    elif prompt_text:
        q += " AND lower(o.prompt_text)=lower(?)"
        a.append(prompt_text)
    q += " GROUP BY o.observation_id ORDER BY o.observed_at DESC LIMIT ?"
    a.append(limit)
    try:
        conn = db_connect(get_registry().db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(q, a).fetchall()
        finally:
            conn.close()
    except sqlite3.OperationalError:  # the tracker has never run for this installation
        return []
    out = []
    for r in rows:
        d = {"run_id": r["observation_id"], "prompt_id": r["prompt_id"], "prompt_text": r["prompt_text"], "engine_id": r["engine_key"],
             "engine_name": r["engine_key"], "observed_at": r["observed_at"], "category": r["category"],
             "market": r["req_country"] or r["location_key"], "source": "ai_visibility"}
        out.append(_finish(d, (r["urls"] or "").split("\x1f") if r["urls"] else []))
    return out


def _is_own(project: Dict[str, Any], url: str) -> bool:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.") in own_hosts(project)


def _norm_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        raise ValueError("Enter a URL.")
    if "://" not in url:
        url = "https://" + url
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("Enter an http(s) URL.")
    return url.split("#")[0]


def resolve_prompt(org: str, pid: str, prompt_id: Optional[str], prompt_text: Optional[str]) -> Tuple[Optional[str], str]:
    if prompt_id:
        p = next((x for x in _prompts(org, pid) if x["prompt_id"] == prompt_id), None)
        if not p:
            raise KeyError(prompt_id)
        return prompt_id, p["prompt_text"]
    text = (prompt_text or "").strip()
    if len(text) < 4:
        raise ValueError("Enter a prompt of at least 4 characters, or pick a tracked prompt.")
    p = next((x for x in _prompts(org, pid) if x["prompt_text"].strip().lower() == text.lower()), None)
    return (p["prompt_id"] if p else None), text[:500]


# ------------------------------------------------------------------------------ grading
def _duplicates(org: str, pid: str, doc: Dict[str, Any], ukey: str) -> List[Dict[str, Any]]:
    if (doc.get("stats") or {}).get("main_words", 0) < 100:
        return []
    mine = int(doc["simhash"])
    out = []
    for gr in store.latest_per_url(org, pid, full=False, limit=1000):
        if gr["url_key"] == ukey:
            continue
        other = _simhash_of(org, pid, gr["grade_id"])
        if other is not None and hamming(mine, other) <= 3:
            out.append({"url": gr["url"], "grade_id": gr["grade_id"], "distance": hamming(mine, other)})
    return out[:10]


SIMHASH_CACHE = 20_000
_SIMHASH: Dict[str, Optional[int]] = {}


def _simhash_of(org: str, pid: str, gid: str) -> Optional[int]:
    if gid in _SIMHASH:
        return _SIMHASH[gid]
    try:
        d = store.get_grade(org, pid, gid)["doc"]
        value = int(d["simhash"]) if (d.get("stats") or {}).get("main_words", 0) >= 100 else None
    except (KeyError, ValueError, TypeError):
        value = None
    if len(_SIMHASH) >= SIMHASH_CACHE:
        _SIMHASH.clear()
    _SIMHASH[gid] = value
    return value


def _page_prompts(org: str, pid: str, ukey: str) -> List[Dict[str, Any]]:
    seen, out = set(), []
    for a in store.assessments(org, pid, url_key=ukey, limit=50):
        k = a["prompt_id"] or a["prompt_text"]
        if k not in seen:
            seen.add(k)
            out.append({"prompt_id": a["prompt_id"], "prompt_text": a["prompt_text"]})
    return out


def _store_grade(org: str, project: Dict[str, Any], *, url: str, doc: Dict[str, Any], ctx: Dict[str, Any], html: str,
                 source: str, owner: str, batch_id: Optional[str], actor: Optional[str], status_code: Optional[int],
                 citations: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
    pid = project["project_id"]
    ukey = url_key(url).split("?")[0] if url.startswith("http") else url
    if owner == "own" and source != "draft":
        ctx["duplicates"] = _duplicates(org, pid, doc, ukey)
    result = grader.grade(doc, ctx)
    row = store.add_grade(org, pid, url=url, url_key=ukey, owner=owner, source=source, batch_id=batch_id, result=result, doc=doc,
                          inputs={"html": html, "ctx": ctx}, status_code=status_code,
                          html_sha256=hashlib.sha256((html or "").encode()).hexdigest(), actor=actor)
    if owner == "own" and source != "draft":
        cites = (citations if citations is not None else _citations(org, pid)).get(ukey, 0)
        recs = recommend.from_grade(row, citations=cites, prompts=_page_prompts(org, pid, ukey))
        store.upsert_recs(org, pid, recs)
        passing = [c["id"] for d in result["dimensions"].values() for c in d["checks"] if c["status"] == "pass"]
        store.verify_recs(org, pid, ukey, passing, row["grade_id"])
    return row


def _ctx_base(source: str) -> Dict[str, Any]:
    return {"source": source, "now": store.now()}


async def grade_live(org: str, project: Dict[str, Any], url: str, actor: Optional[str], *, batch_id: Optional[str] = None,
                     site: Optional[Dict[str, Any]] = None, citations: Optional[Dict[str, int]] = None,
                     owner: Optional[str] = None) -> Dict[str, Any]:
    url = _norm_url(url)
    owner = owner or ("own" if _is_own(project, url) else "competitor")
    status, final, body, headers, chain, err = await _fetch(url)
    if status is None:
        raise ValueError(err or "The page could not be fetched.")
    if site is None:
        site = await site_context(f"{urlsplit(final or url).scheme}://{urlsplit(final or url).netloc}")
    if "html" not in (headers.get("content-type") or "text/html").lower():
        raise ValueError(f"{final} is not an HTML page ({headers.get('content-type')}).")
    doc = await asyncio.to_thread(extract, body, final or url)
    ctx = {**_ctx_base("live"), "status_code": status, "final_url": final, "redirect_chain": chain,
           "headers": {k: v for k, v in headers.items() if k in ("content-type", "x-robots-tag", "last-modified", "cache-control", "server")},
           **{k: site.get(k) for k in ("robots_txt", "robots_note", "sitemap_urls", "sitemap_note", "robots_sha256")}}
    return await asyncio.to_thread(_store_grade, org, project, url=final or url, doc=doc, ctx=ctx, html=body, source="live",
                                   owner=owner, batch_id=batch_id, actor=actor, status_code=status, citations=citations)


def grade_crawled(org: str, project: Dict[str, Any], page: Any, actor: Optional[str], *, batch_id: Optional[str],
                  site: Dict[str, Any], citations: Dict[str, int]) -> Dict[str, Any]:
    """Grade a page from the audit crawl: its stored HTML, status and redirects, without fetching."""
    get = (lambda k, d=None: page.get(k, d)) if isinstance(page, dict) else (lambda k, d=None: getattr(page, k, d))
    html = get("raw_html") or get("rendered_html") or ""
    if not html:
        raise ValueError("The crawl did not keep this page's HTML.")
    url = get("final_url") or get("url")
    doc = extract(html, url)
    rendered_words = None
    if get("rendered_html") and get("raw_html") and get("rendered_html") != get("raw_html"):
        rendered_words = extract(get("rendered_html"), url)["stats"]["main_words"]
    chain = [{"url": h.get("url") or h.get("from"), "status": h.get("status") or h.get("status_code")}
             for h in (get("redirect_chain") or []) if isinstance(h, dict)]
    hdrs = {k.lower(): v for k, v in (get("response_headers") or {}).items()}
    if get("x_robots_tag"):
        hdrs["x-robots-tag"] = get("x_robots_tag")
    ctx = {**_ctx_base("crawl"), "status_code": get("status_code"), "final_url": url, "redirect_chain": chain,
           "headers": {k: v for k, v in hdrs.items() if k in ("content-type", "x-robots-tag", "last-modified")},
           "rendered_words": rendered_words, "crawled_at": get("observed_at"),
           **{k: site.get(k) for k in ("robots_txt", "robots_note", "sitemap_urls", "sitemap_note", "robots_sha256")}}
    return _store_grade(org, project, url=url, doc=doc, ctx=ctx, html=html, source="crawl", owner="own",
                        batch_id=batch_id, actor=actor, status_code=get("status_code"), citations=citations)


def grade_draft(org: str, project: Dict[str, Any], actor: Optional[str], *, html: Optional[str] = None, text: Optional[str] = None,
                title: str = "", target_url: Optional[str] = None, prompts: Sequence[str] = ()) -> Dict[str, Any]:
    """Grade unpublished content, optionally against prompts and the live page it will replace."""
    if not (html or text):
        raise ValueError("Paste the draft as HTML or as Markdown/plain text.")
    if len(html or text or "") > 1_000_000:
        raise ValueError("The draft is larger than 1 MB.")
    url = "draft:" + (title or "untitled")[:120]
    if target_url:
        target_url = _norm_url(target_url)
        if not _is_own(project, target_url):
            raise ValueError("The target URL must be on one of this project's domains.")
    doc = extract(html, target_url or url) if html else from_text(text or "", title, target_url or url)
    ctx = {**_ctx_base("draft"), "page_type": None, "draft_format": "html" if html else "text"}
    row = _store_grade(org, project, url=target_url or url, doc=doc, ctx=ctx, html=html or text or "", source="draft",
                       owner="own", batch_id=None, actor=actor, status_code=None)
    out: Dict[str, Any] = {"grade": row, "prompts": [], "live": None}
    for p in [p for p in prompts if p and p.strip()][:5]:
        out["prompts"].append(cit.evaluate(doc, row["result"], p))
    if target_url:
        live = store.grades(org, project["project_id"], url_key=url_key(target_url).split("?")[0], limit=10)
        live = next((g for g in live if g["source"] != "draft"), None)
        if live:
            out["live"] = {"grade_id": live["grade_id"], "overall": live["overall"], "dimensions": live["dimensions"],
                           "created_at": live["created_at"],
                           "delta": {k: (None if row["dimensions"].get(k) is None or v is None else round(row["dimensions"][k] - v, 1))
                                     for k, v in live["dimensions"].items()}}
    return out


def reproduce(org: str, pid: str, gid: str) -> Dict[str, Any]:
    """Re-run extraction and grading on a grade's stored inputs and say whether the result is identical."""
    gr = store.get_grade(org, pid, gid, with_inputs=True)
    inp = gr.get("inputs") or {}
    if not inp:
        raise ValueError("This grade has no stored inputs.")
    if gr["scoring_version"] != grader.SCORING_VERSION:
        return {"grade_id": gid, "identical": None, "reason": f"Graded with {gr['scoring_version']}; this server scores with "
                f"{grader.SCORING_VERSION}. Re-grade the URL to compare under the current rules."}
    ctx = dict(inp.get("ctx") or {})
    if ctx.get("draft_format") == "text":
        doc = from_text(inp.get("html") or "", gr["title"] or "", gr["url"])
    else:
        doc = extract(inp.get("html") or "", gr["doc"]["url"])
    again = grader.grade(doc, ctx)
    diffs = []
    for k, d in gr["result"]["dimensions"].items():
        for c0, c1 in zip(d["checks"], again["dimensions"][k]["checks"]):
            if (c0["status"], c0["score"]) != (c1["status"], c1["score"]):
                diffs.append({"dimension": k, "check": c0["id"], "stored": [c0["status"], c0["score"]], "now": [c1["status"], c1["score"]]})
    same = not diffs and again["overall"] == gr["result"]["overall"] and doc["content_sha256"] == gr["content_sha256"]
    return {"grade_id": gid, "identical": same, "overall": {"stored": gr["result"]["overall"], "recomputed": again["overall"]},
            "differences": diffs, "scoring_version": grader.SCORING_VERSION,
            "inputs": {"html_sha256": gr["html_sha256"], "content_sha256": gr["content_sha256"], "html_truncated": bool(inp.get("html_truncated"))}}


# ------------------------------------------------------------------------------ bulk
def _bulk_urls(org: str, project: Dict[str, Any], source: str, urls: Optional[Sequence[str]], limit: int) -> List[str]:
    if urls:
        out = []
        for u in urls:
            u = _norm_url(u)
            if not _is_own(project, u):
                raise ValueError(f"{u} is not on one of this project's domains.")
            out.append(u)
        return list(dict.fromkeys(out))[:limit]
    if source == "regrade":
        return [g["url"] for g in store.latest_per_url(org, project["project_id"], limit=limit)]
    pages = _crawl(org, project)["pages"]
    got = []
    for p in pages:
        get = (lambda k, d=None, p=p: p.get(k, d)) if isinstance(p, dict) else (lambda k, d=None, p=p: getattr(p, k, d))
        u = get("final_url") or get("url")
        if u and (get("status_code") or 200) < 400 and "html" in (get("response_headers") or {}).get("content-type", "text/html"):
            got.append(u)
    return list(dict.fromkeys(got))[:limit]


async def start_bulk(org: str, project: Dict[str, Any], actor: Optional[str], *, source: str = "crawl",
                     urls: Optional[Sequence[str]] = None, limit: int = 200, wait: bool = False, trigger: str = "manual") -> Dict[str, Any]:
    """Grade many pages. ``crawl`` reads the latest audit crawl (no fetching); ``live`` fetches each URL now;
    ``regrade`` fetches every URL graded before. The run continues in the background unless ``wait``."""
    if source not in ("crawl", "live", "regrade"):
        raise ValueError("Source must be crawl, live or regrade.")
    pid = project["project_id"]
    busy = "A bulk grading run is already in progress for this project."
    if store.running_batch(org, pid):
        raise Conflict(busy)
    limit = max(1, min(int(limit or 200), MAX_BULK))
    todo = await asyncio.to_thread(_bulk_urls, org, project, source, urls, limit)
    if not todo:
        raise ValueError({"crawl": "The latest audit crawl has no HTML pages. Run an audit, or grade live URLs.",
                          "live": "No URLs to grade.", "regrade": "No pages have been graded yet."}[source])
    if wait and len(todo) > MAX_WAIT_BULK:
        wait = False
    batch = store.add_batch(org, pid, source, todo, actor, trigger)
    if batch is None:
        raise Conflict(busy)
    coro = _run_bulk(org, project, batch["batch_id"], source, todo, actor)
    if wait:
        await coro
    else:
        task = asyncio.create_task(coro)
        _TASKS[batch["batch_id"]] = task
        task.add_done_callback(lambda _t, b=batch["batch_id"]: _TASKS.pop(b, None))
    return store.get_batch(org, pid, batch["batch_id"])


async def _run_bulk(org: str, project: Dict[str, Any], bid: str, source: str, todo: List[str], actor: Optional[str]) -> None:
    pid = project["project_id"]
    base = f"https://{project.get('primary_domain')}"
    try:
        site = await site_context(base)
        cites = await asyncio.to_thread(_citations, org, pid)
        if source == "crawl":
            pages = {}
            for p in (await asyncio.to_thread(_crawl, org, project))["pages"]:
                u = (p.get("final_url") or p.get("url")) if isinstance(p, dict) else (getattr(p, "final_url", None) or getattr(p, "url", None))
                pages[u] = p
            for u in todo:
                try:
                    await asyncio.to_thread(grade_crawled, org, project, pages[u], actor, batch_id=bid, site=site, citations=cites)
                    store.bump_batch(org, pid, bid, True)
                except Exception as exc:  # noqa: BLE001 - one bad page does not stop the run
                    store.bump_batch(org, pid, bid, False, {"url": u, "error": str(exc)[:200]})
        else:
            sem = asyncio.Semaphore(4)

            async def one(u: str) -> None:
                async with sem:
                    try:
                        await grade_live(org, project, u, actor, batch_id=bid, site=site, citations=cites, owner="own")
                        store.bump_batch(org, pid, bid, True)
                    except Exception as exc:  # noqa: BLE001
                        store.bump_batch(org, pid, bid, False, {"url": u, "error": str(exc)[:200]})

            await asyncio.gather(*(one(u) for u in todo))
        store.update_batch(org, pid, bid, status="completed", finished_at=store.now(), summary_json=batch_summary(org, pid, bid))
    except Exception as exc:  # noqa: BLE001
        logger.exception("Bulk grading %s failed", bid)
        store.update_batch(org, pid, bid, status="failed", finished_at=store.now(), summary_json={"error": str(exc)[:300]})


def batch_summary(org: str, pid: str, bid: str) -> Dict[str, Any]:
    rows = store.grades(org, pid, batch_id=bid, limit=MAX_BULK)
    scored = [r for r in rows if r["overall"] is not None]
    dims: Dict[str, List[float]] = {}
    for r in rows:
        for k, v in r["dimensions"].items():
            if v is not None:
                dims.setdefault(k, []).append(v)
    bands: Dict[str, int] = {}
    for r in rows:
        bands[r["band"]] = bands.get(r["band"], 0) + 1
    return {"pages": len(rows), "average": round(sum(r["overall"] for r in scored) / len(scored), 1) if scored else None,
            "bands": bands, "dimensions": {k: round(sum(v) / len(v), 1) for k, v in dims.items()},
            "lowest": [{"url": r["url"], "overall": r["overall"], "grade_id": r["grade_id"]} for r in sorted(scored, key=lambda r: r["overall"])[:10]]}


# ------------------------------------------------------------------------------ citation readiness
def cited_pages(org: str, project: Dict[str, Any], prompt_id: Optional[str], prompt_text: str) -> Dict[str, Any]:
    """Pages AI engines cited for this prompt in live runs: competitors' and the customer's, with frequency."""
    runs = _runs(org, project["project_id"], prompt_id=prompt_id, prompt_text=None if prompt_id else prompt_text, since_days=120)
    comp: Dict[str, Dict[str, Any]] = {}
    own: Dict[str, int] = {}
    engines: Dict[str, int] = {}
    for r in runs:
        engines[r["engine_name"] or r["engine_id"]] = engines.get(r["engine_name"] or r["engine_id"], 0) + 1
        for u in dict.fromkeys(r["cited_urls"]):
            k = url_key(u).split("?")[0]
            if _is_own(project, u):
                own[k] = own.get(k, 0) + 1
            else:
                e = comp.setdefault(k, {"url": u.split("#")[0], "url_key": k, "times": 0, "engines": set()})
                e["times"] += 1
                e["engines"].add(r["engine_name"] or r["engine_id"])
    ranked = sorted(comp.values(), key=lambda x: (-x["times"], x["url_key"]))
    for e in ranked:
        e["engines"] = sorted(e["engines"])
    return {"runs": len(runs), "engines": engines, "competitor_pages": ranked[:20], "own_pages": own,
            "own_cited_runs": sum(1 for r in runs if any(_is_own(project, u) for u in r["cited_urls"]))}


async def _competitor_docs(org: str, project: Dict[str, Any], pages: Sequence[Dict[str, Any]], actor: Optional[str]
                           ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(docs, grade rows, failures) for cited competitor pages, reusing grades younger than two weeks."""
    pid = project["project_id"]
    docs, rows, failed = [], [], []
    fresh = (datetime.now(timezone.utc) - timedelta(days=COMPETITOR_FRESH_DAYS)).isoformat()
    for p in pages[:COMPETITOR_PAGES]:
        prev = store.grades(org, pid, url_key=p["url_key"], owner="competitor", limit=1)
        try:
            if prev and prev[0]["created_at"] >= fresh:
                row = store.get_grade(org, pid, prev[0]["grade_id"])
            else:
                row = await grade_live(org, project, p["url"], actor, owner="competitor")
            if row["status_code"] != 200:
                failed.append({"url": p["url"], "error": f"HTTP {row['status_code']}"})
                continue
            docs.append({**row["doc"], "url": row["url"]})
            rows.append(row)
        except Exception as exc:  # noqa: BLE001 - an unreachable competitor page is reported, not fatal
            failed.append({"url": p["url"], "error": str(exc)[:200]})
    return docs, rows, failed


def _brand_name(project: Dict[str, Any]) -> Optional[str]:
    b = project.get("brand") or {}
    return b.get("brand_name") or b.get("name") or project.get("name")


async def _own_page(org: str, project: Dict[str, Any], prompt_text: str, url: Optional[str], actor: Optional[str]) -> Dict[str, Any]:
    pid = project["project_id"]
    if url:
        url = _norm_url(url)
        if not _is_own(project, url):
            raise ValueError("The page must be on one of this project's domains.")
        prev = store.grades(org, pid, url_key=url_key(url).split("?")[0], owner="own", limit=5)
        prev = next((g for g in prev if g["source"] != "draft"), None)
        if prev:
            return store.get_grade(org, pid, prev["grade_id"])
        return await grade_live(org, project, url, actor, owner="own")
    graded = store.latest_per_url(org, pid, full=True, limit=600)
    if not graded:
        raise ValueError("No pages have been graded yet. Grade the site (Bulk Site Grader) or name the page to assess.")
    ranked = cit.match_page(prompt_text, [{**g["doc"], "url": g["url"]} for g in graded])
    if not ranked:
        raise ValueError("None of the graded pages mention this prompt's terms. Name the page to assess.")
    return next(g for g in graded if g["url"] == ranked[0]["url"])


async def assess(org: str, project: Dict[str, Any], actor: Optional[str], *, prompt_id: Optional[str] = None,
                 prompt_text: Optional[str] = None, url: Optional[str] = None, with_competitors: bool = True) -> Dict[str, Any]:
    pid = project["project_id"]
    prompt_id, prompt_text = resolve_prompt(org, pid, prompt_id, prompt_text)
    page = await _own_page(org, project, prompt_text, url, actor)
    comp_docs, comp_rows, failed = [], [], []
    cited = cited_pages(org, project, prompt_id, prompt_text)
    if with_competitors and cited["competitor_pages"]:
        comp_docs, comp_rows, failed = await _competitor_docs(org, project, cited["competitor_pages"], actor)
    doc = {**page["doc"], "url": page["url"]}
    res = cit.evaluate(doc, page["result"], prompt_text, competitor_docs=comp_docs, brand=_brand_name(project))
    res["observed"] = {"runs": cited["runs"], "this_page_cited": cited["own_pages"].get(page["url_key"], 0),
                       "any_own_page_cited": cited["own_cited_runs"], "engines": cited["engines"]}
    res["competitor_fetch_failures"] = failed
    res["prediction"] = predictions(org, pid, page, res)
    row = store.add_assessment(org, pid, grade_id=page["grade_id"], url=page["url"], url_key=page["url_key"], prompt_id=prompt_id,
                               prompt_text=prompt_text, result=res, competitor_grade_ids=[r["grade_id"] for r in comp_rows], actor=actor)
    recs = recommend.from_citation(res, url_key=page["url_key"], prompt_id=prompt_id, assessment_id=row["assessment_id"])
    store.upsert_recs(org, pid, recs)
    store.verify_recs(org, pid, page["url_key"], ["citation." + f["key"] for f in res["factors"] if (f["score"] or 0) >= 60],
                      row["assessment_id"], kind="citation", prompt_id=prompt_id)
    return row


def predictions(org: str, pid: str, page: Dict[str, Any], assessment: Dict[str, Any]) -> Dict[str, Any]:
    m = store.latest_model(org, pid, validated_only=True)
    if not m:
        last = store.latest_model(org, pid)
        return {"available": False, "reason": (last or {}).get("reason") or "No citation model has been trained for this project."}
    row = _row_features(page, assessment)
    return {"available": True, "model_id": m["model_id"], "trained_at": m["trained_at"],
            "by_engine": {e: mdl.predict(m, {**row, "engine": e}) for e in m["engines"]}}


def _row_features(page: Dict[str, Any], assessment: Dict[str, Any]) -> Dict[str, Any]:
    return {"readiness": page["dimensions"] if "dimensions" in page else {k: d["score"] for k, d in page["result"]["dimensions"].items()},
            "citation_score": assessment.get("score"), "page_type": (page.get("page_type") or (page.get("result") or {}).get("page_type")),
            "factors": {f["key"]: f["score"] for f in assessment.get("factors") or []}}


# ------------------------------------------------------------------------------ competitor comparison (11.3)
def _profile(doc: Dict[str, Any], res: Dict[str, Any]) -> Dict[str, Any]:
    dims = res["dimensions"]

    def chk(dim: str, cid: str) -> Optional[Dict[str, Any]]:
        return next((c for c in dims[dim]["checks"] if c["id"] == cid), None)

    fr = chk("trust", "freshness")
    stats = chk("trust", "statistics")
    refs = chk("trust", "external_references")
    return {
        "answer_structure": {
            "question_headings": sum(1 for h in doc.get("headings") or [] if h["text"].strip().endswith("?")),
            "direct_answers": (chk("quotability", "direct_answers") or {}).get("status"),
            "definitions": (chk("quotability", "definitions") or {}).get("status"),
            "tables": len(doc.get("tables") or []), "lists": len(doc.get("lists") or []), "faq_pairs": len(doc.get("faq") or []),
            "words": (doc.get("stats") or {}).get("main_words"),
        },
        "evidence": {"figures": ((stats or {}).get("evidence") or {}).get("count"),
                     "external_domains": ((refs or {}).get("evidence") or {}).get("distinct_domains"),
                     "attribution": (chk("trust", "attribution") or {}).get("status"),
                     "unsupported_claims": ((chk("trust", "unsupported_claims") or {}).get("evidence") or {}).get("count")},
        "freshness": {"latest_date": ((fr or {}).get("evidence") or {}).get("latest_date") if fr else None,
                      "age_days": ((fr or {}).get("evidence") or {}).get("age_days") if fr else None},
        "schema": sorted({c["id"].removeprefix("schema_") for c in dims["structured_data"]["checks"] if c["id"].startswith("schema_")
                          and c["id"] not in ("schema_syntax", "schema_coverage", "schema_types")}),
        "readiness": res.get("overall"),
    }


async def compare(org: str, project: Dict[str, Any], actor: Optional[str], *, prompt_id: Optional[str] = None,
                  prompt_text: Optional[str] = None, url: Optional[str] = None) -> Dict[str, Any]:
    pid = project["project_id"]
    prompt_id, prompt_text = resolve_prompt(org, pid, prompt_id, prompt_text)
    cited = cited_pages(org, project, prompt_id, prompt_text)
    base = {"prompt_id": prompt_id, "prompt_text": prompt_text, "observed": {k: cited[k] for k in ("runs", "engines", "own_cited_runs")},
            "own_pages_cited": cited["own_pages"]}
    if not cited["runs"]:
        result = {**base, "status": "no_observations",
                  "reason": "No live AI answers have been recorded for this prompt yet. Run it in Prompt Tracking first; "
                            "the comparison uses the pages engines actually cited."}
        return store.add_comparison(org, pid, prompt_id, prompt_text, result, actor)
    if not cited["competitor_pages"]:
        result = {**base, "status": "no_cited_competitors",
                  "reason": f"In {cited['runs']} recorded answer(s), engines cited no pages outside your domains for this prompt."}
        return store.add_comparison(org, pid, prompt_id, prompt_text, result, actor)
    a_row = await assess(org, project, actor, prompt_id=prompt_id, prompt_text=prompt_text, url=url)
    own_assess = a_row["result"]
    own_grade = store.get_grade(org, pid, a_row["grade_id"])
    comp_rows = [store.get_grade(org, pid, g) for g in a_row["competitor_grade_ids"]]
    comp_docs = [{**r["doc"], "url": r["url"]} for r in comp_rows]
    columns = [{"role": "you", "url": own_grade["url"], "title": own_grade["title"], "grade_id": own_grade["grade_id"],
                "times_cited": cited["own_pages"].get(own_grade["url_key"], 0), "citation": own_assess,
                "profile": _profile(own_grade["doc"], own_grade["result"])}]
    by_key = {c["url_key"]: c for c in cited["competitor_pages"]}
    for r in comp_rows:
        # Each competitor page is scored against the same prompt and the *other* cited pages, like yours.
        others = [d for d in comp_docs if d["url"] != r["url"]]
        res = cit.evaluate({**r["doc"], "url": r["url"]}, r["result"], prompt_text, competitor_docs=others)
        columns.append({"role": "cited_competitor", "url": r["url"], "title": r["title"], "grade_id": r["grade_id"],
                        "times_cited": by_key.get(r["url_key"], {}).get("times", 0),
                        "engines": by_key.get(r["url_key"], {}).get("engines", []), "citation": res,
                        "profile": _profile(r["doc"], r["result"])})
    fac = {f["key"]: f for f in own_assess["factors"]}
    missing_entities = (fac.get("entity_coverage", {}).get("evidence") or {}).get("missing") or []
    missing_topics = (fac.get("topical_completeness", {}).get("evidence") or {}).get("missing") or []
    gaps = []
    for k, f in fac.items():
        comp_scores = [c["citation"]["factors"] for c in columns[1:]]
        vals = [next((x["score"] for x in fs if x["key"] == k), None) for fs in comp_scores]
        vals = [v for v in vals if v is not None]
        if f["score"] is not None and vals:
            best = max(vals)
            if best - f["score"] >= 15:
                gaps.append({"factor": k, "label": f["label"], "you": f["score"], "best_cited": best,
                             "gap": round(best - f["score"], 1), "fix": recommend.FACTOR_RULES.get(k)})
    gaps.sort(key=lambda g: -g["gap"])
    own_p, comp_p = columns[0]["profile"], [c["profile"] for c in columns[1:]]
    structure = []
    for key, label in (("question_headings", "question headings"), ("tables", "tables"), ("lists", "lists"), ("faq_pairs", "Q&A pairs")):
        n_comp = sum(1 for p in comp_p if (p["answer_structure"][key] or 0) > 0)
        if (own_p["answer_structure"][key] or 0) == 0 and n_comp:
            structure.append(f"{n_comp} of {len(comp_p)} cited page(s) use {label}; yours has none.")
    ev_comp = [p["evidence"]["figures"] or 0 for p in comp_p]
    if ev_comp and (own_p["evidence"]["figures"] or 0) < min(ev_comp):
        structure.append(f"Cited pages carry {min(ev_comp)}–{max(ev_comp)} figures; yours carries {own_p['evidence']['figures'] or 0}.")
    ages = [p["freshness"]["age_days"] for p in comp_p if p["freshness"]["age_days"] is not None]
    if ages and own_p["freshness"]["age_days"] is not None and own_p["freshness"]["age_days"] > max(ages):
        structure.append(f"Your page's latest date is {own_p['freshness']['age_days']} days old; the cited pages' are at most {max(ages)}.")
    elif ages and own_p["freshness"]["age_days"] is None:
        structure.append("The cited pages show dates; yours shows none.")
    result = {**base, "status": "compared", "assessment_id": a_row["assessment_id"], "columns": columns,
              "missing_entities": missing_entities, "missing_subtopics": missing_topics, "factor_gaps": gaps,
              "structure_and_evidence_gaps": structure,
              "failures": own_assess.get("competitor_fetch_failures") or [],
              "recommendations": [r for r in store.recs(org, pid, url_key=own_grade["url_key"], prompt_id=prompt_id)
                                  if r["kind"] == "citation" and r["status"] in ("open", "in_progress")][:12],
              "note": "Competitor pages are those engines cited for this prompt in your recorded live runs. "
                      "Scores are deterministic readiness measures, not probabilities."}
    return store.add_comparison(org, pid, prompt_id, prompt_text, result, actor)


# ------------------------------------------------------------------------------ predictive model (11.4)
def _week(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        y, w, _ = d.isocalendar()
        return f"{y}-W{w:02d}"
    except ValueError:
        return "unknown"


def build_dataset(org: str, project: Dict[str, Any], window_days: int = 45) -> List[Dict[str, Any]]:
    """(page, run) rows: features measured within ``window_days`` of the run, label = the run cited the page.

    Pages enter the dataset through citation assessments (yours and the cited competitors'), so every row's
    prompt-to-page features were computed for that exact prompt.
    """
    pid = project["project_id"]
    asmts = store.assessments(org, pid, limit=3000, full=True)
    by_prompt: Dict[str, List[Dict[str, Any]]] = {}
    for a in asmts:
        by_prompt.setdefault(a["prompt_id"] or a["prompt_text"].lower(), []).append(a)
    comp_eval: Dict[Tuple[str, str], Dict[str, Any]] = {}
    rows: List[Dict[str, Any]] = []
    grade_cache: Dict[str, Dict[str, Any]] = {}

    def grade(gid: str) -> Dict[str, Any]:
        if gid not in grade_cache:
            grade_cache[gid] = store.get_grade(org, pid, gid)
        return grade_cache[gid]

    for key, alist in by_prompt.items():
        a0 = alist[0]
        runs = _runs(org, pid, prompt_id=a0["prompt_id"], prompt_text=None if a0["prompt_id"] else a0["prompt_text"], since_days=400)
        for run in runs:
            t = datetime.fromisoformat(run["observed_at"].replace("Z", "+00:00"))
            near = [a for a in alist if abs((datetime.fromisoformat(a["created_at"]) - t).days) <= window_days]
            if not near:
                continue
            seen: set = set()
            for a in sorted(near, key=lambda a: abs((datetime.fromisoformat(a["created_at"]) - t).total_seconds())):
                pages = [("own", a["grade_id"], a["result"])]
                for gid in a["competitor_grade_ids"]:
                    ck = (gid, key)
                    if ck not in comp_eval:
                        g = grade(gid)
                        comp_eval[ck] = cit.evaluate({**g["doc"], "url": g["url"]}, g["result"], a["prompt_text"])
                    pages.append(("competitor", gid, comp_eval[ck]))
                for owner, gid, res in pages:
                    g = grade(gid)
                    if g["url_key"] in seen:
                        continue
                    seen.add(g["url_key"])
                    rows.append({"row_id": f"{run['run_id']}|{g['url_key']}", "observed_at": run["observed_at"], "week": _week(run["observed_at"]),
                                 "engine": run["engine_id"], "topic": run.get("category") or "untracked", "market": run.get("market") or "unknown",
                                 "prompt_key": key, "owner": owner, "url_key": g["url_key"],
                                 "label": 1 if g["url_key"] in run["cited"] else 0,
                                 "readiness": g["dimensions"], "page_type": g["page_type"], "citation_score": res.get("score"),
                                 "factors": {f["key"]: f["score"] for f in res.get("factors") or []}})
    return rows


async def train_model(org: str, project: Dict[str, Any], actor: Optional[str]) -> Dict[str, Any]:
    rows = await asyncio.to_thread(build_dataset, org, project)
    if len(rows) > 6000:
        rows = sorted(rows, key=lambda r: r["observed_at"])[-6000:]
    record = await asyncio.to_thread(mdl.train, rows)
    return store.add_model(org, project["project_id"], record, actor)


def model_overview(org: str, project: Dict[str, Any]) -> Dict[str, Any]:
    pid = project["project_id"]
    latest = store.latest_model(org, pid)
    rows = build_dataset(org, project)
    return {"current": {k: v for k, v in (latest or {}).items() if k not in ("means", "sds", "weights")} if latest else None,
            "in_use": (store.latest_model(org, pid, validated_only=True) or {}).get("model_id"),
            "history": store.models(org, pid),
            "dataset": {"sufficiency": mdl.sufficiency(rows) if rows else {"have": {"rows": 0}, "need": mdl.REQUIREMENTS,
                                                                          "short": {}, "sufficient": False},
                        "coverage": mdl.coverage(rows)},
            "requirements": mdl.REQUIREMENTS, "acceptance": mdl.ACCEPTANCE,
            "concepts": CONCEPTS}


CONCEPTS = [
    {"key": "readiness", "label": "Readiness score", "meaning": "Deterministic evaluation of the page's quality for AI systems. "
     "Reproducible; not a probability."},
    {"key": "likelihood", "label": "Citation likelihood", "meaning": "Estimate from a model trained on this project's observed "
     "citations; shown only when the model passed validation on newer data."},
    {"key": "actual", "label": "Actual citation", "meaning": "What engines cited in recorded live runs. Observed, never inferred."},
]


# ------------------------------------------------------------------------------ dashboards
def citation_dashboard(org: str, project: Dict[str, Any]) -> Dict[str, Any]:
    pid = project["project_id"]
    latest: Dict[str, Dict[str, Any]] = {}
    for a in store.assessments(org, pid, limit=1000):
        latest.setdefault(a["prompt_id"] or a["prompt_text"].lower(), a)
    rows = []
    prompts = _prompts(org, pid)
    keys = set()
    for p in prompts:
        k = p["prompt_id"]
        keys.add(k)
        rows.append(_prompt_row(org, project, p["prompt_id"], p["prompt_text"], latest.get(k), tracked=True))
    for k, a in latest.items():
        if k not in keys:
            rows.append(_prompt_row(org, project, a["prompt_id"], a["prompt_text"], a, tracked=False))
    m = store.latest_model(org, pid)
    return {"prompts": rows, "model": {"status": (m or {}).get("status", "none"), "reason": (m or {}).get("reason"),
                                       "model_id": (m or {}).get("model_id"), "metrics": (m or {}).get("metrics")},
            "concepts": CONCEPTS}


def _prompt_row(org: str, project: Dict[str, Any], prompt_id: Optional[str], text: str, a: Optional[Dict[str, Any]], tracked: bool) -> Dict[str, Any]:
    runs = _runs(org, project["project_id"], prompt_id=prompt_id, prompt_text=None if prompt_id else text, since_days=90)
    own = sum(1 for r in runs if any(_is_own(project, u) for u in r["cited_urls"]))
    full = store.get_assessment(org, project["project_id"], a["assessment_id"]) if a else None
    pred = ((full or {}).get("result") or {}).get("prediction") or {}
    return {"prompt_id": prompt_id, "prompt_text": text, "tracked": tracked,
            "readiness": None if not a else {"score": a["score"], "url": a["url"], "assessment_id": a["assessment_id"], "at": a["created_at"]},
            "actual": {"runs": len(runs), "runs_citing_you": own, "rate": round(own / len(runs), 3) if runs else None},
            "likelihood": pred if pred.get("available") else None}


def overview(org: str, project: Dict[str, Any]) -> Dict[str, Any]:
    pid = project["project_id"]
    latest = store.latest_per_url(org, pid, limit=2000)
    scored = [g for g in latest if g["overall"] is not None]
    dims: Dict[str, List[float]] = {}
    for g in latest:
        for k, v in g["dimensions"].items():
            if v is not None:
                dims.setdefault(k, []).append(v)
    bands: Dict[str, int] = {}
    for g in latest:
        bands[g["band"]] = bands.get(g["band"], 0) + 1
    runs = _runs(org, pid, since_days=30, limit=2000)
    cited = sum(1 for r in runs if any(_is_own(project, u) for u in r["cited_urls"]))
    m = store.latest_model(org, pid)
    return {
        "pages_graded": len(latest),
        "average": round(sum(g["overall"] for g in scored) / len(scored), 1) if scored else None,
        "bands": bands,
        "dimensions": [{"key": k, "label": grader.DIMENSIONS[k]["label"], "weight": grader.DIMENSIONS[k]["weight"],
                        "average": round(sum(dims[k]) / len(dims[k]), 1) if dims.get(k) else None} for k in grader.DIMENSIONS],
        "lowest": [{k: g[k] for k in ("grade_id", "url", "overall", "band", "page_type", "created_at")} for g in scored[:8]],
        "queue": store.rec_counts(org, pid),
        "batch": (store.batches(org, pid, limit=1) or [None])[0],
        "actual_citations": {"runs_30d": len(runs), "runs_citing_you": cited, "rate": round(cited / len(runs), 3) if runs else None},
        "model": {"status": (m or {}).get("status", "none"), "reason": (m or {}).get("reason")},
        "scoring_version": grader.SCORING_VERSION, "weights": {k: v["weight"] for k, v in grader.DIMENSIONS.items()},
        "concepts": CONCEPTS,
    }


def trends(org: str, pid: str, url: Optional[str] = None) -> Dict[str, Any]:
    if url:
        k = url_key(_norm_url(url)).split("?")[0]
        rows = [g for g in store.grades(org, pid, url_key=k, owner=None, limit=200) if g["source"] != "draft"]
        rows.reverse()
        cits = store.assessments(org, pid, url_key=k, limit=200)
        cits.reverse()
        return {"url": url, "series": [{k2: g[k2] for k2 in ("grade_id", "created_at", "overall", "dimensions", "source", "scoring_version")} for g in rows],
                "citation": [{"at": a["created_at"], "prompt": a["prompt_text"], "score": a["score"], "assessment_id": a["assessment_id"]} for a in cits]}
    bs = [b for b in store.batches(org, pid, limit=60) if b["status"] == "completed" and b.get("summary")]
    bs.reverse()
    return {"series": [{"batch_id": b["batch_id"], "at": b["finished_at"] or b["created_at"], "source": b["source"],
                        "pages": b["summary"].get("pages"), "average": b["summary"].get("average"),
                        "dimensions": b["summary"].get("dimensions"), "bands": b["summary"].get("bands")} for b in bs]}


def evidence(org: str, pid: str, gid: str) -> Dict[str, Any]:
    g = store.get_grade(org, pid, gid, with_inputs=True)
    inp = g.pop("inputs") or {}
    ctx = inp.get("ctx") or {}
    doc = g.pop("doc")
    return {**{k: v for k, v in g.items() if k != "result"}, "result": g["result"],
            "extraction": {"main_method": doc.get("main_method"), "headings": doc.get("headings"), "jsonld": doc.get("jsonld"),
                           "faq": doc.get("faq"), "tables": doc.get("tables"), "stats": doc.get("stats"),
                           "external_links": doc.get("external_links"), "dates": doc.get("dates"), "byline": doc.get("byline"),
                           "blocks": doc.get("blocks")[:400], "canonicals": doc.get("canonicals"), "metas": doc.get("metas")},
            "context": {k: v for k, v in ctx.items() if k not in ("robots_txt", "sitemap_urls")} | {
                "robots_txt": (ctx.get("robots_txt") or "")[:20000] if ctx.get("robots_txt") is not None else None,
                "sitemap_url_count": len(ctx["sitemap_urls"]) if ctx.get("sitemap_urls") is not None else None},
            "html_chars": len(inp.get("html") or ""), "html_truncated": bool(inp.get("html_truncated"))}


def source_html(org: str, pid: str, gid: str) -> str:
    g = store.get_grade(org, pid, gid, with_inputs=True)
    return ((g.get("inputs") or {}).get("html")) or ""


# ------------------------------------------------------------------------------ queue
def recheck(org: str, project: Dict[str, Any], rec_id: str, actor: Optional[str]) -> Any:
    """Coroutine that re-grades the recommendation's page (or re-assesses its prompt) to verify the fix."""
    rec = store.get_rec(org, project["project_id"], rec_id)
    if rec["kind"] == "citation":
        return assess(org, project, actor, prompt_id=rec.get("prompt_id"), prompt_text=rec.get("prompt_text"), url=rec["url"])
    return grade_live(org, project, rec["url"], actor, owner="own")


# ------------------------------------------------------------------------------ scheduler hook
async def scheduled_regrade(max_pages: int = 100, every_days: int = 7) -> Dict[str, int]:
    """Weekly: re-grade each project's graded pages live and retrain its citation model."""
    from app.workspace.store import get_registry

    cutoff = (datetime.now(timezone.utc) - timedelta(days=every_days)).isoformat()
    started = trained = 0
    with store._db() as c:
        pairs = c.execute("SELECT org_id, project_id, MAX(created_at) last FROM rd_grades WHERE source != 'draft' "
                          "GROUP BY org_id, project_id").fetchall()
    for r in pairs:
        if r["last"] >= cutoff:
            continue
        try:
            project = get_registry().get_project(r["org_id"], r["project_id"])
            await start_bulk(r["org_id"], project, "scheduler", source="regrade", limit=max_pages, trigger="scheduled")
            started += 1
            last = store.latest_model(r["org_id"], r["project_id"])
            if not last or last.get("trained_at", "") < cutoff:
                await train_model(r["org_id"], project, "scheduler")
                trained += 1
        except Exception as exc:  # noqa: BLE001 - one project does not stop the others
            logger.info("Scheduled readiness re-grade skipped %s: %s", r["project_id"], exc)
    return {"regrades_started": started, "models_trained": trained}
