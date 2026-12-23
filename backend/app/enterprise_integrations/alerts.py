"""Alerts, subscriptions and deliveries (Slack), and findings-to-tasks (monday.com).

Alert evaluators read measured data only and fire once per dedupe key. Each fired alert is delivered to every
enabled Slack subscription for that project and event; a delivery is a durable row retried with back-off until it is
delivered or fails permanently, so delivery state is observable and nothing is reported as sent unless Slack
confirmed it.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.enterprise_integrations import framework, store
from app.enterprise_integrations.framework import Ctx, Invalid, ProviderError, Status

logger = logging.getLogger(__name__)

EVENTS = {
    "ai_visibility_dropped": "AI visibility dropped",
    "citation_lost": "Citation disappeared",
    "factcheck_contradiction": "FactCheck contradiction detected",
    "ranking_declined": "Organic ranking declined",
    "backlink_lost": "Backlink lost",
    "workflow_failed": "Workflow execution failed",
    "approval_requested": "Approval requested",
}
DEFAULT_THRESHOLDS = {"visibility_drop_pts": 10.0, "min_answers": 5, "rank_drop": 3}
MAX_DELIVERY_ATTEMPTS = 5


# ------------------------------------------------------------------------------ subscriptions
def subscribe(user: Any, *, project_id: str, connection_id: str, channel_id: str, events: List[str], thresholds: Dict[str, Any],
              report_schedule: Optional[str] = None, report_id: Optional[str] = None) -> Dict[str, Any]:
    org = user.org_id
    c = framework.get(org, connection_id)
    if c["provider"] != "slack":
        raise Invalid("Subscriptions deliver to a Slack connection.")
    if c["status"] not in (Status.OPERATIONAL.value, Status.DEGRADED.value):
        raise Invalid("The Slack connection is not verified; reconnect it first.")
    framework._check_project(org, project_id)
    bad = [e for e in events if e not in EVENTS]
    if bad or not (events or report_schedule):
        raise Invalid(f"Choose events from: {', '.join(EVENTS)} (or a scheduled report).")
    channels = {ch["id"]: ch for ch in (c.get("discovery") or {}).get("channels") or []}
    if channels and channel_id not in channels:
        raise Invalid("That channel is not visible to the Dristik app in this workspace.")
    if report_schedule not in (None, "", "daily", "weekly"):
        raise Invalid("Reports can be scheduled daily or weekly.")
    if report_schedule:
        from app.bi import reports as bi_reports

        if not report_id:
            raise Invalid("Choose the saved BI report to send.")
        bi_reports.get_report(org, project_id, report_id)  # raises KeyError when not this org/project's report
    th = {**DEFAULT_THRESHOLDS, **{k: float(v) for k, v in (thresholds or {}).items() if k in DEFAULT_THRESHOLDS}}
    sid = store.new_id("igs")
    store.insert("ig_slack_subscriptions", {"subscription_id": sid, "org_id": org, "project_id": project_id, "connection_id": connection_id,
                                            "channel_id": channel_id, "channel_name": (channels.get(channel_id) or {}).get("name"),
                                            "events_json": store.j(sorted(set(events))), "thresholds_json": store.j(th),
                                            "report_schedule": report_schedule or None, "report_id": report_id if report_schedule else None,
                                            "created_by": user.email, "created_at": store.now()})
    store.audit(org, "notification", "subscription.created", user.email, subject=sid, channel=channel_id, events=events, report=report_schedule)
    return store.one("SELECT * FROM ig_slack_subscriptions WHERE subscription_id=?", (sid,)) or {}


def subscriptions(org: str, project_id: Optional[str] = None) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM ig_slack_subscriptions WHERE org_id=?", [org]
    if project_id:
        q += " AND project_id=?"
        a.append(project_id)
    return store.select(q + " ORDER BY created_at DESC", a)


def set_subscription(org: str, sid: str, actor: str, *, enabled: Optional[bool] = None, delete: bool = False) -> None:
    s = store.one("SELECT * FROM ig_slack_subscriptions WHERE subscription_id=? AND org_id=?", (sid, org))
    if not s:
        raise KeyError(sid)
    if delete:
        store.delete("ig_slack_subscriptions", "subscription_id=? AND org_id=?", (sid, org))
    elif enabled is not None:
        store.update("ig_slack_subscriptions", "subscription_id", sid, {"enabled": int(enabled)})
    store.audit(org, "notification", "subscription.deleted" if delete else "subscription.updated", actor, subject=sid, enabled=enabled)


# ------------------------------------------------------------------------------ firing
def fire(org: str, project_id: str, event: str, dedupe_key: str, title: str, detail: Dict[str, Any]) -> Optional[str]:
    """Record an alert once per dedupe key and queue a delivery for every matching subscription."""
    aid = store.new_id("iga")
    if not store.insert("ig_alerts", {"alert_id": aid, "org_id": org, "project_id": project_id, "event": event, "dedupe_key": dedupe_key[:300],
                                      "title": title[:300], "detail_json": store.j(detail), "created_at": store.now()}, ignore=True):
        return None
    for s in subscriptions(org, project_id):
        if s["enabled"] and event in (s.get("events") or []) and _passes(event, detail, s.get("thresholds") or {}):
            _queue(org, s, "alert", aid, {"event": event, "title": title, "detail": detail})
    return aid


def _passes(event: str, detail: Dict[str, Any], th: Dict[str, Any]) -> bool:
    if event == "ai_visibility_dropped":
        return (detail.get("drop_pts") or 0) >= float(th.get("visibility_drop_pts", 10)) and (detail.get("answers") or 0) >= float(th.get("min_answers", 5))
    if event == "ranking_declined":
        return (detail.get("drop") or 0) >= float(th.get("rank_drop", 3)) or bool(detail.get("left_top10"))
    return True


def _queue(org: str, s: Dict[str, Any], kind: str, ref: str, payload: Dict[str, Any]) -> None:
    store.insert("ig_deliveries", {"delivery_id": store.new_id("igd"), "org_id": org, "connection_id": s["connection_id"], "target": s["channel_id"],
                                   "kind": kind, "ref_id": ref, "status": "pending", "payload_json": store.j(payload), "created_at": store.now(),
                                   "next_attempt_at": store.now()})


def _app_url(path: str) -> str:
    import os

    base = (os.getenv("DRISTIK_APP_URL") or os.getenv("FRONTEND_URL") or "").rstrip("/")
    return f"{base}{path}" if base.startswith("https://") else ""


def render(payload: Dict[str, Any]) -> Dict[str, Any]:
    title = payload.get("title") or "Dristik notification"
    d = payload.get("detail") or {}
    lines = [f"*{title}*"]
    for k in ("summary", "before", "after", "url", "prompt", "engine", "keyword", "domain", "workflow", "error", "message"):
        if d.get(k) not in (None, ""):
            lines.append(f"• {k.replace('_', ' ').capitalize()}: {str(d[k])[:300]}")
    for line in (payload.get("lines") or [])[:12]:
        lines.append(f"• {str(line).replace('**', '*')[:300]}")
    link = _app_url(d.get("link") or "")
    if link:
        lines.append(f"<{link}|Open in Dristik>")
    text = "\n".join(lines)
    return {"text": text, "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": text[:2900]}}]}


async def deliver_pending(org: Optional[str] = None, limit: int = 50) -> Dict[str, int]:
    q, a = "SELECT * FROM ig_deliveries WHERE status IN ('pending','retrying') AND next_attempt_at<=?", [store.now()]
    if org:
        q += " AND org_id=?"
        a.append(org)
    sent = failed = 0
    for d in store.select(q + " ORDER BY created_at LIMIT ?", (*a, limit)):
        attempts = int(d["attempts"]) + 1
        # Claim it first (the worker and "deliver now" can run together). An interrupted send is retried after ten minutes.
        if not store.update("ig_deliveries", "delivery_id", d["delivery_id"], {"attempts": attempts, "next_attempt_at": store.later(minutes=10)},
                            "status=? AND attempts=?", (d["status"], d["attempts"])):
            continue
        c = store.one("SELECT * FROM ig_connections WHERE connection_id=? AND org_id=?", (d["connection_id"], d["org_id"]))
        if not c or c["status"] == Status.DISCONNECTED.value or not c.get("credentials_enc"):
            store.update("ig_deliveries", "delivery_id", d["delivery_id"], {"status": "failed", "attempts": attempts, "error": "Slack is disconnected."})
            failed += 1
            continue
        p = framework.provider(c["provider"])
        try:
            msg = render(d.get("payload") or {})
            res = await p.post(Ctx(p, c), d["target"], msg["text"], msg["blocks"])  # type: ignore[attr-defined]
            store.update("ig_deliveries", "delivery_id", d["delivery_id"], {"status": "delivered", "attempts": attempts, "delivered_at": store.now(),
                                                                            "external_id": res.get("ts"), "error": None})
            sent += 1
        except ProviderError as exc:
            permanent = exc.kind in ("auth", "permission", "invalid") or attempts >= MAX_DELIVERY_ATTEMPTS
            nxt = store.later(seconds=max(60, int(exc.retry_after or 0))) if exc.kind == "rate_limit" else store.later(minutes=2 ** attempts)
            store.update("ig_deliveries", "delivery_id", d["delivery_id"], {"status": "failed" if permanent else "retrying", "attempts": attempts,
                                                                            "error": str(exc)[:500], "next_attempt_at": None if permanent else nxt})
            if exc.kind == "auth":
                store.update("ig_connections", "connection_id", c["connection_id"], {"status": Status.FAILED.value,
                                                                                    "status_reason": f"Slack rejected the token: {exc}", "updated_at": store.now()})
            failed += 1
        except Exception as exc:  # noqa: BLE001 - one malformed delivery must not block the ones after it
            logger.warning("delivery %s failed", d["delivery_id"], exc_info=True)
            store.update("ig_deliveries", "delivery_id", d["delivery_id"],
                         {"status": "failed" if attempts >= MAX_DELIVERY_ATTEMPTS else "retrying", "error": f"Unexpected error: {type(exc).__name__}"})
            failed += 1
    return {"sent": sent, "failed": failed}


def deliveries(org: str, limit: int = 200) -> List[Dict[str, Any]]:
    return store.select("SELECT d.*, (SELECT MAX(s.channel_name) FROM ig_slack_subscriptions s WHERE s.channel_id=d.target "
                        "AND s.connection_id=d.connection_id) channel_name FROM ig_deliveries d WHERE d.org_id=? ORDER BY d.created_at DESC LIMIT ?",
                        (org, limit))


# ------------------------------------------------------------------------------ evaluators (measured data only)
def _week(d: date) -> str:
    return f"{d.isocalendar()[0]}-W{d.isocalendar()[1]:02d}"


def evaluate(org: str, project: Dict[str, Any], *, today: Optional[date] = None) -> List[str]:
    from app.bi import engine

    pid = project["project_id"]
    today = today or datetime.now(timezone.utc).date()
    fired: List[str] = []
    owner = _system_user(org)
    ctx = engine.Ctx(org, project)
    last7 = {"preset": "custom", "start": (today - timedelta(days=6)).isoformat(), "end": today.isoformat()}
    # AI visibility dropped (last 7 days vs the 7 before)
    try:
        r = engine.execute(org, project, {"metrics": ["ai_visibility_pct", "valid_answers"], "date_range": last7, "compare": "previous_period"},
                           user=owner, ctx=ctx, with_references=False)
        cur, prev = r["totals"].get("ai_visibility_pct"), r["totals"].get("ai_visibility_pct__prev")
        if cur is not None and prev is not None and prev - cur > 0:
            a = fire(org, pid, "ai_visibility_dropped", _week(today), f"AI visibility dropped {prev - cur:.1f} pts",
                     {"summary": f"{prev}% → {cur}% (last 7 days vs the 7 before)", "before": prev, "after": cur, "drop_pts": round(prev - cur, 1),
                      "answers": r["totals"].get("valid_answers") or 0, "link": "/ai-visibility"})
            if a:
                fired.append(a)
    except Exception:  # noqa: BLE001
        logger.debug("visibility evaluator failed", exc_info=True)
    # Citations of our pages that disappeared
    try:
        r = engine.execute(org, project, {"metrics": ["own_citation_count"], "dimensions": ["page"], "date_range": last7, "compare": "previous_period",
                                          "having": {"metric": "own_citation_count", "on": "change", "op": "<", "value": 0}, "limit": 50},
                           user=owner, ctx=ctx, with_references=False)
        for row in r["rows"]:
            if (row.get("own_citation_count__prev") or 0) > 0 and (row.get("own_citation_count") or 0) == 0:
                a = fire(org, pid, "citation_lost", f"{row['page']}|{_week(today)}", f"AI engines stopped citing {row['page']}",
                         {"summary": f"{row['own_citation_count__prev']} citation(s) in the previous 7 days, none in the last 7.", "url": row["page"],
                          "link": "/ai-visibility/citations"})
                if a:
                    fired.append(a)
    except Exception:  # noqa: BLE001
        logger.debug("citation evaluator failed", exc_info=True)
    # FactCheck contradictions
    since = (today - timedelta(days=2)).isoformat()
    try:
        for f in store.select("SELECT result_id, engine_key, prompt_text, statement, explanation, observed_at FROM brand_factchecks "
                              "WHERE org_id=? AND project_id=? AND status='CONTRADICTED' AND created_at>=? LIMIT 50", (org, pid, since)):
            a = fire(org, pid, "factcheck_contradiction", f["result_id"], "An AI answer contradicts an approved brand fact",
                     {"summary": f.get("explanation"), "message": f.get("statement"), "engine": f.get("engine_key"), "prompt": f.get("prompt_text"),
                      "link": "/brand-vault/factcheck"})
            if a:
                fired.append(a)
    except Exception:  # noqa: BLE001 - table may not exist yet
        logger.debug("factcheck evaluator failed", exc_info=True)
    # Ranking declines: each keyword's latest check vs its previous check
    try:
        rows = store.select("SELECT keyword, country, device, checked_at, position FROM project_rank_checks WHERE org_id=? AND project_id=? "
                            "AND checked_at>=? ORDER BY keyword, country, device, checked_at", (org, pid, (today - timedelta(days=30)).isoformat()))
        series: Dict[tuple, List[Dict[str, Any]]] = {}
        for x in rows:
            series.setdefault((x["keyword"], x["country"], x["device"]), []).append(x)
        for (kw, country, device), xs in series.items():
            if len(xs) < 2 or xs[-1]["checked_at"][:10] < since:
                continue
            a_, b_ = xs[-2]["position"], xs[-1]["position"]
            before, after = (a_ or 101), (b_ or 101)
            if after > before:
                a = fire(org, pid, "ranking_declined", f"{kw}|{country}|{device}|{xs[-1]['checked_at']}", f"“{kw}” fell from {a_ or 'unranked'} to "
                         f"{b_ or 'unranked'}", {"keyword": kw, "before": a_, "after": b_, "drop": after - before, "left_top10": before <= 10 < after,
                                                 "summary": f"{country.upper()} {device}", "link": "/seo/rank-tracking"})
                if a:
                    fired.append(a)
    except Exception:  # noqa: BLE001
        logger.debug("ranking evaluator failed", exc_info=True)
    # Lost backlinks / referring domains (research warehouse, own domain)
    try:
        from app.research import warehouse

        dom = warehouse.host(project.get("primary_domain"))
        scopes = warehouse.readable_scopes(org)
        if dom and scopes:
            with warehouse.connect() as w:
                lost = w.all(f"SELECT referring_domain, lost_date, backlinks FROM refdomain_edges WHERE target_domain=? AND lost_date IS NOT NULL "
                             f"AND lost_date>=? AND scope IN ({','.join('?' * len(scopes))}) LIMIT 50", [dom, since, *scopes])
            for x in lost:
                a = fire(org, pid, "backlink_lost", f"{x['referring_domain']}|{x['lost_date']}", f"Lost links from {x['referring_domain']}",
                         {"domain": x["referring_domain"], "summary": f"{x.get('backlinks') or 'Some'} link(s) lost on {x['lost_date']}",
                          "link": "/authority/backlinks"})
                if a:
                    fired.append(a)
    except Exception:  # noqa: BLE001
        logger.debug("backlink evaluator failed", exc_info=True)
    # Failed workflow runs and pending approvals
    try:
        for x in store.select("SELECT r.run_id, r.error, r.finished_at, w.name FROM wf_runs r LEFT JOIN wf_workflows w ON w.workflow_id=r.workflow_id "
                              "WHERE r.org_id=? AND r.project_id=? AND r.status='failed' AND COALESCE(r.finished_at, r.created_at)>=? "
                              "AND COALESCE(r.is_test,0)=0 LIMIT 50", (org, pid, since)):
            a = fire(org, pid, "workflow_failed", x["run_id"], f"Workflow “{x.get('name') or 'workflow'}” failed",
                     {"workflow": x.get("name"), "error": x.get("error"), "link": "/automation/workflows"})
            if a:
                fired.append(a)
        for x in store.select("SELECT approval_id, message, requested_at, expires_at, workflow_id FROM wf_approvals WHERE org_id=? AND project_id=? "
                              "AND status='pending' AND requested_at>=? LIMIT 50", (org, pid, since)):
            a = fire(org, pid, "approval_requested", x["approval_id"], "A workflow is waiting for approval",
                     {"message": x.get("message"), "summary": f"Expires {str(x.get('expires_at'))[:16].replace('T', ' ')} UTC",
                      "link": "/automation/approvals"})
            if a:
                fired.append(a)
    except Exception:  # noqa: BLE001
        logger.debug("workflow evaluator failed", exc_info=True)
    return fired


def _system_user(org: str) -> Any:
    """Evaluators run as the organisation (owner-level reads of its own data); output goes only to channels its admins chose."""
    from types import SimpleNamespace

    return SimpleNamespace(user_id="system", email="system", role="owner", org_id=org)


# ------------------------------------------------------------------------------ scheduled reports
def due_reports(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    now = now or datetime.now(timezone.utc)
    out = []
    for s in store.select("SELECT * FROM ig_slack_subscriptions WHERE enabled=1 AND report_schedule IS NOT NULL"):
        last = store.parse(s.get("last_report_at"))
        gap = timedelta(days=1 if s["report_schedule"] == "daily" else 7)
        if last is None or now - last >= gap - timedelta(minutes=5):
            out.append(s)
    return out


def send_report(s: Dict[str, Any]) -> bool:
    from app.bi import reports as bi_reports
    from app.workspace.store import ProjectNotFound, get_registry

    try:
        project = get_registry().get_project(s["org_id"], s["project_id"])
        run = bi_reports.run_report(s["org_id"], project, _system_user(s["org_id"]), s["report_id"])
    except (KeyError, ProjectNotFound):
        store.update("ig_slack_subscriptions", "subscription_id", s["subscription_id"], {"enabled": 0})
        return False
    _queue(s["org_id"], s, "report", s["report_id"], {"title": f"{s['report_schedule'].capitalize()} report: {run['title']}",
                                                     "lines": bi_reports.summary(run), "detail": {"link": "/bi?view=reports"}})
    store.update("ig_slack_subscriptions", "subscription_id", s["subscription_id"], {"last_report_at": store.now()})
    return True


# ------------------------------------------------------------------------------ monday.com tasks
async def create_task(user: Any, *, connection_id: str, project_id: str, board_id: str, group_id: Optional[str], title: str, description: str = "",
                      source_kind: str, source_id: str, status: Optional[str] = None, assignee_id: Optional[str] = None,
                      due_date: Optional[str] = None, link: Optional[str] = None) -> Dict[str, Any]:
    org = user.org_id
    c = framework.get(org, connection_id)
    if c["provider"] != "monday":
        raise Invalid("Tasks are created through a monday.com connection.")
    if c["status"] not in (Status.OPERATIONAL.value, Status.DEGRADED.value):
        raise Invalid("The monday.com connection is not verified; reconnect it first.")
    framework._check_project(org, project_id)
    if not (title or "").strip() or len(title) > 255:
        raise Invalid("Give the task a title of up to 255 characters.")
    if source_kind not in ("alert", "audit_finding", "factcheck", "content_opportunity", "citation_gap", "workflow_run", "manual"):
        raise Invalid("Unknown source.")
    if due_date:
        try:
            date.fromisoformat(due_date[:10])
        except ValueError:
            raise Invalid("The due date must be YYYY-MM-DD.")
    boards = {b["id"]: b for b in (c.get("discovery") or {}).get("boards") or []}
    board = boards.get(str(board_id))
    if not board:
        raise Invalid("That board was not found in the connected account; refresh discovery.")
    if group_id and group_id not in {g["id"] for g in board.get("groups") or []}:
        raise Invalid("That group is not on the board.")
    users = {u["id"] for u in (c.get("discovery") or {}).get("users") or []}
    if assignee_id and users and str(assignee_id) not in users:
        raise Invalid("That person is not in the connected monday.com account.")
    existing = store.one("SELECT * FROM ig_task_links WHERE connection_id=? AND source_kind=? AND source_id=?", (connection_id, source_kind, source_id))
    if existing:
        return {**existing, "created": False}
    p = framework.provider("monday")
    m = p.mapping(board, ((c.get("settings") or {}).get("column_map") or {}).get(str(board_id)))  # type: ignore[attr-defined]
    cv = p.column_values(m, status=status, assignee=assignee_id, due=due_date, text=description, url=_app_url(link or "") or None)  # type: ignore[attr-defined]
    try:
        item = await p.create_item(Ctx(p, c), str(board_id), group_id, title.strip(), cv)  # type: ignore[attr-defined]
    except ProviderError as exc:
        store.audit(org, "task", "monday.create_failed", user.email, subject=source_id, outcome="failed", error=str(exc)[:200])
        raise Invalid(f"monday.com did not create the item: {exc}")
    lid = store.new_id("igt")
    store.insert("ig_task_links", {"link_id": lid, "org_id": org, "project_id": project_id, "connection_id": connection_id, "board_id": str(board_id),
                                   "item_id": item, "source_kind": source_kind, "source_id": source_id, "title": title.strip()[:255], "status": status,
                                   "assignee": assignee_id, "due_date": due_date, "last_synced_at": store.now(), "created_by": user.email,
                                   "created_at": store.now()})
    store.audit(org, "task", "monday.item_created", user.email, subject=item, source_kind=source_kind, source_id=source_id, board=board_id,
                unmapped=[k for k, v in m.items() if v is None])
    return {**(store.one("SELECT * FROM ig_task_links WHERE link_id=?", (lid,)) or {}), "created": True,
            "unmapped_columns": [k for k in ("status", "people", "date") if m.get(k) is None]}


async def update_task(user: Any, link_id: str, *, status: Optional[str] = None, assignee_id: Optional[str] = None,
                      due_date: Optional[str] = None) -> Dict[str, Any]:
    org = user.org_id
    link = store.one("SELECT * FROM ig_task_links WHERE link_id=? AND org_id=?", (link_id, org))
    if not link:
        raise KeyError(link_id)
    c = framework.get(org, link["connection_id"])
    p = framework.provider("monday")
    board = next((b for b in (c.get("discovery") or {}).get("boards") or [] if b["id"] == link["board_id"]), {"columns": []})
    m = p.mapping(board, ((c.get("settings") or {}).get("column_map") or {}).get(link["board_id"]))  # type: ignore[attr-defined]
    cv = p.column_values(m, status=status, assignee=assignee_id, due=due_date)  # type: ignore[attr-defined]
    try:
        await p.update_item(Ctx(p, c), link["board_id"], link["item_id"], cv)  # type: ignore[attr-defined]
    except ProviderError as exc:
        raise Invalid(f"monday.com did not update the item: {exc}")
    upd = {k: v for k, v in (("status", status), ("assignee", assignee_id), ("due_date", due_date)) if v is not None}
    upd["last_synced_at"] = store.now()
    store.update("ig_task_links", "link_id", link_id, upd)
    store.audit(org, "task", "monday.item_updated", user.email, subject=link["item_id"], fields=sorted(upd))
    return store.one("SELECT * FROM ig_task_links WHERE link_id=?", (link_id,)) or {}


RUN_STATUS_LABEL = {"succeeded": "Done", "failed": "Stuck", "cancelled": "Stuck", "running": "Working on it", "queued": "Working on it"}


async def sync_workflow_tasks(org: Optional[str] = None) -> int:
    """Push the outcome of Dristik workflow runs to their linked monday.com items."""
    if not store.one("SELECT 1 x FROM ig_task_links WHERE source_kind='workflow_run' LIMIT 1"):
        return 0
    label_sql = "CASE r.status " + " ".join("WHEN ? THEN ?" for _ in RUN_STATUS_LABEL) + " END"
    labels = [x for pair in RUN_STATUS_LABEL.items() for x in pair]
    q = (f"SELECT l.*, {label_sql} new_label FROM ig_task_links l JOIN wf_runs r ON r.run_id=l.source_id AND r.org_id=l.org_id "
         f"WHERE l.source_kind='workflow_run' AND COALESCE(l.status,'')<>{label_sql}")
    a = [*labels, *labels]
    if org:
        q += " AND l.org_id=?"
        a.append(org)
    n = 0
    for link in store.select(q, a):
        label = link["new_label"]
        try:
            c = framework.get(link["org_id"], link["connection_id"])
            if c["status"] not in (Status.OPERATIONAL.value, Status.DEGRADED.value):
                continue
            p = framework.provider("monday")
            board = next((b for b in (c.get("discovery") or {}).get("boards") or [] if b["id"] == link["board_id"]), {"columns": []})
            m = p.mapping(board)  # type: ignore[attr-defined]
            await p.update_item(Ctx(p, c), link["board_id"], link["item_id"], p.column_values(m, status=label))  # type: ignore[attr-defined]
            store.update("ig_task_links", "link_id", link["link_id"], {"status": label, "last_synced_at": store.now()})
            n += 1
        except (ProviderError, KeyError) as exc:
            logger.info("workflow task sync failed for %s: %s", link["link_id"], exc)
    return n


def task_links(org: str, project_id: Optional[str] = None) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM ig_task_links WHERE org_id=?", [org]
    if project_id:
        q += " AND project_id=?"
        a.append(project_id)
    return store.select(q + " ORDER BY created_at DESC LIMIT 500", a)


def recent_alerts(org: str, project_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM ig_alerts WHERE org_id=?", [org]
    if project_id:
        q += " AND project_id=?"
        a.append(project_id)
    return store.select(q + " ORDER BY created_at DESC LIMIT ?", (*a, limit))
