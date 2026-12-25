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


