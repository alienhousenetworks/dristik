"""Closed loop: a fix is live only when served, and its outcome is a measured before/after on that page."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from app.connectors.base.models import ConnectorCredentials
from app.connectors.wordpress.client import WordPressClient
from app.connectors.wordpress.remediation import WordPressRemediation, seo_field_for
from app.domain.enums import Category, ConnectorType, PatchOperation
from app.domain.models import RemediationPatch
from app.monitoring import outcome_measurement as om
from app.monitoring.outcome_scheduler import OutcomeAttributionScheduler
from app.remediation.verifier import VerificationEngine, fix_present


def _patch(**kw):
    base = dict(patch_id="P1", finding_id="F1", title="Fix", category=Category.TECHNICAL_SEO,
                target_url="https://example.com/pricing/", after_snippet="x", explanation="e")
    base.update(kw)
    return RemediationPatch(**base)


# ---------------------------------------------------------------- measurement maths

def test_windows_are_equal_whole_weeks_and_respect_gsc_lag():
    pivot = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    w = om.measurement_windows(pivot, 30, today=date(2026, 12, 15))
    assert w["days"] == 28
    assert (w["post_end"] - w["post_start"]).days + 1 == (w["pre_end"] - w["pre_start"]).days + 1 == 28
    assert w["pre_end"] < pivot.date() < w["post_start"]


def test_window_too_short_raises_not_ready():
    pivot = datetime(2026, 12, 10, tzinfo=timezone.utc)
    with pytest.raises(om.WindowNotReady):
        om.measurement_windows(pivot, 14, today=date(2026, 12, 15))


def test_did_lift_discounts_sitewide_growth():
    # Page doubled, but the whole site also doubled: the fix gets no credit.
    lift = om.did_lift(100, 200, 10_000, 20_000)
    assert lift["net_lift"] == 0
    assert lift["significant"] is False
    # Page doubled while the site was flat: real, significant gain.
    lift = om.did_lift(100, 200, 10_000, 10_000)
    assert lift["net_lift"] == 100 and lift["significant"] is True
    assert om.verdict_for(lift, volume=5000, min_volume=50) == "IMPROVED"
    assert om.verdict_for(lift, volume=10, min_volume=50) == "INSUFFICIENT_DATA"


def test_absolute_url_rejects_repository_names():
    assert om.absolute_url("/pricing", "https://example.com") == "https://example.com/pricing"
    assert om.absolute_url("acme/web:pricing.tsx", "https://example.com") is None
    assert om.absolute_url("/x", None) is None


def test_measure_job_reports_search_lift_and_derived_value(monkeypatch):
    monkeypatch.setattr(om, "_analysis_context", lambda _id: {"website_url": "https://example.com", "project_id": None})
    monkeypatch.setattr(om, "_other_deployments_on_page", lambda *a, **k: [])

    def fake_gsc(org, url, windows):
        clicks = om.did_lift(100, 220, 10_000, 10_000)
        return {"state": "MEASURED", "clicks": clicks, "impressions": om.did_lift(2000, 4000, 1e5, 1e5),
                "verdict": "IMPROVED"}

    def fake_ga4(org, url, windows):
        return {"state": "MEASURED", "revenue": om.did_lift(0, 0, 0, 0), "site_revenue_per_session": 2.5,
                "verdict": "NO_SIGNIFICANT_CHANGE"}

    monkeypatch.setattr(om, "measure_search_console", fake_gsc)
    monkeypatch.setattr(om, "measure_ga4", fake_ga4)
    monkeypatch.setattr(om, "measure_ai_citations", lambda *a, **k: {"state": "NOT_CONNECTED"})
    monkeypatch.setattr(om, "inspect_index", lambda *a: {"state": "MEASURED", "crawled_since_fix": True, "indexed": True})
    job = {"org_id": "o", "analysis_id": "a", "target_url": "/pricing", "milestone": "T+30d",
           "tier": "COMMERCIAL_OUTCOME", "created_at": "2026-11-01T00:00:00+00:00", "deployment_id": "d"}
    out = om.measure_job(job, today=date(2026, 12, 15))
    assert out["observed"] is True
    assert out["page_url"] == "https://example.com/pricing"
    assert out["overall_verdict"] == "IMPROVED"
    assert out["value"]["state"] == "DERIVED"
    assert out["value"]["incremental_revenue"] == 300.0  # 120 extra clicks × 2.5


def test_measure_job_returns_none_when_nothing_is_connected(monkeypatch):
    monkeypatch.setattr(om, "_analysis_context", lambda _id: {"website_url": "https://example.com"})
    monkeypatch.setattr(om, "measure_search_console", lambda *a: {"state": "NOT_CONNECTED"})
    monkeypatch.setattr(om, "measure_ai_citations", lambda *a, **k: {"state": "NOT_CONNECTED"})
    job = {"org_id": "o", "analysis_id": "a", "target_url": "/p", "milestone": "T+14d",
           "tier": "SEARCH_AI_OUTCOME", "created_at": "2026-11-01T00:00:00+00:00"}
    assert om.measure_job(job, today=date(2026, 12, 15)) is None


# ---------------------------------------------------------------- scheduler loop

@pytest.mark.asyncio
async def test_unlaunched_fix_holds_milestones_then_rebases_to_go_live(tmp_path):
    sched = OutcomeAttributionScheduler(str(tmp_path / "o.db"))
    deployed = datetime.now(timezone.utc) - timedelta(days=2)
    jobs = sched.schedule_for_deployment(deployment_id="d1", patch_id="p1", analysis_id="a", org_id="o",
                                         target_url="https://example.com/p", deployed_at=deployed)
    t1 = await sched.evaluate_job(jobs[0]["job_id"], technical_verifier=lambda j: {"verified": False})
    # A verifier saying "not verified" is a failure when it is given explicitly...
    assert t1["status"] == "FAILED"

    # ...whereas the real verifier's "not live yet" keeps checking and holds the later milestones.
    sched2 = OutcomeAttributionScheduler(str(tmp_path / "o2.db"))
    jobs = sched2.schedule_for_deployment(deployment_id="d2", patch_id="p2", analysis_id="a", org_id="o",
                                          target_url="https://example.com/p", deployed_at=deployed)
    sched2._hold_until_live("d2")
    assert all(sched2.get_job(j["job_id"])["status"] == "AWAITING_GO_LIVE" for j in jobs[1:])
    live = datetime.now(timezone.utc)
    sched2.mark_live("d2", live)
    sched2._release_after_live("d2")
    t14 = sched2.get_job(jobs[1]["job_id"])
    assert t14["status"] == "SCHEDULED"
    assert t14["live_at"] == live.isoformat()
    assert datetime.fromisoformat(t14["due_at"]) - live == timedelta(days=14)


@pytest.mark.asyncio
async def test_window_not_ready_reschedules_and_no_data_is_inconclusive(tmp_path):
    sched = OutcomeAttributionScheduler(str(tmp_path / "o.db"))
    jobs = sched.schedule_for_deployment(deployment_id="d", patch_id="p", analysis_id="a", org_id="o",
                                         target_url="https://example.com/p")

    def not_ready(job):
        raise om.WindowNotReady(3, "too early")

    res = await sched.evaluate_job(jobs[1]["job_id"], telemetry_reader=not_ready,
                                   connected_override={"google_search_console": True})
    assert res["status"] == "SCHEDULED" and res["attempts"] == 1

    res = await sched.evaluate_job(jobs[1]["job_id"], connected_override={"google_search_console": True})
    assert res["status"] == "INCONCLUSIVE"  # never "COMPLETED" without a measurement


# ---------------------------------------------------------------- live verification

def test_jsonld_matches_as_data_not_bytes():
    patch = _patch(operation=PatchOperation.UPDATE_JSONLD,
                   after_snippet='{"@context":"https://schema.org","@type":"Organization","name":"Acme"}')
    page = ('<script type="application/ld+json">\n{ "@graph": [ {"@type": "Organization",\n "name": "Acme",'
            ' "@context": "https://schema.org", "url": "https://acme.com"} ] }</script>')
    ok, _ = fix_present(page, patch)
    assert ok
    ok, why = fix_present(page.replace("Acme", "Other"), patch)
    assert not ok and "Organization" in why


def test_title_compared_by_value():
    patch = _patch(operation=PatchOperation.INSERT_HEAD, after_snippet="<title>Pricing | Acme</title>")
    assert fix_present("<head><title>\n  Pricing &#124; Acme </title></head>", patch)[0]
    assert not fix_present("<head><title>Old</title></head><body>Pricing | Acme</body>", patch)[0]


def test_replaced_text_still_present_is_not_verified():
    patch = _patch(before_snippet="<h1>Welcome</h1>", after_snippet="<h1>Accounting software for clinics</h1>")
    page = "<h1>Accounting software for clinics</h1><h1>Welcome</h1>"
    assert not fix_present(page, patch)[0]


@pytest.mark.asyncio
async def test_github_pr_states_drive_verification():
    patch = _patch(applied_via="github", pr_number=7, after_snippet="<title>New</title>",
                   operation=PatchOperation.INSERT_HEAD)
    eng = VerificationEngine()

    async def page(url):
        return 200, "<title>New</title>"

    r = await eng.verify_remediation(patch, pr_state={"state": "OPEN"}, fetch_html=page)
    assert r.status == "PENDING_VERIFICATION"
    r = await eng.verify_remediation(patch, pr_state={"state": "CLOSED"}, fetch_html=page)
    assert r.status == "PR_CLOSED"
    r = await eng.verify_remediation(patch, pr_state={"state": "MERGED", "merged_at": "2026-12-01T10:00:00Z"},
                                     fetch_html=page)
    assert r.status == "VERIFIED" and r.live_at == "2026-12-01T10:00:00Z"


# ---------------------------------------------------------------- WordPress safety

def test_seo_field_routing_is_precise():
    assert seo_field_for(_patch(title="Fix duplicate H1 title", after_snippet="<h1>New</h1>")) is None
    assert seo_field_for(_patch(title="Rewrite meta description", after_snippet="Short summary")) == "description"
    assert seo_field_for(_patch(title="Anything", after_snippet='<meta name="description" content="x">')) == "description"
    assert seo_field_for(_patch(title="Improve title tag", after_snippet="Pricing | Acme")) == "title"


def _wp(handler):
    creds = ConnectorCredentials(provider=ConnectorType.WORDPRESS, api_url="https://example.com",
                                 username="admin", app_password="pw")
    return WordPressRemediation(WordPressClient(creds)), httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.fixture
def _safe(monkeypatch):
    monkeypatch.setattr("app.connectors.wordpress.remediation.is_safe_url", lambda url: (True, "ok"))


@pytest.mark.asyncio
async def test_wp_refuses_to_append_when_replaced_text_missing(_safe):
    posts = []

    def handler(req):
        if req.method == "GET":
            return httpx.Response(200, json=[{"id": 5, "content": {"raw": "<p>Body</p>"}, "meta": {}}])
        posts.append(req)
        return httpx.Response(200, json={})

    rem, client = _wp(handler)
    async with client:
        res = await rem.apply(_patch(before_snippet="<h1>Old</h1>", after_snippet="<h1>New</h1>"), http_client=client)
    assert res.success is False and posts == []


@pytest.mark.asyncio
async def test_wp_ignored_seo_meta_is_a_failure_and_restored(_safe):
    posts = []

    def handler(req):
        if req.method == "GET":
            return httpx.Response(200, json=[{"id": 5, "content": {"raw": "<p>Body</p>"}, "meta": {"other": "1"}}])
        body = json.loads(req.content.decode())
        posts.append(body)
        # WordPress drops unregistered meta keys silently and still returns 200.
        return httpx.Response(200, json={"id": 5, "meta": {"other": "1"}, "content": {"raw": "<p>Body</p>"}})

    rem, client = _wp(handler)
    async with client:
        res = await rem.apply(_patch(title="Rewrite meta description", after_snippet="Better summary",
                                     operation=PatchOperation.INSERT_HEAD), http_client=client)
    assert res.success is False
    assert "not writable" in res.message
    assert posts[-1] == {"meta": {"other": "1"}}  # restored


@pytest.mark.asyncio
async def test_wp_homepage_resolves_static_front_page(_safe):
    def handler(req):
        path = req.url.path
        if path.endswith("/settings"):
            return httpx.Response(200, json={"show_on_front": "page", "page_on_front": 12})
        if req.method == "GET" and path.endswith("/pages/12"):
            return httpx.Response(200, json={"id": 12, "content": {"raw": "<h1>Home</h1>"}, "meta": {}, "link": "https://example.com/"})
        body = json.loads(req.content.decode())
        return httpx.Response(200, json={"id": 12, "content": {"raw": body["content"]}, "meta": {}, "link": "https://example.com/"})

    rem, client = _wp(handler)
    async with client:
        res = await rem.apply(_patch(target_url="https://example.com/", before_snippet="<h1>Home</h1>",
                                     after_snippet="<h1>Clinic accounting software</h1>"), http_client=client)
    assert res.success is True
    assert res.diff_summary["wp_id"] == 12 and res.diff_summary["stored_and_read_back"] is True


# ---------------------------------------------------------------- prioritisation by traffic at stake

def test_priority_ranks_same_defect_higher_on_page_with_demand():
    from app.domain.canonical.priority_engine import PriorityEngine
    from app.domain.canonical.root_cause_graph import RootCauseGraph, RootCauseNode

    def node(rid, url):
        return RootCauseNode(root_cause_id=rid, title=f"Missing meta on {url}", category="content_architecture_headings",
                             highest_severity="MEDIUM", affected_urls=[url], affected_pillars=["SEO"])

    graph = RootCauseGraph(nodes=[node("RC-A", "https://www.example.com/blog/old"),
                                  node("RC-B", "https://example.com/pricing/")])
    demand = {"https://example.com/pricing": {"clicks": 900, "impressions": 40_000},
              "https://example.com/blog/old": {"clicks": 0, "impressions": 3}}
    plan = PriorityEngine.prioritize(graph, page_demand=demand)
    ranked = sorted(plan.all_actions, key=lambda a: -a.priority_score)
    assert ranked[0].root_cause_id == "RC-B"
    assert "900 search clicks" in ranked[0].why_first
    # Without demand data both rank identically (no invented traffic).
    plain = PriorityEngine.prioritize(graph)
    scores = {a.root_cause_id: a.priority_score for a in plain.all_actions}
    assert scores["RC-A"] == scores["RC-B"]


# ---------------------------------------------------------------- fixes are page-specific and never harmful

def _finding(fid, title, url, category=Category.ON_PAGE_SEO, desc=""):
    from app.domain.models import Finding, FindingEvidence
    from app.domain.enums import Severity

    return Finding(finding_id=fid, category=category, severity=Severity.MEDIUM, title=title, description=desc,
                   recommendation="", evidence=[FindingEvidence(url=url, element="x", snippet="")])


def _page(url, title, h1, text, status=200):
    return {"url": url, "title": title, "h1": [h1] if h1 else [], "text_content": text, "status_code": status}


def test_meta_descriptions_come_from_each_page_and_never_repeat():
    from app.domain.models import BusinessProfile
    from app.remediation.patch_engine import UniversalPatchEngine

    bp = BusinessProfile(business_name="Acme", niche="Clinic accounting", value_proposition="Books for clinics.")
    pages = [
        _page("https://acme.com/pricing", "Pricing | Acme", "Plans and pricing",
              "Acme plans start at forty dollars per month for a single clinic location. Every plan includes payroll and claims reconciliation."),
        _page("https://acme.com/payroll", "Payroll | Acme", "Clinic payroll",
              "Run payroll for doctors, nurses and front desk staff in minutes each fortnight. Taxes and filings are handled automatically for you."),
    ]
    findings = [_finding("F1", "Missing meta description", "https://acme.com/pricing"),
                _finding("F2", "Missing meta description", "https://acme.com/payroll")]
    patches = [p for p in UniversalPatchEngine().generate_patches(findings, bp, "https://acme.com", pages=pages)
               if p.finding_id in ("F1", "F2")]
    descs = [p.after_snippet for p in patches]
    assert len(set(descs)) == 2
    assert "forty dollars" in descs[0] and "payroll" in descs[1].lower()
    assert all(not p.is_blocked for p in patches)


def test_broken_url_redirects_to_closest_page_not_homepage():
    from app.domain.models import BusinessProfile
    from app.remediation.patch_engine import UniversalPatchEngine

    bp = BusinessProfile(business_name="Acme", niche="Clinic accounting", value_proposition="Books for clinics.")
    pages = [_page("https://acme.com/", "Acme", "Acme", ""), _page("https://acme.com/pricing-plans", "Pricing", "Pricing", "")]
    f = _finding("F404", "Broken link 4xx", "https://acme.com/pricing", category=Category.TECHNICAL_SEO)
    p = next(p for p in UniversalPatchEngine().generate_patches([f], bp, "https://acme.com", pages=pages) if p.finding_id == "F404")
    assert "destination: '/pricing-plans'" in p.after_snippet
    assert p.approval_status.value == "PENDING"

    f2 = _finding("F404b", "Broken link 4xx", "https://acme.com/zzqx-legacy", category=Category.TECHNICAL_SEO)
    p2 = next(p for p in UniversalPatchEngine().generate_patches([f2], bp, "https://acme.com", pages=pages) if p.finding_id == "F404b")
    assert p2.is_blocked and "410" in p2.blocked_reason


def test_specific_schema_type_is_not_papered_over_with_website_block():
    from app.domain.models import BusinessProfile
    from app.remediation.patch_engine import UniversalPatchEngine

    bp = BusinessProfile(business_name="Acme", niche="Clinic accounting", value_proposition="Books for clinics.")
    f = _finding("FS", "Missing FAQPage schema", "https://acme.com/faq", category=Category.SCHEMA)
    p = next(p for p in UniversalPatchEngine().generate_patches([f], bp, "https://acme.com") if p.finding_id == "FS")
    assert p.is_blocked and "FAQPage" in p.blocked_reason
    assert p.after_snippet == ""


# ---------------------------------------------------------------- Cloudflare edge rules

@pytest.mark.asyncio
async def test_edge_rules_parse_values_and_roll_back_per_field(tmp_path, monkeypatch):
    from app.connectors.edge_seo.cloudflare_worker import CloudflareEdgeConnector
    from app.remediation.rollback import PatchRollbackEngine
    from app.remediation.store import RemediationStore

    monkeypatch.setattr("app.connectors.edge_seo.cloudflare_worker.rollback_engine",
                        PatchRollbackEngine(store=RemediationStore(str(tmp_path / "cf.db"))))
    kv = {}

    def handler(req):
        key = req.url.path.rsplit("/values/", 1)[1]
        if req.method == "GET":
            return httpx.Response(200, text=kv[key]) if key in kv else httpx.Response(404, text="")
        if req.method == "PUT":
            kv[key] = req.content.decode()
            return httpx.Response(200, json={"success": True})
        kv.pop(key, None)
        return httpx.Response(200, json={"success": True})

    conn = CloudflareEdgeConnector(ConnectorCredentials(provider=ConnectorType.CLOUDFLARE_EDGE, api_key="t",
                                                        extra={"account_id": "a", "namespace_id": "n"}))
    canon = _patch(patch_id="C1", title="Add canonical", operation=PatchOperation.INSERT_HEAD,
                   after_snippet='<link rel="canonical" href="https://example.com/pricing" />')
    ld = _patch(patch_id="C2", operation=PatchOperation.UPDATE_JSONLD,
                after_snippet='<script type="application/ld+json">{"@type":"Product","name":"X"}</script>')
    body = _patch(patch_id="C3", title="Fix duplicate H1 title", after_snippet="<h1>New</h1>")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert (await conn.apply_patch(canon, http_client=client)).success
        assert (await conn.apply_patch(ld, http_client=client)).success
        r = await conn.apply_patch(body, http_client=client)
        assert not r.success and "Nothing was changed" in r.message
        rule = json.loads(next(iter(kv.values())))
        assert rule["canonical"] == "https://example.com/pricing"
        assert rule["jsonld"] == '{"@type":"Product","name":"X"}'
        assert "meta_description" not in rule
        # Rolling back the canonical keeps the later JSON-LD fix.
        assert (await conn.rollback_patch(canon, http_client=client)).success
        rule = json.loads(next(iter(kv.values())))
        assert "canonical" not in rule and rule["jsonld"]
        assert (await conn.rollback_patch(ld, http_client=client)).success
        assert kv == {}


# ---------------------------------------------------------------- GitHub: surgical only, real files only

def test_github_never_overwrites_or_writes_to_description_paths():
    from app.connectors.github.remediation import _apply_surgical_edit, clean_repo_path

    assert clean_repo_path("index.html (<head> section)") is None
    assert clean_repo_path("next.config.js or nginx.conf") is None
    assert clean_repo_path("src/app/[slug]/page.tsx") == "src/app/[slug]/page.tsx"
    p = _patch(before_snippet="<title>Old</title>", after_snippet="<title>New</title>")
    assert _apply_surgical_edit("<html><title>Other</title></html>", p)[0] is None  # no overwrite
    assert _apply_surgical_edit(None, p)[0] is None  # expected text, file missing
    assert _apply_surgical_edit("<title>Old</title><title>Old</title>", p)[0] is None  # ambiguous
    assert _apply_surgical_edit("<head><title>Old</title></head>", p)[0] == "<head><title>New</title></head>"


@pytest.mark.asyncio
async def test_github_finds_the_real_file_by_code_search():
    import base64 as b64

    from app.connectors.github.client import GitHubClient
    from app.connectors.github.remediation import GitHubRemediation

    files = {"app/pricing/page.tsx": "export const metadata = { title: 'Old pricing title for clinics' };"}
    committed = {}

    def handler(req):
        path = req.url.path
        if path == "/search/code":
            return httpx.Response(200, json={"items": [{"path": "README.md"}, {"path": "app/pricing/page.tsx"}]})
        if "/contents/" in path:
            fp = path.split("/contents/", 1)[1]
            if req.method == "GET":
                if fp in files:
                    return httpx.Response(200, json={"sha": "s1", "content": b64.b64encode(files[fp].encode()).decode()})
                return httpx.Response(404)
            committed[fp] = b64.b64decode(json.loads(req.content)["content"]).decode()
            return httpx.Response(200, json={})
        return httpx.Response(404)

    rem = GitHubRemediation(GitHubClient(ConnectorCredentials(provider=ConnectorType.GITHUB, repository="acme/web",
                                                              github_token="t")))
    p = _patch(target_file="/pricing (<head> section)", before_snippet="title: 'Old pricing title for clinics'",
               after_snippet="title: 'Clinic accounting pricing | Acme'")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ok, path, meta = await rem._commit_patch_to_branch(client, "https://api.github.com/repos/acme/web", {}, "b", p)
    assert ok and path == "app/pricing/page.tsx"
    assert committed[path] == "export const metadata = { title: 'Clinic accounting pricing | Acme' };"


# ---------------------------------------------------------------- regressions raise alerts

@pytest.mark.asyncio
async def test_declined_fix_raises_regression_alert(tmp_path, monkeypatch):
    sched = OutcomeAttributionScheduler(str(tmp_path / "o.db"))
    jobs = sched.schedule_for_deployment(deployment_id="dX", patch_id="pX", analysis_id="a", org_id="o",
                                         target_url="https://example.com/p")
    raised = []
    monkeypatch.setattr(sched, "_raise_alerts", lambda job, alerts: raised.extend(alerts))

    async def gone(*a, **k):
        from app.domain.models import VerificationResult
        return VerificationResult(patch_id="pX", target_url="u", verified_at="t", details="d", status="PENDING_VERIFICATION")

    monkeypatch.setattr("app.remediation.store.remediation_store.get_patch", lambda pid: _patch(patch_id=pid))
    monkeypatch.setattr("app.remediation.store.remediation_store.get_deployment", lambda did: {})
    monkeypatch.setattr("app.remediation.verifier.verification_engine.verify_remediation", gone)

    async def reader(job):
        return {"observed": True, "overall_verdict": "DECLINED", "page_url": "https://example.com/p",
                "search": {"clicks": {"net_lift": -40, "expected_without_fix": 120}}}

    monkeypatch.setattr("app.monitoring.outcome_measurement.measure_job_async", reader)
    res = await sched.evaluate_job(jobs[1]["job_id"])
    assert res["status"] == "COMPLETED"
    assert res["result"]["fix_still_live"] is False
    assert {a["rule"] for a in raised} == {"fix_regression", "fix_reverted"}
    assert next(a for a in raised if a["rule"] == "fix_regression")["evidence"]["suggested_action"] == "rollback"


def test_no_change_before_google_recrawls_is_awaiting_recrawl(monkeypatch):
    monkeypatch.setattr(om, "_analysis_context", lambda _id: {"website_url": "https://example.com"})
    monkeypatch.setattr(om, "_other_deployments_on_page", lambda *a, **k: [])
    flat = om.did_lift(100, 101, 1e4, 1e4)
    monkeypatch.setattr(om, "measure_search_console", lambda *a: {"state": "MEASURED", "clicks": flat,
                                                                  "verdict": "NO_SIGNIFICANT_CHANGE"})
    monkeypatch.setattr(om, "measure_ai_citations", lambda *a, **k: {"state": "NOT_CONNECTED"})
    monkeypatch.setattr(om, "inspect_index", lambda *a: {"state": "MEASURED", "crawled_since_fix": False})
    job = {"org_id": "o", "analysis_id": "a", "target_url": "/p", "milestone": "T+14d",
           "tier": "SEARCH_AI_OUTCOME", "created_at": "2026-11-01T00:00:00+00:00"}
    assert om.measure_job(job, today=date(2026, 12, 15))["overall_verdict"] == "AWAITING_RECRAWL"


def test_priority_demand_matches_graph_paths_built_from_real_findings():
    """End to end: findings -> root-cause graph (stores paths) -> demand from Search Console (absolute URLs)."""
    from app.domain.canonical.priority_engine import PriorityEngine
    from app.domain.canonical.root_cause_graph import build_root_cause_graph

    f = _finding("FD", "Missing meta description", "https://www.example.com/pricing/")
    f.affected_urls = ["https://www.example.com/pricing/"]
    graph = build_root_cause_graph([f])
    plan = PriorityEngine.prioritize(graph, page_demand={"https://example.com/pricing": {"clicks": 50, "impressions": 900}})
    action = plan.all_actions[0]
    assert "50 search clicks" in action.why_first


def test_ai_opportunities_ranked_by_value_not_raw_counts():
    from app.ai_visibility.opportunities import engine_traffic_share, score_opportunities

    items = [
        # Many answers, but on a prompt with many answers overall and an engine that sends no traffic.
        {"opportunity_id": "A", "prompt_id": "p1", "engine_key": "grok", "answers": 6, "best_position": 4},
        # Fewer answers, but the competitor wins every time on the engine that sends most AI visits.
        {"opportunity_id": "B", "prompt_id": "p2", "engine_key": "chatgpt", "answers": 4, "best_position": 1,
         "customer_url": "https://acme.com/pricing"},
    ]
    share = engine_traffic_share({"state": "MEASURED", "total_ai_sessions": 100,
                                  "assistants": [{"assistant": "ChatGPT", "sessions": 90}, {"assistant": "Grok", "sessions": 0}]})
    ranked = score_opportunities(items, answers_by_prompt_engine={("p1", "grok"): 40, ("p2", "chatgpt"): 4},
                                 prompts={"p1": {"intent": "informational"}, "p2": {"intent": "transactional", "priority": "high"}},
                                 traffic_share=share)
    assert [o["opportunity_id"] for o in ranked] == ["B", "A"]
    assert "90% of your measured AI visits" in ranked[0]["value_reason"]
    assert engine_traffic_share({"state": "NOT_CONNECTED"}) == {}


def test_cro_rules_use_rendered_lab_measurements():
    from app.cro.engine import build_cro_intelligence

    lab = {
        "pages_tested_live": ["https://acme.com/", "https://acme.com/pricing"],
        "actions": [
            {"action_type": "demo_request", "label": "Book demo", "page_url": "https://acme.com/",
             "viewports": {"desktop": {"visible": True, "above_fold": True, "focusable": True, "box": {"w": 160, "h": 44}},
                           "mobile": {"visible": True, "above_fold": False, "focusable": True, "box": {"w": 90, "h": 18}}}},
        ],
        "console_errors": {"https://acme.com/pricing": ["TypeError: x is undefined"]},
        "accessibility": {"status": "RUN", "violations": [{"rule": "color-contrast", "nodes": 3, "pages": ["https://acme.com/"]}]},
        "issues": [],
    }
    page = {"url": "https://acme.com/", "title": "Acme", "status_code": 200, "html": "<html><body><h1>Acme</h1></body></html>"}
    rep = build_cro_intelligence(pages=[page], browser_tests={"rendered_pages": 2, "conversion_intelligence": lab})
    checks = {c.key: c for s in rep.sections for c in s.checks}
    by_method = {k: v for k, v in checks.items()}
    outcomes = {k: v.outcome for k, v in by_method.items()}
    # Every one of these used to be NOT_TESTED on every audit.
    from app.cro.engine import _RULES
    keys = {m: [k for k, name in _RULES.items() if name == m] for m in ("tap_targets", "js_errors", "above_fold_limit", "contrast")}
    for method, ks in keys.items():
        present = [k for k in ks if k in outcomes]
        assert present, f"{method} check missing from the CRO report"
        for k in present:
            assert outcomes[k] == "fail", (method, k, outcomes[k])


def test_schema_builder_uses_page_facts_and_refuses_to_invent():
    from app.remediation import schema_builder as sb

    faq_html = """<html><body><h1>Pricing</h1>
      <h2>Do you offer a free trial?</h2><p>Yes, every plan includes a 14-day free trial with no card required.</p>
      <h3>Can I cancel at any time?</h3><p>You can cancel from the billing page and keep access until period end.</p>
      <footer><h3>Why?</h3><p>footer noise that should be ignored entirely</p></footer></body></html>"""
    data, why = sb.faq_page({"url": "https://acme.com/pricing", "raw_html": faq_html})
    assert why is None
    names = [q["name"] for q in data["mainEntity"]]
    assert names == ["Do you offer a free trial?", "Can I cancel at any time?"]
    assert "14-day" in data["mainEntity"][0]["acceptedAnswer"]["text"]

    none, why = sb.faq_page({"url": "https://acme.com/", "raw_html": "<h1>Acme</h1><p>No questions here.</p>"})
    assert none is None and "two visible questions" in why

    prod_html = ('<html><head><meta property="product:price:amount" content="1,299.00">'
                 '<meta property="product:price:currency" content="usd"></head><body><h1>Widget Pro</h1></body></html>')
    data, why = sb.product({"url": "https://acme.com/p/widget", "raw_html": prod_html, "h1": ["Widget Pro"]}, "Acme")
    assert why is None and data["offers"]["price"] == "1299.00" and data["offers"]["priceCurrency"] == "USD"
    none, why = sb.product({"url": "https://acme.com/p/x", "raw_html": "<h1>Widget</h1>"}, "Acme")
    assert none is None and "price" in why  # never invents a price

    none, why = sb.article({"url": "https://acme.com/blog/x", "raw_html": "<h1>Post</h1>"}, "Acme")
    assert none is None and "publication date" in why
    data, _ = sb.article({"url": "https://acme.com/blog/x",
                          "raw_html": '<h1>Post</h1><time datetime="2026-03-01">Mar 1</time>'}, "Acme")
    assert data["datePublished"] == "2026-03-01"

    crumbs, _ = sb.breadcrumb_list({"url": "https://acme.com/docs/api/auth", "h1": ["Authentication"]},
                                   ["https://acme.com/docs", "https://acme.com/"], "https://acme.com")
    assert [i["name"] for i in crumbs["itemListElement"]] == ["Home", "Docs", "Authentication"]  # /docs/api not live: skipped


def test_cro_findings_ranked_by_page_revenue():
    from app.cro.conversion_intelligence import conversion_findings

    payload = {"accessibility": {"violations": [], "reproduce": ""}, "issues": [
        {"issue_id": "form_hidden:a", "evidence_level": "OBSERVED_FAILURE", "title": "Form hidden", "detail": "x",
         "url": "https://acme.com/blog/post"},
        {"issue_id": "form_no_response:b", "evidence_level": "OBSERVED_FAILURE", "title": "No response", "detail": "y",
         "url": "https://acme.com/pricing", "page_attributed_revenue": 42000.0, "page_revenue_share_pct": 35.0},
    ]}
    out = conversion_findings(payload)
    assert out[0].finding_id == "cro_form_no_response"
    assert out[0].priority == 10 and "42,000" in out[0].why_it_matters
    assert "_revenue" not in str(out[0].model_dump())


def test_report_roadmap_shows_fix_first_from_priority_plan():
    from types import SimpleNamespace

    from app.reports.books.render import _fix_first

    plan = {"ranking_basis": "measured Search Console demand",
            "high_value_fixes": [{"title": "Thin pricing copy", "recommended_action": "Rewrite pricing intro",
                                  "priority_score": 61.0, "affected_pillars": ["cro"], "affected_urls_count": 1,
                                  "why_first": "low", "factor_breakdown": {}}],
            "immediate_critical_fixes": [{"title": "Noindex on product pages", "recommended_action": "Remove noindex",
                                          "priority_score": 92.5, "affected_pillars": ["seo"], "affected_urls_count": 40,
                                          "why_first": "1,200 clicks/month at stake", "factor_breakdown": {"search_demand": 0.9}}]}
    html = _fix_first(SimpleNamespace(priority_plan=plan), None)
    assert html.index("Remove noindex") < html.index("Rewrite pricing intro")
    assert "1,200 clicks/month at stake" in html and "measured Search Console demand" in html
    assert "Remove noindex" not in _fix_first(SimpleNamespace(priority_plan=plan), "cro")
    assert _fix_first(SimpleNamespace(priority_plan=None), None) == ""


def test_sitemap_resubmission_after_go_live(monkeypatch):
    import httpx

    from app.connectors.google import google_api

    real = httpx.Client

    def run(put_status):
        calls = []

        def handler(request: httpx.Request):
            calls.append((request.method, str(request.url)))
            if request.method == "GET":
                return httpx.Response(200, json={"sitemap": [{"path": "https://acme.com/sitemap.xml"}]})
            return httpx.Response(put_status, text="")

        monkeypatch.setattr(google_api.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
        return google_api.resubmit_sitemaps("tok", "sc-domain:acme.com"), calls

    ok, calls = run(204)
    assert ok == {"state": "SUBMITTED", "sitemaps": ["https://acme.com/sitemap.xml"], "failed": []}
    assert calls[1][0] == "PUT" and "sc-domain%3Aacme.com/sitemaps/https%3A%2F%2Facme.com%2Fsitemap.xml" in calls[1][1]
    ro, _ = run(403)
    assert ro["state"] == "NEEDS_WRITE_SCOPE"


def test_deep_crawl_builds_site_index_findings_and_recrawls_incrementally(tmp_path, monkeypatch):
    import asyncio

    import httpx

    from app.api.routes.audits import deep_crawls as dc
    from app.crawl import site_index
    from app.crawl_orchestration import DeepCrawlStore

    store = DeepCrawlStore(str(tmp_path / "c.sqlite"))
    monkeypatch.setattr(dc, "_store", lambda: store)
    monkeypatch.setattr(dc, "is_public_http_target", lambda u: True)
    O = "https://acme.com"
    body = lambda title, words, links="", extra="": (  # noqa: E731
        f"<html><head><title>{title}</title>{extra}</head><body><h1>{title}</h1><p>{'word ' * words}</p>{links}</body></html>")
    pages = {
        "/": body("Acme", 300, '<a href="/a">a</a><a href="/b">b</a><a href="/gone">g</a>'),
        "/a": body("Same", 300, '<a href="/">home</a>'),
        "/b": body("Same", 300, extra='<meta name="robots" content="noindex">'),
        "/orphan": body("Orphan", 50),
    }
    fetches = []

    def handler(req: httpx.Request):
        path = req.url.path
        fetches.append((path, req.headers.get("if-none-match")))
        if path == "/robots.txt":
            return httpx.Response(200, text=f"User-agent: *\nAllow: /\nSitemap: {O}/sitemap_index.xml")
        if path == "/sitemap_index.xml":
            return httpx.Response(200, content=f'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>{O}/pages.xml</loc></sitemap></sitemapindex>'.encode())
        if path == "/pages.xml":
            return httpx.Response(200, content=("<urlset xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\">" + "".join(
                f"<url><loc>{O}{p}</loc><lastmod>2026-12-01</lastmod></url>" for p in ("/", "/b", "/orphan")) + "</urlset>").encode())
        if path in pages:
            etag = f'"{path}"'
            if req.headers.get("if-none-match") == etag:
                return httpx.Response(304, headers={"etag": etag})
            return httpx.Response(200, text=pages[path], headers={"content-type": "text/html", "etag": etag})
        return httpx.Response(404, text="nope", headers={"content-type": "text/html"})

    real = httpx.AsyncClient
    monkeypatch.setattr(dc.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))

    store.create_job("j1", "org", O, 100, 5)
    asyncio.run(dc._worker("j1", "org"))
    assert store.get_job("j1", "org")["status"] == "PARTIAL"  # /gone is a 404
    with store._connect() as db:
        out = site_index.site_findings(db, "org", store.get_job("j1", "org")["origin_url"], "j1")
    keys = {f["key"]: f for f in out["findings"]}
    assert keys["sitemap_noindex"]["examples"] == [f"{O}/b"]
    assert keys["orphan_pages"]["examples"] == [f"{O}/orphan"]
    assert keys["broken_pages"]["examples"] == [f"{O}/gone"]
    assert f"{O}/orphan" in keys["thin_content"]["examples"]
    assert "duplicate_title" not in keys  # /b is noindex, so only one indexable "Same"

    # Second crawl: unchanged pages answer 304, links are carried over, nothing is reported as changed.
    fetches.clear()
    store.create_job("j2", "org", O, 100, 5)
    asyncio.run(dc._worker("j2", "org"))
    assert any(tag for p, tag in fetches if p == "/a")  # conditional request sent
    assert any(p == "/a" for p, _ in fetches)  # /a still reached via the carried-over links of "/"
    with store._connect() as db:
        out2 = site_index.site_findings(db, "org", store.get_job("j2", "org")["origin_url"], "j2")
        ch = site_index.changes(db, "org", store.get_job("j2", "org")["origin_url"], "2999-01-01")
    assert {f["key"] for f in out2["findings"]} >= {"sitemap_noindex", "orphan_pages"}
    assert ch["changed"] == [] and ch["new"] == []


def test_scheduled_recrawl_only_reruns_stale_sites(tmp_path, monkeypatch):
    import asyncio

    from app.api.routes.audits import deep_crawls as dc
    from app.crawl_orchestration import DeepCrawlStore

    store = DeepCrawlStore(str(tmp_path / "c.sqlite"))
    monkeypatch.setattr(dc, "_store", lambda: store)
    ran = []

    async def fake_worker(job_id, org_id):
        ran.append(org_id)

    monkeypatch.setattr(dc, "_worker", fake_worker)
    store.create_job("old", "org1", "https://old.com", 500, 5)
    store.create_job("new", "org2", "https://new.com", 500, 5)
    with store._connect() as db:
        db.execute("UPDATE deep_crawl_jobs SET status='COMPLETED'")
        db.execute("UPDATE deep_crawl_jobs SET created_at='2026-01-01T00:00:00+00:00' WHERE job_id='old'")
    assert asyncio.run(dc.scheduled_recrawl()) == 1 and ran == ["org1"]


def test_learning_withdraws_auto_apply_for_fix_types_that_hurt():
    from app.domain.enums import Category, PatchApprovalStatus, PatchOperation, PatchRiskLevel
    from app.domain.models import RemediationPatch
    from app.remediation.learning import apply_track_record, fix_type, track_record

    def patch(pid):
        return RemediationPatch(patch_id=pid, finding_id="F", title="Add WebSite schema", category=Category.SCHEMA,
                                risk_level=PatchRiskLevel.SAFE_AUTO, target_file="index.html", operation=PatchOperation.UPDATE_JSONLD,
                                after_snippet="{}", explanation="x", confidence=0.9, approval_status=PatchApprovalStatus.APPROVED,
                                metadata_payload={"schema_type": "WebSite"})

    kind = fix_type(patch("p"))
    assert kind == "schema:website"

    def job(dep, verdict, due="2026-12-01"):
        return {"deployment_id": dep, "status": "COMPLETED", "fix_type": kind, "due_at": due, "result": {"overall_verdict": verdict}}

    jobs = [job("d1", "DECLINED"), job("d2", "MIXED"), job("d3", "NO_SIGNIFICANT_CHANGE"),
            job("d3", "IMPROVED", "2026-11-01"),  # older milestone of d3: superseded by the latest
            {"deployment_id": "d4", "status": "COMPLETED", "fix_type": kind, "due_at": "x", "result": {"overall_verdict": "AWAITING_RECRAWL"}}]
    rec = track_record(jobs)
    assert rec[kind]["measured"] == 3 and rec[kind]["harm_rate"] == 0.67

    p = apply_track_record([patch("p1")], rec)[0]
    assert p.risk_level == PatchRiskLevel.HUMAN_APPROVAL and p.approval_status == PatchApprovalStatus.PENDING
    assert p.confidence < 0.9 and "2 of 3" in p.metadata_payload["learning_note"]

    # Too few outcomes: nothing changes.
    q = apply_track_record([patch("p2")], track_record(jobs[:2]))[0]
    assert q.risk_level == PatchRiskLevel.SAFE_AUTO


def test_geo_draft_flags_existing_pages_that_already_rank_for_the_topic():
    from app.geo_studio.cannibalisation import check

    gsc = lambda *a: [  # noqa: E731
        {"page": "https://acme.com/pricing", "clicks": 120, "impressions": 4000, "position": 6.2},
        {"page": "https://acme.com/blog/new-piece", "clicks": 1, "impressions": 900, "position": 40.0},
        {"page": "https://acme.com/tiny", "clicks": 0, "impressions": 20, "position": 9.0},
    ]
    index = lambda *a: [{"url": "https://acme.com/compare/crm-pricing", "title": "CRM pricing compared", "h1": ""}]  # noqa: E731
    g = check("org", "acme.com", keyword="crm pricing", title="CRM pricing compared for 2027", target_url=None, mode="new",
              gsc=gsc, index=index)
    assert g["status"] == "fail"
    assert g["competing_pages"][0] == "https://acme.com/pricing"
    assert "https://acme.com/compare/crm-pricing" in g["competing_pages"]
    assert "https://acme.com/tiny" not in g["competing_pages"]

    # Updating the page that ranks is the recommended path: not a conflict with itself.
    u = check("org", "acme.com", keyword="crm pricing", title="x", target_url="https://acme.com/pricing", mode="update",
              gsc=gsc, index=lambda *a: [])
    assert "https://acme.com/pricing" not in u["competing_pages"] and u["status"] == "warn"

    none = check("org", "acme.com", keyword="crm pricing", title="x", target_url=None, mode="new",
                 gsc=lambda *a: None, index=lambda *a: [])
    assert none["status"] == "not_run"


def test_aeo_answer_blocks_quote_the_site_and_never_invent():
    from app.aeo.intelligence.aeo_remediation import AeoRemediationEngine, RemediationTaskStatus

    pages = {
        "https://acme.com/shipping": "We ship worldwide. Orders to the EU are delivered in 3 to 5 business days with free shipping over 50 euros. "
                                     "Returns are accepted within 30 days.",
        "https://acme.com/about": "Acme was founded in 2012 in Berlin.",
    }
    qs = [{"id": "Q1", "question": "How long does EU delivery take?"},
          {"id": "Q2", "question": "Do you offer <b>lifetime</b> warranty?"}]
    rep = AeoRemediationEngine.generate_remediation_plan("acme.com", "Acme", qs, pages_content=pages)
    a, b = rep.proposals
    assert a.grounding == "GROUNDED_IN_SITE" and a.source_url == "https://acme.com/shipping" and a.deployable
    assert "3 to 5 business days" in a.drafted_answer_block and '"FAQPage"' in a.recommended_faq_schema_patch
    assert b.grounding == "NEEDS_FACTS" and not b.deployable and "<b>" not in b.drafted_answer_block  # escaped
    # Unrelated brand fact must not be used because one word overlaps.
    rep2 = AeoRemediationEngine.generate_remediation_plan("acme.com", "Acme", [qs[1]], brand_facts={"warranty_terms_eu": "2 years"})
    assert rep2.proposals[0].grounding == "NEEDS_FACTS"
    # Re-test: keyword soup is not a fix; the stated answer is.
    assert AeoRemediationEngine.verify_retest(a.model_copy(), "delivery EU long take").status == RemediationTaskStatus.STILL_UNANSWERED
    assert AeoRemediationEngine.verify_retest(a.model_copy(), "FAQ " + a.expected_answer).status == RemediationTaskStatus.VERIFIED_FIXED


def test_cro_winner_rollout_never_deploys_a_placeholder(tmp_path):
    from app.cro.experiment_orchestrator import CROExperimentOrchestrator
    from app.domain.enums import PatchOperation, PatchRiskLevel

    class Store:
        def __init__(self):
            self.saved = {}

        def upsert_patch(self, p, **kw):
            self.saved[p.patch_id] = p

    orch = CROExperimentOrchestrator(str(tmp_path / "x.db"))

    def winner(**kw):
        exp = orch.create_experiment(analysis_id="a", org_id="o", name="CTA", hypothesis="Bigger CTA lifts demos", target_url="https://acme.com/", **kw)
        orch.evaluate_readout(exp["exp_id"], control_visitors=40000, control_conversions=1200, variant_visitors=40000, variant_conversions=1500,
                              source="first_party_sdk",
                              guardrails={"metrics": {}, "measured": ["submit_error_rate"], "breached": [], "any_breached": False})
        st = Store()
        res = orch.promote_winner_to_patch(exp["exp_id"], approver_email="h@x.com", patch_store=st, rollback_plan="Revert the CTA markup.")
        assert res["success"], res
        return next(iter(st.saved.values()))

    tool_only = winner()
    assert tool_only.is_blocked and tool_only.after_snippet == "" and tool_only.risk_level == PatchRiskLevel.DEVELOPER_REQUIRED
    swap = winner(variant_patch_snippet='<a class="cta big">Book a demo</a>', control_snippet='<a class="cta">Contact</a>')
    assert swap.operation == PatchOperation.REPLACE and swap.before_snippet == '<a class="cta">Contact</a>'
