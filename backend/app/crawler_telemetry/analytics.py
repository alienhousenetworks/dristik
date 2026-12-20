"""Crawler analytics over stored events. Every figure can be traced to the events behind it: aggregates carry
``sample_event_ids`` and every event links to its delivery (batch) and raw log line.

Verified and unverified traffic are always reported separately. "AI crawler" means a request whose user agent names
an AI-operated crawler (``ai=1``); whether that claim holds is the ``verification`` column.
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.crawler_telemetry import parsers, registry, store

SAMPLES = 5


class Filters:
    def __init__(self, days: int = 30, bot: Optional[str] = None, intent: Optional[str] = None, verification: Optional[str] = None,
                 source_id: Optional[str] = None, ai_only: bool = False, status_class: Optional[str] = None,
                 url_key: Optional[str] = None, crawlers_only: bool = True):
        self.days = max(1, min(int(days or 30), 395))
        self.bot, self.intent, self.verification, self.source_id = bot, intent, verification, source_id
        self.ai_only, self.status_class, self.url_key, self.crawlers_only = ai_only, status_class, url_key, crawlers_only

    def since(self) -> str:
        return (datetime.now(timezone.utc) - timedelta(days=self.days)).isoformat()

    def where(self, org: str, pid: str, *, since: Optional[str] = None, until: Optional[str] = None) -> Tuple[str, List[Any]]:
        w, a = ["org_id=?", "project_id=?", "ts>=?"], [org, pid, since or self.since()]
        if until:
            w.append("ts<?")
            a.append(until)
        for col, v in (("bot", self.bot), ("intent", self.intent), ("verification", self.verification),
                       ("source_id", self.source_id), ("url_key", self.url_key)):
            if v:
                w.append(f"{col}=?")
                a.append(v)
        if self.ai_only:
            w.append("ai=1")
        if self.status_class and self.status_class[0] in "12345":
            lo = int(self.status_class[0]) * 100
            w.append("status>=? AND status<?")
            a += [lo, lo + 100]
        return " AND ".join(w), a

    def echo(self) -> Dict[str, Any]:
        return {k: getattr(self, k) for k in ("days", "bot", "intent", "verification", "source_id", "ai_only", "status_class", "url_key")}


def _q(sql: str, args: List[Any]) -> List[Dict[str, Any]]:
    with store.connect() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def _one(sql: str, args: List[Any]) -> Dict[str, Any]:
    r = _q(sql, args)
    return r[0] if r else {}


def _samples(where: str, args: List[Any], extra: str = "", extra_args: Optional[List[Any]] = None, n: int = SAMPLES) -> List[str]:
    return [r["event_id"] for r in _q(f"SELECT event_id FROM ct_events WHERE {where} {extra} ORDER BY ts DESC LIMIT ?",
                                      [*args, *(extra_args or []), n])]


def pct(values: List[float], p: float) -> Optional[float]:
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 1)


def rate(n: int, d: int) -> Dict[str, Any]:
    return {"value": round(n / d * 100, 1) if d else None, "numerator": n, "denominator": d, "status": "MEASURED" if d else "NOT_MEASURED"}


def cache_class(v: Optional[str]) -> str:
    s = (v or "").lower().replace("_", "").replace("-", "")
    if not s:
        return "unknown"
    if "hit" in s or s in ("stale", "revalidated", "updating", "prerender"):
        return "hit"
    if s in ("miss", "expired", "refreshhit") or "miss" in s:
        return "miss"
    if s in ("dynamic", "bypass", "pass", "error", "redirect"):
        return "uncacheable"
    return "unknown"


def _waf_reporting(org: str, pid: str) -> Dict[str, Any]:
    srcs = store.sources(org, pid)
    rep = [s["name"] for s in srcs if parsers.WAF_REPORTED.get(s["provider"])]
    no = [s["name"] for s in srcs if not parsers.WAF_REPORTED.get(s["provider"])]
    return {"reported_by": rep, "not_reported_by": no}


# ------------------------------------------------------------------------------ dashboard
def summary(org: str, pid: str, f: Filters) -> Dict[str, Any]:
    w, a = f.where(org, pid)
    tot = _one(f"""SELECT COUNT(*) n, SUM(ai) ai, SUM(CASE WHEN verification='VERIFIED_IP' THEN 1 ELSE 0 END) verified,
                   SUM(CASE WHEN verification='UNVERIFIED_IP' THEN 1 ELSE 0 END) unverified,
                   SUM(CASE WHEN verification='USER_AGENT_ONLY' THEN 1 ELSE 0 END) ua_only,
                   SUM(CASE WHEN verification='UNKNOWN' THEN 1 ELSE 0 END) unknown,
                   COUNT(DISTINCT url_key) urls, COALESCE(SUM(bytes),0) bytes, MIN(ts) first_ts, MAX(ts) last_ts,
                   SUM(CASE WHEN status=403 THEN 1 ELSE 0 END) s403, SUM(CASE WHEN status=404 THEN 1 ELSE 0 END) s404,
                   SUM(CASE WHEN status>=500 THEN 1 ELSE 0 END) s5xx, SUM(CASE WHEN waf=1 THEN 1 ELSE 0 END) waf,
                   COUNT(DISTINCT day) active_days
                   FROM ct_events WHERE {w}""", a)
    n = int(tot.get("n") or 0)
    ai_w, ai_a = w + " AND ai=1", a
    ai = _one(f"""SELECT COUNT(*) n, SUM(CASE WHEN verification='VERIFIED_IP' THEN 1 ELSE 0 END) verified,
                  SUM(CASE WHEN verification!='VERIFIED_IP' THEN 1 ELSE 0 END) not_verified, COUNT(DISTINCT url_key) urls
                  FROM ct_events WHERE {ai_w}""", ai_a)
    lat = [r["latency_ms"] for r in _q(f"SELECT latency_ms FROM ct_events WHERE {w} AND latency_ms IS NOT NULL ORDER BY ts DESC LIMIT 200000", a)]
    bots = _q(f"""SELECT bot, operator, MAX(ai) ai, COUNT(*) requests, SUM(CASE WHEN verification='VERIFIED_IP' THEN 1 ELSE 0 END) verified,
                  SUM(CASE WHEN verification='UNVERIFIED_IP' THEN 1 ELSE 0 END) unverified, COUNT(DISTINCT url_key) urls,
                  SUM(CASE WHEN status>=400 THEN 1 ELSE 0 END) errors, COALESCE(SUM(bytes),0) bytes, MAX(ts) last_seen, MIN(ts) first_seen
                  FROM ct_events WHERE {w} AND bot IS NOT NULL GROUP BY bot, operator ORDER BY requests DESC LIMIT 50""", a)
    for b in bots:
        b["verified_share"] = rate(b["verified"], b["requests"])
        b["requests_per_day"] = round(b["requests"] / f.days, 2)
    intents = _q(f"SELECT intent, COUNT(*) requests, ROUND(AVG(confidence),2) avg_confidence FROM ct_events WHERE {w} GROUP BY intent ORDER BY requests DESC", a)
    for i in intents:
        i["label"] = registry.INTENT_LABELS.get(i["intent"], i["intent"])
        i["share"] = rate(i["requests"], n)
        i["sample_event_ids"] = _samples(w, a, "AND intent=?", [i["intent"]], 3)
    ver = _q(f"SELECT verification, COUNT(*) requests FROM ct_events WHERE {w} GROUP BY verification", a)
    statuses = _q(f"SELECT status, COUNT(*) requests FROM ct_events WHERE {w} GROUP BY status ORDER BY requests DESC LIMIT 30", a)
    trend = _q(f"""SELECT day, COUNT(*) requests, SUM(CASE WHEN verification='VERIFIED_IP' THEN 1 ELSE 0 END) verified,
                   SUM(CASE WHEN verification='UNVERIFIED_IP' THEN 1 ELSE 0 END) unverified,
                   SUM(CASE WHEN verification IN ('USER_AGENT_ONLY','UNKNOWN') THEN 1 ELSE 0 END) unverifiable,
                   COALESCE(SUM(bytes),0) bytes FROM ct_events WHERE {w} GROUP BY day ORDER BY day""", a)
    top_urls = _q(f"""SELECT url_key, COUNT(*) requests, COUNT(DISTINCT bot) bots, MAX(ts) last_seen,
                      SUM(CASE WHEN status>=400 THEN 1 ELSE 0 END) errors FROM ct_events WHERE {w} GROUP BY url_key ORDER BY requests DESC LIMIT 15""", a)
    traffic = _one("SELECT COALESCE(SUM(requests),0) requests, COALESCE(SUM(automation),0) automation FROM ct_daily "
                   "WHERE org_id=? AND project_id=? AND day>=?", [org, pid, f.since()[:10]])
    return {
        "filters": f.echo(), "has_data": n > 0, "sources": len(store.sources(org, pid)),
        "totals": {
            "requests": n, "ai_crawler_requests": int(ai.get("n") or 0), "verified_requests": int(tot.get("verified") or 0),
            "unverified_ip_requests": int(tot.get("unverified") or 0), "user_agent_only_requests": int(tot.get("ua_only") or 0),
            "unknown_requests": int(tot.get("unknown") or 0), "unique_urls": int(tot.get("urls") or 0),
            "ai_unique_urls": int(ai.get("urls") or 0), "bytes": int(tot.get("bytes") or 0),
            "requests_per_day": round(n / f.days, 2), "active_days": int(tot.get("active_days") or 0),
            "first_seen": tot.get("first_ts"), "last_seen": tot.get("last_ts"),
            "ai_verified_share": rate(int(ai.get("verified") or 0), int(ai.get("n") or 0)),
            "errors": {"403": int(tot.get("s403") or 0), "404": int(tot.get("s404") or 0), "5xx": int(tot.get("s5xx") or 0),
                       "waf_blocks": int(tot.get("waf") or 0), "waf_reporting": _waf_reporting(org, pid)},
            "latency_ms": {"p50": pct(lat, 50), "p95": pct(lat, 95), "n": len(lat)},
            "share_of_all_traffic": rate(int(traffic.get("automation") or 0), int(traffic.get("requests") or 0)),
        },
        "bots": bots, "intents": intents, "verification": ver, "statuses": statuses, "trend": trend, "top_urls": top_urls,
        "crawl_frequency": crawl_frequency(org, pid, f), "product_coverage": product_coverage(org, pid, f),
        "open_alerts": len([x for x in store.alerts(org, pid) if x["status"] == "open"]),
    }


def crawl_frequency(org: str, pid: str, f: Filters) -> List[Dict[str, Any]]:
    """Per crawler: how often it comes back to a URL (median days between visits over URLs visited 2+ times)."""
    w, a = f.where(org, pid)
    rows = _q(f"SELECT bot, url_key, COUNT(*) n, MIN(ts) a, MAX(ts) b FROM ct_events WHERE {w} AND bot IS NOT NULL GROUP BY bot, url_key", a)
    per: Dict[str, List[float]] = defaultdict(list)
    urls: Counter = Counter()
    for r in rows:
        urls[r["bot"]] += 1
        if r["n"] >= 2:
            span = (datetime.fromisoformat(r["b"]) - datetime.fromisoformat(r["a"])).total_seconds() / 86400
            per[r["bot"]].append(span / (r["n"] - 1))
    return sorted([{"bot": b, "urls": urls[b], "revisited_urls": len(per.get(b, [])),
                    "median_days_between_visits": round(statistics.median(per[b]), 2) if per.get(b) else None} for b in urls],
                  key=lambda x: -x["urls"])


def product_coverage(org: str, pid: str, f: Filters) -> Dict[str, Any]:
    from app.crawler_telemetry.ingest import product_keys

    keys = product_keys(org, pid)
    if not keys:
        return {"status": "NOT_MEASURED", "reason": "No product catalogue is connected (AI Shopping → Catalogue). Product-looking URLs "
                                                    "are still flagged on events."}
    w, a = f.where(org, pid)
    crawled = {r["url_key"]: r for r in _q(f"""SELECT url_key, COUNT(*) n, SUM(CASE WHEN verification='VERIFIED_IP' THEN 1 ELSE 0 END) v,
                                                SUM(CASE WHEN ai=1 THEN 1 ELSE 0 END) ai FROM ct_events WHERE {w} AND is_product=1 GROUP BY url_key""", a)}
    any_c = [k for k in keys if k in crawled]
    ver_c = [k for k in keys if crawled.get(k, {}).get("v")]
    ai_c = [k for k in keys if crawled.get(k, {}).get("ai")]
    return {"status": "MEASURED", "products": len(keys), "crawled_any": rate(len(any_c), len(keys)),
            "crawled_by_ai": rate(len(ai_c), len(keys)), "crawled_by_verified": rate(len(ver_c), len(keys)),
            "never_crawled": sorted(k for k in keys if k not in crawled)[:50]}


# ------------------------------------------------------------------------------ bot classification explorer
def bots_explorer(org: str, pid: str, f: Filters) -> Dict[str, Any]:
    w, a = f.where(org, pid)
    rows = _q(f"""SELECT COALESCE(bot,'(unidentified)') bot, operator, intent, verification, COUNT(*) n, ROUND(AVG(confidence),2) conf,
                  COUNT(DISTINCT ip) ips, COUNT(DISTINCT url_key) urls, MIN(ts) first_seen, MAX(ts) last_seen, MAX(ai) ai
                  FROM ct_events WHERE {w} GROUP BY bot, operator, intent, verification""", a)
    by: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        b = by.setdefault(r["bot"], {"bot": r["bot"], "operator": r["operator"], "ai": bool(r["ai"]), "requests": 0, "intents": {},
                                     "verification": {}, "ips": 0, "urls": 0, "first_seen": r["first_seen"], "last_seen": r["last_seen"]})
        b["requests"] += r["n"]
        it = b["intents"].setdefault(r["intent"], {"requests": 0, "confidence_sum": 0.0})
        it["requests"] += r["n"]
        it["confidence_sum"] += (r["conf"] or 0) * r["n"]
        b["verification"][r["verification"]] = b["verification"].get(r["verification"], 0) + r["n"]
        b["ips"] = max(b["ips"], r["ips"])
        b["urls"] = max(b["urls"], r["urls"])
        b["first_seen"] = min(b["first_seen"], r["first_seen"])
        b["last_seen"] = max(b["last_seen"], r["last_seen"])
    reg = {c["token"]: c for c in registry.public()}
    out = []
    for b in sorted(by.values(), key=lambda x: -x["requests"]):
        primary = max(b["intents"].items(), key=lambda kv: kv[1]["requests"])
        b["intents"] = [{"intent": k, "label": registry.INTENT_LABELS[k], "requests": v["requests"],
                         "avg_confidence": round(v["confidence_sum"] / v["requests"], 2)} for k, v in
                        sorted(b["intents"].items(), key=lambda kv: -kv[1]["requests"])]
        b["intent"] = primary[0]
        b["registry"] = reg.get(b["bot"])
        bw = w + (" AND bot=?" if b["bot"] != "(unidentified)" else " AND bot IS NULL")
        ba = a + ([b["bot"]] if b["bot"] != "(unidentified)" else [])
        ev = Counter()
        for r in _q(f"SELECT evidence_json FROM ct_events WHERE {bw} ORDER BY ts DESC LIMIT 300", ba):
            ev.update(json.loads(r["evidence_json"] or "[]"))
        b["evidence"] = [{"text": t, "requests_sampled": c} for t, c in ev.most_common(6)]
        b["top_urls"] = _q(f"SELECT url_key, COUNT(*) requests FROM ct_events WHERE {bw} GROUP BY url_key ORDER BY requests DESC LIMIT 5", ba)
        b["sample_event_ids"] = _samples(bw, ba)
        out.append(b)
    return {"filters": f.echo(), "intents": [{"intent": k, "label": v} for k, v in registry.INTENT_LABELS.items()], "bots": out}


# ------------------------------------------------------------------------------ IP verification status
def verification_status(org: str, pid: str, f: Filters) -> Dict[str, Any]:
    from app.agent_pages import bots as _bots

    w, a = f.where(org, pid)
    rows = _q(f"""SELECT bot, verification, verification_method, COUNT(*) n, COUNT(DISTINCT ip) ips FROM ct_events
                  WHERE {w} AND bot IS NOT NULL GROUP BY bot, verification, verification_method""", a)
    by: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        b = by.setdefault(r["bot"], {"bot": r["bot"], "requests": 0, "states": {s: 0 for s in registry.VERIFICATION_STATES}, "methods": {}})
        b["requests"] += r["n"]
        b["states"][r["verification"]] = b["states"].get(r["verification"], 0) + r["n"]
        if r["verification_method"]:
            b["methods"][r["verification_method"]] = b["methods"].get(r["verification_method"], 0) + r["n"]
    st = store.settings(org, pid)
    reg = {c["token"]: c for c in registry.public()}
    for name, b in by.items():
        b["registry"] = reg.get(name)
        b["custom_ranges"] = (st.get("custom_ranges") or {}).get(name) or []
        bw, ba = w + " AND bot=? AND verification='UNVERIFIED_IP'", a + [name]
        b["spoofed_ips"] = _q(f"""SELECT ip, COUNT(*) requests, MAX(ts) last_seen, MAX(verification_detail) detail FROM ct_events
                                  WHERE {bw} GROUP BY ip ORDER BY requests DESC LIMIT 10""", ba)
        b["sample_event_ids"] = {s: _samples(w + " AND bot=? AND verification=?", a + [name, s], n=3) for s, c in b["states"].items() if c}
    lists = []
    for c in registry.CRAWLERS:
        for u in c["ranges"]:
            hit = _bots._ranges.get(u)
            lists.append({"token": c["token"], "url": u, "loaded_at": datetime.fromtimestamp(hit[0], timezone.utc).isoformat() if hit else None,
                          "prefixes": len(hit[1]) if hit else None})
    return {"filters": f.echo(), "states": {s: {"label": s.replace("_", " ").title()} for s in registry.VERIFICATION_STATES},
            "bots": sorted(by.values(), key=lambda x: -x["requests"]), "registry": registry.public(), "range_lists": lists,
            "custom_ranges": st.get("custom_ranges") or {},
            "rule": "A request is VERIFIED_IP only when its IP passes the operator's published ranges or DNS check. "
                    "User-agent-only matches are never reported as verified."}


# ------------------------------------------------------------------------------ timeline
def timeline(org: str, pid: str, f: Filters, granularity: str = "day", group_by: str = "bot") -> Dict[str, Any]:
    w, a = f.where(org, pid)
    bucket = "substr(ts,1,13)" if granularity == "hour" else "day"
    col = {"bot": "COALESCE(bot,'(unidentified)')", "intent": "intent", "verification": "verification",
           "status": "CAST(status/100 AS INTEGER)||'xx'"}.get(group_by, "COALESCE(bot,'(unidentified)')")
    rows = _q(f"SELECT {bucket} b, {col} g, COUNT(*) n, COALESCE(SUM(bytes),0) bytes FROM ct_events WHERE {w} GROUP BY b, g ORDER BY b", a)
    series: Dict[str, Dict[str, int]] = defaultdict(dict)
    totals: Counter = Counter()
    for r in rows:
        series[r["b"]][r["g"]] = r["n"]
        totals[r["g"]] += r["n"]
    keys = [k for k, _ in totals.most_common(12)]
    return {"filters": f.echo(), "granularity": granularity, "group_by": group_by, "groups": keys,
            "points": [{"bucket": b, **{k: v.get(k, 0) for k in keys}, "other": sum(n for k, n in v.items() if k not in keys)}
                       for b, v in sorted(series.items())]}


# ------------------------------------------------------------------------------ URL explorer
def urls(org: str, pid: str, f: Filters, q: str = "", sort: str = "requests", limit: int = 100, offset: int = 0) -> Dict[str, Any]:
    w, a = f.where(org, pid)
    if q:
        w += " AND url_key LIKE ?"
        a = a + [f"%{q.lower()}%"]
    order = {"requests": "requests DESC", "errors": "errors DESC", "last_seen": "last_seen DESC", "bots": "bots DESC"}.get(sort, "requests DESC")
    rows = _q(f"""SELECT url_key, MAX(is_product) is_product, COUNT(*) requests, COUNT(DISTINCT bot) bots,
                  SUM(CASE WHEN verification='VERIFIED_IP' THEN 1 ELSE 0 END) verified, SUM(CASE WHEN status>=400 THEN 1 ELSE 0 END) errors,
                  MIN(ts) first_seen, MAX(ts) last_seen, COALESCE(SUM(bytes),0) bytes FROM ct_events WHERE {w}
                  GROUP BY url_key ORDER BY {order} LIMIT ? OFFSET ?""", [*a, limit, offset])
    total = _one(f"SELECT COUNT(DISTINCT url_key) n FROM ct_events WHERE {w}", a).get("n", 0)
    return {"filters": f.echo(), "total": total, "urls": rows}


def url_detail(org: str, pid: str, key: str, f: Filters) -> Dict[str, Any]:
    f.url_key = key
    w, a = f.where(org, pid)
    crawlers = _q(f"""SELECT COALESCE(bot,'(unidentified)') bot, operator, COUNT(*) requests, MIN(ts) first_seen, MAX(ts) last_seen,
                      COUNT(DISTINCT day) days, SUM(CASE WHEN status>=400 THEN 1 ELSE 0 END) failures, COALESCE(SUM(bytes),0) bytes,
                      SUM(CASE WHEN verification='VERIFIED_IP' THEN 1 ELSE 0 END) verified,
                      SUM(CASE WHEN verification='UNVERIFIED_IP' THEN 1 ELSE 0 END) unverified,
                      SUM(CASE WHEN verification IN ('USER_AGENT_ONLY','UNKNOWN') THEN 1 ELSE 0 END) unverifiable
                      FROM ct_events WHERE {w} GROUP BY bot, operator ORDER BY requests DESC""", a)
    for c in crawlers:
        c["requests_per_day"] = round(c["requests"] / f.days, 2)
        c["statuses"] = {str(r["status"]): r["n"] for r in _q(
            f"SELECT status, COUNT(*) n FROM ct_events WHERE {w} AND {'bot IS NULL' if c['bot'] == '(unidentified)' else 'bot=?'} GROUP BY status",
            a + ([] if c["bot"] == "(unidentified)" else [c["bot"]]))}
    history = _q(f"SELECT day, COALESCE(bot,'(unidentified)') bot, COUNT(*) n, MAX(status) max_status, MIN(status) min_status "
                 f"FROM ct_events WHERE {w} GROUP BY day, bot ORDER BY day", a)
    seq = _q(f"SELECT ts, status, bot, event_id FROM ct_events WHERE {w} ORDER BY ts", a)
    changes, last = [], None
    for r in seq:
        if r["status"] != last:
            changes.append({"at": r["ts"], "from": last, "to": r["status"], "bot": r["bot"], "event_id": r["event_id"]})
            last = r["status"]
    recent = events(org, pid, f, limit=25)["events"]
    f.url_key = None
    return {"url_key": key, "filters": f.echo(), "crawlers": crawlers, "history": history, "status_changes": changes[-50:],
            "recent_events": recent, "never_crawled": not crawlers}


# ------------------------------------------------------------------------------ errors
def errors(org: str, pid: str, f: Filters) -> Dict[str, Any]:
    w, a = f.where(org, pid)
    ew = w + " AND (status>=400 OR waf=1)"
    by_status = _q(f"SELECT status, COUNT(*) n FROM ct_events WHERE {ew} GROUP BY status ORDER BY n DESC", a)
    for s in by_status:
        s["sample_event_ids"] = _samples(ew + " AND status=?", a + [s["status"]], n=3)
    by_bot = _q(f"""SELECT COALESCE(bot,'(unidentified)') bot, verification, SUM(CASE WHEN status=403 THEN 1 ELSE 0 END) s403,
                    SUM(CASE WHEN status=404 THEN 1 ELSE 0 END) s404, SUM(CASE WHEN status>=500 THEN 1 ELSE 0 END) s5xx,
                    SUM(CASE WHEN status=429 THEN 1 ELSE 0 END) s429, SUM(CASE WHEN waf=1 THEN 1 ELSE 0 END) waf, COUNT(*) n
                    FROM ct_events WHERE {ew} GROUP BY bot, verification ORDER BY n DESC LIMIT 50""", a)
    by_url = _q(f"""SELECT url_key, MAX(is_product) is_product, COUNT(*) n, GROUP_CONCAT(DISTINCT status) statuses,
                    GROUP_CONCAT(DISTINCT bot) bots, MAX(ts) last_seen FROM ct_events WHERE {ew} GROUP BY url_key ORDER BY n DESC LIMIT 50""", a)
    for u in by_url:
        u["sample_event_ids"] = _samples(ew + " AND url_key=?", a + [u["url_key"]], n=3)
    total = _one(f"SELECT COUNT(*) n FROM ct_events WHERE {w}", a).get("n", 0)
    errs = sum(s["n"] for s in by_status)
    return {"filters": f.echo(), "requests": total, "error_rate": rate(errs, total), "by_status": by_status, "by_bot": by_bot,
            "by_url": by_url, "waf_reporting": _waf_reporting(org, pid),
            "trend": _q(f"""SELECT day, SUM(CASE WHEN status=403 THEN 1 ELSE 0 END) s403, SUM(CASE WHEN status=404 THEN 1 ELSE 0 END) s404,
                            SUM(CASE WHEN status>=500 THEN 1 ELSE 0 END) s5xx, SUM(CASE WHEN waf=1 THEN 1 ELSE 0 END) waf
                            FROM ct_events WHERE {w} GROUP BY day ORDER BY day""", a)}


# ------------------------------------------------------------------------------ CDN performance
def performance(org: str, pid: str, f: Filters) -> Dict[str, Any]:
    w, a = f.where(org, pid)
    rows = _q(f"SELECT provider, COALESCE(bot,'(unidentified)') bot, edge, latency_ms, cache, bytes FROM ct_events WHERE {w} "
              "ORDER BY ts DESC LIMIT 200000", a)

    def group(key: str) -> List[Dict[str, Any]]:
        g: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            k = r[key] or "—"
            x = g.setdefault(k, {key: k, "requests": 0, "lat": [], "bytes": 0, "cache": Counter()})
            x["requests"] += 1
            x["bytes"] += r["bytes"] or 0
            if r["latency_ms"] is not None:
                x["lat"].append(r["latency_ms"])
            x["cache"][cache_class(r["cache"])] += 1
        out = []
        for x in sorted(g.values(), key=lambda v: -v["requests"])[:30]:
            known = x["cache"]["hit"] + x["cache"]["miss"]
            out.append({key: x[key], "requests": x["requests"], "bytes": x["bytes"], "latency_ms": {"p50": pct(x["lat"], 50),
                        "p95": pct(x["lat"], 95), "p99": pct(x["lat"], 99), "n": len(x["lat"])},
                        "cache_hit_ratio": rate(x["cache"]["hit"], known), "cache": dict(x["cache"])})
        return out

    lat = [r["latency_ms"] for r in rows if r["latency_ms"] is not None]
    hits = sum(1 for r in rows if cache_class(r["cache"]) == "hit")
    known = sum(1 for r in rows if cache_class(r["cache"]) in ("hit", "miss"))
    return {"filters": f.echo(), "requests": len(rows), "bytes": sum(r["bytes"] or 0 for r in rows),
            "latency_ms": {"p50": pct(lat, 50), "p95": pct(lat, 95), "p99": pct(lat, 99), "n": len(lat)},
            "cache_hit_ratio": rate(hits, known), "by_provider": group("provider"), "by_bot": group("bot"), "by_edge": group("edge"),
            "bandwidth": _q(f"SELECT day, COALESCE(SUM(bytes),0) bytes, COUNT(*) requests FROM ct_events WHERE {w} GROUP BY day ORDER BY day", a),
            "latency_basis": "Edge time to first byte where the provider reports it (Cloudflare), otherwise total request time."}


# ------------------------------------------------------------------------------ events
def events(org: str, pid: str, f: Filters, limit: int = 100, offset: int = 0, ids: Optional[List[str]] = None) -> Dict[str, Any]:
    if ids:
        ph = ",".join("?" * len(ids))
        rows = store.rows(_raw(f"SELECT * FROM ct_events WHERE org_id=? AND project_id=? AND event_id IN ({ph}) ORDER BY ts DESC",
                               [org, pid, *ids]))
        return {"events": rows, "total": len(rows)}
    w, a = f.where(org, pid)
    rows = store.rows(_raw(f"SELECT * FROM ct_events WHERE {w} ORDER BY ts DESC LIMIT ? OFFSET ?", [*a, limit, offset]))
    total = _one(f"SELECT COUNT(*) n FROM ct_events WHERE {w}", a).get("n", 0)
    return {"events": rows, "total": total}


def _raw(sql: str, args: List[Any]) -> List[Any]:
    with store.connect() as c:
        return c.execute(sql, args).fetchall()


def event_detail(org: str, pid: str, eid: str) -> Optional[Dict[str, Any]]:
    from app.crawler_telemetry.ingest import raw_line

    e = store.get_event(org, pid, eid)
    if not e:
        return None
    b = store.get_batch(org, pid, e["batch_id"]) or {}
    line = raw_line(b.get("raw_path"), e["line_no"])
    return {**e, "batch": {k: b.get(k) for k in ("batch_id", "received_at", "auth_method", "status", "lines", "provider", "raw_expires_at")},
            "raw_line": line,
            "raw_status": "available" if line is not None else ("expired" if not b.get("raw_path") or not Path(b["raw_path"]).is_file() else "missing")}


# ------------------------------------------------------------------------------ crawl vs. AI citations join
def crawl_vs_citations(org: str, pid: str, f: Filters, limit: int = 200) -> Dict[str, Any]:
    """Join crawler telemetry (`ct_events.url_key`) with owned AI citations (`ai_visibility_citations.canonical_url`).

    Separates access problems (cited pages returning crawler errors or never crawled) from content gaps
    (crawled pages that earn zero AI citations).
    """
    from urllib.parse import urlsplit
    from app.crawler_telemetry import ingest as ct_ingest
    from app.ai_visibility import store as aiv_store

    w, a = f.where(org, pid)
    crawl_rows = _q(
        f"""SELECT url_key, COUNT(*) requests, SUM(ai) ai_requests,
                   SUM(CASE WHEN verification='VERIFIED_IP' THEN 1 ELSE 0 END) verified,
                   SUM(CASE WHEN status>=400 THEN 1 ELSE 0 END) errors,
                   COUNT(DISTINCT bot) bots, MIN(ts) first_crawl, MAX(ts) last_crawl
            FROM ct_events WHERE {w} GROUP BY url_key""",
        a,
    )
    crawled: Dict[str, Dict[str, Any]] = {r["url_key"]: r for r in crawl_rows}

    cited: Dict[str, Dict[str, Any]] = {}
    try:
        with aiv_store.connect() as conn:
            c_rows = conn.execute(
                """SELECT canonical_url, url, engine_key, prompt_id, observed_at
                   FROM ai_visibility_citations
                   WHERE org_id=? AND project_id=? AND ownership='owned' AND observed_at>=?""",
                (org, pid, f.since()),
            ).fetchall()
        for r in c_rows:
            raw_u = r["canonical_url"] or r["url"] or ""
            if not raw_u:
                continue
            parts = urlsplit(raw_u.strip())
            if not parts.hostname:
                continue
            key = ct_ingest.url_key(parts.hostname, parts.path)
            slot = cited.setdefault(
                key,
                {
                    "url": raw_u,
                    "citations": 0,
                    "engines": set(),
                    "prompts": set(),
                    "first_cited": r["observed_at"],
                    "last_cited": r["observed_at"],
                },
            )
            slot["citations"] += 1
            if r["engine_key"]:
                slot["engines"].add(r["engine_key"])
            if r["prompt_id"]:
                slot["prompts"].add(r["prompt_id"])
            if r["observed_at"] < slot["first_cited"]:
                slot["first_cited"] = r["observed_at"]
            if r["observed_at"] > slot["last_cited"]:
                slot["last_cited"] = r["observed_at"]
    except Exception:
        cited = {}

    all_keys = set(crawled) | set(cited)
    counts = Counter()
    rows: List[Dict[str, Any]] = []
    for key in all_keys:
        cr = crawled.get(key)
        ci = cited.get(key)
        c_req = int(cr["requests"]) if cr else 0
        c_ai = int(cr["ai_requests"] or 0) if cr else 0
        c_err = int(cr["errors"] or 0) if cr else 0
        c_ver = int(cr["verified"] or 0) if cr else 0
        cites = int(ci["citations"]) if ci else 0

        if cites > 0 and c_err > 0:
            bucket = "cited_with_crawl_errors"
        elif cites > 0 and c_req > 0:
            bucket = "crawled_and_cited"
        elif cites > 0:
            bucket = "cited_not_crawled"
        else:
            bucket = "crawled_not_cited"
        counts[bucket] += 1

        lag_days: Optional[float] = None
        if cr and ci and cr.get("first_crawl") and ci.get("first_cited"):
            try:
                t_crawl = datetime.fromisoformat(str(cr["first_crawl"]).replace("Z", "+00:00"))
                t_cite = datetime.fromisoformat(str(ci["first_cited"]).replace("Z", "+00:00"))
                lag_days = round((t_cite - t_crawl).total_seconds() / 86400, 2)
            except ValueError:
                lag_days = None

        rows.append(
            {
                "url_key": key,
                "url": ci["url"] if ci else key,
                "bucket": bucket,
                "crawl_requests": c_req,
                "ai_crawl_requests": c_ai,
                "verified_crawls": c_ver,
                "crawl_errors": c_err,
                "bots": int(cr["bots"]) if cr else 0,
                "last_crawl": cr["last_crawl"] if cr else None,
                "citations": cites,
                "engines": sorted(ci["engines"]) if ci else [],
                "prompts": len(ci["prompts"]) if ci else 0,
                "last_cited": ci["last_cited"] if ci else None,
                "crawl_to_citation_lag_days": lag_days,
            }
        )

    bucket_rank = {
        "cited_with_crawl_errors": 0,
        "crawled_and_cited": 1,
        "cited_not_crawled": 2,
        "crawled_not_cited": 3,
    }
    rows.sort(key=lambda r: (bucket_rank[r["bucket"]], -r["citations"], -r["crawl_requests"]))
    total_crawled = len(crawled)
    total_cited = len(cited)
    both = counts["crawled_and_cited"] + counts["cited_with_crawl_errors"]
    return {
        "filters": f.echo(),
        "has_crawl_data": total_crawled > 0,
        "has_citation_data": total_cited > 0,
        "totals": {
            "unique_urls": len(all_keys),
            "crawled_urls": total_crawled,
            "cited_urls": total_cited,
            "crawled_and_cited": counts["crawled_and_cited"],
            "cited_with_crawl_errors": counts["cited_with_crawl_errors"],
            "cited_not_crawled": counts["cited_not_crawled"],
            "crawled_not_cited": counts["crawled_not_cited"],
            "citation_rate_of_crawled": rate(both, total_crawled),
            "crawl_coverage_of_cited": rate(both, total_cited),
        },
        "rows": rows[: max(1, min(limit, 500))],
    }
