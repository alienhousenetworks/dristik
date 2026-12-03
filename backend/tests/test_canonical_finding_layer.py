"""Phase 1 canonical finding layer: one evidence vocabulary, one publishable set, one set of counters."""
from types import SimpleNamespace as N

from app.domain.canonical import (
    EvidenceState,
    LifecycleState,
    canonical_counts,
    finding_scope,
    publishable_findings,
    resolve_evidence_state,
    resolve_lifecycle_state,
)
from app.reports.books.data import BookFinding, _merge_duplicates, defect_signature


def _f(fid, title, sev="HIGH", cat="ON_PAGE_SEO", **kw):
    base = {"finding_id": fid, "title": title, "severity": sev, "category": cat,
            "evidence_refs": ["ev1"], "affected_urls": ["https://x.com/"]}
    base.update(kw)
    return base


# --- evidence state ---------------------------------------------------------

def test_default_finding_is_observed_not_verified():
    # Model defaults: classification=VERIFIED_DEFECT, verified_state=UNVERIFIED. Neither is corroboration.
    f = _f("f1", "Bad H1", classification="VERIFIED_DEFECT", verified_state="UNVERIFIED")
    assert resolve_evidence_state(f, {"ev1"}) == EvidenceState.OBSERVED


def test_ai_critic_agreement_is_not_verification():
    f = _f("f1", "Bad H1", verification_status="verified", verified_by="ai_critic")
    assert resolve_evidence_state(f, {"ev1"}) == EvidenceState.OBSERVED


def test_deterministic_corroboration_is_verified():
    f = _f("f1", "Bad H1", verification_status="verified", verified_by="code_check")
    assert resolve_evidence_state(f, {"ev1"}) == EvidenceState.VERIFIED


def test_dangling_evidence_is_inconclusive():
    assert resolve_evidence_state(_f("f1", "Bad H1"), {"other"}) == EvidenceState.INCONCLUSIVE


def test_rejected_finding_is_contradicted():
    f = _f("f1", "Bad H1", verification_status="rejected")
    assert resolve_evidence_state(f, {"ev1"}) == EvidenceState.CONTRADICTED


def test_developer_fixed_does_not_close_finding():
    assert resolve_lifecycle_state({"status": "FIXED"}) == LifecycleState.FIXED
    assert resolve_lifecycle_state({"status": "VERIFIED"}) == LifecycleState.VERIFIED_FIXED


# --- scope (G-10) -----------------------------------------------------------

def test_site_scope_checks():
    assert finding_scope({"title": "robots.txt is missing"}) == "site"
    assert finding_scope({"title": "HTTP Security Header Hardening (HSTS & CSP)"}) == "site"
    assert finding_scope({"title": "Homepage H1 is vague"}) == "url"


# --- publishable set & counters --------------------------------------------

def _report():
    return N(
        analysis_id="run1",
        findings=[
            _f("a", "robots.txt is missing", "HIGH", "TECHNICAL_SEO"),
            _f("b", "Homepage H1 is vague", "MEDIUM"),
            _f("c", "Critic rejected this", "HIGH", verification_status="rejected"),
            _f("d", "Other audit", "LOW", audit_id="run2"),
            _f("e", "Positioning note", "INFO"),
            _f("f", "No contact form", "HIGH", "UX_CONVERSION"),
        ],
        evidence_ledger={"ev1": {}},
        crawl_manifest=N(pages=[1, 2, 3, 4, 5], total_pages_discovered=19),
    )


def test_publishable_set_excludes_and_explains():
    items, excluded = publishable_findings(_report(), with_exclusions=True)
    assert [p.finding_id for p in items] == ["a", "f", "b"]  # severity order
    reasons = {x.finding_id: x.reason for x in excluded}
    assert "CONTRADICTED" in reasons["c"]
    assert "different audit" in reasons["d"]
    assert {p.finding_id: p.owner for p in items} == {"a": "SEO", "f": "CRO", "b": "SEO"}


def test_counts_have_single_meanings():
    c = canonical_counts(_report())
    assert c.findings == 3
    assert c.verified_findings == 0 and c.observed_findings == 3
    assert c.by_severity["HIGH"] == 2 and c.by_severity["MEDIUM"] == 1
    assert c.by_owner == {"SEO": 2, "GEO": 0, "AEO": 0, "CRO": 1}
    assert c.site_scope == 1
    assert c.pages_inspected == 5 and c.urls_discovered == 19
    assert c.excluded == 2


def test_scorecard_placeholders_use_canonical_counts():
    from app.reports.narrative_validator import build_scorecard_vars

    v = build_scorecard_vars(_report())
    # Before Phase 1 this was "0": the gated set was always empty in production (G-03).
    assert v["count.total_findings"] == "3"
    assert v["count.verified_findings"] == "0"
    assert v["count.high"] == "2"
    assert v["count.cro_findings"] == "1"
    assert v["count.pages_crawled"] == "5"


def test_narrator_document_filter_uses_canonical_ownership():
    from app.reports.ai_report_narrator import _filter_findings_for_doc

    items = publishable_findings(_report())
    assert [p.finding_id for p in _filter_findings_for_doc("cro", items)] == ["f"]
    assert {p.finding_id for p in _filter_findings_for_doc("seo", items)} == {"a", "b"}


# --- defect-signature merge (G-08) -----------------------------------------

def _bf(fid, title, sev, paths=("/",), pillar="SEO"):
    bf = BookFinding(source_id=fid, pillar=pillar, pillars=(), title=title, severity=sev)
    bf.triage = "broken" if sev in ("CRITICAL", "HIGH") else "risk"
    bf.affected_paths = list(paths)
    return bf


def test_same_h1_defect_reported_twice_is_merged_at_higher_severity():
    a = _bf("s1", "Homepage H1 'BEYOND IMAGINATION' is abstract and does not state what it sells", "HIGH")
    b = _bf("s11", "Homepage H1 is 'BEYOND IMAGINATION', a slogan with no service or buyer", "MEDIUM")
    assert defect_signature(a) == defect_signature(b) != ""
    out = _merge_duplicates([(b, ""), (a, "")])
    assert len(out) == 1 and out[0].severity == "HIGH" and out[0].merged_ids


def test_duplicate_meta_description_variants_merge():
    titles = [
        "Duplicate Meta Descriptions Across Audited URLs",
        "Meta description is identical across homepage and service pages",
        "Service pages repeat the same generic meta description as the homepage",
    ]
    out = _merge_duplicates([(_bf(f"m{i}", t, "MEDIUM", ("/", f"/s{i}")), "") for i, t in enumerate(titles)])
    assert len(out) == 1
    assert set(out[0].affected_paths) == {"/", "/s0", "/s1", "/s2"}


def test_different_pages_and_pillars_are_not_merged():
    a = _bf("x", "H1 'AI Engineering' lacks buyer", "MEDIUM", ("/services/ai",))
    b = _bf("y", "H1 'Digital Marketing' lacks buyer", "MEDIUM", ("/services/dm",))
    c = _bf("z", "Homepage H1 'BEYOND IMAGINATION' has no question form", "MEDIUM", pillar="GEO")
    d = _bf("w", "Homepage H1 'BEYOND IMAGINATION' is abstract", "HIGH")
    assert len(_merge_duplicates([(a, ""), (b, ""), (c, ""), (d, "")])) == 4
