"""Universal command-bar search.

Classifies the query (domain, URL, keyword, brand) and returns ranked destinations. Projects,
competitors and audits of the caller's organization rank first; the query itself is never sent to
a paid provider here, so typing in the bar costs nothing.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlsplit

from app.workspace.hostnames import InvalidHostname, normalize_hostname
from app.workspace.markets import COUNTRIES

MAX_QUERY = 200
_DOMAINISH = re.compile(r"^[^\s/]+\.[a-z]{2,63}(?:[/:?#].*)?$", re.IGNORECASE)


def classify(query: str) -> Dict[str, Any]:
    q = (query or "").strip()[:MAX_QUERY]
    if not q:
        return {"kind": "empty", "query": q}
    looks_like_url = q.lower().startswith(("http://", "https://")) or bool(_DOMAINISH.match(q))
    if looks_like_url and " " not in q:
        try:
            host = normalize_hostname(q)
            text = q if "://" in q else "https://" + q
            path = urlsplit(text).path or ""
            if path not in ("", "/"):
                return {"kind": "url", "query": q, "hostname": host, "url": f"https://{host}{path}"}
            return {"kind": "domain", "query": q, "hostname": host}
        except InvalidHostname as exc:
            return {"kind": "invalid_domain", "query": q, "reason": str(exc)}
    return {"kind": "keyword", "query": q, "keyword": re.sub(r"\s+", " ", q).lower()}


def search(org_id: str, query: str, projects: List[Dict[str, Any]], *, country: Optional[str] = None) -> Dict[str, Any]:
    info = classify(query)
    market = (country or "").upper()
    market = market if market in COUNTRIES else None
    results: List[Dict[str, Any]] = []
    kind = info["kind"]

    def add(rtype: str, title: str, subtitle: str, route: str, score: float, **extra: Any) -> None:
        results.append({"type": rtype, "title": title, "subtitle": subtitle, "route": route, "score": score, **extra})

    q_lower = info["query"].lower()
    for p in projects:
        hosts = [d["hostname"] for d in p.get("domains") or []]
        brand = (p.get("brand") or {})
        names = [p["name"].lower(), (brand.get("brand_name") or "").lower(), *[a.lower() for a in brand.get("aliases") or []]]
        host_hit = kind in ("domain", "url") and info["hostname"] in hosts
        name_hit = q_lower and any(q_lower in n for n in names if n)
        prefix_hit = q_lower and any(h.startswith(q_lower) for h in hosts)
        if host_hit or name_hit or prefix_hit:
            add("project", p["name"], f"Project · {p['primary_domain']}", f"/?project={p['project_id']}",
                1.0 if host_hit else 0.8, project_id=p["project_id"])
        for c in p.get("competitors") or []:
            if (kind in ("domain", "url") and c["hostname"] == info.get("hostname")) or (q_lower and q_lower in c["hostname"]):
                add("competitor", c["name"], f"Competitor of {p['name']}",
                    f"/competitors?project={p['project_id']}&domain={quote(c['hostname'])}", 0.75,
                    project_id=p["project_id"], hostname=c["hostname"])

    if kind == "domain":
        host = info["hostname"]
        tracked = any(r["type"] == "project" and r["score"] == 1.0 for r in results)
        add("domain_overview", host, "Domain overview", f"/seo/domain-overview?domain={quote(host)}"
            + (f"&market={market}" if market else ""), 0.9, hostname=host)
        add("audit", f"Audit {host}", "Run a full SEO, GEO, AEO and CRO audit", f"/audits/new?url={quote('https://' + host)}",
            0.6, hostname=host)
        if not tracked:
            add("create_project", f"Track {host}", "Create a project for this domain", f"/onboarding?domain={quote(host)}",
                0.55, hostname=host)
        add("ai_visibility", f"AI visibility of {host}", "Public AI grader", f"/grader?domain={quote(host)}", 0.5, hostname=host)
    elif kind == "url":
        add("url_audit", info["url"], "On-page check for this URL", f"/seo/on-page?url={quote(info['url'])}", 0.9,
            url=info["url"])
        add("domain_overview", info["hostname"], "Domain overview", f"/seo/domain-overview?domain={quote(info['hostname'])}",
            0.7, hostname=info["hostname"])
    elif kind == "keyword":
        kw = info["keyword"]
        add("keyword_overview", kw, "Keyword overview: volume, difficulty, intent, SERP",
            f"/seo/keyword-research?q={quote(kw)}" + (f"&market={market}" if market else ""), 0.85, keyword=kw)
        add("prompt_research", kw, "AI prompt research for this topic", f"/geo/prompts?q={quote(kw)}", 0.7, keyword=kw)
        add("topic_finder", kw, "Content topics and questions", f"/content/topics?q={quote(kw)}", 0.6, keyword=kw)

    results.sort(key=lambda r: -r["score"])
    seen: set = set()
    unique = []
    for r in results:
        key = (r["type"], r["route"])
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return {"query": info["query"], "classification": info, "market": market, "results": unique[:12]}
