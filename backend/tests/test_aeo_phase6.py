"""AEO Phase 6 / plan §5: buyer question intelligence, answer quality, separate visibility
metrics, AEO-01 heading findings, live question selection, and question-level scoring."""
from types import SimpleNamespace

from app.aeo.question_intelligence import (
    INTENTS,
    build_question_intelligence,
    classify_intent,
    compare_runs,
    consolidate,
    heading_findings,
    live_test_selection,
    snapshot,
)
from app.domain.canonical.ownership import classify_pillars
from app.domain.models import BusinessProfile, PageEvidence, PageSection
from app.domain.scoring.canonical_scorecard import PILLAR_CAPABILITY_WEIGHTS, CanonicalScorecardEngine
from app.geo.audit_monitor import _suite_with_aeo_questions

BRAND = "AlienHouse Networks"
GOOD = ("An enterprise AI engineering company designs, builds and integrates AI-powered systems into business "
        "operations, including workflow automation, knowledge retrieval, predictive models and enterprise software.")
WEAK = "We provide innovative AI solutions that transform businesses."


def _pages():
    home = PageEvidence(
        url="https://ah.com/", title="AlienHouse",
        h2=["Lets Get an Intro", "What does an enterprise AI engineering company do?", "How do I book a call?"],
        sections=[
            PageSection(section_id="s1", heading_text="Lets Get an Intro", body_text="Say hello."),
            PageSection(section_id="s2", heading_text="What does an enterprise AI engineering company do?", body_text=GOOD),
            PageSection(section_id="s3", heading_text="How do I book a call?", body_text="Click."),
        ],
        internal_links=["https://ah.com/contact"],
    )
    svc = PageEvidence(url="https://ah.com/services", title="Services",
                       sections=[PageSection(section_id="a", heading_text="Our services", body_text=WEAK)])
    return [home, svc]


def _profile():
    return BusinessProfile(business_name=BRAND, services=["cloud migration"], target_audience="enterprises")


def test_six_intents_are_classified():
    cases = {
        "What is enterprise AI engineering?": "informational",
        "Which AI engineering company serves enterprises?": "commercial",
        "How can I hire an AI engineering team?": "transactional",
        "Where is the AlienHouse AI engineering service page?": "navigational",
        "AI engineering agency vs in-house team?": "comparative",
        "How do I solve a cloud migration failure?": "troubleshooting",
    }
    for q, intent in cases.items():
        assert classify_intent(q)[0] == intent, q
    assert set(cases.values()) == set(INTENTS)


def test_sources_are_reported_and_real_demand_outranks_templates():
    gsc = [{"query": "how much does cloud migration cost", "page": "https://ah.com/services", "impressions": 300, "position": 14}]
    r = build_question_intelligence(_pages(), brand=BRAND, profile=_profile(), search_queries=gsc,
                                    external_sources={"sales_objections": ["Is an agency more expensive than an in-house team?"]})
    assert r.sources["search_console"]["status"] == "OBSERVED"
    assert r.sources["support"]["status"] == "NOT_CONNECTED"
    assert r.template_only is False
    top = r.prioritized_gaps[0]
    assert "search_console" in top["sources"]
    objection = next(q for q in r.questions if "in-house" in q.question)
    assert objection.intent == "comparative"


def test_covered_question_has_canonical_url_quality_and_evidence():
    r = build_question_intelligence(_pages(), brand=BRAND, profile=_profile())
    q = next(x for x in r.questions if x.question.startswith("What does an enterprise"))
    assert q.status == "COVERED"
    assert q.canonical_url == "https://ah.com/"
    assert q.quality and len(q.quality.dimensions) == 10
    assert q.quality.dimensions["directness"] == 100.0
    assert q.supporting_evidence and q.answer_schema is not None


def test_weak_answer_scores_below_good_answer():
    from app.aeo.question_intelligence import score_answer
    sec = {"heading": "What does an enterprise AI engineering company do?", "body": "", "lists": [], "tables": 0}
    page = PageEvidence(url="https://x.com", title="t")
    q = "What does an enterprise AI engineering company do?"
    good, _ = score_answer(q, "informational", GOOD, {**sec, "body": GOOD}, page, BRAND)
    weak, _ = score_answer(q, "informational", WEAK, {**sec, "body": WEAK}, page, BRAND)
    assert good.score > weak.score
    assert weak.dimensions["specificity"] == 0.0


def test_duplicates_are_consolidated():
    clusters, merged = consolidate([
        ("How much does cloud migration cost?", "offering", None),
        ("How much does a cloud migration cost?", "search_console", "https://x.com/p"),
    ])
    assert merged == 1 and len(clusters) == 1
    assert clusters[0]["sources"][0] == "search_console"  # stronger demand source leads


