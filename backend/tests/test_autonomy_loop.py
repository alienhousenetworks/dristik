import pytest

from app.domain.enums import Category, PatchApprovalStatus, PatchOperation, PatchRiskLevel
from app.domain.models import RemediationPatch
from app.remediation.autonomy import AutonomyControlPlane, AutonomyLevel
from app.remediation.deployment_governance import DeploymentGovernanceEngine
from app.remediation.models import ApprovalTier, PatchType, RollbackPatch, UniversalPatch
from app.remediation.rollback import PatchRollbackEngine
from app.remediation.store import RemediationStore


def _make_remediation_patch(patch_id: str, *, schema_type: str = "FAQPage", category=Category.SCHEMA) -> RemediationPatch:
    return RemediationPatch(
        patch_id=patch_id,
        finding_id="F1",
        title="Add FAQ schema",
        category=category,
        operation=PatchOperation.UPDATE_JSONLD,
        risk_level=PatchRiskLevel.SAFE_AUTO,
        approval_status=PatchApprovalStatus.PENDING,
        target_url="https://example.com/faq",
        after_snippet='<script type="application/ld+json">{"@type":"FAQPage"}</script>',
        explanation="Add FAQPage structured data",
        metadata_payload={"schema_type": schema_type, "org_id": "org_1"},
    )


def test_governance_persists_across_restarts(tmp_path):
    db_file = str(tmp_path / "gov.db")
    gov1 = DeploymentGovernanceEngine(database_path=db_file)
    patch = UniversalPatch(
        patch_id="P_META_1",
        task_id="T_1",
        patch_type=PatchType.METADATA,
        original_code="<title>Old</title>",
        proposed_code="<title>New</title>",
        file_path="index.html",
        change_explanation="Improve title clarity",
        related_finding_id="F_META_1",
        rollback_patch=RollbackPatch(
            rollback_id="RB_META_1",
            patch_id="P_META_1",
            file_path="index.html",
            original_code="<title>Old</title>",
            rollback_code="<title>Old</title>",
            instructions="Revert title tag",
        ),
    )
    called = []
    entry = gov1.authorize_and_deploy(
        patch=patch,
        target_environment="PRODUCTION",
        authorizer="ops@example.com",
        user_tier=ApprovalTier.DEPLOY_TO_PRODUCTION,
        deploy_fn=lambda p, env: (called.append((p.patch_id, env)) or {"success": True, "message": "Applied live"}),
    )
    assert called == [("P_META_1", "PRODUCTION")]
    assert entry.status == "SUCCESS"
    assert entry.details == "Applied live"

    # Fresh instance loads durable logs & approvals
    gov2 = DeploymentGovernanceEngine(database_path=db_file)
    assert len(gov2.deployment_logs) == 1
    assert gov2.deployment_logs[0].deployment_id == entry.deployment_id
    assert len(gov2.approval_history) == 1


