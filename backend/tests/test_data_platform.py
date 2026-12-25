"""Shared platform services: the AI execution ledger (attribution, actual vs estimated cost, budgets), the durable queue
(backoff, cancellation of running jobs, dead-letter retry, quotas, idempotency, cost per job), the unified executions view,
distributed locks, evidence classification and provenance tracing, data-health checks, the entity catalogue and the API."""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from test_bi import API, NOW, _signup, seed_project

from app.data_platform import ai_ledger, classification as C, entities, evidence, executions, integrity, store
from app.workers.queue import DurableJobQueue


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    import app.db.enterprise_intelligence_schema as eis

    monkeypatch.setattr(eis, "get_enterprise_db_path", lambda db_path=None: db_path or str(tmp_path / "enterprise.db"))
    q = DurableJobQueue(db_path=str(tmp_path / "jobs.db"), poll_interval=0.05)
    q.cancel_check_seconds = 0.05
    import app.workers.queue as qmod

    monkeypatch.setattr(qmod, "task_queue", q)
    return SimpleNamespace(path=tmp_path, queue=q)


def run(coro):
    return asyncio.run(coro)


def _calls(org):
    return store.select("SELECT * FROM dp_ai_calls WHERE org_id=? ORDER BY created_at", (org,))


# ------------------------------------------------------------------------------ AI ledger
class _Fake:
    """The real LLMClient entry point (budget check + ledger) over a fake provider call."""

    def __init__(self, resp=None, exc=None):
        from app.core.inference.llm_client import LLMClient

        self.resp, self.exc, self.n = resp, exc, 0
        self.client = LLMClient.__new__(LLMClient)
        self.client.provider = "openai"

        async def impl(*args, **kw):
            self.n += 1
            if self.exc:
                raise self.exc
            return dict(self.resp)

        self.client._generate_chat_completion_impl = impl

    async def _generate_chat_completion(self, **kw):
        return await self.client.generate_chat_completion(model="m", system_prompt="s", **kw)


def _router(fake):
    return fake


def test_every_router_call_is_recorded_with_attribution_and_cost_basis(env):
    billed = _router(_Fake({"content": "x", "provider": "openrouter", "model": "m-1", "input_tokens": 1000, "output_tokens": 500,
                                  "provider_cost_usd": 0.0123}))
    unknown = _router(_Fake({"content": "x", "provider": "nobody", "model": "unknown-model-zz", "input_tokens": 10, "output_tokens": 5}))
    with ai_ledger.ai_context("org_a", feature="workflows", project_id="p1", workflow_id="wf1", execution_id="run1"):
        run(billed._generate_chat_completion(user_prompt="hi"))
        with ai_ledger.ai_context(feature="bi_analyst"):  # inner feature overrides, org/execution inherited
            run(unknown._generate_chat_completion(user_prompt="hi"))
    failing = _router(_Fake(exc=RuntimeError("provider down")))
    with ai_ledger.ai_context("org_a", feature="content_studio"), pytest.raises(RuntimeError):
        run(failing._generate_chat_completion(user_prompt="hi"))
    rows = _calls("org_a")
    assert [r["feature"] for r in rows] == ["workflows", "bi_analyst", "content_studio"]
    a, b, c = rows
    assert (a["cost_usd"], a["cost_basis"], a["workflow_id"], a["execution_id"], a["input_tokens"]) == (0.0123, "provider_billed", "wf1", "run1", 1000)
    assert c["model"] == "m" and c["provider"] == "openai"
    # an unknown model is not priced at zero: the cost stays empty and the basis says why
    assert b["cost_usd"] is None and b["cost_basis"] == "unpriced" and b["execution_id"] == "run1"
    assert c["status"] == "error" and "provider down" in c["error"]
    s = ai_ledger.summary("org_a")
    assert s["totals"]["calls"] == 3 and s["totals"]["unpriced"] == 2 and s["totals"]["errors"] == 1
    assert s["totals"]["actual_usd"] == pytest.approx(0.0123)
    assert {f["key"] for f in s["by_feature"]} == {"workflows", "bi_analyst", "content_studio"}
    assert s["by_workflow"][0]["key"] == "wf1" and s["by_execution"][0]["key"] == "run1"
    assert _calls("org_b") == []  # tenant isolation


