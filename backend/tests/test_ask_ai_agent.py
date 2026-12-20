"""Ask AI agent flow through the real API: options, connection prompts, confirmation, and starting audits."""
from __future__ import annotations

import json
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.ask_ai import agent, engine, loop, store
from app.core.config import settings

DOMAIN = "acme-agent.com"


@pytest.fixture
def env(monkeypatch):
    """A signed-in owner with a project. The audit worker is off: audits are queued, never crawled."""
    from app.main import app
    from app.workers.queue import task_queue

    queued = []
    monkeypatch.setattr(task_queue, "enqueue_job", lambda name, payload, **kw: queued.append(payload))

    async def _noop(*a, **k):
        return None

    monkeypatch.setattr(task_queue, "process_one", _noop)
    monkeypatch.setattr(settings, "ENFORCE_CREDITS", True)
    monkeypatch.setattr(agent, "_ai_ready", lambda: True)
    monkeypatch.setattr(engine, "ai_ready", lambda: False)  # rules only, unless a test scripts the model
    monkeypatch.setattr(type(settings), "llm_configuration_error", lambda self: None)

    client = TestClient(app)
    res = client.post("/api/v1/auth/signup", json={
        "full_name": "Agent Owner", "email": f"agent_{uuid.uuid4().hex[:10]}@example.com",
        "password": "OwnerPass1", "organization_name": f"Agent Org {uuid.uuid4().hex[:6]}"})
    assert res.status_code == 200, res.text
    user = client.get("/api/v1/auth/me").json()["user"]
    org = user.get("org_id") or user["organization"]["org_id"]
    pid = client.post("/api/v1/projects", json={"primary_domain": DOMAIN}).json()["project_id"]
    return client, org, pid, queued, monkeypatch


def _credits(monkeypatch, org, amount):
    from app.identity.store import get_store

    s = get_store()
    have = s.get_credit_balance(org)
    if amount > have:
        s.add_credits(org, amount - have, note="test")
    elif amount < have:
        s.debit_credits(org, have - amount, reference_id=f"test_{amount}", audit_tier="basic", pages_count=1)
    assert s.get_credit_balance(org) == amount


def _say(client, pid, message, action=None, session_id=None):
    res = client.post(f"/api/v1/projects/{pid}/ask-ai/chat",
                      json={"message": message, "action": action, "session_id": session_id})
    assert res.status_code == 200, res.text
    return res.json()


def _option(body, option_id):
    return next(o for o in body["agent"]["options"] if o["id"] == option_id)


def test_audit_request_to_running_audit_charges_once(env):
    client, org, pid, queued, mp = env
    _credits(mp, org, 200)

    asked = _say(client, pid, "aduit my website")
    assert asked["agent"]["kind"] == "choose_audit"
    assert {"quick", "full", "seo", "geo"} <= {o["id"] for o in asked["agent"]["options"]}

    quick = _option(asked, "quick")
    confirm = _say(client, pid, quick["label"], quick["action"], asked["session_id"])
    assert confirm["agent"]["kind"] == "confirm"
    assert (confirm["agent"]["required_credits"], confirm["agent"]["available_credits"]) == (10, 200)
    assert queued == []

    start = _option(confirm, "start")
    started = _say(client, pid, start["label"], start["action"], asked["session_id"])
    assert started["agent"]["kind"] == "audit_started"
    assert [q["analysis_id"] for q in queued] == started["agent"]["analysis_ids"]
    assert (queued[0]["audit_tier"], queued[0]["max_pages"]) == ("basic", 5)

    again = _say(client, pid, start["label"], start["action"], asked["session_id"])
    assert again["agent"]["kind"] == "blocked"
    assert len(queued) == 1

    from app.identity.store import get_store
    assert get_store().get_credit_balance(org) == 190

    # Reopening the conversation shows the same steps.
    saved = client.get(f"/api/v1/projects/{pid}/ask-ai/sessions/{asked['session_id']}").json()["messages"]
    kinds = [m["payload"]["agent"]["kind"] for m in saved if m["role"] == "assistant"]
    assert kinds == ["choose_audit", "confirm", "audit_started", "blocked"]


