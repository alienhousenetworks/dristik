"""Phase 6 acceptance tests: AI execution contract, independent critic, post-AI evidence verification, and fallback removal."""
from __future__ import annotations

import json
from types import SimpleNamespace
import pytest

from app.domain.ai.execution_contract import (
    AIFailureCode,
    AIOperationResult,
    AIOperationStatus,
    classify_ai_exception,
    sanitize_failure_reason,
)
from app.domain.ai.evidence_verifier import verify_ai_output_against_evidence
from app.domain.ai.independent_critic import review_specialist_finding_with_critic
from app.domain.ai.pillar_specialists import (
    PILLAR_AI_SPECIALIST_MAP,
    get_pillar_specialists,
    validate_pillar_specialist_registry,
)
from app.domain.commercial.tiers import get_tier_spec, resolve_tier_ai_operation_status
from app.domain.enums import Category, Severity
from app.domain.models import BusinessProfile, Finding, PageEvidence
from app.domain.scoring.calibration import calibrate_finding_with_ai_status
from app.crawl.page_intelligence import (
    PageIntelligenceAgent,
    _fail_copy_audit,
    _parse_copy_result,
    audit_page_seo,
    fallback_copy_audit,
)
from app.reports.agentic_chapter_synthesizer import (
    AgenticChapterSynthesizer,
    ChapterSpecialistInput,
)


class _UnavailableClient:
    available = False
    provider = "openai"
    model = "gpt-4o-mini"


class _FailingClient:
    available = True
    provider = "groq"
    model = "llama-3.3-70b"

    async def generate_chat_completion(self, **kwargs):
        raise RuntimeError("429 Too Many Requests; Authorization: Bearer sk-secret1234567890abcdef")


class _JsonClient:
    available = True
    provider = "anthropic"
    model = "claude-sonnet-4"

    def __init__(self, payload: dict):
        self._payload = payload

    async def generate_chat_completion(self, **kwargs):
        return {"content": json.dumps(self._payload)}


def test_6_1_and_6_2_status_taxonomy_and_secret_redaction():
    assert {s.value for s in AIOperationStatus} == {
        "pending",
        "completed",
        "not_included",
        "not_available",
        "failed",
        "failed_validation",
        "cancelled",
    }
    assert len(list(AIFailureCode)) >= 14

    raw_err = "Failed with Authorization: Bearer sk-live_9876543210abcdef and api_key=gsk_1234567890abcdef"
    safe = sanitize_failure_reason(raw_err)
    assert "sk-live" not in safe
    assert "gsk_1234567890" not in safe
    assert "REDACTED" in safe

    code, reason = classify_ai_exception(RuntimeError("HTTP 429 rate limit exceeded"))
    assert code == AIFailureCode.PROVIDER_RATE_LIMIT
    assert "rate limit" in reason.lower()


@pytest.mark.asyncio
async def test_6_3_calibration_separates_python_result_and_never_fakes_ai_completion():
    finding = Finding(
        finding_id="find_cal_1",
        category=Category.TECHNICAL_SEO,
        severity=Severity.HIGH,
        title="Missing HSTS header",
        description="Strict-Transport-Security header not present.",
        affected_urls=["https://example.com/"],
    )

    # Unavailable AI -> python_result completes, ai_analysis is NOT_AVAILABLE with analysis=None
    res_unavail = await calibrate_finding_with_ai_status(finding, domain="example.com", client=_UnavailableClient())
    assert res_unavail["python_result"]["status"] == "completed"
    assert res_unavail["python_result"]["calibration"]
    assert res_unavail["ai_analysis"]["status"] == "not_available"
    assert res_unavail["ai_analysis"]["failure_code"] == "missing_api_key"
    assert res_unavail["ai_analysis"]["analysis"] is None
    assert getattr(finding, "_ai_calibrated", False) is False

    # Basic Scan tier -> NOT_INCLUDED (tier_not_entitled)
    res_basic = await calibrate_finding_with_ai_status(finding, domain="example.com", tier_id="basic")
    assert res_basic["ai_analysis"]["status"] == "not_included"
    assert res_basic["ai_analysis"]["failure_code"] == "tier_not_entitled"
    assert res_basic["ai_analysis"]["analysis"] is None

    # Failing provider -> FAILED with redacted reason and analysis=None
    res_fail = await calibrate_finding_with_ai_status(finding, domain="example.com", client=_FailingClient())
    assert res_fail["ai_analysis"]["status"] == "failed"
    assert res_fail["ai_analysis"]["failure_code"] == "provider_rate_limit"
    assert "sk-secret" not in (res_fail["ai_analysis"]["failure_reason"] or "")
    assert res_fail["ai_analysis"]["analysis"] is None