def test_tenant_context_attributes_calls_without_explicit_org(env):
    from app.core.inference.llm_client import use_tenant_context

    r = _router(_Fake({"content": "x", "provider": "openai", "model": "gpt-4o-mini", "input_tokens": 1000, "output_tokens": 1000}))
    with use_tenant_context("org_t"):
        run(r._generate_chat_completion(user_prompt="hi"))
    run(r._generate_chat_completion(user_prompt="hi"))
    row = _calls("org_t")[0]
    assert row["feature"] == "unattributed" and row["cost_basis"] in ("list_price", "operator_rate") and row["cost_usd"] > 0
    assert len(_calls(ai_ledger.PLATFORM)) == 1  # nothing goes uncounted


def test_ai_budget_blocks_calls_before_they_are_made(env):
    executions.set_budget("org_b", "admin", scope="ai", feature="content_studio", period="day", limit_calls=1)
    client = _Fake({"content": "x", "provider": "openrouter", "model": "m", "input_tokens": 1, "output_tokens": 1, "provider_cost_usd": 0.02})
    r = _router(client)
    with ai_ledger.ai_context("org_b", feature="content_studio"):
        run(r._generate_chat_completion(user_prompt="1"))  # under the limit when it starts
        with pytest.raises(ai_ledger.BudgetExceeded, match="AI call limit for GEO Content Studio"):
            run(r._generate_chat_completion(user_prompt="2"))
    assert client.n == 1
    with ai_ledger.ai_context("org_b", feature="workflows"):  # other features are not limited by it
        run(r._generate_chat_completion(user_prompt="3"))
    st = {b["feature"]: b for b in ai_ledger.budget_status("org_b")}["content_studio"]
    assert st["state"] == "exceeded" and st["spent_usd"] == pytest.approx(0.02)
    executions.set_budget("org_b", "admin", scope="ai", feature="content_studio", period="day", limit_calls=1, enforcement="warn")
    with ai_ledger.ai_context("org_b", feature="content_studio"):
        run(r._generate_chat_completion(user_prompt="4"))  # warn mode never blocks
    with pytest.raises(executions.ExecutionError):
        executions.set_budget("org_b", "admin", scope="ai", feature="nope", limit_calls=1)
    with pytest.raises(executions.ExecutionError):
        executions.set_budget("org_b", "admin", scope="ai", feature="*")  # no limit


def test_dollar_budgets_saved_before_are_no_longer_applied(env):
    from app.data_platform import store as dp

    with dp.conn() as c:
        c.execute("INSERT INTO dp_budgets (budget_id, org_id, scope, feature, period, limit_usd, enforcement, warn_at_pct, updated_by, updated_at) "
                  "VALUES ('bud_old','org_old','ai','*','month',0.0,'block',80,'x',?)", (dp.now(),))
    with ai_ledger.ai_context("org_old", feature="workflows"):
        ai_ledger.check_budget()
    assert ai_ledger.budget_status("org_old") == []


