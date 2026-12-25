"""
Unit and Integration Tests for Keyword Tracking, SERP History, Scheduler, and Keyword Gap Engine
"""
import pytest
from fastapi.testclient import TestClient

from app.domain.models import TrackedKeyword
from app.external_authority.store import ExternalStore
from app.intelligence.competitive.keyword_gap import KeywordGapEngine
from app.workers.scheduler import DristikScheduler
from app.main import app


@pytest.fixture
def temp_store(tmp_path):
    db_file = tmp_path / "test_keywords.db"
    return ExternalStore(str(db_file))


def _add_keyword(store, **row):
    """A keyword row as the old tracker stored it."""
    kid = store.upsert_project_keyword({"intent": "Commercial", "tags": [], "search_volume": 0, "cpc_usd": 0.0, **row})
    return TrackedKeyword(**store.get_project_keyword(kid))


def test_keyword_crud_and_movement(temp_store):
    # 1. Add keyword
    kw = _add_keyword(
        temp_store,
        project_id="proj_1",
        domain="dristik.ai",
        keyword="AI SEO platform",
        target_url="/platform",
        intent="Commercial",
        search_volume=5400,
        cpc_usd=4.50,
        keyword_difficulty=45,
    )
    assert kw.keyword == "AI SEO platform"
    assert kw.domain == "dristik.ai"
    assert kw.current_position is None

    # 2. List keywords
    kws = temp_store.list_project_keywords("proj_1")
    assert len(kws) == 1
    assert kws[0]["keyword_id"] == kw.keyword_id

    # 3. Record history with rank improvement (35 -> 18)
    temp_store.record_keyword_serp_history({
        "keyword_id": kw.keyword_id,
        "project_id": "proj_1",
        "domain": "dristik.ai",
        "position": 18,
        "previous_position": 35,
        "position_delta": 17,
        "ranking_url": "https://dristik.ai/platform",
        "serp_features": ["ai_overview", "featured_snippet"],
        "has_ai_overview": True,
        "has_featured_snippet": True,
        "has_local_pack": False,
        "snapshot_date": "2026-10-01",
    })

    # Verify history
    history = temp_store.get_keyword_serp_history(kw.keyword_id)
    assert len(history) == 1
    assert history[0]["position"] == 18
    assert history[0]["position_delta"] == 17
    assert history[0]["has_ai_overview"] is True

    # Check updated keyword
    updated = temp_store.list_project_keywords("proj_1")[0]
    assert updated["current_position"] == 18
    assert updated["best_position"] == 18

    # 4. Delete keyword
    deleted = temp_store.delete_project_keyword("proj_1", kw.keyword_id)
    assert deleted is True
    assert len(temp_store.list_project_keywords("proj_1")) == 0


def test_keyword_gap_engine(temp_store):
    gap_engine = KeywordGapEngine(store=temp_store)

    # Setup tracked keyword where target is unranked and competitor ranks #3
    kw = _add_keyword(
        temp_store,
        project_id="proj_gap",
        domain="target.com",
        keyword="cloud migration services",
        intent="Commercial",
        search_volume=12000,
        cpc_usd=15.00,
        keyword_difficulty=55,
    )

    # Competitor ranks #3
    temp_store.record_keyword_competitors([{
        "keyword_id": kw.keyword_id,
        "project_id": "proj_gap",
        "competitor_domain": "competitor.com",
        "position": 3,
        "ranking_url": "https://competitor.com/cloud-migration",
        "snapshot_date": "2026-10-01",
    }])

    unmeasured = gap_engine.evaluate_gap(
        target_domain="target.com",
        competitor_domains=["competitor.com"],
        project_id="proj_gap",
    )
    assert unmeasured.total_missing_keywords == 0
    assert unmeasured.opportunities == []

    temp_store.record_keyword_serp_history({
        "keyword_id": kw.keyword_id,
        "project_id": "proj_gap",
        "domain": "target.com",
        "position": None,
        "snapshot_date": "2026-10-01",
        "raw_serp_ref": "live_serp_provider",
    })

    report = gap_engine.evaluate_gap(
        target_domain="target.com",
        competitor_domains=["competitor.com"],
        project_id="proj_gap",
    )

    assert report.target_domain == "target.com"
    assert report.total_missing_keywords >= 1
    assert report.total_opportunity_traffic > 0

    first = report.opportunities[0]
    assert first.keyword == "cloud migration services"
    assert first.competitor_rank == 3
    assert first.gap_type == "MISSING_OPPORTUNITY"
    assert "Create dedicated landing page" in first.recommended_action


@pytest.mark.asyncio
async def test_scheduler_lifecycle():
    scheduler = DristikScheduler(check_interval_seconds=10)
    assert scheduler.is_running is False
    status = scheduler.status()
    assert status["running"] is False

    await scheduler.start()
    assert scheduler.is_running is True

    # Execute single tick
    tick_result = await scheduler.tick()
    assert "timestamp" in tick_result

    await scheduler.stop()
    assert scheduler.is_running is False


def test_keywords_fastapi_endpoints():
    import uuid
    with TestClient(app) as client:
        anonymous = client.get("/api/v1/intelligence/keywords?project_id=test_e2e_proj")
        assert anonymous.status_code == 401
        signup = client.post("/api/v1/auth/signup", json={
            "full_name": "Keyword Owner",
            "email": f"kw_{uuid.uuid4().hex[:8]}@example.com",
            "password": "OwnerPass1",
            "organization_name": "Keyword Org",
        })
        assert signup.status_code == 200, signup.text
        # The legacy organisation-level tracker is retired: one tracker (Position Tracking) remains.
        for method, url in (("post", "/api/v1/intelligence/keywords"), ("get", "/api/v1/intelligence/keywords"),
                            ("get", "/api/v1/intelligence/keywords/movement-summary"),
                            ("post", "/api/v1/intelligence/keywords/sync"),
                            ("delete", "/api/v1/intelligence/keywords/kw_x"),
                            ("get", "/api/v1/intelligence/keywords/kw_x/history")):
            kwargs = {"json": {"domain": "acme.com", "keyword": "x", "project_id": ""}} if method == "post" else {}
            res = getattr(client, method)(url, **kwargs)
            assert res.status_code == 410, (method, url, res.text)
            assert res.json()["detail"]["replacement"] == "/api/v1/projects/{project_id}/rankings"

        # Gap analysis stays
        res = client.post("/api/v1/intelligence/keywords/gap", json={
            "target_domain": "acme.com",
            "competitor_domains": ["rival.com"],
            "project_id": "test_e2e_proj",
        })
        assert res.status_code == 200
        assert "opportunities" in res.json()
