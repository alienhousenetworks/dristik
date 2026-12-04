"""Phase 4 tests: Off-Page Authority & AI Citation Campaigns, Managed Agency Fulfillment Desk, and Client Approval Portal."""
from __future__ import annotations

import pytest

from app.api.routes.agency_desk import AgencyDeskStore
from app.authority_growth.campaign_engine import AuthorityCampaignEngine
from app.content_studio.pipeline import ContentStudioPipeline
from app.domain.enums import Category, PatchApprovalStatus, PatchOperation, PatchRiskLevel
from app.domain.models import RemediationPatch
from app.remediation.store import RemediationStore


def test_authority_campaign_engine_seed_pitch_proof_gate_and_csv(tmp_path):
    engine = AuthorityCampaignEngine(str(tmp_path / "auth.db"))

    seeded = engine.seed_from_audit(
        analysis_id="ana_4",
        org_id="org_4",
        website_url="https://acme.com",
        findings=[{"title": "GBP NAP inconsistency across directories", "category": "TRUST_AUTHORITY"}],
        cited_competitor_urls=[
            "https://g2.com/categories/seo-tools",
            "https://acme.com/about",  # own host must be skipped
        ],
        created_by="pr@acme.com",
    )
    assert len(seeded) == 2
    domains = {t["target_domain"] for t in seeded}
    assert "g2.com" in domains
    assert "acme.com" not in domains

    g2_target = next(t for t in seeded if t["target_domain"] == "g2.com")
    pitched = engine.generate_pitch(
        g2_target["campaign_id"], brand_name="Acme", canonical_url="https://acme.com/platform"
    )
    assert pitched["status"] == "PITCH_READY"
    assert "Acme" in pitched["pitch_subject"]

    # Marking VERIFIED without a live http(s) proof_url must fail
    rejected = engine.advance_status(g2_target["campaign_id"], status="VERIFIED", proof_url=None)
    assert rejected["success"] is False

    # Marking VERIFIED with a real live proof_url succeeds
    verified = engine.advance_status(
        g2_target["campaign_id"],
        status="VERIFIED",
        proof_url="https://g2.com/products/acme/reviews",
    )
    assert verified["success"] is True
    assert verified["target"]["status"] == "VERIFIED"

    csv_text = engine.export_csv(analysis_id="ana_4", org_id="org_4")
    assert "g2.com" in csv_text
    assert "VERIFIED" in csv_text


@pytest.mark.asyncio
async def test_agency_desk_packet_portal_and_cascading_client_approval(tmp_path, monkeypatch):
    db = str(tmp_path / "agency.db")
    desk = AgencyDeskStore(db)
    rem_store = RemediationStore(db)
    studio = ContentStudioPipeline(db)

    monkeypatch.setattr("app.api.routes.agency_desk.agency_desk_store", desk)
    monkeypatch.setattr("app.api.routes.agency_desk.remediation_store", rem_store)
    monkeypatch.setattr("app.api.routes.agency_desk.content_studio", studio)

    # Create 1 pending patch and 1 draft-ready content item
    p = RemediationPatch(
        patch_id="pat_p4_1",
        finding_id="fnd_p4_1",
        category=Category.SCHEMA,
        title="Add Organization JSON-LD",
        explanation="Entity schema",
        operation=PatchOperation.UPDATE_JSONLD,
        risk_level=PatchRiskLevel.HUMAN_APPROVAL,
        approval_status=PatchApprovalStatus.PENDING,
        after_snippet='{"@type":"Organization"}',
        metadata_payload={"org_id": "org_4", "analysis_id": "ana_4"},
    )
    rem_store.upsert_patch(p, analysis_id="ana_4", org_id="org_4")

    item = studio.create_item(
        analysis_id="ana_4",
        org_id="org_4",
        title="Answer Guide: Enterprise GEO",
        target_query="enterprise geo",
        created_by="qa@agency.com",
    )
    studio.build_draft_and_schema(item["item_id"])

    packet = desk.create_packet(
        analysis_id="ana_4",
        org_id="org_4",
        title="December Growth Deliverables",
        qa_reviewer="qa@agency.com",
        snapshot={"patch_ids": [p.patch_id], "content_item_ids": [item["item_id"]]},
        sla_days=3,
    )
    assert packet["status"] == "AWAITING_CLIENT"
    assert packet["share_token"].startswith("drk_")

    # Invoke client portal decision route handler directly
    from app.api.routes.agency_desk import ClientDecisionRequest, decide_client_approval_packet

    res = await decide_client_approval_packet(
        packet["share_token"],
        ClientDecisionRequest(decision="APPROVE", reviewer_email="cmo@client.com", notes="Looks great, ship it!"),
    )
    assert res["packet"]["status"] == "APPROVED"
    assert res["cascaded_approvals"] == {"patches": 1, "content_items": 1}
    assert rem_store.get_patch(p.patch_id).approval_status == PatchApprovalStatus.APPROVED
    assert studio.get_item(item["item_id"])["status"] == "APPROVED"