def test_engine_queries_are_recorded_and_unsent_ones_cost_nothing(env):
    from app.geo.adapters.base import BaseGeoEngineAdapter, EngineRawResponse

    class Fake(BaseGeoEngineAdapter):
        engine_id, display_name, default_model = "fakeengine", "Fake", "fake-1"

        async def execute_query(self, prompt, locale="en-US", client=None):
            if not self.api_key:
                return EngineRawResponse(engine_id=self.engine_id, engine_name="Fake", model_version="", raw_content="", error="No API key")
            return EngineRawResponse(engine_id=self.engine_id, engine_name="Fake", model_version="fake-1-0601", raw_content="answer",
                                     status_code=200, is_live=True, prompt_tokens=100, completion_tokens=50,
                                     estimated_cost_usd=self.estimate_cost_usd(100, 50))

    with ai_ledger.ai_context("org_e", feature="ai_visibility", project_id="p", execution_id="avrun"):
        r = run(Fake(api_key="k").execute_query("best crm"))
        run(Fake(api_key="").execute_query("best crm"))
    assert r.query == "best crm"
    ok, unsent = _calls("org_e")
    assert ok["source"] == "ai_engine" and ok["model"] == "fake-1-0601" and ok["cost_basis"] == "adapter_estimate"
    assert ok["cost_usd"] == pytest.approx(0.00025) and ok["execution_id"] == "avrun"
    assert unsent["status"] == "not_sent" and unsent["requests"] == 0 and unsent["cost_usd"] == 0


# ------------------------------------------------------------------------------ durable queue
def test_retry_backoff_is_honoured_and_dead_letters_can_be_retried(env):
    q = env.queue
    calls = []

    async def flaky(payload):
        calls.append(payload)
        raise ValueError("boom")

    q.register_handler("t.flaky", flaky)
    jid = q.enqueue_job("t.flaky", {"n": 1}, org_id="org_q", max_attempts=2)
    assert run(q.process_one())["status"] == "queued"
    assert q.claim_next_job() is None  # backoff: not claimable until next_retry_at
    q._write("UPDATE background_jobs SET next_retry_at = :t WHERE job_id = :j",
             {"t": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), "j": jid})
    assert run(q.process_one())["status"] == "failed"
    assert [j["job_id"] for j in q.list_jobs(org_id="org_q", status="dead_letter")] == [jid]
    ex = executions.list_executions("org_q", status="dead_letter")
    assert ex["dead_letter"] == 1 and ex["items"][0]["can_retry"] and "boom" in ex["items"][0]["error"]
    with pytest.raises(executions.ExecutionError):
        executions.retry("org_other", "job", jid, "x")  # another tenant cannot touch it
    executions.retry("org_q", "job", jid, "ops@x")
    j = q.get_job(jid)
    assert j["status"] == "queued" and j["attempts"] == 0
    assert len(calls) == 2


def test_running_jobs_can_be_cancelled_and_cost_is_attributed_to_the_job(env):
    q = env.queue
    started = []

    async def slow(payload):
        started.append(ai_ledger.current())
        ai_ledger.record(source="model_router", provider="openrouter", model="m", provider_cost_usd=0.5)
        await asyncio.sleep(30)

    q.register_handler("audit.execute", slow)
    jid = q.enqueue_job("audit.execute", {}, org_id="org_c", analysis_id="an_1")

    async def scenario():
        task = asyncio.ensure_future(q.process_one())
        while not started:
            await asyncio.sleep(0.01)
        assert executions.cancel("org_c", "job", jid, "ops@x")["state"] == "cancelling"
        return await asyncio.wait_for(task, 5)

    assert run(scenario())["status"] == "cancelled"
    assert started[0]["org_id"] == "org_c" and started[0]["execution_id"] == jid and started[0]["feature"] == "audit"
    item = executions.list_executions("org_c")["items"][0]
    assert item["status"] == "cancelled" and item["ai"]["cost_usd"] == 0.5 and item["feature"] == "site_audit"
    with pytest.raises(executions.ExecutionError):
        executions.cancel("org_c", "job", jid, "ops@x")  # already finished


def test_job_quotas_and_idempotency(env):
    q = env.queue
    executions.set_budget("org_j", "admin", scope="jobs", feature="site_audit", max_concurrent=1)
    q.enqueue_job("audit.execute", {}, org_id="org_j", idempotency_key="k1")
    assert q.enqueue_job("audit.execute", {}, org_id="org_j", idempotency_key="k1")  # same key: the existing job, no quota hit
    with pytest.raises(executions.QuotaExceeded):
        q.enqueue_job("crawl.execute", {}, org_id="org_j")  # same feature
    q.enqueue_job("report.generate", {}, org_id="org_j")  # other feature unaffected
    q.enqueue_job("audit.execute", {}, org_id="org_other")  # other tenant unaffected
    executions.set_budget("org_j", "admin", scope="jobs", feature="*", period="day", limit_jobs=2)
    with pytest.raises(executions.QuotaExceeded, match="day job quota"):
        q.enqueue_job("report.generate", {}, org_id="org_j")


