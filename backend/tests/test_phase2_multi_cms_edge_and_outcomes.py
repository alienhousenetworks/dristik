"""Phase 2 tests: Live Shopify & Webflow writes, Cloudflare Edge SEO KV adapter, and T+1/14/30/60d Outcome Attribution Scheduler."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.connectors.base.models import ConnectorCredentials
from app.connectors.edge_seo.cloudflare_worker import CloudflareEdgeConnector, render_edge_worker_js
from app.connectors.shopify.connector import ShopifyConnector
from app.connectors.webflow.connector import WebflowConnector
from app.domain.enums import Category, ConnectorType, PatchApprovalStatus, PatchOperation, PatchRiskLevel
from app.domain.models import RemediationPatch
from app.monitoring.outcome_scheduler import OutcomeAttributionScheduler
from app.remediation.rollback import PatchRollbackEngine
from app.remediation.store import RemediationStore


def _patch(
    patch_id: str,
    *,
    title: str = "Update SEO Title",
    op: PatchOperation = PatchOperation.INSERT_HEAD,
    target_url: str = "https://store.example.com/products/widget",
    after: str = "Widget Pro | Example Store",
) -> RemediationPatch:
    return RemediationPatch(
        patch_id=patch_id,
        finding_id=f"fnd_{patch_id}",
        category=Category.TECHNICAL_SEO,
        title=title,
        explanation="Phase 2 test patch",
        operation=op,
        risk_level=PatchRiskLevel.SAFE_AUTO,
        approval_status=PatchApprovalStatus.APPROVED,
        target_url=target_url,
        after_snippet=after,
        metadata_payload={"org_id": "org_2", "analysis_id": "ana_2"},
    )


@pytest.mark.asyncio
async def test_shopify_live_seo_and_theme_schema_with_rollback(tmp_path, monkeypatch):
    store = RemediationStore(str(tmp_path / "sh.db"))
    rb = PatchRollbackEngine(store=store)
    monkeypatch.setattr("app.connectors.shopify.connector.rollback_engine", rb)
    monkeypatch.setattr("app.connectors.shopify.connector.is_safe_url", lambda url: (True, "ok"))

    puts = []
    deletes = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path.endswith("/products.json"):
            return httpx.Response(200, json={"products": [{"id": 501, "metafields_global_title_tag": "Old Widget"}]})
        if request.method == "PUT" and path.endswith("/products/501.json"):
            puts.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"product": {"id": 501}})
        if request.method == "GET" and path.endswith("/themes.json"):
            return httpx.Response(200, json={"themes": [{"id": 88, "role": "main"}]})
        if request.method == "GET" and path.endswith("/themes/88/assets.json"):
            return httpx.Response(404, json={})
        if request.method == "PUT" and path.endswith("/themes/88/assets.json"):
            puts.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"asset": {"key": "snippets/dristik-schema-sh_jsonld.liquid"}})
        if request.method == "DELETE" and path.endswith("/themes/88/assets.json"):
            deletes.append(str(request.url))
            return httpx.Response(200, json={})
        return httpx.Response(404)

    creds = ConnectorCredentials(
        provider=ConnectorType.SHOPIFY,
        api_url="acme.myshopify.com",
        access_token="shpat_test_token",
    )
    conn = ShopifyConnector(creds)
    seo_patch = _patch("sh_seo")
    schema_patch = _patch("sh_jsonld", title="Inject Product JSON-LD", op=PatchOperation.UPDATE_JSONLD, after='{"@type":"Product"}')

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        r1 = await conn.apply_patch(seo_patch, http_client=client)
        assert r1.success is True
        assert puts[0]["product"]["metafields_global_title_tag"] == "Widget Pro | Example Store"

        rb1 = await conn.rollback_patch(seo_patch, http_client=client)
        assert rb1.success is True
        assert puts[1]["product"]["metafields_global_title_tag"] == "Old Widget"

        r2 = await conn.apply_patch(schema_patch, http_client=client)
        assert r2.success is True
        assert "application/ld+json" in puts[2]["asset"]["value"]

        rb2 = await conn.rollback_patch(schema_patch, http_client=client)
        assert rb2.success is True
        assert len(deletes) == 1


@pytest.mark.asyncio
async def test_webflow_live_page_seo_and_custom_code_rollback(tmp_path, monkeypatch):
    store = RemediationStore(str(tmp_path / "wf.db"))
    rb = PatchRollbackEngine(store=store)
    monkeypatch.setattr("app.connectors.webflow.connector.rollback_engine", rb)

    puts = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path.endswith("/sites/site_1/pages"):
            return httpx.Response(200, json={"pages": [{"id": "pg_1", "slug": "pricing", "seo": {"title": "Old Pricing"}}]})
        if request.method == "PUT" and path.endswith("/pages/pg_1"):
            puts.append((path, json.loads(request.content.decode("utf-8"))))
            return httpx.Response(200, json={"id": "pg_1"})
        if request.method == "GET" and path.endswith("/sites/site_1/custom_code"):
            return httpx.Response(200, json={"scripts": []})
        if request.method == "POST" and path.endswith("/sites/site_1/registered_scripts/inline"):
            return httpx.Response(201, json={"id": "scr_99"})
        if request.method == "PUT" and path.endswith("/sites/site_1/custom_code"):
            puts.append((path, json.loads(request.content.decode("utf-8"))))
            return httpx.Response(200, json={"scripts": []})
        return httpx.Response(404)

    creds = ConnectorCredentials(provider=ConnectorType.WEBFLOW, api_url="site_1", access_token="wf_tok")
    conn = WebflowConnector(creds)
    p_seo = _patch("wf_1", target_url="https://acme.com/pricing", after="Transparent Pricing | Acme")
    p_ld = _patch("wf_2", title="Add Org Schema", op=PatchOperation.UPDATE_JSONLD, after='{"@type":"Organization"}')

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        r1 = await conn.apply_patch(p_seo, http_client=client)
        assert r1.success is True
        assert puts[0][1]["seo"]["title"] == "Transparent Pricing | Acme"

        rb1 = await conn.rollback_patch(p_seo, http_client=client)
        assert rb1.success is True
        assert puts[1][1]["seo"]["title"] == "Old Pricing"

        r2 = await conn.apply_patch(p_ld, http_client=client)
        assert r2.success is True
        assert puts[2][1]["scripts"][0]["id"] == "scr_99"

        rb2 = await conn.rollback_patch(p_ld, http_client=client)
        assert rb2.success is True
        assert puts[3][1]["scripts"] == []


@pytest.mark.asyncio
async def test_cloudflare_edge_kv_publish_and_instant_rollback(tmp_path, monkeypatch):
    store = RemediationStore(str(tmp_path / "cf.db"))
    rb = PatchRollbackEngine(store=store)
    monkeypatch.setattr("app.connectors.edge_seo.cloudflare_worker.rollback_engine", rb)

    kv_state = {}

    def handler(request: httpx.Request) -> httpx.Response:
        key = request.url.path.split("/values/")[-1]
        if request.method == "GET":
            if key in kv_state:
                return httpx.Response(200, text=kv_state[key])
            return httpx.Response(404, json={"success": False})
        if request.method == "PUT":
            kv_state[key] = request.content.decode("utf-8")
            return httpx.Response(200, json={"success": True})
        if request.method == "DELETE":
            kv_state.pop(key, None)
            return httpx.Response(200, json={"success": True})
        return httpx.Response(404)

    creds = ConnectorCredentials(
        provider=ConnectorType.CLOUDFLARE_EDGE,
        api_key="cf_tok",
        extra={"account_id": "acc_1", "namespace_id": "ns_1"},
    )
    conn = CloudflareEdgeConnector(creds)
    assert "HTMLRewriter" in render_edge_worker_js()

    p = _patch("cf_1", target_url="https://legacy.example.com/pricing", after="Edge Pricing Title")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        res = await conn.apply_patch(p, http_client=client)
        assert res.success is True
        assert len(kv_state) == 1
        stored = json.loads(next(iter(kv_state.values())))
        assert stored["title"] == "Edge Pricing Title"

        rb_res = await conn.rollback_patch(p, http_client=client)
        assert rb_res.success is True
        assert kv_state == {}


@pytest.mark.asyncio
async def test_outcome_scheduler_zero_fabrication_and_growth_board(tmp_path):
    db_file = str(tmp_path / "outcomes.db")
    rem_store = RemediationStore(db_file)
    sched = OutcomeAttributionScheduler(db_file)

    dep = rem_store.record_deployment(
        patch_id="pat_x",
        analysis_id="ana_2",
        org_id="org_2",
        integration_id="int_gh",
        provider="github",
        execution_mode="LIVE",
        status="DEPLOYED",
        target_resource="acme/web:pricing.tsx",
        credits_charged=5,
    )
    deployed_at = datetime.now(timezone.utc) - timedelta(days=31)
    jobs = sched.schedule_for_deployment(
        deployment_id=dep["deployment_id"],
        patch_id="pat_x",
        analysis_id="ana_2",
        org_id="org_2",
        target_url="https://example.com/pricing",
        deployed_at=deployed_at,
    )
    assert [j["milestone"] for j in jobs] == ["T+1d", "T+14d", "T+30d", "T+60d"]

    # T+1d technical certification passes
    t1 = await sched.evaluate_job(jobs[0]["job_id"], technical_verifier=lambda j: {"verified": True, "http_status": 200})
    assert t1["status"] == "COMPLETED"

    # T+14d with no GSC connected -> strictly CONNECTOR_REQUIRED (zero fabrication)
    t14 = await sched.evaluate_job(
        jobs[1]["job_id"],
        connected_override={"google_search_console": False, "google_analytics_4": False},
    )
    assert t14["status"] == "CONNECTOR_REQUIRED"
    assert "google_search_console" in t14["result"]["missing_connectors"]

    # T+30d with GSC + GA4 connected and real empirical deltas observed -> COMPLETED
    t30 = await sched.evaluate_job(
        jobs[2]["job_id"],
        connected_override={"google_search_console": True, "google_analytics_4": True},
        telemetry_reader=lambda j: {"clicks_delta": 142, "avg_position_delta": -3.2, "conversion_rate_lift_pct": 11.4},
    )
    assert t30["status"] == "COMPLETED"
    assert t30["result"]["observed"] is True
    assert t30["result"]["clicks_delta"] == 142

    board = sched.build_growth_board(org_id="org_2", analysis_id="ana_2", remediation_store_override=rem_store)
    assert board["kpis"]["fixes_deployed"] == 1
    assert board["kpis"]["technical_certified_count"] == 1
    assert board["kpis"]["verified_outcome_observations"] == 1
    assert board["kpis"]["connector_blocked_milestones"] == 1
    assert board["kpis"]["execution_credits_invested"] == 5