def test_fastapi_app_mounts_all_agency_routers():
    from app.main import app

    paths = set((app.openapi().get("paths") or {}).keys())
    assert "/api/v1/remediation/addons" in paths
    assert "/api/v1/remediation/sprints" in paths
    assert "/api/v1/remediation/growth-board/{analysis_id}" in paths
    assert "/api/v1/content-studio/{analysis_id}" in paths
    assert "/api/v1/cro-experiments/{analysis_id}" in paths
    assert "/api/v1/authority-growth/{analysis_id}" in paths
    assert "/api/v1/agency-desk/queue" in paths
    assert "/api/v1/agency-desk/portal/{share_token}" in paths


def test_payments_catalog_includes_execution_addons():
    from app.api.routes.platform.payments import _all_purchasable_plans

    ids = {p["id"]: p for p in _all_purchasable_plans()}
    assert "fix_pack_50" in ids and ids["fix_pack_50"]["credits"] == 50
    assert "autopilot_growth_monthly" in ids and ids["autopilot_growth_monthly"]["credits"] == 250
    assert "managed_agency_retainer" in ids and ids["managed_agency_retainer"]["credits"] == 1000


@pytest.mark.asyncio
async def test_scheduler_tick_processes_due_outcome_jobs(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from app.monitoring.outcome_scheduler import OutcomeAttributionScheduler
    from app.workers.scheduler import DristikScheduler

    sched_store = OutcomeAttributionScheduler(str(tmp_path / "tick_outcomes.db"))
    jobs = sched_store.schedule_for_deployment(
        deployment_id="dep_tick_1",
        patch_id="pat_tick_1",
        analysis_id="ana_tick",
        org_id="org_tick",
        target_url="https://example.com/pricing",
        deployed_at=datetime.now(timezone.utc) - timedelta(days=2),
    )
    assert len(sched_store.list_due_jobs()) == 1

    evaluated_ids = []

    async def _fake_eval(job_id: str):
        evaluated_ids.append(job_id)
        return {"job_id": job_id, "status": "COMPLETED"}

    monkeypatch.setattr(sched_store, "evaluate_job", _fake_eval)
    monkeypatch.setattr("app.monitoring.outcome_scheduler.outcome_scheduler", sched_store)

    worker = DristikScheduler(check_interval_seconds=60)
    monkeypatch.setattr(worker.service, "run_due_jobs", lambda limit=10: [])
    monkeypatch.setattr(worker, "_run_daily_serp_sync", lambda: _async_val(0))
    worker._last_serp_day = datetime.now(timezone.utc).date().isoformat()
    worker._last_weekly_week = f"{datetime.now(timezone.utc).year}-W{datetime.now(timezone.utc).isocalendar()[1]}"
    worker._last_monthly_month = f"{datetime.now(timezone.utc).year}-{datetime.now(timezone.utc).month:02d}"

    res = await worker.tick()
    assert evaluated_ids == [jobs[0]["job_id"]]
    assert "outcome_attribution_jobs_1" in res["tasks_executed"]


async def _async_val(val):
    return val