def test_distributed_lock(env):
    assert executions.acquire_lock("x", "w1", 60)
    assert not executions.acquire_lock("x", "w2", 60)
    assert executions.acquire_lock("x", "w1", 60)  # renew
    with store.conn() as c:
        c.execute("UPDATE dp_locks SET expires_at=? WHERE name='x'", ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(timespec="seconds"),))
    assert executions.acquire_lock("x", "w2", 60)  # expired lock is taken over
    with executions.locked("y", "w1") as got:
        assert got
        with executions.locked("y", "w2") as got2:
            assert not got2
    assert executions.acquire_lock("y", "w2")


def test_unified_executions_cover_ai_visibility_and_integration_runs(env):
    from app.ai_visibility import store as aiv
    from app.enterprise_integrations import store as ig

    p = seed_project("org_u")
    rid = aiv.start_run("org_u", p["project_id"], "manual", 3)
    aiv.finish_run(rid, {"SUCCESS": 2, "FAILED": 1}, "PARTIAL", "2 of 3")
    with ai_ledger.ai_context("org_u", feature="ai_visibility", execution_id=rid):
        ai_ledger.record(source="ai_engine", provider="perplexity", model="sonar", estimated_cost_usd=0.01)
    with ig.conn() as c:
        c.execute("INSERT INTO ig_connections (connection_id, org_id, provider, label, auth_type, status, stage, created_by, created_at, updated_at) "
                  "VALUES ('c1','org_u','hubspot','HubSpot','oauth2','OPERATIONAL','ready','t',?,?)", (NOW.isoformat(), NOW.isoformat()))
        c.execute("INSERT INTO ig_sync_runs (run_id, connection_id, org_id, kind, trigger, status, started_at, finished_at) "
                  "VALUES ('s1','c1','org_u','full','manual','succeeded',?,?)", (NOW.isoformat(), NOW.isoformat()))
    res = executions.list_executions("org_u")
    by = {i["source"]: i for i in res["items"]}
    assert by["ai_visibility"]["status"] == "partial" and by["ai_visibility"]["ai"]["calls"] == 1
    assert by["integration"]["status"] == "succeeded" and "hubspot" in by["integration"]["label"]
    assert not res["unavailable_sources"]
    assert executions.list_executions("org_nobody")["items"] == []
    with pytest.raises(executions.ExecutionError):
        executions.cancel("org_u", "ai_visibility", rid, "x")


# ------------------------------------------------------------------------------ evidence
def test_classification_vocabulary_and_rules():
    assert C.normalize("OBSERVED") == C.MEASURED and C.normalize("MODEL_INFERRED") == C.ESTIMATED
    assert C.normalize("PROVIDER_LICENSED") == C.EXTERNAL and C.normalize("whatever") is None
    assert not C.is_measurement(C.ESTIMATED) and C.is_measurement(C.MEASURED)
    assert C.validate({"classification": C.MEASURED}) == ["A measurement must carry its collection time.",
                                                          "A measurement must reference the original evidence."]
    assert "A model inference cannot be classified as a measurement." in C.validate(
        {"classification": C.MEASURED, "collected_at": "x", "reference": "y", "method_kind": "model"})
    assert C.validate({"classification": C.EXTERNAL}) == ["An external value must name its provider."]
    assert C.validate({"classification": C.DERIVED, "state": "not_collected", "value": 0})
    assert C.validate({"classification": C.RAW, "collected_at": "x", "reference": "y", "synthetic": True})


