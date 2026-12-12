"""The agency fulfilment queue loads for an org owner (it used to raise AttributeError)."""
import uuid

from fastapi.testclient import TestClient


def test_queue_scoped_to_org():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Desk Owner", "email": f"desk_{uuid.uuid4().hex[:8]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Desk {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200
    q = c.get("/api/v1/agency-desk/queue")
    assert q.status_code == 200, q.text
    assert set(q.json()["summary"]) == {"total", "awaiting_client", "approved", "revision_requested"}
