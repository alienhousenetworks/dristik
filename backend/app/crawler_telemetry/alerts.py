"""Crawler alerts. Rules run after each ingestion (at most every 5 minutes per project) and hourly.

An alert is keyed by rule and subject (a crawler, a URL, a source): while the condition holds it is updated in place
(occurrences, last seen, fresh evidence); when the condition clears it is resolved automatically. Every alert carries
the event ids that triggered it. Thresholds are per project (settings → thresholds); rules can be muted.
"""
from __future__ import annotations

import statistics
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set

from app.crawler_telemetry import store

RULES = {
    "repeated_403": "AI crawler receives repeated 403 responses",
    "product_404": "Important or product pages return 404 to crawlers",
    "crawler_5xx": "Search and AI crawlers encounter server errors",
    "verified_decline": "Verified crawler traffic suddenly declines",
    "excessive_crawl": "Excessive repeated crawling",
    "never_accessed": "Important pages are never accessed by AI crawlers",
    "new_shopping_agent": "Unexpected shopping-agent activity",
    "bandwidth_spike": "Crawler bandwidth increases unexpectedly",
    "spoofed_crawler": "Requests claim a crawler but fail IP verification",
    "source_silent": "A traffic source stopped sending logs",
}
_last: Dict[str, float] = {}
_mu = threading.Lock()


def _q(sql: str, args: List[Any]) -> List[Dict[str, Any]]:
    with store.connect() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def _ids(where: str, args: List[Any], n: int = 5) -> List[str]:
    return [r["event_id"] for r in _q(f"SELECT event_id FROM ct_events WHERE {where} ORDER BY ts DESC LIMIT ?", [*args, n])]


