"""Phase 3 tests: Content & AEO Production Studio and CRO Experimentation Orchestrator."""
from __future__ import annotations

import json

import httpx
import pytest

from app.connectors.base.models import PatchApplicationResult
from app.content_studio.pipeline import CONTENT_PUBLISH_CREDITS, ContentStudioPipeline
from app.cro.experiment_orchestrator import CROExperimentOrchestrator
from app.domain.commercial.execution_addons import ExecutionBillingGuard
from app.domain.enums import ConnectorType
from app.identity.store import IdentityStore
from app.monitoring.outcome_scheduler import OutcomeAttributionScheduler
from app.remediation.store import RemediationStore


class _StubConnector:
    def __init__(self, should_succeed: bool = True):
        self.should_succeed = should_succeed
        self.received_patches = []

    async def apply_patch(self, patch):
        self.received_patches.append(patch)
        return PatchApplicationResult(
            success=self.should_succeed,
            patch_id=patch.patch_id,
            provider=ConnectorType.WORDPRESS,
            applied_at="2026-12-04T00:00:00Z",
            target_resource="https://example.com/answer-guide-missing-faq-schema/",
            execution_mode="LIVE",
            message="Published draft" if self.should_succeed else "Remote 500",
        )


@pytest.mark.asyncio
async def test_content_studio_brief_draft_publish_indexnow_and_refund(tmp_path):
    db = str(tmp_path / "studio.db")
    studio = ContentStudioPipeline(db)
    sched = OutcomeAttributionScheduler(db)
    wallet = IdentityStore(str(tmp_path / "wallet.db"))
    org = wallet.create_organization("Studio Org", "studio-org")
    org_id = org["org_id"]
    wallet.add_credits(org_id, 50, entry_type="PURCHASE", reference_id="topup_1")
    start_bal = wallet.get_credit_balance(org_id)
    billing = ExecutionBillingGuard(wallet_store=wallet)

    items = studio.generate_calendar_from_findings(
        analysis_id="ana_3",
        org_id=org_id,
        website_url="https://example.com",
        findings=[{"finding_id": "f1", "title": "Missing FAQ Schema", "recommendation": "Publish direct Q&A guide."}],
        created_by="editor@example.com",
    )
    assert len(items) == 1
    item_id = items[0]["item_id"]

    # Draft + JSON-LD generation
    drafted = studio.build_draft_and_schema(item_id)
    assert drafted["status"] == "DRAFT_READY"
    schema = json.loads(drafted["schema_jsonld"])
    assert any(node.get("@type") == "FAQPage" for node in schema["@graph"])

    # Unapproved publish is blocked
    blocked = await studio.publish_item(
        item_id=item_id, connector=_StubConnector(True), org_id=org_id, billing_guard=billing, scheduler=sched
    )
    assert blocked["success"] is False and blocked["code"] == "NOT_APPROVED"

    studio.approve_item(item_id)

    # Failed remote publish auto-refunds credits
    failed = await studio.publish_item(
        item_id=item_id, connector=_StubConnector(False), org_id=org_id, billing_guard=billing, scheduler=sched
    )
    assert failed["success"] is False and failed["credits_charged"] == 0
    assert wallet.get_credit_balance(org_id) == start_bal

    # Successful publish charges 15 credits, pings IndexNow, and queues T+1/14/30/60d attribution
    indexnow_calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        indexnow_calls.append(json.loads(req.content.decode("utf-8")))
        return httpx.Response(200)

    conn = _StubConnector(True)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        res = await studio.publish_item(
            item_id=item_id,
            connector=conn,
            org_id=org_id,
            indexnow_key="idx_key_123",
            billing_guard=billing,
            scheduler=sched,
            http_client=client,
        )
    assert res["success"] is True
    assert res["credits_charged"] == CONTENT_PUBLISH_CREDITS
    assert res["indexnow_status"] == "PINGED"
    assert len(indexnow_calls) == 1
    assert wallet.get_credit_balance(org_id) == start_bal - CONTENT_PUBLISH_CREDITS
    assert len(sched.list_jobs(org_id=org_id, analysis_id="ana_3")) == 4


