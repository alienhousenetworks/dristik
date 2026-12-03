"""GEO Phase 5 / plan §4: independent scores, citation readiness, entity surfaces,
crawler policy matrix, live visibility metrics, and readiness never shown as visibility."""
import asyncio
from types import SimpleNamespace

from app.domain.canonical.ownership import classify_pillars
from app.domain.models import CrawlManifest, PageEvidence
from app.domain.scoring.canonical_scorecard import PILLAR_CAPABILITY_WEIGHTS, CanonicalScorecardEngine
from app.geo.adapters.base import BaseGeoEngineAdapter, EngineRawResponse
from app.geo.citation_passages import CitationPassageAnalyzer
from app.geo.crawler_policy_matrix import build_crawler_policy_matrix
from app.geo.entity_surfaces import evaluate_entity_surfaces
from app.geo.live_visibility_metrics import compute_live_visibility
from app.reports.books.render import geo_five_scores

GEO_CAPS = {
    "entity_intelligence", "claim_verifiability", "knowledge_coverage", "content_extractability",
    "citation_readiness", "geo_structured_data", "ai_crawler_access", "source_authority",
    "ai_retrieval_testing", "citation_quality",
}


def _caps(report):
    card = CanonicalScorecardEngine.evaluate_from_report(report, force_recompute=True)
    return {c.capability_id: c for c in card.pillars["GEO"].capabilities}


def _readiness_only_report(**extra):
    dims = {k: {"score": v} for k, v in {
        "entity_clarity": 70.0, "factual_grounding": 40.0, "answerability": 55.0,
        "content_extractability": 61.0, "structured_data_quality": 33.0,
        "ai_crawler_accessibility": 90.0, "citation_readiness": 47.0,
    }.items()}
    return SimpleNamespace(
        analysis_id="run_p5", domain="example.com",
        crawl_manifest=SimpleNamespace(pages=[{"url": "/"}], total_pages_discovered=1),
        geo_readiness=SimpleNamespace(extractability_score=56.0, dimension_scores=dims),
        **extra,
    )


# --- §4.6 scoring --------------------------------------------------------------

def test_geo_has_ten_independent_capabilities_summing_to_100():
    assert set(PILLAR_CAPABILITY_WEIGHTS["GEO"]) == GEO_CAPS
    assert sum(PILLAR_CAPABILITY_WEIGHTS["GEO"].values()) == 100.0


def test_each_capability_uses_its_own_dimension_and_never_the_composite():
    caps = _caps(_readiness_only_report())
    assert caps["entity_intelligence"].measured_score == 70.0
    assert caps["claim_verifiability"].measured_score == 40.0
    assert caps["knowledge_coverage"].measured_score == 55.0
    assert caps["content_extractability"].measured_score == 61.0
    assert caps["geo_structured_data"].measured_score == 33.0
    assert caps["ai_crawler_access"].measured_score == 90.0
    assert caps["citation_readiness"].measured_score == 47.0
    assert 56.0 not in {c.measured_score for c in caps.values()}


def test_readiness_is_never_scored_as_visibility_or_authority():
    caps = _caps(_readiness_only_report())
    for cid in ("ai_retrieval_testing", "citation_quality", "source_authority"):
        assert caps[cid].measured_score is None, cid
        assert caps[cid].acceptance_passed is False, cid


def test_live_visibility_measured_only_with_recorded_queries():
    log = [{"query": "best robot arm vendor", "engine": "Perplexity", "timestamp": "2026-12-01T00:00:00Z",
            "answer": "...", "citations": []}]
    card = {"successful_runs": 4, "mention_rate_pct": 25.0, "citation_accuracy_pct": 80.0,
            "citations_checked": 5, "query_log": log}
    caps = _caps(_readiness_only_report(ai_visibility_scorecard=card))
    assert caps["ai_retrieval_testing"].status == "MEASURED"
    assert caps["ai_retrieval_testing"].measured_score == 25.0
    assert caps["citation_quality"].measured_score == 80.0


def test_external_authority_scored_only_from_measured_connector():
    connected = _caps(_readiness_only_report(external_authority={"status": "CONNECTED", "authority_score": 70}))
    assert connected["source_authority"].measured_score is None
    measured = _caps(_readiness_only_report(external_authority={"status": "MEASURED", "authority_score": 42, "provider": "ahrefs"}))
    assert measured["source_authority"].measured_score == 42.0


def test_book_five_scores_keep_readiness_and_visibility_apart():
    r = {"geo_readiness": {"extractability_score": 56.0, "dimension_scores": {"ai_crawler_accessibility": {"score": 90.0}},
                           "entity_surfaces": {"consistency_score": 80.0, "compared_pairs": 5}}}
    five = {x["label"]: x["value"] for x in geo_five_scores(r)}
    assert five["Readiness"] == "56"
    assert five["Crawler access"] == "90"
    assert five["Entity consistency"] == "80"
    assert five["External authority"] == "—"
    assert five["Live visibility"] == "—"


