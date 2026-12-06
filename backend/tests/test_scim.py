"""SCIM 2.0: bearer-token auth, real member provisioning, Okta/Entra PATCH, role groups, owner guard, isolation."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

BASE = "/api/v1/scim/v2"


@pytest.fixture
def owner():
    from app.main import app

    c = TestClient(app)
    email = f"own_{uuid.uuid4().hex[:10]}@example.com"
    r = c.post("/api/v1/auth/signup", json={"full_name": "Org Owner", "email": email, "password": "OwnerPass1",
                                            "organization_name": f"Scim {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    tok = c.post("/api/v1/orgs/scim/tokens").json()
    assert tok["bearer_token"].startswith("drk_scim_")
    idp = TestClient(app)  # the identity provider has no session, only the token
    idp.headers["Authorization"] = f"Bearer {tok['bearer_token']}"
    return c, idp, tok, email


def _new_user(idp, email=None, **extra):
    email = email or f"u_{uuid.uuid4().hex[:8]}@example.com"
    r = idp.post(f"{BASE}/Users", json={"schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"], "userName": email,
                                        "name": {"givenName": "Ada", "familyName": "Lovelace"}, "externalId": "okta-1", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def test_auth_required_and_session_not_accepted(owner):
    c, idp, tok, _ = owner
    from app.main import app

    assert TestClient(app).get(f"{BASE}/Users").status_code == 401
    r = c.get(f"{BASE}/Users")  # an admin's session cookie is not a SCIM credential
    assert r.status_code == 401 and r.json()["schemas"] == ["urn:ietf:params:scim:api:messages:2.0:Error"]
    assert idp.get(f"{BASE}/ServiceProviderConfig").json()["patch"]["supported"] is True


def test_provision_filter_and_deactivate(owner):
    c, idp, _, _ = owner
    u = _new_user(idp, email="Ada@Example.com")
    assert u["userName"] == "ada@example.com" and u["active"] is True and u["externalId"] == "okta-1"
    assert u["groups"][0]["value"] == "viewer" and u["displayName"] == "Ada Lovelace"
    # the user is a real member of the org
    from app.identity.store import get_store

    real = get_store().get_user(u["id"])
    assert real is not None and real.email == "ada@example.com" and real.role.value == "viewer" and real.is_active

    found = idp.get(f"{BASE}/Users", params={"filter": 'userName eq "ada@example.com"'}).json()
    assert found["totalResults"] == 1 and found["Resources"][0]["id"] == u["id"]
    assert idp.get(f"{BASE}/Users", params={"filter": 'externalId eq "okta-1"'}).json()["totalResults"] == 1
    assert idp.get(f"{BASE}/Users", params={"filter": 'title co "x"'}).status_code == 400
    assert idp.post(f"{BASE}/Users", json={"userName": "ada@example.com"}).status_code == 409

    # Okta style deactivate
    r = idp.patch(f"{BASE}/Users/{u['id']}", json={"schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
                                                   "Operations": [{"op": "replace", "value": {"active": False}}]})
    assert r.status_code == 200 and r.json()["active"] is False
    # still listed (inactive) so the IdP can reactivate; Entra style with string boolean
    r = idp.patch(f"{BASE}/Users/{u['id']}", json={"Operations": [{"op": "Replace", "path": "active", "value": "True"}]})
    assert r.json()["active"] is True
    r = idp.patch(f"{BASE}/Users/{u['id']}", json={"Operations": [{"op": "replace", "path": "name.familyName", "value": "Byron"}]})
    assert r.json()["displayName"] == "Ada Byron"
    assert idp.patch(f"{BASE}/Users/{u['id']}", json={"Operations": [{"op": "replace", "path": "userName", "value": "x@y.com"}]}).status_code == 400
    assert idp.delete(f"{BASE}/Users/{u['id']}").status_code == 204
    assert idp.get(f"{BASE}/Users/{u['id']}").json()["active"] is False


def test_groups_are_roles_and_owner_is_protected(owner):
    c, idp, _, owner_email = owner
    u = _new_user(idp)
    r = idp.patch(f"{BASE}/Groups/analyst", json={"Operations": [{"op": "add", "path": "members", "value": [{"value": u["id"]}]}]})
    assert r.status_code == 200 and [m["value"] for m in r.json()["members"]] == [u["id"]]
    assert idp.get(f"{BASE}/Users/{u['id']}").json()["roles"][0]["value"] == "analyst"
    idp.patch(f"{BASE}/Groups/analyst", json={"Operations": [{"op": "remove", "path": f'members[value eq "{u["id"]}"]'}]})
    assert idp.get(f"{BASE}/Users/{u['id']}").json()["roles"][0]["value"] == "viewer"
    assert idp.post(f"{BASE}/Groups", json={"displayName": "x"}).status_code == 400
    assert idp.get(f"{BASE}/Groups/owner").status_code == 404

    own = idp.get(f"{BASE}/Users", params={"filter": f'userName eq "{owner_email}"'}).json()["Resources"][0]
    r = idp.patch(f"{BASE}/Users/{own['id']}", json={"Operations": [{"op": "replace", "value": {"active": False}}]})
    assert r.status_code == 400 and r.json()["scimType"] == "mutability"
    assert idp.delete(f"{BASE}/Users/{own['id']}").status_code == 400


def test_tenant_isolation_and_revocation(owner):
    c, idp, tok, _ = owner
    u = _new_user(idp)
    from app.main import app

    other = TestClient(app)
    other.post("/api/v1/auth/signup", json={"full_name": "Other Owner", "email": f"o_{uuid.uuid4().hex[:8]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Other {uuid.uuid4().hex[:6]}"})
    other_idp = TestClient(app)
    other_idp.headers["Authorization"] = f"Bearer {other.post('/api/v1/orgs/scim/tokens').json()['bearer_token']}"
    assert other_idp.get(f"{BASE}/Users/{u['id']}").status_code == 404
    assert other_idp.delete(f"{BASE}/Users/{u['id']}").status_code == 404

    status = c.get("/api/v1/orgs/scim").json()
    assert status["provisioned_users"] == 1 and "bearer_token" not in str(status["tokens"])
    assert c.delete(f"/api/v1/orgs/scim/tokens/{tok['token_id']}").json()["revoked"] is True
    assert idp.get(f"{BASE}/Users").status_code == 401
