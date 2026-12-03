"""Phase 2: own-measurement scoring, published denominators/confidence, score diffs, publication gate."""
from datetime import datetime, timezone
from types import SimpleNamespace as N

from app.domain.scoring.canonical_scorecard import (
    CanonicalScorecardEngine,
    measure_forms,
    measure_indexation,
    measure_internal_linking,
    measure_mobile,
    score_confidence,
)
from app.domain.scoring.score_diff import diff_scorecards
from app.reports.books.data import build_book_data
from app.reports.books.publication_gate import evaluate_book, override_for, record_override
from app.reports.books.render import build_html


def _caps(card, pillar):
    return {c.capability_id: c for c in card.pillars[pillar].capabilities}


def _base(**kw):
    r = dict(
        analysis_id="run_a", domain="x.com",
        crawl_manifest=N(pages=[N(url="https://x.com/", viewport="width=device-width"),
                                N(url="https://x.com/a", viewport=None),
                                N(url="https://x.com/b", viewport="width=1024")],
                         total_pages_discovered=3),
    )
    r.update(kw)
    return N(**r)


# --- own measurements (no proxies) ------------------------------------------

def test_seo_capabilities_no_longer_share_one_number():
    rep = _base(
        scores=N(category_scores={"TECHNICAL_SEO": {"score": 80.0}}),
        indexation_intelligence=N(total_pages_evaluated=4, indexable_count=3),
        click_depth=N(total_pages_analyzed=4, depth_4_plus_count=1),
        orphan_pages=N(orphan_percentage=0.0),
    )
    caps = _caps(CanonicalScorecardEngine.evaluate_from_report(rep, force_recompute=True), "SEO")
    assert caps["technical_seo"].measured_score == 80.0
    assert caps["crawling_and_indexation"].measured_score == 75.0
    assert caps["internal_linking"].measured_score == 75.0
    assert "indexable" in caps["crawling_and_indexation"].note


def test_seo_capabilities_unmeasured_without_their_own_data():
    rep = _base(scores=N(category_scores={"TECHNICAL_SEO": {"score": 80.0}}))
    caps = _caps(CanonicalScorecardEngine.evaluate_from_report(rep, force_recompute=True), "SEO")
    assert caps["crawling_and_indexation"].status == "UNMEASURED"
    assert caps["internal_linking"].status == "UNMEASURED"


def test_cro_capabilities_no_longer_share_one_number():
    rep = _base(
        scores=N(category_scores={"UX_CONVERSION": {"score": 70.0}}),
        wcag_audit=N(total_checks_performed=50, compliance_score=60.0),
        form_audit=N(total_forms_detected=2, friction_score=30.0, forms_with_mobile_keyboards=1),
    )
    caps = _caps(CanonicalScorecardEngine.evaluate_from_report(rep, force_recompute=True), "CRO")
    # UX and accessibility are separate measurements now (plan §6.4): neither is averaged into the other.
    assert caps["ux_intelligence"].measured_score == 70.0
    assert caps["accessibility_automated"].measured_score == 60.0   # static WCAG checks only
    assert caps["accessibility_automated"].status == "PARTIAL"     # no browser accessibility engine ran
    assert caps["form_intelligence"].measured_score == 70.0         # 100 - friction 30
    # viewport: 1/2 observed pages device-width (50%); mobile keyboards 1/2 forms (50%)
    assert caps["mobile_intelligence"].measured_score == 50.0
    assert caps["form_intelligence"].formula


def test_measurement_functions_report_absence_honestly():
    assert measure_indexation(N())[0] is None
    assert measure_internal_linking(N(click_depth=N(total_pages_analyzed=1)))[0] is None
    assert measure_forms(N(form_audit=N(total_forms_detected=0)))[0] is None
    assert measure_mobile(N())[0] is None


# --- denominator, confidence, basis -----------------------------------------

def test_pillar_publishes_denominator_and_unmeasured_list():
    rep = _base(scores=N(category_scores={"TECHNICAL_SEO": {"score": 80.0}}))
    card = CanonicalScorecardEngine.evaluate_from_report(rep, force_recompute=True)
    seo = card.pillars["SEO"]
    assert seo.total_weight == 100.0
    assert seo.measured_weight == 15.0
    assert "backlink_intelligence" in seo.unmeasured_capabilities
    assert seo.confidence == "LOW"
    assert card.score_basis == "FULL_SITE"  # 3 of 3 discovered URLs inspected


def test_confidence_bands():
    assert score_confidence(80, 95) == "HIGH"
    assert score_confidence(50, 30) == "MEDIUM"
    assert score_confidence(80, 10) == "LOW"


