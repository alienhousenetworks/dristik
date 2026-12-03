"""Shared finding analysis engine (finding_analysis.v2): stages, evidence rules, critique, priority."""
import asyncio
import json
from types import SimpleNamespace

from app.domain.evidence.ledger_seal import seal_ledger, seal_new_entries, verify_ledger
from app.domain.models import Category, Finding, FindingEvidence, PageEvidence, Severity
from app.geo.benchmark_runner import _is_key_spend_limit
from app.orchestration import finding_ai
from app.orchestration.orchestrator import AnalysisOrchestrator
from app.reports.five_point_card_renderer import render_five_point_finding_card
from app.reports.narrative_validator import strip_leaked_tokens

SITE = "https://example-agency.com"
BP = SimpleNamespace(business_name="Example Agency", industry="IT services", value_proposition="Cloud and security services",
                     services=["Cloud", "Cybersecurity"])


def _finding(fid: str, title: str, url: str, rec: str = "", category=Category.TECHNICAL_SEO, ev_source=None) -> Finding:
    return Finding(
        finding_id=fid,
        category=category,
        severity=Severity.HIGH,
        title=title,
        description=title,
        recommendation=rec,
        affected_urls=[url],
        evidence=[FindingEvidence(evidence_id=f"EV_{fid}", url=url, element="header", value="missing", source=ev_source)],
        evidence_refs=[f"EV_{fid}"],
    )


def _page(url: str, **kw) -> PageEvidence:
    return PageEvidence(url=url, **kw)


def _ids(contract: str):
    return [line.split('"finding_id": "')[1].split('"')[0] for line in contract.splitlines() if '"finding_id": "' in line]


class FakeRouter:
    """Answers business_context, finding_analysis and fix_verification like the real model would."""

    def __init__(self, max_batch=99, fix_status="verified", revised=None, verdict="confirmed", analysis=None):
        self.max_batch = max_batch
        self.fix_status = fix_status
        self.revised = revised or {}
        self.verdict = verdict
        self.analysis = analysis or {}
        self.calls = []

    async def generate_structured(self, **kw):
        self.calls.append(kw)
        cap = kw["capability"]
        if cap == "business_context":
            return {"business_model": "B2B IT services agency", "offerings": ["Cloud systems", "Cybersecurity"],
                    "audience": "SMB IT buyers", "value_proposition": "Managed cloud and security",
                    "primary_conversion": "Contact form enquiry",
                    "page_purposes": [{"url": f"{SITE}/services/cloud", "purpose": "Sell cloud services", "visitor_intent": "Compare providers"}]}
        ids = _ids(kw["task_contract"])
        if cap == "finding_analysis":
            if len(ids) > self.max_batch:
                return {"status": "failed", "claims": []}  # e.g. truncated JSON
            rows = []
            for i in ids:
                row = {
                    "finding_id": i,
                    "evidence_interpretation": [{"evidence_id": f"EV_{i}", "proves": "Header absent in the response.", "does_not_prove": "Any traffic effect."}],
                    "problem": "The HSTS header is missing.",
                    "observation": "Response headers have no Strict-Transport-Security (EV_%s)." % i,
                    "diagnosis": f"The CDN does not add security headers (EV_{i}).",
                    "root_cause": "No security-header rule at the CDN/server layer.",
                    "root_cause_type": "technical",
                    "symptoms": ["HSTS missing", "CSP missing"],
                    "business_context": "Buyers of security services judge Example Agency by its own hygiene.",
                    "business_relevance": "high",
                    "impact": {"observed": "Header absent on the checked page.", "measured": "", "potential": "Lower trust from security-aware buyers."},
                    "recommendation": "Add Strict-Transport-Security at the CDN.",
                    "implementation": {"steps": ["Open CDN rules", "Add response header"], "code_or_copy": "Strict-Transport-Security: max-age=300"},
                    "expected_outcome": "Browsers enforce HTTPS for the site.",
                    "verification": {"retest": "curl -I shows Strict-Transport-Security.", "steps": ["Re-crawl"], "cannot_verify_without": ""},
                    "limitations": "Subdomain HTTPS status unknown.",
                    "confidence": {"level": "high", "explanation": f"Direct header observation (EV_{i})."},
                    "ai_understanding": "Headers missing (evidence IDs null).",
                    "ai_analysis": "Impact unknown without analytics.",
                    "fix_prompt": "Add HSTS at the CDN.",
                }
                row.update(self.analysis)
                rows.append(row)
            return {"analyses": rows}
        assert cap == "fix_verification"
        return {"reviews": [
            {"finding_id": i, "detection_verdict": self.verdict, "detection_reasoning": "Evidence shows the header is absent.",
             "alternative_explanations": ["Header may be added only on some edge nodes."] if self.verdict != "confirmed" else [],
             "fix_status": self.fix_status, "checks": ["Header absent in page_facts."], "risks": [],
             "revised": self.revised, "confidence_after_review": "high", "notes": "Fix matches evidence."}
            for i in ids
        ]}