def test_autonomy_policy_earned_trust_and_hard_blocks(tmp_path, monkeypatch):
    monkeypatch.delenv("DRISTIK_AUTONOMY_KILL_SWITCH", raising=False)
    db_file = str(tmp_path / "autonomy.db")
    store = RemediationStore(database_path=db_file)
    ctrl = AutonomyControlPlane(database_path=db_file, rb_engine=PatchRollbackEngine(store=store))

    faq_patch = _make_remediation_patch("P_FAQ", schema_type="FAQPage")
    redirect_patch = _make_remediation_patch("P_RED", schema_type="redirect", category=Category.TECHNICAL_SEO)

    # Hard-blocked regardless of policy or track record
    ctrl.set_policy("org_1", enabled=True, max_auto_edits_per_day=5)
    d_red = ctrl.evaluate_policy(
        "org_1",
        redirect_patch,
        track_record={"technical_seo:redirect": {"measured": 10, "improved": 10, "declined": 0, "mixed": 0, "harm_rate": 0.0}},
    )
    assert d_red.level == AutonomyLevel.L4_HARD_BLOCKED
    assert not d_red.allowed_auto_apply

    # Needs >= 3 measured wins before L2
    d_cold = ctrl.evaluate_policy("org_1", faq_patch, track_record={"schema:faqpage": {"measured": 2, "improved": 2, "harm_rate": 0.0}})
    assert d_cold.level == AutonomyLevel.L1_DRAFT_PR
    assert not d_cold.allowed_auto_apply

    # Promoted to L2 with 3 wins & 0 harms
    d_win = ctrl.evaluate_policy("org_1", faq_patch, track_record={"schema:faqpage": {"measured": 3, "improved": 3, "harm_rate": 0.0}})
    assert d_win.level == AutonomyLevel.L2_BOUNDED_AUTO
    assert d_win.allowed_auto_apply

    # Global kill switch overrides everything non-hard-blocked
    monkeypatch.setenv("DRISTIK_AUTONOMY_KILL_SWITCH", "true")
    d_kill = ctrl.evaluate_policy("org_1", faq_patch, track_record={"schema:faqpage": {"measured": 5, "improved": 5, "harm_rate": 0.0}})
    assert d_kill.level == AutonomyLevel.L0_OBSERVE
    assert not d_kill.allowed_auto_apply


@pytest.mark.asyncio
async def test_circuit_breaker_certifies_and_auto_rolls_back_on_regression(tmp_path, monkeypatch):
    monkeypatch.delenv("DRISTIK_AUTONOMY_KILL_SWITCH", raising=False)
    db_file = str(tmp_path / "cb.db")
    store = RemediationStore(database_path=db_file)
    ctrl = AutonomyControlPlane(database_path=db_file, rb_engine=PatchRollbackEngine(store=store))
    ctrl.set_policy("org_1", enabled=True, max_auto_edits_per_day=5)

    good_record = {"schema:faqpage": {"measured": 4, "improved": 4, "harm_rate": 0.0}}

    # 1. Happy path: snapshot -> apply -> verify -> CERTIFIED
    p_ok = _make_remediation_patch("P_OK")
    res_ok = await ctrl.execute_with_circuit_breaker(
        org_id="org_1",
        patch=p_ok,
        pre_state={"platform": "wordpress", "html": "<h1>Before</h1>"},
        apply_fn=lambda: {"success": True},
        verify_fn=lambda: {"passed": True},
        rollback_fn=lambda: pytest.fail("Should not rollback when verification passes"),
        track_record=good_record,
    )
    assert res_ok["status"] == "CERTIFIED"
    assert res_ok["snapshot_id"]
    assert not res_ok["rolled_back"]

    # 2. Regression path: snapshot -> apply -> verify fails -> auto-rollback + pause fix_type
    p_bad = _make_remediation_patch("P_BAD")
    rolled_back = []
    res_bad = await ctrl.execute_with_circuit_breaker(
        org_id="org_1",
        patch=p_bad,
        pre_state={"platform": "wordpress", "html": "<h1>Before</h1>"},
        apply_fn=lambda: {"success": True},
        verify_fn=lambda: {"passed": False, "error": "schema invalid"},
        rollback_fn=lambda: (rolled_back.append(True) or {"success": True, "message": "Reverted"}),
        track_record=good_record,
    )
    assert rolled_back == [True]
    assert res_bad["status"] == "ROLLED_BACK"
    assert res_bad["rolled_back"] is True
    assert res_bad["remote_confirmed_rollback"] is True
    assert p_bad.approval_status == PatchApprovalStatus.ROLLED_BACK

    # Subsequent attempt is automatically paused for this org
    d_paused = ctrl.evaluate_policy("org_1", _make_remediation_patch("P_NEXT"), track_record=good_record)
    assert not d_paused.allowed_auto_apply
    assert "paused" in d_paused.reason.lower()
    assert len(ctrl.list_actions("org_1")) == 2