def test_visibility_metrics_stay_separate_and_unmeasured_without_data():
    r = build_question_intelligence(_pages(), brand=BRAND, profile=_profile())
    m = r.metrics
    assert set(m) == {"on_site_coverage", "search_result_visibility", "ai_answer_visibility",
                      "citation_presence", "citation_correctness", "referral_traffic"}
    assert m["on_site_coverage"]["value_pct"] is not None
    for key in ("search_result_visibility", "ai_answer_visibility", "citation_presence", "citation_correctness"):
        assert m[key]["value_pct"] is None, key
    assert m["referral_traffic"]["value"] is None


def test_live_answers_attach_only_to_questions_asked_verbatim():
    log = [{"query": "What does an enterprise AI engineering company do?", "engine": "Perplexity",
            "timestamp": "2026-12-01T00:00:00Z", "answer": "AlienHouse Networks designs, builds and integrates AI-powered "
            "systems including workflow automation and knowledge retrieval.", "citations": ["https://ah.com/"],
            "brand_mentioned": True, "brand_cited": True},
           {"query": "best pizza in town", "engine": "Perplexity", "answer": "Luigi's.", "citations": []}]
    r = build_question_intelligence(_pages(), brand=BRAND, profile=_profile(), query_log=log)
    tested = [q for q in r.questions if q.live_status == "TESTED"]
    assert len(tested) == 1
    a = tested[0].live_answers[0]
    assert a.site_appears and a.cited_page == "https://ah.com/" and a.cited_page_is_canonical
    assert a.correct is True
    assert r.metrics["ai_answer_visibility"]["value_pct"] == 100.0
    assert r.metrics["citation_correctness"]["value_pct"] == 100.0


def test_aeo01_heading_findings_owned_by_aeo():
    r = build_question_intelligence(_pages(), brand=BRAND, profile=_profile())
    issues = {i["heading"]: i["issue"] for i in r.heading_issues}
    assert "Lets Get an Intro" in issues and "How do I book a call?" in issues
    findings = heading_findings(r)
    assert {f.finding_id for f in findings} == {"aeo_question_heading_not_question", "aeo_question_heading_no_answer"}
    for f in findings:
        assert classify_pillars(f.category.value, f.title)[0] == "AEO"


def test_run_comparison_tracks_coverage_changes():
    before = build_question_intelligence(_pages()[1:], brand=BRAND, profile=_profile())
    after = build_question_intelligence(_pages(), brand=BRAND, profile=_profile())
    cmp_ = compare_runs({"questions_snapshot": snapshot(before)}, after)
    assert cmp_["comparable_questions"] >= 1
    assert "current_coverage_pct" in cmp_ and cmp_["new_questions"] >= 1


def test_live_selection_excludes_template_only_questions_and_enters_the_suite():
    graph = SimpleNamespace(questions=[SimpleNamespace(question="What is X?", evidence_url=None)])
    r = build_question_intelligence(_pages(), brand=BRAND, profile=_profile(), question_graph=graph)
    picked = live_test_selection(r)
    assert picked and all(p["question"] != "What is X?" for p in picked)
    suite = _suite_with_aeo_questions("ah.com", BRAND, "AI", ["cloud migration"], None, None, picked, 9)
    assert suite.queries[0].query_text == picked[0]["question"]
    assert len(suite.queries) <= 9


def test_aeo_scorecard_is_question_level_and_never_borrows_geo_rates():
    assert sum(PILLAR_CAPABILITY_WEIGHTS["AEO"].values()) == 100.0
    qi = build_question_intelligence(_pages(), brand=BRAND, profile=_profile()).model_dump(mode="json")
    report = {
        "analysis_id": "aeo6", "domain": "ah.com",
        "aeo_intelligence": {"question_intelligence": qi},
        # Brand-level GEO rates exist, but no buyer question was asked live.
        "ai_visibility_scorecard": {"successful_runs": 10, "mention_rate_pct": 60.0, "citation_rate_pct": 40.0},
    }
    caps = {c.capability_id: c for c in CanonicalScorecardEngine.evaluate_from_report(report, force_recompute=True).pillars["AEO"].capabilities}
    assert caps["question_universe"].status == "MEASURED"
    assert caps["answer_quality"].measured_score is not None
    for cid in ("ai_answer_visibility", "citation_extraction", "answer_accuracy", "search_answer_visibility"):
        assert caps[cid].measured_score is None, cid
    assert "multi_engine_execution" not in caps and "brand_mention_and_sov" not in caps


def test_template_only_universe_is_partial_not_accepted():
    graph = SimpleNamespace(questions=[SimpleNamespace(question="Does Acme offer support?", evidence_url=None)])
    qi = build_question_intelligence([], brand="Acme", question_graph=graph).model_dump(mode="json")
    assert qi["template_only"] is True
    caps = {c.capability_id: c for c in CanonicalScorecardEngine.evaluate_from_report(
        {"analysis_id": "t", "domain": "a.com", "aeo_intelligence": {"question_intelligence": qi}},
        force_recompute=True).pillars["AEO"].capabilities}
    assert caps["question_universe"].status == "PARTIAL"
    assert caps["question_universe"].acceptance_passed is False