# --- §4.4 citation readiness ---------------------------------------------------

def _score(text, brand="AlienHouse Networks", **kw):
    page = PageEvidence(url="https://x.com/a", title="t", body_text=text, **kw)
    return CitationPassageAnalyzer(brand).analyze([page]).passages[0]


def test_topic_words_earn_no_specificity():
    stuffed = _score("Our AI enterprise cloud API platform uses AI and cloud and enterprise SaaS tools for AI teams in the enterprise.")
    assert stuffed.checks["specific_claim"] is False
    assert stuffed.checks["source_identifiable"] is False
    strong = _score("AlienHouse Networks provides AI engineering, cloud solutions and digital marketing services "
                    "for enterprise customers in India and the United States.")
    assert strong.total_score > stuffed.total_score
    assert strong.readiness_tier == "HIGHLY_CITABLE"


def test_fluff_passage_is_weak():
    weak = _score("We deliver innovative, next-generation solutions to empower businesses across every industry with seamless technology.")
    assert weak.readiness_tier == "WEAK"
    assert weak.checks["specific_claim"] is False


def test_unsupported_quantities_and_superlatives_fail_support_and_linking():
    p = _score("AlienHouse Networks is the leading AI agency with 99% client satisfaction across 500 projects delivered.")
    assert p.checks["factually_supported"] is False
    assert p.checks["sources_linked"] is False
    linked = _score("According to the 2025 Clutch survey (https://clutch.co/x), AlienHouse Networks holds a 4.9 rating from 37 clients.")
    assert linked.checks["factually_supported"] is True
    assert linked.checks["sources_linked"] is True


def test_self_containment_and_not_applicable_checks():
    p = _score("This makes it the best choice for teams that need faster delivery and better quality in every project.")
    assert p.checks["self_contained"] is False
    assert p.checks["quotable"] is False
    plain = _score("AlienHouse Networks designs websites and mobile apps for retail brands in Kolkata and Bengaluru.")
    assert plain.checks["dates_and_units"] is None  # no quantities: not applicable
    assert plain.checks["not_contradicted"] is None


def test_contradictions_across_pages_are_detected():
    pages = [
        PageEvidence(url="https://x.com/a", title="t", body_text="AlienHouse Networks was founded in 2015 in Kolkata and has served 120 clients across 9 countries."),
        PageEvidence(url="https://x.com/b", title="t", body_text="AlienHouse Networks was founded in 2018 and builds data platforms for retail brands in Europe."),
    ]
    res = CitationPassageAnalyzer("AlienHouse Networks").analyze(pages)
    assert res.contradictions and res.contradictions[0]["claim"] == "founded_year"
    assert all(p.checks["not_contradicted"] is False for p in res.passages)


def test_no_passages_is_unmeasured_not_forty():
    res = CitationPassageAnalyzer("X").analyze([PageEvidence(url="https://x.com", title="t", body_text="short")])
    assert res.citation_readiness_score is None


# --- §4.5 adapters and live metrics ---------------------------------------------

def test_every_adapter_response_records_its_query():
    class Fake(BaseGeoEngineAdapter):
        engine_id = "fake"

        async def execute_query(self, prompt, locale="en-US", client=None):
            return EngineRawResponse(engine_id="fake", engine_name="Fake", model_version="1", raw_content="ok")

    resp = asyncio.run(Fake(api_key="k").execute_prompt({"prompt": "who builds robot arms?"}))
    assert resp.query == "who builds robot arms?"
    norm = Fake(api_key="k").normalize_response(resp)
    assert norm["query"] == "who builds robot arms?" and norm["queried_at"]


def _row(qid, engine, answer, mentioned, cited=False, citations=None, recommended=None, intent="recommendation"):
    return {"query_id": qid, "query": qid, "intent": intent, "engine_id": engine, "engine": engine,
            "timestamp": "2026-12-01T00:00:00Z", "answer": answer, "citations": citations or [],
            "brand_mentioned": mentioned, "brand_cited": cited, "recommended": recommended, "competitors_mentioned": []}


def test_live_metrics_share_of_voice_coverage_accuracy_and_persistence():
    log = [
        _row("q1", "pplx", "Acme Robotics builds welding arms for car plants. Zeta also sells arms.", True, True,
             ["https://acme.com/products"], recommended=True),
        _row("q2", "pplx", "Zeta and Omni are popular choices.", False),
        _row("q3", "pplx", "Acme Robotics makes cheese.", True, True, ["https://acme.com/about"]),
    ]
    pages = {"https://acme.com/products": "Acme Robotics builds welding arms used in car plants worldwide.",
             "https://acme.com/about": "Acme Robotics is an industrial robotics company in Austin."}
    prev = [{"query_id": "q1", "engine_id": "pplx", "brand_mentioned": True},
            {"query_id": "q2", "engine_id": "pplx", "brand_mentioned": True}]
    m = compute_live_visibility(log, brand="Acme Robotics", target_domain="acme.com",
                                competitors=["Zeta", "Omni"], page_text_by_url=pages, previous_query_log=prev)
    assert m["brand_mention_rate_pct"] == 66.7
    assert m["share_of_voice_pct"] == 40.0          # 2 brand mentions vs 3 competitor mentions
    assert m["query_coverage_pct"] == 66.7
    assert m["citations_checked"] == 2
    assert m["citation_accuracy_pct"] == 50.0       # the "cheese" answer is not on the cited page
    assert m["citation_persistence_pct"] == 50.0    # q1 kept, q2 lost
    assert m["recommendation_rate_pct"] == 33.3


