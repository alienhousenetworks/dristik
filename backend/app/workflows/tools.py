"""The operations workflows may perform on Dristik data.

Every tool is a fixed Python function with typed arguments, scoped to the run's organisation and project,
and guarded by a named permission that the person who published the workflow must hold. Tools only read
Dristik data, except those marked ``external_cost`` (they call a paid data provider and are counted as API
consumption). There is no tool for arbitrary HTTP, SQL, code or file access; agents can only pick from
this list, and only from the tools their node allows.
"""
from __future__ import annotations
from app.db.compat import connect as db_connect

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

READ = "audit:read"
RUN = "audit:create"


class ToolError(Exception):
    """The tool ran and failed, or its data is not available. The message is shown to the customer."""


def _cap(x: Any, items: int = 25) -> Any:
    """Keep tool results small enough to show and to give to a model."""
    if isinstance(x, list):
        return [_cap(v, items) for v in x[:items]] + ([{"_truncated": len(x) - items}] if len(x) > items else [])
    if isinstance(x, dict):
        return {k: _cap(v, items) for k, v in list(x.items())[:60]}
    if isinstance(x, str) and len(x) > 2000:
        return x[:2000] + "…"
    return x


def _since(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


# ------------------------------------------------------------------------------ implementations
def ai_visibility_summary(org: str, project: Dict[str, Any], period: str = "week") -> Dict[str, Any]:
    from app.ai_visibility import metrics

    if period not in ("week", "month"):
        raise ToolError("period must be week or month.")
    return metrics.compare(org, project, period)


def citation_changes(org: str, project: Dict[str, Any], days: int = 14) -> Dict[str, Any]:
    from app.ai_visibility import metrics

    lost, gained = [], []
    for t in metrics.latest_transitions(org, project["project_id"], lookback_days=max(1, min(int(days), 90))):
        cur, prev = t["current"], t["previous"]
        row = {"prompt": cur.get("prompt_text"), "engine": cur.get("engine_key"), "location": cur.get("location_key"),
               "observed_at": cur.get("observed_at"), "previous_observed_at": prev.get("observed_at")}
        if prev.get("brand_cited") and not cur.get("brand_cited"):
            lost.append(row)
        elif cur.get("brand_cited") and not prev.get("brand_cited"):
            gained.append(row)
    return {"lost": lost, "gained": gained, "lost_count": len(lost), "gained_count": len(gained)}


def readiness_overview(org: str, project: Dict[str, Any]) -> Dict[str, Any]:
    from app.readiness import service

    o = service.overview(org, project)
    return {k: o[k] for k in ("pages_graded", "average", "bands", "dimensions", "lowest", "queue", "actual_citations")}


def improvement_queue(org: str, project: Dict[str, Any], priority: str = "") -> Dict[str, Any]:
    from app.readiness import store

    items = store.recs(org, project["project_id"], status="open", priority=priority or None, limit=50)
    return {"items": [{k: r.get(k) for k in ("priority", "finding", "url", "prompt_text", "suggested_correction", "expected_outcome")} for r in items]}


def rankings(org: str, project: Dict[str, Any], days: int = 28) -> Dict[str, Any]:
    from app.research import rank_tracking

    return rank_tracking.report(org, project, days=max(7, min(int(days), 180)))


def search_performance(org: str, project: Dict[str, Any], days: int = 28) -> Dict[str, Any]:
    from app.workspace import search_performance as sp

    return sp.build(org, project, period_days=max(7, min(int(days), 90)))


def content_decay(org: str, project: Dict[str, Any], days: int = 28) -> Dict[str, Any]:
    from app.workspace.content_decay import detect_content_decay

    return detect_content_decay(project, period_days=max(7, min(int(days), 90)))


def competitors(org: str, project: Dict[str, Any]) -> Dict[str, Any]:
    from app.workspace import competitive

    out: Dict[str, Any] = {"tracked": [{"name": c.get("name"), "hostname": c.get("hostname"), "added": c.get("created_at")}
                                       for c in project.get("competitors") or []]}
    try:
        out["ai_choice_share"] = competitive.choice_share(org, project)
    except Exception as exc:  # noqa: BLE001 - one part missing does not hide the rest
        out["ai_choice_share"] = {"status": "unavailable", "reason": str(exc)[:200]}
    return out


def citation_opportunities(org: str, project: Dict[str, Any]) -> Dict[str, Any]:
    from app.workspace import pr_prospects

    return pr_prospects.discover(org, project)


def brand_profile(org: str, project: Dict[str, Any]) -> Dict[str, Any]:
    from app.brand_vault.profile import approved_data

    data = approved_data(org, project["project_id"])
    if not data:
        raise ToolError("The Brand Knowledge Vault has no approved profile yet.")
    return data


def brand_facts(org: str, project: Dict[str, Any]) -> Dict[str, Any]:
    from app.workspace.brand_facts import list_facts

    return {"facts": [{k: f.get(k) for k in ("category", "subject", "claim", "expected_value", "source_url")}
                      for f in list_facts(org, project["project_id"])]}


def recent_ai_answers(org: str, project: Dict[str, Any], days: int = 7) -> Dict[str, Any]:
    return {"answers": _answers(org, project["project_id"], days)}


def _answers(org: str, pid: str, days: int, limit: int = 200) -> List[Dict[str, Any]]:
    import sqlite3

    from app.workspace.store import get_registry

    out: List[Dict[str, Any]] = []
    conn = db_connect(get_registry().db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        for sql in ("SELECT observation_id AS answer_id, prompt_text, engine_key AS engine_name, raw_content, observed_at FROM ai_visibility_observations "
                    "WHERE org_id=? AND project_id=? AND status='SUCCESS' AND observed_at>=? ORDER BY observed_at DESC LIMIT ?",
                    "SELECT run_id AS answer_id, prompt_text, engine_name, raw_content, observed_at FROM project_prompt_runs "
                    "WHERE org_id=? AND project_id=? AND is_live=1 AND observed_at>=? ORDER BY observed_at DESC LIMIT ?"):
            try:
                out += [dict(r) for r in conn.execute(sql, (org, pid, _since(days), limit)).fetchall()]
            except sqlite3.OperationalError:
                continue
    finally:
        conn.close()
    return out[:limit]


def crawl_errors(org: str, project: Dict[str, Any]) -> Dict[str, Any]:
    from app.crawler_telemetry import store

    with store.connect() as c:
        rows = c.execute("SELECT rule, subject, severity, title, last_seen, occurrences FROM ct_alerts WHERE org_id=? AND project_id=? "
                         "AND status='open' ORDER BY last_seen DESC LIMIT 50", (org, project["project_id"])).fetchall()
    return {"open_alerts": [dict(r) for r in rows]}


def product_data_errors(org: str, project: Dict[str, Any]) -> Dict[str, Any]:
    return {"errors": _product_errors(org, project["project_id"])}


def _product_errors(org: str, pid: str) -> List[Dict[str, Any]]:
    from app.shopping import store

    with store.connect() as c:
        rows = c.execute("SELECT product_key, url, checked_at, http_status, schema_found, error FROM shp_page_checks WHERE org_id=? "
                         "AND project_id=? AND (error IS NOT NULL OR http_status >= 400 OR schema_found = 0) ORDER BY checked_at DESC LIMIT 100",
                         (org, pid)).fetchall()
    return [dict(r) for r in rows]


def keyword_overview(org: str, project: Dict[str, Any], keyword: str, country: str = "") -> Dict[str, Any]:
    from app.research import keywords

    kw = (keyword or "").strip()
    if not kw or len(kw) > 120:
        raise ToolError("keyword is required (at most 120 characters).")
    market = next((m for m in project.get("markets") or [] if not country or (m.get("country") or "").upper() == country.upper()), None) \
        or {"country": (country or "US").upper(), "language": "en"}
    return keywords.overview(org, kw, market)


def monitoring_alerts(org: str, project: Dict[str, Any], days: int = 14) -> Dict[str, Any]:
    from app.workspace.monitoring import get_monitor_store

    st = get_monitor_store()
    with st._conn() as c:  # noqa: SLF001 - read-only listing
        rows = c.execute("SELECT rule, severity, title, detail, created_at FROM project_alerts WHERE org_id=? AND project_id=? AND created_at>=? "
                         "ORDER BY created_at DESC LIMIT 50", (org, project["project_id"], _since(days))).fetchall()
    return {"alerts": [dict(r) for r in rows]}


# ------------------------------------------------------------------------------ registry
def _arg(name: str, kind: str, label: str, default: Any = None, **kw: Any) -> Dict[str, Any]:
    return {"name": name, "type": kind, "label": label, "default": default, **kw}


TOOLS: Dict[str, Dict[str, Any]] = {
    "ai_visibility_summary": {"label": "AI visibility summary", "fn": ai_visibility_summary, "permission": READ,
                              "description": "Mention, citation and recommendation rates by engine for this period vs the previous one.",
                              "args": [_arg("period", "select", "Period", "week", options=["week", "month"])]},
    "citation_changes": {"label": "Citation changes", "fn": citation_changes, "permission": READ,
                         "description": "Tracked prompts whose latest answer lost or gained a citation of your site.",
                         "args": [_arg("days", "number", "Look back (days)", 14, min=1, max=90)]},
    "readiness_overview": {"label": "AI readiness overview", "fn": readiness_overview, "permission": READ,
                           "description": "Average page readiness, weakest dimensions and lowest-scoring pages.", "args": []},
    "improvement_queue": {"label": "Open improvement queue", "fn": improvement_queue, "permission": READ,
                          "description": "Open readiness and citation recommendations.",
                          "args": [_arg("priority", "select", "Priority", "", options=["", "P1", "P2", "P3"])]},
    "rankings": {"label": "Keyword rankings", "fn": rankings, "permission": READ,
                 "description": "Tracked keyword positions and movements.", "args": [_arg("days", "number", "Period (days)", 28, min=7, max=180)]},
    "search_performance": {"label": "Search Console performance", "fn": search_performance, "permission": READ,
                           "description": "Clicks, impressions and positions by page and query.",
                           "args": [_arg("days", "number", "Period (days)", 28, min=7, max=90)]},
    "content_decay": {"label": "Content decay", "fn": content_decay, "permission": READ,
                      "description": "Pages losing organic clicks against the previous period.",
                      "args": [_arg("days", "number", "Period (days)", 28, min=7, max=90)]},
    "competitors": {"label": "Competitors", "fn": competitors, "permission": READ,
                    "description": "Tracked competitors and their share of AI recommendations.", "args": []},
    "citation_opportunities": {"label": "Citation opportunities", "fn": citation_opportunities, "permission": READ,
                               "description": "Publishers that AI engines cite for your topics and that could cite you.", "args": []},
    "brand_profile": {"label": "Brand Knowledge Vault", "fn": brand_profile, "permission": READ, "vault": True,
                      "description": "The approved brand profile: positioning, products, voice, claims.", "args": []},
    "brand_facts": {"label": "Canonical brand facts", "fn": brand_facts, "permission": READ, "vault": True,
                    "description": "Facts AI answers must match (pricing, specs, compliance).", "args": []},
    "recent_ai_answers": {"label": "Recent AI answers", "fn": recent_ai_answers, "permission": READ,
                          "description": "Answers AI engines gave to your tracked prompts.", "args": [_arg("days", "number", "Look back (days)", 7, min=1, max=90)]},
    "crawl_errors": {"label": "Crawler errors", "fn": crawl_errors, "permission": READ,
                     "description": "Open crawler alerts: 403s, 404s and server errors served to crawlers.", "args": []},
    "product_data_errors": {"label": "Product data errors", "fn": product_data_errors, "permission": READ,
                            "description": "Product pages that fail or lack schema.", "args": []},
    "monitoring_alerts": {"label": "Monitoring alerts", "fn": monitoring_alerts, "permission": READ,
                          "description": "Recent project alerts (health, AI visibility, traffic).", "args": [_arg("days", "number", "Look back (days)", 14, min=1, max=90)]},
    "keyword_overview": {"label": "Keyword demand (paid data)", "fn": keyword_overview, "permission": RUN, "external_cost": True,
                         "description": "Search volume, difficulty and intent for one keyword in one market. Uses the paid keyword data provider.",
                         "args": [_arg("keyword", "text", "Keyword", "", required=True), _arg("country", "text", "Country code", "")]},
}


def public() -> List[Dict[str, Any]]:
    return [{"key": k, **{x: v for x, v in t.items() if x != "fn"}} for k, t in TOOLS.items()]


def clean_args(key: str, args: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Only the declared arguments, typed and within bounds."""
    if key not in TOOLS:
        raise ToolError(f"Unknown tool “{key}”.")
    out: Dict[str, Any] = {}
    args = args or {}
    for a in TOOLS[key]["args"]:
        v = args.get(a["name"], a.get("default"))
        if a.get("required") and (v is None or v == ""):
            raise ToolError(f"{TOOLS[key]['label']}: “{a['label']}” is required.")
        if a["type"] == "number" and v is not None:
            try:
                v = int(v)
            except (TypeError, ValueError):
                raise ToolError(f"{a['label']} must be a number.")
            v = max(a.get("min", v), min(a.get("max", v), v))
        elif a["type"] == "select" and v not in a.get("options", [v]):
            raise ToolError(f"{a['label']} must be one of {', '.join(map(str, a['options']))}.")
        elif a["type"] == "text":
            v = str(v or "")[:200]
        out[a["name"]] = v
    return out


def run(key: str, org: str, project: Dict[str, Any], args: Optional[Dict[str, Any]], granted: List[str]) -> Dict[str, Any]:
    """Run one tool. ``granted`` is the permission list frozen when the workflow version was published."""
    if key not in TOOLS:
        raise ToolError(f"Unknown tool “{key}”.")
    t = TOOLS[key]
    if t["permission"] not in granted and "all" not in granted:
        raise ToolError(f"This workflow is not permitted to use “{t['label']}” (needs {t['permission']}).")
    clean = clean_args(key, args)
    try:
        data = t["fn"](org, project, **clean)
    except ToolError:
        raise
    except Exception as exc:  # noqa: BLE001 - data that is not there is a result the customer must see
        raise ToolError(f"{t['label']} is not available: {exc.__class__.__name__}: {str(exc)[:200]}")
    data = json.loads(json.dumps(data, default=str))
    return {"tool": key, "args": clean, "data": _cap(data), "external_cost": bool(t.get("external_cost"))}
