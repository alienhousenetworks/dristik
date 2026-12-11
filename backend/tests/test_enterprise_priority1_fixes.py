"""Unit tests for Priority 1 enterprise backend & agent execution fixes."""
import pytest

from app.core.inference.prompt_compiler import load_prompt
from app.domain.commercial.tiers import STARTER_SPECIALIST_IDS, specialist_allowed_for_tier
from app.orchestration.agent_execution_ledger import load_agent_executions, persist_agent_execution


def test_load_prompt_fails_closed_when_missing():
    with pytest.raises(FileNotFoundError, match="Mandatory prompt file missing"):
        load_prompt("nonexistent_prompt_xyz_999")
    assert load_prompt("nonexistent_prompt_xyz_999", required=False) == ""


def test_tier_selection_is_deterministic_not_index_based():
    # An unknown/unlisted agent at index 0 must NOT be allowed in Starter tier
    assert specialist_allowed_for_tier("starter", "unlisted.agent.v3", index_in_pool=0) is False
    # A canonical starter agent IS allowed even at index 99, with or without .v3 suffix
    sample = STARTER_SPECIALIST_IDS[0]
    assert specialist_allowed_for_tier("starter", sample, index_in_pool=99) is True
    assert specialist_allowed_for_tier("starter", f"{sample}.v3", index_in_pool=99) is True


def test_durable_agent_execution_ledger_roundtrip():
    aid = "test_ledger_audit_001"
    record = {
        "agent_id": "seo.crawl.v3",
        "status": "completed",
        "mode": "HYBRID",
        "claims": [{"id": "c1", "statement": "Robots.txt present"}],
    }
    persist_agent_execution(aid, "seo.crawl.v3", record)
    loaded = load_agent_executions(aid)
    assert "seo.crawl.v3" in loaded
    assert loaded["seo.crawl.v3"]["status"] == "completed"
    assert len(loaded["seo.crawl.v3"]["claims"]) == 1