def important_keys(org: str, pid: str, project: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
    """url_key → why it is important (customer-marked, catalogue product, Agent Page, home page)."""
    from urllib.parse import urlsplit

    from app.crawler_telemetry.ingest import product_keys, url_key

    out: Dict[str, str] = {}
    for u in store.settings(org, pid).get("important_urls") or []:
        p = urlsplit(u if "://" in u else "https://" + u)
        out[url_key(p.hostname, p.path)] = "marked important"
    for k in product_keys(org, pid):
        out.setdefault(k, "catalogue product")
    try:
        from app.agent_pages import store as axp

        for p in axp.pages(org, pid):
            s = urlsplit(p["url"])
            out.setdefault(url_key(s.hostname, s.path), "Agent Page")
    except Exception:  # noqa: BLE001
        pass
    if project and project.get("primary_domain"):
        out.setdefault(url_key(project["primary_domain"], "/"), "home page")
    return out


def evaluate(org: str, pid: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    st = store.settings(org, pid)
    th = st["thresholds"]
    muted: Set[str] = set(st.get("muted_rules") or [])
    d1 = (now - timedelta(days=1)).isoformat()
    d7 = (now - timedelta(days=7)).isoformat()
    d14 = (now - timedelta(days=14)).isoformat()
    base, ba = "org_id=? AND project_id=?", [org, pid]
    fired: List[Dict[str, Any]] = []

    def fire(rule: str, subject: str, severity: str, title: str, detail: Dict[str, Any], evidence: List[str]) -> None:
        if rule not in muted:
            fired.append({"rule": rule, "subject": subject, "severity": severity, "title": title, "detail": detail, "evidence": evidence})

    first = (_q(f"SELECT MIN(ts) t FROM ct_events WHERE {base}", ba) or [{}])[0].get("t")
    coverage_days = (now - datetime.fromisoformat(first)).total_seconds() / 86400 if first else 0

    # 1. repeated 403 for AI crawlers (verified ones are critical: you are blocking real crawlers)
    for r in _q(f"""SELECT bot, SUM(CASE WHEN verification='VERIFIED_IP' THEN 1 ELSE 0 END) v, COUNT(*) n FROM ct_events
                    WHERE {base} AND ts>=? AND status=403 AND ai=1 AND verification!='UNVERIFIED_IP' GROUP BY bot""", ba + [d1]):
        if r["n"] >= th["repeated_403"]:
            fire("repeated_403", r["bot"], "critical" if r["v"] else "high",
                 f"{r['bot']} received {r['n']} × 403 in the last 24 hours" + (" (IP-verified requests)" if r["v"] else ""),
                 {"count": r["n"], "verified": r["v"], "window_hours": 24,
                  "action": "Check WAF, bot-management and robots rules: the crawler is reaching your site and being refused."},
                 _ids(f"{base} AND ts>=? AND status=403 AND bot=?", ba + [d1, r["bot"]]))
    # 2. important / product pages returning 404
    project = None
    try:
        from app.workspace.store import get_registry

        project = get_registry().get_project(org, pid)
    except Exception:  # noqa: BLE001
        pass
    imp = important_keys(org, pid, project)
    for r in _q(f"""SELECT url_key, MAX(is_product) p, COUNT(*) n, GROUP_CONCAT(DISTINCT bot) bots FROM ct_events
                    WHERE {base} AND ts>=? AND status=404 AND bot IS NOT NULL GROUP BY url_key""", ba + [d1]):
        why = imp.get(r["url_key"]) or ("product page" if r["p"] else None)
        if why and r["n"] >= th["product_404"]:
            fire("product_404", r["url_key"], "high", f"{why.capitalize()} {r['url_key']} returned 404 to crawlers ({r['n']}×)",
                 {"count": r["n"], "bots": (r["bots"] or "").split(","), "why_important": why},
                 _ids(f"{base} AND ts>=? AND status=404 AND url_key=?", ba + [d1, r["url_key"]]))
    # 3. server errors for search / retrieval crawlers
    for r in _q(f"""SELECT bot, COUNT(*) n FROM ct_events WHERE {base} AND ts>=? AND status>=500 AND bot IS NOT NULL
                    AND intent IN ('INDEXER','RETRIEVAL','SHOPPING_AGENT') AND verification!='UNVERIFIED_IP' GROUP BY bot""", ba + [d1]):
        if r["n"] >= th["crawler_5xx"]:
            fire("crawler_5xx", r["bot"], "high", f"{r['bot']} hit {r['n']} server errors (5xx) in the last 24 hours",
                 {"count": r["n"]}, _ids(f"{base} AND ts>=? AND status>=500 AND bot=?", ba + [d1, r["bot"]]))
    # 4. verified traffic decline (needs two full weeks of data)
    if coverage_days >= 14:
        for r in _q(f"""SELECT bot, SUM(CASE WHEN ts>=? THEN 1 ELSE 0 END) cur, SUM(CASE WHEN ts<? THEN 1 ELSE 0 END) prev FROM ct_events
                        WHERE {base} AND ts>=? AND verification='VERIFIED_IP' GROUP BY bot""", [d7, d7, *ba, d14]):
            if r["prev"] >= th["decline_min_requests"]:
                drop = round((1 - r["cur"] / r["prev"]) * 100, 1)
                if drop >= th["decline_pct"]:
                    fire("verified_decline", r["bot"], "high" if drop >= 80 else "medium",
                         f"Verified {r['bot']} traffic fell {drop}% week over week ({r['prev']} → {r['cur']})",
                         {"previous_7d": r["prev"], "last_7d": r["cur"], "drop_pct": drop}, _ids(f"{base} AND bot=? AND verification='VERIFIED_IP'", ba + [r["bot"]]))
    # 5. excessive crawling: one URL hammered, or a crawler far above its own baseline
    for r in _q(f"""SELECT bot, url_key, COUNT(*) n FROM ct_events WHERE {base} AND ts>=? AND bot IS NOT NULL GROUP BY bot, url_key
                    HAVING n>? ORDER BY n DESC LIMIT 20""", ba + [d1, th["excessive_url_per_day"]]):
        fire("excessive_crawl", f"{r['bot']}|{r['url_key']}", "medium", f"{r['bot']} fetched {r['url_key']} {r['n']} times in 24 hours",
             {"count": r["n"], "kind": "same_url"}, _ids(f"{base} AND ts>=? AND bot=? AND url_key=?", ba + [d1, r["bot"], r["url_key"]]))
    daily = _q(f"SELECT bot, day, COUNT(*) n FROM ct_events WHERE {base} AND ts>=? AND bot IS NOT NULL GROUP BY bot, day", ba + [d14])
    today = d1[:10]
    per: Dict[str, Dict[str, int]] = {}
    for r in daily:
        per.setdefault(r["bot"], {})[r["day"]] = r["n"]
    last24 = {r["bot"]: r["n"] for r in _q(f"SELECT bot, COUNT(*) n FROM ct_events WHERE {base} AND ts>=? AND bot IS NOT NULL GROUP BY bot", ba + [d1])}
    for bot, days in per.items():
        hist = [n for d, n in days.items() if d < today]
        cur = last24.get(bot, 0)
        if len(hist) >= 3 and cur >= th["excessive_min_requests"]:
            med = statistics.median(hist)
            if med and cur >= med * th["excessive_spike_factor"]:
                fire("excessive_crawl", bot, "medium", f"{bot} made {cur} requests in 24 hours, {round(cur / med, 1)}× its usual daily volume",
                     {"count": cur, "baseline_median_per_day": med, "kind": "spike"}, _ids(f"{base} AND ts>=? AND bot=?", ba + [d1, bot]))
    # 6. important pages never accessed by AI crawlers (needs enough history)
    window = int(th["never_accessed_days"])
    if imp and coverage_days >= min(window, 7):
        since = (now - timedelta(days=window)).isoformat()
        seen = {r["url_key"] for r in _q(f"SELECT DISTINCT url_key FROM ct_events WHERE {base} AND ts>=? AND ai=1", ba + [since])}
        missing = sorted(k for k in imp if k not in seen)
        if missing:
            fire("never_accessed", "important_pages", "medium",
                 f"{len(missing)} of {len(imp)} important pages had no AI crawler visit in {window} days",
                 {"pages": [{"url_key": k, "why": imp[k]} for k in missing[:100]], "important": len(imp), "window_days": window,
                  "coverage_days": round(coverage_days, 1)}, [])
    # 7. unexpected shopping-agent activity
    d30 = (now - timedelta(days=30)).isoformat()
    for r in _q(f"""SELECT COALESCE(bot,'unidentified') bot, COUNT(*) n, MIN(ts) first FROM ct_events WHERE {base} AND ts>=?
                    AND intent='SHOPPING_AGENT' GROUP BY bot""", ba + [d1]):
        before = _q(f"SELECT COUNT(*) n FROM ct_events WHERE {base} AND ts>=? AND ts<? AND intent='SHOPPING_AGENT' AND COALESCE(bot,'unidentified')=?",
                    ba + [d30, d1, r["bot"]])[0]["n"]
        if not before:
            fire("new_shopping_agent", r["bot"], "medium", f"New shopping-agent activity: {r['bot']} ({r['n']} requests in 24 hours)",
                 {"count": r["n"], "first_seen": r["first"]}, _ids(f"{base} AND ts>=? AND intent='SHOPPING_AGENT'", ba + [d1]))
    # 8. bandwidth spike
    b = _q(f"""SELECT SUM(CASE WHEN ts>=? THEN COALESCE(bytes,0) ELSE 0 END) cur, SUM(CASE WHEN ts<? THEN COALESCE(bytes,0) ELSE 0 END) prev,
               COUNT(DISTINCT CASE WHEN ts<? THEN day END) prev_days FROM ct_events WHERE {base} AND ts>=?""", [d1, d1, d1, *ba, (now - timedelta(days=8)).isoformat()])[0]
    if b["prev_days"] and b["prev_days"] >= 3 and b["cur"]:
        avg = (b["prev"] or 0) / b["prev_days"]
        if avg and b["cur"] >= avg * th["bandwidth_factor"] and b["cur"] >= th["bandwidth_min_mb"] * 1024 * 1024:
            fire("bandwidth_spike", "all", "medium", f"Crawler bandwidth {round(b['cur'] / 1048576, 1)} MB in 24 hours, "
                 f"{round(b['cur'] / avg, 1)}× the daily average", {"last_24h_bytes": b["cur"], "avg_daily_bytes": round(avg)},
                 _ids(f"{base} AND ts>=?", ba + [d1]))
    # 9. spoofed crawlers
    for r in _q(f"""SELECT bot, COUNT(*) n, COUNT(DISTINCT ip) ips FROM ct_events WHERE {base} AND ts>=? AND verification='UNVERIFIED_IP'
                    GROUP BY bot""", ba + [d1]):
        if r["n"] >= th["spoofed_per_day"]:
            fire("spoofed_crawler", r["bot"], "high", f"{r['n']} requests from {r['ips']} IPs claimed to be {r['bot']} but failed IP verification",
                 {"count": r["n"], "ips": r["ips"], "action": "Treat these as unverified automation; do not allow-list by user agent."},
                 _ids(f"{base} AND ts>=? AND bot=? AND verification='UNVERIFIED_IP'", ba + [d1, r["bot"]]))
    # 10. silent sources
    for s in store.sources(org, pid):
        if s["status"] != "active" or s["provider"] == "cloudfront" and not (s.get("config") or {}).get("s3_bucket"):
            continue
        ref = s.get("last_received_at")
        if ref and (now - datetime.fromisoformat(ref)).total_seconds() / 3600 > th["source_silent_hours"]:
            fire("source_silent", s["source_id"], "medium", f"No logs from {s['name']} for {round((now - datetime.fromisoformat(ref)).total_seconds() / 3600)} hours",
                 {"source": s["name"], "provider": s["provider"], "last_received_at": ref}, [])

    keys = set()
    out = []
    for a in fired:
        keys.add((a["rule"], a["subject"]))
        out.append(store.upsert_alert(org, pid, a))
    resolved = 0
    for a in store.alerts(org, pid):
        if a["status"] != "resolved" and (a["rule"], a["subject"]) not in keys:
            store.set_alert(org, pid, a["alert_id"], status="resolved", resolved_at=now.isoformat(), resolution="Condition cleared.")
            resolved += 1
    return {"fired": len(out), "resolved": resolved}


def evaluate_throttled(org: str, pid: str, every_s: int = 300) -> Optional[Dict[str, Any]]:
    k = f"{org}:{pid}"
    with _mu:
        if time.time() - _last.get(k, 0) < every_s:
            return None
        _last[k] = time.time()
    return evaluate(org, pid)


def evaluate_all() -> Dict[str, int]:
    n = 0
    for org, pid in store.active_projects():
        try:
            evaluate(org, pid)
            n += 1
        except Exception:  # noqa: BLE001
            continue
    return {"projects": n}

