"""
Keyword cannibalisation gate: does a page on the customer's site already compete for this topic?

Publishing a second page for a query the site already ranks for splits signals between the two pages,
and often both rank worse. When an existing page already earns impressions for the target query, the
better move is to improve that page (an update), not to publish a new one.

Evidence, strongest first:
1. Search Console: pages with impressions for searches containing the target keyword (last 90 days).
2. The whole-site index from the deep crawl: pages whose title or H1 states the same topic.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlsplit

_STOP = set("a an and are for from how in is of on or the to what with your best vs".split())
MIN_IMPRESSIONS = 100
TOPIC_SIMILARITY = 0.6


def _tokens(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in _STOP and len(w) > 1}


def _similar(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


def _path(url: Optional[str]) -> str:
    return (urlsplit(url or "").path.rstrip("/") or "/").lower()


def _gsc_rows(org_id: str, domain: str, keyword: str) -> Optional[List[Dict[str, Any]]]:
    from app.connectors.google.google_api import query_pages_for_query, resolve_search_console_site
    from app.monitoring.outcome_measurement import _gsc_token

    token, _ = _gsc_token(org_id, domain)
    if not token:
        return None
    site = resolve_search_console_site(token, domain)
    end = date.today() - timedelta(days=3)
    return query_pages_for_query(token, site, keyword, (end - timedelta(days=90)).isoformat(), end.isoformat())


def _index_rows(org_id: str, domain: str) -> List[Dict[str, Any]]:
    from app.core.config import data_path, settings
    from app.crawl_orchestration import DeepCrawlStore

    store = DeepCrawlStore(settings.AUTH_DATABASE_PATH or data_path("dristik.db"))
    with store._connect() as db:
        return [dict(r) for r in db.execute(
            "SELECT url, title, h1 FROM site_pages WHERE org_id=? AND origin LIKE ? AND http_status=200 AND noindex=0",
            (org_id, f"%://{domain}%"))]


def check(org_id: str, domain: str, *, keyword: str, title: str, target_url: Optional[str], mode: str,
          gsc: Optional[Callable[..., Optional[List[Dict[str, Any]]]]] = None,
          index: Optional[Callable[..., List[Dict[str, Any]]]] = None) -> Dict[str, Any]:
    keyword = (keyword or "").strip()
    if not keyword:
        return {"status": "not_run", "summary": "No target keyword or prompt, so competing pages cannot be identified.", "findings": []}
    own = _path(target_url) if target_url else None
    findings: List[Dict[str, Any]] = []
    sources = []

    try:
        rows = (gsc or _gsc_rows)(org_id, domain, keyword)
    except Exception as exc:  # noqa: BLE001 - a read failure is reported, never a pass
        rows = None
        findings.append({"severity": "info", "message": f"Search Console could not be read: {type(exc).__name__}."})
    if rows is not None:
        sources.append("Search Console (90 days)")
        for r in sorted(rows, key=lambda r: -r["impressions"]):
            if own and _path(r["page"]) == own:
                continue
            if r["impressions"] < MIN_IMPRESSIONS:
                continue
            ranking = r.get("position") is not None and r["position"] <= 20
            findings.append({
                "severity": "fail" if ranking and mode != "update" else "warn",
                "url": r["page"],
                "message": (f"{r['page']} already earns {int(r['impressions'])} impressions and {int(r['clicks'])} clicks for "
                            f"searches containing “{keyword}” (average position {r['position']:.1f}). "
                            + ("Improve that page instead of publishing a competing one, or set it as this piece's target."
                               if mode != "update" else "Make sure the two pages serve clearly different intents.")),
            })

    try:
        pages = (index or _index_rows)(org_id, domain)
    except Exception:
        pages = []
    if pages:
        sources.append(f"site index ({len(pages)} pages)")
        flagged = {f.get("url") and _path(f["url"]) for f in findings}
        for p in pages:
            if (own and _path(p["url"]) == own) or _path(p["url"]) in flagged:
                continue
            sim = max(_similar(keyword, p.get("title") or ""), _similar(keyword, p.get("h1") or ""),
                      _similar(title, p.get("title") or ""), _similar(title, p.get("h1") or ""))
            if sim >= TOPIC_SIMILARITY:
                findings.append({"severity": "warn", "url": p["url"],
                                 "message": f"{p['url']} covers the same topic (“{p.get('title') or p.get('h1')}”, similarity {sim:.0%}). "
                                            "Consider updating it or linking the two with distinct intents."})

    if not sources:
        return {"status": "not_run", "findings": findings,
                "summary": "Connect Search Console or run a deep crawl to check whether an existing page already targets this topic."}
    competing = [f for f in findings if f["severity"] in ("fail", "warn")]
    status = "fail" if any(f["severity"] == "fail" for f in findings) else "warn" if competing else "pass"
    return {"status": status, "findings": findings[:15], "competing_pages": [f["url"] for f in competing][:15],
            "summary": (f"{len(competing)} existing page(s) already compete for “{keyword}”" if competing
                        else f"No existing page competes for “{keyword}”") + f" (checked: {', '.join(sources)})."}
