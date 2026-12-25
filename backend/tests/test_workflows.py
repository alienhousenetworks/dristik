"""No-code workflow builder and engine: validation, execution, branching, parallelism, retries, checkpoints,
recovery, idempotency, approvals, cancel/pause/resume, cost limits, agent tool permissions, events, schedules."""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.workflows import catalog, engine, events, llm, service, store, templates
from app.workflows.validate import validate


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    monkeypatch.setattr(engine, "kick", lambda rid: None)  # tests drive runs explicitly
    monkeypatch.setattr(service.engine, "kick", lambda rid: None)
    calls = []

    async def fake_complete(org, choice, system, user, *, max_tokens, timeout_s, temperature=0.2):
        calls.append({"system": system, "user": user})
        fn = env_answer.get("fn")
        text = fn(len(calls), system, user) if fn else json.dumps({"final": {"headline": "ok", "findings": [], "actions": []}})
        if isinstance(text, Exception):
            raise text
        return {"text": text, "input_tokens": 100, "output_tokens": 50, "model": "test-model", "provider": "test", "cost_usd": 0.001,
                "cost_basis": "list_price"}

    env_answer: dict = {}
    monkeypatch.setattr(llm, "complete", fake_complete)
    monkeypatch.setattr(llm, "models", lambda org: [{"id": "platform", "label": "Test", "available": True}])
    return {"calls": calls, "answer": env_answer}


def _signup(c):
    assert c.post("/api/v1/auth/signup", json={"full_name": "Owner", "email": f"wf_{uuid.uuid4().hex[:8]}@example.com",
                                               "password": "OwnerPass1", "organization_name": f"WF {uuid.uuid4().hex[:6]}"}).status_code == 200
    me = c.get("/api/v1/auth/me").json()
    pid = c.post("/api/v1/projects", json={"primary_domain": "acmecrm.io"}).json()["project_id"]
    return (me.get("org_id") or me.get("user", {}).get("org_id")), pid


def n(nid, t, **cfg):
    return {"id": nid, "type": t, "name": nid.title(), "position": {"x": 0, "y": 0}, "config": cfg}


def e(s, t, port="out"):
    return {"id": f"{s}-{t}-{port}", "source": s, "target": t, "port": port}


def drive(rid):
    return asyncio.run(engine.drive(rid, max_wait_s=5))


def publish_and_run(c, b, graph, inputs=None):
    wid = c.post(b, json={"name": "Test", "graph": graph}).json()["workflow_id"]
    r = c.post(f"{b}/{wid}/publish", json={"note": "v1"})
    assert r.status_code == 200, r.text
    run = c.post(f"{b}/{wid}/runs", json={"inputs": inputs or {}})
    assert run.status_code == 202, run.text
    return wid, run.json()["run_id"]


# ------------------------------------------------------------------------------ validation
def test_validation_catches_graph_and_configuration_problems():
    bad = {"nodes": [n("t", "trigger", mode="manual"), n("a", "ai_agent", objective="x {{nodes.later.result}}", allowed_tools=["nope"]),
                     n("later", "notification", subject="s", message="m"), n("lonely", "report", title="r"),
                     n("cond", "condition", rules=[{"path": "nodes.later.x", "op": "gt", "value": 1}])],
           "edges": [e("t", "a"), e("a", "later"), e("later", "cond"), e("cond", "a", "true"), e("t", "a", "nope")]}
    res = validate(bad)
    msgs = " | ".join(x["message"] for x in res["errors"])
    assert not res["valid"]
    assert "loop" in msgs and "never run" in msgs and "Unknown tool" in msgs and "has no output" in msgs
    assert any(x["node_id"] == "lonely" for x in res["errors"])

    two_starts = validate({"nodes": [n("t", "trigger"), n("s", "schedule")], "edges": []})
    assert any("only one" in x["message"] for x in two_starts["errors"])
    hook = validate({"nodes": [n("t", "trigger"), n("h", "integration", url="http://x.test/")], "edges": [e("t", "h")]})
    assert any(x["field"] == "url" for x in hook["errors"])
    paid = validate({"nodes": [n("t", "trigger"), n("d", "data_source", tool="keyword_overview", args={"keyword": "crm"})], "edges": [e("t", "d")]},
                    granted=["audit:read"])
    assert any("audit:create" in x["message"] for x in paid["errors"])
    vault = validate({"nodes": [n("t", "trigger"), n("a", "ai_agent", objective="o", allowed_tools=["brand_profile"], brand_vault=False)],
                      "edges": [e("t", "a")]})
    assert any("Brand Knowledge Vault" in x["message"] for x in vault["errors"])


