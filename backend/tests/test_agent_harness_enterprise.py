"""Enterprise Agent Harness Evaluation Suite.
Validates all registered specialists, DAG integrity, circuit breakers,
correlation ID propagation, and end-to-end claim lifecycle enforcement.
"""
import pytest

from app.core.inference.llm_client import (
    CircuitBreakerOpenError,
    ProviderCircuitBreaker,
    get_correlation_id,
    use_correlation_id,
)
from app.orchestration.agent_pool import topological_waves
from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3
from app.verification.claim_lifecycle_guard import (
    assert_no_blocked_claims_in_report,
    partition_claims_for_report,
)


def test_all_registered_specialists_meet_enterprise_contract():
    assert len(SPECIALIST_AGENTS_V3) >= 100
    waves = topological_waves(SPECIALIST_AGENTS_V3)
    flattened = [aid for wave in waves for aid in wave]
    assert set(flattened) == set(SPECIALIST_AGENTS_V3.keys()), "All specialists must be scheduled in DAG waves"

    for agent_id, defn in SPECIALIST_AGENTS_V3.items():
        assert defn.agent_name, f"{agent_id} missing agent_name"
        assert defn.domain, f"{agent_id} missing domain"
        assert defn.allowed_models, f"{agent_id} missing allowed_models"
        for dep in defn.dependencies or ():
            assert dep in SPECIALIST_AGENTS_V3, f"{agent_id} depends on unknown specialist {dep}"


def test_provider_circuit_breaker_trips_and_recovers():
    cb = ProviderCircuitBreaker(failure_threshold=3, recovery_seconds=60.0)
    cb.check("openrouter")
    cb.record_failure("openrouter")
    cb.record_failure("openrouter")
    cb.check("openrouter")  # still closed at 2 failures
    cb.record_failure("openrouter")  # 3rd failure opens breaker
    with pytest.raises(CircuitBreakerOpenError):
        cb.check("openrouter")
    # Other providers remain unaffected
    cb.check("anthropic")
    # Reset / success closes breaker
    cb.record_success("openrouter")
    cb.check("openrouter")


def test_correlation_id_propagates_and_resets():
    assert get_correlation_id() is None
    with use_correlation_id("run_trace_123") as cid:
        assert cid == "run_trace_123"
        assert get_correlation_id() == "run_trace_123"
    assert get_correlation_id() is None


def test_claim_lifecycle_blocks_rejected_and_contested_claims():
    claims = [
        {"id": "c1", "verification_status": "VERIFIED", "statement": "H1 present"},
        {"id": "c2", "verification_status": "REJECTED", "statement": "Fabricated traffic"},
        {"id": "c3", "verification_status": "CONTESTED", "statement": "Conflicting schema"},
        {"id": "c4", "verification_status": "INSUFFICIENT_EVIDENCE", "statement": "No proof"},
        {"id": "c5", "verification_status": "PARTIALLY_VERIFIED", "statement": "Partial CWV"},
    ]
    verified, quarantined = partition_claims_for_report(claims)
    assert [c["id"] for c in verified] == ["c1", "c5"]
    assert [c["id"] for c in quarantined] == ["c2", "c3", "c4"]

    assert_no_blocked_claims_in_report(verified)
    with pytest.raises(ValueError, match="Claim lifecycle violation"):
        assert_no_blocked_claims_in_report(claims)