def _run(findings, router, pages, all_findings=None):
    orch = AnalysisOrchestrator.__new__(AnalysisOrchestrator)
    return asyncio.run(orch._enrich_findings_with_ai(
        findings=all_findings or findings, model_router=router, business_profile=BP, site_facts={},
        website_url=SITE, pages=pages,
    ))


URL = f"{SITE}/services/cloud"


def test_standard_structure_is_filled_and_maps_to_existing_fields():
    f = _finding("F1", "HSTS missing", URL)
    assert _run([f], FakeRouter(), [_page(URL)]) == 1
    sa = f.structured_analysis
    assert sa["version"] == "finding_analysis.v2"
    for key in ("problem", "observation", "evidence", "diagnosis", "root_cause", "business_context", "impact",
                "recommendation", "implementation", "expected_outcome", "verification", "limitations", "confidence"):
        assert sa.get(key), key
    assert f.root_cause.startswith("No security-header rule")
    assert f.implementation_steps == ["Open CDN rules", "Add response header"]
    assert "max-age=300" in f.relevant_code_or_configuration_example
    assert f.expected_outcome and f.limitations and f.verification_method
    assert f.business_impact.startswith("Observed:") and "Potential (not measured)" in f.business_impact
    # Identity, severity and evidence are untouched.
    assert f.finding_id == "F1" and f.severity == Severity.HIGH and f.evidence_refs == ["EV_F1"]


def test_business_context_runs_once_and_feeds_page_purpose():
    fs = [_finding(f"F{i}", "HSTS missing", URL) for i in range(4)]
    router = FakeRouter()
    _run(fs, router, [_page(URL, title="Cloud")])
    caps = [c["capability"] for c in router.calls]
    assert caps.count("business_context") == 1
    diag = next(c for c in router.calls if c["capability"] == "finding_analysis")
    assert "Sell cloud services" in diag["task_contract"]
    assert "B2B IT services agency" in diag["task_contract"]


def test_each_pillar_gets_its_own_specialist_batch():
    seo = _finding("S1", "HSTS missing", URL)
    cro = _finding("C1", "CTA has no accessible name", URL, category=Category.UX_CONVERSION)
    geo = _finding("G1", "Organization schema incomplete", URL, category=Category.GEO)
    router = FakeRouter()
    _run([seo, cro, geo], router, [_page(URL)])
    diag = [c for c in router.calls if c["capability"] == "finding_analysis"]
    roles = {c["agent_role"] for c in diag}
    assert any("CRO" in r for r in roles) and any("GEO" in r for r in roles) and any("SEO" in r for r in roles)
    for c in diag:
        assert len(set(_ids(c["task_contract"]))) == 1  # no mixed-pillar batches here
    assert cro.structured_analysis["pillar"] == "cro"


def test_batches_are_small_and_failed_batches_are_split_until_every_finding_is_analysed():
    findings = [_finding(f"F{i}", f"Security headers missing {i}", URL) for i in range(9)]
    router = FakeRouter(max_batch=1)
    assert _run(findings, router, [_page(URL)]) == 9
    sizes = [len(_ids(c["task_contract"])) for c in router.calls if c["capability"] == "finding_analysis"]
    assert max(sizes) <= finding_ai.DIAGNOSE_BATCH_SIZE
    assert all(f.fix_verification["status"] != "ai_unavailable" for f in findings)


