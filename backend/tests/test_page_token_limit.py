"""Each page has its own AI token limit, by tier. Long pages get it once per page credit."""
import asyncio
import json

import pytest

from app.core.config import settings
from app.core.inference import model_router as mr
from app.core.inference.budget_manager import PAGE_TOKENS_BY_TIER, BudgetManager
from app.crawl.page_intelligence import PageIntelligenceAgent
from app.domain.models import BusinessProfile, PageEvidence, PageSection

COPY = {"score": 70, "analysis": "Clear page.", "suggested": {"title": "Better title for this page"}}


class FakeClient:
    provider = "openrouter"

    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    async def generate_chat_completion(self, **kw):
        self.calls.append(kw)
        size = (len(kw["system_prompt"]) + len(kw["user_prompt"])) // 4
        text = self.answers.pop(0)
        return {"content": text, "input_tokens": size, "output_tokens": kw["max_tokens"] if text == "cut" else 800,
                "stop_reason": "length" if text == "cut" else "stop", "provider": "openrouter", "model": "m"}


@pytest.fixture
def router(monkeypatch):
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(settings, "LLM_PROVIDER", "openrouter")

    def make(*answers):
        r = mr.ModelRouter()
        r.client = FakeClient(answers)
        return r
    return make


def _size(kw):
    return (len(kw["system_prompt"]) + len(kw["user_prompt"])) // 4 + kw["max_tokens"]


def _sections():
    return [PageSection(section_id=f"s{i}", heading_text=f"Section {i}", body_text="Repair detail text. " * 40) for i in range(18)]


def _page(words=3000, credits=1):
    body = " ".join(f"Sentence {i} explains our repair service in detail." for i in range(words // 7))
    return PageEvidence(url="https://a.example/pricing", title="Pricing", h1=["Pricing"], h2=[f"Section {i}" for i in range(12)],
                        body_text=body, sections=_sections(), word_count=words, page_credits=credits)


def _ask(r, cap, contract="Write copy."):
    return asyncio.run(r.generate_structured(capability="content_intelligence", agent_role="Copywriter", task_contract=contract,
                                             total_token_cap=cap))


@pytest.mark.parametrize("tier", list(PAGE_TOKENS_BY_TIER))
def test_a_heavy_page_fits_every_tier_with_the_real_prompt(router, tier, monkeypatch):
    # The most the brief may hold: every finding, question and answer gap at its longest, plus 18 long sections.
    import app.crawl.copy_analysis_brief as brief

    full = {"findings": [{"id": f"F{i}", "scope": "site", "pillar": "seo", "severity": "HIGH", "title": "t" * 160, "why": "w" * 220, "recommendation": "r" * 220}
                         for i in range(brief.MAX_PAGE_FINDINGS)],
            "aeo_unanswered_questions": [{"question": "q" * 200, "gap": "g" * 160}] * 8,
            "ai_answer_gaps": [{"buyer_query": "q" * 200, "gap": "g" * 200}] * 8,
            "competitor_brief": {"gaps_behind": ["g" * 200] * 8, "areas_target_wins": ["w" * 160] * 6}}
    monkeypatch.setattr(brief, "build_copy_analysis_brief", lambda *a, **k: full)
    r = router(json.dumps(COPY))
    cap = BudgetManager.compute_audit_budget(10, tier_id=tier).per_page_token_cap
    copy = asyncio.run(PageIntelligenceAgent(r)._analyze_page(_page(), BusinessProfile(business_name="Acme"), token_cap=cap)).copywriting
    assert len(r.client.calls) == 1 and _size(r.client.calls[0]) <= cap, copy.llm_failure_reason
    assert r.client.calls[0]["max_tokens"] >= 4096  # the answer is not cut short


def test_a_retry_only_runs_when_it_fits(router):
    r = router("cut", json.dumps(COPY))
    assert _ask(r, 40_000)["score"] == 70 and len(r.client.calls) == 2
    r = router("cut", json.dumps(COPY))
    out = _ask(r, 6_000)
    assert len(r.client.calls) == 1 and "max_page_tokens_reached" in out["unavailable_reason"]


def test_a_request_that_cannot_fit_is_never_sent(router):
    r = router()
    out = _ask(r, 5_000, contract="x" * 80_000)
    assert out["status"] == "budget_exceeded" and "max_page_tokens_reached" in out["unavailable_reason"] and r.client.calls == []


def test_limit_follows_the_tier_and_page_credits(monkeypatch):
    caps = [BudgetManager.compute_audit_budget(10, tier_id=t).per_page_token_cap for t in ("basic", "starter", "growth", "premium", "enterprise")]
    assert caps == sorted(caps) and caps[0] == 0

    from types import SimpleNamespace

    seen = {}

    async def fake(self, page, *a, token_cap=None, **k):
        seen[page.page_credits] = token_cap
        raise RuntimeError("stop here")

    monkeypatch.setattr(PageIntelligenceAgent, "_analyze_page", fake)
    board = SimpleNamespace(pages=[_page(), _page(credits=3)], business_profile=None, blackboard_state={"budget_plan": {"per_page_token_cap": 20_000}})
    engine = PageIntelligenceAgent(mr.ModelRouter())
    with pytest.raises(RuntimeError, match="stop here"):
        asyncio.run(engine.run(board))
    assert seen == {1: 20_000, 3: 60_000}
