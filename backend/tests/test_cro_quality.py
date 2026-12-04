"""Code-enforced rules of the CRO intelligence layer and the finding quality gate."""
from app.domain.enums import Severity
from app.domain.models import PageEvidence
from app.orchestration.cro_intelligence import (
    build_journey,
    form_analysis,
    interaction_reliability,
    scrub_cro,
    validate_page,
)
from app.orchestration.finding_quality import apply_quality_gate, evaluate

B = "https://acme.example"


def _page():
    return PageEvidence(url=B, title="Acme", h1=["Data pipelines for retailers"],
                        body_text="Acme builds data pipelines for retailers. Rated 4.9 by Northwind Stores. Book a discovery call.")


def test_scrub_removes_predictions_revenue_loss_and_accessibility_as_conversion_loss():
    t = ("Missing labels on WCAG 2.2 fields suppress lead generation. This CTA is losing revenue. "
         "A new CTA will increase conversions. Expect a 25% lift. Label the email field.")
    out = scrub_cro(t, analytics_measured=False, removed=[])
    assert out == "Label the email field."


def test_timeouts_are_not_tests_and_forms_need_submission():
    ci = {"transcripts": {B: [{"viewport": "desktop", "action": "error", "outcome": "TimeoutError"}]},
          "forms": [{"form_id": "f1", "page_url": B, "purpose": "contact", "submits": "NOT_TESTED", "operable": None}]}
    ir = interaction_reliability(ci)
    assert ir["verdict"] == "not_tested" and ir["pages_exercised"] == [] and "TimeoutError" in ir["note"]
    fa = form_analysis(ci, {})
    assert fa["tested"] == 0
    j = build_journey([], fa, ir, {}, ci)
    st = {s["key"]: s for s in j["stages"]}
    assert st["enquiry_form"]["state"] == "not_tested" and st["confirmation"]["state"] == "not_tested"
    assert any("not evidence that it works" in e for e in st["enquiry_form"]["evidence"])


def test_page_validation_drops_invented_proof_and_generic_cta():
    raw = {"value_proposition": {"verdict": "clear", "quote": "Invented headline"},
           "trust": {"verdict": "strong", "proof": [{"type": "testimonial", "quote": "Best agency ever"},
                                                    {"type": "named_client", "quote": "Rated 4.9 by Northwind Stores"}]},
           "cta": {"primary_cta": "Book a discovery call", "verdict": "unclear", "recommended_text": "Get started", "why_for_this_buyer": ""},
           "objections": [{"concern": "pricing", "addressed": "yes", "quote": "From $99"}],
           "journey": {"trust": {"state": "works"}},
           "experiments": [{"hypothesis": "h", "evidence_quote": "not on page", "change": "c", "primary_metric": "enquiries"}]}
    out = validate_page(raw, _page(), False, [])
    assert out["value_proposition"]["verdict"] == "vague"
    assert [p["quote"] for p in out["trust"]["proof"]] == ["Rated 4.9 by Northwind Stores"]
    assert out["cta"]["recommended_text"] == "" and out["cta"]["recommendation_withheld"]
    assert out["objections"][0]["addressed"] == "no"
    assert out["experiments"] == []


class _F:
    def __init__(self, fid, sev="HIGH", sa=None, rule_id="R1", evidence=("e",)):
        self.finding_id, self.severity, self.rule_id = fid, Severity(sev), rule_id
        self.structured_analysis, self.evidence = sa or {}, list(evidence)
        self.title, self.fix_verification, self.quality_gate = "Contact form fields have no labels", None, None


def _sa(**kw):
    base = {"version": "finding_analysis.v2", "problem": "Contact form fields have no labels",
            "root_cause": "The shared form template renders placeholders instead of label elements",
            "business_context": "The contact page is where IT buyers request a security audit.",
            "recommendation": "Add a visible <label for> to each of the five contact-form inputs in the shared template.",
            "implementation": {"steps": ["Edit the template"]},
            "verification": {"retest": "Re-crawl the contact page and inspect the rendered DOM for label elements."},
            "limitations": "Submission was not tested.", "confidence": {"explanation": "Observed in HTML."}}
    base.update(kw)
    return base


def test_quality_outcomes():
    tokens = {"security", "audit", "buyers"}
    ok = evaluate(_F("A", sa=_sa()), others_recs={}, brief_tokens=tokens)
    assert ok["outcome"] == "APPROVED" and ok["verification_method"].startswith("Re-run detector")
    symptom = evaluate(_F("B", sa=_sa(root_cause="Contact form fields have no labels")), others_recs={}, brief_tokens=tokens)
    assert symptom["outcome"] == "NEEDS_REVISION" and "root_cause" in symptom["failed"]
    ai_verify = evaluate(_F("C", sa=_sa(verification={"retest": "Ask the AI to confirm the fix."})), others_recs={}, brief_tokens=tokens)
    assert "verification" in ai_verify["failed"]
    no_ev = evaluate(_F("D", sa=_sa(), evidence=()), others_recs={}, brief_tokens=tokens)
    assert no_ev["outcome"] == "INSUFFICIENT_EVIDENCE"
    fp = evaluate(_F("E", sa=_sa(critique={"detection_verdict": "likely_false_positive", "detection_reasoning": "Labels exist."})),
                  others_recs={}, brief_tokens=tokens)
    assert fp["outcome"] == "REJECTED"


def test_doubtful_detection_is_downgraded_and_duplicates_flagged():
    a = _F("A", sev="HIGH", sa=_sa(critique={"detection_verdict": "doubtful", "detection_reasoning": "May be hidden."}))
    b = _F("B", sev="MEDIUM", sa=_sa())
    c = _F("C", sev="LOW", sa=_sa())
    counts = apply_quality_gate([a, b, c], {"audience": "IT buyers", "offerings": ["security audit"]})
    assert a.quality_gate["outcome"] == "MANUAL_REVIEW_REQUIRED" and a.severity == Severity.MEDIUM
    assert a.quality_gate["severity_before"] == "HIGH"
    assert c.quality_gate["duplicate_of"] in ("A", "B") and c.quality_gate["outcome"] == "NEEDS_REVISION"
    assert sum(counts.values()) == 3
