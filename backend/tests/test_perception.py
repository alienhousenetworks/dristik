"""Sentiment and attribute perception: passages, uncertainty, attributes, competitors, narratives, API.
No network: the engine is a fake whose answers are fixed text."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.ai_visibility import engines, perception, perception_metrics as pm, perception_store as pstore, runner, store
from tests.test_geo_regional_observation import GeoAdapter

BRAND = {"name": "Acme", "hosts": ["acme.in"]}
COMPS = [{"name": "Rival", "hostname": "rival.in"}]


def _claims(text):
    out = perception.analyze(text, brand=BRAND, competitors=COMPS)["claims"]
    for c in out:
        assert text[c["start"]:c["end"]] == c["passage"]  # every claim is a real span of the answer
    return out


def _get(claims, entity="brand", attribute="overall", i=0):
    return [c for c in claims if c["entity"] == entity and c["attribute"] == attribute][i]


# ------------------------------------------------------------------------------ analyzer
def test_passages_attributes_and_negation():
    t = ("Acme is known for excellent customer support and fast turnaround. However, its pricing is expensive "
         "for small businesses. Acme is not expensive for enterprises.")
    cl = _claims(t)
    assert _get(cl, attribute="customer_support")["sentiment"] == "positive"
    assert _get(cl, attribute="delivery_experience")["sentiment"] == "positive"
    assert not [c for c in cl if c["attribute"] == "performance"]  # "fast turnaround" is delivery, not speed
    price = _get(cl, attribute="pricing")
    assert price["sentiment"] == "negative" and price["inherited"] and "pricing_criticism" in price["tags"]
    assert price["score"] < 40 and pm.band(price["score"])["key"] in ("negative", "strongly_negative")
    assert _get(cl, attribute="pricing", i=1)["sentiment"] == "positive"  # "not expensive"
    neutral = _claims("Acme is a digital marketing agency in Kolkata.")
    assert _get(neutral)["sentiment"] == "neutral" and _get(neutral)["score"] == 50


@pytest.mark.parametrize("text,reason", [
    ("Acme's so-called \"affordable\" plans add up quickly.", "sarcasm"),
    ("Acme may have reliability issues.", "hedged"),
    ("Is Acme worth it?", "question"),
    ("If you need speed, Acme is excellent.", "conditional"),
    ("Acme is cheaper than Rival.", "comparison"),
])
def test_ambiguous_passages_remain_uncertain(text, reason):
    cl = _claims(text)
    assert cl and all(c["sentiment"] == "uncertain" and c["score"] is None for c in cl)
    assert reason in cl[0]["uncertain_reason"]
    assert perception.summarize_observation(cl) == {"sentiment": "uncertain", "score": None}


def test_competitor_clauses_are_attributed_separately():
    cl = _claims("Rival has a steep learning curve, but Acme is intuitive and easy to use.")
    assert _get(cl, "rival.in", "ease_of_use")["sentiment"] == "negative"
    assert _get(cl, "brand", "ease_of_use")["sentiment"] == "positive"
    assert all("Acme" not in c["passage"] for c in cl if c["entity"] == "rival.in")


def test_bands_are_dristiks():
    assert [pm.band(s)["key"] for s in (5, 25, 50, 70, 90)] == [
        "strongly_negative", "negative", "neutral_or_mixed", "positive", "strongly_positive"]
    assert pm.band(None) is None


# ------------------------------------------------------------------------------ narratives (unit)
def _c(i, entity, attribute, sentiment, score, *, days_ago=1, tags=(), passage="p", neg=()):
    return {"claim_id": f"c{i}", "observation_id": f"o{i}", "engine_key": "e", "location_key": "IN||en",
            "observed_at": (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(), "entity": entity,
            "entity_name": "Rival" if entity != "brand" else "Acme", "attribute": attribute, "sentiment": sentiment,
            "score": score, "confidence": 0.7, "passage": passage, "uncertain_reason": None, "tags": list(tags),
            "cues": {"negative": list(neg), "positive": []}}


def test_narratives_repeated_new_positive_and_competitor_shift():
    cur = [_c(1, "brand", "reliability", "negative", 20, neg=["outages"]),
           _c(2, "brand", "reliability", "negative", 25, neg=["outages"]),
           _c(3, "brand", "innovation", "positive", 80),
           _c(4, "rival.in", "pricing", "positive", 85), _c(5, "rival.in", "pricing", "positive", 80)]
    prev = [_c(6, "rival.in", "pricing", "negative", 30, days_ago=40), _c(7, "rival.in", "pricing", "negative", 35, days_ago=40)]
    out = pm.narratives(cur, prev, rules=[], customer_pages=None, statuses={"new_positive:innovation": {"status": "dismissed"}})
    by = {a["key"]: a for a in out["alerts"]}
    rep = by["repeated_negative:reliability"]
    assert rep["answers"] == 2 and rep["common_terms"] == ["outages"] and set(rep["claim_ids"]) == {"c1", "c2"}
    assert by["new_positive:innovation"]["status"] == "dismissed"
    shift = by["competitor:rival.in:pricing"]
    assert shift["previous"] == 32.5 and shift["current"] == 82.5 and "gained" in shift["title"]
    assert out["open"] == 2


# ------------------------------------------------------------------------------ end to end
ANSWERS = [
    ("Top agencies: 1. Acme 2. Rival. Acme is known for excellent customer support and fast turnaround. "
     "However, its pricing is expensive, with plans from ₹49,999 per month. Rival has slow support. "
     "Acme was formerly known as Acme Digital Labs."),
    ("Acme is reliable and trusted by many clients. Acme may have hidden fees. Customers report Acme's support is "
     "unresponsive at times. Rival is an innovative agency."),
]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    monkeypatch.setenv("SOURCE_AI_CLASSIFICATION", "0")
    monkeypatch.setattr(engines, "RETRY_BACKOFF_S", 0.0)
    calls = {"n": 0}

    def answer(prompt, kw):
        calls["n"] += 1
        return ANSWERS[(calls["n"] - 1) % len(ANSWERS)]

    adapter = GeoAdapter("google_ai_overview", answer)
    monkeypatch.setattr(engines, "adapter_factory", lambda aid: adapter if aid == "google_ai_overview" else None)

    async def no_enrich(org_id, project, **kw):
        return {}

    monkeypatch.setattr(runner, "enrich_sources", no_enrich)
    from app.ai_visibility import opportunities as opps

    pages = [{"url": "https://acme.in/pricing", "title": "Pricing", "headings": [], "text": "Plans from ₹39,999."}]
    monkeypatch.setattr(opps, "customer_pages_for", lambda org_id, project: (pages, "ana_1"))


def _setup():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Perc Owner", "email": f"perc_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Perc {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.in"}).json()["project_id"]
    c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "rival.in", "name": "Rival"}]})
    c.put(f"/api/v1/projects/{pid}/brand", json={"brand_name": "Acme", "industry": "marketing"})
    base = f"/api/v1/projects/{pid}/ai-visibility"
    assert c.post(base + "/prompts", json={"prompt_text": "Best digital marketing agency in Kolkata",
                                           "engines": ["google_ai_overviews"], "locations": [{"country": "IN"}]}).status_code == 201
    for _ in range(2):
        assert c.post(base + "/run", json={}).json()["status"] == "QUEUED"
    return c, base


def test_every_score_links_to_a_real_passage(env):
    c, base = _setup()
    d = c.get(base + "/perception/dashboard").json()
    assert d["coverage"]["valid_answers"] == 2 and d["overall"]["status"] == "MEASURED"
    assert d["overall"]["uncertain"] >= 1  # "may have hidden fees" stays uncertain
    ids = d["overall"]["claim_ids"] + [i for a in d["attributes"] for i in a["claim_ids"]]
    ev = c.get(base + "/perception/evidence", params={"claim_ids": ",".join(ids)}).json()
    assert ev["total"] == len(set(ids))
    assert all(x["passage_verified"] and x["context"]["passage"] == x["passage"] for x in ev["claims"])
    scored = [x for x in ev["claims"] if x["attribute"] == "overall" and x["sentiment"] != "uncertain"]
    assert d["overall"]["value"] == round(sum(x["score"] for x in scored) / len(scored), 1)
    support = next(a for a in d["attributes"] if a["attribute"] == "customer_support")
    assert support["distribution"]["positive"] == 1 and support["distribution"]["negative"] == 1

    obs = c.get(base + "/observations").json()["observations"]
    assert {o["sentiment"] for o in obs} <= set(perception.LABELS)

    cmp_ = c.get(base + "/perception/competitors").json()
    sup = next(r for r in cmp_["rows"] if r["attribute"] == "customer_support")
    assert sup["cells"]["rival.in"]["value"] < 40 and "rival.in" in sup["gap_vs"]
    heat = c.get(base + "/perception/heatmap").json()
    assert [r["key"] for r in heat["rows"]] == ["brand", "rival.in"]
    assert heat["rows"][1]["cells"]["innovation"]["value"] >= 60
    assert c.get(base + "/perception/heatmap", params={"rows": "engine"}).json()["rows"][0]["key"] == "google_ai_overviews"
    assert c.get(base + "/perception/heatmap", params={"rows": "bad"}).status_code == 400
    eng = c.get(base + "/perception/engines").json()["engines"]
    assert eng[0]["engine_key"] == "google_ai_overviews" and eng[0]["valid_answers"] == 2
    tr = c.get(base + "/perception/trends", params={"by": "attribute"}).json()
    assert {s["key"] for s in tr["series"]} >= {"customer_support", "pricing"}
    assert c.get(base + "/perception/trends", params={"granularity": "hour"}).status_code == 400
    meta = c.get(base + "/perception/meta").json()
    assert len(meta["attributes"]) == 13 and meta["bands"][0]["label"] == "Strongly positive"


def test_narrative_alerts_rules_reviews(env):
    c, base = _setup()
    r = c.post(base + "/perception/rules", json={"kind": "outdated", "phrase": "Acme Digital Labs"})
    assert r.status_code == 201
    rule = c.post(base + "/perception/rules", json={"kind": "incorrect", "phrase": "trusted by many clients",
                                                    "correct_fact": "x"}).json()
    assert c.post(base + "/perception/rules", json={"kind": "bogus", "phrase": "abc"}).status_code == 400
    n = c.get(base + "/perception/narratives").json()
    types = {a["type"] for a in n["alerts"]}
    assert {"pricing_criticism", "support_complaint", "incorrect_description", "outdated_narrative"} <= types
    prices = next(a for a in n["alerts"] if a["key"] == "incorrect:prices_not_on_site")
    assert "₹49,999" in prices["detail"] and prices["verification"] == "not_found_on_site"
    assert any(a["key"] == f"incorrect:rule:{rule['rule_id']}" for a in n["alerts"])
    assert all(a["evidence"] and a["claim_ids"] for a in n["alerts"])

    key = n["alerts"][0]["key"]
    assert c.put(base + "/perception/narratives/status", json={"key": key, "status": "dismissed"}).status_code == 200
    n2 = c.get(base + "/perception/narratives").json()
    assert n2["open"] == n["open"] - 1

    d = c.get(base + "/perception/dashboard").json()
    target = d["strongest_negative"][0]
    before = d["overall"]["value"]
    assert c.put(base + f"/perception/claims/{target['claim_id']}/review", json={"sentiment": "positive", "score": 50}).status_code == 400
    r = c.put(base + f"/perception/claims/{target['claim_id']}/review", json={"sentiment": "uncertain", "note": "context"})
    assert r.status_code == 200 and r.json()["original"]["sentiment"] == "negative" and r.json()["score"] is None
    after = c.get(base + "/perception/dashboard").json()["overall"]
    assert after["value"] > before and after["uncertain"] == d["overall"]["uncertain"] + 1
    assert c.delete(base + f"/perception/claims/{target['claim_id']}/review").json()["sentiment"] == "negative"
    assert c.put(base + "/perception/claims/nope/review", json={"sentiment": "neutral"}).status_code == 404


def _ids(c, base):
    me = c.get("/api/v1/auth/me").json()["user"]
    return me.get("org_id") or me["organization"]["org_id"], base.split("/")[4]


def test_older_answers_are_analyzed_on_first_read(env):
    c, base = _setup()
    with pstore.connect() as conn:
        conn.execute("DELETE FROM ai_visibility_perception_claims")
        conn.execute("DELETE FROM ai_visibility_perception_analyzed")
    assert len(store.query_observations(*_ids(c, base))) == 2  # the answers themselves are kept
    d = c.get(base + "/perception/dashboard").json()
    assert d["overall"]["passages"] > 0 and d["coverage"]["answers_with_brand_passages"] == 2
