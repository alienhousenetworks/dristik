"""Phase 3: probe tri-state, claim-vs-measurement checks, sealed ledger, adjudication & calibration."""
import json
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

from app.crawl.probe_status import llms_status, robots_status
from app.domain.canonical import EvidenceState, publishable_findings, resolve_evidence_state
from app.domain.evidence.ledger_seal import seal_ledger, verify_ledger
from app.domain.models import CrawlManifest
from app.verification.adjudication import calibration, record_decision, review_queue
from app.verification.claim_inventory import apply_claim_inventory_checks, check_finding


# --- probe tri-state ---------------------------------------------------------

def test_failed_fetch_is_not_missing():
    assert robots_status(CrawlManifest(robots_txt_status="NOT_MEASURED")) == "NOT_MEASURED"
    assert robots_status(CrawlManifest(robots_txt_status="MISSING")) == "MISSING"
    # Legacy manifests (no explicit status) keep the old boolean semantics for robots.txt …
    assert robots_status(CrawlManifest(robots_txt_found=False)) == "MISSING"
    # … but llms.txt was never fetched before, so legacy means NOT_MEASURED, not missing.
    assert llms_status(CrawlManifest()) == "NOT_MEASURED"


# --- claim vs measurement ----------------------------------------------------

def _report(**kw):
    base = dict(
        analysis_id="run3",
        crawl_manifest=CrawlManifest(
            pages=[], robots_txt_status="PRESENT", llms_txt_status="MISSING",
        ),
        evidence_ledger={"ev1": {}},
        form_audit={"total_forms_detected": 2, "forms": [
            {"form_id": "contact-form", "page_url": "https://x.com/", "input_count": 5,
             "input_types": ["text", "email", "textarea"], "submit_button_text": "SEND MESSAGE"}]},
        findings=[
            {"finding_id": "cro1", "title": "No lead capture, registration, contact or quote request form was observed",
             "severity": "HIGH", "category": "UX_CONVERSION", "evidence_refs": ["ev1"], "agent_id": "cro.form_friction.v3"},
            {"finding_id": "seo5", "title": "robots.txt was not found at the domain root.", "severity": "MEDIUM",
             "category": "TECHNICAL_SEO", "evidence_refs": ["ev1"], "agent_id": "seo.crawl.v3"},
            {"finding_id": "geo5", "title": "Domain does not serve an /llms.txt or /llms-full.txt directive", "severity": "MEDIUM",
             "category": "GEO", "evidence_refs": ["ev1"], "agent_id": "geo.structure.v3"},
            {"finding_id": "seo1", "title": "Homepage H1 is vague", "severity": "HIGH",
             "category": "ON_PAGE_SEO", "evidence_refs": ["ev1"], "agent_id": "seo.onpage.v3"},
        ],
    )
    base.update(kw)
    return N(**base)


def test_claims_contradicted_or_verified_by_measurement():
    rep = _report()
    summary = apply_claim_inventory_checks(rep)
    by = {f["finding_id"]: f for f in rep.findings}
    known = {"ev1"}
    # CRO-01 pattern: forms exist -> contradicted and withheld
    assert resolve_evidence_state(by["cro1"], known) == EvidenceState.CONTRADICTED
    # robots.txt returned 2xx -> "not found" contradicted
    assert resolve_evidence_state(by["seo5"], known) == EvidenceState.CONTRADICTED
    # llms.txt returned 404 -> absence corroborated by code -> VERIFIED
    assert resolve_evidence_state(by["geo5"], known) == EvidenceState.VERIFIED
    # no absence claim -> untouched
    assert resolve_evidence_state(by["seo1"], known) == EvidenceState.OBSERVED
    assert {c["finding_id"] for c in summary["contradicted"]} == {"cro1", "seo5"}
    assert [p.finding_id for p in publishable_findings(rep)] == ["seo1", "geo5"]


def test_unmeasured_inventory_leaves_claim_unchecked():
    rep = _report(crawl_manifest=CrawlManifest(pages=[]))  # llms not measured
    c = check_finding(rep.findings[2], rep)
    assert c.outcome == "UNCHECKED"


def test_vague_h1_is_not_an_absence_claim():
    f = {"finding_id": "h", "title": "Missing H1 clarity: H1 is vague and generic", "affected_urls": ["https://x.com/"]}
    assert check_finding(f, _report()) is None or check_finding(f, _report()).outcome == "UNCHECKED"


# --- sealed ledger -----------------------------------------------------------

def test_ledger_seal_survives_roundtrip_and_detects_tampering():
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    ledger = {
        "ev1": {"id": "ev1", "text": "H1 BEYOND IMAGINATION", "value": ("a", 1), "captured_at": now.isoformat()},
        "ev2": {"id": "ev2", "text": "old", "captured_at": (now - timedelta(days=90)).isoformat()},
    }
    root = seal_ledger(ledger)
    reloaded = json.loads(json.dumps(ledger, default=str))  # persistence round-trip (tuple -> list)
    v = verify_ledger(reloaded, root, now=now)
    assert v.ok and v.tampered == [] and v.stale == ["ev2"]
    reloaded["ev1"]["text"] = "edited after sealing"
    v2 = verify_ledger(reloaded, root, now=now)
    assert not v2.ok and v2.tampered == ["ev1"]
    del reloaded["ev2"]
    assert verify_ledger(reloaded, root, now=now).root_matches is False


