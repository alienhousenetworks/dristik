"""YouTube keyword results, channel matching and video audit checks."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.research import youtube

DESC = ("Learn how to compost at home in this guide. " + "x" * 260 +
        "\n0:00 Intro\n1:30 Bins\nhttps://acme.io/compost #compost #garden")


class FakeResponse:
    status_code = 200

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


@pytest.fixture
def provider(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))

    def fake_post(org_id, path, payload, timeout=20.0):
        if "youtube/organic" in path:
            items = [
                {"type": "youtube_video", "rank_group": 1, "video_id": "aaaaaaaaaaa", "title": "How to compost at home (easy)",
                 "channel_name": "Garden Pro", "channel_url": "https://www.youtube.com/@gardenpro", "views_count": 90000},
                {"type": "youtube_video_paid", "rank_group": 0, "title": "Ad"},
                {"type": "youtube_video", "rank_group": 2, "video_id": "bbbbbbbbbbb", "title": "Composting basics",
                 "channel_name": "Acme", "channel_url": "https://www.youtube.com/@acme", "views_count": 1000, "is_shorts": True},
            ]
        else:
            items = [{"type": "youtube_video_info", "title": "How to compost at home: a complete beginner guide",
                      "description": DESC, "keywords": ["compost", "garden", "soil", "bins", "worms"],
                      "views_count": 10000, "likes_count": 400, "comments_count": 100, "channel_name": "Acme"}]
        return FakeResponse({"tasks": [{"status_code": 20000, "result": [{"items": items}]}]})

    import app.connectors.dataforseo.dataforseo_provider as dfs

    monkeypatch.setattr(dfs, "dataforseo_post", fake_post)


def _client():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Yt Owner", "email": f"yt_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Yt {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    return c, c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]


def test_video_id_parsing():
    assert youtube.video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=1") == "dQw4w9WgXcQ"
    assert youtube.video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert youtube.video_id("https://www.youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert youtube.video_id("dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    with pytest.raises(ValueError):
        youtube.video_id("https://evil.com/watch?v=dQw4w9WgXcQ")


def test_keyword_results_and_channel(provider):
    c, pid = _client()
    assert c.put(f"/api/v1/projects/{pid}/youtube/channel", json={"channel": "https://www.youtube.com/@acme"}).json() == {"channel": "@acme"}
    r = c.post(f"/api/v1/projects/{pid}/youtube/keyword", json={"keyword": "How to compost at home"}).json()
    assert r["status"] == "OBSERVED" and len(r["videos"]) == 2  # paid result excluded
    assert r["summary"]["your_best_position"] == 2 and r["summary"]["shorts_in_top10"] == 1
    assert r["summary"]["top10_keyword_in_title_rate"] == 50.0 and r["summary"]["median_views"] == 45500
    assert c.put(f"/api/v1/projects/{pid}/youtube/channel", json={"channel": "<script>"}).status_code == 400


def test_video_audit(provider):
    c, pid = _client()
    r = c.post(f"/api/v1/projects/{pid}/youtube/video-audit",
               json={"video": "https://youtu.be/dQw4w9WgXcQ", "target_keyword": "compost at home"}).json()
    checks = {x["rule"]: x["status"] for x in r["checks"]}
    assert checks == {"title_length": "pass", "title_keyword": "pass", "description_length": "pass",
                      "description_keyword_early": "pass", "chapters": "pass", "tags": "pass", "hashtags": "pass", "links": "pass"}
    assert r["score"] == 100 and r["video"]["engagement_rate"] == 5.0
    no_kw = c.post(f"/api/v1/projects/{pid}/youtube/video-audit", json={"video": "dQw4w9WgXcQ"}).json()
    assert {x["rule"]: x["status"] for x in no_kw["checks"]}["title_keyword"] == "not_applicable"
    assert c.post(f"/api/v1/projects/{pid}/youtube/video-audit", json={"video": "not a video url"}).status_code == 400