def test_live_metrics_unmeasured_without_answers():
    m = compute_live_visibility([], brand="Acme", target_domain="acme.com")
    assert all(m[k] is None for k in ("brand_mention_rate_pct", "share_of_voice_pct", "citation_accuracy_pct",
                                      "citation_persistence_pct", "query_coverage_pct"))


# --- §4.2 entity surfaces --------------------------------------------------------

def _entity_pages():
    home = PageEvidence(
        url="https://acme.com/", title="Acme Robotics | Industrial arms",
        meta_description="Acme Robotics builds industrial robot arms for car factories.",
        body_text="Call 415-555-0101. Founded in 2012.",
        external_links=["https://www.linkedin.com/company/acme-robotics"],
        raw_schema=[
            {"@type": "Organization", "name": "Acme Robotics Inc", "telephone": "+1 415 555 0199", "foundingDate": "2015",
             "sameAs": ["https://www.linkedin.com/company/acme-other"]},
            {"@type": "Organization", "name": "Zeta Holdings"},
        ],
    )
    about = PageEvidence(url="https://acme.com/about", title="About", body_text="Acme was founded in 2012 in Austin.")
    return [home, about]


def test_entity_surfaces_detect_conflicts_and_stay_separate_from_authority():
    ext = {"citation_summary": {"listing_details": [{"source": "yelp.com", "name": "Acme Robotics", "phone": "415-555-0101"}]}}
    r = evaluate_entity_surfaces(_entity_pages(), "Acme Robotics", ext)
    kinds = {c.kind for c in r.conflicts}
    assert {"founding_date", "phone", "duplicate_entity", "social_links"} <= kinds
    assert r.consistency_score is not None and r.consistency_score < 100
    status = {s.surface: s.status for s in r.surfaces}
    assert status["directories"] == "OBSERVED"
    assert status["external_publications"] == "NOT_CONNECTED"
    assert "not external authority" in r.disclaimer
    assert any(m.value == "Zeta Holdings" for m in r.entities["brand"])


def test_entity_surfaces_without_connector_mark_directories_not_connected():
    r = evaluate_entity_surfaces(_entity_pages(), "Acme Robotics", None)
    assert {s.surface: s.status for s in r.surfaces}["directories"] == "NOT_CONNECTED"


# --- §4.3 crawler policy matrix -----------------------------------------------------

def test_crawler_matrix_evaluates_each_ai_agent_and_llms_validity():
    m = CrawlManifest(
        base_url="https://acme.com", robots_txt_status="PRESENT",
        robots_txt_content="User-agent: GPTBot\nDisallow: /\n\nUser-agent: PerplexityBot\nDisallow: /\n\nUser-agent: *\nAllow: /",
        llms_txt_status="PRESENT", llms_txt_content="<!doctype html><html>Not found</html>",
        llms_full_txt_status="MISSING",
    )
    rows = {r["signal"]: r for r in build_crawler_policy_matrix(m, _entity_pages(), "Acme Robotics")["signals"]}
    assert len(rows) == 10
    bots = {b["user_agent"]: b["root_allowed"] for b in rows["ai_crawler_rules"]["evidence"]["crawlers"]}
    assert bots["GPTBot"] is False and bots["PerplexityBot"] is False and bots["OAI-SearchBot"] is True
    assert rows["ai_crawler_rules"]["status"] == "FAIL"  # a retrieval crawler is blocked
    assert rows["llms_txt"]["status"] == "FAIL"           # soft 404 served as HTML
    assert "does not guarantee" in rows["llms_txt"]["limitation"]
    assert rows["javascript"]["status"] == "NOT_MEASURED"


def test_crawler_matrix_unknown_robots_is_not_measured():
    rows = {r["signal"]: r for r in build_crawler_policy_matrix(CrawlManifest(base_url="https://a.com"), [], "")["signals"]}
    assert rows["robots_txt"]["status"] == "NOT_MEASURED"
    assert rows["ai_crawler_rules"]["status"] == "NOT_MEASURED"


# --- GEO-01 ownership --------------------------------------------------------------

def test_heading_outline_finding_is_owned_by_cro_not_geo():
    owner, linked = classify_pillars("GEO", "WCAG 1.3.1 heading outline skips levels")
    assert owner == "CRO" and "GEO" not in linked
    owner, linked = classify_pillars("GEO", "Heading hierarchy prevents passage extraction by AI engines")
    assert owner == "CRO" and "GEO" in linked
