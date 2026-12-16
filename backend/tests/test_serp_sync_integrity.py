"""Rank sync must never overwrite a known position with a blank one."""
from __future__ import annotations

from app.connectors.authority.store import ExternalStore
from app.seo import serp_tracker as st


def _engine(tmp_path):
    return st.SerpTrackingEngine(store=ExternalStore(path=str(tmp_path / "ext.db")))


def test_sync_without_a_provider_records_nothing(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    kw = eng.add_keyword(project_id="org_a", domain="acme.com", keyword="payroll software")
    monkeypatch.setattr("app.connectors.dataforseo.dataforseo_provider.resolve_dataforseo_credentials", lambda **_: (None, None, None))
    monkeypatch.setattr(st.settings, "SERPAPI_KEY", "", raising=False)
    out = eng.sync_keyword_serp(project_id="org_a", domain="acme.com")
    assert out["status"] == "NOT_CONFIGURED" and out["synced_count"] == 0
    assert eng.get_history(kw.keyword_id) == []


def test_failed_lookup_keeps_the_last_position(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    kw = eng.add_keyword(project_id="org_a", domain="acme.com", keyword="payroll software")
    monkeypatch.setattr("app.connectors.dataforseo.dataforseo_provider.resolve_dataforseo_credentials", lambda **_: ("login", "pw", "org"))
    monkeypatch.setattr(eng, "_query_dataforseo_serp", lambda *a, **k: {"target_position": 7, "target_url": "https://acme.com/", "features": [], "competitors": []})
    first = eng.sync_keyword_serp(project_id="org_a", domain="acme.com")
    assert first["status"] == "SYNCED" and first["synced_count"] == 1

    monkeypatch.setattr(eng, "_query_dataforseo_serp", lambda *a, **k: None)
    second = eng.sync_keyword_serp(project_id="org_a", domain="acme.com")
    assert second["status"] == "FAILED" and second["failed_keywords"] == ["payroll software"]
    current = next(k for k in eng.list_keywords("org_a") if k.keyword_id == kw.keyword_id)
    assert current.current_position == 7
    assert [h.position for h in eng.get_history(kw.keyword_id)] == [7]
