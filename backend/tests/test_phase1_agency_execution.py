"""Phase 1 Total Agency Execution tests: durable store, execution credit metering, GitHub Sprint PRs, WordPress in-place updates, and real remote rollbacks."""
from __future__ import annotations

import base64
import json

import httpx
import pytest

from app.connectors.base.models import ConnectorCredentials
from app.connectors.github.client import GitHubClient
from app.connectors.github.remediation import GitHubRemediation
from app.connectors.wordpress.client import WordPressClient
from app.connectors.wordpress.remediation import WordPressRemediation
from app.domain.commercial.execution_addons import (
    ExecutionBillingGuard,
    credits_for_patch,
    list_execution_addons,
    quote_sprint_credits,
)
from app.domain.enums import Category, ConnectorType, PatchApprovalStatus, PatchOperation, PatchRiskLevel
from app.domain.models import RemediationPatch
from app.identity.store import IdentityStore
from app.remediation.rollback import PatchRollbackEngine
from app.remediation.store import RemediationStore


def _make_patch(
    patch_id: str,
    *,
    title: str = "Fix page title",
    operation: PatchOperation = PatchOperation.INSERT_HEAD,
    target_file: str = "src/pages/pricing.tsx",
    target_url: str = "https://example.com/pricing/",
    before: str = "<title>Old</title>",
    after: str = "<title>New Pricing | Example</title>",
) -> RemediationPatch:
    return RemediationPatch(
        patch_id=patch_id,
        finding_id=f"fnd_{patch_id}",
        category=Category.TECHNICAL_SEO,
        title=title,
        explanation=f"Automated remediation for {title}",
        operation=operation,
        risk_level=PatchRiskLevel.SAFE_AUTO,
        approval_status=PatchApprovalStatus.APPROVED,
        target_file=target_file,
        target_url=target_url,
        before_snippet=before,
        after_snippet=after,
        metadata_payload={"org_id": "org_1", "analysis_id": "ana_1"},
    )


def test_remediation_store_persists_across_restarts(tmp_path):
    db_file = tmp_path / "rem.db"
    store1 = RemediationStore(str(db_file))
    p = _make_patch("pat_001")
    store1.upsert_patch(p, analysis_id="ana_1", org_id="org_1")
    sprint = store1.create_sprint(
        analysis_id="ana_1",
        org_id="org_1",
        name="Dec Sprint",
        patch_ids=["pat_001"],
        credit_cost=5,
        created_by="owner@example.com",
    )
    store1.save_snapshot(
        patch_id="pat_001",
        platform="github",
        original_state={"pr_number": 42, "branch": "dristik/fix-pat_001"},
        org_id="org_1",
    )

    # Re-open from disk to prove durability
    store2 = RemediationStore(str(db_file))
    loaded_patch = store2.get_patch("pat_001")
    assert loaded_patch is not None
    assert loaded_patch.patch_id == "pat_001"
    loaded_sprint = store2.get_sprint(sprint["sprint_id"])
    assert loaded_sprint is not None and loaded_sprint["name"] == "Dec Sprint"
    snap = store2.get_latest_snapshot("pat_001")
    assert snap is not None and snap["original_state"]["pr_number"] == 42


def test_execution_credit_tariffs_and_atomic_debit_refund(tmp_path):
    meta_patch = _make_patch("p1", operation=PatchOperation.INSERT_HEAD)
    schema_patch = _make_patch("p2", title="Add JSON-LD Schema", operation=PatchOperation.UPDATE_JSONLD)
    content_patch = _make_patch("p3", title="Full Article Rewrite", operation=PatchOperation.INSERT_BODY)

    assert credits_for_patch(meta_patch) == 5
    assert credits_for_patch(schema_patch) == 8
    assert credits_for_patch(content_patch) == 15

    quote = quote_sprint_credits([meta_patch, schema_patch, content_patch])
    assert quote["raw_credits"] == 28
    assert quote["final_credits"] == 22  # 20% bundle discount
    assert len(list_execution_addons()) >= 4

    wallet = IdentityStore(str(tmp_path / "id.db"))
    org = wallet.create_organization("Acme", "acme")
    org_id = org["org_id"]
    starter = org["credit_balance"]
    billing = ExecutionBillingGuard(wallet_store=wallet)

    # Insufficient balance rejected atomically
    ok, bal = billing.authorize_and_debit(org_id=org_id, credits=starter + 5, reference_id="spr_1", note="Sprint")
    assert ok is False and bal == starter

    # Valid debit succeeds and idempotent refund restores exact balance
    charge = min(15, starter)
    ok, bal = billing.authorize_and_debit(org_id=org_id, credits=charge, reference_id="pat_1", note="Patch")
    assert ok is True and bal == starter - charge
    bal_after_refund = billing.refund(org_id=org_id, credits=charge, reference_id="pat_1", reason="Remote 500")
    assert bal_after_refund == starter
    # Calling refund a second time for same reference_id must not double-refund
    bal_after_dup = billing.refund(org_id=org_id, credits=charge, reference_id="pat_1", reason="Remote 500")
    assert bal_after_dup == starter


