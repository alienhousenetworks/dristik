"""Workflow lifecycle: drafts, publishing, runs, approvals, monitoring, costs, schedules and events.

Status of a workflow: ``draft`` (never published), ``active`` (published; its schedule or event starts runs),
``paused`` (published; automatic starts are off, manual runs still allowed), ``archived``.
A run always executes a frozen snapshot: the published version, or for a test run, the draft as it was.
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.workflows import catalog, engine, events, llm, store, templates, tools
from app.workflows.validate import validate

log = logging.getLogger(__name__)
TOOL_PERMISSIONS = ("audit:read", "audit:create")


class Invalid(Exception):
    def __init__(self, message: str, detail: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.detail = detail or {}


def granted_for(user: Any) -> List[str]:
    from app.identity.authorization import Authorizer

    return [p for p in TOOL_PERMISSIONS if Authorizer.can_perform(user, p)]


def meta(org: str) -> Dict[str, Any]:
    return {**catalog.public(), "tools": tools.public(), "models": llm.models(org)}


# ------------------------------------------------------------------------------ schedules
def next_fire(cfg: Dict[str, Any], after: Optional[datetime] = None) -> str:
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(str(cfg.get("timezone") or "UTC"))
    after = (after or datetime.now(timezone.utc)).astimezone(tz)
    hh, mm = (int(x) for x in str(cfg.get("time") or "08:00").split(":"))
    freq = cfg.get("frequency") or "weekly"
    if freq == "hourly":
        cand = after.replace(minute=mm, second=0, microsecond=0)
        if cand <= after:
            cand += timedelta(hours=1)
    else:
        cand = after.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if freq == "daily":
            if cand <= after:
                cand += timedelta(days=1)
        elif freq == "weekly":
            cand += timedelta(days=(int(cfg.get("weekday") or 0) - cand.weekday()) % 7)
            if cand <= after:
                cand += timedelta(days=7)
        else:  # monthly
            day = int(cfg.get("day") or 1)
            cand = cand.replace(day=day)
            if cand <= after:
                y, m = (cand.year + 1, 1) if cand.month == 12 else (cand.year, cand.month + 1)
                cand = cand.replace(year=y, month=m)
    return store.now(cand.astimezone(timezone.utc))


def _start(graph: Dict[str, Any]) -> Dict[str, Any]:
    return next((n for n in graph.get("nodes") or [] if catalog.NODE_TYPES.get(n.get("type"), {}).get("start")), {})


# ------------------------------------------------------------------------------ workflows
def _decorate(wf: Dict[str, Any]) -> Dict[str, Any]:
    pub = store.get_version(wf["workflow_id"], wf["published_version"])["graph"] if wf.get("published_version") else None
    wf["has_unpublished_changes"] = pub is None or json.dumps(pub, sort_keys=True) != json.dumps(wf["graph"], sort_keys=True)
    st = _start(wf["graph"])
    wf["start"] = {"type": st.get("type"), "config": {**catalog.defaults(st["type"]), **(st.get("config") or {})} if st else {}}
    return wf


def list_workflows(org: str, pid: str, include_archived: bool = False) -> List[Dict[str, Any]]:
    out = []
    with store.conn() as c:
        stats = {r["workflow_id"]: dict(r) for r in c.execute(
            "SELECT workflow_id, COUNT(*) runs, SUM(status='succeeded') succeeded, SUM(status='failed') failed, MAX(created_at) last_run_at, "
            "SUM(cost_usd) cost_usd FROM wf_runs WHERE org_id=? AND project_id=? AND is_test=0 GROUP BY workflow_id", (org, pid)).fetchall()}
    for wf in store.list_workflows(org, pid, include_archived):
        wf = _decorate(wf)
        wf["stats"] = stats.get(wf["workflow_id"], {"runs": 0, "succeeded": 0, "failed": 0, "last_run_at": None, "cost_usd": 0})
        wf["node_count"] = len(wf["graph"].get("nodes") or [])
        wf.pop("graph")
        out.append(wf)
    return out


def get(org: str, pid: str, wid: str) -> Dict[str, Any]:
    wf = _decorate(store.get_workflow(org, pid, wid))
    wf["versions"] = store.versions(wid)
    return wf


def create(org: str, pid: str, user: Any, *, name: str = "", description: str = "", graph: Optional[Dict[str, Any]] = None,
           template_key: Optional[str] = None, template_id: Optional[str] = None, clone_of: Optional[str] = None) -> Dict[str, Any]:
    src = None
    if template_key:
        t = templates.default(template_key)
        graph, name, description, src = t["graph"], name or t["name"], description or t["description"], template_key
    elif template_id:
        t = next((t for t in store.org_templates(org) if t["template_id"] == template_id), None)
        if not t:
            raise KeyError(template_id)
        graph, name, description, src = t["graph"], name or t["name"], description or t["description"], template_id
    elif clone_of:
        w = store.get_workflow(org, pid, clone_of)
        graph, name, description = copy.deepcopy(w["graph"]), name or f"{w['name']} (copy)", description or w["description"]
    graph = graph or {"nodes": [{"id": "trigger", "type": "trigger", "name": "Start", "position": {"x": 0, "y": 120}, "config": {"mode": "manual"}}],
                      "edges": []}
    graph.setdefault("settings", {})
    wf = store.create_workflow(org, pid, (name or "Untitled workflow").strip(), description or "", graph, user.email, src)
    store.audit(org, pid, user.email, "workflow.created", workflow_id=wf["workflow_id"], detail={"from": src or clone_of or "blank"})
    return get(org, pid, wf["workflow_id"])


def save(org: str, pid: str, wid: str, user: Any, *, graph: Optional[Dict[str, Any]] = None, name: Optional[str] = None,
         description: Optional[str] = None) -> Dict[str, Any]:
    wf = store.get_workflow(org, pid, wid)
    if wf["status"] == "archived":
        raise Invalid("Restore the workflow before editing it.")
    kw: Dict[str, Any] = {}
    if graph is not None:
        if not isinstance(graph.get("nodes"), list) or not isinstance(graph.get("edges", []), list):
            raise Invalid("The workflow must have a list of steps and connections.")
        if len(json.dumps(graph)) > 500_000:
            raise Invalid("The workflow is too large.")
        kw["graph"] = graph
    if name is not None:
        if not name.strip():
            raise Invalid("Give the workflow a name.")
        kw["name"] = name.strip()[:120]
    if description is not None:
        kw["description"] = description[:1000]
    store.update_workflow(org, pid, wid, **kw)
    store.audit(org, pid, user.email, "workflow.saved", workflow_id=wid, detail={"fields": sorted(kw)})
    return get(org, pid, wid)


def check(org: str, pid: str, wid: str, user: Any) -> Dict[str, Any]:
    return validate(store.get_workflow(org, pid, wid)["graph"], check_network=True, granted=granted_for(user), org=org)


def publish(org: str, pid: str, wid: str, user: Any, note: str = "") -> Dict[str, Any]:
    wf = store.get_workflow(org, pid, wid)
    if wf["status"] == "archived":
        raise Invalid("Restore the workflow before publishing it.")
    granted = granted_for(user)
    res = validate(wf["graph"], check_network=True, granted=granted, org=org)
    if not res["valid"]:
        raise Invalid("Fix the problems before publishing.", res)
    v = store.add_version(wid, wf["graph"], granted, user.email, note)
    st = _start(wf["graph"])
    cfg = {**catalog.defaults(st["type"]), **(st.get("config") or {})}
    start_type = "schedule" if st["type"] == "schedule" else ("event" if cfg.get("mode") == "event" else "manual")
    store.update_workflow(org, pid, wid, published_version=v, status="active" if wf["status"] in ("draft", "active") else wf["status"],
                          start_type=start_type, trigger_event=cfg.get("event") if start_type == "event" else None,
                          next_fire_at=next_fire(cfg) if start_type == "schedule" else None)
    store.audit(org, pid, user.email, "workflow.published", workflow_id=wid, detail={"version": v, "note": note, "permissions": granted,
                                                                                   "warnings": len(res["warnings"])})
    return get(org, pid, wid)


def set_status(org: str, pid: str, wid: str, user: Any, status: str) -> Dict[str, Any]:
    wf = store.get_workflow(org, pid, wid)
    if status not in ("active", "paused", "archived"):
        raise Invalid("Status must be active, paused or archived.")
    if status == "active" and not wf.get("published_version"):
        raise Invalid("Publish the workflow first.")
    kw: Dict[str, Any] = {"status": status}
    if status == "active" and wf.get("start_type") == "schedule":
        st = _start(store.get_version(wid, wf["published_version"])["graph"])
        kw["next_fire_at"] = next_fire({**catalog.defaults("schedule"), **(st.get("config") or {})})
    store.update_workflow(org, pid, wid, **kw)
    store.audit(org, pid, user.email, f"workflow.{status}", workflow_id=wid)
    return get(org, pid, wid)


def rollback(org: str, pid: str, wid: str, user: Any, version: int) -> Dict[str, Any]:
    """Load an earlier published version into the draft (publish it to make it live)."""
    v = store.get_version(wid, version)
    store.get_workflow(org, pid, wid)
    store.update_workflow(org, pid, wid, graph=v["graph"])
    store.audit(org, pid, user.email, "workflow.draft_restored", workflow_id=wid, detail={"version": version})
    return get(org, pid, wid)


def save_as_template(org: str, pid: str, wid: str, user: Any, name: str, description: str, category: str = "custom") -> Dict[str, Any]:
    wf = store.get_workflow(org, pid, wid)
    t = store.add_template(org, name or wf["name"], description or wf["description"], category, wf["graph"], user.email)
    store.audit(org, pid, user.email, "template.created", workflow_id=wid, detail={"template_id": t["template_id"]})
    return t


def all_templates(org: str) -> List[Dict[str, Any]]:
    return templates.public() + [{**t, "key": t["template_id"], "builtin": False, "node_count": len((t["graph"] or {}).get("nodes") or [])}
                                 for t in store.org_templates(org)]


# ------------------------------------------------------------------------------ runs
def start_run(org: str, pid: str, wid: str, user: Any, *, inputs: Optional[Dict[str, Any]] = None, test: bool = False,
              idempotency_key: Optional[str] = None) -> Dict[str, Any]:
    wf = store.get_workflow(org, pid, wid)
    if wf["status"] == "archived":
        raise Invalid("This workflow is archived.")
    if test:
        graph, granted, version = wf["graph"], granted_for(user), 0
        res = validate(graph, granted=granted, org=org)
        if not res["valid"]:
            raise Invalid("Fix the problems before a test run.", res)
    else:
        if not wf.get("published_version"):
            raise Invalid("Publish the workflow before running it, or use a test run.")
        v = store.get_version(wid, wf["published_version"])
        graph, granted, version = v["graph"], v["granted"], v["version"]
        res = validate(graph, org=org)
    st = _start(graph)
    wanted = ((st.get("config") or {}).get("inputs") or []) if st.get("type") == "trigger" else []
    inputs = {str(k)[:60]: str(v)[:2000] for k, v in (inputs or {}).items() if k in wanted}
    missing = [k for k in wanted if not inputs.get(k, "").strip()]
    if missing:
        raise Invalid(f"Fill in: {', '.join(missing)}.")
    idem = idempotency_key or store.new_id("manual")
    run, created = store.create_run(org, pid, wid, version, "manual", {"inputs": inputs, "started_by": user.email}, idem, user.email,
                                    graph, granted, res.get("estimated_max_cost_usd"), is_test=test)
    if created:
        store.audit(org, pid, user.email, "run.requested", workflow_id=wid, run_id=run["run_id"], detail={"test": test, "version": version})
        engine.kick(run["run_id"])
    return {**run, "created": created}


def _event_run(wf: Dict[str, Any], event: Dict[str, Any]) -> Optional[str]:
    v = store.get_version(wf["workflow_id"], wf["published_version"])
    run, created = store.create_run(wf["org_id"], wf["project_id"], wf["workflow_id"], v["version"], "event",
                                    {"event_id": event["event_id"], "event_type": event["event_type"], "payload": event["payload"],
                                     "occurred_at": event.get("occurred_at"), "test_event": event["source"].startswith("test:")},
                                    f"event:{event['event_id']}", "system", v["graph"], v["granted"], None)
    if created:
        store.audit(wf["org_id"], wf["project_id"], "system", "run.triggered", workflow_id=wf["workflow_id"], run_id=run["run_id"],
                    detail={"event_type": event["event_type"], "event_id": event["event_id"]})
        engine.kick(run["run_id"])
    return run["run_id"] if created else None


def dispatch_events() -> int:
    n = 0
    for ev in store.undispatched_events():
        with store.conn() as c:
            wfs = [dict(r) for r in c.execute("SELECT * FROM wf_workflows WHERE org_id=? AND project_id=? AND status='active' AND start_type='event' "
                                              "AND trigger_event=?", (ev["org_id"], ev["project_id"], ev["event_type"])).fetchall()]
        for wf in wfs:
            n += 1 if _event_run(wf, ev) else 0
        store.mark_dispatched(ev["event_id"])
    return n


def fire_schedules() -> int:
    n = 0
    with store.conn() as c:
        due = [dict(r) for r in c.execute("SELECT * FROM wf_workflows WHERE status='active' AND start_type='schedule' AND next_fire_at <= ?",
                                          (store.now(),)).fetchall()]
    for wf in due:
        v = store.get_version(wf["workflow_id"], wf["published_version"])
        st = _start(v["graph"])
        nxt = next_fire({**catalog.defaults("schedule"), **(st.get("config") or {})})
        with store.conn() as c:  # claiming this firing: only one worker moves next_fire_at from this value
            if c.execute("UPDATE wf_workflows SET next_fire_at=? WHERE workflow_id=? AND next_fire_at=?",
                         (nxt, wf["workflow_id"], wf["next_fire_at"])).rowcount != 1:
                continue
        run, created = store.create_run(wf["org_id"], wf["project_id"], wf["workflow_id"], v["version"], "schedule",
                                        {"scheduled_for": wf["next_fire_at"]}, f"schedule:{wf['next_fire_at']}", "system", v["graph"], v["granted"], None)
        if created:
            store.audit(wf["org_id"], wf["project_id"], "system", "run.scheduled", workflow_id=wf["workflow_id"], run_id=run["run_id"],
                        detail={"scheduled_for": wf["next_fire_at"], "next": nxt})
            engine.kick(run["run_id"])
            n += 1
    return n


def control(org: str, pid: str, rid: str, user: Any, action: str) -> Dict[str, Any]:
    run = store.get_run(org, pid, rid)
    st = run["status"]
    if action == "cancel":
        if st in store.RUN_DONE:
            raise Invalid("The run has already finished.")
        if st in ("waiting_approval", "paused", "queued", "retry_wait") and not run.get("lease_owner"):
            engine._finish(run, "cancelled")  # noqa: SLF001 - nobody is executing it
        else:
            store.set_run(rid, cancel_requested=1)
    elif action == "pause":
        if st in store.RUN_DONE or st == "paused":
            raise Invalid("Only an active run can be paused.")
        if st in ("waiting_approval", "queued", "retry_wait") and not run.get("lease_owner"):
            store.set_run(rid, status="paused", pause_requested=1)
        else:
            store.set_run(rid, pause_requested=1)
    elif action == "resume":
        if st != "paused" and not (st == "failed"):
            raise Invalid("Only a paused or failed run can be resumed.")
        if st == "failed":
            for nid, s in store.nodes(rid).items():  # completed steps keep their checkpointed output
                if s["status"] in ("failed", "skipped", "cancelled", "pending"):
                    store.set_node(rid, nid, status="pending", error=None, attempt=0, finished_at=None)
        waiting = any(s["status"] == "waiting_approval" and (store.approval_for(rid, nid) or {}).get("status") == "pending"
                      for nid, s in store.nodes(rid).items())
        # the run's time limit counts from the resume, so a long pause does not fail it on the spot
        store.set_run(rid, status="waiting_approval" if waiting else "queued", pause_requested=0, error=None, finished_at=None,
                      resume_count=run["resume_count"] + 1, started_at=store.now())
        if not waiting:
            engine.kick(rid)
    else:
        raise Invalid("Unknown action.")
    store.audit(org, pid, user.email, f"run.{action}_requested", workflow_id=run["workflow_id"], run_id=rid, detail={"status_before": st})
    return run_detail(org, pid, rid)


def decide(org: str, pid: str, aid: str, user: Any, decision: str, note: str = "") -> Dict[str, Any]:
    if decision not in ("approved", "rejected"):
        raise Invalid("Decision must be approved or rejected.")
    a = store.get_approval(org, pid, aid)
    if a["status"] != "pending":
        raise Invalid(f"This request was already {a['status']}.")
    if a["approvers"] and user.email.lower() not in a["approvers"]:
        raise PermissionError("You are not one of the approvers for this step.")
    if decision == "rejected" and not note.strip():
        raise Invalid("Say why you are rejecting it.")
    if not store.decide_approval(aid, decision, user.email, note):
        raise Invalid("This request was decided by someone else a moment ago.")
    store.audit(org, pid, user.email, f"approval.{decision}", workflow_id=a["workflow_id"], run_id=a["run_id"],
                detail={"node_id": a["node_id"], "note": note[:500]})
    run = store.get_run(org, pid, a["run_id"])
    if run["status"] == "waiting_approval":
        engine._requeue_after_decision(a["run_id"])  # noqa: SLF001
        engine.kick(a["run_id"])
    elif run["status"] == "paused":
        for nid, s in store.nodes(a["run_id"]).items():
            if s["status"] == "waiting_approval" and nid == a["node_id"]:
                store.set_node(a["run_id"], nid, status="pending")
    return store.get_approval(org, pid, aid)


def _dur(a: Optional[str], b: Optional[str]) -> Optional[float]:
    if not a:
        return None
    end = datetime.fromisoformat(b) if b else datetime.now(timezone.utc)
    return round((end - datetime.fromisoformat(a)).total_seconds(), 1)


def _summary(run: Dict[str, Any], nodes: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    names = {n["id"]: n.get("name") or n["id"] for n in run["graph"].get("nodes") or []}
    by = lambda *s: [names.get(k, k) for k, v in nodes.items() if v["status"] in s]  # noqa: E731
    return {"current": by("running", "waiting_approval", "retry_wait"), "completed": len(by("succeeded")), "failed": by("failed"),
            "skipped": len(by("skipped")), "total": len(nodes), "retries": sum(max(0, int(v.get("attempt") or 0) - 1) for v in nodes.values()),
            "duration_s": _dur(run.get("started_at"), run.get("finished_at"))}


def runs(org: str, pid: str, **kw: Any) -> List[Dict[str, Any]]:
    out = []
    names = {w["workflow_id"]: w["name"] for w in store.list_workflows(org, pid, True)}
    rows = store.list_runs(org, pid, **kw)
    progress = store.node_progress([r["run_id"] for r in rows])
    for r in rows:
        r["progress"] = _summary(r, progress[r["run_id"]])
        r["workflow_name"] = names.get(r["workflow_id"])
        r.pop("graph")
        r.pop("granted")
        out.append(r)
    return out


def run_detail(org: str, pid: str, rid: str) -> Dict[str, Any]:
    run = store.get_run(org, pid, rid)
    nodes = store.nodes(rid)
    for v in nodes.values():
        v["duration_s"] = _dur(v.get("started_at"), v.get("finished_at")) if v.get("started_at") else None
    wf = store.get_workflow(org, pid, run["workflow_id"])
    return {**run, "workflow_name": wf["name"], "nodes": nodes, "progress": _summary(run, nodes), "approvals": store.list_approvals(org, pid, run_id=rid),
            "artifacts": store.artifacts(org, pid, rid), "audit": store.audit_log(org, pid, run_id=rid)}


def approvals(org: str, pid: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
    names = {w["workflow_id"]: w["name"] for w in store.list_workflows(org, pid, True)}
    return [{**a, "workflow_name": names.get(a["workflow_id"])} for a in store.list_approvals(org, pid, status=status)]


def costs(org: str, pid: str, days: int = 30) -> Dict[str, Any]:
    since = store.now(datetime.now(timezone.utc) - timedelta(days=days))
    names = {w["workflow_id"]: w["name"] for w in store.list_workflows(org, pid, True)}
    with store.conn() as c:
        tot = dict(c.execute("SELECT COUNT(*) runs, COALESCE(SUM(cost_usd),0) cost_usd, COALESCE(SUM(input_tokens),0) input_tokens, "
                             "COALESCE(SUM(output_tokens),0) output_tokens, COALESCE(SUM(model_calls),0) model_calls, COALESCE(SUM(api_calls),0) api_calls, "
                             "COALESCE(SUM(external_api_calls),0) external_api_calls, COALESCE(SUM(unpriced_calls),0) unpriced_calls, "
                             "COALESCE(SUM(estimated_max_cost_usd),0) estimated_max_cost_usd FROM wf_runs WHERE org_id=? AND project_id=? AND created_at>=?",
                             (org, pid, since)).fetchone())
        by_wf = [dict(r) | {"name": names.get(r["workflow_id"])} for r in c.execute(
            "SELECT workflow_id, COUNT(*) runs, SUM(cost_usd) cost_usd, SUM(input_tokens+output_tokens) tokens, SUM(model_calls) model_calls, "
            "SUM(api_calls) api_calls, SUM(estimated_max_cost_usd) estimated_max_cost_usd, SUM(unpriced_calls) unpriced_calls FROM wf_runs "
            "WHERE org_id=? AND project_id=? AND created_at>=? GROUP BY workflow_id ORDER BY 3 DESC", (org, pid, since)).fetchall()]
        by_day = [dict(r) for r in c.execute("SELECT substr(created_at,1,10) day, COUNT(*) runs, SUM(cost_usd) cost_usd, SUM(input_tokens+output_tokens) tokens "
                                             "FROM wf_runs WHERE org_id=? AND project_id=? AND created_at>=? GROUP BY 1 ORDER BY 1", (org, pid, since)).fetchall()]
        by_model = [dict(r) for r in c.execute(
            "SELECT COALESCE(n.model,'(none)') model, SUM(n.model_calls) calls, SUM(n.input_tokens) input_tokens, SUM(n.output_tokens) output_tokens, "
            "SUM(n.cost_usd) cost_usd, SUM(n.unpriced_calls) unpriced_calls FROM wf_node_runs n JOIN wf_runs r ON r.run_id=n.run_id "
            "WHERE r.org_id=? AND r.project_id=? AND r.created_at>=? AND n.model_calls>0 GROUP BY 1 ORDER BY 5 DESC", (org, pid, since)).fetchall()]
    return {"days": days, "totals": tot, "by_workflow": by_wf, "by_day": by_day, "by_model": by_model,
            "note": "Costs are the provider-billed amount when the provider reports it, otherwise priced from configured or published rates. "
                    "Calls on models without a known price are counted as unpriced and are not included in the totals."}


def detector_status(org: str, pid: str) -> Dict[str, Any]:
    st = store.detector_state(org, pid)
    listening = events.listening().get((org, pid), set())
    return {et: {**meta, "listening": et in listening, "detector": st.get(et)} for et, meta in catalog.EVENT_TYPES.items()}


def detect_now(org: str, project: Dict[str, Any], user: Any) -> Dict[str, Any]:
    types = events.listening().get((org, project["project_id"]), set())
    res = events.detect(org, project, types, force=True)
    started = dispatch_events()
    store.audit(org, project["project_id"], user.email, "events.detected", detail={"types": sorted(types), "runs_started": started})
    return {"detectors": res, "runs_started": started}


# ------------------------------------------------------------------------------ scheduler
async def tick() -> Dict[str, int]:
    owner = engine.worker_id()
    if not store.lock("wf:tick", owner, ttl_s=240):
        return {"skipped": 1}
    try:
        out = {"approvals_expired": engine.expire_approvals()}
        out["events"] = await asyncio.to_thread(events.detect_all)
        out["event_runs"] = dispatch_events()
        out["scheduled_runs"] = fire_schedules()
        out["advanced"] = await engine.resume_due()
        return out
    finally:
        store.unlock("wf:tick", owner)
