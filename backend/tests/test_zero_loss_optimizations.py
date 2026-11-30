"""
Zero-quality-loss cost cuts: compact prompt JSON, near-exact duplicate claims reviewed once by
the critic, a circuit breaker for citation-engine outages, and strict "not applicable" checks
for specialists whose subject is absent from the site.
"""
import asyncio
import json
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from app.core.config import settings


# ---------------------------------------------------------------- 1. compact JSON

def test_site_facts_are_sent_as_compact_json():
    from app.core.inference.prompt_compiler import PromptCompiler

    out = PromptCompiler().compile(agent_role="SEO", task_contract="t", evidence_list=[],
                                   site_facts={"business_name": "Acme", "pages": [1, 2]})
    assert '{"business_name":"Acme","pages":[1,2]}' in out["user"]
    assert '\n  "business_name"' not in out["user"]


# ---------------------------------------------------------------- 2. duplicate claims reviewed once

def _board(claims, evidence):
    return SimpleNamespace(
        claim_registry=SimpleNamespace(get_all=lambda: claims, register_contradiction=lambda **k: SimpleNamespace(model_dump=lambda: k)),
        evidence_store=SimpleNamespace(get_all=lambda: evidence),
        site_facts={}, log_step=lambda *a, **k: None,
    )


def test_near_exact_duplicate_claims_are_reviewed_once_and_share_the_verdict(monkeypatch):
    from app.domain.enums import Severity, VerificationStatus
    from app.domain.models import Claim
    from app.workers.critic_worker import CognitiveCriticWorker

    monkeypatch.setattr(settings, "CRITIC_SKIP_MEASURED", False)
    sent: List[List[str]] = []

    class Router:
        async def generate_structured(self, **kw):
            ids = [a["claim_id"] for a in json.loads(kw["task_contract"].split("<claims_to_audit>\n")[1].split("\n</claims_to_audit>")[0])]
            sent.append(ids)
            return {"results": [{"claim_id": i, "decision": "supported", "rationale": "Backed by ev_1"} for i in ids]}

    a = Claim(id="c_a", statement="The /features page is missing an H1 heading", severity=Severity.HIGH, evidence_refs=["ev_1"])
    b = Claim(id="c_b", statement="The /features page is missing an H1 heading.", severity=Severity.HIGH, evidence_refs=["ev_1"])
    c = Claim(id="c_c", statement="The /features page is missing an H1 heading", severity=Severity.LOW, evidence_refs=["ev_1"])
    d = Claim(id="c_d", statement="Pricing page has no FAQ schema", severity=Severity.HIGH, evidence_refs=["ev_1"])
    ev = SimpleNamespace(id="ev_1", url="https://a.io/features", text="h1 missing", value=None)
    out = asyncio.run(CognitiveCriticWorker("critic", Router()).execute_task("critic", _board([a, b, c, d], [ev])))

    reviewed = [i for batch in sent for i in batch]
    assert "c_b" not in reviewed          # exact duplicate of c_a, reviewed once
    assert {"c_a", "c_c", "c_d"} <= set(reviewed)  # different severity / different issue still reviewed
    assert b.verification_status == VerificationStatus.VERIFIED and "reviewed once" in (b.verification_notes or "")
    assert out["merged_duplicate_claims"] == 1


def test_claim_merge_can_be_turned_off(monkeypatch):
    from app.domain.enums import Severity
    from app.domain.models import Claim
    from app.workers.critic_worker import CognitiveCriticWorker

    monkeypatch.setattr(settings, "CRITIC_SKIP_MEASURED", False)
    monkeypatch.setattr(settings, "CRITIC_DEDUPE_CLAIMS", False)
    calls: List[int] = []

    class Router:
        async def generate_structured(self, **kw):
            ids = [x["claim_id"] for x in json.loads(kw["task_contract"].split("<claims_to_audit>\n")[1].split("\n</claims_to_audit>")[0])]
            calls.append(len(ids))
            return {"results": [{"claim_id": i, "decision": "supported", "rationale": "ok"} for i in ids]}

    a = Claim(id="c_a", statement="Missing H1", severity=Severity.HIGH, evidence_refs=["ev_1"])
    b = Claim(id="c_b", statement="Missing H1", severity=Severity.HIGH, evidence_refs=["ev_1"])
    ev = SimpleNamespace(id="ev_1", url="u", text="t", value=None)
    asyncio.run(CognitiveCriticWorker("critic", Router()).execute_task("critic", _board([a, b], [ev])))
    assert sum(calls) == 2


# ---------------------------------------------------------------- 3. circuit breaker