def test_finding_with_no_ai_result_is_marked_unavailable_not_left_as_template():
    f = _finding("F1", "Security headers missing", URL)
    assert _run([f], FakeRouter(max_batch=0), [_page(URL)]) == 0
    assert f.fix_verification["status"] == "ai_unavailable"


def test_invented_evidence_ids_are_removed_and_recorded():
    f = _finding("F1", "HSTS missing", URL)
    router = FakeRouter(analysis={
        "diagnosis": "The CDN strips headers (EV_F1, EV_999).",
        "evidence_interpretation": [{"evidence_id": "EV_777", "proves": "made up"}],
    })
    _run([f], router, [_page(URL)])
    assert "EV_999" not in f.detailed_diagnosis and "EV_F1" in f.detailed_diagnosis
    sa = f.structured_analysis
    assert "EV_999" in sa["integrity"]["removed_unknown_evidence_ids"]
    assert "EV_777" in sa["integrity"]["removed_unknown_evidence_ids"]
    assert sa["evidence"] == []
    assert "did not tie its conclusions" in f.limitations


def test_measured_impact_needs_connected_data():
    f = _finding("F1", "HSTS missing", URL)
    _run([f], FakeRouter(analysis={"impact": {"observed": "", "measured": "CTR fell on this page.", "potential": ""}}), [_page(URL)])
    imp = f.structured_analysis["impact"]
    assert imp["measured"] == "" and "CTR fell" in imp["potential"]
    assert "No connected measurement data" in f.limitations

    g = _finding("F2", "Title CTR low", URL, ev_source="Search Console")
    _run([g], FakeRouter(analysis={"impact": {"observed": "", "measured": "CTR fell on this page.", "potential": ""}}), [_page(URL)])
    assert g.structured_analysis["impact"]["measured"] == "CTR fell on this page."


def test_review_sees_the_draft_as_a_draft_and_it_is_not_grounding():
    f = _finding("F1", "HSTS missing", URL)
    router = FakeRouter()
    _run([f], router, [_page(URL)])
    rev = next(c for c in router.calls if c["capability"] == "fix_verification")
    assert "draft" in rev["task_contract"].lower() and "not evidence" in rev["task_contract"].lower()
    assert '"draft"' not in rev.get("grounding_text", "")


def test_doubtful_detection_goes_to_manual_check_without_hiding_or_changing_severity():
    f = _finding("F1", "HSTS missing", URL)
    _run([f], FakeRouter(verdict="likely_false_positive"), [_page(URL)])
    assert f.fix_verification["status"] == "needs_manual_check"
    assert f.structured_analysis["confidence"]["level"] == "low"
    assert f.alternative_explanations
    assert "false positive" in f.verification_notes
    assert f.severity == Severity.HIGH and not f.held_from_executive


def test_preflight_flags_header_already_present():
    f = _finding("F1", "HSTS missing", f"{SITE}/")
    page = _page(f"{SITE}/", security_headers={"Strict-Transport-Security": "max-age=31536000"},
                 response_headers={"content-security-policy": "default-src 'self'"})
    _run([f], FakeRouter(), [page])
    fv = f.fix_verification
    assert fv["status"] == "needs_manual_check"
    assert any("already sends Strict-Transport-Security" in p for p in fv["problems"])


def test_preflight_lists_csp_third_party_origins_and_hsts_risk():
    f = _finding("F1", "CSP missing", f"{SITE}/")
    page = _page(f"{SITE}/", resource_origins={"script": ["https://www.googletagmanager.com"]}, inline_resource_kinds=["script"])
    _run([f], FakeRouter(), [page])
    risks = " ".join(f.fix_verification["risks"])
    assert "googletagmanager.com" in risks and "Report-Only" in risks and "includeSubDomains" in risks
    assert f.fix_verification["status"] == "verified"


