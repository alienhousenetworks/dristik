"""Read-only MCP tools and resources for AI clients (Claude Desktop, Cursor, ChatGPT and other MCP clients).

Rules every tool and resource follows:
* The organisation is the authenticated principal's. No tool takes an organisation argument; a project ID is looked up
  inside that organisation, and a token's project allow-list and role ceiling apply.
* Every response is the same envelope: status, data, date_range, freshness, coverage, sources, limitations, error.
* When a source is not connected or has not measured anything, the status says so and data is empty. Nothing is
  estimated or filled in.
* Read-only: no tool writes, starts work or sends anything.
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.enterprise_integrations import auth, store

OK, PARTIAL, NOT_CONNECTED, NOT_MEASURED, UNAVAILABLE, ERROR = "OK", "PARTIAL", "NOT_CONNECTED", "NOT_MEASURED", "UNAVAILABLE", "ERROR"
MAX_ROWS = 200


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def principal_for(user: Any, token_principal: Optional[auth.Principal] = None) -> auth.Principal:
    """Signed-in users and legacy connection keys get a principal too, so rate limits and audit apply to every caller."""
    if token_principal is not None:
        return token_principal
    role = getattr(user.role, "value", user.role)
    p = auth.Principal(org_id=user.org_id, user_id=user.user_id, email=user.email or "", role=str(role), scopes=["mcp:read"], project_ids=[],
                       token_id=user.user_id, kind="connection_key" if getattr(user, "auth_provider", "") == "dristik_connect" else "session",
                       rate_per_minute=120)
    auth.rate_check(p)
    return p


# ------------------------------------------------------------------------------ envelope
def envelope(status: str, data: Any, *, start: Optional[str] = None, end: Optional[str] = None, freshness: Optional[str] = None,
             coverage: Optional[List[Dict[str, Any]]] = None, sources: Optional[List[Dict[str, Any]]] = None,
             limitations: Optional[List[str]] = None, error: Optional[Dict[str, Any]] = None, project_id: Optional[str] = None) -> Dict[str, Any]:
    stale = None
    if freshness:
        try:
            ts = datetime.fromisoformat(str(freshness).replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            stale = (datetime.now(timezone.utc) - ts).total_seconds() > 7 * 86400
        except ValueError:
            stale = None
    return {"status": status, "project_id": project_id, "data": data,
            "date_range": {"start": start, "end": end, "timezone": "UTC", "end_inclusive": True} if start else None,
            "freshness": {"last_data_at": freshness, "generated_at": store.now(), "stale": stale},
            "coverage": coverage or [], "sources": sources or [], "limitations": list(dict.fromkeys(limitations or [])), "error": error}


def _days(args: Dict[str, Any], default: int = 30, cap: int = 365) -> Tuple[int, date, date]:
    try:
        d = int(args.get("days") or default)
    except (TypeError, ValueError):
        raise ToolError("invalid_argument", "days must be a whole number.")
    if not 1 <= d <= cap:
        raise ToolError("invalid_argument", f"days must be between 1 and {cap}.")
    end = datetime.now(timezone.utc).date()
    return d, end - timedelta(days=d - 1), end


def _project(p: auth.Principal, args: Dict[str, Any]) -> Dict[str, Any]:
    from app.workspace.store import ProjectNotFound, get_registry

    if "org_id" in args or "organization_id" in args or "tenant_id" in args:
        raise ToolError("invalid_argument", "The organisation comes from your credential; do not pass an organisation ID.")
    pid = str(args.get("project_id") or "").strip()
    reg = get_registry()
    if not pid:
        allowed = [x for x in reg.list_projects(p.org_id) if p.allows_project(x["project_id"])]
        if len(allowed) != 1:
            raise ToolError("invalid_argument", "project_id is required (list projects with the dristik://projects resource).")
        return allowed[0]
    if not p.allows_project(pid):
        raise ToolError("forbidden", "This credential is not allowed to read that project.")
    try:
        return reg.get_project(p.org_id, pid)
    except ProjectNotFound:
        raise ToolError("not_found", "Project not found.")


def _bi(p: auth.Principal, project: Dict[str, Any], plan: Dict[str, Any], start: date, end: date, *, limit: int = MAX_ROWS) -> Tuple[Dict[str, Any], str]:
    from app.bi import engine

    plan = {**plan, "date_range": {"preset": "custom", "start": start.isoformat(), "end": end.isoformat()}, "limit": limit}
    try:
        res = engine.execute(p.org_id, project, plan, user=p.user(), with_references=False)
    except engine.AccessDenied as exc:
        raise ToolError("forbidden", str(exc))
    sts = [c.get("status") for c in res["coverage"]]
    if res["rows"] and all(s == "MEASURED" for s in sts):
        status = OK
    elif res["rows"]:
        status = PARTIAL
    elif any(s in ("NOT_CONNECTED", "NOT_CONFIGURED") for s in sts):
        status = NOT_CONNECTED
    elif any(s == "UNAVAILABLE" for s in sts):
        status = UNAVAILABLE
    else:
        status = NOT_MEASURED
    return res, status


def _bi_env(res: Dict[str, Any], status: str, data: Any, project: Dict[str, Any], start: date, end: date, extra_limits: Optional[List[str]] = None) -> Dict[str, Any]:
    from app.bi.catalog import DATASETS

    cov = [{"dataset": c.get("dataset"), "status": c.get("status"), "reason": c.get("reason"), "rows_scanned": c.get("rows_scanned"),
            "last_data_at": c.get("last_data_at")} for c in res["coverage"]]
    srcs = [{"dataset": c["dataset"], "source": (DATASETS.get(c["dataset"]) or {}).get("source"), "evidence": (DATASETS.get(c["dataset"]) or {}).get("evidence"),
             "app_link": (DATASETS.get(c["dataset"]) or {}).get("link")} for c in cov if c.get("dataset")]
    fresh = max((c.get("last_data_at") or "" for c in cov), default="") or None
    limits = list(res.get("warnings") or []) + [c["reason"] for c in cov if c.get("reason") and c.get("status") != "MEASURED"] + (extra_limits or [])
    return envelope(status, data if status in (OK, PARTIAL) else ([] if isinstance(data, list) else None), start=start.isoformat(),
                    end=end.isoformat(), freshness=fresh, coverage=cov, sources=srcs, limitations=limits, project_id=project["project_id"])


def _rows(res: Dict[str, Any], keys: List[str]) -> List[Dict[str, Any]]:
    out = []
    for r in res["rows"]:
        out.append({k: r.get(k) for k in keys if k in r or k.endswith("__prev")})
    return out


# ------------------------------------------------------------------------------ tools
PROJECT_ARG = {"project_id": {"type": "string", "description": "Dristik project ID. Optional when your credential can read exactly one project."}}
DAYS_ARG = {"days": {"type": "integer", "minimum": 1, "maximum": 365, "default": 30, "description": "Days back from today (UTC), inclusive."}}


def t_ai_visibility(p, args):
    project = _project(p, args)
    _, s, e = _days(args)
    dims = ["ai_engine"] if args.get("by_engine", True) else []
    res, st = _bi(p, project, {"metrics": ["ai_visibility_pct", "share_of_voice", "recommendation_rate", "ai_citation_rate", "valid_answers"],
                               "dimensions": dims, "compare": "previous_period"}, s, e)
    data = {"totals": res["totals"], "by_engine": _rows(res, ["ai_engine", "ai_visibility_pct", "ai_visibility_pct__prev", "share_of_voice",
                                                                "recommendation_rate", "ai_citation_rate", "valid_answers"]) if dims else []}
    return _bi_env(res, st, data, project, s, e, ["Rates exclude failed or empty AI answers. Previous-period values cover the same number of days before."])


def t_citation_gaps(p, args):
    project = _project(p, args)
    _, s, e = _days(args)
    res, st = _bi(p, project, {"metrics": ["competitor_only_citations", "citation_count"], "dimensions": ["domain"],
                               "sort": {"by": "competitor_only_citations", "dir": "desc"},
                               "having": {"metric": "competitor_only_citations", "on": "value", "op": ">", "value": 0}}, s, e,
                   limit=int(min(max(int(args.get("limit") or 25), 1), 100)))
    return _bi_env(res, st, _rows(res, ["domain", "competitor_only_citations", "citation_count"]), project, s, e,
                   ["A gap is a source AI engines cite in answers that mention competitors but not you."])


def t_backlink_history(p, args):
    project = _project(p, args)
    _, s, e = _days(args, 90, 730)
    res, st = _bi(p, project, {"metrics": ["backlink_count", "referring_domains", "domain_rank"], "dimensions": ["date", "domain"]}, s, e, limit=500)
    env = _bi_env(res, st, _rows(res, ["date", "domain", "backlink_count", "referring_domains", "domain_rank"]), project, s, e,
                  ["Backlink counts are estimates from a third-party link index, observed on the dates shown."])
    from app.enterprise_integrations import bi_feeds

    try:
        ev = bi_feeds._link_events(p.org_id, project, s, e + timedelta(days=1))
        env["data"] = {"history": env["data"] or [], "new_links": sum(1 for r in ev["rows"] if r["event"] == "new"),
                       "lost_links": sum(1 for r in ev["rows"] if r["event"] == "lost"),
                       "recent_events": sorted(ev["rows"], key=lambda r: r["date"], reverse=True)[:50]}
        if ev["rows"] and env["status"] in (NOT_MEASURED, NOT_CONNECTED):
            env["status"] = PARTIAL
    except Exception:  # noqa: BLE001
        env["limitations"].append("New and lost link events could not be read.")
    return env


def t_factcheck_alerts(p, args):
    from app.brand_vault import store as bv

    project = _project(p, args)
    _, s, e = _days(args)
    statuses = [x for x in (args.get("statuses") or ["CONTRADICTED", "OUTDATED", "UNSUPPORTED"]) if isinstance(x, str)][:6]
    try:
        rows = bv.query_factchecks(p.org_id, project["project_id"], since=s.isoformat(), statuses=[x.upper() for x in statuses])
    except Exception:  # noqa: BLE001 - brand vault not initialised
        return envelope(NOT_CONNECTED, [], start=s.isoformat(), end=e.isoformat(), project_id=project["project_id"],
                        limitations=["Brand Vault FactCheck has not been set up for this project."])
    keep = ("result_id", "engine_key", "observed_at", "prompt_text", "statement", "category", "issue_type", "status", "explanation", "confidence", "claim_ids")
    data = [{k: r.get(k) for k in keep} for r in rows[:MAX_ROWS]]
    last = max((r.get("observed_at") or "" for r in rows), default="") or None
    has_claims = bool(bv.query_claims(p.org_id, project["project_id"], statuses=["approved"]))
    st = OK if data else (NOT_MEASURED if not has_claims else OK)
    lim = [] if has_claims else ["No approved brand claims exist, so AI answers cannot be checked."]
    if len(rows) > MAX_ROWS:
        lim.append(f"{len(rows)} results matched; the first {MAX_ROWS} are returned.")
    return envelope(st, data, start=s.isoformat(), end=e.isoformat(), freshness=last, project_id=project["project_id"], limitations=lim,
                    coverage=[{"dataset": "brand_factchecks", "status": "MEASURED" if has_claims else "NOT_MEASURED", "rows_scanned": len(rows)}],
                    sources=[{"dataset": "brand_factchecks", "source": "Brand Vault FactCheck of stored AI answers", "app_link": "/brand-vault/factcheck"}])


def t_audit_findings(p, args):
    project = _project(p, args)
    _, s, e = _days(args, 365, 730)
    plan: Dict[str, Any] = {"metrics": ["issue_count", "affected_pages"], "dimensions": ["issue_category", "severity"],
                            "sort": {"by": "issue_count", "dir": "desc"}}
    if args.get("severity"):
        plan["filters"] = [{"dimension": "severity", "op": "in", "values": [str(args["severity"]).lower()]}]
    res, st = _bi(p, project, plan, s, e)
    return _bi_env(res, st, _rows(res, ["issue_category", "severity", "issue_count", "affected_pages"]), project, s, e,
                   ["Findings come from the latest completed site audit in the range."])


def t_competitor_visibility(p, args):
    project = _project(p, args)
    _, s, e = _days(args)
    res, st = _bi(p, project, {"metrics": ["ai_visibility_pct", "share_of_voice", "recommendation_rate"], "dimensions": ["competitor"],
                               "compare": "previous_period", "sort": {"by": "share_of_voice", "dir": "desc"}}, s, e)
    return _bi_env(res, st, _rows(res, ["competitor", "ai_visibility_pct", "ai_visibility_pct__prev", "share_of_voice", "share_of_voice__prev",
                                        "recommendation_rate"]), project, s, e)


def t_prompt_performance(p, args):
    project = _project(p, args)
    _, s, e = _days(args)
    plan: Dict[str, Any] = {"metrics": ["ai_visibility_pct", "recommendation_rate", "ai_citation_rate", "valid_answers"], "dimensions": ["prompt"],
                            "sort": {"by": "ai_visibility_pct", "dir": "asc" if args.get("worst_first", True) else "desc"}}
    if args.get("ai_engine"):
        plan["filters"] = [{"dimension": "ai_engine", "op": "in", "values": [str(args["ai_engine"])]}]
    res, st = _bi(p, project, plan, s, e, limit=int(min(max(int(args.get("limit") or 50), 1), MAX_ROWS)))
    return _bi_env(res, st, _rows(res, ["prompt", "ai_visibility_pct", "recommendation_rate", "ai_citation_rate", "valid_answers"]), project, s, e)


def t_citation_history(p, args):
    project = _project(p, args)
    _, s, e = _days(args, 90)
    gran = args.get("granularity") if args.get("granularity") in ("day", "week", "month") else "week"
    plan: Dict[str, Any] = {"metrics": ["citation_count", "own_citation_count", "competitor_citation_count"], "dimensions": ["date"], "granularity": gran}
    if args.get("page"):
        plan["filters"] = [{"dimension": "page", "op": "contains", "values": [str(args["page"])[:200]]}]
    res, st = _bi(p, project, plan, s, e, limit=400)
    return _bi_env(res, st, _rows(res, ["date", "citation_count", "own_citation_count", "competitor_citation_count"]), project, s, e)


def t_content_opportunities(p, args):
    project = _project(p, args)
    d, s, e = _days(args)
    from app.ai_visibility import geo_metrics, runner
    from app.ai_visibility import opportunities as opps
    from app.ai_visibility import store as av
    from app.source_intel import store as sstore

    since = datetime.now(timezone.utc) - timedelta(days=d)
    pid = project["project_id"]
    try:
        cur = av.query_observations(p.org_id, pid, since=since.isoformat())
        prev = av.query_observations(p.org_id, pid, since=(since - timedelta(days=d)).isoformat(), until=since.isoformat())
        rows = av.query_citations(p.org_id, pid, since=since.isoformat())
    except Exception:  # noqa: BLE001
        return envelope(UNAVAILABLE, [], start=s.isoformat(), end=e.isoformat(), project_id=pid, limitations=["AI visibility data could not be read."])
    if not cur:
        return envelope(NOT_MEASURED, [], start=s.isoformat(), end=e.isoformat(), project_id=pid,
                        limitations=["No AI answers were collected in this period; opportunities are derived from them."])
    inputs = runner.brand_inputs(project)
    pages, analysis_id = opps.customer_pages_for(p.org_id, project)
    out = geo_metrics.opportunities(cur, prev, rows, sstore.classes(p.org_id, pid), inputs["competitors"], inputs["brand"]["name"],
                                    pages if analysis_id else None)
    data = {k: (v[:25] if isinstance(v, list) else v) for k, v in out.items()}
    last = max((o.get("observed_at") or "" for o in cur), default="") or None
    lim = [] if analysis_id else ["No completed site audit; page-level suggestions are not matched to your pages."]
    return envelope(OK, data, start=s.isoformat(), end=e.isoformat(), freshness=last, project_id=pid, limitations=lim,
                    coverage=[{"dataset": "ai_visibility", "status": "MEASURED", "rows_scanned": len(cur)}],
                    sources=[{"dataset": "ai_visibility", "source": "Stored AI answers and citations", "app_link": "/ai-visibility/geo"}])


def t_ai_crawler_analytics(p, args):
    project = _project(p, args)
    d, s, e = _days(args, 30, 395)
    from app.crawler_telemetry import analytics

    try:
        sm = analytics.summary(p.org_id, project["project_id"], analytics.Filters(days=d))
    except Exception:  # noqa: BLE001
        return envelope(UNAVAILABLE, None, start=s.isoformat(), end=e.isoformat(), project_id=project["project_id"],
                        limitations=["Crawler telemetry could not be read."])
    tot = sm.get("totals") or {}
    n = tot.get("requests", tot.get("n")) or 0
    if not n:
        return envelope(NOT_CONNECTED if not sm.get("sources") else NOT_MEASURED, None, start=s.isoformat(), end=e.isoformat(),
                        project_id=project["project_id"], limitations=["No crawler requests were received. Connect server logs or the edge "
                                                                       "integration in Crawler Telemetry."])
    data = {k: sm.get(k) for k in ("totals", "ai", "bots", "intents", "verification", "trend", "top_urls") if k in sm}
    if isinstance(data.get("trend"), list):
        data["trend"] = data["trend"][-90:]
    return envelope(OK, data, start=s.isoformat(), end=e.isoformat(), freshness=tot.get("last_seen"), project_id=project["project_id"],
                    limitations=["Bots identified only by user agent can be spoofed; see the verification breakdown."],
                    coverage=[{"dataset": "crawler_telemetry", "status": "MEASURED", "rows_scanned": n}],
                    sources=[{"dataset": "crawler_telemetry", "source": "Server or CDN request logs", "app_link": "/crawler-telemetry"}])


def t_organic_performance(p, args):
    project = _project(p, args)
    _, s, e = _days(args, 28, 90)
    gsc, st1 = _bi(p, project, {"metrics": ["organic_clicks", "organic_impressions", "organic_ctr", "organic_avg_position"], "dimensions": ["keyword"],
                                "sort": {"by": "organic_clicks", "dir": "desc"}}, s, e, limit=50)
    rk, st2 = _bi(p, project, {"metrics": ["avg_rank_position", "top10_share", "keywords_tracked", "ai_overview_rate"], "compare": "previous_period"}, s, e)
    st = OK if OK in (st1, st2) and st1 == st2 else (PARTIAL if OK in (st1, st2) or PARTIAL in (st1, st2) else st1)
    merged = {"coverage": gsc["coverage"] + rk["coverage"], "warnings": gsc["warnings"] + rk["warnings"]}
    data = {"search_console_top_queries": _rows(gsc, ["keyword", "organic_clicks", "organic_impressions", "organic_ctr", "organic_avg_position"]),
            "search_console_totals": gsc["totals"], "rank_tracking": rk["totals"]}
    return _bi_env(merged, st, data, project, s, e, ["Search Console is stored in 7, 28 and 90-day windows; the closest window is used."])


def t_conversion_attribution(p, args):
    project = _project(p, args)
    _, s, e = _days(args)
    site, st1 = _bi(p, project, {"metrics": ["sessions", "conversions", "revenue", "conversion_rate"], "dimensions": ["channel"],
                                 "sort": {"by": "conversions", "dir": "desc"}}, s, e)
    ai, _st = _bi(p, project, {"metrics": ["conversions", "revenue"], "dimensions": ["ai_engine"],
                               "filters": [{"dimension": "channel", "op": "in", "values": ["ai"]}]}, s, e)
    crm, st3 = _bi(p, project, {"metrics": ["crm_leads", "crm_won_deals", "crm_revenue"], "dimensions": ["channel"]}, s, e)
    st = OK if st1 == OK and st3 == OK else (PARTIAL if OK in (st1, st3) or PARTIAL in (st1, st3) else st1)
    merged = {"coverage": site["coverage"] + crm["coverage"], "warnings": site["warnings"] + crm["warnings"]}
    data = {"site_by_channel": _rows(site, ["channel", "sessions", "conversions", "revenue", "conversion_rate"]),
            "site_ai_by_engine": _rows(ai, ["ai_engine", "conversions", "revenue"]),
            "crm_by_first_touch_channel": _rows(crm, ["channel", "crm_leads", "crm_won_deals", "crm_revenue"]),
            "totals": {"site": site["totals"], "crm": crm["totals"]}}
    return _bi_env(merged, st, data, project, s, e, ["Site conversions use last-touch sessions; CRM revenue uses the contact's first touch. "
                                                     "They are different models and are not added together."])


def t_workflow_status(p, args):
    project = _project(p, args)
    _, s, e = _days(args, 7, 90)
    pid = project["project_id"]
    try:
        runs = store.select("SELECT r.run_id, r.status, r.trigger_type, r.created_at, r.started_at, r.finished_at, r.error, w.name workflow "
                            "FROM wf_runs r LEFT JOIN wf_workflows w ON w.workflow_id=r.workflow_id WHERE r.org_id=? AND r.project_id=? "
                            "AND r.created_at>=? ORDER BY r.created_at DESC LIMIT ?", (p.org_id, pid, s.isoformat(), MAX_ROWS))
        approvals = store.select("SELECT approval_id, workflow_id, message, requested_at, expires_at FROM wf_approvals WHERE org_id=? AND project_id=? "
                                 "AND status='pending' ORDER BY requested_at DESC LIMIT 50", (p.org_id, pid))
    except Exception:  # noqa: BLE001 - workflows not initialised
        return envelope(NOT_CONNECTED, None, start=s.isoformat(), end=e.isoformat(), project_id=pid, limitations=["Workflows are not set up."])
    counts: Dict[str, int] = {}
    for r in runs:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return envelope(OK if runs or approvals else NOT_MEASURED, {"counts": counts, "runs": runs, "pending_approvals": approvals},
                    start=s.isoformat(), end=e.isoformat(), freshness=(runs[0]["created_at"] if runs else None), project_id=pid,
                    coverage=[{"dataset": "workflows", "status": "MEASURED", "rows_scanned": len(runs)}],
                    sources=[{"dataset": "workflows", "source": "Dristik workflow runs", "app_link": "/automation/workflows"}],
                    limitations=[] if runs else ["No workflow ran in this period."])


def _spec(fn, desc, props=None, extra_title=None):
    return {"fn": fn, "description": desc, "properties": {**PROJECT_ARG, **DAYS_ARG, **(props or {})}, "title": extra_title}


TOOLS: Dict[str, Dict[str, Any]] = {
    "get_ai_visibility": _spec(t_ai_visibility, "Brand visibility in AI answers (ChatGPT, Gemini, Perplexity, Claude and others): visibility rate, "
                               "share of voice, recommendation and citation rates, overall and per engine, with the previous period.",
                               {"by_engine": {"type": "boolean", "default": True}}),
    "get_citation_gaps": _spec(t_citation_gaps, "Domains AI engines cite in answers that mention competitors but not your brand, ranked.",
                               {"limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25}}),
    "get_backlink_history": _spec(t_backlink_history, "Backlink and referring-domain history for your domain and competitors, plus new and lost links.",
                                  {"days": {"type": "integer", "minimum": 1, "maximum": 730, "default": 90}}),
    "get_factcheck_alerts": _spec(t_factcheck_alerts, "AI answer statements that contradict, misstate or are unsupported by your approved brand claims.",
                                  {"statuses": {"type": "array", "items": {"type": "string", "enum": ["CONTRADICTED", "OUTDATED", "UNSUPPORTED",
                                                                                                     "SUPPORTED"]}}}),
    "get_audit_findings": _spec(t_audit_findings, "Site audit findings grouped by category and severity, with affected pages.",
                                {"severity": {"type": "string", "enum": ["critical", "high", "medium", "low"]}}),
    "get_competitor_visibility": _spec(t_competitor_visibility, "Visibility, share of voice and recommendation rate of you and each tracked competitor."),
    "get_prompt_performance": _spec(t_prompt_performance, "Per-prompt AI visibility, recommendation and citation rates (worst first by default).",
                                    {"ai_engine": {"type": "string"}, "worst_first": {"type": "boolean", "default": True},
                                     "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50}}),
    "get_citation_history": _spec(t_citation_history, "AI citation counts over time: all, your pages and competitor pages.",
                                  {"granularity": {"type": "string", "enum": ["day", "week", "month"], "default": "week"},
                                   "page": {"type": "string", "description": "Only pages whose URL contains this text."}}),
    "get_content_opportunities": _spec(t_content_opportunities, "Content opportunities from AI answers: prompts where competitors dominate or you are "
                                       "absent, declining citations and local gaps."),
    "get_ai_crawler_analytics": _spec(t_ai_crawler_analytics, "AI and search crawler activity on your site: bots, verification, intents, trends, "
                                      "top URLs and errors.", {"days": {"type": "integer", "minimum": 1, "maximum": 395, "default": 30}}),
    "get_organic_performance": _spec(t_organic_performance, "Organic search: Search Console clicks, impressions, CTR and position by query, and tracked "
                                     "keyword rankings.", {"days": {"type": "integer", "minimum": 1, "maximum": 90, "default": 28}}),
    "get_conversion_attribution": _spec(t_conversion_attribution, "Conversions and revenue by channel and AI engine (site), and CRM leads, won deals and "
                                        "revenue by first-touch channel."),
    "get_workflow_status": _spec(t_workflow_status, "Recent Dristik workflow runs, their statuses and pending approvals.",
                                 {"days": {"type": "integer", "minimum": 1, "maximum": 90, "default": 7}}),
}
SENSITIVE_TOOLS = {"get_conversion_attribution"}


def tool_list() -> List[Dict[str, Any]]:
    return [{"name": k, "description": v["description"] + " Read-only. Returns status, data, date_range, freshness, coverage, sources, limitations.",
             "inputSchema": {"type": "object", "properties": v["properties"], "additionalProperties": False},
             "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}} for k, v in TOOLS.items()]


def call_tool(p: auth.Principal, name: str, args: Dict[str, Any], *, ip: Optional[str] = None) -> Dict[str, Any]:
    t0 = time.monotonic()
    spec = TOOLS[name]
    if not isinstance(args, dict):
        args = {}
    unknown = set(args) - set(spec["properties"]) - {"org_id", "organization_id", "tenant_id"}
    try:
        if unknown:
            raise ToolError("invalid_argument", f"Unknown argument(s): {', '.join(sorted(unknown))}.")
        env = spec["fn"](p, args)
        outcome = env["status"]
    except ToolError as exc:
        env = envelope(ERROR, None, error={"code": exc.code, "message": exc.message}, project_id=args.get("project_id"))
        outcome = f"error:{exc.code}"
    except Exception as exc:  # noqa: BLE001 - never leak internals to the client
        import logging

        logging.getLogger(__name__).exception("MCP tool %s failed", name)
        env = envelope(ERROR, None, error={"code": "internal", "message": "The tool failed; the error was logged."}, project_id=args.get("project_id"))
        outcome = f"error:{type(exc).__name__}"
    store.audit(p.org_id, "mcp", "tool.call", p.actor if p.kind in ("api_key", "access") else f"{p.kind}:{p.email or p.user_id}", subject=name,
                outcome="ok" if not outcome.startswith("error") else "failed", ip=ip, project_id=env.get("project_id"), status=outcome,
                ms=int((time.monotonic() - t0) * 1000), client=p.client_id)
    return env


def as_mcp_result(env: Dict[str, Any]) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": json.dumps(env, default=str)}], "structuredContent": env, "isError": env["status"] == ERROR}


# ------------------------------------------------------------------------------ resources
RESOURCES: Dict[str, Tuple[str, str, Optional[Callable[..., Dict[str, Any]]]]] = {
    "brand-profile": ("Brand Profile", "The approved brand profile (name, description, positioning, products).", None),
    "verified-claims": ("Verified Brand Claims", "Approved brand claims with validity and evidence counts.", None),
    "ai-visibility-report": ("AI Visibility Report", "Last 30 days of AI visibility, per engine.", t_ai_visibility),
    "citation-report": ("Citation Report", "Last 90 days of AI citations, weekly.", t_citation_history),
    "competitor-intelligence": ("Competitor Intelligence", "Last 30 days of competitor visibility.", t_competitor_visibility),
    "seo-audit-summary": ("SEO Audit Summary", "Audit findings by category and severity.", t_audit_findings),
    "backlink-report": ("Backlink Report", "90 days of backlink history and new and lost links.", t_backlink_history),
    "crawler-analytics": ("Crawler Analytics", "Last 30 days of AI crawler activity.", t_ai_crawler_analytics),
    "conversion-summary": ("Conversion Summary", "Last 30 days of conversions and revenue by channel, site and CRM.", t_conversion_attribution),
}


def resource_list(p: auth.Principal) -> List[Dict[str, Any]]:
    from app.workspace.store import get_registry

    out = [{"uri": "dristik://projects", "name": "Projects", "description": "Projects this credential can read.", "mimeType": "application/json"}]
    for pr in get_registry().list_projects(p.org_id):
        if not p.allows_project(pr["project_id"]):
            continue
        for key, (label, desc, _) in RESOURCES.items():
            out.append({"uri": f"dristik://projects/{pr['project_id']}/{key}", "name": f"{label}: {pr.get('name') or pr.get('primary_domain')}",
                        "description": desc, "mimeType": "application/json"})
    return out


def resource_templates() -> List[Dict[str, Any]]:
    return [{"uriTemplate": f"dristik://projects/{{project_id}}/{k}", "name": v[0], "description": v[1], "mimeType": "application/json"}
            for k, v in RESOURCES.items()]


def read_resource(p: auth.Principal, uri: str, *, ip: Optional[str] = None) -> Dict[str, Any]:
    from app.workspace.store import get_registry

    if uri == "dristik://projects":
        data = [{"project_id": x["project_id"], "name": x.get("name"), "domain": x.get("primary_domain")}
                for x in get_registry().list_projects(p.org_id) if p.allows_project(x["project_id"])]
        env = envelope(OK, data)
    else:
        parts = uri.removeprefix("dristik://projects/").split("/") if uri.startswith("dristik://projects/") else []
        if len(parts) != 2 or parts[1] not in RESOURCES:
            raise ToolError("not_found", "Unknown resource.")
        pid, key = parts
        try:
            if RESOURCES[key][2] is not None:
                env = RESOURCES[key][2](p, {"project_id": pid})
            else:
                env = _brand_resource(p, _project(p, {"project_id": pid}), key)
        except ToolError as exc:
            env = envelope(ERROR, None, error={"code": exc.code, "message": exc.message}, project_id=pid)
    store.audit(p.org_id, "mcp", "resource.read", p.actor if p.kind in ("api_key", "access") else f"{p.kind}:{p.email or p.user_id}", subject=uri,
                outcome="ok" if env["status"] != ERROR else "failed", ip=ip, status=env["status"])
    return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(env, default=str)}]}


def _brand_resource(p: auth.Principal, project: Dict[str, Any], key: str) -> Dict[str, Any]:
    from app.brand_vault import store as bv

    pid = project["project_id"]
    src = [{"dataset": "brand_vault", "source": "Brand Vault (approved by your team)", "app_link": "/brand-vault"}]
    try:
        if key == "brand-profile":
            prof = bv.approved_profile(p.org_id, pid)
            if not prof:
                return envelope(NOT_MEASURED, None, project_id=pid, sources=src, limitations=["No brand profile has been approved."])
            return envelope(OK, prof, project_id=pid, freshness=prof.get("approved_at"), sources=src)
        claims = bv.query_claims(p.org_id, pid, statuses=["approved"])
        data = [{"claim_id": c["claim_id"], "category": c["category"], "subject": c["subject"], "statement": c["statement"], "value": c.get("value"),
                 "validity": bv.validity(c), "valid_until": c.get("valid_until"), "last_verified_at": c.get("last_verified_at"),
                 "evidence_count": len(c.get("evidence") or [])} for c in claims]
        return envelope(OK if data else NOT_MEASURED, data, project_id=pid, sources=src,
                        freshness=max((c.get("approved_at") or "" for c in claims), default="") or None,
                        limitations=[] if data else ["No brand claims have been approved."])
    except Exception:  # noqa: BLE001
        return envelope(NOT_CONNECTED, None, project_id=pid, sources=src, limitations=["Brand Vault is not set up for this project."])
