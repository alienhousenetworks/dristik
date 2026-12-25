"""One rank tracker: legacy keywords and history move into Position Tracking exactly once."""
from __future__ import annotations

import uuid

from app.domain.models import TrackedKeyword
from app.external_authority.store import ExternalStore
from app.research import rank_merge, rank_tracking
from app.workspace.store import get_registry
from tests.test_rank_tracking import _setup, provider  # noqa: F401  (fixture re-export)


def _add_keyword(store, **row):
    """A keyword row as the old tracker stored it."""
    kid = store.upsert_project_keyword({"intent": "Commercial", "tags": [], "search_volume": 0, "cpc_usd": 0.0, **row})
    return TrackedKeyword(**store.get_project_keyword(kid))


def _legacy(tmp_path, org):
    store = ExternalStore(str(tmp_path / "legacy.db"))
    kw = _add_keyword(store, project_id=org, domain="acme.io", keyword="crm software", tags=["core"])
    orphan = _add_keyword(store, project_id=org, domain="other-site.com", keyword="orphan kw")
    with store._connect() as conn:
        for i, (day, pos) in enumerate((("2026-12-01", 12), ("2026-12-02", 9))):
            conn.execute("INSERT INTO keyword_serp_history (history_id, keyword_id, project_id, domain, position, ranking_url, "
                         "serp_features_json, has_ai_overview, snapshot_date, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (f"h{i}_{uuid.uuid4().hex[:6]}", kw.keyword_id, org, "acme.io", pos, "https://acme.io/crm",
                          '["people_also_ask"]', int(i == 1), day, day))
        conn.execute("INSERT INTO keyword_competitors (comp_history_id, keyword_id, project_id, competitor_domain, position, "
                     "snapshot_date) VALUES ('c1', ?, ?, 'rival.com', 3, '2026-12-02')", (kw.keyword_id, org))
        conn.commit()
    return store, kw, orphan


def test_merge_moves_keywords_and_history_once(tmp_path, provider):  # noqa: F811
    c, pid, org = _setup()
    store, kw, orphan = _legacy(tmp_path, org)
    out = rank_merge.merge_org(org, store=store)
    assert out["migrated"] == 1 and out["history_rows"] == 2
    assert out["unmapped"] == [{"keyword": "orphan kw", "domain": "other-site.com"}]

    tracked = {k["keyword"]: k for k in get_registry().list_keywords(org, pid, tracked_only=True)}
    assert tracked["crm software"]["source"] == "legacy_tracker" and tracked["crm software"]["tags"] == ["core"]
    rows = {r["keyword"]: r for r in rank_tracking.report(org, get_registry().get_project(org, pid), days=365)["rows"]}
    crm = rows["crm software"]
    assert [h["position"] for h in crm["history"]] == [12, 9] and crm["change"] == 3
    assert crm["competitors"] == {"rival.com": 3} and crm["ai_overview_present"] is True

    with store._connect() as conn:
        active = {r["keyword"]: r["is_active"] for r in conn.execute("SELECT keyword, is_active FROM project_keywords")}
    assert active == {"crm software": 0, "orphan kw": 1}  # the unmapped one is left untouched

    again = rank_merge.merge_org(org, store=store)
    assert again["migrated"] == 0 and again["history_rows"] == 0


def test_legacy_routes_report_unmapped_keywords(tmp_path, provider, monkeypatch):  # noqa: F811
    c, pid, org = _setup()
    store, _, _ = _legacy(tmp_path, org)
    monkeypatch.setattr(rank_merge, "_legacy_store", lambda: store)
    r = c.get("/api/v1/intelligence/keywords")
    assert r.status_code == 410
    detail = r.json()["detail"]
    assert detail["code"] == "RANK_TRACKER_MERGED"
    assert [u["keyword"] for u in detail["unmapped_legacy_keywords"]] == ["orphan kw"]
    # The call itself migrated the mappable keyword.
    assert any(k["keyword"] == "crm software" for k in get_registry().list_keywords(org, pid, tracked_only=True))