def test_preflight_flags_urls_that_were_not_crawled():
    f = _finding("F1", "Title too short", URL, rec=f"Rewrite the title on {SITE}/pricing-old.")
    res = finding_ai.preflight_fix(f, [_page(URL)], {"example-agency.com"}, {"example-agency.com/services/cloud"})
    assert any("pricing-old" in p for p in res["problems"])


def test_reviewer_revision_replaces_fix():
    f = _finding("F1", "HSTS missing", URL)
    better = "Set Strict-Transport-Security: max-age=300 in the Cloudflare transform rule."
    _run([f], FakeRouter(fix_status="revised", revised={"recommendation": better, "fix_prompt": better,
                                                         "steps": ["Cloudflare > Rules > Transform"]}), [_page(URL)])
    assert f.recommendation == better and f.fix_prompt == better
    assert f.implementation_steps == ["Cloudflare > Rules > Transform"]
    assert f.fix_verification["status"] == "revised"


def test_priority_uses_relevance_confidence_scope_and_dependencies():
    a = _finding("A", "HSTS missing", URL)
    b = _finding("B", "CSP missing", URL)
    low = _finding("L", "Minor heading order", URL)
    router = FakeRouter()
    orig = router.generate_structured

    async def gen(**kw):
        out = await orig(**kw)
        if kw["capability"] == "finding_analysis":
            for row in out.get("analyses", []):
                if row["finding_id"] == "B":
                    row["depends_on"] = ["A"]
                if row["finding_id"] == "L":
                    row["business_relevance"] = "low"
                    row["confidence"] = {"level": "low", "explanation": "single sample"}
        if kw["capability"] == "fix_verification":
            for row in out.get("reviews", []):
                if row["finding_id"] == "L":
                    row["confidence_after_review"] = "low"
        return out

    router.generate_structured = gen
    _run([a, b, low], router, [_page(URL)])
    assert a.priority > low.priority
    assert "blocks 1 other finding" in a.priority_rationale
    assert "fix after A" in b.priority_rationale
    assert b.implementation_dependencies == ["A"]


def test_card_shows_labelled_impact_limitations_and_fix_check():
    f = _finding("F1", "HSTS missing", URL)
    _run([f], FakeRouter(verdict="doubtful"), [_page(URL)])
    html = render_five_point_finding_card(f)
    assert "IMPACT (potential, not measured)" in html
    assert "LIMITATIONS" in html and "INDEPENDENT REVIEW" in html and "FIX CHECK" in html


def test_null_evidence_ids_are_stripped():
    f = _finding("F1", "Security headers missing", URL)
    _run([f], FakeRouter(), [_page(URL)])
    assert "null" not in (f.ai_understanding or "").lower()
    assert strip_leaked_tokens("Buttons lack names (evidence IDs null).") == "Buttons lack names."


def test_ledger_reseal_after_merge_verifies_and_still_detects_edits():
    ledger = {"ev_1": {"url": "a", "value": "1"}}
    root = seal_ledger(ledger)
    ledger["ev_2"] = {"url": "b", "value": "2"}  # merged finding evidence
    assert not verify_ledger(ledger, root).ok
    root = seal_new_entries(ledger)
    assert verify_ledger(ledger, root).ok
    ledger["ev_1"]["value"] = "changed"
    assert verify_ledger(ledger, seal_new_entries(ledger)).tampered == ["ev_1"]


def test_key_spend_limit_detection():
    limit = SimpleNamespace(status_code=403, error='{"error":{"message":"Key limit exceeded (total limit)."}}', raw_content="")
    model_gone = SimpleNamespace(status_code=404, error="no provider serves this model anymore", raw_content="")
    other_403 = SimpleNamespace(status_code=403, error="forbidden region", raw_content="")
    assert _is_key_spend_limit(limit)
    assert not _is_key_spend_limit(model_gone)
    assert not _is_key_spend_limit(other_403)


def test_preflight_skips_url_check_without_crawl_data():
    f = _finding("F1", "Title too short", URL, rec=f"Rewrite the title on {SITE}/.")
    res = finding_ai.preflight_fix(f, [], {"example-agency.com"}, set())
    assert not res["problems"]
