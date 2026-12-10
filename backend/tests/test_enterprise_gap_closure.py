"""End-to-end verification tests for Workstreams 1–5 (Semrush & Enterprise Gap Closure)."""
from __future__ import annotations

import os
import tempfile

import pytest

from app.api.routes.agency_desk import AgencyDeskStore, _assert_portal_token_valid
from app.authority_growth.campaign_engine import AuthorityCampaignEngine
from app.content_studio.pipeline import ContentStudioPipeline
from app.core.security.ssrf import is_safe_url
from app.identity import api_keys, sso
from app.identity.tenancy import white_label
from app.reports import custom_reports
from app.research import local_geogrid
from app.workers.queue import DurableJobQueue
from app.workspace import content_decay, store as workspace_store
from app.workspace.store import ProjectRegistry


def _temp_registry(tmp: str) -> ProjectRegistry:
    reg = ProjectRegistry(db_path=os.path.join(tmp, "projects.db"))
    workspace_store._registry = reg
    return reg


def test_content_optimizer_repurpose_and_schedule():
    with tempfile.TemporaryDirectory() as tmp:
        cs = ContentStudioPipeline(database_path=os.path.join(tmp, "cs.db"))
        item = cs.create_item(
            analysis_id="an_1",
            org_id="org_1",
            title="Enterprise SEO Platform Guide",
            target_query="enterprise seo platform",
            target_url="https://example.com/seo-guide",
            created_by="u1",
        )
        draft = cs.build_draft_and_schema(item["item_id"])
        assert draft is not None
        assert "score" in draft["lint"]
        assert draft["lint"]["word_count"] > 0

        sched = cs.update_schedule(item["item_id"], scheduled_for="2026-12-20", assignee="alice", status="SCHEDULED")
        assert sched["status"] == "SCHEDULED"
        assert sched["assignee"] == "alice"

        rep = cs.repurpose_item(item["item_id"], formats=["linkedin", "newsletter", "gbp_post", "youtube_script"])
        assert set(rep["assets"].keys()) == {"linkedin", "newsletter", "gbp_post", "youtube_script"}


def test_content_decay_reuses_search_performance(monkeypatch):
    monkeypatch.setattr(
        "app.workspace.search_performance.build",
        lambda org_id, project, period_days=28: {
            "pages": {
                "rows": [
                    {"url": "https://acme.com/old-post", "clicks": 40, "previous_clicks": 100, "clicks_change_pct": -60.0},
                    {"url": "https://acme.com/healthy", "clicks": 120, "previous_clicks": 100, "clicks_change_pct": 20.0},
                ]
            }
        },
    )
    out = content_decay.detect_content_decay({"org_id": "o1", "project_id": "p1", "primary_domain": "acme.com"})
    assert out["status"] == "MEASURED"
    assert out["decaying_count"] == 1
    assert out["decaying_pages"][0]["url"] == "https://acme.com/old-post"


def test_local_geogrid_coordinates():
    pts3 = local_geogrid.generate_grid_points(28.6139, 77.2090, grid_size=3, radius_km=5.0)
    pts5 = local_geogrid.generate_grid_points(28.6139, 77.2090, grid_size=5, radius_km=5.0)
    assert len(pts3) == 9
    assert len(pts5) == 25
    center = [p for p in pts3 if p["row"] == 1 and p["col"] == 1][0]
    assert center["lat"] == 28.6139
    assert center["lng"] == 77.2090


