"""Tests for Tier 1 Changes 3 & 6: Critic code-check bypass and shared unbranded discovery cache."""
import asyncio
from types import SimpleNamespace

from app.core.config import settings
from app.domain.enums import Severity, VerificationStatus
from app.domain.models import Claim
from app.geo.citations.live import (
    clear_live_citation_cache,
    get_shared_discovery_cache,
    is_unbranded_discovery_query,
    put_shared_discovery_cache,
    shared_discovery_cache_key,
)
from app.workers.critic_worker import CognitiveCriticWorker


class _StubModelRouter:
    def __init__(self):
        self.calls = 0

    async def generate_structured(self, **kwargs):
        self.calls += 1
        return {
            "results": [
                {"claim_id": "c_judge", "decision": "supported", "rationale": "Backed by ev_1"}
            ]
        }


def test_critic_skips_code_measured_claims_when_flag_enabled(monkeypatch):
    monkeypatch.setattr(settings, "CRITIC_SKIP_MEASURED", True)
    router = _StubModelRouter()
    worker = CognitiveCriticWorker("critic_1", router)

    c_good = Claim(
        id="c_meas_ok",
        statement="14 images have no alt text",
        severity=Severity.MEDIUM,
        evidence_refs=["ev_1"],
        production_mode="code_measured",
    )
    c_bad = Claim(
        id="c_meas_missing",
        statement="9 broken links",
        severity=Severity.HIGH,
        evidence_refs=["ev_nonexistent"],
        production_mode="code_measured",
    )
    c_judge = Claim(
        id="c_judge",
        statement="Value proposition lacks enterprise proof",
        severity=Severity.HIGH,
        evidence_refs=["ev_1"],
        production_mode="model_judgment",
    )

    ev_1 = SimpleNamespace(id="ev_1", url="https://example.com", text="14 images missing alt", value=14)
    blackboard = SimpleNamespace(
        claim_registry=SimpleNamespace(get_all=lambda: [c_good, c_bad, c_judge]),
        evidence_store=SimpleNamespace(get_all=lambda: [ev_1]),
        site_facts={"domain": "example.com"},
        log_step=lambda *a, **k: None,
    )

    result = asyncio.run(worker.execute_task("critic", blackboard))
    assert router.calls == 1  # Only c_judge went to AI critic
    assert c_good.verification_status == VerificationStatus.VERIFIED
    assert c_good.verified_by == "code_check"
    assert c_bad.verification_status == VerificationStatus.REJECTED
    assert c_bad.verified_by == "code_check"
    assert c_judge.verification_status == VerificationStatus.VERIFIED
    assert c_judge.verified_by == "ai_critic"
    assert "c_meas_ok" in result["verified_claims"]
    assert "c_judge" in result["verified_claims"]


def test_shared_discovery_cache_excludes_branded_queries_and_stamps_timestamp(monkeypatch):
    clear_live_citation_cache()
    monkeypatch.setattr(settings, "REDIS_URL", None, raising=False)
    monkeypatch.setattr(settings, "GEO_CITATION_CACHE_TTL_HOURS", 24)

    assert is_unbranded_discovery_query("best billing platforms for SaaS", "acme.io", ["Acme"]) is True
    assert is_unbranded_discovery_query("is acme.io good for billing", "acme.io", ["Acme"]) is False
    assert is_unbranded_discovery_query("Acme pricing review", "acme.io", ["Acme"]) is False

    key = shared_discovery_cache_key("claude", "anthropic/claude-haiku-4.5", True, "en", "  Best Billing Platforms ")
    key2 = shared_discovery_cache_key("claude", "anthropic/claude-haiku-4.5", True, "en", "best billing platforms")
    assert key == key2

    put_shared_discovery_cache(key, {"repeats": [{"cited": True}, {"cited": False}, {"cited": True}]})
    hit = get_shared_discovery_cache(key)
    assert hit is not None
    assert len(hit["repeats"]) == 3
    assert "cached_at" in hit

    monkeypatch.setattr(settings, "GEO_CITATION_CACHE_TTL_HOURS", 0)
    assert get_shared_discovery_cache(key) is None
