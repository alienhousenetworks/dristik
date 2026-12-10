"""Live validation of the deployed files, and sitemap reading.

What is checked, per file the project manages: it is reachable (HTTP 200, no redirect off the host), it is
served as text, its syntax is valid, and which release it is (by content hash, ignoring line endings and
trailing spaces). For llms.txt the linked pages are fetched (sampled) for status, redirects, canonical and
noindex. The sitemap is read to check that the listed pages are in it and that robots.txt does not close
sitemap URLs to search crawlers. Nothing is guessed: a check that could not run is ``not_run`` with the reason.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urljoin, urlsplit

from app.agent_pages.service import url_key
from app.ai_files import llms as llms_mod
from app.ai_files import robots_policy as rp
from app.crawl.robots import declared_sitemaps

FetchFn = Callable[[str], Awaitable[Tuple[int, str, str, Dict[str, str]]]]
UA = "Mozilla/5.0 (compatible; DristikValidator/1.0; +https://dristik.ai/bot)"
MAX_LINKS = 40
MAX_SITEMAP_URLS = 5000
FILE_KEYS = {"robots_txt": "robots.txt", "llms_txt": "llms.txt", "llms_full_txt": "llms-full.txt"}


def normalise(text: Optional[str]) -> str:
    return "\n".join(line.rstrip() for line in (text or "").replace("\r\n", "\n").replace("﻿", "").split("\n")).strip() + "\n"


def norm_hash(text: Optional[str]) -> Optional[str]:
    return None if text is None else hashlib.sha256(normalise(text).encode()).hexdigest()


async def _default_fetch(url: str) -> Tuple[int, str, str, Dict[str, str]]:
    from app.agent_pages.service import fetch

    return await fetch(url, ua=UA, extra_headers={"Accept": "text/plain, text/markdown, text/html;q=0.8, */*;q=0.5"})


async def _safe(fetch: FetchFn, url: str) -> Tuple[Optional[int], str, str, Dict[str, str], Optional[str]]:
    try:
        status, final, body, headers = await fetch(url)
        return status, final, body, headers, None
    except Exception as exc:  # noqa: BLE001 - a network failure is a result, not a crash
        return None, url, "", {}, f"{exc.__class__.__name__}: {str(exc)[:160]}"


# ------------------------------------------------------------------------------ sitemaps
_LOC = re.compile(r"<(url|sitemap)>(.*?)</\1>", re.S | re.I)
_TAG = lambda name: re.compile(rf"<{name}>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</{name}>", re.S | re.I)  # noqa: E731
_LOC_TAG, _LASTMOD = _TAG("loc"), _TAG("lastmod")


async def read_sitemaps(base: str, robots_txt: Optional[str], fetch: Optional[FetchFn] = None) -> Dict[str, Any]:
    """URL key (without query) -> lastmod ('' when absent), plus the fetch result for each sitemap file."""
    fetch = fetch or _default_fetch
    queue = declared_sitemaps(robots_txt or "") or [urljoin(base, "/sitemap.xml")]
    seen: set = set()
    files: List[Dict[str, Any]] = []
    urls: Dict[str, str] = {}
    while queue and len(files) < 12 and len(urls) < MAX_SITEMAP_URLS:
        sm = queue.pop(0)
        if sm in seen:
            continue
        seen.add(sm)
        status, _final, body, headers, err = await _safe(fetch, sm)
        is_xml = "<urlset" in body[:2000] or "<sitemapindex" in body[:2000]
        files.append({"url": sm, "status": status, "error": err, "xml": is_xml,
                      "content_type": (headers or {}).get("content-type")})
        if status != 200 or not is_xml:
            continue
        for kind, block in _LOC.findall(body):
            loc = _LOC_TAG.search(block)
            if not loc:
                continue
            u = loc.group(1).strip()
            if kind.lower() == "sitemap":
                queue.append(u)
            elif len(urls) < MAX_SITEMAP_URLS:
                lm = _LASTMOD.search(block)
                try:
                    urls[url_key(u).split("?")[0]] = lm.group(1).strip() if lm else ""
                except ValueError:
                    continue
    return {"files": files, "urls": urls, "truncated": len(urls) >= MAX_SITEMAP_URLS}


# ------------------------------------------------------------------------------ links in llms.txt
_CANON = re.compile(r"<link[^>]+rel=[\"']?canonical[\"']?[^>]*>", re.I)
_HREF = re.compile(r"href=[\"']([^\"']+)[\"']", re.I)
_NOINDEX = re.compile(r"<meta[^>]+name=[\"']?robots[\"']?[^>]+content=[\"'][^\"']*noindex", re.I)


async def check_links(links: Sequence[str], fetch: FetchFn) -> Dict[str, Any]:
    sample = list(dict.fromkeys(links))[:MAX_LINKS]
    sem = asyncio.Semaphore(6)
    rows: List[Dict[str, Any]] = []

    async def one(u: str) -> None:
        async with sem:
            status, final, body, headers, err = await _safe(fetch, u)
        row: Dict[str, Any] = {"url": u, "status": status, "error": err, "final_url": final if final != u else None}
        if status == 200:
            m = _CANON.search(body or "")
            href = _HREF.search(m.group(0)).group(1) if m and _HREF.search(m.group(0)) else None
            row["canonical"] = urljoin(final, href) if href else None
            row["canonical_matches"] = None if not href else url_key(urljoin(final, href)) == url_key(u)
            row["noindex"] = bool(_NOINDEX.search(body or "")) or "noindex" in (headers.get("x-robots-tag") or "").lower()
            row["redirected"] = url_key(final) != url_key(u)
        rows.append(row)

    await asyncio.gather(*(one(u) for u in sample))
    rows.sort(key=lambda r: sample.index(r["url"]))
    return {
        "checked": len(rows), "total_links": len(set(links)),
        "broken": [r for r in rows if r["status"] is None or r["status"] >= 400],
        "redirected": [r for r in rows if r.get("redirected")],
        "canonical_mismatch": [r for r in rows if r.get("canonical_matches") is False],
        "noindex": [r for r in rows if r.get("noindex")],
        "rows": rows,
    }


# ------------------------------------------------------------------------------ the whole validation
def _detect(live_hash: Optional[str], key: str, hashes: Sequence[Dict[str, Any]],
            prefer: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The release whose file matches. Several releases can share a file; the published one wins, then the newest."""
    if not live_hash:
        return None
    ordered = sorted(hashes, key=lambda h: h["release_id"] != prefer)
    for h in ordered:
        if (h.get("hashes") or {}).get(f"{key}_norm") == live_hash:
            return {"release_id": h["release_id"], "version_no": h["version_no"]}
    return None


