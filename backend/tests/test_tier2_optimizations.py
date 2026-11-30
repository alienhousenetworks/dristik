"""Tests for Tier 2 Changes 7-10: Thinking effort, evidence dedup, template copy guard, and Batch API helper."""
from types import SimpleNamespace

from app.core.config import settings
from app.core.inference.llm_client import resolve_thinking_effort
from app.core.inference.prompt_compiler import PromptCompiler
from app.crawl.page_intelligence import detect_cross_page_fact_leak, group_pages_by_template
from app.reports.ai_report_narrator import build_anthropic_batch_requests


def test_thinking_effort_override_resolution(monkeypatch):
    monkeypatch.setattr(settings, "LLM_EFFORT_OVERRIDES", '{"aeo_question_synthesis": "low", "critic": "high"}')
    assert resolve_thinking_effort("aeo_question_synthesis") == "low"
    assert resolve_thinking_effort("critic") == "high"
    assert resolve_thinking_effort("unknown_stage") is None


def test_evidence_ranking_deduplicates_and_strips_cookie_boilerplate(monkeypatch):
    monkeypatch.setattr(settings, "EVIDENCE_RANKING", True)
    compiler = PromptCompiler()
    ev_list = [
        SimpleNamespace(id="ev_1", url="https://a.com/1", source_type="dom", selector="p", text="We use cookies to improve your experience.", value=None),
        SimpleNamespace(id="ev_2", url="https://a.com/1", source_type="dom", selector="h1", text="Enterprise Billing Platform", value=None),
        SimpleNamespace(id="ev_3", url="https://a.com/2", source_type="dom", selector="h1", text="  enterprise   billing platform ", value=None),
    ]
    pack = compiler.build_evidence_pack(ev_list, max_tokens=2000)
    assert "ev_1" not in pack
    assert "ev_2" in pack
    assert "ev_3" not in pack


def test_template_grouping_and_cross_page_fact_leak_guard():
    pages = [SimpleNamespace(url=f"https://shop.com/p/{i}", page_type="product") for i in range(6)]
    pages.append(SimpleNamespace(url="https://shop.com/about", page_type="about"))
    groups = group_pages_by_template(pages, min_group_size=5)
    assert "product" in groups and len(groups["product"]) == 6
    assert "about" not in groups

    leaks = detect_cross_page_fact_leak(
        adapted_text="Buy the Alpha-9000 Widget with 500W motor.",
        representative_terms=["Alpha-9000", "500W"],
        target_terms=["Beta-200", "500W"],
    )
    assert leaks == ["Alpha-9000"]


def test_anthropic_batch_requests_respects_flag(monkeypatch):
    items = [{"custom_id": "exec_pdf", "system_prompt": "Sys", "user_prompt": "Write exec summary"}]
    monkeypatch.setattr(settings, "REPORTS_VIA_BATCH", False)
    assert build_anthropic_batch_requests(items, model="claude-sonnet-4-6") == []

    monkeypatch.setattr(settings, "REPORTS_VIA_BATCH", True)
    reqs = build_anthropic_batch_requests(items, model="claude-sonnet-4-6")
    assert len(reqs) == 1
    assert reqs[0]["custom_id"] == "exec_pdf"
    assert reqs[0]["params"]["model"] == "claude-sonnet-4-6"
