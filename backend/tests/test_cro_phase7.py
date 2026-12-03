"""CRO Phase 7 / plan §6: conversion routes, four-state forms (CRO-01), interactive browser
tests, axe-core accessibility, evidence levels, funnel, findings and scoring."""
import asyncio
import functools
import http.server
import os
import threading

import pytest

from app.cro.conversion_intelligence import EVIDENCE_LEVELS, build_conversion_intelligence, build_funnel, conversion_findings
from app.cro.conversion_lab import (
    AXE_PATH,
    PageLabResult,
    _load_axe,
    classify_action,
    discover,
    static_page_result,
)
from app.domain.canonical.ownership import classify_pillars
from app.domain.models import PageEvidence
from app.domain.scoring.canonical_scorecard import PILLAR_CAPABILITY_WEIGHTS, CanonicalScorecardEngine

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "cro_site")


def _html():
    return open(os.path.join(FIXTURE, "index.html")).read()


# --- static discovery ----------------------------------------------------------------

def test_action_classification_covers_channels():
    assert classify_action("Call us", "tel:+1415") == "phone"
    assert classify_action("Email", "mailto:a@b.co") == "email"
    assert classify_action("Chat", "https://wa.me/1415") == "whatsapp"
    assert classify_action("Book a demo") == "demo_request"
    assert classify_action("Get a quote") == "quote_request"
    assert classify_action("Schedule a call") == "consultation_booking"
    assert classify_action("Subscribe") == "newsletter"
    assert classify_action("Download the guide") == "download"
    assert classify_action("Read our blog") is None


def test_static_discovery_classifies_forms_and_tags():
    actions, forms, analytics = discover(_html(), "https://acme.test/")
    kinds = {a.action_type for a in actions}
    assert {"demo_request", "quote_request", "phone", "email", "whatsapp", "contact", "newsletter"} <= kinds
    by_id = {f.form_id: f for f in forms}
    assert by_id["contact"].purpose == "contact" and by_id["news"].purpose == "newsletter"
    assert "email" in by_id["contact"].unlabeled_fields
    assert "email" in by_id["contact"].generic_text_inputs_for_typed_data
    assert analytics == ["Google Analytics 4"]


def test_static_result_leaves_browser_dimensions_unmeasured():
    page = PageEvidence(url="https://acme.test/", title="Acme Robotics", h1=["Industrial robot arms"])
    res = static_page_result(_html(), page, {"https://acme.test/missing.html": 404})
    assert res.mode == "static_dom_only"
    quote = next(a for a in res.actions if a.action_type == "quote_request")
    assert quote.checks["destination"] is False
    assert quote.checks.get("functionality") is None and quote.checks.get("discovery") is None
    assert all(f.visible is None and f.submits == "NOT_TESTED" for f in res.forms)


def test_axe_bundle_passes_integrity_check():
    assert os.path.exists(AXE_PATH)
    assert _load_axe() is not None


# --- live browser lab --------------------------------------------------------------------

def _chromium():
    try:
        from playwright.async_api import async_playwright  # noqa: F401
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _chromium(), reason="Playwright not installed")
def test_live_lab_tests_forms_ctas_keyboard_and_axe_without_sending_anything():
    from playwright.async_api import async_playwright
    from app.cro.conversion_lab import run_lab

    received = []

    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            received.append(self.path)
            self.send_response(200)
            self.end_headers()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=FIXTURE))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/index.html"

    async def go():
        async with async_playwright() as p:
            try:
                b = await p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium not available: {exc}")
            try:
                return await run_lab(b, url)
            finally:
                await b.close()

    lab = asyncio.run(go())
    srv.shutdown()

    assert lab.mode == "playwright_live"
    assert received == []  # no lead POST ever reached the server
    forms = {f.form_id: f for f in lab.forms}
    contact, news = forms["contact"], forms["news"]
    assert contact.present and contact.visible == "VISIBLE_AFTER_TRIGGER"
    assert contact.operable is False and any("email" in i for i in contact.operable_issues)
    assert contact.submits == "REQUEST_BLOCKED_BY_AUDIT"
    assert news.visible == "VISIBLE" and news.submits == "NO_RESPONSE"
    acts = {a.label: a for a in lab.actions}
    assert acts["Get started"].click_outcome == "no_observable_effect"
    assert acts["Get a quote"].destination_status == 404
    assert acts["Contact us"].click_outcome == "opened_dialog"
    assert lab.keyboard["skip_link"] is True and lab.keyboard["skip_link_target_exists"] is True
    assert lab.mobile_menu["opens"] is True
    assert lab.modals["escape_closes"] is False
    assert lab.accessibility.status == "RUN"
    rules = {v["rule"] for v in lab.accessibility.violations}
    assert "color-contrast" in rules and "label" in rules
    assert lab.transcript and any(s.action == "submit_filled" for s in lab.transcript)

    ci = build_conversion_intelligence([lab], pages=[PageEvidence(url=url, title="Acme", body_text="robots")])
    ids = {i["issue_id"].split(":")[0] for i in ci["issues"]}
    assert {"form_no_response", "dead_cta", "broken_destination", "form_inoperable", "modal_escape"} <= ids
    assert ci["form_states"]["submission"]["REQUEST_BLOCKED_BY_AUDIT"] == 1
    assert ci["pages_tested_live"] == [url]