async def validate_live(project: Dict[str, Any], st: Dict[str, Any], published: Optional[Dict[str, Any]],
                        release_hashes: Sequence[Dict[str, Any]], *, fetch: Optional[FetchFn] = None) -> Dict[str, Any]:
    fetch = fetch or _default_fetch
    host = (project.get("primary_domain") or "").strip().lower()
    base = f"https://{host}"
    own = {host.removeprefix("www.")} | {(d.get("hostname") or "").lower().removeprefix("www.") for d in project.get("domains") or []}
    own.discard("")
    managed = {k: bool(st.get({"robots_txt": "manage_robots", "llms_txt": "manage_llms", "llms_full_txt": "manage_llms_full"}[k]))
               for k in FILE_KEYS}
    checks: List[Dict[str, Any]] = []

    def add(code: str, label: str, status: str, detail: str, file: Optional[str] = None, data: Any = None) -> None:
        checks.append({"code": code, "label": label, "status": status, "detail": detail, "file": file, "data": data})

    files: Dict[str, Dict[str, Any]] = {}
    for key, name in FILE_KEYS.items():
        status, final, body, headers, err = await _safe(fetch, f"{base}/{name}")
        ctype = (headers or {}).get("content-type", "")
        live_hash = norm_hash(body) if status == 200 else None
        detected = _detect(live_hash, key, release_hashes, (published or {}).get("release_id"))
        expected = None
        if published and published.get(key) is not None:
            expected = {"release_id": published["release_id"], "version_no": published["version_no"]}
        files[key] = {"file": name, "url": f"{base}/{name}", "status": status, "error": err, "final_url": final,
                      "content_type": ctype, "bytes": len(body.encode()) if status == 200 else 0, "sha256": live_hash,
                      "detected": detected, "expected": expected, "managed": managed[key],
                      "served_by_dristik": (headers or {}).get("x-ai-files-release")}
        files[key]["_body"] = body if status == 200 else None
        sev = "fail" if managed[key] else "info"
        if err:
            add("reachable", f"{name} reachable", sev, f"Could not fetch: {err}", name)
            continue
        if status != 200:
            add("reachable", f"{name} reachable", sev, f"HTTP {status}.", name)
            continue
        add("reachable", f"{name} reachable", "pass", "HTTP 200.", name)
        fh = (urlsplit(final).hostname or "").lower().removeprefix("www.")
        if final and url_key(final) != url_key(f"{base}/{name}"):
            add("redirect", f"{name} not redirected", "warn" if fh in own else "fail",
                f"Redirects to {final}." + ("" if fh in own else " Crawlers read robots.txt per host, so rules there do not apply here."), name)
        if "html" in ctype.lower() or re.match(r"\s*<(?:!doctype|html)", body, re.I):
            add("content_type", f"{name} served as text", "fail", f"Served as {ctype or 'HTML'}; this is usually a soft 404 page.", name)
            continue
        if ctype and not ctype.lower().startswith(("text/plain", "text/markdown")):
            add("content_type", f"{name} served as text", "warn", f"Content-Type is {ctype}; text/plain is expected.", name)
        else:
            add("content_type", f"{name} served as text", "pass", ctype or "no Content-Type header", name)
        if managed[key] and expected:
            if detected and detected["release_id"] == expected["release_id"]:
                add("release", f"{name} is the published release", "pass", f"Matches v{expected['version_no']}.", name)
            elif detected:
                add("release", f"{name} is the published release", "fail",
                    f"Live file is v{detected['version_no']}, but v{expected['version_no']} is published.", name)
            else:
                add("release", f"{name} is the published release", "fail",
                    f"Live file does not match any Dristik release (v{expected['version_no']} is published). "
                    "It was changed outside Dristik or not deployed yet.", name)

    robots_body = files["robots_txt"].get("_body")
    llms_body = files["llms_txt"].get("_body")
    links = re.findall(r"\]\((https?://[^)\s]+)\)", llms_body or "")

    if robots_body is not None:
        syn = rp.validate_syntax(robots_body)
        errs = [i for i in syn["issues"] if i["severity"] == "error"]
        warns = [i for i in syn["issues"] if i["severity"] == "warning"]
        add("robots_syntax", "robots.txt syntax", "fail" if errs else "warn" if warns else "pass",
            f"{len(errs)} error(s), {len(warns)} warning(s)." if (errs or warns) else "Valid.", "robots.txt", syn["issues"][:50])
    if llms_body is not None:
        v = llms_mod.validate(llms_body, own)
        add("llms_syntax", "llms.txt format", "pass" if not v["issues"] else "fail" if not v["valid"] else "warn",
            "; ".join(i["message"] for i in v["issues"]) or f"Valid, {v['links']} link(s).", "llms.txt", v)
    full_body = files["llms_full_txt"].get("_body")
    if full_body is not None:
        v = llms_mod.validate(full_body, own, full=True)
        add("llms_full_syntax", "llms-full.txt format", "pass" if not v["issues"] else "fail" if not v["valid"] else "warn",
            "; ".join(i["message"] for i in v["issues"]) or "Valid.", "llms-full.txt", v)
        if llms_body and llms_body.splitlines()[0:1] != full_body.splitlines()[0:1]:
            add("llms_titles", "llms.txt and llms-full.txt agree", "warn", "The two files have different titles.", "llms-full.txt")

    sm = await read_sitemaps(base, robots_body, fetch)
    reachable = [f for f in sm["files"] if f["status"] == 200 and f["xml"]]
    if not sm["files"]:
        add("sitemap", "Sitemap reachable", "not_run", "No sitemap declared or found.")
    elif not reachable:
        add("sitemap", "Sitemap reachable", "fail", f"{len(sm['files'])} sitemap(s) tried; none returned XML with HTTP 200.", data=sm["files"])
    else:
        bad = [f for f in sm["files"] if not (f["status"] == 200 and f["xml"])]
        add("sitemap", "Sitemap reachable", "warn" if bad else "pass",
            f"{len(reachable)} sitemap file(s), {len(sm['urls'])} URL(s)" + (f"; {len(bad)} failed" if bad else "") + ".", data=sm["files"])

    if links:
        lc = await check_links(links, fetch)
        add("llms_links", "Pages in llms.txt resolve", "fail" if lc["broken"] else "pass",
            f"{len(lc['broken'])} of {lc['checked']} checked link(s) broken" + (f" ({lc['total_links']} in total)" if lc["total_links"] > lc["checked"] else "") + ".",
            "llms.txt", lc["broken"][:20])
        add("llms_redirects", "Links point at final URLs", "warn" if lc["redirected"] else "pass",
            f"{len(lc['redirected'])} link(s) redirect.", "llms.txt", lc["redirected"][:20])
        add("llms_canonicals", "Links are canonical URLs", "warn" if lc["canonical_mismatch"] else "pass",
            f"{len(lc['canonical_mismatch'])} link(s) declare a different canonical.", "llms.txt", lc["canonical_mismatch"][:20])
        if lc["noindex"]:
            add("llms_noindex", "Linked pages are indexable", "warn", f"{len(lc['noindex'])} linked page(s) are noindex.", "llms.txt", lc["noindex"][:20])
        if sm["urls"]:
            missing = [u for u in links if url_key(u).split("?")[0] not in sm["urls"]]
            add("sitemap_consistency", "llms.txt pages are in the sitemap", "warn" if missing else "pass",
                f"{len(missing)} of {len(set(links))} linked page(s) are not in the sitemap.", "llms.txt", missing[:20])

    if robots_body is not None:
        sitemap_urls = ["https://" + k for k in list(sm["urls"])[:500]]
        found = rp.conflicts(None, robots_body, llms_urls=links, sitemap_urls=sitemap_urls)
        add("policy_conflicts", "Crawler policy has no conflicts",
            "fail" if any(c["severity"] == "error" for c in found) else "warn" if any(c["severity"] == "warning" for c in found) else "pass",
            f"{len(found)} finding(s)." if found else "None.", "robots.txt", found)

    for f in files.values():
        f.pop("_body", None)
    statuses = [c["status"] for c in checks]
    overall = "failed" if "fail" in statuses else "warning" if "warn" in statuses else "passed"
    managed_files = [k for k in FILE_KEYS if managed[k] and published and published.get(k) is not None]
    drift = any(not files[k]["detected"] or files[k]["detected"]["release_id"] != published["release_id"]
                for k in managed_files) if published else False
    detected_ids = {(files[k]["detected"] or {}).get("release_id") for k in managed_files}
    detected = next(iter(detected_ids)) if len(detected_ids) == 1 else None
    return {"status": overall, "drift": drift, "detected_release_id": detected, "base_url": base, "files": files,
            "checks": checks, "sitemap": {"files": sm["files"], "urls": len(sm["urls"]), "truncated": sm["truncated"]}}