def test_6_4_page_intelligence_separates_extracted_python_and_ai_rewrite():
    page = PageEvidence(
        url="https://shop.example.com/products/widget",
        page_type="product",
        title="Widget",
        meta_description="",
        h1=["Widget Pro"],
        ctas=["Add to Cart"],
        word_count=220,
        body_text="Widget Pro is a durable everyday tool.",
    )
    profile = BusinessProfile(business_name="Shop Example", target_audience="Homeowners")
    seo = audit_page_seo(page)
    base = fallback_copy_audit(page, profile, seo)

    # Deterministic extraction & Python observations preserved, AI rewrite fields empty
    assert base.extracted_content["title"] == "Widget"
    assert len(base.python_observations) > 0
    assert base.suggested is None
    assert base.ai_rewritten_copy is None
    assert base.ai_copy_analysis is None
    assert base.copy_validation_status == "not_run"

    # When LLM fails, deterministic observations stay intact and NO draft is placed in AI rewrite
    failed = _fail_copy_audit(base, seo, "Timeout talking to provider api_key=sk-abc123456789", "provider_timeout")
    assert failed.llm_status == "failed"
    assert failed.llm_failure_code == "provider_timeout"
    assert "sk-abc" not in (failed.llm_failure_reason or "")
    assert failed.suggested is None
    assert failed.ai_rewritten_copy is None
    assert failed.ai_copy_analysis is None
    assert len(failed.python_observations) > 0
    assert failed.ai_execution_status["status"] == "failed"

    # When LLM succeeds, ai_rewritten_copy and ai_copy_analysis are populated cleanly
    ok = _parse_copy_result(
        {
            "analysis": "Title is too short and meta description is absent.",
            "suggested": {"title": "Widget Pro — Durable Everyday Tool | Shop Example", "h1": "Widget Pro"},
            "score": 78,
        },
        base,
    )
    assert ok.llm_status == "ok"
    assert ok.copy_validation_status == "passed"
    assert ok.ai_copy_analysis == "Title is too short and meta description is absent."
    assert ok.ai_rewritten_copy is not None
    assert ok.ai_rewritten_copy.title.startswith("Widget Pro")


@pytest.mark.asyncio
async def test_6_5_chapter_synthesizer_removes_generic_fallbacks_and_validates_13_fields():
    book = {"domain": "example.com", "pages": [{"url": "https://example.com/"}]}
    sec = {"id": "sec-https", "title": "HTTPS & Security"}
    ch_in = ChapterSpecialistInput(
        chapter_id="sec-https",
        chapter_title="HTTPS & Security",
        applicable_checks=4,
        executed_checks=0,
        passed_checks=0,
        failed_checks=0,
        limitations=["No security headers captured."],
    )

    # Unavailable AI -> never returns generic compliance narrative as completed AI
    res_unavail = await AgenticChapterSynthesizer.synthesize_chapter_narrative_ai(
        book, "18", sec, [], client=_UnavailableClient(), chapter_input=ch_in
    )
    assert res_unavail["python_result"]["status"] == "completed"
    assert res_unavail["ai_analysis"]["status"] == "not_available"
    assert res_unavail["ai_analysis"]["analysis"] is None

    # Incomplete JSON -> FAILED_VALIDATION (invalid_output_schema)
    res_bad = await AgenticChapterSynthesizer.synthesize_chapter_narrative_ai(
        book, "18", sec, [], client=_JsonClient({"observed_condition": "Only 1 field"}), chapter_input=ch_in
    )
    assert res_bad["ai_analysis"]["status"] == "failed_validation"
    assert res_bad["ai_analysis"]["failure_code"] == "invalid_output_schema"
    assert res_bad["ai_analysis"]["analysis"] is None

    # Full 13-field valid response -> COMPLETED
    valid_13 = {
        "observed_condition": "HSTS header absent on homepage.",
        "expected_condition": "Strict-Transport-Security max-age >= 31536000.",
        "evidence_references": ["EV_HSTS_1"],
        "root_cause_diagnosis": "Edge reverse proxy omits HSTS header.",
        "technical_explanation": "Browsers may initiate HTTP before redirect.",
        "business_implication": "Increases transport downgrade exposure.",
        "severity_justification": "Medium security posture defect; does not block indexing.",
        "affected_scope": "Homepage template (https://example.com/).",
        "remediation": "Add HSTS header at CDN/reverse proxy.",
        "implementation_instructions": "Set Strict-Transport-Security: max-age=31536000; includeSubDomains.",
        "acceptance_criteria": "HEAD / returns HSTS header with max-age >= 31536000.",
        "independent_verification_procedure": "Run curl -I https://example.com/ and verify header.",
        "confidence_and_limitations": "High confidence on sampled URL; other subdomains unmeasured.",
    }
    res_ok = await AgenticChapterSynthesizer.synthesize_chapter_narrative_ai(
        book, "18", sec, [], client=_JsonClient(valid_13), chapter_input=ch_in
    )
    assert res_ok["ai_analysis"]["status"] == "completed"
    assert res_ok["ai_analysis"]["analysis"]["evidence_references"] == ["EV_HSTS_1"]