def test_cro_experiment_orchestrator_srm_power_winner_and_promotion(tmp_path):
    db = str(tmp_path / "cro.db")
    orch = CROExperimentOrchestrator(db)
    rem_store = RemediationStore(db)

    exp = orch.create_experiment(
        analysis_id="ana_3",
        org_id="org_3",
        name="Pricing Sticky CTA",
        hypothesis="Adding sticky CTA with trust badges increases trial signups by 20%.",
        target_url="https://example.com/pricing",
        baseline_cr=0.05,
        relative_mde=0.20,
        variant_patch_snippet="<button class='sticky-cta'>Start Free Trial</button>",
        created_by="cro@example.com",
    )
    assert exp["status"] == "DRAFT"
    assert exp["required_sample_per_variant"] > 500

    # Launch on GrowthBook via mocked HTTP post
    launch = orch.launch_experiment(
        exp["exp_id"],
        provider="growthbook",
        api_key="gb_test",
        http_post=lambda url, headers, json: (201, {"experiment": {"id": "gb_exp_99"}}),
    )
    assert launch["success"] is True
    assert launch["experiment"]["status"] == "RUNNING"
    assert launch["experiment"]["external_experiment_id"] == "gb_exp_99"

    # Severe split imbalance triggers SRM gate
    srm = orch.evaluate_readout(
        exp["exp_id"],
        control_visitors=5000,
        control_conversions=250,
        variant_visitors=3500,
        variant_conversions=220,
    )
    assert srm["status"] == "STOPPED_SRM"

    # Underpowered sample stays RUNNING (never declares premature winner)
    under = orch.evaluate_readout(
        exp["exp_id"],
        control_visitors=100,
        control_conversions=5,
        variant_visitors=100,
        variant_conversions=12,
    )
    assert under["status"] == "RUNNING"

    # Statistically powered clear winner moves to WINNER_PENDING_APPROVAL (requires human approval)
    req_n = exp["required_sample_per_variant"] + 500
    winner = orch.evaluate_readout(
        exp["exp_id"],
        control_visitors=req_n,
        control_conversions=int(req_n * 0.05),
        variant_visitors=req_n,
        variant_conversions=int(req_n * 0.068),
    )
    assert winner["status"] == "WINNER_PENDING_APPROVAL"
    assert winner["readout"]["p_value"] < 0.05

    # Human promotion turns winner into permanent approved RemediationPatch
    # Rollout authorization: refused without a rollback plan, and typed-in numbers need acknowledgement.
    refused = orch.promote_winner_to_patch(exp["exp_id"], approver_email="head@example.com", patch_store=rem_store)
    assert refused["code"] == "ROLLBACK_PLAN_REQUIRED"
    refused = orch.promote_winner_to_patch(exp["exp_id"], approver_email="head@example.com", patch_store=rem_store,
                                           rollback_plan="Disable the flag in GrowthBook.")
    assert refused["code"] == "MANUAL_READOUT_NOT_ACKNOWLEDGED"
    blocked = orch.promote_winner_to_patch(exp["exp_id"], approver_email="head@example.com", patch_store=rem_store,
                                           rollback_plan="Disable the flag in GrowthBook.", guardrail_breached=True)
    assert blocked["code"] == "GUARDRAIL_BREACHED"
    # Typed-in numbers carry no measured guardrail: the approver must confirm they checked them.
    refused = orch.promote_winner_to_patch(exp["exp_id"], approver_email="head@example.com", patch_store=rem_store,
                                           rollback_plan="Disable the flag in GrowthBook.", acknowledge_manual_readout=True)
    assert refused["code"] == "GUARDRAILS_NOT_MEASURED"
    promoted = orch.promote_winner_to_patch(
        exp["exp_id"], approver_email="head@example.com", patch_store=rem_store,
        rollback_plan="Disable the flag in GrowthBook.", acknowledge_manual_readout=True,
        acknowledge_unmeasured_guardrails=True,
    )
    assert promoted["success"] is True
    assert promoted["experiment"]["authorization"]["rollback_plan"] == "Disable the flag in GrowthBook."
    assert promoted["experiment"]["readout"]["evidence_class"] == "USER_REPORTED"
    assert promoted["experiment"]["status"] == "ROLLED_OUT"
    saved_patch = rem_store.get_patch(promoted["experiment"]["promoted_patch_id"])
    assert saved_patch is not None
    assert "sticky-cta" in (saved_patch.after_snippet or "")