def test_every_default_template_is_valid_and_covers_the_spec():
    assert {t["name"] for t in templates.TEMPLATES} == {"Weekly AI Visibility Brief", "Competitor Move Counter-Brief", "Content Decay Auto-Refresh",
                                                        "Citation Outreach Pack", "FactCheck Hallucination Alert", "New Market Entry Pack"}
    for t in templates.TEMPLATES:
        res = validate(t["graph"], granted=["audit:read", "audit:create"])
        assert res["valid"], (t["key"], res["errors"])
    assert len(catalog.NODE_TYPES) == 16 and len(catalog.EVENT_TYPES) == 10
    used = {nd["type"] for t in templates.TEMPLATES for nd in t["graph"]["nodes"]}
    assert used >= {"schedule", "trigger", "ai_agent", "seo_analysis", "geo_analysis", "competitor_analysis", "content_generation",
                    "fact_check", "condition", "human_approval", "notification", "report", "data_source"}


def test_schedule_next_fire():
    base = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)  # a Wednesday
    assert service.next_fire({"frequency": "weekly", "weekday": "0", "time": "08:00", "timezone": "UTC"}, base) == "2026-12-14T08:00:00+00:00"
    assert service.next_fire({"frequency": "daily", "time": "09:30", "timezone": "UTC"}, base) == "2026-12-10T09:30:00+00:00"
    assert service.next_fire({"frequency": "hourly", "time": "00:15", "timezone": "UTC"}, base) == "2026-12-09T10:15:00+00:00"
    assert service.next_fire({"frequency": "monthly", "day": 1, "time": "08:00", "timezone": "UTC"}, base) == "2027-01-01T08:00:00+00:00"
    assert service.next_fire({"frequency": "daily", "time": "08:00", "timezone": "Asia/Kolkata"}, base) == "2026-12-10T02:30:00+00:00"