# --- adjudication & calibration ---------------------------------------------

def test_review_queue_and_decisions():
    rep = _report()
    apply_claim_inventory_checks(rep)
    q = {i.finding_id: i for i in review_queue(rep)}
    assert q["cro1"].evidence_state == "CONTRADICTED"
    assert "single source" in q["seo1"].reason  # unverified HIGH

    record_decision(rep, "seo1", "CONFIRM", reviewer="usr_1", note="Checked the live homepage H1.")
    assert resolve_evidence_state(rep.findings[3], {"ev1"}) == EvidenceState.VERIFIED
    assert "seo1" not in {i.finding_id for i in review_queue(rep)}

    record_decision(rep, "geo5", "REJECT", reviewer="usr_1", note="Client serves llms.txt behind CDN rule.")
    assert "geo5" not in [p.finding_id for p in publishable_findings(rep)]
    assert len(rep.quality_gate_results["adjudications"]) == 2


def test_calibration_measures_agent_precision():
    rep = _report()
    rep.quality_gate_results = {"claim_inventory_check": apply_claim_inventory_checks(rep)}
    record_decision(rep, "seo1", "CONFIRM", reviewer="u", note="Confirmed on live page.")
    cal = calibration([rep])
    assert cal["cro.form_friction.v3"]["precision"] == 0.0      # its absence claim was contradicted
    assert cal["geo.structure.v3"]["precision"] == 1.0
    assert cal["seo.onpage.v3"]["confirmed"] == 1
    assert cal["seo.onpage.v3"]["sufficient_sample"] is False


# --- follow-ups found while completing Phase 3 -------------------------------

def test_explicit_llms_flag_is_a_measurement_but_unset_is_not():
    assert llms_status(CrawlManifest(llms_txt_found=False)) == "MISSING"
    assert llms_status(CrawlManifest(llms_txt_found=True)) == "PRESENT"
    assert llms_status(CrawlManifest()) == "NOT_MEASURED"


def test_no_img_markup_with_css_backgrounds_is_contradicted():
    page = N(url="https://x.com/", visual_assets={"img": 0, "css_background": 4, "svg": 2})
    rep = _report(crawl_manifest=N(pages=[page]))
    f = {"finding_id": "seo8", "title": "No image elements, alt attributes, image sources, width/height attributes"}
    assert check_finding(f, rep).outcome == "CONTRADICTED"


def test_page_with_no_visuals_is_not_an_image_defect():
    page = N(url="https://x.com/", visual_assets={"img": 0, "css_background": 0, "svg": 0})
    rep = _report(crawl_manifest=N(pages=[page]), findings=[
        {"finding_id": "seo8", "title": "No image elements found", "severity": "MEDIUM", "evidence_refs": ["ev1"]}])
    apply_claim_inventory_checks(rep)
    assert resolve_evidence_state(rep.findings[0], {"ev1"}) == EvidenceState.UNMEASURED


def test_dom_counts_every_kind_of_visual():
    from bs4 import BeautifulSoup
    from app.crawl.analyzers.dom import analyze_dom_structure
    from app.evidence.store import EvidenceStore

    html = ('<html><body><div style="background-image:url(a.jpg)"></div><svg></svg>'
            '<img data-src="b.jpg"><picture><img src="c.jpg"></picture></body></html>')
    va = analyze_dom_structure(BeautifulSoup(html, "html.parser"), "https://x.com/", EvidenceStore("t"))["visual_assets"]
    assert va == {"img": 2, "picture": 1, "svg": 1, "css_background": 1, "lazy_placeholder": 1}


def test_hsts_recommendations_never_include_subdomains_by_default():
    from pathlib import Path
    from app.remediation.hsts_policy import HSTS_SAFE_VALUE

    assert "includeSubDomains" not in HSTS_SAFE_VALUE
    offenders = []
    for p in Path("app").rglob("*.py"):
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            # A recommended header VALUE ("max-age=...; includeSubDomains"), not prose about it.
            if re.search(r"max-age=\d+;\s*includeSubDomains", line) and "only after" not in line:
                offenders.append(f"{p}: {line.strip()[:90]}")
    assert offenders == [], offenders


def test_ttfb_only_performance_is_partial_not_core_web_vitals():
    from app.domain.scoring.canonical_scorecard import CanonicalScorecardEngine

    rep = N(analysis_id="r", domain="x.com", scores=N(category_scores={"PERFORMANCE": {"score": 70.0}}),
            crawl_manifest=N(pages=[N(url="https://x.com/", ttfb_ms=600.0)], total_pages_discovered=1))
    caps = {c.capability_id: c for c in CanonicalScorecardEngine.evaluate_from_report(rep, force_recompute=True).pillars["SEO"].capabilities}
    assert caps["performance"].status == "PARTIAL"
    assert "not measured" in caps["performance"].note


def test_text_extraction_keeps_a_full_three_credit_page():
    from app.crawl.analyzers.visible import CONTENT_CHAR_LIMIT
    from app.domain.commercial.enterprise_packs import PAGE_CAP_POLICY

    assert CONTENT_CHAR_LIMIT >= PAGE_CAP_POLICY.max_words_analyzed * 12
