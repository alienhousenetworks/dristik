"""Media monitoring: where the brand is mentioned across news, blogs, forums and other sites.

Source: DataForSEO Content Analysis (a third-party web index), so every mention is
ESTIMATED_THIRD_PARTY. Mentions are stored per project with ``first_seen_at`` so "new this period"
and the timeline are real observations of when Dristik first saw them, not guesses.

* Sentiment is the provider's own text connotation estimate (shares of positive / negative /
  neutral). It is shown as the provider's estimate and never computed here.
* Whether a mention links to you is not reported by this index, so it is not claimed.
* Checks spend provider credits and run only when asked (one call per brand term, up to 3 terms).
"""
from __future__ import annotations

import json
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.research import client

SEARCH_PATH = "/v3/content_analysis/search/live"
MAX_TERMS = 3
LIMIT_PER_TERM = 100
PAGE_TYPES = ("news", "blogs", "message-boards", "organization", "ecommerce")

SCHEMA = """
CREATE TABLE IF NOT EXISTS project_media_mentions (
    org_id TEXT NOT NULL, project_id TEXT NOT NULL, url TEXT NOT NULL, term TEXT NOT NULL,
    domain TEXT, title TEXT, snippet TEXT, author TEXT, page_types TEXT NOT NULL DEFAULT '[]',
    published_at TEXT, domain_rank REAL, spam_score REAL, sentiment TEXT, sentiment_scores TEXT,
    country TEXT, language TEXT, first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id, url)
);
CREATE INDEX IF NOT EXISTS idx_media_first_seen ON project_media_mentions(org_id, project_id, first_seen_at);
CREATE TABLE IF NOT EXISTS project_media_checks (
    check_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, terms TEXT NOT NULL,
    status TEXT NOT NULL, reason TEXT, found INTEGER NOT NULL DEFAULT 0, new INTEGER NOT NULL DEFAULT 0,
    checked_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _conn() -> sqlite3.Connection:
    from app.workspace.db_schema import ensure_schema
    from app.workspace.store import get_registry

    path = get_registry().db_path
    conn = db_connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    ensure_schema(conn, path, "media", SCHEMA)
    return conn


def brand_terms(project: Dict[str, Any]) -> List[str]:
    """The brand name and aliases, else the domain's name (acme.io -> acme)."""
    brand = project.get("brand") or {}
    terms = [brand.get("brand_name") or ""] + list(brand.get("aliases") or [])
    terms = [t.strip() for t in terms if t and len(t.strip()) >= 2]
    if not terms:
        terms = [project["primary_domain"].split(".")[0]]
    seen, out = set(), []
    for t in terms:
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[:MAX_TERMS]


def _own(project: Dict[str, Any]) -> set:
    hosts = {d["hostname"] for d in project.get("domains") or []} | {project["primary_domain"]}
    return {h.lower().removeprefix("www.") for h in hosts}


def _sentiment(info: Dict[str, Any]) -> tuple:
    scores = info.get("connotation_types")
    if not isinstance(scores, dict):
        return None, None
    clean = {k: float(v) for k, v in scores.items() if k in ("positive", "negative", "neutral") and isinstance(v, (int, float))}
    if not clean:
        return None, None
    return max(clean, key=clean.get), clean


def parse_items(items: List[Dict[str, Any]], term: str, own: set) -> List[Dict[str, Any]]:
    out = []
    for it in items:
        url = it.get("url")
        domain = (it.get("domain") or it.get("main_domain") or "").lower().removeprefix("www.")
        if not url or any(domain == o or domain.endswith("." + o) for o in own):
            continue
        info = it.get("content_info") or {}
        label, scores = _sentiment(info)
        out.append({
            "url": url[:1000], "term": term, "domain": domain or None,
            "title": (info.get("title") or info.get("main_title") or "")[:300] or None,
            "snippet": (info.get("snippet") or "")[:600] or None,
            "author": (info.get("author") or "")[:120] or None,
            "page_types": [p for p in it.get("page_types") or [] if isinstance(p, str)][:5],
            "published_at": info.get("date_published"),
            "domain_rank": it.get("domain_rank"), "spam_score": it.get("spam_score"),
            "sentiment": label, "sentiment_scores": scores,
            "country": it.get("country"), "language": it.get("language") or info.get("language"),
        })
    return out


