"""
Phase 15.4–15.5 Automated Precision, Classification Accuracy & Integrity Release Gate.
Evaluates deterministic detectors against a labelled ground-truth corpus and enforces release thresholds:
- Classification Accuracy >= 95%
- Precision >= 95%
- URL-Count Integrity == 100%
"""
from app.domain.enums import Category, Severity
from app.domain.models import Finding, OverallScoreResult
from app.remediation.deduplicator import FindingDeduplicator
from app.seo.intelligence.on_page import OnPageSeoEngine


LABELED_META_CORPUS = [
    ('<html><head><meta name="description" content="Shop clinically tested daily oral care essentials with transparent ingredients and gentle enamel protection for every family member."></head><body><h1>Home</h1></body></html>', "optimal"),
    ('<html><head><meta content="Shop clinically tested daily oral care essentials with transparent ingredients and gentle enamel protection for every family member." name="description"></head><body><h1>Home</h1></body></html>', "optimal"),
    ("<html><head><title>No Meta</title></head><body><h1>Home</h1></body></html>", "missing"),
    ('<html><head><meta name="description" content="   "></head><body><h1>Home</h1></body></html>', "empty"),
    ('<html><head><meta name="description" content="active from 4th april 2026 for crm"></head><body><h1>Home</h1></body></html>', "internal_crm_leak"),
    ('<html><head><meta name="description" content="TODO: replace before launch"></head><body><h1>Home</h1></body></html>', "internal_crm_leak"),
    (f'<html><head><meta name="description" content="{"Detailed copy " * 20}"></head><body><h1>Home</h1></body></html>', "truncated"),
    ('<html><head><meta name="description" content="Short copy."></head><body><h1>Home</h1></body></html>', "too_short"),
]


def test_release_gate_classification_accuracy_and_precision():
    correct = 0
    tp = 0
    fp = 0
    for idx, (html, expected) in enumerate(LABELED_META_CORPUS):
        rep = OnPageSeoEngine.evaluate_page(f"https://bench.test/p{idx}", html)
        vec = next(v for v in rep.diagnostics if v.vector_name == "Meta Description")
        actual = vec.observed_value["classification"]
        if actual == expected:
            correct += 1
        predicted_defect = actual != "optimal"
        actual_defect = expected != "optimal"
        if predicted_defect and actual_defect:
            tp += 1
        elif predicted_defect and not actual_defect:
            fp += 1

    accuracy = correct / len(LABELED_META_CORPUS)
    precision = tp / (tp + fp) if (tp + fp) else 1.0
    assert accuracy >= 0.95, f"Classification accuracy {accuracy:.2%} < 95%"
    assert precision >= 0.95, f"Precision {precision:.2%} < 95%"


def test_release_gate_url_count_integrity_100_pct():
    tested = [f"https://bench.test/p{i}" for i in range(5)]
    findings = [
        Finding(
            finding_id=f"F{i}",
            category=Category.TECHNICAL_SEO,
            severity=Severity.HIGH,
            title="Slow TTFB and server response latency",
            description="High latency",
            recommendation="Cache",
            affected_urls=[f"https://bench.test/p{i}/", f"https://BENCH.TEST/p{i}#top", "https://bench.test/untested"],
        )
        for i in range(5)
    ]
    out = FindingDeduplicator.deduplicate(findings, tested_urls=tested)
    for f in out:
        assert len(f.affected_urls) <= len(tested)
        assert f.affected_url_count == len(f.affected_urls)


def test_release_gate_maturity_score_dimension_supported():
    score = OverallScoreResult(
        overall_score=78.5,
        overall_confidence=0.91,
        evidence_coverage=0.85,
        maturity_score=72.0,
        maturity_level="Defined",
    )
    assert score.maturity_score == 72.0
    assert score.maturity_level == "Defined"
