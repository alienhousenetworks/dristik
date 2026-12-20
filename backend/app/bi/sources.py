"""Dataset fetchers: fixed, parameterised reads scoped to one organisation and project.

Each fetcher returns ``{"rows": [...], "status", "reason", "last_data_at", "rows_scanned", "notes", "window"}``.
Rows carry dimension keys (see ``catalog.DIMENSIONS``) and the fields metrics aggregate. Nothing missing is
filled with zero: a source that is not connected or has no data says so in ``status`` and ``reason``.

The caller (``engine``) supplies ``org`` and ``project`` from the authenticated request; a query plan cannot
name or change them. Every statement below binds org/project as parameters, never by string formatting.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from app.db.compat import connect as db_connect
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)
ROW_CAP = 200_000

MEASURED, NOT_CONNECTED, NOT_MEASURED, UNAVAILABLE, NOT_CONFIGURED = "MEASURED", "NOT_CONNECTED", "NOT_MEASURED", "UNAVAILABLE", "NOT_CONFIGURED"
LEAD_WORDS = ("lead", "signup", "sign_up", "sign-up", "register", "contact", "demo", "form", "quote", "trial", "subscribe")
SEARCH_HOSTS = ("google.", "bing.", "duckduckgo.", "yahoo.", "ecosia.", "baidu.", "yandex.", "naver.", "brave.")
SOCIAL_HOSTS = ("facebook.", "instagram.", "linkedin.", "twitter.", "x.com", "t.co", "reddit.", "youtube.", "tiktok.", "pinterest.")


def _registry_conn() -> sqlite3.Connection:
    from app.workspace.store import get_registry

    c = db_connect(get_registry().db_path, timeout=15)
    c.row_factory = sqlite3.Row
    return c


def _rows(conn: sqlite3.Connection, sql: str, args: tuple) -> List[sqlite3.Row]:
    try:
        return conn.execute(sql, args).fetchall()
    except sqlite3.OperationalError as exc:  # table not created yet: the feature has never stored data
        if "no such table" in str(exc) or "no such column" in str(exc):
            return []
        raise


def _out(rows: List[Dict[str, Any]], *, status: Optional[str] = None, reason: Optional[str] = None, last: Optional[str] = None,
         notes: Optional[List[str]] = None, window: Optional[Dict[str, Any]] = None, scanned: Optional[int] = None) -> Dict[str, Any]:
    st = status or (MEASURED if rows else NOT_MEASURED)
    return {"rows": rows, "status": st, "reason": reason, "last_data_at": last, "rows_scanned": scanned if scanned is not None else len(rows),
            "notes": notes or [], "window": window}


def path_of(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    s = urlsplit(url if "://" in url else f"https://x{url if url.startswith('/') else '/' + url}")
    return (s.path or "/").rstrip("/") or "/"


def page_label(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    s = urlsplit(url if "://" in url else f"https://{url}")
    return f"{s.netloc}{(s.path or '/').rstrip('/') or '/'}"


def brand_label(project: Dict[str, Any]) -> str:
    b = project.get("brand") or {}
    return (b.get("brand_name") if isinstance(b, dict) else None) or project.get("name") or project["primary_domain"]


def competitors(project: Dict[str, Any]) -> Dict[str, str]:
    return {c["hostname"]: (c.get("name") or c["hostname"]) for c in project.get("competitors") or [] if c.get("status", "ACTIVE") == "ACTIVE"}


def engine_label(key: Optional[str]) -> Optional[str]:
    if not key:
        return None
    try:
        from app.ai_visibility.engines import ENGINES

        e = ENGINES.get(key)
        if e:
            return e.name
    except Exception:  # noqa: BLE001
        pass
    names = {"chatgpt": "ChatGPT", "openai": "ChatGPT", "gemini": "Gemini", "claude": "Claude", "perplexity": "Perplexity", "copilot": "Copilot",
             "grok": "Grok", "deepseek": "DeepSeek", "google_ai_overview": "Google AI Overview", "ai_overview": "Google AI Overview",
             "google_ai_mode": "Google AI Mode", "meta": "Meta AI"}
    return names.get(str(key).lower(), str(key))


def _prompt_meta(conn: sqlite3.Connection, org: str, pid: str) -> Dict[str, Dict[str, Any]]:
    out = {}
    for r in _rows(conn, "SELECT * FROM project_prompts WHERE org_id=? AND project_id=?", (org, pid)):
        d = dict(r)
        try:
            tags = json.loads(d.get("tags_json") or "[]")
        except ValueError:
            tags = []
        out[d["prompt_id"]] = {"text": d["prompt_text"], "tags": [str(t) for t in tags if t] or None, "campaign": d.get("campaign") or None}
    return out


# ------------------------------------------------------------------------------ AI visibility
def ai_visibility(org: str, project: Dict[str, Any], start: str, end: str, **_: Any) -> Dict[str, Any]:
    try:
        from app.ai_visibility import store as aiv

        with aiv.connect():  # makes sure the schema (and later columns) exist
            pass
    except Exception:  # noqa: BLE001
        pass
    pid = project["project_id"]
    brand = brand_label(project)
    comps = competitors(project)
    with _registry_conn() as c:
        meta = _prompt_meta(c, org, pid)
        rows = _rows(c, "SELECT observation_id, prompt_id, prompt_text, engine_key, req_country, req_city, req_language, status, brand_mentioned, "
                        "brand_recommended, brand_cited, brand_position, brand_citation_position, sentiment_score, extraction_json, observed_at "
                        "FROM ai_visibility_observations WHERE org_id=? AND project_id=? AND observed_at>=? AND observed_at<? "
                        "ORDER BY observed_at DESC LIMIT ?", (org, pid, start, end, ROW_CAP))
        last = _rows(c, "SELECT MAX(observed_at) m FROM ai_visibility_observations WHERE org_id=? AND project_id=?", (org, pid))
    out: List[Dict[str, Any]] = []
    for r in rows:
        pm = meta.get(r["prompt_id"]) or {}
        base = {"date": r["observed_at"][:10], "observed_at": r["observed_at"], "observation_id": r["observation_id"],
                "ai_engine": engine_label(r["engine_key"]), "engine_key": r["engine_key"], "prompt": pm.get("text") or r["prompt_text"],
                "prompt_id": r["prompt_id"], "prompt_tag": pm.get("tags"), "campaign": pm.get("campaign"),
                "country": (r["req_country"] or None), "city": (r["req_city"] or None), "language": (r["req_language"] or None), "status": r["status"]}
        valid = r["status"] == "SUCCESS"
        score = r["sentiment_score"]
        out.append({**base, "competitor": brand, "is_own": 1, "mentioned": _b(r["brand_mentioned"]), "recommended": _b(r["brand_recommended"]),
                    "cited": _b(r["brand_cited"]), "position": r["brand_position"], "citation_position": r["brand_citation_position"],
                    "sentiment_100": None if score is None else round(50 + 50 * float(score), 1)})
        try:
            ext = json.loads(r["extraction_json"] or "null") or {}
        except ValueError:
            ext = {}
        found = {(x.get("hostname") or ""): x for x in ext.get("competitors") or []}
        for host, name in comps.items():
            x = found.get(host)
            if x is None and not (valid and ext):
                vals = {"mentioned": None, "recommended": None, "cited": None, "position": None, "citation_position": None}
            else:
                x = x or {}
                vals = {"mentioned": 1 if x.get("mentioned") else 0, "recommended": 1 if x.get("recommended") else 0, "cited": 1 if x.get("cited") else 0,
                        "position": x.get("position") if x.get("mentioned") else None, "citation_position": x.get("citation_position") if x.get("cited") else None}
            out.append({**base, "competitor": name, "is_own": 0, **vals, "sentiment_100": None})
    notes = [f"Only the newest {ROW_CAP:,} observations in the period were read."] if len(rows) >= ROW_CAP else []
    return _out(out, last=(last[0]["m"] if last else None), notes=notes, scanned=len(rows),
                reason=None if rows else "No AI visibility observations in this period. Turn on monitoring under AI Visibility.")


def _b(v: Any) -> Optional[int]:
    return None if v is None else int(bool(v))


# ------------------------------------------------------------------------------ AI citations
def ai_citations(org: str, project: Dict[str, Any], start: str, end: str, **_: Any) -> Dict[str, Any]:
    pid = project["project_id"]
    comps = competitors(project)
    with _registry_conn() as c:
        meta = _prompt_meta(c, org, pid)
        rows = _rows(c, "SELECT citation_id, observation_id, prompt_id, engine_key, location_key, observed_at, url, canonical_url, domain, title, "
                        "position, category_at_observation, ownership, competitor_host, brand_mentioned, competitors_mentioned_json, "
                        "competitors_cited_json FROM ai_visibility_citations WHERE org_id=? AND project_id=? AND observed_at>=? AND observed_at<? "
                        "ORDER BY observed_at DESC LIMIT ?", (org, pid, start, end, ROW_CAP))
        last = _rows(c, "SELECT MAX(observed_at) m FROM ai_visibility_citations WHERE org_id=? AND project_id=?", (org, pid))
    out = []
    for r in rows:
        country, place, lang = ((r["location_key"] or "") + "||").split("|")[:3]
        try:
            cm = json.loads(r["competitors_mentioned_json"] or "[]") + json.loads(r["competitors_cited_json"] or "[]")
        except ValueError:
            cm = []
        host = r["competitor_host"]
        out.append({"date": r["observed_at"][:10], "observed_at": r["observed_at"], "observation_id": r["observation_id"], "citation_id": r["citation_id"],
                    "ai_engine": engine_label(r["engine_key"]), "prompt": (meta.get(r["prompt_id"]) or {}).get("text"), "prompt_id": r["prompt_id"],
                    "country": country or None, "city": (place if place and not place.startswith("@") else None), "language": lang or None,
                    "domain": r["domain"], "page": page_label(r["canonical_url"] or r["url"]), "url": r["url"], "title": r["title"],
                    "position": r["position"], "source_category": (r["category_at_observation"] or "UNKNOWN").lower(), "ownership": r["ownership"],
                    "competitor": comps.get(host, host) if host else None,
                    "competitor_gap": 1 if (r["ownership"] == "third_party" and not r["brand_mentioned"] and cm) else 0})
    return _out(out, last=(last[0]["m"] if last else None), scanned=len(rows),
                reason=None if rows else "No AI citations were recorded in this period.")


# ------------------------------------------------------------------------------ fan-outs
def prompt_fanouts(org: str, project: Dict[str, Any], start: str, end: str, **_: Any) -> Dict[str, Any]:
    with _registry_conn() as c:
        rows = _rows(c, "SELECT parent_text, engine_key, source_type, query_key, query_text, first_seen, last_seen, times_seen FROM jrn_fanouts "
                        "WHERE org_id=? AND project_id=? AND last_seen>=? AND first_seen<? LIMIT ?", (org, project["project_id"], start, end, ROW_CAP))
    out = [{"date": r["first_seen"][:10], "prompt": r["parent_text"], "ai_engine": engine_label(r["engine_key"]) if r["engine_key"] else None,
            "source_type": r["source_type"], "query": r["query_key"], "query_text": r["query_text"], "times_seen": r["times_seen"]} for r in rows]
    return _out(out, last=max((r["last_seen"] for r in rows), default=None),
                reason=None if rows else "No prompt fan-outs observed in this period (run Journeys to collect them).")


# ------------------------------------------------------------------------------ rankings
def rankings(org: str, project: Dict[str, Any], start: str, end: str, **_: Any) -> Dict[str, Any]:
    with _registry_conn() as c:
        rows = _rows(c, "SELECT keyword, country, device, checked_at, position, url, ai_overview_present, ai_overview_cited FROM project_rank_checks "
                        "WHERE org_id=? AND project_id=? AND checked_at>=? AND checked_at<? LIMIT ?", (org, project["project_id"], start, end, ROW_CAP))
        last = _rows(c, "SELECT MAX(checked_at) m FROM project_rank_checks WHERE org_id=? AND project_id=?", (org, project["project_id"]))
    out = [{"date": r["checked_at"][:10], "observed_at": r["checked_at"], "keyword": r["keyword"], "country": r["country"], "device": r["device"],
            "page": page_label(r["url"]), "position": r["position"], "ranked": 1 if r["position"] is not None else 0,
            "top10": 1 if r["position"] is not None and r["position"] <= 10 else 0, "ai_overview": int(bool(r["ai_overview_present"])),
            "ai_overview_cited": int(bool(r["ai_overview_cited"]))} for r in rows]
    return _out(out, last=(last[0]["m"] if last else None), reason=None if rows else "No rank checks in this period. Track keywords in Position Tracking.")


# ------------------------------------------------------------------------------ Search Console and GA4 (windowed snapshots)
WINDOWS = (7, 28, 90)
GSC_TYPES = {frozenset(): None, frozenset({"keyword"}): "query", frozenset({"page"}): "page", frozenset({"country"}): "country",
             frozenset({"device"}): "device", frozenset({"keyword", "page"}): "query_page"}


def snap_window(days: int) -> int:
    return next((w for w in WINDOWS if w >= days), 90)


def _snapshot(org: str, project: Dict[str, Any], provider: str, days: int) -> Dict[str, Any]:
    from app.workspace import search_performance as sp

    return sp._source(org, project, provider, snap_window(days))


def search_console(org: str, project: Dict[str, Any], start: str, end: str, *, dims: Optional[List[str]] = None, comparison: str = "current",
                   days: int = 28, **_: Any) -> Dict[str, Any]:
    from app.workspace import search_performance as sp

    want = frozenset(d for d in dims or [])
    if want not in GSC_TYPES:
        return _out([], status=UNAVAILABLE, reason="Search Console data is stored one breakdown at a time (keyword, page, country or device, "
                                                    "or keyword with page). Choose one of those.")
    mtype = GSC_TYPES[want]
    if mtype == "query_page" and comparison != "current":
        return _out([], status=UNAVAILABLE, reason="Search Console does not store a previous window for keyword-with-page rows.")
    src = _snapshot(org, project, sp.GSC, days)
    snap = src.get("snapshot") or {}
    win = {"days": snap_window(days), "start": snap.get("period_start"), "end": snap.get("period_end"), "comparison": comparison}
    notes = []
    if snap_window(days) != days:
        notes.append(f"Search Console is stored in 7, 28 and 90-day windows; the {snap_window(days)}-day window ending "
                     f"{(snap.get('period_end') or '?')[:10]} was used for the requested {days} days.")
    if src.get("status") not in (MEASURED, "STALE"):
        return _out([], status=src.get("status") or NOT_CONNECTED, reason=src.get("reason"), window=win, notes=notes)
    if src.get("status") == "STALE":
        notes.append(src.get("reason") or "The stored data is stale.")
    rows: List[Dict[str, Any]] = []
    recs = src.get("records") or []
    if mtype is None:
        tot = {r.metric: r.value for r in recs if r.metric in ("clicks", "impressions", "average_position") and sp._cmp(r) == comparison}
        if tot:
            rows.append({"clicks": tot.get("clicks"), "impressions": tot.get("impressions"), "position": tot.get("average_position")})
    else:
        for r in recs:
            if r.metric != "search_analytics_row" or r.metric_type != mtype or sp._cmp(r) != comparison:
                continue
            m = r.metadata or {}
            rows.append({"keyword": m.get("query"), "page": page_label(m.get("page")), "country": (m.get("country") or "").upper()[:2] or None,
                         "device": (m.get("device") or "").lower() or None, "clicks": sp._num(m.get("clicks")), "impressions": sp._num(m.get("impressions")),
                         "position": sp._num(m.get("position"))})
        if mtype and sp._cap_reached(src, mtype if mtype != "query_page" else "query_page"):
            notes.append(f"Google returned its row cap for this breakdown; rows beyond the top {len(rows)} are not included, so sums are of a sample.")
        elif mtype:
            notes.append("Row-level sums cover the rows Google returned; site totals come from the un-broken-down request.")
    return _out(rows, status=MEASURED if rows else NOT_MEASURED, last=snap.get("collected_at"), window=win, notes=notes,
                reason=None if rows else "The stored Search Console window has no rows for this breakdown.")


def ga4_organic(org: str, project: Dict[str, Any], start: str, end: str, *, dims: Optional[List[str]] = None, comparison: str = "current",
                days: int = 28, **_: Any) -> Dict[str, Any]:
    from app.workspace import search_performance as sp

    src = _snapshot(org, project, sp.GA4, days)
    snap = src.get("snapshot") or {}
    win = {"days": snap_window(days), "start": snap.get("period_start"), "end": snap.get("period_end"), "comparison": comparison}
    if src.get("status") not in (MEASURED, "STALE"):
        return _out([], status=src.get("status") or NOT_CONNECTED, reason=src.get("reason"), window=win)
    rows = []
    recs = src.get("records") or []
    if not dims:
        tot = {r.metric: r.value for r in recs if r.metric in ("organic_sessions", "organic_revenue") and sp._cmp(r) == comparison}
        if tot:
            rows.append({"sessions": tot.get("organic_sessions"), "revenue": tot.get("organic_revenue")})
    else:
        for r in recs:
            if r.metric != "organic_landing_page" or sp._cmp(r) != comparison:
                continue
            m = r.metadata or {}
            rows.append({"page": page_label(f"{project['primary_domain']}{path_of(m.get('page') or r.url) or '/'}"),
                         "sessions": sp._num(m.get("sessions")), "revenue": sp._num(m.get("totalRevenue"))})
    notes = [] if snap_window(days) == days else [f"GA4 is stored in 7, 28 and 90-day windows; the {snap_window(days)}-day window was used."]
    return _out(rows, status=MEASURED if rows else NOT_MEASURED, last=snap.get("collected_at"), window=win, notes=notes)


# ------------------------------------------------------------------------------ backlinks
def backlinks(org: str, project: Dict[str, Any], start: str, end: str, **_: Any) -> Dict[str, Any]:
    from app.research import warehouse as wh

    own = project["primary_domain"]
    domains = [own] + list(competitors(project))
    scopes = wh.readable_scopes(org)
    try:
        with wh.connect() as conn:
            rows = conn.all(f"SELECT domain, observed_date, backlinks, referring_domains, domain_rank FROM domain_link_history WHERE scope IN "
                            f"({wh._in(scopes)}) AND domain IN ({','.join('?' * len(domains))}) AND observed_date < ? ORDER BY observed_date",
                            (*scopes, *[wh.host(d) for d in domains], end[:10]))
    except Exception:  # noqa: BLE001
        logger.warning("Backlink history read failed", exc_info=True)
        return _out([], status=UNAVAILABLE, reason="The link index history could not be read.")
    in_window = [r for r in rows if r["observed_date"] >= start[:10]]
    notes = []
    if not in_window and rows:
        latest: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            latest[r["domain"]] = r
        in_window = list(latest.values())
        notes.append("No link-index observation falls inside the period; the latest observation before it is shown for each domain.")
    label = {wh.host(d): (f"{wh.host(d)} (you)" if d == own else wh.host(d)) for d in domains}
    out = [{"date": r["observed_date"], "domain": label.get(r["domain"], r["domain"]), "backlinks": r["backlinks"],
            "referring_domains": r["referring_domains"], "domain_rank": r["domain_rank"]} for r in in_window]
    return _out(out, last=max((r["observed_date"] for r in rows), default=None), notes=notes,
                reason=None if out else "No backlink data has been collected for these domains (open Backlink Research to fetch it).")


# ------------------------------------------------------------------------------ technical issues
def technical_issues(org: str, project: Dict[str, Any], start: str, end: str, **_: Any) -> Dict[str, Any]:
    from app.workspace.connections import audits_for_hosts

    hosts = [project["primary_domain"]] + [d.get("hostname") for d in project.get("domains") or [] if d.get("hostname")]
    audits = [a for a in audits_for_hosts(org, list(dict.fromkeys(hosts)), limit=50, project_id=project.get("project_id"))
              if str(a.get("status") or "").lower() == "completed" and str(a.get("completed_at") or "") < end]
    if not audits:
        return _out([], reason="No completed site audit before the end of this period.")
    audits.sort(key=lambda a: str(a.get("completed_at") or ""), reverse=True)
    a = audits[0]
    try:
        from app.orchestration.orchestrator import orchestrator

        findings = orchestrator.repository.get_persisted_findings(a["analysis_id"])
    except Exception:  # noqa: BLE001
        logger.warning("Findings read failed", exc_info=True)
        return _out([], status=UNAVAILABLE, reason="The audit findings could not be read.")
    out = []
    for f in findings:
        cat = getattr(getattr(f, "category", None), "value", None) or str(getattr(f, "category", "") or "")
        sev = getattr(getattr(f, "severity", None), "value", None) or str(getattr(f, "severity", "") or "")
        urls = [page_label(u) for u in (getattr(f, "affected_urls", None) or [])][:200]
        out.append({"issue_category": cat.lower() or None, "severity": sev.lower() or None, "page": urls or None,
                    "title": getattr(f, "title", None) or getattr(f, "statement", None)})
    notes = [f"From the audit completed {str(a.get('completed_at'))[:10]} ({a.get('page_count') or '?'} pages)."]
    if str(a.get("completed_at") or "") < start:
        notes.append("That audit finished before the period started; no newer audit was completed in the period.")
    return _out(out, last=a.get("completed_at"), notes=notes, reason=None if out else "The latest audit recorded no findings.")


# ------------------------------------------------------------------------------ first-party traffic and conversions
def channel(referrer: Optional[str], utm_source: Optional[str], utm_medium: Optional[str], ai_platform: Optional[str]) -> str:
    if ai_platform:
        return "ai"
    med = (utm_medium or "").lower()
    if med in ("cpc", "ppc", "paid", "paidsearch", "paid_search", "display", "cpm"):
        return "paid"
    if med in ("email", "newsletter"):
        return "email"
    if med in ("social", "social-media", "paid_social", "organic_social"):
        return "social"
    host = (urlsplit(referrer).netloc if referrer and "://" in referrer else (referrer or "")).lower()
    src = (utm_source or "").lower()
    if med == "organic" or any(h in host for h in SEARCH_HOSTS):
        return "organic_search"
    if any(h in host for h in SOCIAL_HOSTS) or src in ("facebook", "linkedin", "twitter", "instagram", "reddit"):
        return "social"
    if host:
        return "referral"
    return "direct"


def _site_state(org: str, project: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    from app.workspace.store import get_registry

    try:
        keys = [k for k in get_registry().list_site_keys(org, project["project_id"]) if not k.get("revoked_at")]
    except Exception:  # noqa: BLE001
        keys = []
    if not keys:
        return _out([], status=NOT_CONFIGURED, reason="Install the Dristik snippet on your site to measure sessions, conversions and revenue.")
    return None


def _products_by_path(org: str, project: Dict[str, Any]) -> Dict[str, str]:
    with _registry_conn() as c:
        rows = _rows(c, "SELECT title, url FROM shp_products WHERE org_id=? AND project_id=? AND status='active' AND url IS NOT NULL",
                     (org, project["project_id"]))
    return {p: r["title"] for r in rows if (p := path_of(r["url"]))}


def traffic(org: str, project: Dict[str, Any], start: str, end: str, **_: Any) -> Dict[str, Any]:
    from app.db.enterprise_intelligence_schema import connect_enterprise_db

    state = _site_state(org, project)
    if state:
        return state
    conn = connect_enterprise_db()
    conn.row_factory = sqlite3.Row
    try:
        rows = _rows(conn, "SELECT session_id, landing_page, http_referrer, utm_source, utm_medium, utm_campaign, ai_platform, device_category, "
                           "started_at_utc FROM visitor_sessions WHERE org_id=? AND domain=? AND is_bot_or_internal=0 AND consent_analytics=1 "
                           "AND started_at_utc>=? AND started_at_utc<? LIMIT ?", (org, project["primary_domain"], start, end, ROW_CAP))
        last = _rows(conn, "SELECT MAX(started_at_utc) m FROM visitor_sessions WHERE org_id=? AND domain=?", (org, project["primary_domain"]))
    finally:
        conn.close()
    products = _products_by_path(org, project)
    out = [{"date": r["started_at_utc"][:10], "ai_engine": engine_label(r["ai_platform"]) if r["ai_platform"] else None,
            "page": page_label(f"{project['primary_domain']}{path_of(r['landing_page']) or '/'}"), "campaign": r["utm_campaign"] or None,
            "channel": channel(r["http_referrer"], r["utm_source"], r["utm_medium"], r["ai_platform"]), "device": r["device_category"],
            "product": products.get(path_of(r["landing_page"]) or ""), "is_ai": 1 if r["ai_platform"] else 0} for r in rows]
    lm = last[0]["m"] if last else None
    if not lm:
        return _out([], status=NOT_MEASURED, reason="No sessions received yet. Check the snippet is installed and visitors grant analytics consent.")
    return _out(out, last=lm, status=MEASURED, reason=None if out else "No sessions in this period (a measured zero).")


def conversions(org: str, project: Dict[str, Any], start: str, end: str, **_: Any) -> Dict[str, Any]:
    from app.db.enterprise_intelligence_schema import connect_enterprise_db

    state = _site_state(org, project)
    if state:
        return state
    conn = connect_enterprise_db()
    conn.row_factory = sqlite3.Row
    try:
        rows = _rows(conn, "SELECT ce.event_id, ce.event_name, ce.funnel_type, ce.monetary_value, ce.normalized_value_base, ce.base_currency, "
                           "ce.event_ts_utc, s.landing_page, s.http_referrer, s.utm_source, s.utm_medium, s.utm_campaign, s.ai_platform, "
                           "s.device_category FROM conversion_events ce LEFT JOIN visitor_sessions s ON s.session_id=ce.session_id AND s.org_id=ce.org_id "
                           "WHERE ce.org_id=? AND ce.domain=? AND ce.event_ts_utc>=? AND ce.event_ts_utc<? LIMIT ?",
                     (org, project["primary_domain"], start, end, ROW_CAP))
        last = _rows(conn, "SELECT MAX(event_ts_utc) m FROM conversion_events WHERE org_id=? AND domain=?", (org, project["primary_domain"]))
    finally:
        conn.close()
    products = _products_by_path(org, project)
    currencies = sorted({r["base_currency"] for r in rows if r["base_currency"]})
    out = []
    for r in rows:
        name = (r["event_name"] or "").lower()
        rev = r["normalized_value_base"] if r["normalized_value_base"] is not None else r["monetary_value"]
        out.append({"date": r["event_ts_utc"][:10], "conversion_event": r["event_name"], "revenue": rev,
                    "is_lead": 1 if (str(r["funnel_type"] or "").lower() == "lead" or any(w in name for w in LEAD_WORDS)) else 0,
                    "ai_engine": engine_label(r["ai_platform"]) if r["ai_platform"] else None,
                    "page": page_label(f"{project['primary_domain']}{path_of(r['landing_page']) or '/'}") if r["landing_page"] else None,
                    "campaign": r["utm_campaign"] or None, "device": r["device_category"],
                    "channel": channel(r["http_referrer"], r["utm_source"], r["utm_medium"], r["ai_platform"]) if r["landing_page"] else None,
                    "product": products.get(path_of(r["landing_page"]) or "") if r["landing_page"] else None})
    notes = []
    if len(currencies) > 1:
        notes.append(f"Revenue is reported in more than one base currency ({', '.join(currencies)}); sums mix currencies.")
    elif currencies:
        notes.append(f"Revenue is in {currencies[0]}.")
    unattributed = sum(1 for r in rows if not r["landing_page"])
    if unattributed:
        notes.append(f"{unattributed} conversion(s) could not be joined to a session, so they have no landing page, channel or campaign.")
    lm = last[0]["m"] if last else None
    return _out(out, last=lm, notes=notes, status=MEASURED if lm else NOT_MEASURED,
                reason=None if out else ("No conversions in this period (a measured zero)." if lm else "No conversion events received yet."))


# ------------------------------------------------------------------------------ AI shopping products
def products(org: str, project: Dict[str, Any], start: str, end: str, **_: Any) -> Dict[str, Any]:
    brand = brand_label(project)
    with _registry_conn() as c:
        rows = _rows(c, "SELECT op.title, op.brand, op.position, op.is_own_brand, op.competitor, op.surface, op.observed_at, p.title AS product_title, "
                        "o.prompt_text FROM shp_obs_products op LEFT JOIN shp_products p ON p.product_key=op.matched_product_key AND p.org_id=op.org_id "
                        "LEFT JOIN shp_observations o ON o.obs_id=op.obs_id AND o.org_id=op.org_id WHERE op.org_id=? AND op.project_id=? "
                        "AND op.observed_at>=? AND op.observed_at<? LIMIT ?", (org, project["project_id"], start, end, ROW_CAP))
    out = [{"date": r["observed_at"][:10], "product": r["product_title"] or r["title"], "ai_engine": engine_label(r["surface"]),
            "prompt": r["prompt_text"], "competitor": brand if r["is_own_brand"] else (r["competitor"] or r["brand"] or None),
            "is_own": int(bool(r["is_own_brand"])), "position": r["position"]} for r in rows]
    return _out(out, last=max((r["observed_at"] for r in rows), default=None),
                reason=None if out else "No AI shopping observations in this period (set up AI Shopping to collect them).")


# ------------------------------------------------------------------------------ workflows
def workflows(org: str, project: Dict[str, Any], start: str, end: str, **_: Any) -> Dict[str, Any]:
    with _registry_conn() as c:
        rows = _rows(c, "SELECT r.status, r.created_at, r.cost_usd, w.name FROM wf_runs r LEFT JOIN wf_workflows w ON w.workflow_id=r.workflow_id "
                        "AND w.org_id=r.org_id WHERE r.org_id=? AND r.project_id=? AND r.created_at>=? AND r.created_at<? AND COALESCE(r.is_test,0)=0 "
                        "LIMIT ?", (org, project["project_id"], start, end, ROW_CAP))
    out = [{"date": r["created_at"][:10], "workflow": r["name"] or "(deleted workflow)", "status": str(r["status"] or "").lower(),
            "cost_usd": r["cost_usd"]} for r in rows]
    return _out(out, last=max((r["created_at"] for r in rows), default=None), reason=None if out else "No workflow runs in this period.")


def _connected(kind: str) -> Callable[..., Dict[str, Any]]:
    def fetch(org: str, project: Dict[str, Any], start: str, end: str, *, dims: Optional[List[str]] = None, **_: Any) -> Dict[str, Any]:
        from app.enterprise_integrations import attribution

        res = (attribution.crm_rows(org, project["project_id"], start, end) if kind == "crm"
               else attribution.analytics_rows(org, project["project_id"], start, end, dims or []))
        status = {"NOT_CONNECTED": NOT_CONNECTED, "NOT_MEASURED": NOT_MEASURED}.get(res["status"], MEASURED if res["rows"] else NOT_MEASURED)
        return _out(res["rows"], status=status, reason=res.get("reason"), last=res.get("last"), notes=res.get("notes"))

    return fetch


FETCHERS: Dict[str, Callable[..., Dict[str, Any]]] = {
    "ai_visibility": ai_visibility, "ai_citations": ai_citations, "prompt_fanouts": prompt_fanouts, "rankings": rankings,
    "search_console": search_console, "ga4_organic": ga4_organic, "backlinks": backlinks, "technical_issues": technical_issues,
    "traffic": traffic, "conversions": conversions, "products": products, "workflows": workflows,
    "connected_analytics": _connected("analytics"), "crm": _connected("crm"),
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
