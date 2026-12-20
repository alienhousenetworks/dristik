"""Write endpoints enforce a role permission, not just a signed-in session.

Read-only roles (viewer, auditor) must be refused with 403 on every route that changes data,
spends provider credits, or connects external systems. Roles holding the permission must get past
the permission check (any status other than 401/403).
"""
from __future__ import annotations

import re

import pytest
from starlette.testclient import TestClient

from app.domain.enums import UserRole
from app.identity.authorizer import Authorizer, UserIdentity
from app.identity.deps import get_current_user_optional
from app.main import app

# (endpoint function name, HTTP method, required permission)
GUARDED = [
    ("update_finding_state", "PATCH", "findings:assign"),
    ("create_remediation_task", "POST", "findings:assign"),
    ("update_remediation_task", "PATCH", "findings:assign"),
    ("run_task_verification", "POST", "audit:create"),
    ("generate_content_brief_endpoint", "POST", "audit:create"),
    ("cancel_audit", "POST", "audit:create"),
    ("resume_audit", "POST", "audit:create"),
    ("create_business_profile", "POST", "audit:create"),
    ("update_business_profile", "PUT", "audit:create"),
    ("create_goal", "POST", "audit:create"),
    ("validate_goal", "POST", "audit:create"),
    ("evaluate_experiment_results", "POST", "audit:create"),
    ("create_cro_report", "POST", "audit:create"),
    ("evaluate_query_bank_endpoint", "POST", "audit:create"),
    ("evaluate_dynamic_sandbox_100", "POST", "audit:create"),
    ("run_geo_pipeline_snapshot", "POST", "audit:create"),
    ("manual_samples_import_endpoint", "POST", "audit:create"),
    ("analyze_live_draft", "POST", "audit:create"),
    ("repurpose_content_item", "POST", "audit:create"),
    ("invite_member", "POST", "staff:invite"),
    ("change_role", "PATCH", "team:manage"),
    ("remove_member", "DELETE", "staff:remove"),
    ("add_tracked_keyword", "POST", "audit:create"),
    ("remove_tracked_keyword", "DELETE", "audit:create"),
    ("sync_project_keywords", "POST", "audit:create"),
    ("evaluate_keyword_gap", "POST", "audit:create"),
    ("save_profile", "POST", "audit:create"),
    ("set_schedule", "PATCH", "audit:create"),
    ("run_now", "POST", "audit:create"),
    ("review_backlink_disavow", "POST", "findings:approve"),
    ("authorize_experiment_rollout", "POST", "patches:approve"),
    ("refresh_behavior", "POST", "audit:create"),
    ("generate_audit_deliverables_manifest", "POST", "audit:create"),
    ("simulate_ai_search", "POST", "audit:create"),
    ("generate_audit_dynamic_sandbox", "POST", "audit:create"),
    ("run_patch_requery", "POST", "audit:create"),
    ("run_competitor_bakeoff", "POST", "audit:create"),
    ("admin_grant_credits", "POST", "system:manage"),
    ("grounded_content_draft", "POST", "audit:create"),
    ("chat_with_connect", "POST", "org:manage"),
    ("connect_gsc", "POST", "org:manage"),
    ("connect_ga4", "POST", "org:manage"),
    ("oauth_start", "POST", "org:manage"),
    ("connect_api_key", "POST", "org:manage"),
    ("disconnect", "POST", "org:manage"),
    ("select_property", "POST", "org:manage"),
    ("save_brand", "PUT", "org:manage"),
    ("save_competitors", "PUT", "org:manage"),
    ("save_local", "PUT", "org:manage"),
    ("sync", "POST", "audit:create"),
    ("test_connection", "POST", "org:manage"),
    ("probe_platform_key", "POST", "system:manage"),
    ("verify_patch", "POST", "audit:create"),
    ("verify_finding_remediation", "POST", "audit:create"),
    ("verify_all_findings_remediation", "POST", "audit:create"),
    ("approve_aeo_remediation", "POST", "patches:approve"),
    ("execute_aeo_remediation", "POST", "patches:approve"),
    ("verify_aeo_remediation", "POST", "audit:create"),
    ("create_github_pr_endpoint", "POST", "patches:export_pr"),
    ("create_jira_issue_endpoint", "POST", "patches:export_pr"),
    ("create_linear_issue_endpoint", "POST", "patches:export_pr"),
]


_SCHEMA: dict = {}


def _route_paths(func_name: str, method: str) -> list[str]:
    """Mounted paths for an endpoint, found by FastAPI's operation id (name + path + method)."""
    if not _SCHEMA:
        _SCHEMA.update(app.openapi())
    paths = []
    for path, ops in _SCHEMA["paths"].items():
        op = ops.get(method.lower())
        if op and op.get("operationId") == re.sub(r"\W", "_", f"{func_name}{path}") + f"_{method.lower()}":
            paths.append(re.sub(r"\{[^}]+\}", "x", path))
    hint = PATH_HINTS.get(func_name)
    return [p for p in paths if hint in p] if hint else paths


# Endpoint names shared by more than one router.
PATH_HINTS = {"sync": "/external-authority/"}


def _as(role: UserRole):
    user = UserIdentity(user_id=f"usr_{role.value}", org_id="org_rbac", email=f"{role.value}@rbac.test", role=role)
    app.dependency_overrides[get_current_user_optional] = lambda: user
    return user


@pytest.fixture
def client():
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.pop(get_current_user_optional, None)


@pytest.mark.parametrize("func_name,method,permission", GUARDED, ids=[g[0] for g in GUARDED])
def test_route_is_mounted_and_refuses_read_only_roles(client, func_name, method, permission):
    paths = _route_paths(func_name, method)
    assert paths, f"{method} route for {func_name} is not mounted"
    for role in (UserRole.VIEWER, UserRole.AUDITOR):
        if Authorizer.has_permission(role, permission):
            continue
        _as(role)
        res = client.request(method, paths[0], json={})
        assert res.status_code == 403, f"{role.value} reached {method} {paths[0]}: {res.status_code}"


@pytest.mark.parametrize("func_name,method,permission", GUARDED, ids=[g[0] for g in GUARDED])
def test_role_with_permission_passes_the_check(client, func_name, method, permission):
    role = next(r for r in (UserRole.ANALYST, UserRole.ADMIN, UserRole.OWNER, UserRole.SYSTEM_ADMIN)
                if Authorizer.has_permission(r, permission))
    _as(role)
    path = _route_paths(func_name, method)[0]
    res = client.request(method, path, json={})
    detail = res.json().get("detail") if res.headers.get("content-type", "").startswith("application/json") else None
    assert not (res.status_code == 403 and detail == "You do not have permission to do that."), (
        f"{role.value} holds {permission} but was refused on {method} {path}"
    )
    assert res.status_code != 401


def test_admin_cannot_issue_an_owner_level_ai_connection(client):
    _as(UserRole.ADMIN)
    res = client.post("/api/v1/connect/ai-connections", json={"name": "Claude", "grant_profile": "full_access"})
    assert res.status_code == 403
    assert "narrower profile" in res.json()["detail"]


def test_admin_can_issue_a_connection_within_their_role(client):
    _as(UserRole.ADMIN)
    res = client.post("/api/v1/connect/ai-connections", json={"name": "Claude", "grant_profile": "workflow_admin"})
    assert res.status_code == 201, res.text


def test_ai_connection_defaults_to_read_only(client):
    _as(UserRole.OWNER)
    res = client.post("/api/v1/connect/ai-connections", json={"name": "Claude"})
    assert res.status_code == 201, res.text
    assert res.json()["grant_profile"] == "read_only"
