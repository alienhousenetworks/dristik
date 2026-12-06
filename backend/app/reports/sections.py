"""Report sections: one structured, evidence-labelled format for every report widget.

Every widget is turned into the same shape, rendered identically by the HTML/email report and by
the frontend:

    {
      "widget_id", "title", "pillar",
      "status":   MEASURED | OBSERVED | ESTIMATED | DERIVED | NOT_CONNECTED | NOT_CONFIGURED | NOT_MEASURED | FAILED,
      "reason":   why there is no data (when status carries no value),
      "link":     in-app path to the full view,
      "kpis":     [{"label", "value", "unit", "delta", "delta_unit", "good_when", "note"}],
      "tables":   [{"title", "columns": [{"key", "label", "align"}], "rows": [...], "total"}],
      "findings": [{"severity": "good" | "warn" | "bad" | "info", "text"}],
      "evidence": {"class", "source", "method", "as_of"},
    }

Rules: sections never call paid providers (research data is read from cache only), never turn a
missing value into zero, and one failing section never fails the report.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)
VALUE_STATUSES = {"MEASURED", "OBSERVED", "ESTIMATED", "DERIVED", "STALE"}
TABLE_ROWS = 15


def _period(days: int) -> int:
    return min((7, 28, 90), key=lambda p: abs(p - int(days or 28)))


def section(widget_id: str, title: str, pillar: str, *, status: str, reason: Optional[str] = None, link: Optional[str] = None,
            kpis: Optional[List[Dict[str, Any]]] = None, tables: Optional[List[Dict[str, Any]]] = None,
            findings: Optional[List[Dict[str, Any]]] = None, evidence: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"widget_id": widget_id, "title": title, "pillar": pillar, "status": status,
            "reason": reason if status not in VALUE_STATUSES else None, "link": link,
            "kpis": kpis or [], "tables": tables or [], "findings": findings or [],
            "evidence": evidence or {"class": None, "source": None, "method": None, "as_of": None}}


def kpi(label: str, value: Any, unit: str = "", *, delta: Optional[float] = None, delta_unit: str = "%",
        good_when: str = "up", note: Optional[str] = None) -> Dict[str, Any]:
    return {"label": label, "value": value, "unit": unit, "delta": delta, "delta_unit": delta_unit, "good_when": good_when,
            "note": note}


def table(title: str, columns: List[tuple], rows: List[Dict[str, Any]], total: Optional[int] = None) -> Dict[str, Any]:
    return {"title": title, "columns": [{"key": k, "label": lbl, "align": (a[0] if a else "left")} for k, lbl, *a in columns],
            "rows": rows[:TABLE_ROWS], "total": len(rows) if total is None else total}


def finding(severity: str, text: str) -> Dict[str, str]:
    return {"severity": severity, "text": text}


# ------------------------------------------------------------------ builders
def _kpis(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    from app.workspace import kpis

    envs = kpis.collect_kpis(org_id, project)
    rows, missing = [], []
    for e in envs.values():
        status = e.get("measurement_status")
        if status in VALUE_STATUSES:
            rows.append(kpi(e.get("label") or e["metric_id"], e.get("value"), e.get("unit") or "",
                            note=f"{e.get('evidence_class')} · {(e.get('source') or {}).get('provider') or ''}".strip(" ·")))
        else:
            missing.append(f"{e.get('label') or e['metric_id']}: {e.get('reason')}")
    status = "MEASURED" if rows else "NOT_MEASURED"
    return section("command.kpis", "Executive KPI summary", "Overview", status=status,
                   reason=None if rows else "No KPI has data yet; connect sources and run an audit.", link="/dashboard",
                   kpis=rows, findings=[finding("info", m) for m in missing[:6]],
                   evidence={"class": "MIXED", "source": "Canonical project KPIs (each tile names its evidence)", "method": None,
                             "as_of": datetime.now(timezone.utc).isoformat()})


def _search(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    from app.workspace import search_performance

    p = _period(days)
    d = search_performance.build(org_id, project, period_days=p)
    gsc = (d.get("sources") or {}).get("google_search_console") or {}
    tiles = []
    for group in ("search", "analytics"):
        for m in (d.get("kpis") or {}).get(group) or []:
            env = m.get("envelope") or {}
            if env.get("measurement_status") in VALUE_STATUSES and env.get("value") is not None:
                tiles.append(kpi(env.get("label") or env["metric_id"], env["value"], env.get("unit") or "",
                                 delta=m.get("change_pct"), good_when="up" if m.get("higher_is_better", True) else "down",
                                 note="GA4" if group == "analytics" else "Search Console"))
    if not tiles:
        return section("seo.search_performance", f"Search performance (last {p} days)", "SEO",
                       status=gsc.get("status") or "NOT_CONNECTED",
                       reason=gsc.get("reason") or "Connect Google Search Console to report search performance.",
                       link="/seo/performance")
    queries = (d.get("queries") or {}).get("rows") or []
    opps = d.get("opportunities") or []
    return section(
        "seo.search_performance", f"Search performance (last {p} days)", "SEO", status="MEASURED", link="/seo/performance",
        kpis=tiles,
        tables=[table("Top queries", [("query", "Query"), ("clicks", "Clicks", "right"), ("impressions", "Impressions", "right"),
                                      ("position", "Position", "right")], queries, (d.get("queries") or {}).get("row_count"))],
        findings=[finding("warn", o.get("title") or o.get("summary") or str(o.get("type"))) for o in opps[:5]],
        evidence={"class": "OBSERVED", "source": "Google Search Console + GA4 (Organic Search)",
                  "method": "; ".join(d.get("notes") or []), "as_of": gsc.get("last_success_at")})


def _movement(r: Dict[str, Any]) -> str:
    change = r["change"]
    if change > 90:
        moved = "entered the top 100"
    elif change < -90:
        moved = "dropped out of the top 100"
    else:
        moved = f"{'up' if change > 0 else 'down'} {abs(change)} places"
    return f"“{r['keyword']}” {moved} (now {r['position'] or '>100'})."


def _positions(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    from app.research import rank_tracking

    d = rank_tracking.report(org_id, project, days=max(7, days))
    if d["status"] != "OBSERVED":
        return section("seo.position_tracking", "Position tracking", "SEO", status=d["status"], reason=d["reason"],
                       link="/seo/position-tracking")
    s = d["summary"]
    dist = s["distribution"]
    rows = sorted((r for r in d["rows"] if r["checked"]), key=lambda r: (r["position"] is None, r["position"] or 0))
    movers = sorted((r for r in rows if r["change"]), key=lambda r: -abs(r["change"]))
    findings = [finding("good" if r["change"] > 0 else "bad", _movement(r)) for r in movers[:5]]
    for c, v in (s.get("competitor_visibility") or {}).items():
        if v is not None and s["visibility"]["value"] is not None and v > s["visibility"]["value"]:
            findings.append(finding("warn", f"{c} has higher visibility ({v}%) than you ({s['visibility']['value']}%) on the same SERPs."))
    return section(
        "seo.position_tracking", "Position tracking", "SEO", status="OBSERVED", link="/seo/position-tracking",
        kpis=[kpi("Visibility", s["visibility"]["value"], "%", note="DERIVED from positions (CTR curve)"),
              kpi("Average position", s["average_position"], good_when="down"),
              kpi("Top 3 / Top 10", f"{dist['top3']} / {dist['top3'] + dist['top10']}", note="cumulative"),
              kpi("Improved / declined", f"{s['improved']} / {s['declined']}"),
              kpi("AI Overviews citing you", f"{s['ai_overviews']['cited']} / {s['ai_overviews']['present']}")],
        tables=[table("Tracked keywords", [("keyword", "Keyword"), ("position", "Position", "right"), ("change", "Change", "right"),
                                           ("url", "Ranking URL")],
                      [{"keyword": r["keyword"], "position": r["position"] if r["position"] is not None else ">100",
                        "change": r["change"], "url": r["url"]} for r in rows], len(rows))],
        findings=findings,
        evidence={"class": "OBSERVED", "source": d["evidence"]["source"], "method": s["visibility"]["method"],
                  "as_of": max((r["checked_at"] for r in rows if r["checked_at"]), default=None)})


def _ai_search(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    from app.research import ai_search

    d = ai_search.report(org_id, project, days=max(7, days))
    if d["status"] != "OBSERVED":
        return section("geo.ai_search", "Google AI Overviews & AI Mode", "GEO", status=d["status"], reason=d["reason"],
                       link="/geo/ai-overviews")
    a, m = d["ai_overviews"], d["ai_mode"]
    findings = [finding("warn", f"“{o['keyword']}”: {o['why']}") for o in a["opportunities"][:5]]
    for c, n in (a.get("competitor_citations") or {}).items():
        if n > a["summary"]["cited"]:
            findings.append(finding("bad", f"{c} is cited in {n} AI Overviews; you are cited in {a['summary']['cited']}."))
    return section(
        "geo.ai_search", "Google AI Overviews & AI Mode", "GEO", status="OBSERVED", link="/geo/ai-overviews",
        kpis=[kpi("AI Overview shown", a["summary"]["presence_rate"], "%", note=f"{a['summary']['with_ai_overview']} of {a['summary']['checked']} SERPs"),
              kpi("AI Overview citation rate", a["summary"]["citation_rate"], "%", note=f"{a['summary']['cited']} citing you"),
              kpi("AI Mode citation rate", m["summary"]["citation_rate"], "%", note=f"{m['summary']['checked']} keywords checked")],
        tables=[table("Most-cited sources in AI Overviews", [("domain", "Domain"), ("answers", "Answers", "right"), ("who", "Who")],
                      [{"domain": t["domain"], "answers": t["answers"],
                        "who": "you" if t["is_you"] else ("competitor" if t["competitor"] else "third party")}
                       for t in a["top_cited_domains"]])],
        findings=findings,
        evidence={"class": "OBSERVED", "source": a["source"], "method": d["evidence"]["note"], "as_of": None})


def _keywords(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    from app.workspace.store import get_registry

    rows = get_registry().list_keywords(org_id, project["project_id"])
    if not rows:
        return section("seo.keywords", "Keyword portfolio", "SEO", status="NOT_CONFIGURED",
                       reason="No saved keywords. Save keywords from Keyword Research.", link="/seo/keyword-research")
    tags: Dict[str, int] = {}
    for r in rows:
        for t in r["tags"]:
            tags[t] = tags.get(t, 0) + 1
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    return section(
        "seo.keywords", "Keyword portfolio", "SEO", status="DERIVED", link="/seo/keyword-research?tab=saved",
        kpis=[kpi("Saved keywords", len(rows)), kpi("Tracked for rankings", sum(1 for r in rows if r["tracked"])),
              kpi("Added this period", sum(1 for r in rows if r["added_at"] >= since)),
              kpi("Markets", len({r["country"] for r in rows}))],
        tables=[table("Keyword groups", [("tag", "Tag"), ("keywords", "Keywords", "right")],
                      [{"tag": t, "keywords": n} for t, n in sorted(tags.items(), key=lambda kv: -kv[1])])],
        evidence={"class": "COMPUTED", "source": "Project keyword list", "method": None, "as_of": None})


def _backlinks(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    from app.research import backlinks

    s = backlinks.summary(org_id, project["primary_domain"], cache_only=True)
    decisions = backlinks.decision_store().all(org_id, project["project_id"])
    counts = {k: sum(1 for v in decisions.values() if v["decision"] == k) for k in ("disavow", "keep", "review")}
    if not s.get("metrics"):
        return section("seo.backlinks", "Backlink profile", "SEO", status=s["status"], reason=s["reason"],
                       link="/seo/backlink-research",
                       kpis=[kpi("Domains marked disavow", counts["disavow"])] if decisions else [])
    mtr = s["metrics"]
    findings = []
    if (mtr.get("spam_score") or 0) >= 30:
        findings.append(finding("warn", f"Index spam score is {mtr['spam_score']}; review flagged domains in the backlink audit."))
    if mtr.get("broken_backlinks"):
        findings.append(finding("warn", f"{mtr['broken_backlinks']} backlinks point to broken pages; redirect them to recover link equity."))
    return section(
        "seo.backlinks", "Backlink profile", "SEO", status="ESTIMATED", link="/seo/backlink-research",
        kpis=[kpi("Referring domains", mtr["referring_domains"]), kpi("Backlinks", mtr["backlinks"]),
              kpi("Domain rank (0–1000)", mtr["domain_rank"]),
              kpi("Dofollow share", round(mtr["dofollow_share"] * 100, 1) if mtr.get("dofollow_share") is not None else None, "%"),
              kpi("Disavow / keep / review", f"{counts['disavow']} / {counts['keep']} / {counts['review']}")],
        tables=[table("Top referring TLDs", [("tld", "TLD"), ("count", "Domains", "right")], mtr.get("top_tlds") or [])],
        findings=findings,
        evidence={"class": "ESTIMATED_THIRD_PARTY", "source": "DataForSEO Backlinks index (cached)", "method": s.get("note"),
                  "as_of": s.get("fetched_at")})


def _competitors(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    from app.workspace import competitive

    d = competitive.choice_share(org_id, project)
    if d.get("status") not in VALUE_STATUSES:
        return section("geo.competitors", "AI choice share vs competitors", "GEO", status=d.get("status") or "NOT_MEASURED",
                       reason=d.get("reason"), link="/competitors")
    rows = d.get("rows") or []
    return section(
        "geo.competitors", "AI choice share vs competitors", "GEO", status=d["status"], link="/competitors",
        kpis=[kpi("Live AI answers analysed", d.get("answers"))],
        tables=[table("Choice share", [("name", "Brand"), ("choice_share_pct", "Choice share", "right"),
                                       ("presence_rate_pct", "Presence", "right"), ("citation_rate_pct", "Cited", "right")],
                      [{k: r.get(k) for k in ("name", "choice_share_pct", "presence_rate_pct", "citation_rate_pct")} for r in rows])],
        evidence={"class": "DERIVED", "source": "Live AI answers stored by the latest audit", "method": d.get("method"),
                  "as_of": d.get("observed_at")})


def _prospects(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    from app.workspace import pr_prospects

    d = pr_prospects.discover(org_id, project)
    rows = [p for p in d["prospects"] if not p["channel"]]
    if not rows:
        return section("geo.pr_prospects", "AI PR prospects", "GEO", status=d["status"] if d["status"] != "DERIVED" else "NOT_MEASURED",
                       reason=d["reason"] or "No prospects yet.", link="/geo/pr-prospects")
    return section(
        "geo.pr_prospects", "AI PR prospects", "GEO", status="DERIVED", link="/geo/pr-prospects",
        kpis=[kpi("Prospects", len(rows)), kpi("On campaign board", sum(1 for p in rows if p["on_campaign_board"]))],
        tables=[table("Top prospects", [("domain", "Site"), ("score", "Score", "right"), ("ai_citations", "AI citations", "right"),
                                        ("why", "Evidence")],
                      [{"domain": p["domain"], "score": p["score"], "ai_citations": p["ai_citations"],
                        "why": (p["evidence"][0]["detail"] if p["evidence"] else "")} for p in rows], len(rows))],
        evidence={"class": "DERIVED", "source": "AI Overview/AI Mode citations and AI answers", "method": d["score_method"],
                  "as_of": None})


def _media(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    from app.research import media

    d = media.report(org_id, project, days=days)
    if d["status"] != "ESTIMATED":
        return section("geo.media", "Brand mentions (media monitoring)", "GEO", status=d["status"], reason=d["reason"],
                       link="/geo/media-monitoring")
    s = d["summary"]
    sent = s["sentiment"]
    findings = []
    if sent["negative"]:
        findings.append(finding("warn", f"{sent['negative']} mention(s) in the period read as negative (provider estimate)."))
    if s["new_in_period"]:
        findings.append(finding("info", f"{s['new_in_period']} new mention(s) first seen in the period."))
    return section(
        "geo.media", "Brand mentions (media monitoring)", "GEO", status="ESTIMATED", link="/geo/media-monitoring",
        kpis=[kpi("Mentions in period", s["mentions_in_period"]), kpi("New in period", s["new_in_period"]),
              kpi("Positive / neutral / negative", f"{sent['positive']} / {sent['neutral']} / {sent['negative']}",
                  note=f"provider estimate · {sent['without_estimate']} without"),
              kpi("Sources", len(s["top_sources"]))],
        tables=[table("Top sources", [("domain", "Site"), ("mentions", "Mentions", "right"), ("domain_rank", "Domain rank", "right")],
                      s["top_sources"]),
                table("Latest mentions", [("published_at", "Published"), ("title", "Title"), ("domain", "Site"), ("sentiment", "Sentiment")],
                      [{"published_at": (m["published_at"] or "")[:10], "title": m["title"], "domain": m["domain"],
                        "sentiment": m["sentiment"]} for m in d["mentions"]])],
        findings=findings,
        evidence={"class": "ESTIMATED_THIRD_PARTY", "source": d["evidence"]["source"], "method": d["evidence"]["note"],
                  "as_of": d["checks"][0]["checked_at"] if d["checks"] else None})


def _ai_traffic(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    from app.workspace import ai_traffic
    from app.workspace.store import get_registry

    p = _period(days)
    keys = get_registry().list_site_keys(org_id, project["project_id"])
    d = ai_traffic.build({**project, "org_id": org_id}, keys, period_days=p)
    if d["status"] != "MEASURED":
        return section("geo.ai_traffic", f"AI referral traffic & revenue (last {p} days)", "GEO", status=d["status"],
                       reason=d.get("reason"), link="/geo/ai-traffic")
    labels = {"sessions": ("Sessions", ""), "ai_sessions": ("AI sessions", ""), "ai_share_pct": ("AI share of sessions", "%"),
              "conversions": ("AI conversions", ""), "revenue": ("AI revenue", ""), "ai_conversion_rate_pct": ("AI conversion rate", "%")}
    tiles = []
    for key, (label, unit) in labels.items():
        m = (d.get("kpis") or {}).get(key)
        if m and m.get("value") is not None:
            pts = m.get("change_pts")
            tiles.append(kpi(label, m["value"], unit, delta=pts if pts is not None else m.get("change_pct"),
                             delta_unit="pts" if pts is not None else "%"))
    return section(
        "geo.ai_traffic", f"AI referral traffic & revenue (last {p} days)", "GEO", status="MEASURED", link="/geo/ai-traffic",
        kpis=tiles,
        tables=[table("By AI platform", [("platform", "Platform"), ("sessions", "Sessions", "right"), ("conversions", "Conversions", "right"),
                                         ("revenue", "Revenue", "right")], d.get("by_platform") or []),
                table("Top AI landing pages", [("landing_page", "Page"), ("ai_sessions", "AI sessions", "right")], d.get("top_pages") or [])],
        findings=[finding("info", f"{d.get('not_attributable_sessions', 0)} sessions arrived without a referrer and are not attributed.")],
        evidence={"class": "OBSERVED", "source": "Dristik first-party events", "method": d.get("disclosure"), "as_of": d.get("observed_at")})


def _brand_facts(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    from app.workspace import brand_facts

    facts = brand_facts.list_facts(org_id, project["project_id"])
    if not facts:
        return section("geo.brand_facts", "Canonical brand facts", "GEO", status="NOT_CONFIGURED",
                       reason="No canonical brand facts recorded yet.", link="/geo/prompt-lab")
    return section(
        "geo.brand_facts", "Canonical brand facts", "GEO", status="DERIVED", link="/geo/prompt-lab",
        kpis=[kpi("Facts recorded", len(facts))],
        tables=[table("Facts", [("category", "Category"), ("fact_key", "Fact"), ("fact_value", "Value")],
                      [{k: f.get(k) for k in ("category", "fact_key", "fact_value")} for f in facts])],
        evidence={"class": "COMPUTED", "source": "Team-curated canonical facts", "method": None, "as_of": None})


def _local(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    from app.workspace import gbp_changes, local_hub

    d = local_hub.get_local_overview(org_id, project)
    gbp = d.get("gbp") or {}
    changes = gbp_changes.list_changes(org_id, project["project_id"], limit=200)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    recent = [c for c in changes if (c.get("published_at") or "") >= since]
    tiles = [kpi(str(k).replace("_", " ").capitalize(), v) for k, v in (gbp.get("metrics") or {}).items()
             if isinstance(v, (int, float))][:6]
    tiles += [kpi("Profile changes published", len(recent)),
              kpi("Awaiting approval", sum(1 for c in changes if c["status"] == "submitted"))]
    grids = d.get("geogrids") or []
    status = gbp.get("status") or "NOT_CONNECTED"
    return section(
        "local.overview", "Local SEO & Business Profile", "Local",
        status=status if status in VALUE_STATUSES or not (recent or grids) else "DERIVED",
        reason=gbp.get("reason"), link="/local", kpis=tiles,
        tables=[table("Geo-grid scans", [("keyword", "Keyword"), ("grid_size", "Grid"), ("solv_pct", "Share of local voice", "right"),
                                         ("created_at", "Scanned")],
                      [{k: g.get(k) for k in ("keyword", "grid_size", "solv_pct", "created_at")} for g in grids]),
                table("Recent profile changes", [("kind", "Change"), ("status", "Status"), ("published_at", "Published"),
                                                 ("verified", "Verified")],
                      [{"kind": c["kind"], "status": c["status"], "published_at": c.get("published_at"),
                        "verified": c.get("verified")} for c in changes[:15]])],
        evidence={"class": "OBSERVED", "source": "Google Business Profile, citations and geo-grid scans", "method": None,
                  "as_of": None})


def _alerts(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    from app.workspace.monitoring import get_monitor_store

    rows = get_monitor_store().list(org_id, project["project_id"], limit=200)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    recent = [a for a in rows if a["created_at"] >= since]
    open_ = [a for a in rows if not a.get("acknowledged_at")]
    sev = {"critical": "bad", "high": "bad", "warning": "warn", "medium": "warn"}
    return section(
        "monitoring.alerts", "Alerts & monitoring", "Overview", status="DERIVED", link="/dashboard/alerts",
        kpis=[kpi("Alerts this period", len(recent)), kpi("Open alerts", len(open_), good_when="down")],
        findings=[finding(sev.get(str(a["severity"]).lower(), "info"), f"{a['title']} — {a['detail']}") for a in open_[:8]],
        tables=[table("Alerts", [("created_at", "When"), ("severity", "Severity"), ("title", "Alert")],
                      [{k: a[k] for k in ("created_at", "severity", "title")} for a in recent])],
        evidence={"class": "DERIVED", "source": "Rules comparing stored observations", "method": None, "as_of": None})


def _usage(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    from app.connectors import gateway

    u = gateway.usage_summary(org_id, days=days)
    items = [i for i in u["items"] if i["calls"]]
    return section(
        "usage.costs", "Data provider usage", "Overview", status="MEASURED" if items else "NOT_MEASURED",
        reason=None if items else "No provider calls in this period.", link="/integrations",
        kpis=[kpi("Provider calls", sum(i["calls"] for i in items)), kpi("Credits used", u["total_credits"]),
              kpi("Reported cost", u["total_cost_usd"], "USD", note=u["cost_note"])],
        tables=[table("By provider", [("provider", "Provider"), ("mode", "Key"), ("calls", "Calls", "right"),
                                      ("cost_usd", "USD", "right")], items)],
        evidence={"class": "MEASURED", "source": "Dristik usage ledger", "method": u["cost_note"], "as_of": None})


BUILDERS: Dict[str, tuple] = {
    "command.kpis": ("Executive KPI summary", "Overview", _kpis),
    "monitoring.alerts": ("Alerts & monitoring", "Overview", _alerts),
    "seo.search_performance": ("Search performance (GSC + GA4)", "SEO", _search),
    "seo.position_tracking": ("Position tracking", "SEO", _positions),
    "seo.keywords": ("Keyword portfolio", "SEO", _keywords),
    "seo.backlinks": ("Backlink profile", "SEO", _backlinks),
    "geo.ai_search": ("Google AI Overviews & AI Mode", "GEO", _ai_search),
    "geo.competitors": ("AI choice share vs competitors", "GEO", _competitors),
    "geo.ai_traffic": ("AI referral traffic & revenue", "GEO", _ai_traffic),
    "geo.pr_prospects": ("AI PR prospects", "GEO", _prospects),
    "geo.media": ("Brand mentions (media monitoring)", "GEO", _media),
    "geo.brand_facts": ("Canonical brand facts", "GEO", _brand_facts),
    "local.overview": ("Local SEO & Business Profile", "Local", _local),
    "usage.costs": ("Data provider usage", "Overview", _usage),
}


def catalog() -> List[Dict[str, str]]:
    return [{"widget_id": wid, "label": label, "pillar": pillar} for wid, (label, pillar, _) in BUILDERS.items()]


def build(widget_id: str, org_id: str, project: Dict[str, Any], period_days: int) -> Dict[str, Any]:
    entry = BUILDERS.get(widget_id)
    if entry is None:
        return section(widget_id, widget_id, "Other", status="FAILED", reason="Unknown report widget.")
    label, pillar, fn = entry
    try:
        return fn(org_id, project, int(period_days or 28))
    except Exception as exc:  # one section must not break the report
        logger.exception("Report section %s failed for project %s", widget_id, project.get("project_id"))
        return section(widget_id, label, pillar, status="FAILED",
                       reason=f"This section could not be generated ({type(exc).__name__}). Other sections are unaffected.")