@pytest.mark.asyncio
async def test_engine_is_marked_unavailable_after_three_consecutive_outages(monkeypatch):
    import sys
    from app.intelligence.geo.benchmark_runner import benchmark_runner as runner
    from app.intelligence.geo.adapters.base import BaseGeoEngineAdapter, EngineRawResponse

    br = sys.modules[type(runner).__module__]

    class Down(BaseGeoEngineAdapter):
        engine_id, display_name = "down", "down"
        calls = 0

        def __init__(self):
            super().__init__(api_key="k", model="m")

        async def execute_query(self, prompt, locale="en-US", client=None):
            Down.calls += 1
            return EngineRawResponse(engine_id="down", engine_name="down", model_version="m", raw_content="",
                                     status_code=503, error="HTTP 503: provider outage")

    ad = Down()
    monkeypatch.setattr(br, "get_adapter", lambda eid: ad)
    real_semaphore = asyncio.Semaphore
    monkeypatch.setattr(br.asyncio, "Semaphore", lambda n: real_semaphore(1))  # serial, so the count is exact
    report = await runner.execute_benchmark(domain="acme.io", brand_name="Acme", industry="billing",
                                            engines=["down"], repeats=3, max_queries=6)
    assert Down.calls == 3
    assert len(report.evaluations) == 18 and all(ev.status != "SUCCESS" for ev in report.evaluations)
    assert any("consecutive failures" in (ev.error_message or "") for ev in report.evaluations)


# ---------------------------------------------------------------- 4. specialist preconditions

def _agent(aid: str):
    from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3
    from app.orchestration.runtime.specialist import SpecialistAgent
    return SpecialistAgent(SPECIALIST_AGENTS_V3[aid], model_router=None)


def _page(**kw):
    base = dict(forms=[], video_assets=[], hreflang_tags={}, html_lang="en")
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.mark.parametrize("aid,pages,baseline,expected", [
    ("cro.form_friction.v3", [_page(), _page()], None, "no_forms_on_any_crawled_page"),
    ("cro.form_friction.v3", [_page(), _page(forms=[{"id": "contact"}])], None, None),
    ("seo.specialized.video.v3", [_page()], None, "no_video_on_any_crawled_page"),
    ("seo.specialized.video.v3", [_page(video_assets=[{"kind": "iframe"}])], None, None),
    ("crawl.international_hreflang.v3", [_page(), _page(html_lang="en-GB")], None, "single_language_site_without_hreflang"),
    ("crawl.international_hreflang.v3", [_page(), _page(html_lang="de")], None, None),
    ("seo.specialized.international.v3", [_page(hreflang_tags={"de": "https://a.io/de"})], None, None),
    ("seo.drift.v3", [_page()], None, "no_baseline_snapshot_to_compare"),
    ("seo.drift.v3", [_page()], {"snapshot": 1}, None),
    ("cro.pricing_psychology.v3", [_page()], None, None),  # a missing pricing page is itself a finding
])
def test_specialist_preconditions(aid, pages, baseline, expected):
    board = SimpleNamespace(crawl_manifest=SimpleNamespace(pages=pages), pages=pages, baseline_snapshot=baseline)
    assert _agent(aid)._not_applicable_reason(board) == expected


def test_preconditions_never_decide_without_crawled_pages():
    board = SimpleNamespace(crawl_manifest=None, pages=[], baseline_snapshot=None)
    assert _agent("cro.form_friction.v3")._not_applicable_reason(board) is None


@pytest.mark.asyncio
async def test_not_applicable_specialist_makes_no_model_call(monkeypatch):
    from unittest.mock import AsyncMock
    agent = _agent("cro.form_friction.v3")
    router = AsyncMock()
    agent.model_router = router
    store: Dict[str, Any] = {}
    board = SimpleNamespace(
        crawl_manifest=SimpleNamespace(pages=[_page()]), pages=[_page()], baseline_snapshot=None,
        evidence_store=SimpleNamespace(get_all=lambda: []), blackboard_state={"agent_results": store},
        log_step=lambda *a, **k: None, claim_registry=SimpleNamespace(get_all=lambda: []),
    )
    monkeypatch.setattr(agent, "_deps_unmet", lambda bb: False)
    import app.orchestration.runtime.specialist as sp
    monkeypatch.setattr(sp, "EvidenceRetriever", lambda store_: SimpleNamespace(retrieve_for_agent=lambda *a, **k: []))
    res = await agent.run(board)
    assert res["mode"] == "NOT_APPLICABLE" and res["observations"]["unmeasured_reason"] == "no_forms_on_any_crawled_page"
    assert not router.generate_structured.called