@pytest.mark.asyncio
async def test_6_6_and_6_7_independent_critic_and_deterministic_post_ai_verification():
    finding = Finding(
        finding_id="find_seo_1",
        category=Category.TECHNICAL_SEO,
        severity=Severity.HIGH,
        title="Slow TTFB on homepage",
        affected_urls=["https://example.com/"],
    )

    # Basic Scan tier -> critic NOT_INCLUDED
    basic_rev = await review_specialist_finding_with_critic(
        finding=finding,
        evidence_records=[],
        specialist_diagnosis="Homepage TTFB is slow.",
        tier_id="basic",
    )
    assert basic_rev.review_status == AIOperationStatus.NOT_INCLUDED
    assert basic_rev.decision == "not_reviewed"

    # Critic approves, but deterministic evidence verification MUST still run and can reject
    approved_rev = await review_specialist_finding_with_critic(
        finding=finding,
        evidence_records=[{"id": "ev_1", "url": "https://example.com/", "snippet": "ttfb_ms=250"}],
        specialist_diagnosis="Homepage TTFB is 950ms.",
        client=_JsonClient(
            {
                "decision": "approved",
                "issues": [],
                "unsupported_claims": [],
                "missing_evidence": [],
                "required_revisions": [],
            }
        ),
    )
    assert approved_rev.review_status == AIOperationStatus.COMPLETED
    assert approved_rev.decision == "approved"
    assert approved_rev.evidence_verified_by_critic is False

    # Deterministic verifier catches telemetry mismatch + wrong audit_id + ungrounded number -> overrides critic
    ver = verify_ai_output_against_evidence(
        audit_id="audit_A",
        ai_text="Homepage TTFB measured at 950ms [TBD].",
        evidence_ids=["ev_1", "ev_missing"],
        finding_ids=["find_seo_1", "find_ghost"],
        referenced_urls=["https://example.com/"],
        claimed_metrics={"url": "https://example.com/", "ttfb_ms": 950.0},
        evidence_store={
            "ev_1": {"id": "ev_1", "audit_id": "audit_B", "url": "https://example.com/", "snippet": "ttfb_ms=250"}
        },
        crawled_urls=["https://example.com/"],
        telemetry_by_url={"https://example.com/": SimpleNamespace(ttfb_ms=250.0, status_code=200)},
        known_finding_ids=["find_seo_1"],
        critic_approved=True,
    )
    assert ver.passed is False
    assert ver.critic_override_blocked is True
    assert any("evidence_id_not_found:ev_missing" in v for v in ver.violations)
    assert any("evidence_audit_mismatch:ev_1" in v for v in ver.violations)
    assert any("metric_telemetry_mismatch:ttfb_ms" in v for v in ver.violations)
    assert any("finding_id_not_found:find_ghost" in v for v in ver.violations)
    assert any("release_blocking_token:[TBD]" in v for v in ver.violations)


def test_6_8_and_6_9_pillar_specialist_mapping_and_tier_ai_status():
    # All 6 pillars map to real registered agents in SPECIALIST_AGENTS_V3
    assert set(PILLAR_AI_SPECIALIST_MAP.keys()) == {"SEO", "GEO", "AEO", "CRO", "COMPETITOR", "COMPLETE_AUDIT"}
    assert validate_pillar_specialist_registry() == []
    assert len(get_pillar_specialists("SEO")) >= 5

    # Basic Scan remains deterministic-only and reports NOT_INCLUDED
    basic_spec = get_tier_spec("basic")
    assert basic_spec.features.enable_ai_verifier is False
    assert basic_spec.features.specialist_limit == 0
    assert basic_spec.features.ai_depth_mode == "deterministic_only"

    op_basic = resolve_tier_ai_operation_status("basic", "seo_root_cause_analysis", provider_available=False)
    assert op_basic.status == AIOperationStatus.NOT_INCLUDED
    assert op_basic.failure_code == AIFailureCode.TIER_NOT_ENTITLED

    # AI-enabled tier (growth) with unavailable provider reports NOT_AVAILABLE (never silently downgraded)
    op_growth_unavail = resolve_tier_ai_operation_status("growth", "seo_root_cause_analysis", provider_available=False)
    assert op_growth_unavail.status == AIOperationStatus.NOT_AVAILABLE
    assert op_growth_unavail.failure_code == AIFailureCode.MISSING_API_KEY

    # AI-enabled tier with validation failure reports FAILED_VALIDATION
    op_growth_val = resolve_tier_ai_operation_status(
        "growth", "seo_root_cause_analysis", provider_available=True, attempted=True, validation_passed=False
    )
    assert op_growth_val.status == AIOperationStatus.FAILED_VALIDATION
    assert op_growth_val.failure_code == AIFailureCode.EVIDENCE_VALIDATION_FAILED

    # AI-enabled tier with completed + passed validation reports COMPLETED
    op_growth_ok = resolve_tier_ai_operation_status(
        "growth", "seo_root_cause_analysis", provider_available=True, attempted=True, validation_passed=True
    )
    assert op_growth_ok.status == AIOperationStatus.COMPLETED
    assert op_growth_ok.validation_status == "passed"