# ------------------------------------------------------------------------------ execution
def test_parallel_branching_report_notification_monitoring_and_costs(env):
    from app.main import app

    c = TestClient(app)
    org, pid = _signup(c)
    b = f"/api/v1/projects/{pid}/workflows"
    env["answer"]["fn"] = lambda i, s, u: json.dumps({"final": {"score": 7, "headline": "Visibility is up"}})
    graph = {"nodes": [n("start", "trigger", mode="manual", inputs=["market"]),
                       n("facts", "data_source", tool="brand_facts", args={}),
                       n("alerts", "data_source", tool="monitoring_alerts", args={"days": 7}),
                       n("agent", "ai_agent", objective="Assess {{inputs.market}}", input_sources=["facts", "alerts"], max_steps=0,
                         output_schema={"type": "object", "required": ["score"], "properties": {"score": {"type": "number"}}}),
                       n("good", "condition", rules=[{"path": "nodes.agent.result.score", "op": "gte", "value": "5"}]),
                       n("report", "report", title="Brief for {{inputs.market}}", sections=["agent", "facts"]),
                       n("notify", "notification", channels=["in_app"], subject="Done: {{inputs.market}}", message="{{nodes.agent.result.headline}}"),
                       n("bad", "notification", channels=["in_app"], subject="Low", message="low")],
             "edges": [e("start", "facts"), e("start", "alerts"), e("facts", "agent"), e("alerts", "agent"), e("agent", "good"),
                       e("good", "report", "true"), e("report", "notify"), e("good", "bad", "false")]}
    assert c.post(b, json={"name": "x", "graph": graph}).status_code == 201
    wid, rid = publish_and_run(c, b, graph, {"market": "DE"})
    assert c.post(f"{b}/{wid}/runs", json={}).status_code == 422  # required manual input
    assert drive(rid) == "succeeded"
    d = c.get(f"{b}-runs/{rid}").json()
    st = {k: v["status"] for k, v in d["nodes"].items()}
    assert st == {"start": "succeeded", "facts": "succeeded", "alerts": "succeeded", "agent": "succeeded", "good": "succeeded",
                  "report": "succeeded", "notify": "succeeded", "bad": "skipped"}
    assert d["nodes"]["good"]["port"] == "true" and d["nodes"]["agent"]["output"]["result"] == {"score": 7, "headline": "Visibility is up"}
    assert d["nodes"]["agent"]["input"]["upstream"].keys() == {"facts", "alerts"}
    assert d["progress"]["completed"] == 7 and d["progress"]["skipped"] == 1 and d["model_calls"] == 1 and d["input_tokens"] == 100
    assert d["api_calls"] == 2 and abs(d["cost_usd"] - 0.001) < 1e-9 and d["nodes"]["agent"]["model"] == "test/test-model"
    kinds = {a["kind"] for a in d["artifacts"]}
    assert kinds == {"report", "report_data"}
    art = next(a for a in d["artifacts"] if a["kind"] == "report")
    body = c.get(f"{b}-artifacts/{art['artifact_id']}")
    assert "# Brief for DE" in body.text and body.headers["content-security-policy"] == "sandbox"
    inbox = c.get(f"{b}-inbox").json()["notifications"]
    assert [x["subject"] for x in inbox] == ["Done: DE"] and inbox[0]["message"] == "Visibility is up"
    actions = [a["action"] for a in d["audit"]]
    assert "run.started" in actions and "run.succeeded" in actions and actions.count("node.succeeded") == 7
    costs = c.get(f"{b}-costs").json()
    assert costs["totals"]["runs"] == 1 and costs["by_model"][0]["model"] == "test/test-model"
    assert c.get(b).json()["workflows"][0]["stats"]["succeeded"] == 1
    # the same idempotency key returns the same run
    r1 = c.post(f"{b}/{wid}/runs", json={"inputs": {"market": "FR"}}, headers={"Idempotency-Key": "k1"}).json()
    r2 = c.post(f"{b}/{wid}/runs", json={"inputs": {"market": "FR"}}, headers={"Idempotency-Key": "k1"}).json()
    assert r1["run_id"] == r2["run_id"] and r2["created"] is False
    # another organisation cannot see any of it
    c2 = TestClient(app)
    _signup(c2)
    assert c2.get(f"{b}-runs/{rid}").status_code == 404


def test_retries_schema_repair_and_token_limit(env):
    from app.main import app

    c = TestClient(app)
    org, pid = _signup(c)
    b = f"/api/v1/projects/{pid}/workflows"

    def flaky(i, s, u):
        if i == 1:
            return RuntimeError("provider 503")
        if i == 2:
            return json.dumps({"final": {"wrong": True}})
        return json.dumps({"final": {"score": 3}})

    env["answer"]["fn"] = flaky
    graph = {"nodes": [n("start", "trigger"), n("agent", "ai_agent", objective="o", max_steps=1, retry_max=2, retry_backoff_s=0,
                                                 output_schema={"type": "object", "required": ["score"], "properties": {"score": {"type": "integer"}}})],
             "edges": [e("start", "agent")]}
    _, rid = publish_and_run(c, b, graph)
    assert drive(rid) == "succeeded"
    node = c.get(f"{b}-runs/{rid}").json()["nodes"]["agent"]
    assert node["attempt"] == 2 and node["output"]["result"] == {"score": 3}
    assert any(lg["kind"] == "error" and "503" in lg["message"] for lg in node["logs"])
    assert "did not match the schema" in env["calls"][-1]["user"]

    graph["settings"] = {"max_run_tokens": 1000}
    graph["nodes"][1]["config"]["objective"] = "o" * 4000
    _, rid = publish_and_run(c, b, graph)
    assert drive(rid) == "failed"
    d = c.get(f"{b}-runs/{rid}").json()
    assert "limit of 1,000 tokens" in d["nodes"]["agent"]["error"] and d["nodes"]["agent"]["attempt"] == 1  # not retried