def _seed_evidence(org):
    from app.ai_visibility import store as aiv
    from app.brand_vault import store as bv

    p = seed_project(org)
    obs = aiv_obs = store.select("SELECT observation_id, status FROM ai_visibility_observations WHERE org_id=? ORDER BY observed_at DESC", (org,))
    ok = next(o["observation_id"] for o in aiv_obs if o["status"] == "SUCCESS")
    with aiv.connect() as c:
        # the shared BI fixture stores 0 flags on failed answers; production stores NULL (missing is not a negative)
        c.execute("UPDATE ai_visibility_observations SET brand_mentioned=NULL, brand_recommended=NULL, brand_cited=NULL "
                  "WHERE org_id=? AND status<>'SUCCESS'", (org,))
        failed = uuid.uuid4().hex
        c.execute("INSERT INTO ai_visibility_observations (observation_id, org_id, project_id, run_id, prompt_id, prompt_version, prompt_text, category, "
                  "engine_key, status, error, attempts, location_key, geo_status, raw_content, observed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (failed, org, p["project_id"], "run", "pr", 1, "best crm", "commercial", "gemini", "FAILED", "HTTP 503", 3, "US||en",
                   "NOT_CONTROLLED", "", NOW.isoformat()))
    with bv.connect() as c:
        c.execute("INSERT INTO brand_claims (claim_id, lineage_id, version, org_id, project_id, category, subject, statement, status, source_type, "
                  "created_by, created_at, approved_by, approved_at) VALUES ('cl1','lin1',1,?,?,'pricing','price','Starter costs $29','approved','document',"
                  "'owner@x.io',?,'owner@x.io',?)", (org, p["project_id"], NOW.isoformat(), NOW.isoformat()))
        c.execute("INSERT INTO brand_claim_evidence (evidence_id, claim_id, org_id, project_id, kind, url, quote, added_by, added_at) "
                  "VALUES ('ev1','cl1',?,?,'url','https://acmecrm.io/pricing','Starter $29/month','owner@x.io',?)", (org, p["project_id"], NOW.isoformat()))
        c.execute("INSERT INTO brand_factchecks (result_id, org_id, project_id, observation_id, engine_key, location_key, observed_at, prompt_text, "
                  "statement, status, claim_ids_json, explanation, confidence, method, registry_hash, created_at) VALUES "
                  "('fc1',?,?,?,'chatgpt','US||en',?,'x','Starter costs $49','CONTRADICTED','[\"cl1\"]','Price differs',0.9,'deterministic_value_match',"
                  "'abcdef1234567890',?)", (org, p["project_id"], ok, NOW.isoformat(), NOW.isoformat()))
    return p, ok, failed, obs


def test_provenance_trace_from_verdict_to_original_answer_and_customer_truth(env):
    p, ok, failed, _ = _seed_evidence("org_ev")
    fc = evidence.trace("org_ev", "factcheck", "fc1")
    assert fc["classification"] == C.DERIVED and fc["confidence"] == 0.9 and fc["validation"] == []
    assert {(lk["kind"], lk["id"]) for lk in fc["links"]} == {("ai_observation", ok), ("brand_claim", "cl1")}
    assert all(lk["traceable"] for lk in fc["links"]) and fc["processing_version"].startswith("brand-registry abcdef")
    obs = evidence.trace("org_ev", "ai_observation", ok)
    assert obs["classification"] == C.RAW and obs["supporting_content"] == "answer" and obs["supporting_content_sha256"]
    assert obs["reference"] == f"ai_visibility_observations/{ok}" and obs["tenant"]["org_id"] == "org_ev" and obs["validation"] == []
    cite = next(lk for lk in obs["links"] if lk["kind"] == "ai_citation")
    ct = evidence.trace("org_ev", "ai_citation", cite["id"])
    assert ct["classification"] == C.MEASURED and ct["links"][0]["id"] == ok
    claim = evidence.trace("org_ev", "brand_claim", "cl1")
    assert claim["classification"] == C.CUSTOMER_SUPPLIED and claim["fields"]["evidence"][0]["quote"] == "Starter $29/month"
    # a failed collection is "not collected", never a negative
    f = evidence.trace("org_ev", "ai_observation", failed)
    assert f["state"] == "not_collected" and f["value"] is None and "not evidence that the brand is absent" in f["methodology"]
    chain = evidence.chain("org_ev", "factcheck", "fc1")
    assert [e["kind"] for e in chain] == ["factcheck", "ai_observation"]
    # tenant isolation: another organisation sees nothing
    with pytest.raises(evidence.NotFound):
        evidence.trace("org_x", "factcheck", "fc1")
    with pytest.raises(evidence.NotFound):
        evidence.trace("org_x", "ai_observation", ok)