def test_custom_reports_and_white_label_persistence(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        auth_db = os.path.join(tmp, "auth.db")
        monkeypatch.setattr("app.identity.tenancy.white_label._db_path", lambda: auth_db)
        reg = _temp_registry(tmp)
        proj = reg.create_project("org_wl", name="Acme", primary_domain="acme.com")

        # Persist white-label config directly via SQLite helper
        with white_label._connect() as conn:
            conn.execute(
                "INSERT INTO org_white_label_configs (org_id, brand_name, primary_color, footer_text, is_enabled, updated_at) "
                "VALUES (?, ?, ?, ?, 1, ?)",
                ("org_wl", "AgencyX Intelligence", "#ff5500", "AgencyX Confidential", "2026-12-06T00:00:00Z"),
            )
            conn.commit()
        wl = white_label.get_persisted_white_label("org_wl")
        assert wl["brand_name"] == "AgencyX Intelligence"

        defn = custom_reports.save_definition(
            "org_wl", proj["project_id"], name="Exec Monthly", widgets=["geo.brand_facts"], user_id="u1"
        )
        run = custom_reports.run_and_deliver("org_wl", proj, defn["report_id"], recipients=[])
        assert run["status"] == "GENERATED"
        assert "AgencyX Intelligence" in run["html"]
        assert len(custom_reports.list_runs("org_wl", defn["report_id"])) == 1


def test_authority_entity_drift_seeding():
    with tempfile.TemporaryDirectory() as tmp:
        eng = AuthorityCampaignEngine(database_path=os.path.join(tmp, "auth.db"))
        created = eng.seed_from_entity_drift(
            org_id="org_1",
            analysis_id="an_1",
            discrepancies=[{"domain": "crunchbase.com", "url": "https://crunchbase.com/org/acme", "issue": "Outdated HQ address"}],
            created_by="u1",
        )
        assert len(created) == 1
        assert created[0]["campaign_type"] == "entity_drift"
        eng.advance_status(created[0]["campaign_id"], status="DO_NOT_CONTACT")
        updated = eng.get_target(created[0]["campaign_id"])
        assert updated is not None and updated["status"] == "DO_NOT_CONTACT"


def test_portal_revocation_api_keys_scim_queue_and_ssrf(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        # Agency Desk revocation -> 410 Gone
        desk = AgencyDeskStore(database_path=os.path.join(tmp, "desk.db"))
        pkt = desk.create_packet(analysis_id="an1", org_id="org1", title="Dec Packet", qa_reviewer="qa@a.com", snapshot={})
        assert desk.revoke_packet(pkt["packet_id"], "org1") is True
        revoked = desk.get_by_token(pkt["share_token"])
        with pytest.raises(Exception) as exc_info:
            _assert_portal_token_valid(revoked)
        assert getattr(exc_info.value, "status_code", None) == 410

        # Tenant API Keys
        key_db = os.path.join(tmp, "keys.db")
        monkeypatch.setattr("app.identity.api_keys._db_path", lambda: key_db)
        created = api_keys.create_api_key("org1", name="CI Key", scopes=["read:projects"], created_by="u1")
        verified = api_keys.verify_api_key(created["api_key"])
        assert verified is not None and verified["org_id"] == "org1"
        assert api_keys.revoke_api_key("org1", created["key_id"]) is True
        assert api_keys.verify_api_key(created["api_key"]) is None

        # SCIM Bearer Token + SAML Replay Protection
        sso.set_sso_db_path(os.path.join(tmp, "sso.db"))
        tok = sso.create_scim_bearer_token("org1", "u1")
        assert sso.verify_scim_bearer_token(tok["bearer_token"]) == "org1"
        assert sso.consume_saml_assertion_id("org1", "assert_123") is True
        assert sso.consume_saml_assertion_id("org1", "assert_123") is False

        # DurableJobQueue idempotency + cancellation
        q = DurableJobQueue(db_path=os.path.join(tmp, "jobs.db"))
        j1 = q.enqueue_job("report.generate", {"a": 1}, idempotency_key="idem_1")
        j2 = q.enqueue_job("report.generate", {"a": 1}, idempotency_key="idem_1")
        assert j1 == j2
        assert q.cancel_job(j1) is True
        assert q.get_job(j1)["status"] == "cancelled"

        # SSRF fail-closed on unresolvable host
        safe, reason = is_safe_url("https://nonexistent.invalid-tld-dristik-test.example/")
        assert safe is False
        assert "DNS" in reason or "blocked" in reason.lower()