def test_run_stops_without_a_model_call_when_the_months_tokens_are_used(env, monkeypatch):
    from app.domain.commercial import plan_limits
    from app.main import app

    c = TestClient(app)
    org, pid = _signup(c)
    monkeypatch.setattr(plan_limits, "_ledger_month", lambda o: {"workflow_tokens": 10**9})
    b = f"/api/v1/projects/{pid}/workflows"
    _, rid = publish_and_run(c, b, {"nodes": [n("start", "trigger"), n("agent", "ai_agent", objective="o", max_steps=1)], "edges": [e("start", "agent")]})
    before = len(env["calls"])
    assert drive(rid) == "failed" and len(env["calls"]) == before
    assert "workflow AI tokens a month" in c.get(f"{b}-runs/{rid}").json()["nodes"]["agent"]["error"]


def test_agent_tools_are_permission_controlled(env):
    from app.main import app

    c = TestClient(app)
    org, pid = _signup(c)
    b = f"/api/v1/projects/{pid}/workflows"
    seq = iter([json.dumps({"tool_calls": [{"tool": "brand_facts", "args": {}}, {"tool": "crawl_errors"}, {"tool": "run_sql", "args": {"q": "x"}}]}),
                json.dumps({"final": "done"})])
    env["answer"]["fn"] = lambda i, s, u: next(seq)
    graph = {"nodes": [n("start", "trigger"), n("agent", "ai_agent", objective="o", allowed_tools=["brand_facts"], brand_vault=True, max_steps=2)],
             "edges": [e("start", "agent")]}
    _, rid = publish_and_run(c, b, graph)
    assert drive(rid) == "succeeded"
    node = c.get(f"{b}-runs/{rid}").json()["nodes"]["agent"]
    assert node["output"]["tool_calls"] == [{"tool": "brand_facts", "args": {}}]
    refused = [lg["tool"] for lg in node["logs"] if lg["kind"] == "tool_refused"]
    assert refused == ["crawl_errors", "run_sql"]
    assert "brand_facts:" in env["calls"][0]["system"] and "crawl_errors" not in env["calls"][0]["system"]


def test_recovery_after_worker_crash_does_not_repeat_side_effects(env):
    from app.main import app

    c = TestClient(app)
    org, pid = _signup(c)
    b = f"/api/v1/projects/{pid}/workflows"
    graph = {"nodes": [n("start", "trigger"), n("notify", "notification", channels=["in_app"], subject="Hello", message="m"),
                       n("after", "data_source", tool="brand_facts", args={})],
             "edges": [e("start", "notify"), e("notify", "after")]}
    _, rid = publish_and_run(c, b, graph)
    assert drive(rid) == "succeeded"
    # simulate a worker dying mid-step: node running, run running, lease expired
    past = store.now(datetime.now(timezone.utc) - timedelta(minutes=5))
    store.set_node(rid, "notify", status="running")
    store.set_node(rid, "after", status="pending", output=None)
    store.set_run(rid, status="running", lease_owner="dead-worker", lease_expires_at=past, finished_at=None)
    assert any(r["run_id"] == rid for r in store.runnable_runs())
    assert drive(rid) == "succeeded"
    assert len(c.get(f"{b}-inbox").json()["notifications"]) == 1  # the notification was not sent twice
    audit = [a["action"] for a in c.get(f"{b}-runs/{rid}").json()["audit"]]
    assert "node.recovered" in audit
    # a live lease held by another worker blocks a second executor
    store.set_run(rid, status="running", lease_owner="other", lease_expires_at=store.now(datetime.now(timezone.utc) + timedelta(minutes=1)))
    assert store.claim_run(rid, "me") is False