def test_missing_search_console_is_asked_and_flow_continues(env):
    client, org, pid, _queued, mp = env
    _credits(mp, org, 500)
    full = {"name": "configure_audit", "params": {"preset": "full"}}

    ask = _say(client, pid, "Full audit", full)["agent"]
    assert (ask["kind"], ask["provider"]) == ("connect", "google_search_console")
    assert ask["resume"] == full

    skipped = _say(client, pid, "Continue without it", _option({"agent": ask}, "skip")["action"])
    assert skipped["agent"]["kind"] == "confirm"

    mp.setattr(agent, "_linked", lambda org_id, provider: True)
    assert _say(client, pid, "Connected", ask["resume"])["agent"]["kind"] == "confirm"


def test_options_explain_what_the_account_cannot_start(env):
    client, org, pid, _queued, mp = env
    _credits(mp, org, 12)
    body = _say(client, pid, "run an audit")
    assert _option(body, "quick")["disabled_reason"] is None
    assert "130 credits; you have 12" in _option(body, "full")["disabled_reason"]
    assert _option(body, "credits")["href"] == "/billing"

    # Clicking it anyway (stale page) is refused, not confirmed.
    res = _say(client, pid, "Full audit", {"name": "configure_audit", "params": {"preset": "full", "skip_connect": "1"}})
    assert res["agent"]["kind"] == "blocked"

    mp.setattr(agent, "_ai_ready", lambda: False)
    assert "AI model" in _option(_say(client, pid, "run an audit"), "seo")["disabled_reason"]


def test_credits_spent_elsewhere_before_confirming_starts_nothing(env):
    client, org, pid, queued, mp = env
    _credits(mp, org, 20)
    confirm = _say(client, pid, "Quick scan", {"name": "configure_audit", "params": {"preset": "quick"}})
    _credits(mp, org, 3)
    res = _say(client, pid, "Start", _option(confirm, "start")["action"])
    assert res["agent"]["kind"] == "blocked"
    assert queued == []


def test_role_without_permission_cannot_start(env):
    client, _org, pid, queued, mp = env
    mp.setattr(agent, "_can", lambda user, perm: False)
    body = _say(client, pid, "audit my site")
    assert "role cannot start audits" in _option(body, "quick")["disabled_reason"]
    assert queued == []


def test_confirmation_is_single_use_scoped_and_expires(env, monkeypatch):
    args = ("org_a", "prj_a", "usr_a", "start_audit")
    cid = store.create_confirmation(*args, {"preset": "quick", "credits": 10})
    assert store.consume_confirmation("org_b", *args[1:], cid) is None
    assert store.consume_confirmation("org_a", "prj_a", "usr_b", "start_audit", cid) is None
    assert store.consume_confirmation(*args, cid) == {"preset": "quick", "credits": 10}
    assert store.consume_confirmation(*args, cid) is None

    old = store.create_confirmation(*args, {"preset": "quick", "credits": 10})
    monkeypatch.setattr(store, "CONFIRMATION_TTL", timedelta(seconds=-1))
    assert store.consume_confirmation(*args, old) is None


def test_tool_needing_a_connection_or_plan(env):
    client, _org, pid, _queued, mp = env
    mp.setattr(agent, "_linked", lambda org_id, provider: False)
    body = _say(client, pid, "open keyword research")["agent"]
    assert (body["kind"], body["provider"]) == ("connect", "dataforseo")
    assert body["resume"] == {"name": "open_tool", "params": {"tool": "keywords"}}

    import app.continuous_intelligence as ci
    mp.setattr(ci, "entitlement_for_org", lambda o: {"eligible": False, "reason": "needs a paid plan."})
    blocked = _say(client, pid, "schedule")["agent"]
    assert blocked["kind"] == "blocked"
    assert blocked["options"][0]["href"] == "/billing/plans"

    mp.setattr(agent, "_linked", lambda org_id, provider: True)
    ready = _say(client, pid, "open keyword research")["agent"]
    assert (ready["kind"], ready["options"][0]["href"]) == ("navigate", "/seo/keyword-research")


def test_other_website_is_not_audited_under_this_project(env):
    client, _org, pid, _queued, _mp = env
    body = _say(client, pid, "run an audit of other-brand.com")
    assert body["agent"]["kind"] == "blocked"
    assert "other-brand.com" in body["answer_markdown"]


@pytest.mark.parametrize("message,tool", [
    ("audit my website", "run_audit"),
    ("Can you audit acme.com", "run_audit"),
    ("check my website", "run_audit"),
    ("start a new SEO audit", "run_audit"),
    ("is my audit finished?", "audit_status"),
    ("how many credits do I have", "plan_status"),
    ("hello", "menu"),
    ("what can you do", "menu"),
    ("connect google search console", "connect"),
    ("show my reports", "reports"),
])
def test_detects_requests(message, tool):
    assert agent.detect(message)["tool"] == tool


