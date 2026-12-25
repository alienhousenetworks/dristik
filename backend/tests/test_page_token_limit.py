"""Each page has one AI token limit for analysis and another for copywriting, by tier. Long pages get more."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.core.inference import model_router as mr
from app.core.inference.budget_manager import PAGE_ANALYSIS_TOKENS, BudgetManager
from app.crawl.page_analysis import page_credits
from app.crawl.page_intelligence import PageIntelligenceAgent
from app.domain.models import BusinessProfile, PageEvidence, PageSection

TIERS = list(PAGE_ANALYSIS_TOKENS)
ANALYSIS = {"score": 61, "summary": "Clear page.", "insights": {"seo": "ok"}, "issues": [
    {"pillar": "cro", "area": "body", "severity": "HIGH", "issue": "No proof", "quote": "explains our repair service", "fix": "Add a result"},
    {"pillar": "seo", "area": "body", "severity": "HIGH", "issue": "Made up", "quote": "words that are not on the page"}]}
COPY = {"score": 70, "analysis": "Clear page.", "suggested": {"title": "Better title for this page"}}


class FakeClient:
    provider = "openrouter"

    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    async def generate_chat_completion(self, **kw):
        self.calls.append(kw)
        size = mr.estimate_tokens(kw["system_prompt"], kw["user_prompt"])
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
    return mr.estimate_tokens(kw["system_prompt"], kw["user_prompt"]) + kw["max_tokens"]


def _sections():
    return [PageSection(section_id=f"s{i}", heading_text=f"Section {i}", body_text="Repair detail text. " * 40) for i in range(18)]


def _page(words=3000, credits=1):
    body = " ".join(f"Sentence {i} explains our repair service in detail." for i in range(words // 7))
    return PageEvidence(url="https://a.example/pricing", title="Pricing", h1=["Pricing"], h2=[f"Section {i}" for i in range(12)],
                        body_text=body, sections=_sections(), word_count=words, page_credits=credits)


def _ask(r, cap, contract="Write copy."):
    return asyncio.run(r.generate_structured(capability="content_intelligence", agent_role="Copywriter", task_contract=contract,
                                             total_token_cap=cap))


def _run(r, page, tier="premium", board=None):
    plan = BudgetManager.compute_audit_budget(10, tier_id=tier)
    n = page_credits(page)
    return asyncio.run(PageIntelligenceAgent(r)._analyze_page(
        page, BusinessProfile(business_name="Acme"), board,
        analysis_token_cap=plan.page_analysis_token_cap * n, copy_token_cap=plan.page_copy_token_cap * n)), plan, n


@pytest.fixture
def full_brief(monkeypatch):
    """The most the brief may hold: every finding, question and answer gap at its longest."""
    import app.crawl.copy_analysis_brief as brief
    import app.crawl.page_intelligence as pi

    full = {"findings": [{"id": f"F{i}", "scope": "site", "pillar": "seo", "severity": "HIGH", "title": "t" * 160, "why": "w" * 220,
                          "recommendation": "r" * 220} for i in range(brief.MAX_PAGE_FINDINGS)],
            "aeo_unanswered_questions": [{"question": "q" * 200, "gap": "g" * 160}] * brief.MAX_AEO_QUESTIONS,
            "ai_answer_gaps": [{"buyer_query": "q" * 200, "gap": "g" * 200}] * brief.MAX_AI_ANSWER_GAPS,
            "competitor_brief": {"gaps_behind": ["g" * 200] * 8, "areas_target_wins": ["w" * 160] * 6}}
    monkeypatch.setattr(pi, "build_copy_analysis_brief", lambda *a, **k: full)


HINDI = "हमारी मरम्मत सेवा तेज़ और भरोसेमंद है। "


@pytest.mark.parametrize("tier", TIERS)
@pytest.mark.parametrize("words,script", [(300, "en"), (3000, "en"), (8000, "en"), (24000, "en"), (3000, "hi"), (8000, "hi")])
def test_every_tier_reads_the_whole_page_and_never_cuts_the_answer(router, full_brief, tier, words, script):
    page = _page(words)
    if script == "hi":
        page.body_text = HINDI * (words // len(HINDI.split()))
    r = router(json.dumps(ANALYSIS), json.dumps(COPY))
    report, plan, n = _run(r, page, tier)
    first, second = r.client.calls
    assert page.body_text.strip() in first["user_prompt"]
    assert first["max_tokens"] == 6000 and _size(first) <= plan.page_analysis_token_cap * n
    assert second["max_tokens"] >= 4096 and _size(second) <= plan.page_copy_token_cap * n
    a = report.ai_analysis
    assert a.status == "ok" and a.words_read == a.words_total and report.copywriting.llm_status == "ok"


@pytest.mark.parametrize("tier", TIERS)
def test_a_long_page_can_still_retry_a_cut_off_analysis(router, full_brief, tier):
    # 3,000 words is longer than 99% of the pages audited so far.
    r = router("cut", json.dumps(ANALYSIS), json.dumps(COPY))
    report, plan, n = _run(r, _page(3000), tier)
    assert report.ai_analysis.status == "ok" and len(r.client.calls) == 3
    assert report.ai_analysis.tokens_used <= plan.page_analysis_token_cap * n


def test_analysis_and_copy_are_separate(router):
    r = router(json.dumps(ANALYSIS), "not json", "not json")
    report, _, _ = _run(r, _page())
    a = report.ai_analysis
    assert a.status == "ok" and report.copywriting.llm_status == "failed" and report.overall_score == 61
    assert [i.issue for i in a.issues] == ["No proof"]  # the one quoting words not on the page is dropped
    # The copy step gets the analysis instead of repeating it.
    copy_prompt = r.client.calls[1]["user_prompt"]
    assert "page_analysis" in copy_prompt and '"score": 0-100' not in copy_prompt


def test_a_page_over_its_limit_is_read_in_part_and_says_so(router):
    r = router(json.dumps(ANALYSIS), json.dumps(COPY))
    page = _page(24000)
    report = asyncio.run(PageIntelligenceAgent(r)._analyze_page(page, BusinessProfile(), analysis_token_cap=20_000))
    a = report.ai_analysis
    assert a.status == "ok" and 0 < a.words_read < a.words_total and _size(r.client.calls[0]) <= 20_000


def test_a_page_without_text_is_not_judged(router):
    r = router(json.dumps(COPY))
    page = PageEvidence(url="https://a.example/x", title="X")
    report = asyncio.run(PageIntelligenceAgent(r)._analyze_page(page, BusinessProfile()))
    assert report.ai_analysis.status == "failed" and len(r.client.calls) == 1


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


def test_limits_follow_the_tier_and_reach_each_page(monkeypatch):
    plans = [BudgetManager.compute_audit_budget(10, tier_id=t) for t in ("basic", *TIERS)]
    for caps in ([p.page_analysis_token_cap for p in plans], [p.page_copy_token_cap for p in plans]):
        assert caps == sorted(caps) and caps[0] == 0

    seen = {}

    async def fake(self, page, *a, analysis_token_cap=None, copy_token_cap=None, **k):
        seen[page.page_credits] = (analysis_token_cap, copy_token_cap)
        raise RuntimeError("stop here")

    monkeypatch.setattr(PageIntelligenceAgent, "_analyze_page", fake)
    board = SimpleNamespace(pages=[_page(), _page(credits=3)], business_profile=None,
                            blackboard_state={"budget_plan": {"page_analysis_token_cap": 50_000, "page_copy_token_cap": 20_000}})
    with pytest.raises(RuntimeError, match="stop here"):
        asyncio.run(PageIntelligenceAgent(mr.ModelRouter()).run(board))
    assert seen == {1: (50_000, 20_000), 3: (150_000, 60_000)}


def test_rerunning_one_step_keeps_the_limits():
    from app.orchestration.orchestrator import AnalysisOrchestrator

    board = SimpleNamespace(pages=[_page()], blackboard_state={})
    AnalysisOrchestrator._node_env(None, board, {"audit_tier": "enterprise"})
    assert board.blackboard_state["budget_plan"]["page_analysis_token_cap"] == PAGE_ANALYSIS_TOKENS["enterprise"]