# --- aggregation, evidence levels, funnel ------------------------------------------------

def _static_ci(analytics=None):
    page = PageEvidence(url="https://acme.test/", title="Acme", h1=["Robots"], body_text="Robot arms for factories")
    res = static_page_result(_html(), page, {"https://acme.test/missing.html": 404})
    return build_conversion_intelligence([res], pages=[page], analytics=analytics)


def test_evidence_levels_are_distinct_and_no_funnel_is_invented():
    ci = _static_ci()
    assert set(ci["evidence_levels"]) == set(EVIDENCE_LEVELS)
    assert ci["funnel"]["measured_stages"] == 0
    assert ci["funnel"]["conversion_rate_pct"] is None and ci["funnel"]["revenue"] is None
    assert ci["issues_by_evidence_level"]["MEASURED_ABANDONMENT"] == 0
    assert ci["issues_by_evidence_level"]["VERIFIED_REVENUE_IMPACT"] == 0
    assert ci["pages_tested_live"] == []


def test_funnel_uses_only_measured_stages():
    f = build_funnel({"state": "MEASURED", "sessions": 10000, "events": {"form_start": 1000, "generate_lead": 300}})
    values = [s["value"] for s in f["stages"]]
    assert values == [10000, None, 1000, 300]
    assert f["conversion_rate_pct"] == 3.0 and f["form_abandonment_pct"] == 70.0
    assert f["revenue"] is None
    ci = _static_ci(analytics={"state": "MEASURED", "sessions": 10000, "events": {"form_start": 1000, "generate_lead": 300}})
    assert ci["issues_by_evidence_level"]["MEASURED_ABANDONMENT"] == 1
    assert build_funnel({"state": "NOT_CONNECTED", "sessions": 5})["stages"][0]["value"] is None


def test_findings_are_cro_owned_and_carry_evidence_level():
    ci = _static_ci()
    ci["issues"].append({"issue_id": "form_no_response:news", "evidence_level": "OBSERVED_FAILURE",
                         "title": "Form submit does nothing", "detail": "no request", "url": "https://acme.test/",
                         "category": "forms", "screenshot_path": None, "highlight_box": None, "wcag": []})
    findings = conversion_findings(ci)
    f = next(x for x in findings if x.finding_id == "cro_form_no_response")
    assert classify_pillars(f.category.value, f.title)[0] == "CRO"
    assert "evidence_level:OBSERVED_FAILURE" in f.evidence_refs


# --- scorecard -------------------------------------------------------------------------------

def test_cro_scorecard_separates_measurements():
    assert sum(PILLAR_CAPABILITY_WEIGHTS["CRO"].values()) == 100.0
    report = {"analysis_id": "cro7", "domain": "acme.test", "conversion_intelligence": _static_ci()}
    caps = {c.capability_id: c for c in CanonicalScorecardEngine.evaluate_from_report(report, force_recompute=True).pillars["CRO"].capabilities}
    assert caps["conversion_paths"].measured_score is not None
    assert caps["interactive_testing"].measured_score is None          # static only: nothing claimed
    assert caps["accessibility_automated"].measured_score is None      # axe did not run
    assert caps["funnel_analytics"].measured_score is None
    assert caps["form_intelligence"].measured_score is not None
    assert "ux_and_accessibility" not in caps


def test_claim_validator_contradicts_no_form_claim_with_lab_inventory():
    from app.verification.claim_inventory import _forms
    present, why = _forms({"conversion_intelligence": _static_ci(), "form_audit": None}, None)
    assert present is True and "contact" in why