@pytest.mark.parametrize("message", [
    "Explain our latest audit in simple terms",
    "Create an executive KPI, analytics & summary dashboard",
    "What's working well vs. what's failing right now?",
    "Build a 30/60/90-day remediation plan for our top risks",
    "Why did our score drop since the last audit?",
    "What should I fix first, in simple terms?",
])
def test_questions_are_answered_not_turned_into_actions(message):
    assert agent.detect(message) is None


# ---------------------------------------------------------------- the AI loop

def _script(mp, *replies):
    """Run the real loop with a scripted model; returns the prompts the model was given."""
    seen = []
    queue = list(replies)

    async def model(system, user):
        seen.append(user)
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)

    real = loop.investigate

    async def investigate(*args, **kw):
        return await real(*args, **kw, ask_model=model)

    mp.setattr(engine, "ai_ready", lambda: True)
    mp.setattr(loop, "investigate", investigate)
    return seen


def test_agent_checks_first_then_offers_options_with_real_prices(env):
    client, org, pid, queued, mp = env
    _credits(mp, org, 50)
    seen = _script(
        mp,
        {"checks": [{"name": "account"}, {"name": "audits"}]},
        {"answer": "You have never audited this site, so start small.",
         "options": [{"do": "audit", "preset": "full", "label": "Audit everything", "why": "Covers all areas."},
                     {"do": "audit", "preset": "quick", "label": "Start with a quick scan", "why": "Cheapest first look."},
                     {"do": "connect", "provider": "google_search_console", "label": "Add Google data"}],
         "follow_ups": ["What does a quick scan check?"]},
    )
    body = _say(client, pid, "my sales are down, help")
    assert body["mode"] == "ai"
    assert '"credits": 50' in seen[1] and "audits_newest_first" in seen[1]
    assert [s["stage"] for s in body["execution_steps"]][-2:] == [
        "Checked your plan, credits and connected tools", "Looked at your audits"]
    full, quick, connect, credits = body["agent"]["options"]
    assert "130 credits; you have 50" in full["disabled_reason"]
    assert quick["style"] == "primary" and "10 credits" in quick["description"]
    assert connect["action"] == {"name": "connect", "params": {"provider": "google_search_console"}}
    assert credits["href"] == "/billing"
    assert queued == []

    # The option the AI wrote still goes through confirmation.
    assert _say(client, pid, quick["label"], quick["action"])["agent"]["kind"] == "confirm"


def test_agent_options_are_limited_to_known_actions(env):
    client, _org, pid, queued, mp = env
    _script(mp, {"answer": "All of that is done.", "options": [
        {"do": "start_audit", "confirm_id": "x", "label": "Skip confirmation"},
        {"do": "audit", "preset": "enterprise_unlimited", "label": "Free"},
        {"do": "open", "page": "https://evil.example", "label": "Click"},
        {"do": "connect", "provider": "nope", "label": "Connect"},
        "junk",
    ]})
    body = _say(client, pid, "do it")
    assert body["agent"] is None
    assert queued == []


def test_prices_written_by_the_ai_are_never_shown(env):
    client, org, pid, _queued, mp = env
    _credits(mp, org, 200)
    _script(mp, {"answer": "Here is what I suggest.", "options": [
        {"do": "connect", "provider": "google_search_console", "label": "Connect Google", "why": "Adds 50 credits."},
        {"do": "audit", "preset": "quick", "label": "Quick scan (2 credits)", "why": "It is free today!"},
    ]})
    connect, quick = _say(client, pid, "help")["agent"]["options"]
    assert connect["description"] == ""
    assert quick["label"] == "Quick scan"
    assert quick["description"] == "Up to 5 pages, 10 credits."


def test_first_prompt_already_has_the_account_and_no_dead_options_are_offered(env):
    client, org, pid, _queued, mp = env
    _credits(mp, org, 60)
    seen = _script(mp, {"answer": "A full audit fits best.", "options": [
        {"do": "audit", "preset": "full", "label": "Full audit"}, {"do": "audit_status", "label": "See running audit"}]})
    body = _say(client, pid, "audit my website")
    assert '"credits": 60' in seen[0] and "audits_newest_first" in seen[0]
    assert [s["stage"] for s in body["execution_steps"]] == [
        "Checked your plan, credits and connected tools", "Looked at your audits"]
    full, quick = body["agent"]["options"][:2]
    assert full["disabled_reason"] and not quick["disabled_reason"] and quick["style"] == "primary"
    assert all(o["label"] != "See running audit" for o in body["agent"]["options"])


