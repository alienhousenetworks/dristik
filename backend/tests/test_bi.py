"""Composable BI Explorer and Conversational Analyst: semantic catalogue, constrained plans, the engine's numbers,
comparisons, coverage and warnings, tenant isolation, dataset permissions, the analyst's interpretation and
follow-ups (with an optional model that can only return validated plans), reports, sharing, exports and history."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.bi import analyst, catalog, engine, reports, store
from app.bi.plan import PlanError, validate

API = "/api/v1"
NOW = datetime.now(timezone.utc)
OWNER = SimpleNamespace(user_id="u_owner", email="owner@x.io", role="owner")


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    import app.db.enterprise_intelligence_schema as eis

    monkeypatch.setattr(eis, "get_enterprise_db_path", lambda db_path=None: db_path or str(tmp_path / "enterprise.db"))

    async def fake_pdf(markup):
        return b"%PDF-1.4 " + markup[:40].encode()

    monkeypatch.setattr(reports, "RENDER", fake_pdf)
    store._ready.clear()
    return tmp_path


def _at(days_ago: float) -> str:
    return (NOW - timedelta(days=days_ago)).isoformat()


def seed_project(org: str, domain: str = "acmecrm.io"):
    from app.ai_visibility import store as aiv
    from app.workspace.store import get_registry

    r = get_registry()
    p = r.create_project(org, primary_domain=domain, actor="t")
    pid = p["project_id"]
    r.set_brand(org, pid, brand_name="AcmeCRM", actor="t")
    r.set_competitors(org, pid, [{"domain": "rival.com", "name": "Rival"}, {"domain": "beta.io", "name": "Beta"}], actor="t")
    with aiv.connect() as c:
        for i, (text, tags) in enumerate([("best crm for small teams", ["comparison"]), ("crm with email sync", ["feature", "email"])]):
            c.execute("INSERT INTO project_prompts (prompt_id, org_id, project_id, prompt_text, created_at, tags_json, campaign) VALUES (?,?,?,?,?,?,?)",
                      (f"{pid}_pr{i}", org, pid, text, NOW.isoformat(), json.dumps(tags), "q4"))

        def obs(days, prompt, engine_key, mentioned, comps, cites, status="SUCCESS", country="US", sentiment=0.5):
            oid = uuid.uuid4().hex
            ext = {"competitors": [{"hostname": h, "name": n, "mentioned": m, "cited": ci, "position": 2 if m else None} for h, n, m, ci in comps]}
            c.execute("INSERT INTO ai_visibility_observations (observation_id, org_id, project_id, run_id, prompt_id, prompt_version, prompt_text, category, "
                      "engine_key, status, attempts, location_key, req_country, req_city, req_language, geo_status, answer_present, raw_content, citations_json, "
                      "brand_mentioned, brand_recommended, brand_position, brand_cited, brand_citation_position, sentiment, sentiment_score, extraction_json, "
                      "observed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (oid, org, pid, "run", f"{pid}_{prompt}", 1, "x", "commercial", engine_key, status, 1, f"{country}||en", country, None, "en",
                       "NOT_CONTROLLED", 1, "answer", "[]", None if status != "SUCCESS" else int(mentioned), 0, 1 if mentioned else None, 0, None,
                       "positive" if mentioned else None, sentiment if mentioned else None, json.dumps(ext) if status == "SUCCESS" else None, _at(days)))
            for url, own, comp in cites:
                c.execute("INSERT INTO ai_visibility_citations (citation_id, org_id, project_id, observation_id, prompt_id, engine_key, location_key, observed_at, url, "
                          "canonical_url, canonical_status, domain, state, retrieval_state, position, category_at_observation, ownership, competitor_host, "
                          "brand_mentioned, brand_cited, competitors_mentioned_json, competitors_cited_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (uuid.uuid4().hex, org, pid, oid, f"{pid}_{prompt}", engine_key, f"{country}||en", _at(days), url, url, "ok", url.split("/")[2], "cited", "x",
                           1, {"owned": "OWNED", "competitor": "COMPETITOR"}.get(own, "REVIEW"), own, comp, int(mentioned), 0,
                           json.dumps([h for h, n, m, ci in comps if m]), "[]"))

        obs(40, "pr0", "chatgpt", True, [("rival.com", "Rival", True, True), ("beta.io", "Beta", False, False)],
            [("https://rival.com/crm", "competitor", "rival.com"), ("https://acmecrm.io/pricing", "owned", None)])
        obs(41, "pr1", "gemini", True, [("rival.com", "Rival", False, False), ("beta.io", "Beta", False, False)], [("https://acmecrm.io/email", "owned", None)])
        obs(3, "pr0", "chatgpt", True, [("rival.com", "Rival", True, True), ("beta.io", "Beta", True, False)],
            [("https://rival.com/crm", "competitor", "rival.com"), ("https://g2.com/crm", "third_party", None)])
        obs(4, "pr1", "chatgpt", False, [("rival.com", "Rival", True, True), ("beta.io", "Beta", False, False)],
            [("https://rival.com/email", "competitor", "rival.com"), ("https://g2.com/crm", "third_party", None)])
        obs(5, "pr1", "gemini", False, [("rival.com", "Rival", True, True), ("beta.io", "Beta", True, True)],
            [("https://rival.com/sync", "competitor", "rival.com"), ("https://beta.io/x", "competitor", "beta.io"), ("https://capterra.com/crm", "third_party", None)])
        obs(6, "pr1", "perplexity", False, [], [], status="FAILED")  # failed: excluded from rates, lowers coverage
    with sqlite3.connect(r.db_path) as c:
        c.execute("CREATE TABLE IF NOT EXISTS project_rank_checks (check_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, keyword TEXT NOT NULL, "
                  "country TEXT NOT NULL, device TEXT NOT NULL, checked_at TEXT NOT NULL, position INTEGER, url TEXT, features TEXT NOT NULL, owned_features TEXT NOT NULL, "
                  "competitors TEXT NOT NULL, ai_overview_present INTEGER NOT NULL DEFAULT 0, ai_overview_cited INTEGER NOT NULL DEFAULT 0, results_count INTEGER)")
        for kw, before, after in (("crm software", 4, 9), ("email crm", 12, 6), ("crm pricing", 3, 3)):
            for days, pos in ((40, before), (5, after)):
                c.execute("INSERT INTO project_rank_checks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (uuid.uuid4().hex, org, pid, kw, "US", "desktop", _at(days), pos,
                          f"https://{domain}/{kw.replace(' ', '-')}", "[]", "[]", "[]", 1, int(pos <= 3), 100))
    return r.get_project(org, pid)


def seed_site(org: str, project):
    from app.db.enterprise_intelligence_schema import connect_enterprise_db
    from app.workspace.store import get_registry

    get_registry().create_site_key(org, project["project_id"], actor="t")
    with sqlite3.connect(get_registry().db_path) as c:
        c.execute("CREATE TABLE IF NOT EXISTS shp_products (product_key TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, source_id TEXT NOT NULL, "
                  "source_kind TEXT NOT NULL, external_id TEXT NOT NULL, group_id TEXT NOT NULL, sku TEXT, gtin TEXT, mpn TEXT, title TEXT NOT NULL, brand TEXT, "
                  "description TEXT, price REAL, currency TEXT, availability TEXT, url TEXT, image_url TEXT, category TEXT, variant_attrs_json TEXT NOT NULL DEFAULT '{}', "
                  "attributes_json TEXT NOT NULL DEFAULT '{}', rating REAL, review_count INTEGER, merchant TEXT, status TEXT NOT NULL DEFAULT 'active', "
                  "content_hash TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, updated_at TEXT NOT NULL, removed_at TEXT)")
        for key, title, path in (("p1", "Starter Plan", "/pricing/starter"), ("p2", "Pro Plan", "/pricing/pro")):
            c.execute("INSERT INTO shp_products (product_key, org_id, project_id, source_id, source_kind, external_id, group_id, title, url, status, content_hash, "
                      "first_seen, last_seen, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (f"{project['project_id']}{key}", org, project["project_id"], "s", "feed", key, key, title, f"https://{project['primary_domain']}{path}",
                       "active", "h", _at(1), _at(1), _at(1)))
    conn = connect_enterprise_db()
    dom = project["primary_domain"]
    sessions = [("/pricing/pro", "https://chatgpt.com/", None, None, "chatgpt", 2), ("/pricing/pro", "https://chatgpt.com/", None, None, "chatgpt", 3),
                ("/pricing/starter", "https://perplexity.ai/", None, None, "perplexity", 3), ("/blog/a", "https://www.google.com/", None, None, None, 4),
                ("/blog/a", "https://www.google.com/", None, None, None, 9), ("/pricing/pro", None, "newsletter", "email", None, 2),
                ("/blog/a", "https://www.google.com/", None, None, None, 30), ("/blog/a", "https://www.google.com/", None, None, None, 31)]
    ids = []
    for i, (lp, ref, src, med, ai, days) in enumerate(sessions):
        sid = f"{org}_s{i}"
        ids.append(sid)
        conn.execute("INSERT INTO visitor_sessions (session_id, org_id, domain, visitor_id, landing_page, http_referrer, utm_source, utm_medium, utm_campaign, "
                     "ai_platform, device_category, started_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (sid, org, dom, f"v{i}", lp, ref, src, med, "spring" if med == "email" else None, ai, "desktop", _at(days)))
    conn.execute("INSERT INTO analytics_events (event_id, org_id, domain, visitor_id, session_id, event_name, page_url, event_ts_utc, ingested_at_utc) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", (f"{org}_ev", org, dom, "v0", ids[0], "page_view", "/", _at(1), _at(1)))
    for i, (sid, name, value, days) in enumerate(((ids[0], "purchase", 120.0, 2), (ids[2], "purchase", 49.0, 3), (ids[5], "lead_form", None, 2),
                                                  (ids[3], "purchase", 80.0, 4))):
        conn.execute("INSERT INTO conversion_events (event_id, org_id, domain, visitor_id, session_id, event_name, funnel_type, monetary_value, normalized_value_base, "
                     "currency, base_currency, event_ts_utc, ingested_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (f"{org}_c{i}", org, dom, "v", sid, name, "ecommerce", value, value, "USD", "USD", _at(days), _at(days)))
    conn.commit()
    conn.close()


def run(org, project, plan, user=OWNER):
    return engine.execute(org, project, plan, user=user)


def by(res, dim):
    return {r[dim]: r for r in res["rows"]}


# ------------------------------------------------------------------------------ catalogue and plans
def test_catalogue_documents_every_metric_and_covers_the_spec(env):
    d = catalog.describe()
    for m in d["metrics"]:
        assert m["definition"] and m["source"] and m["aggregation"] and m["freshness_hours"] > 0
        ds = catalog.DATASETS[m["dataset"]]
        assert set(m["dimensions"]) <= set(ds["dimensions"]) | {"date"}
    keys = {m["key"] for m in d["metrics"]}
    for required in ("ai_visibility_pct", "share_of_voice", "citation_count", "avg_ai_citation_position", "organic_clicks", "organic_impressions",
                     "backlink_count", "ai_referral_sessions", "conversions", "revenue", "sentiment_score", "prompt_coverage", "leads", "conversion_rate",
                     "avg_rank_position", "issue_count", "fanout_queries"):
        assert required in keys
    dims = {x["key"] for x in d["dimensions"]}
    assert {"date", "ai_engine", "prompt", "prompt_tag", "country", "city", "language", "competitor", "domain", "page", "product", "campaign", "workflow"} <= dims


def test_plan_validation_is_constrained(env):
    ok = validate({"metrics": ["ai_visibility_pct"], "dimensions": ["competitor"]})
    assert ok["date_range"] == {"preset": "last_28_days"} and ok["limit"] == 50
    bad = [({"metrics": ["DROP TABLE users"]}, "Unknown metric"), ({"metrics": ["ai_visibility_pct"], "sql": "select 1"}, "Unsupported plan field"),
           ({"metrics": ["ai_visibility_pct"], "org_id": "other"}, "Unsupported plan field"),
           ({"metrics": ["ai_visibility_pct"], "dimensions": ["keyword"]}, "cannot be grouped by Keyword"),
           ({"metrics": ["sentiment_score"], "dimensions": ["competitor"]}, "cannot be grouped"),
           ({"metrics": ["ai_visibility_pct"], "filters": [{"dimension": "prompt", "op": "regex", "values": ["x"]}]}, "Unknown filter operator"),
           ({"metrics": ["ai_visibility_pct"], "filters": [{"dimension": "prompt", "op": "in", "values": ["x"], "column": "org_id"}]}, "dimension, op and values only"),
           ({"metrics": ["ai_visibility_pct"], "date_range": {"preset": "custom", "start": "2020-01-01", "end": "2026-01-01"}}, "limited to 730 days"),
           ({"metrics": ["ai_visibility_pct"], "dimensions": ["prompt"], "sort": {"by": "ai_visibility_pct", "on": "change"}}, "needs a comparison"),
           ({"metrics": ["organic_clicks"], "compare": "previous_year"}, "previous period"),
           ({"metrics": ["ai_visibility_pct"], "limit": 100000}, "limit must be")]
    for plan, msg in bad:
        with pytest.raises(PlanError, match=msg):
            validate(plan)


# ------------------------------------------------------------------------------ engine numbers
def test_ai_visibility_rates_share_of_voice_and_coverage(env):
    p = seed_project("org_a")
    res = run("org_a", p, {"metrics": ["ai_visibility_pct", "share_of_voice"], "dimensions": ["competitor"], "date_range": {"preset": "last_28_days"}})
    rows = by(res, "competitor")
    # 3 valid answers in the period (the failed one is excluded): brand mentioned in 1, Rival in 3, Beta in 2
    assert rows["AcmeCRM"]["ai_visibility_pct"] == 33.3 and rows["AcmeCRM"]["ai_visibility_pct__basis"] == {"numerator": 1, "denominator": 3}
    assert rows["Rival"]["ai_visibility_pct"] == 100.0 and rows["Beta"]["ai_visibility_pct"] == 66.7
    assert rows["Rival"]["share_of_voice"] == 50.0 and rows["AcmeCRM"]["share_of_voice"] == 16.7  # 1 of 6 mentions
    assert res["totals"]["ai_visibility_pct"] == 33.3  # totals are your brand
    cov = res["coverage"][0]
    assert cov["observations"] == {"scheduled": 4, "valid": 3}
    assert any("3 of 4 scheduled observations" in w for w in res["warnings"])
    assert res["metrics"][0]["definition"] and res["explanations"][0].startswith("AI Visibility %")
    assert "1 ÷ 3" in res["explanations"][0]
    assert res["chart"]["type"] == "bar" and res["validation"]["passed"]
    assert res["references"] and res["references"][0]["records"][0]["observation_id"]
    # prompt tags are multi-valued: a prompt with two tags counts in both
    tags = by(run("org_a", p, {"metrics": ["ai_visibility_pct"], "dimensions": ["prompt_tag"], "date_range": {"preset": "last_90_days"}}), "prompt_tag")
    assert set(tags) == {"comparison", "feature", "email"} and tags["feature"]["ai_visibility_pct"] == tags["email"]["ai_visibility_pct"] == 33.3
    # nothing measured is not zero
    empty = run("org_a", p, {"metrics": ["ai_visibility_pct"], "date_range": {"preset": "custom", "start": "2026-01-01", "end": "2026-01-31"}})
    assert empty["totals"]["ai_visibility_pct"] is None and any("No AI visibility observations" in w for w in empty["warnings"])


def test_comparisons_gains_losses_and_competitor_gap(env):
    p = seed_project("org_a")
    res = run("org_a", p, {"metrics": ["competitor_citation_count"], "dimensions": ["competitor"], "date_range": {"preset": "last_30_days"},
                           "compare": "previous_period", "sort": {"by": "competitor_citation_count", "on": "change", "direction": "desc"}})
    assert [(r["competitor"], r["competitor_citation_count__prev"], r["competitor_citation_count"]) for r in res["rows"]] == [("Rival", 1, 3), ("Beta", 0, 1)]
    lost = run("org_a", p, {"metrics": ["own_citation_count"], "dimensions": ["page"], "date_range": {"preset": "last_30_days"}, "compare": "previous_period",
                            "having": {"metric": "own_citation_count", "on": "change", "op": "<", "value": 0}})
    assert {r["page"] for r in lost["rows"]} == {"acmecrm.io/pricing", "acmecrm.io/email"} and all(r["own_citation_count"] == 0 for r in lost["rows"])
    gap = by(run("org_a", p, {"metrics": ["competitor_only_citations"], "dimensions": ["domain"]}), "domain")
    assert set(gap) == {"g2.com", "capterra.com"}  # third-party sources in answers with competitors and without us
    ranks = run("org_a", p, {"metrics": ["avg_rank_position"], "dimensions": ["keyword"], "date_range": {"preset": "last_30_days"}, "compare": "previous_period",
                             "sort": {"by": "avg_rank_position", "on": "change", "direction": "desc"},
                             "having": {"metric": "avg_rank_position", "on": "change", "op": ">", "value": 0}})
    assert [(r["keyword"], r["avg_rank_position__prev"], r["avg_rank_position"]) for r in ranks["rows"]] == [("crm software", 4.0, 9.0)]
    empty_prev = run("org_a", p, {"metrics": ["citation_count"], "date_range": {"preset": "last_7_days"}, "compare": "previous_period"})
    assert any("comparison period" in w and "no Citation Count data" in w for w in empty_prev["warnings"])


def test_first_party_traffic_revenue_products_and_ratio(env):
    p = seed_project("org_a")
    no_site = run("org_a", p, {"metrics": ["sessions"]})
    assert no_site["totals"]["sessions"] is None and no_site["coverage"][0]["status"] == "NOT_CONFIGURED"
    seed_site("org_a", p)
    rev = by(run("org_a", p, {"metrics": ["revenue", "conversions"], "dimensions": ["page"], "date_range": {"preset": "last_28_days"}}), "page")
    assert rev["acmecrm.io/pricing/pro"]["revenue"] == 120.0 and rev["acmecrm.io/pricing/pro"]["conversions"] == 2
    assert rev["acmecrm.io/blog/a"]["revenue"] == 80.0
    ai = by(run("org_a", p, {"metrics": ["ai_referral_sessions"], "dimensions": ["product"], "date_range": {"preset": "last_28_days"}}), "product")
    assert ai["Pro Plan"]["ai_referral_sessions"] == 2 and ai["Starter Plan"]["ai_referral_sessions"] == 1
    ch = by(run("org_a", p, {"metrics": ["sessions"], "dimensions": ["channel"], "date_range": {"preset": "last_28_days"}}), "channel")
    assert ch["ai"]["sessions"] == 3 and ch["organic_search"]["sessions"] == 2 and ch["email"]["sessions"] == 1
    cr = by(run("org_a", p, {"metrics": ["conversion_rate"], "dimensions": ["channel"], "date_range": {"preset": "last_28_days"}}), "channel")
    assert cr["ai"]["conversion_rate"] == round(2 / 3 * 100, 2) and cr["email"]["conversion_rate"] == 100.0
    leads = run("org_a", p, {"metrics": ["leads"], "dimensions": ["campaign"], "date_range": {"preset": "last_28_days"}})
    assert by(leads, "campaign")["spring"]["leads"] == 1
    res = run("org_a", p, {"metrics": ["revenue"], "dimensions": ["page"]})
    assert res["references"] == []  # first-party visits are never listed row by row
    assert any("Revenue is in USD" in w for w in res["warnings"])


# ------------------------------------------------------------------------------ isolation and permissions
def test_tenant_isolation_and_literal_filters(env):
    a = seed_project("org_a")
    b = seed_project("org_b", domain="other.io")
    res_b = run("org_b", b, {"metrics": ["valid_answers"], "date_range": {"preset": "last_90_days"}})
    res_a = run("org_a", a, {"metrics": ["valid_answers"], "date_range": {"preset": "last_90_days"}})
    assert res_a["totals"]["valid_answers"] == res_b["totals"]["valid_answers"] == 5  # each sees only its own 5 valid answers
    # a different project of the same org is a separate scope
    from app.workspace.store import get_registry

    p2 = get_registry().create_project("org_a", primary_domain="second.io", actor="t")
    assert run("org_a", p2, {"metrics": ["valid_answers"], "date_range": {"preset": "last_90_days"}})["totals"]["valid_answers"] is None
    inj = run("org_a", a, {"metrics": ["citation_count"], "dimensions": ["domain"],
                           "filters": [{"dimension": "domain", "op": "in", "values": ["x' OR '1'='1", "g2.com"]}], "date_range": {"preset": "last_90_days"}})
    assert set(by(inj, "domain")) == {"g2.com"}


def test_sensitive_datasets_follow_the_org_policy(env):
    p = seed_project("org_a")
    seed_site("org_a", p)
    viewer = SimpleNamespace(user_id="u_v", email="v@x.io", role="viewer")
    with pytest.raises(engine.AccessDenied, match="Conversions and Revenue"):
        run("org_a", p, {"metrics": ["revenue"]}, user=viewer)
    with pytest.raises(engine.AccessDenied):
        run("org_a", p, {"metrics": ["conversion_rate"]}, user=viewer)
    assert run("org_a", p, {"metrics": ["sessions"]}, user=viewer)["totals"]["sessions"] is not None  # sessions are not sensitive
    store.save_settings("org_a", "owner", sensitive_roles=["viewer"])
    assert run("org_a", p, {"metrics": ["revenue"]}, user=viewer)["totals"]["revenue"] == 249.0
    assert "owner" in store.settings("org_a")["sensitive_roles"]  # owners can never be locked out
    with pytest.raises(ValueError):
        store.save_settings("org_a", "owner", sensitive_roles=["superuser"])


# ------------------------------------------------------------------------------ analyst
def _ask(org, p, sid, q, user=OWNER):
    return asyncio.run(analyst.ask(org, p, user, sid, q))


def test_analyst_answers_the_example_questions_with_evidence(env):
    p = seed_project("org_a")
    seed_site("org_a", p)
    store.save_settings("org_a", "owner", analyst_llm=False)
    sid = analyst.create_session("org_a", p["project_id"], OWNER)["session_id"]
    a = _ask("org_a", p, sid, "Which competitor gained the most AI citations in the last 30 days?")
    assert a["intent"] == "query" and a["headline"].startswith("**Rival** recorded the largest increase in Competitor Citations: 1 → 3")
    for k in ("interpretation", "metrics_used", "date_range", "coverage", "result", "sources", "warnings", "explanations", "chart", "validation"):
        assert k in a
    assert {e["url"] for e in a["evidence"]} == {"https://rival.com/crm", "https://rival.com/email", "https://rival.com/sync"}
    assert a["focus"] == {"competitor": "Rival"}
    # follow-up: drill into the same competitor, period and comparison
    f = _ask("org_a", p, sid, "Which prompts caused the increase?")
    assert f["intent"] == "drilldown"
    assert {"dimension": "competitor", "op": "in", "values": ["Rival"]} in f["plan"]["filters"] and f["plan"]["dimensions"] == ["prompt"]
    assert f["plan"]["compare"] == "previous_period" and f["plan"]["date_range"] == {"preset": "last_30_days"}
    assert f["headline"].startswith("**crm with email sync** recorded the largest increase")
    assert {(e["prompt"], e["ai_engine"], e["url"]) for e in f["evidence"]} == {("crm with email sync", "ChatGPT", "https://rival.com/email"),
                                                                             ("crm with email sync", "Gemini", "https://rival.com/sync")}
    ev = _ask("org_a", p, sid, "Show the source URLs")
    assert ev["intent"] == "evidence" and len(ev["evidence"]) == 2
    ex = _ask("org_a", p, sid, "How was this calculated?")
    assert ex["intent"] == "explain" and ex["steps"] and any("Competitor Citations" in x for x in ex["explanations"])
    cases = {
        "Which prompts have the lowest brand visibility in the last 90 days?": ("ai_visibility_pct", ["prompt"], "**crm with email sync** has the lowest"),
        "Which pages lost citations in the last 30 days?": ("own_citation_count", ["page"], "recorded the largest decrease"),
        "Which domains cite competitors but not us?": ("competitor_only_citations", ["domain"], "has the highest Citations in Answers Without You"),
        "Which keywords have declining rankings in the last 30 days?": ("avg_rank_position", ["keyword"], "**crm software** worsened the most"),
        "Which landing pages generate the most revenue?": ("revenue", ["page"], "**acmecrm.io/pricing/pro** has the highest Revenue: **120.00**"),
        "Which products receive the most AI referrals?": ("ai_referral_sessions", ["product"], "**Pro Plan** has the highest AI Referral Sessions: **2**"),
    }
    for q, (metric, dims, head) in cases.items():
        a = _ask("org_a", p, sid, q)
        assert a["plan"]["metrics"][0] == metric and a["plan"]["dimensions"] == dims, (q, a["plan"])
        assert head in a["headline"], (q, a["headline"])
    s = _ask("org_a", p, sid, "Summarise this session")
    assert s["intent"] == "summarize" and len(s["summary"]) >= 8
    sv = _ask("org_a", p, sid, "save this as Product referrals")
    assert sv["saved_query"]["title"] == "Product referrals" and sv["saved_query"]["plan"]["metrics"] == ["ai_referral_sessions"]
    hist = reports.history("org_a", p["project_id"])
    assert len(hist) >= 12 and all(h["source"] == "analyst" for h in hist)


def test_analyst_follow_ups_keep_context(env):
    p = seed_project("org_a")
    store.save_settings("org_a", "owner", analyst_llm=False)
    sid = analyst.create_session("org_a", p["project_id"], OWNER)["session_id"]
    a = _ask("org_a", p, sid, "What is our share of voice vs Rival on ChatGPT in the last 90 days?")
    assert a["plan"]["dimensions"] == ["competitor"] and {"dimension": "ai_engine", "op": "in", "values": ["chatgpt"]} in a["plan"]["filters"]
    assert sorted(next(f for f in a["plan"]["filters"] if f["dimension"] == "competitor")["values"]) == ["AcmeCRM", "Rival"]
    t = _ask("org_a", p, sid, "how does that trend weekly")
    assert t["plan"]["dimensions"] == ["date", "competitor"] and t["plan"]["granularity"] == "week" and t["chart"]["type"] == "line"
    g = _ask("org_a", p, sid, "what about gemini?")
    assert {"dimension": "ai_engine", "op": "in", "values": ["gemini"]} in g["plan"]["filters"] and g["plan"]["dimensions"] == ["date", "competitor"]
    c = _ask("org_a", p, sid, "show it as a bar chart")
    assert c["intent"] == "chart" and c["chart"]["type"] == "bar"
    h = _ask("org_a", p, sid, "hello there")
    assert h["intent"] == "clarify" and h["suggestions"]
    sess = analyst.get_session("org_a", p["project_id"], OWNER, sid)
    assert [t["seq"] for t in sess["turns"]] == [1, 2, 3, 4, 5]
    other = SimpleNamespace(user_id="u_other", email="o@x.io", role="owner")
    with pytest.raises(KeyError):
        analyst.get_session("org_a", p["project_id"], other, sid)  # sessions are private to their user


def test_model_interpreter_only_produces_validated_plans(env, monkeypatch):
    p = seed_project("org_a")
    sid = analyst.create_session("org_a", p["project_id"], OWNER)["session_id"]
    from app.workflows import llm as wl

    replies = iter([
        json.dumps({"intent": "query", "plan": {"metrics": ["recommendation_rate"], "dimensions": ["ai_engine"], "date_range": {"preset": "last_90_days"}}}),
        json.dumps({"intent": "query", "plan": {"metrics": ["recommendation_rate"], "sql": "SELECT * FROM users"}}),
        "SELECT * FROM ai_visibility_observations",
    ])
    calls = []

    async def fake_complete(org, choice, system, user, **kw):
        calls.append(json.loads(user))
        return {"text": next(replies), "cost_usd": 0.001, "model": "test"}

    monkeypatch.setattr(wl, "complete", fake_complete)
    a = _ask("org_a", p, sid, "Where do assistants vouch for us?")
    assert a["interpreter"] == "llm" and a["plan"]["metrics"] == ["recommendation_rate"] and a["result"]["rows"]
    # the model sees the question and the catalogue only: no data rows, no tenant identifiers
    assert set(calls[0]) == {"question", "previous_plan", "focus", "catalogue"}
    assert "org_a" not in json.dumps(calls[0]) and p["project_id"] not in json.dumps(calls[0]) and "rival.com/crm" not in json.dumps(calls[0])
    b = _ask("org_a", p, sid, "Where else do assistants vouch for us?")
    assert b["intent"] == "clarify"  # the model's plan had an extra field and was rejected
    c = _ask("org_a", p, sid, "Run my raw query please")
    assert c["intent"] == "clarify" and "rows" not in c
    store.save_settings("org_a", "owner", analyst_llm=False)
    d = _ask("org_a", p, sid, "Where do assistants vouch for us?")
    assert d["intent"] == "clarify" and len(calls) == 3  # the model is not called when the organisation turns it off


def test_event_impact_compares_before_and_after_publishing(env):
    p = seed_project("org_a")
    seed_site("org_a", p)
    from app.geo_studio import store as gs

    with gs.conn():  # creates the GEO Content Studio tables
        pass
    store.insert("gs_publishes", {"publish_id": "pub1", "content_id": "c1", "org_id": "org_a", "project_id": p["project_id"], "version": 1, "integration_id": "i",
                                  "provider": "wordpress", "operation": "create", "status": "live", "published_url": "https://acmecrm.io/blog/a",
                                  "result_json": "{}", "created_by": "t", "created_at": _at(10), "executed_at": _at(10)})
    store.save_settings("org_a", "owner", analyst_llm=False)
    sid = analyst.create_session("org_a", p["project_id"], OWNER)["session_id"]
    a = _ask("org_a", p, sid, "Did organic traffic increase after publishing new content?")
    assert a["intent"] == "event_impact"
    # organic sessions: 1 in the 10 days before (day 30/31 are outside), 2 in the days after (days 4 and 9)
    rows = {r["window"].split(" ")[0]: r["sessions"] for r in a["result"]["rows"]}
    assert rows == {"Before": 0, "After": 2}
    assert a["headline"].startswith("Yes — Sessions (organic search) **increased**") and any("not that the content caused it" in w for w in a["warnings"])


# ------------------------------------------------------------------------------ API: reports, sharing, exports, history, isolation
def _signup(name="BI"):
    from app.main import app

    c = TestClient(app)
    r = c.post(f"{API}/auth/signup", json={"full_name": "Owner", "email": f"bi_{uuid.uuid4().hex[:10]}@example.com", "password": "OwnerPass1",
                                          "organization_name": f"{name} {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    me = c.get(f"{API}/auth/me").json()["user"]
    return c, me.get("org_id") or me["organization"]["org_id"]


def test_api_reports_sharing_exports_history_and_isolation(env):
    c, org = _signup()
    pid = c.post(f"{API}/projects", json={"primary_domain": "acmecrm.io"}).json()["project_id"]
    from app.workspace.store import get_registry

    # put AI visibility data into this org's project
    proj = seed_project(org, domain="acme-two.io")
    pid = proj["project_id"]
    cat = c.get(f"{API}/bi/catalog").json()
    assert len(cat["metrics"]) >= 40 and all("allowed" in d for d in cat["datasets"])
    assert c.get(f"{API}/projects/{pid}/bi/coverage").json()[0]["status"] == "MEASURED"
    plan = {"metrics": ["ai_visibility_pct"], "dimensions": ["competitor"], "date_range": {"preset": "last_90_days"}}
    q = c.post(f"{API}/projects/{pid}/bi/query", json={"plan": plan})
    assert q.status_code == 200 and q.json()["rows"]
    assert c.post(f"{API}/projects/{pid}/bi/query", json={"plan": {"metrics": ["nope"]}}).status_code == 422
    d = c.post(f"{API}/projects/{pid}/bi/drill", json={"plan": plan, "row": {"competitor": "Rival"}}).json()
    assert d["records"] and all(r["competitor"] == "Rival" for r in d["records"])
    vals = c.post(f"{API}/projects/{pid}/bi/dimension-values", json={"dimension": "prompt", "metric": "ai_visibility_pct"}).json()["values"]
    assert set(vals) == {"best crm for small teams", "crm with email sync"}
    # analyst over HTTP
    s = c.post(f"{API}/projects/{pid}/bi/sessions", json={}).json()
    a = c.post(f"{API}/projects/{pid}/bi/sessions/{s['session_id']}/ask", json={"question": "Which prompts have the lowest brand visibility?"}).json()
    assert a["plan"]["dimensions"] == ["prompt"]
    # saved query and report
    sq = c.post(f"{API}/projects/{pid}/bi/queries", json={"title": "Visibility by competitor", "plan": plan}).json()
    assert c.get(f"{API}/projects/{pid}/bi/queries").json()[0]["query_id"] == sq["query_id"]
    rep = c.post(f"{API}/projects/{pid}/bi/reports", json={"title": "Monthly AI", "widgets": [
        {"title": "Visibility", "plan": plan}, {"title": "Trend", "plan": {**plan, "dimensions": ["date"], "chart": "line"}}]}).json()
    assert c.post(f"{API}/projects/{pid}/bi/reports", json={"title": "Bad", "widgets": [{"plan": {"metrics": ["x"]}}]}).status_code == 422
    ran = c.post(f"{API}/projects/{pid}/bi/reports/{rep['report_id']}/run").json()
    assert len(ran["widgets"]) == 2 and ran["summary"][0].startswith("Visibility: **Rival**")
    sh = c.post(f"{API}/projects/{pid}/bi/reports/{rep['report_id']}/share", json={"expires_days": 7}).json()
    from app.main import app

    anon = TestClient(app)
    pub = anon.get(f"{API}/public/bi-reports/{sh['token']}")
    assert pub.status_code == 200 and pub.json()["widgets"][0]["result"]["rows"]
    assert org not in pub.text and pid not in pub.text  # no tenant identifiers in the snapshot
    assert anon.get(f"{API}/public/bi-reports/nope").status_code == 404
    c.post(f"{API}/projects/{pid}/bi/shares/{sh['share_id']}/revoke")
    assert anon.get(f"{API}/public/bi-reports/{sh['token']}").status_code == 410
    # exports
    ex = c.post(f"{API}/projects/{pid}/bi/exports", json={"kind": "query", "format": "csv", "plan": {**plan, "dimensions": ["prompt"]}, "title": "q"}).json()
    body = c.get(f"{API}/projects/{pid}/bi/exports/{ex['export_id']}/download")
    assert body.status_code == 200 and "AI Visibility % (%)" in body.content.decode("utf-8-sig") and "Calculation" in body.content.decode("utf-8-sig")
    pdf = c.post(f"{API}/projects/{pid}/bi/exports", json={"kind": "report", "format": "pdf", "report_id": rep["report_id"]}).json()
    assert pdf["status"] == "ready" and pdf["media_type"] == "application/pdf"
    js = c.post(f"{API}/projects/{pid}/bi/exports", json={"kind": "report", "format": "json", "report_id": rep["report_id"]}).json()
    assert len(c.get(f"{API}/projects/{pid}/bi/exports").json()) == 3 and js["rows"] > 0
    hist = c.get(f"{API}/projects/{pid}/bi/history").json()
    assert {h["source"] for h in hist} >= {"builder", "analyst", "report"} and any(h["status"] == "invalid" for h in hist)
    # another organisation sees none of it
    c2, _ = _signup("Other")
    for path in (f"/projects/{pid}/bi/coverage", f"/projects/{pid}/bi/queries", f"/projects/{pid}/bi/reports/{rep['report_id']}",
                 f"/projects/{pid}/bi/exports/{ex['export_id']}/download", f"/projects/{pid}/bi/history"):
        assert c2.get(API + path).status_code == 404, path
    assert c2.post(f"{API}/projects/{pid}/bi/query", json={"plan": plan}).status_code == 404
    assert c2.post(f"{API}/projects/{pid}/bi/sessions/{s['session_id']}/ask", json={"question": "visibility"}).status_code == 404
    assert get_registry()  # registry untouched by the other org


def test_csv_export_neutralises_formulas(env):
    res = {"columns": [{"key": "page", "label": "Page", "kind": "dimension"}, {"key": "n", "label": "N", "kind": "metric", "unit": ""}],
           "rows": [{"page": "=HYPERLINK(\"http://evil\")", "n": -3}, {"page": "+cmd", "n": 2}], "interpretation": "x", "explanations": [], "warnings": [],
           "sources": []}
    text = reports.to_csv(res).decode("utf-8-sig")
    assert "'=HYPERLINK" in text and "'+cmd" in text and ",-3" in text