def test_human_approval_branches_and_inbox(env):
    from app.main import app

    c = TestClient(app)
    org, pid = _signup(c)
    b = f"/api/v1/projects/{pid}/workflows"
    graph = {"nodes": [n("start", "trigger"), n("ok", "human_approval", message="Ship it for {{project.domain}}?"),
                       n("yes", "notification", subject="approved", message="y"), n("no", "notification", subject="rejected", message="n")],
             "edges": [e("start", "ok"), e("ok", "yes", "approved"), e("ok", "no", "rejected")]}
    _, rid = publish_and_run(c, b, graph)
    assert drive(rid) == "waiting_approval"
    pend = c.get(f"{b}-approvals", params={"status": "pending"}).json()["approvals"]
    assert len(pend) == 1 and pend[0]["message"] == "Ship it for acmecrm.io?"
    aid = pend[0]["approval_id"]
    assert c.post(f"{b}-approvals/{aid}", json={"decision": "rejected"}).status_code == 422  # a reason is required
    assert c.post(f"{b}-approvals/{aid}", json={"decision": "approved", "note": "fine"}).status_code == 200
    assert c.post(f"{b}-approvals/{aid}", json={"decision": "approved"}).status_code == 422  # already decided
    assert drive(rid) == "succeeded"
    st = {k: v["status"] for k, v in c.get(f"{b}-runs/{rid}").json()["nodes"].items()}
    assert st["yes"] == "succeeded" and st["no"] == "skipped" and st["ok"] == "succeeded"
    hist = c.get(f"{b}-approvals").json()["approvals"]
    assert hist[0]["status"] == "approved" and hist[0]["decided_by"].startswith("wf_")


def test_content_requiring_approval_is_withheld_when_rejected(env):
    from app.main import app

    c = TestClient(app)
    org, pid = _signup(c)
    b = f"/api/v1/projects/{pid}/workflows"
    env["answer"]["fn"] = lambda i, s, u: "# Draft\n\nHello world."
    graph = {"nodes": [n("start", "trigger"), n("draft", "content_generation", topic="t", require_approval=True),
                       n("send", "notification", subject="s", message="{{nodes.draft.content}}")],
             "edges": [e("start", "draft"), e("draft", "send")]}
    _, rid = publish_and_run(c, b, graph)
    assert drive(rid) == "waiting_approval"
    aid = c.get(f"{b}-approvals").json()["approvals"][0]["approval_id"]
    c.post(f"{b}-approvals/{aid}", json={"decision": "rejected", "note": "off-brand"})
    assert drive(rid) == "succeeded"
    st = {k: v["status"] for k, v in c.get(f"{b}-runs/{rid}").json()["nodes"].items()}
    assert st["draft"] == "rejected" and st["send"] == "skipped"
    assert len(env["calls"]) == 1  # the draft was not regenerated on resume


