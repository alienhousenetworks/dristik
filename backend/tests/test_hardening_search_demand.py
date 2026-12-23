"""Search demand must read only the asking organisation's tracked keywords."""
import app.connectors.authority.store as authority_store
from app.seo.search_demand import load_search_demand


def test_keywords_of_another_org_tracking_the_same_domain_stay_private(monkeypatch):
    asked = []

    def fake(self, domain, limit=50, *, org_id=None):
        asked.append(org_id)
        rows = [("org_a", "alpha secret"), ("org_b", "beta secret")]
        return [{"keyword": k, "current_position": 3, "search_volume": 10} for o, k in rows if org_id in (None, o)]

    monkeypatch.setattr(authority_store.ExternalStore, "list_measured_keywords_for_domain", fake)
    assert "beta secret" not in str(load_search_demand("shared.example", org_id="org_a"))
    assert asked == ["org_a"]
    assert "secret" not in str(load_search_demand("shared.example"))