def test_metric_and_execution_traces(env):
    m = evidence.trace("org_m", "bi_metric", "ai_visibility_pct")
    assert m["classification"] == C.DERIVED and m["fields"]["underlying_classification"] == C.MEASURED and m["state"] == "definition"
    with ai_ledger.ai_context("org_m", feature="workflows", execution_id="r9"):
        ai_ledger.record(source="model_router", provider="openai", model="gpt-4o-mini", input_tokens=100, output_tokens=100)
    ex = evidence.trace("org_m", "ai_execution", "r9")
    assert ex["classification"] == C.ESTIMATED  # rate-card price, not a provider bill
    with pytest.raises(evidence.NotFound):
        evidence.trace("org_other", "ai_execution", "r9")
    assert evidence.recent("org_m", "ai_execution")[0]["id"] == "r9"


# ------------------------------------------------------------------------------ data health and entities
def test_data_health_flags_truth_and_consistency_problems(env):
    from app.ai_visibility import store as aiv
    from app.enterprise_integrations import store as ig

    org = "org_dh"
    p, ok, failed, _ = _seed_evidence(org)
    clean = {c["key"]: c for c in integrity.run(org)["checks"]}
    assert clean["missing_read_as_negative"]["status"] == "pass" and clean["orphan_citations"]["status"] == "pass"
    assert clean["fresh_ai_visibility"]["status"] == "pass"
    with aiv.connect() as c:
        c.execute("UPDATE ai_visibility_observations SET brand_mentioned=0 WHERE observation_id=?", (failed,))
        c.execute("INSERT INTO ai_visibility_citations (citation_id, org_id, project_id, observation_id, prompt_id, engine_key, location_key, observed_at, "
                  "url, canonical_url, canonical_status, domain, state, retrieval_state, ownership) VALUES ('orph',?,?,'gone','pr','x','US||en',?,"
                  "'https://a.io','https://a.io','normalized','a.io','cited','x','REVIEW')", (org, p["project_id"], "2999-01-01T00:00:00+00:00"))
    with ig.conn() as c:
        c.execute("INSERT INTO ig_connections (connection_id, org_id, provider, label, auth_type, status, stage, created_by, created_at, updated_at) "
                  "VALUES ('fake','org_dh','slack','Slack','oauth2','OPERATIONAL','ready','t',?,?)", (NOW.isoformat(), NOW.isoformat()))
    res = integrity.run(org)
    got = {c["key"]: c for c in res["checks"]}
    assert got["missing_read_as_negative"]["status"] == "fail" and got["missing_read_as_negative"]["samples"] == [failed]
    assert got["orphan_citations"]["samples"] == ["orph"] and got["timestamps_cit"]["status"] == "fail"
    assert got["operational_without_success"]["samples"] == ["fake"]
    assert res["status"] == "fail" and integrity.latest(org)["run_id"] == res["run_id"]
    other = {c["key"]: c for c in integrity.run("org_empty")["checks"]}
    assert other["fresh_ai_visibility"]["status"] == "not_applicable"
    assert integrity.canonical_url("http://WWW.Acme.io/a/?utm_source=x&b=2#f") == {
        "input": "http://WWW.Acme.io/a/?utm_source=x&b=2#f", "canonical_url": "https://acme.io/a?b=2", "status": "normalized"}


