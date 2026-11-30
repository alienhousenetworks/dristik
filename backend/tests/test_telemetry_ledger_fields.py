"""Tests for Week 1 cost ledger instrumentation (thinking, cache, JSON re-asks)."""
from app.core.inference.telemetry import TelemetryTracker


def test_telemetry_tracks_thinking_cache_and_reasks():
    tracker = TelemetryTracker()
    tracker.set_active_stage("specialist_analysis", "Specialist Analysis")
    tracker.set_active_sub_stage("seo_tech", "Technical SEO")

    tracker.record_call(
        input_tokens=10000,
        output_tokens=1500,
        thinking_tokens=600,
        cache_read_tokens=4500,
        cache_write_tokens=2000,
        latency_ms=420.5,
        capability="finding_analysis",
        model="claude-sonnet-4-6",
        provider="anthropic",
    )
    tracker.record_json_reask(capability="finding_analysis")

    summary = tracker.get_live_summary()
    assert summary["thinking_tokens"] == 600
    assert summary["cache_read_tokens"] == 4500
    assert summary["cache_write_tokens"] == 2000
    assert summary["json_reask_count"] == 1

    stage = tracker.telemetry.stage_costs["specialist_analysis"]
    assert stage.thinking_tokens == 600
    assert stage.cache_read_tokens == 4500
    assert stage.cache_write_tokens == 2000
    assert stage.json_reask_count == 1

    sub = stage.sub_steps["seo_tech"]
    assert sub.thinking_tokens == 600
    assert sub.cache_read_tokens == 4500
    assert sub.cache_write_tokens == 2000
    assert sub.json_reask_count == 1

    call = tracker.telemetry.agent_calls[0]
    assert call.thinking_tokens == 600
    assert call.cache_read_tokens == 4500
    assert call.cache_write_tokens == 2000
