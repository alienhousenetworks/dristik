"""Backlinks: summary, gap prospects, audit flags, anchor profile and disavow file."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.research import backlinks

REFS = {
    "acme.io": [
        {"domain": "news.com", "rank": 600, "backlinks": 3, "backlinks_spam_score": 2},
        {"domain": "spammy.xyz", "rank": 10, "backlinks": 400, "backlinks_spam_score": 75},
        {"domain": "dir.net", "rank": 40, "backlinks": 60, "backlinks_spam_score": 35,
         "referring_links_attributes": {"nofollow": 60}},
    ],
    "rival.com": [{"domain": "news.com", "rank": 600, "backlinks": 2}, {"domain": "techblog.io", "rank": 500, "backlinks": 4},
                  {"domain": "forum.org", "rank": 300, "backlinks": 1}],
    "other.com": [{"domain": "techblog.io", "rank": 500, "backlinks": 1}],
}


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
        target = payload[0].get("target")
        if path.endswith("summary/live"):
            result = [{"target": target, "backlinks": 463, "referring_domains": 3, "rank": 210, "backlinks_spam_score": 12,
                       "referring_links_attributes": {"nofollow": 63}, "referring_links_tld": {"com": 2, "xyz": 1}}]
        elif path.endswith("referring_domains/live"):
            result = [{"total_count": len(REFS.get(target, [])), "items": REFS.get(target, [])}]
        elif path.endswith("anchors/live"):
            result = [{"items": [{"anchor": "Acme", "referring_domains": 6}, {"anchor": "best crm", "referring_domains": 3},
                                 {"anchor": "click here", "referring_domains": 1}]}]
        else:
            result = [{"total_count": 1, "items": [{"url_from": "https://news.com/a", "domain_from": "news.com",
                                                    "url_to": "https://acme.io/", "anchor": "Acme", "dofollow": True,
                                                    "domain_from_rank": 600}]}]
        return FakeResponse({"tasks": [{"status_code": 20000, "result": result}]})

    import app.connectors.dataforseo.dataforseo_provider as dfs

    monkeypatch.setattr(dfs, "dataforseo_post", fake_post)


def _client():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Bl Owner", "email": f"bl_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Bl {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    return c, pid


def test_summary_and_list(provider):
    c, pid = _client()
    s = c.get(f"/api/v1/projects/{pid}/backlinks/summary").json()
    assert s["status"] == "ESTIMATED" and s["evidence_class"] == "ESTIMATED_THIRD_PARTY"
    assert s["metrics"]["backlinks"] == 463 and s["metrics"]["dofollow_share"] == round(1 - 63 / 463, 3)
    assert s["metrics"]["top_tlds"][0] == {"tld": "com", "count": 2}
    lst = c.get(f"/api/v1/projects/{pid}/backlinks/list?status=new&dofollow_only=true").json()
    assert lst["rows"][0]["domain_from"] == "news.com"
    assert c.get(f"/api/v1/projects/{pid}/backlinks/list?mode=bogus").status_code == 400
    assert c.get(f"/api/v1/projects/{pid}/backlinks/summary?domain=localhost").status_code == 400


def test_gap_prospects(provider):
    c, pid = _client()
    g = c.post(f"/api/v1/projects/{pid}/backlinks/gap", json={"competitors": ["rival.com", "other.com"]}).json()
    assert [p["domain"] for p in g["prospects"]] == ["techblog.io", "forum.org"]  # links to both rivals first
    assert g["prospects"][0]["competitor_count"] == 2 and g["counts"]["shared_with_you"] == 1
    assert g["counts"]["linking_to_all_competitors"] == 1


def test_audit_flags_anchor_profile_and_disavow(provider):
    c, pid = _client()
    c.post(f"/api/v1/projects/{pid}/keywords", json={"keywords": ["best crm"], "country": "US"})
    a = c.get(f"/api/v1/projects/{pid}/backlinks/audit").json()
    by = {d["domain"]: d for d in a["domains"]}
    assert by["spammy.xyz"]["risk"] == "high"
    assert {f["rule"] for f in by["spammy.xyz"]["flags"]} == {"spam_high", "suspicious_tld", "sitewide", "low_authority_many_links"}
    assert {f["rule"] for f in by["dir.net"]["flags"]} == {"spam_moderate", "low_authority_many_links", "nofollow_only"}
    assert by["news.com"]["risk"] == "none" and a["domains"][0]["domain"] == "spammy.xyz"
    assert a["anchors"]["distribution"]["branded"]["referring_domains"] == 6
    assert a["anchors"]["exact_match_share"] == 0.3 and a["anchors"]["warning"]

    # Nothing is disavowed until a person decides.
    assert "domain:" not in c.get(f"/api/v1/projects/{pid}/backlinks/disavow.txt").text
    r = c.put(f"/api/v1/projects/{pid}/backlinks/decisions", json={"domains": ["spammy.xyz"], "decision": "disavow",
                                                                  "note": "PBN\nnetwork"})
    assert r.json()["decisions"]["spammy.xyz"]["decision"] == "disavow"
    txt = c.get(f"/api/v1/projects/{pid}/backlinks/disavow.txt")
    assert "domain:spammy.xyz" in txt.text and "# PBN network" in txt.text
    assert "attachment" in txt.headers["content-disposition"]
    assert c.put(f"/api/v1/projects/{pid}/backlinks/decisions", json={"domains": ["x.com"], "decision": "nuke"}).status_code == 400
    c.put(f"/api/v1/projects/{pid}/backlinks/decisions", json={"domains": ["spammy.xyz"], "decision": None})
    assert "domain:" not in c.get(f"/api/v1/projects/{pid}/backlinks/disavow.txt").text
    other, _ = _client()
    assert other.get(f"/api/v1/projects/{pid}/backlinks/disavow.txt").status_code == 404


def test_anchor_classifier():
    money = {"best crm"}
    assert backlinks.classify_anchor("https://acme.io/x", ["acme"], money) == "url"
    assert backlinks.classify_anchor("Acme reviews", ["acme"], money) == "branded"
    assert backlinks.classify_anchor("the best crm for teams", ["acme"], money) == "partial_match"
    assert backlinks.classify_anchor("", ["acme"], money) == "empty"
