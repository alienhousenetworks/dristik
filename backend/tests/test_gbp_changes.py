"""GBP change workflow: approval, verified publish, rollback, failures (fake Google API)."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.workspace import gbp_changes

LOC = "accounts/1/locations/2"


class FakeGoogle:
    def __init__(self):
        self.description = "Old description"
        self.posts = {}
        self.calls = []
        self.reject_posts = False

    def request(self, method, url, *, headers=None, json_body=None, **_):
        assert headers["Authorization"] == "Bearer tok"
        self.calls.append((method, url))
        r = lambda code, payload=None: SimpleNamespace(status_code=code, payload=payload or {})  # noqa: E731
        if "accounts" in url and "mybusinessaccountmanagement" in url:
            return r(200, {"accounts": [{"name": "accounts/1"}]})
        if url.endswith("/locations?readMask=name,title,storefrontAddress"):
            return r(200, {"locations": [{"name": "locations/2", "title": "Acme Store", "storefrontAddress": {"addressLines": ["1 Main St"]}}]})
        if "locations/2?readMask=profile" in url:
            return r(200, {"profile": {"description": self.description}})
        if "updateMask=profile.description" in url:
            self.description = json_body["profile"]["description"]
            return r(200, {})
        if url.endswith("/localPosts") and method == "POST":
            if self.reject_posts:
                return r(400)
            name = f"{LOC}/localPosts/{len(self.posts) + 1}"
            self.posts[name] = json_body
            return r(200, {"name": name})
        if "/localPosts/" in url:
            name = url.split("/v4/")[1]
            if method == "DELETE":
                self.posts.pop(name, None)
                return r(200)
            return r(200, {**self.posts[name], "state": "LIVE"}) if name in self.posts else r(404)
        return r(404)


@pytest.fixture
def google(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    fake = FakeGoogle()
    state = {"connected": True}

    def session(org_id, domain):
        if not state["connected"]:
            raise gbp_changes.NotConnected("Connect Google Business Profile in Integrations to publish changes.")
        return "tok", fake

    monkeypatch.setattr(gbp_changes, "_session", session)
    fake.state = state
    return fake


def _client():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Gbp Owner", "email": f"gbp_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Gbp {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    return c, c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]


def test_description_lifecycle_with_verified_publish_and_rollback(google):
    c, pid = _client()
    base = f"/api/v1/projects/{pid}/gbp"
    assert c.get(f"{base}/locations").json()["locations"] == [{"location": LOC, "title": "Acme Store", "address": "1 Main St"}]
    ch = c.post(f"{base}/changes", json={"kind": "description", "location": LOC, "payload": {"description": "New, better description"}})
    assert ch.status_code == 201 and ch.json()["status"] == "draft"
    cid = ch.json()["change_id"]
    # Nothing reaches Google before approval
    assert c.post(f"{base}/changes/{cid}/publish").status_code == 400
    assert c.post(f"{base}/changes/{cid}/submit").json()["status"] == "submitted"
    assert c.patch(f"{base}/changes/{cid}", json={"payload": {"description": "x"}}).status_code == 400  # not editable now
    assert c.post(f"{base}/changes/{cid}/approve", json={}).status_code == 403  # author must acknowledge self-approval
    appr = c.post(f"{base}/changes/{cid}/approve", json={"acknowledge_self_approval": True}).json()
    assert appr["status"] == "approved" and appr["self_approved"] is True
    pub = c.post(f"{base}/changes/{cid}/publish").json()
    assert pub["status"] == "published" and pub["verified"] is True
    assert pub["before_state"] == {"description": "Old description"} and google.description == "New, better description"
    rb = c.post(f"{base}/changes/{cid}/rollback").json()
    assert rb["status"] == "rolled_back" and google.description == "Old description"
    events = [e["action"] for e in c.get(f"/api/v1/projects/{pid}/events").json().get("events", [])]
    assert {"gbp.drafted", "gbp.approved", "gbp.published", "gbp.rolled_back"} <= set(events)


def test_post_publish_failure_rejection_and_rollback(google):
    c, pid = _client()
    base = f"/api/v1/projects/{pid}/gbp/changes"
    payload = {"summary": "Spring sale! Call 555-123-4567", "call_to_action": {"action_type": "SHOP", "url": "https://acme.io/sale"}}
    ch = c.post(base, json={"kind": "post", "location": LOC, "payload": payload}).json()
    assert ch["warnings"] and "phone number" in ch["warnings"][0]
    cid = ch["change_id"]
    c.post(f"{base}/{cid}/submit")
    assert c.post(f"{base}/{cid}/reject", json={"reason": "Remove the phone number"}).json()["status"] == "rejected"
    edited = c.patch(f"{base}/{cid}", json={"payload": {**payload, "summary": "Spring sale!"}}).json()
    assert edited["status"] == "draft" and edited["warnings"] == []
    c.post(f"{base}/{cid}/submit")
    c.post(f"{base}/{cid}/approve", json={"acknowledge_self_approval": True})
    google.reject_posts = True
    failed = c.post(f"{base}/{cid}/publish").json()
    assert failed["status"] == "failed" and "HTTP 400" in failed["error"]

    ch2 = c.post(base, json={"kind": "post", "location": LOC, "payload": {"summary": "Hello"}}).json()["change_id"]
    google.reject_posts = False
    c.post(f"{base}/{ch2}/submit")
    c.post(f"{base}/{ch2}/approve", json={"acknowledge_self_approval": True})
    pub = c.post(f"{base}/{ch2}/publish").json()
    assert pub["verified"] is True and pub["resource_name"] in google.posts
    c.post(f"{base}/{ch2}/rollback")
    assert google.posts == {}


def test_validation_not_connected_and_isolation(google):
    c, pid = _client()
    base = f"/api/v1/projects/{pid}/gbp"
    bad = [
        {"kind": "tweet", "location": LOC, "payload": {}},
        {"kind": "post", "location": "locations/2", "payload": {"summary": "x"}},
        {"kind": "post", "location": LOC, "payload": {"summary": "x", "call_to_action": {"action_type": "SHOP", "url": "http://a.io"}}},
        {"kind": "description", "location": LOC, "payload": {"description": "x" * 751}},
        {"kind": "review_reply", "location": LOC, "payload": {"review_name": "accounts/9/locations/9/reviews/r1", "comment": "Thanks"}},
    ]
    for body in bad:
        assert c.post(f"{base}/changes", json=body).status_code == 400, body
    google.state["connected"] = False
    r = c.get(f"{base}/locations")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "NOT_CONNECTED"
    other, _ = _client()
    assert other.get(f"{base}/changes").status_code == 404
