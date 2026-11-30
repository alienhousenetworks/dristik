"""Tests for Ongoing phase: stage cost ledger export/alerting and 6-metric quality gates."""
from app.core.inference.quality_gates import AuditQualityMetrics, evaluate_quality_gates
from app.core.inference.telemetry import TelemetryTracker


def test_stage_ledger_export_computes_cache_share_and_target_alert():
    tracker = TelemetryTracker()
    tracker.set_active_stage("specialist_analysis", "Specialist Analysis")
    tracker.record_call(
        input_tokens=10000,
        output_tokens=1000,
        cache_read_tokens=5000,
        latency_ms=120.0,
        capability="finding_analysis",
        model="claude-sonnet-4-6",
        provider="anthropic",
        provider_cost_usd=25.0,
    )
    ledger = tracker.export_stage_ledger(target_cost_usd=22.50)
    assert ledger["above_target"] is True
    assert ledger["overall_cache_read_share_pct"] == 50.0
    assert ledger["stages"][0]["cache_read_share_pct"] == 50.0


def test_quality_gates_pass_and_fail_conditions():
    baseline = AuditQualityMetrics(
        finding_correctness_pct=92.0,
        issue_coverage_pct=88.0,
        critic_rejection_rate_pct=14.0,
        copy_tie_or_win_pct=100.0,
        copy_factual_errors=0,
        citation_grounded_pct=100.0,
        first_try_parse_pct=99.2,
    )
    good = AuditQualityMetrics(
        finding_correctness_pct=90.5,
        issue_coverage_pct=86.0,
        critic_rejection_rate_pct=16.5,
        copy_tie_or_win_pct=85.0,
        copy_factual_errors=0,
        citation_grounded_pct=100.0,
        first_try_parse_pct=99.6,
    )
    res_ok = evaluate_quality_gates(baseline, good)
    assert res_ok["passed"] is True
    assert res_ok["failed_gates"] == []

    bad = AuditQualityMetrics(
        finding_correctness_pct=89.0,  # >2 pts below baseline
        issue_coverage_pct=88.0,
        critic_rejection_rate_pct=14.0,
        copy_tie_or_win_pct=85.0,
        copy_factual_errors=1,         # factual error
        citation_grounded_pct=98.0,    # <100%
        first_try_parse_pct=99.5,
    )
    res_bad = evaluate_quality_gates(baseline, bad)
    assert res_bad["passed"] is False
    assert set(res_bad["failed_gates"]) == {"finding_correctness", "copy_quality", "citation_integrity"}