def test_finished_audit_is_seen_and_its_findings_reach_the_model(env):
    """Audits live in the audit store, not the project registry; Ask AI used to see none of them."""
    from app.orchestration.orchestrator import orchestrator

    client, org, pid, queued, mp = env
    _credits(mp, org, 200)
    asked = _say(client, pid, "audit my website")
    confirm = _say(client, pid, "Quick scan", _option(asked, "quick")["action"])
    _say(client, pid, "Start audit", next(o for o in confirm["agent"]["options"] if o["label"] == "Start audit")["action"])
    run = orchestrator.repository.list_run_summaries(org, project_id=pid)[0]["analysis_id"]
    report = json.dumps({"findings": [{"finding_id": "F1", "title": "Checkout button is broken", "severity": "HIGH"}]})
    with orchestrator.repository._get_conn() as conn:
        conn.execute("UPDATE audits SET status='completed', raw_report_json=? WHERE analysis_id=?", (report, run))
        conn.commit()

    seen = _script(mp, {"answer": "Fix the checkout button first."})
    body = _say(client, pid, "what should I fix first?")
    assert "Checkout button is broken" in seen[0] and run in seen[0]
    assert "Went through the audit findings" in [s["stage"] for s in body["execution_steps"]]


def test_placeholder_answer_is_asked_again(env):
    client, _org, pid, _queued, mp = env
    seen = _script(mp, {"answer": "markdown"}, {"answer": "Your site has not been audited yet."})
    assert _say(client, pid, "how is my site?")["answer_markdown"] == "Your site has not been audited yet."
    assert "Write the real reply" in seen[1]


def test_agent_remembers_the_conversation_and_page(env):
    client, _org, pid, _queued, mp = env
    seen = _script(mp, {"answer": "Which page do you mean?"}, {"answer": "Got it, the pricing page."})
    first = _say(client, pid, "this page is slow")
    res = client.post(f"/api/v1/projects/{pid}/ask-ai/chat", json={
        "message": "the pricing one", "session_id": first["session_id"], "page_path": "/seo/pages"})
    assert res.json()["answer_markdown"] == "Got it, the pricing page."
    assert "this page is slow" in seen[1] and "Which page do you mean?" in seen[1] and "/seo/pages" in seen[1]


@pytest.mark.parametrize("replies", [
    [RuntimeError("provider down")],
    ["not json"] * loop.MAX_STEPS,
    [{"checks": [{"name": "account"}]}] * loop.MAX_STEPS,
])
def test_falls_back_honestly_when_the_model_fails(env, replies):
    client, _org, pid, _queued, mp = env
    _script(mp, *replies)
    body = _say(client, pid, "audit my website")
    assert body["mode"] == "deterministic"
    assert body["agent"]["kind"] == "choose_audit"
    assert "AI model is not available" in body["answer_markdown"]


def test_live_page_check_stays_on_the_project_site(env):
    from types import SimpleNamespace

    project = {"project_id": "p", "name": "A", "primary_domain": DOMAIN, "domains": []}
    checks = loop.Checks(SimpleNamespace(org_id="o", project=project))
    assert "own website" in checks.live_page("https://evil.example/")["error"]
    assert "own website" in checks.live_page("http://93.184.216.34/")["error"]
    assert "own website" in checks.live_page(f"https://{DOMAIN}@evil.example/")["error"]


def test_a_failing_check_is_reported_as_unknown(env):
    class Broken:
        def account(self):
            raise RuntimeError("secret detail")

    out = loop._run_check(Broken(), "account", {})
    assert "unknown" in out["error"] and "secret detail" not in out["error"]


def test_confirmation_in_chat_is_the_only_ask_ai_way_to_start_a_paid_audit(env):
    """A second approve route once charged on its own and again in start_analysis."""
    from app.identity.store import get_store

    client, org, pid, queued, mp = env
    _credits(mp, org, 200)
    res = client.post(f"/api/v1/projects/{pid}/ask-ai/executions/approve",
                      json={"tier_id": "basic", "pages": 5, "idempotency_key": "key-1234"})
    assert res.status_code in (404, 405)
    assert get_store().get_credit_balance(org) == 200 and not queued