@pytest.mark.asyncio
async def test_github_surgical_sprint_pr_and_verified_rollback(tmp_path, monkeypatch):
    store = RemediationStore(str(tmp_path / "gh.db"))
    rb = PatchRollbackEngine(store=store)
    monkeypatch.setattr("app.connectors.github.remediation.rollback_engine", rb)

    captured_puts = []
    captured_pr_bodies = []
    closed_prs = []
    deleted_refs = []

    existing_file_b64 = base64.b64encode(b"export default function Page() { return <title>Old</title>; }").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path.endswith("/git/ref/heads/main"):
            return httpx.Response(200, json={"object": {"sha": "abc123"}})
        if request.method == "POST" and path.endswith("/git/refs"):
            return httpx.Response(201, json={"ref": "refs/heads/dristik/sprint-spr_1"})
        if request.method == "GET" and "/contents/src/pages/pricing.tsx" in path:
            return httpx.Response(200, json={"sha": "file_sha_1", "content": existing_file_b64})
        if request.method == "GET" and "/contents/" in path:
            return httpx.Response(404, json={"message": "Not Found"})
        if request.method == "PUT" and "/contents/" in path:
            body = json.loads(request.content.decode("utf-8"))
            decoded = base64.b64decode(body["content"]).decode("utf-8")
            captured_puts.append((path, decoded))
            return httpx.Response(200, json={"content": {"sha": "new_sha"}})
        if request.method == "POST" and path.endswith("/pulls"):
            body = json.loads(request.content.decode("utf-8"))
            captured_pr_bodies.append(body)
            return httpx.Response(201, json={"number": 77, "html_url": "https://github.com/acme/web/pull/77"})
        if request.method == "PATCH" and path.endswith("/pulls/77"):
            closed_prs.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"number": 77, "state": "closed"})
        if request.method == "DELETE" and "/git/refs/heads/" in path:
            deleted_refs.append(path)
            return httpx.Response(204)
        return httpx.Response(404)

    creds = ConnectorCredentials(provider=ConnectorType.GITHUB, repository="acme/web", github_token="ghp_test", branch="main")
    adapter = GitHubRemediation(GitHubClient(creds))

    p1 = _make_patch("pat_a", target_file="src/pages/pricing.tsx", before="<title>Old</title>", after="<title>New</title>")
    p2 = _make_patch("pat_b", title="Add Org Schema", target_file="public/schema.json", before="", after='{"@type":"Organization"}')

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        res = await adapter.apply_sprint([p1, p2], sprint_id="spr_1", sprint_name="Dec Sprint", http_client=client)
        assert res["success"] is True
        assert res["pr_number"] == 77
        assert len(res["committed_patch_ids"]) == 2
        # Verify p1 preserved surrounding TSX via surgical replacement instead of overwriting the file
        assert "export default function Page() { return <title>New</title>; }" in captured_puts[0][1]
        assert len(captured_pr_bodies) == 1

        # Verify real remote rollback closes PR #77 and deletes sprint branch
        rb_res = await adapter.rollback(p1, http_client=client)
        assert rb_res.success is True
        assert p1.approval_status == PatchApprovalStatus.ROLLED_BACK
        assert closed_prs == [{"state": "closed"}]
        assert any("dristik/sprint-spr_1" in ref for ref in deleted_refs)


@pytest.mark.asyncio
async def test_wordpress_in_place_update_and_verified_rollback(tmp_path, monkeypatch):
    store = RemediationStore(str(tmp_path / "wp.db"))
    rb = PatchRollbackEngine(store=store)
    monkeypatch.setattr("app.connectors.wordpress.remediation.rollback_engine", rb)
    monkeypatch.setattr("app.connectors.wordpress.remediation.is_safe_url", lambda url: (True, "ok"))

    wp_posts = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path.endswith("/wp-json/wp/v2/pages"):
            return httpx.Response(
                200,
                json=[{
                    "id": 99,
                    "link": "https://example.com/pricing/",
                    "content": {"raw": "<p>Original body</p>"},
                    "meta": {"_yoast_wpseo_title": "Old Title"},
                }],
            )
        if request.method == "POST" and path.endswith("/wp-json/wp/v2/pages/99"):
            body = json.loads(request.content.decode("utf-8"))
            wp_posts.append(body)
            # WordPress echoes the stored resource (edit context) in the update response.
            return httpx.Response(200, json={"id": 99, "link": "https://example.com/pricing/",
                                             "content": {"raw": body.get("content", "<p>Original body</p>")},
                                             "meta": body.get("meta", {"_yoast_wpseo_title": "Old Title"})})
        return httpx.Response(404)

    creds = ConnectorCredentials(
        provider=ConnectorType.WORDPRESS,
        api_url="https://example.com",
        username="admin",
        app_password="app-password",
    )
    adapter = WordPressRemediation(WordPressClient(creds))
    patch = _make_patch(
        "pat_wp1",
        title="Optimize Page Title",
        operation=PatchOperation.INSERT_HEAD,
        target_url="https://example.com/pricing/",
        after="New SEO Pricing Title | Example",
    )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        res = await adapter.apply(patch, http_client=client)
        assert res.success is True
        assert res.diff_summary["mode"] == "seo_title"
        assert res.diff_summary["wp_id"] == 99
        assert wp_posts[0]["meta"]["_yoast_wpseo_title"] == "New SEO Pricing Title | Example"

        # Rollback must restore exact previous meta & content on page 99
        rb_res = await adapter.rollback(patch, http_client=client)
        assert rb_res.success is True
        assert patch.approval_status == PatchApprovalStatus.ROLLED_BACK
        assert wp_posts[1]["meta"]["_yoast_wpseo_title"] == "Old Title"
        assert wp_posts[1]["content"] == "<p>Original body</p>"