def test_pause_resume_cancel_and_resume_after_failure(env):
    from app.main import app

    c = TestClient(app)
    org, pid = _signup(c)
    b = f"/api/v1/projects/{pid}/workflows"
    graph = {"nodes": [n("start", "trigger"), n("x", "data_source", tool="brand_facts", args={})], "edges": [e("start", "x")]}
    _, rid = publish_and_run(c, b, graph)
    assert c.post(f"{b}-runs/{rid}/pause").json()["status"] == "paused"
    assert drive(rid) == "locked"  # a paused run is not executed
    assert c.post(f"{b}-runs/{rid}/resume").json()["status"] == "queued"
    assert drive(rid) == "succeeded"
    assert c.post(f"{b}-runs/{rid}/cancel").status_code == 422

    _, rid2 = publish_and_run(c, b, graph)
    d = c.post(f"{b}-runs/{rid2}/cancel").json()
    assert d["status"] == "cancelled" and all(v["status"] == "cancelled" for v in d["nodes"].values())

    env["answer"]["fn"] = lambda i, s, u: (ValueError("boom") if i == 1 else json.dumps({"final": "ok"}))
    g2 = {"nodes": [n("start", "trigger"), n("facts", "data_source", tool="brand_facts", args={}), n("a", "ai_agent", objective="o", max_steps=0, retry_max=0)],
          "edges": [e("start", "facts"), e("facts", "a")]}
    _, rid3 = publish_and_run(c, b, g2)
    assert drive(rid3) == "failed"
    facts_done = c.get(f"{b}-runs/{rid3}").json()["nodes"]["facts"]["finished_at"]
    assert c.post(f"{b}-runs/{rid3}/resume").json()["status"] == "queued"
    assert drive(rid3) == "succeeded"
    d3 = c.get(f"{b}-runs/{rid3}").json()
    assert d3["nodes"]["facts"]["finished_at"] == facts_done and d3["resume_count"] == 1  # completed steps were not re-run


def test_test_runs_drafts_versions_status_and_templates(env):
    from app.main import app

    c = TestClient(app)
    org, pid = _signup(c)
    b = f"/api/v1/projects/{pid}/workflows"
    wf = c.post(b, json={"template_key": "weekly_ai_visibility_brief"}).json()
    wid = wf["workflow_id"]
    assert wf["name"] == "Weekly AI Visibility Brief" and wf["status"] == "draft" and wf["has_unpublished_changes"]
    assert c.post(f"{b}/{wid}/runs", json={}).status_code == 422  # not published
    test = c.post(f"{b}/{wid}/runs", json={"test": True}).json()
    assert test["is_test"] == 1 and test["version"] == 0
    pub = c.post(f"{b}/{wid}/publish", json={}).json()
    assert pub["status"] == "active" and pub["published_version"] == 1 and not pub["has_unpublished_changes"] and pub["next_fire_at"]
    g = pub["graph"]
    g["nodes"][0]["config"]["time"] = "25:00"
    c.put(f"{b}/{wid}", json={"graph": g})
    bad = c.post(f"{b}/{wid}/publish", json={})
    assert bad.status_code == 422 and any(x["field"] == "time" for x in bad.json()["detail"]["errors"])
    assert c.get(f"{b}/{wid}").json()["has_unpublished_changes"] is True
    assert c.post(f"{b}/{wid}/versions/1/restore").json()["has_unpublished_changes"] is False
    assert c.post(f"{b}/{wid}/status", json={"status": "paused"}).json()["status"] == "paused"
    t = c.post(f"{b}/{wid}/save-as-template", json={"name": "Our brief"}).status_code
    assert t == 201
    tpls = c.get(f"{b}/templates").json()["templates"]
    custom = [x for x in tpls if not x["builtin"]]
    assert len(tpls) == 7 and custom[0]["name"] == "Our brief"
    clone = c.post(b, json={"template_id": custom[0]["template_id"]}).json()
    assert clone["name"] == "Our brief" and len(clone["graph"]["nodes"]) == 6
    assert c.delete(f"{b}/templates/{custom[0]['template_id']}").json()["deleted"] is True
    sec = c.get(f"{b}/{wid}/signing-secret").json()["secret"]
    assert sec.startswith("whsec_") and c.get(f"{b}/{wid}/signing-secret").json()["secret"] == sec
    meta = c.get(f"{b}/meta").json()
    assert len(meta["node_types"]) == 16 and any(t["key"] == "keyword_overview" and t["external_cost"] for t in meta["tools"])


