"""Link status checks: up to N links per page, deduplicated across the site.

For each deep-analysed page, its first `per_page` links are candidates (internal first,
then external). Candidates are deduplicated site-wide, URLs already fetched by the crawl
are skipped (their status is known), and the rest get one HEAD request each (GET when
HEAD is refused). Redirects are recorded, not followed. Every URL is SSRF-checked.
"""
from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set
from urllib.parse import urlparse

import httpx

from app.core.security.ssrf import is_safe_url

_SKIP_SCHEMES = ("mailto:", "tel:", "javascript:", "data:", "#")


def collect_link_candidates(
    pages: Sequence[Any], *, per_page: int, already_known: Iterable[str] = ()
) -> Dict[str, List[str]]:
    """URL -> source pages, taking at most `per_page` links from each page."""
    known: Set[str] = {u.rstrip("/") for u in already_known}
    sources: Dict[str, List[str]] = defaultdict(list)
    for p in pages:
        src = getattr(p, "url", "") or ""
        links = list(getattr(p, "internal_links", None) or []) + list(getattr(p, "external_links", None) or [])
        taken = 0
        for link in links:
            if taken >= per_page:
                break
            if not isinstance(link, str) or link.startswith(_SKIP_SCHEMES):
                continue
            url = link.split("#")[0]
            if urlparse(url).scheme not in ("http", "https"):
                continue
            taken += 1
            if url.rstrip("/") in known:
                continue
            if src not in sources[url]:
                sources[url].append(src)
    return dict(sources)


async def check_links(
    sources: Dict[str, List[str]],
    *,
    max_checks: int,
    base_domain: str = "",
    concurrency: int = 8,
    requests_per_second: float = 6.0,
    max_requests_per_second: Optional[float] = None,
    timeout: float = 8.0,
    user_agent: str = "DristikLinkCheckBot/1.0",
    fetcher: Optional[Any] = None,
) -> Dict[str, Any]:
    """HEAD-check up to `max_checks` URLs (internal first, most-linked first)."""
    def is_internal(u: str) -> bool:
        host = urlparse(u).netloc.lower().removeprefix("www.")
        return bool(base_domain) and host == base_domain.lower().removeprefix("www.")

    ranked = sorted(sources, key=lambda u: (not is_internal(u), -len(sources[u])))
    targets = ranked[: max(0, int(max_checks))]
    from app.crawl.rate_limit import AdaptiveRateLimiter

    sem = asyncio.Semaphore(max(1, concurrency))
    limiter = AdaptiveRateLimiter(
        start_rps=requests_per_second,
        max_rps=max(requests_per_second, float(max_requests_per_second or requests_per_second)),
    )

    async def throttle() -> None:
        await limiter.wait()

    async def one(client: Optional[httpx.AsyncClient], url: str) -> Dict[str, Any]:
        row: Dict[str, Any] = {"url": url, "internal": is_internal(url), "linked_from": sources[url][:5]}
        async with sem:
            try:
                if fetcher is not None:
                    res = fetcher(url)
                    row["status_code"] = int(await res if asyncio.iscoroutine(res) else res)
                    return row
                ok, reason = await asyncio.to_thread(is_safe_url, url)
                if not ok:
                    row["skipped"] = "SSRF_BLOCKED"
                    return row
                await throttle()
                assert client is not None
                t0 = time.monotonic()
                try:
                    resp = await client.head(url, follow_redirects=False, timeout=timeout)
                except httpx.TimeoutException:
                    if is_internal(url):
                        limiter.report(None)
                    raise
                if is_internal(url):
                    # Only the customer's own server drives the rate; slow third-party sites don't.
                    limiter.report(resp.status_code, time.monotonic() - t0, resp.headers.get("retry-after"))
                if resp.status_code in (405, 501):
                    async with client.stream("GET", url, follow_redirects=False, timeout=timeout) as r2:
                        resp_status, location = r2.status_code, r2.headers.get("location")
                else:
                    resp_status, location = resp.status_code, resp.headers.get("location")
                row["status_code"] = resp_status
                if location:
                    row["location"] = location
            except Exception as exc:
                row["error"] = type(exc).__name__
        return row

    if fetcher is not None:
        rows = list(await asyncio.gather(*[one(None, u) for u in targets]))
    else:
        async with httpx.AsyncClient(headers={"User-Agent": user_agent}) as client:
            rows = list(await asyncio.gather(*[one(client, u) for u in targets]))

    broken = [r for r in rows if int(r.get("status_code") or 0) >= 400]
    redirects = [r for r in rows if 300 <= int(r.get("status_code") or 0) < 400]
    errors = [r for r in rows if r.get("error")]
    return {
        "candidates": len(sources),
        "checked": len(rows),
        "max_checks": max_checks,
        "not_checked_over_budget": max(0, len(sources) - len(targets)),
        "broken_internal": [r for r in broken if r["internal"]][:100],
        "broken_external": [r for r in broken if not r["internal"]][:100],
        "broken_internal_count": sum(1 for r in broken if r["internal"]),
        "broken_external_count": sum(1 for r in broken if not r["internal"]),
        "internal_redirects": [r for r in redirects if r["internal"]][:100],
        "internal_redirect_count": sum(1 for r in redirects if r["internal"]),
        "unreachable_count": len(errors),
        "rate": limiter.stats(),
    }
