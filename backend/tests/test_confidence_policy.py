"""Confidence is derived from evidence; a typed-in value can only lower it."""
from __future__ import annotations

from app.domain.enums import Category, EvidenceConfidence, Severity, VerificationStatus
from app.domain.evidence.confidence_policy import apply_finding_confidence, diagnostic_confidence, patch_confidence
from app.domain.models import DiagnosticRecord, Finding, RemediationPatch


def _diag(status, **kw):
    return DiagnosticRecord(diagnostic_id="D", chapter_num="01", chapter_title="t", subchapter="s",
                            test_performed="x", status=status, confidence=0.95, **kw)


def test_untested_and_unavailable_checks_carry_no_confidence():
    assert _diag("NOT_TESTED").confidence == 0.0
    assert _diag("UNAVAILABLE").confidence == 0.0


def test_inferred_and_sampled_checks_are_capped():
    assert _diag("INFERRED", evidence_references=["ev_1"], observed_value=3).confidence == 0.5
    assert _diag("SAMPLED", evidence_references=["ev_1"]).confidence == 0.75


def test_passed_check_confidence_grows_with_evidence():
    bare = _diag("PASSED").confidence
    linked = _diag("PASSED", evidence_references=["ev_1"], observed_value=200, affected_count=2).confidence
    assert bare == 0.6 and linked == 0.95


def test_requested_value_is_only_an_upper_bound():
    assert diagnostic_confidence("PASSED", requested=0.4, evidence_references=["ev"]) == 0.4


def test_blocked_patch_has_zero_confidence():
    p = RemediationPatch(patch_id="P1", finding_id="F", title="t", category=Category.SCHEMA,
                         after_snippet="", explanation="e", confidence=0.98, is_blocked=True)
    assert p.confidence == 0.0


def test_patch_against_placeholder_is_capped_below_live_markup():
    assert patch_confidence(requested=0.99, after_snippet="<x/>", before_snippet="<!-- missing -->") == 0.8
    assert patch_confidence(requested=0.99, after_snippet="<x/>", before_snippet="<title>Old</title>") == 0.9


def test_finding_without_linked_evidence_is_capped_and_relabelled():
    f = Finding(finding_id="f1", title="t", category=Category.TECHNICAL_SEO, severity=Severity.HIGH, finding="x", confidence=0.95)
    g = Finding(finding_id="f2", title="t", category=Category.TECHNICAL_SEO, severity=Severity.HIGH, finding="x",
                confidence=0.95, evidence_refs=["ev_1"], verification_status=VerificationStatus.VERIFIED)
    apply_finding_confidence([f, g])
    assert f.confidence == 0.6 and f.confidence_label == EvidenceConfidence.POTENTIAL
    assert g.confidence == 0.95 and g.confidence_label == EvidenceConfidence.CONFIRMED


def test_cro_and_geo_findings_without_evidence_are_capped():
    from app.cro.models import CROFinding
    from app.geo.models import GEOFinding
    import inspect
    geo = GEOFinding(category="content_quality", title="t", description="d", confidence=0.95)
    assert geo.confidence == 0.6
    geo2 = GEOFinding(category="content_quality", title="t", description="d", confidence=0.95, evidence_ids=["ev"])
    assert geo2.confidence == 0.95
    assert "_evidence_derived_confidence" in dict(inspect.getmembers(CROFinding))