def test_schedules_fire_once_per_slot(env):
    from app.main import app

    c = TestClient(app)
    org, pid = _signup(c)
    b = f"/api/v1/projects/{pid}/workflows"
    graph = {"nodes": [n("s", "schedule", frequency="daily", time="08:00", timezone="UTC"), n("x", "data_source", tool="brand_facts", args={})],
             "edges": [e("s", "x")]}
    wid = c.post(b, json={"name": "Daily", "graph": graph}).json()["workflow_id"]
    c.post(f"{b}/{wid}/publish", json={})
    past = store.now(datetime.now(timezone.utc) - timedelta(minutes=1))
    store.update_workflow(org, pid, wid, next_fire_at=past)
    assert service.fire_schedules() == 1 and service.fire_schedules() == 0
    runs = c.get(f"{b}-runs", params={"workflow_id": wid}).json()["runs"]
    assert len(runs) == 1 and runs[0]["trigger_type"] == "schedule" and runs[0]["trigger"]["scheduled_for"] == past
    assert store.get_workflow(org, pid, wid)["next_fire_at"] > past


def test_events_prime_then_trigger_workflows_once(env):
    from app.main import app
    from app.workspace.store import get_registry

    c = TestClient(app)
    org, pid = _signup(c)
    b = f"/api/v1/projects/{pid}/workflows"
    get_registry().set_competitors(org, pid, [{"hostname": "rival.com", "name": "Rival"}])
    graph = {"nodes": [n("t", "trigger", mode="event", event="new_competitor"),
                       n("say", "notification", subject="New competitor {{trigger.payload.competitor.name}}", message="m")],
             "edges": [e("t", "say")]}
    wid = c.post(b, json={"name": "Watch", "graph": graph}).json()["workflow_id"]
    assert c.post(f"{b}/{wid}/publish", json={}).json()["trigger_event"] == "new_competitor"
    first = c.post(f"{b}-events/detect").json()
    assert first["detectors"]["new_competitor"]["primed_now"] is True and first["runs_started"] == 0  # existing competitor is history
    get_registry().set_competitors(org, pid, [{"hostname": "rival.com", "name": "Rival"}, {"hostname": "upstart.io", "name": "Upstart"}])
    second = c.post(f"{b}-events/detect").json()
    assert second["detectors"]["new_competitor"]["new"] == 1 and second["runs_started"] == 1
    assert c.post(f"{b}-events/detect").json()["runs_started"] == 0  # deduplicated
    run = c.get(f"{b}-runs").json()["runs"][0]
    assert run["trigger_type"] == "event" and run["trigger"]["payload"]["competitor"]["hostname"] == "upstart.io"
    assert drive(run["run_id"]) == "succeeded"
    assert c.get(f"{b}-inbox").json()["notifications"][0]["subject"] == "New competitor Upstart"
    t = c.post(f"{b}-events/test", json={"event_type": "new_competitor", "payload": {"competitor": {"name": "Demo"}}}).json()
    assert t["runs_started"] == 1
    ev = c.get(f"{b}-events").json()
    assert ev["detectors"]["new_competitor"]["listening"] is True and ev["detectors"]["citation_lost"]["listening"] is False
    assert {x["source"].split(":")[0] for x in ev["events"]} == {"detector", "test"}
    # pausing the workflow stops automatic starts
    c.post(f"{b}/{wid}/status", json={"status": "paused"})
    c.post(f"{b}-events/test", json={"event_type": "new_competitor", "payload": {}})
    assert len(c.get(f"{b}-runs").json()["runs"]) == 2


def test_detectors_report_unavailable_sources_without_failing(env, monkeypatch):
    project = {"project_id": "p", "primary_domain": "acmecrm.io"}

    def boom(org, project):
        raise RuntimeError("no data source")

    monkeypatch.setitem(events.DETECTORS, "crawl_error", (boom, 0))
    res = events.detect("org_x", project, {"crawl_error"})
    assert res["crawl_error"]["status"] == "unavailable"