def test_scorecard_is_reproducible():
    rep = _base(scores=N(category_scores={"TECHNICAL_SEO": {"score": 80.0}}),
                indexation_intelligence=N(total_pages_evaluated=4, indexable_count=3))
    a = CanonicalScorecardEngine.evaluate_from_report(rep, force_recompute=True)
    b = CanonicalScorecardEngine.evaluate_from_report(rep, force_recompute=True)
    assert a.scorecard_sha256 == b.scorecard_sha256 != ""


# --- score diff -------------------------------------------------------------

def test_diff_separates_measurement_changes_from_real_movement():
    prev = CanonicalScorecardEngine.evaluate_from_report(
        _base(analysis_id="r1", scores=N(category_scores={"TECHNICAL_SEO": {"score": 70.0}})), force_recompute=True)
    cur = CanonicalScorecardEngine.evaluate_from_report(
        _base(analysis_id="r2", scores=N(category_scores={"TECHNICAL_SEO": {"score": 80.0}}),
              indexation_intelligence=N(total_pages_evaluated=4, indexable_count=2)), force_recompute=True)
    d = diff_scorecards(prev.model_dump(), cur.model_dump())
    kinds = {(c.kind, c.scope) for c in d.changes}
    assert ("SCORE_CHANGED", "SEO.technical_seo") in kinds
    assert ("NEWLY_MEASURED", "SEO.crawling_and_indexation") in kinds
    seo = next(c for c in d.changes if c.scope == "SEO")
    assert "technical_seo" in seo.explanation and "crawling_and_indexation" in seo.explanation


def test_diff_flags_methodology_change():
    a = {"methodology_version": "v1", "audit_run_id": "a", "pillars": {}}
    b = {"methodology_version": "v2", "audit_run_id": "b", "pillars": {}}
    d = diff_scorecards(a, b)
    assert not d.comparable and d.changes[0].kind == "METHODOLOGY_CHANGED"


# --- publication gate --------------------------------------------------------

def _book_report(**extra):
    r = {
        "analysis_id": "run_gate", "domain": "x.com", "website_url": "https://x.com",
        "generated_at": "2026-11-30T10:00:00+00:00",
        "crawl_manifest": {"pages": [{"url": "https://x.com/"}]},
        "evidence_ledger": {"ev1": {"url": "https://x.com/", "text": "H1 BEYOND IMAGINATION"}},
        "findings": [
            {"finding_id": "f1", "title": "Homepage H1 'BEYOND IMAGINATION' is abstract", "severity": "HIGH",
             "category": "ON_PAGE_SEO", "evidence_refs": ["ev1"], "affected_urls": ["https://x.com/"]},
        ],
    }
    r.update(extra)
    return r


NOW = datetime(2026, 12, 2, tzinfo=timezone.utc)


def test_clean_book_passes_gate():
    d = build_book_data(_book_report(), embed_screens=False)
    res = evaluate_book(d, "SEO", build_html(d, "SEO", for_pdf=True), now=NOW)
    assert res.blockers == []


def test_leaked_pipeline_wording_blocks_but_code_blocks_do_not():
    d = build_book_data(_book_report(), embed_screens=False)
    html = build_html(d, "SEO", for_pdf=True)
    assert evaluate_book(d, "SEO", html + "<p>cited_finding_ids remains empty</p>", now=NOW).blocked
    assert not evaluate_book(d, "SEO", html + "<pre>{{ product.title }}</pre>", now=NOW).blocked


def test_future_or_missing_date_blocks():
    d = build_book_data(_book_report(generated_at="2027-06-01T00:00:00+00:00"), embed_screens=False)
    assert any("future" in b for b in evaluate_book(d, "SEO", "", now=NOW).blockers)
    d2 = build_book_data(_book_report(generated_at=None), embed_screens=False)
    assert any("missing" in b for b in evaluate_book(d2, "SEO", "", now=NOW).blockers)


def test_broken_invariant_blocks():
    d = build_book_data(_book_report(), embed_screens=False)
    d.findings[0].pillar = "NOPE"
    assert any("ownership" in b for b in evaluate_book(d, "SEO", "", now=NOW).blockers)


def test_override_is_bound_to_reviewed_blockers():
    rep = N(quality_gate_results=None)
    d = build_book_data(_book_report(generated_at=None), embed_screens=False)
    res = evaluate_book(d, "SEO", "", now=NOW)
    record_override(rep, res, user_id="usr_1", reason="Reviewed manually; date confirmed with client.")
    assert override_for(rep, res) is not None
    res2 = evaluate_book(d, "SEO", "<p>post-critic</p>", now=NOW)  # a new blocker appears
    assert override_for(rep, res2) is None


def test_unconfirmed_high_finding_is_not_shown_as_broken():
    r = _book_report()
    r["findings"][0]["evidence_refs"] = ["ev_missing"]
    d = build_book_data(r, embed_screens=False)
    assert d.findings[0].triage == "risk"
    assert any("does not resolve" in n for n in d.reconciliation_notes)