def test_scheduled_data_health_runs_once_per_day(env):
    integrity.run("org_s")
    assert integrity.run_due() == 0
    with store.conn() as c:
        c.execute("UPDATE dp_integrity_runs SET started_at='2000-01-01T00:00:00+00:00'")
    assert integrity.run_due() == 1 and integrity.run_due() == 0


def test_entity_catalogue_covers_the_unified_model_with_live_counts(env):
    seed_project("org_en")
    ov = {e["key"]: e for e in entities.overview("org_en")}
    for k in ("organisation", "brand", "domain", "prompt", "ai_engine", "ai_response", "citation", "source", "product", "website_page",
              "evidence", "workflow", "integration", "execution", "report"):
        assert k in ov and ov[k]["history"] and ov[k]["identity"]
    assert ov["ai_response"]["count"] >= 5 and ov["ai_response"]["history"] == "append_only"
    assert ov["prompt"]["count"] == 2 and ov["citation"]["count"] > 0
    assert entities.overview("org_none")[6]["count"] == 0


# ------------------------------------------------------------------------------ API
def test_platform_api_is_tenant_scoped_and_permissioned(env):
    c, org = _signup("Platform")
    with ai_ledger.ai_context(org, feature="content_studio", execution_id="e1"):
        ai_ledger.record(source="model_router", provider="openrouter", model="m", provider_cost_usd=0.25)
    with ai_ledger.ai_context("someone_else", feature="content_studio"):
        ai_ledger.record(source="model_router", provider="openrouter", model="m", provider_cost_usd=9)
    u = c.get(f"{API}/platform/ai-usage").json()
    assert u["totals"]["cost_usd"] == pytest.approx(0.25) and u["by_feature"][0]["label"] == "GEO Content Studio"
    r = c.put(f"{API}/platform/budgets", json={"scope": "ai", "feature": "content_studio", "period": "month", "limit_calls": 10})
    assert r.status_code == 200, r.text
    assert c.put(f"{API}/platform/budgets", json={"scope": "ai", "feature": "bogus", "limit_calls": 1}).status_code == 422
    b = c.get(f"{API}/platform/budgets").json()["budgets"][0]
    assert b["spent_usd"] == pytest.approx(0.25) and b["state"] == "ok"
    jid = env.queue.enqueue_job("report.generate", {}, org_id="someone_else")
    assert c.post(f"{API}/platform/executions/job/{jid}/cancel").status_code == 409  # not this org's job
    mine = env.queue.enqueue_job("report.generate", {}, org_id=org)
    ex = c.get(f"{API}/platform/executions").json()
    assert [i["id"] for i in ex["items"]] == [mine]
    assert c.post(f"{API}/platform/executions/job/{mine}/cancel").json()["state"] == "cancelled"
    assert c.post(f"{API}/platform/executions/job/{mine}/retry").json()["state"] == "queued"
    assert c.get(f"{API}/platform/evidence/classes").json()["classes"][0]["key"] == "RAW"
    assert c.get(f"{API}/platform/evidence/ai_execution/trace", params={"id": "e1"}).json()["value"] == 0.25
    assert c.get(f"{API}/platform/evidence/nope").status_code == 404
    h = c.post(f"{API}/platform/data-health/run").json()
    assert h["status"] in ("pass", "warn") and c.get(f"{API}/platform/data-health").json()["latest"]["run_id"] == h["run_id"]
    assert len(c.get(f"{API}/platform/entities").json()["entities"]) == 16
    assert c.delete(f"{API}/platform/budgets/{b['budget_id']}").json() == {"deleted": True}
    from fastapi.testclient import TestClient

    from app.main import app

    assert TestClient(app).get(f"{API}/platform/ai-usage").status_code in (401, 403)
    assert json.dumps(u)  # serialisable