def check(org_id: str, project: Dict[str, Any], *, terms: Optional[List[str]] = None) -> Dict[str, Any]:
    """Fetch mentions now (provider credits apply) and store them."""
    terms = [t.strip() for t in (terms or brand_terms(project)) if t and t.strip()][:MAX_TERMS]
    if not terms:
        raise ValueError("Add a brand name to the project first.")
    own = _own(project)
    found: List[Dict[str, Any]] = []
    statuses = []
    for term in terms:
        res = client.call(org_id, SEARCH_PATH, [{"keyword": term, "search_mode": "as_is", "limit": LIMIT_PER_TERM,
                                                 "order_by": ["content_info.date_published,desc"]}],
                          ttl=timedelta(hours=12))
        statuses.append(res)
        if res["status"] == "ESTIMATED":
            found += parse_items(client.first_items(res), term, own)
    failed = next((r for r in statuses if r["status"] != "ESTIMATED"), None)
    now = _now()
    new = 0
    with _conn() as conn:
        for m in found:
            cur = conn.execute(
                "INSERT INTO project_media_mentions (org_id, project_id, url, term, domain, title, snippet, author, page_types, "
                "published_at, domain_rank, spam_score, sentiment, sentiment_scores, country, language, first_seen_at, last_seen_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(org_id, project_id, url) DO UPDATE SET "
                "last_seen_at = excluded.last_seen_at, title = COALESCE(excluded.title, title), "
                "sentiment = COALESCE(excluded.sentiment, sentiment), sentiment_scores = COALESCE(excluded.sentiment_scores, sentiment_scores)",
                (org_id, project["project_id"], m["url"], m["term"], m["domain"], m["title"], m["snippet"], m["author"],
                 json.dumps(m["page_types"]), m["published_at"], m["domain_rank"], m["spam_score"], m["sentiment"],
                 json.dumps(m["sentiment_scores"]) if m["sentiment_scores"] else None, m["country"], m["language"], now, now))
            if conn.execute("SELECT first_seen_at FROM project_media_mentions WHERE org_id = ? AND project_id = ? AND url = ?",
                            (org_id, project["project_id"], m["url"])).fetchone()["first_seen_at"] == now:
                new += 1
        status = "COMPLETED" if not failed else ("PARTIAL" if found else failed["status"])
        conn.execute("INSERT INTO project_media_checks (check_id, org_id, project_id, terms, status, reason, found, new, checked_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (f"mck_{uuid.uuid4().hex[:12]}", org_id, project["project_id"], json.dumps(terms), status,
                      failed.get("reason") if failed else None, len(found), new, now))
    out = {"status": status, "terms": terms, "found": len(found), "new": new, "checked_at": now}
    if failed:
        out.update({"provider_status": failed["status"], "reason": failed.get("reason"), "action": failed.get("action")})
    return out


def report(org_id: str, project: Dict[str, Any], *, days: int = 30, page_type: Optional[str] = None,
           sentiment: Optional[str] = None, limit: int = 100) -> Dict[str, Any]:
    pid = project["project_id"]
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with _conn() as conn:
        checks = [dict(r) for r in conn.execute(
            "SELECT * FROM project_media_checks WHERE org_id = ? AND project_id = ? ORDER BY checked_at DESC LIMIT 10", (org_id, pid))]
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM project_media_mentions WHERE org_id = ? AND project_id = ? ORDER BY COALESCE(published_at, first_seen_at) DESC",
            (org_id, pid))]
    terms = brand_terms(project)
    if not checks:
        return {"status": "NOT_CONFIGURED", "reason": "Run a mention check to start monitoring "
                                                      f"{', '.join(terms)} across news, blogs and forums.",
                "terms": terms, "checks": [], "mentions": [], "summary": None}
    if not any(c["status"] in ("COMPLETED", "PARTIAL") for c in checks):
        last = checks[0]
        return {"status": last["status"], "reason": last["reason"] or "The last mention check did not complete.",
                "terms": terms, "checks": checks, "mentions": [], "summary": None,
                "action": {"type": "connect", "provider": client.PROVIDER} if last["status"] == "NOT_CONNECTED" else None}
    for r in rows:
        r["page_types"] = json.loads(r["page_types"] or "[]")
        r["sentiment_scores"] = json.loads(r["sentiment_scores"]) if r["sentiment_scores"] else None
    period = [r for r in rows if (r["published_at"] or r["first_seen_at"]) >= since]
    new = [r for r in rows if r["first_seen_at"] >= since]
    by_type: Dict[str, int] = {}
    for r in period:
        for t in r["page_types"] or ["other"]:
            by_type[t] = by_type.get(t, 0) + 1
    with_sent = [r for r in period if r["sentiment"]]
    sent = {k: sum(1 for r in with_sent if r["sentiment"] == k) for k in ("positive", "neutral", "negative")}
    sources: Dict[str, Dict[str, Any]] = {}
    for r in period:
        if r["domain"]:
            s = sources.setdefault(r["domain"], {"domain": r["domain"], "mentions": 0, "domain_rank": r["domain_rank"]})
            s["mentions"] += 1
    weeks: Dict[str, int] = {}
    for r in period:
        ts = r["published_at"] or r["first_seen_at"]
        try:
            d = datetime.fromisoformat(str(ts).replace("Z", "+00:00").replace(" +", "+"))
        except ValueError:
            continue
        wk = (d - timedelta(days=d.weekday())).date().isoformat()
        weeks[wk] = weeks.get(wk, 0) + 1
    listed = [r for r in rows if (not page_type or page_type in (r["page_types"] or []))
              and (not sentiment or r["sentiment"] == sentiment)]
    return {
        "status": "ESTIMATED", "reason": None, "terms": terms, "checks": checks,
        "summary": {
            "period_days": days, "mentions_in_period": len(period), "new_in_period": len(new), "total_stored": len(rows),
            "by_page_type": dict(sorted(by_type.items(), key=lambda kv: -kv[1])),
            "sentiment": {**sent, "with_estimate": len(with_sent), "without_estimate": len(period) - len(with_sent)},
            "top_sources": sorted(sources.values(), key=lambda s: (-s["mentions"], -(s["domain_rank"] or 0)))[:15],
            "weekly": [{"week": w, "mentions": n} for w, n in sorted(weeks.items())],
        },
        "mentions": listed[:max(1, min(limit, 500))],
        "evidence": {"class": "ESTIMATED_THIRD_PARTY", "source": "DataForSEO Content Analysis index",
                     "note": "Mentions found in a third-party web index. Sentiment is the provider's connotation estimate. "
                             "‘New’ means first seen by Dristik in the period. Link status is not reported by this index."},
    }
