"""CRO conversion-experience intelligence (auditor-level).

Question: what is stopping the right visitor from taking the desired business action?

Analyses (each kept separate; no combined conversion score):
  value_proposition, audience_clarity, cta, trust, offer_positioning, objections   (AI, per key page, quoted)
  form_friction            (code: fields, required, labels, autofill; AI: are the fields necessary)
  interaction_reliability  (code: browser transcripts, clicks, console/network errors; timeouts = not tested)
  mobile_conversion        (code: mobile viewport results and whether the mobile path was actually exercised)
  navigation_friction      (code: contact routes, services in sitewide navigation, mobile menu)
  journey                  six stages (landing, service evaluation, trust, CTA, enquiry form, confirmation);
                           stages 1-4 judged by AI with quotes, stages 5-6 only from real browser tests
  visual                   from rendered layout data (above-the-fold CTAs, navigation, sticky triggers per
                           viewport); a screenshot review is reported as not run when no screenshots exist
  experiments              hypotheses tied to an observed, quoted issue, with a metric and guardrail;
                           no predicted lift

Code rules:
  - Every quote must appear on the page it is attributed to; otherwise it is dropped.
  - A form is "tested" only when the browser actually interacted with it; a present button or form is never
    evidence of a working conversion path.
  - A browser run that ended in an error counts as not tested, not as tested.
  - Conversion-rate predictions, lift percentages and revenue-loss claims are removed unless analytics measured
    the funnel; accessibility issues are never presented as proof of conversion loss.
  - A CTA recommendation must name the offer and journey stage it serves; generic CTA text alone is rejected.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from app.orchestration.finding_ai import _call, _get, clean_text, norm_url
from app.orchestration.seo_intelligence import _LEGAL_PATH, _norm_text, _page_text_corpus, page_digest, quote_in_page

logger = logging.getLogger(__name__)

CRO_INTEL_VERSION = "cro_intelligence.v1"
MAX_PAGES = 6
MAX_CONCURRENT = 3
CALL_MAX_TOKENS = 6000

JOURNEY_STAGES = (
    ("landing", "Landing page", "Does the visitor understand the service and its value?"),
    ("service_evaluation", "Service evaluation", "Does the page explain the solution, process, outcomes and proof?"),
    ("trust", "Trust evaluation", "Are there credible examples, customer evidence and company credentials?"),
    ("cta", "Call to action", "Is there a clear reason and opportunity to contact the business?"),
    ("enquiry_form", "Enquiry form", "Does the form load, accept input, validate and submit correctly?"),
    ("confirmation", "Confirmation", "Does the visitor receive a clear confirmation and next step?"),
)
STAGE_STATES = ("works", "weak", "broken", "not_tested")

_GENERIC_CTA = {"learn more", "get started", "contact us", "click here", "submit", "read more", "send", "start now",
                "find out more", "discover more", "sign up", "book now", "get in touch"}

_LIFT_RE = re.compile(
    r"(?:[^.!?]|[.!?](?=\S))*(\b\d+(?:\.\d+)?\s?(?:%|x\b|percent)(?:[^.!?]|[.!?](?=\S))*\b(lift|increas\w*|uplift|improv\w*|boost\w*|higher|more)\b|"
    r"\b(lift|uplift|increas|boost|improv|rais|doubl|grow)\w*\s+(?:the\s+|your\s+)?(?:conversion rates?|conversions|leads|enquiries|"
    r"inquiries|sales|revenue|sign-?ups)\s+by\b|"
    r"\bwill\s+(?:likely\s+)?(?:increase|boost|double|improve|lift|raise)\s+(?:the\s+|your\s+)?(?:conversion rates?|conversions|leads|"
    r"enquiries|sales|revenue))(?:[^.!?]|[.!?](?=\S))*[.!?]?",
    re.I,
)
_REVENUE_LOSS_RE = re.compile(
    r"(?:[^.!?]|[.!?](?=\S))*\b(los(?:e|es|ing)|lost|cost(?:s|ing)?|leak(?:s|ing)?|suppress(?:es|ing)?|bleed(?:s|ing)?)\b(?:[^.!?]|[.!?](?=\S))*"
    r"\b(revenue|sales|leads|customers|conversions|deals|buyers)\b(?:[^.!?]|[.!?](?=\S))*[.!?]?",
    re.I,
)
_A11Y_CONV_RE = re.compile(
    r"(?:[^.!?]|[.!?](?=\S))*\b(wcag|accessib\w*|alt text|aria|label(?:s|led)?|contrast|screen reader)\b(?:[^.!?]|[.!?](?=\S))*"
    r"\b(conversions?|revenue|leads?|lead generation|enquir\w+|sales|abandon\w*|drop[- ]off)\b(?:[^.!?]|[.!?](?=\S))*[.!?]?",
    re.I,
)


def _txt(v: Any, n: int = 500) -> str:
    return clean_text(v)[:n] if v else ""


def _path(url: str) -> str:
    return urlparse(str(url or "")).path or "/"


def _enum(v: Any, allowed: Sequence[str], default: str) -> str:
    s = str(v or "").strip().lower().replace(" ", "_")
    return s if s in allowed else default


def scrub_cro(text: str, *, analytics_measured: bool, removed: List[str]) -> str:
    """Remove lift predictions, unmeasured revenue-loss claims and accessibility-as-conversion-loss claims."""
    if not text:
        return ""
    out = str(text)
    patterns = [_LIFT_RE, _A11Y_CONV_RE]
    if not analytics_measured:
        patterns.append(_REVENUE_LOSS_RE)
    for rx in patterns:
        for m in list(rx.finditer(out)):
            frag = m.group(0).strip()
            if frag:
                removed.append(frag[:160])
                out = out.replace(m.group(0), " ")
    return re.sub(r"\s{2,}", " ", out).strip()


# ---------------------------------------------------------------------------
# Deterministic layers
# ---------------------------------------------------------------------------

def _transcripts(ci: Any) -> Dict[str, List[Dict[str, Any]]]:
    return {str(k): list(v or []) for k, v in (_get(ci, "transcripts") or {}).items()}


def browser_runs(ci: Any) -> List[Dict[str, Any]]:
    """Per page and viewport: did the live browser actually exercise the page?"""
    rows = []
    for url, events in _transcripts(ci).items():
        by_vp: Dict[str, List[Dict[str, Any]]] = {}
        for e in events:
            by_vp.setdefault(str(e.get("viewport") or "desktop"), []).append(e)
        for vp, evs in by_vp.items():
            errors = [e for e in evs if e.get("action") == "error"]
            ok = [e for e in evs if e.get("action") != "error"]
            rows.append({"url": url, "viewport": vp, "tested": bool(ok),
                         "steps": [f"{e.get('action')}: {e.get('outcome')}" for e in ok][:6],
                         "error": str(errors[0].get("outcome")) if errors and not ok else ""})
    return rows


def interaction_reliability(ci: Any) -> Dict[str, Any]:
    runs = browser_runs(ci)
    tested = [r for r in runs if r["tested"]]
    failed = [r for r in runs if not r["tested"]]
    actions = list(_get(ci, "actions") or [])
    clicked = [a for a in actions if (a.get("checks") or {}).get("functionality") is not None]
    broken = [a for a in clicked if (a.get("checks") or {}).get("functionality") is False]
    bad_dest = [a for a in actions if isinstance(a.get("destination_status"), int) and a["destination_status"] >= 400]
    # Requests the audit itself blocked (analytics, ads) are not site faults.
    net = []
    for url, fails in (_get(ci, "network_failures") or {}).items():
        for f in fails or []:
            reason = str((f or {}).get("reason") or "")
            if "BLOCKED_BY_CLIENT" in reason or "blocked by audit" in reason.lower():
                continue
            net.append({"page": url, "request": str((f or {}).get("url") or "")[:120], "reason": reason})
    cons = []
    for url, errs in (_get(ci, "console_errors") or {}).items():
        for e in errs or []:
            if "ERR_BLOCKED_BY_CLIENT" in str(e):
                continue
            cons.append({"page": url, "error": str(e)[:160]})
    if not runs:
        verdict = "not_tested"
    elif not tested:
        verdict = "not_tested"
    elif broken or bad_dest:
        verdict = "broken"
    elif cons or net:
        verdict = "weak"
    else:
        verdict = "works"
    note = ("No browser interaction completed: " + "; ".join(f"{_path(r['url'])} ({r['viewport']}): {r['error']}" for r in failed[:4])
            if runs and not tested else "")
    return {"verdict": verdict, "browser_runs": runs, "pages_exercised": sorted({_path(r["url"]) for r in tested}),
            "pages_failed": sorted({_path(r["url"]) for r in failed if r["url"] not in {t["url"] for t in tested}}),
            "controls_clicked": len(clicked), "controls_broken": [{"label": a.get("label"), "page": _path(a.get("page_url"))} for a in broken[:8]],
            "links_to_error_pages": [{"label": a.get("label"), "page": _path(a.get("page_url")), "status": a.get("destination_status")} for a in bad_dest[:8]],
            "console_errors": cons[:8], "network_failures": net[:8], "note": note,
            "scope_note": "Only interactions the browser actually performed are counted. A button or link that exists "
                          "but was not clicked is not evidence that it works."}


def _as_dict(item: Any) -> Dict[str, Any]:
    """Form records arrive as dicts or as pydantic models (FormAuditItem); read both the same way."""
    if isinstance(item, dict):
        return item
    if hasattr(item, "model_dump"):
        return item.model_dump()
    return dict(getattr(item, "__dict__", {}) or {})


def form_analysis(ci: Any, cro: Any) -> Dict[str, Any]:
    static = {}
    for f in (_get(_get(cro, "form_friction"), "forms") or []):
        f = _as_dict(f)
        static[(_path(f.get("page_url")), f.get("form_id"))] = f
    forms = []
    seen_ids = Counter()
    for f in (_as_dict(x) for x in (_get(ci, "forms") or [])):
        if f.get("purpose") in ("search", "login"):
            continue
        key = (_path(f.get("page_url")), f.get("form_id"))
        st = static.get(key) or {}
        seen_ids[f.get("form_id")] += 1
        submits = str(f.get("submits") or "NOT_TESTED")
        forms.append({
            "page": key[0], "form_id": f.get("form_id"), "purpose": f.get("purpose"),
            "fields": f.get("fields") if isinstance(f.get("fields"), int) else st.get("input_count"),
            "required": f.get("required") if isinstance(f.get("required"), int) else st.get("required_fields_count"),
            "unlabeled": f.get("unlabeled_fields") or [],
            "missing_autocomplete": f.get("missing_autocomplete") or [],
            "visible": f.get("visible"), "operable": f.get("operable"),
            "submits": submits,
            "tested": submits not in ("NOT_TESTED", "", "None") or f.get("operable") not in (None, "NOT_TESTED"),
            "detail": _txt(f.get("submission_detail"), 200),
            "submit_label": st.get("submit_button_text"),
            "privacy_notice": f.get("privacy_notice") if f.get("privacy_notice") is not None else st.get("privacy_notice_present"),
        })
    shared = [fid for fid, n in seen_ids.items() if n > 2]
    return {
        "forms": forms,
        "tested": sum(1 for f in forms if f["tested"]),
        "shared_templates": shared,
        "note": ("Forms are listed as tested only when the browser filled and submitted them. Missing labels and "
                 "autocomplete are usability and accessibility defects; they are not proof that visitors abandoned the form."),
    }


def mobile_conversion(visual_ux: Any, ci: Any) -> Dict[str, Any]:
    vps = _get(visual_ux, "viewports") or {}
    rows = []
    for name, v in vps.items():
        atf = _get(v, "above_the_fold") or {}
        rows.append({"viewport": name, "width": _get(v, "width"), "cta_above_fold": _get(atf, "cta_count"),
                     "sticky_cta": _get(atf, "sticky_cta"), "navigation": _get(atf, "navigation_state"),
                     "defects": list(_get(v, "detected_defects") or [])})
    mobile_runs = [r for r in browser_runs(ci) if r["viewport"] in ("mobile", "small_mobile") and r["tested"]]
    mobile_rows = [r for r in rows if "mobile" in str(r["viewport"])]
    defects = sorted({d for r in mobile_rows for d in r["defects"]})
    path_tested = any("submit" in " ".join(r["steps"]).lower() or "fill" in " ".join(r["steps"]).lower() for r in mobile_runs)
    return {
        "viewports": rows,
        "mobile_defects": defects,
        "mobile_pages_exercised": sorted({_path(r["url"]) for r in mobile_runs}),
        "full_path_tested": path_tested,
        "verdict": ("broken" if any("toggle" in d.lower() or "navigation" in d.lower() for d in defects)
                    else "weak" if defects else ("works" if path_tested else "not_tested")),
        "note": ("The full mobile path (landing to submitted enquiry) was " + ("exercised." if path_tested else
                 "not exercised end to end in a browser; layout defects below come from rendered viewports.")),
    }


def navigation_friction(pages: Sequence[Any], ci: Any, seo_intel: Any, mobile: Dict[str, Any]) -> Dict[str, Any]:
    routes = _get(ci, "routes") or {}
    contact_pages = len(set((routes.get("contact") or {}).get("pages") or []))
    nodes = list(((_get(seo_intel, "link_graph") or {}).get("nodes")) or [])
    services = [n for n in nodes if re.search(r"/(services?|solutions?|products?)/", str(n.get("url", "")) + "/")]
    in_nav = [n for n in services if n.get("in_sitewide_navigation")]
    issues = []
    if services and len(in_nav) < len(services):
        issues.append(f"{len(services) - len(in_nav)} of {len(services)} service pages are not in the sitewide navigation.")
    if any("toggle" in d.lower() for d in mobile.get("mobile_defects") or []):
        issues.append("No mobile navigation toggle was detected, so mobile visitors may not reach service or contact pages.")
    if not contact_pages:
        issues.append("No contact route was found on the crawled pages.")
    return {"contact_route_pages": contact_pages, "pages_crawled": len(pages), "service_pages": len(services),
            "service_pages_in_navigation": len(in_nav) if nodes else None, "issues": issues,
            "verdict": "broken" if (not contact_pages or any("toggle" in i for i in issues)) else ("weak" if issues else "works")}


def visual_assessment(visual_ux: Any) -> Dict[str, Any]:
    vps = _get(visual_ux, "viewports") or {}
    shots = [v for v in vps.values() if _get(v, "screenshot_url") or _get(v, "screenshot_path")]
    rows = []
    for name, v in vps.items():
        atf = _get(v, "above_the_fold") or {}
        rows.append({"viewport": name, "cta_above_fold": _get(atf, "cta_count"), "sticky_cta": _get(atf, "sticky_cta"),
                     "navigation": _get(atf, "navigation_state"), "defects": list(_get(v, "detected_defects") or [])})
    return {
        "source": "rendered layout data",
        "screenshot_review": "not_run",
        "screenshot_note": ("No viewport screenshots were stored for this run, so hierarchy, text density, visual "
                            "distractions and trust-signal placement were not judged visually." if not shots else
                            "Screenshots exist but no vision model is configured; layout data is used instead."),
        "viewports": rows,
    }


# ---------------------------------------------------------------------------
# AI layer
# ---------------------------------------------------------------------------

PAGE_SCHEMA = (
    '{"page_role":"string (what this page must achieve in the enquiry journey)",'
    '"value_proposition":{"verdict":"clear|vague|missing","quote":"string (verbatim)","reasoning":"string"},'
    '"audience":{"verdict":"clear|implied|missing","who":"string","quote":"string (verbatim)","reasoning":"string"},'
    '"cta":{"primary_cta":"string (verbatim CTA text, or empty)","verdict":"appropriate|unclear|mismatched|missing",'
    '"reasoning":"string (consider the offer and where this visitor is in the journey)",'
    '"recommended_text":"string (empty if appropriate)","why_for_this_buyer":"string (the offer and journey stage it serves)"},'
    '"trust":{"verdict":"strong|some|none","proof":[{"type":"testimonial|case_study|named_client|certification|metric|team|process|other",'
    '"quote":"string (verbatim)"}],"missing":["string"]},'
    '"offer_positioning":{"verdict":"differentiated|generic","quote":"string (verbatim)","reasoning":"string"},'
    '"objections":[{"concern":"pricing|risk|implementation|timeline|support|fit|security|other","addressed":"yes|partly|no",'
    '"quote":"string (verbatim; empty if not addressed)","note":"string"}],'
    '"form_fields":{"verdict":"appropriate|too_many|unclear|no_form","reasoning":"string","unnecessary":["string"]},'
    '"journey":{"landing":{"state":"works|weak|broken","reasoning":"string","quote":"string"},'
    '"service_evaluation":{"state":"works|weak|broken","explains":{"solution":true,"process":true,"outcomes":true,"proof":true},'
    '"reasoning":"string","quote":"string"},'
    '"trust":{"state":"works|weak|broken","reasoning":"string"},'
    '"cta":{"state":"works|weak|broken","reasoning":"string","quote":"string"}},'
    '"experiments":[{"hypothesis":"string","observed_issue":"string","evidence_quote":"string (verbatim)",'
    '"change":"string","primary_metric":"string","guardrail":"string","needs":"string (traffic/analytics required)"}],'
    '"limitations":"string"}'
)

_CRO_RULES = (
    "AUDITOR RULES (hard):\n"
    "- Judge for the RIGHT visitor of this page (use the business brief and page role). A careers page serves job "
    "seekers, not buyers.\n"
    "- Every quote is copied verbatim from the page digest; unverifiable quotes are discarded.\n"
    "- Trust: list only proof that is on the page (quote it). Do not assume testimonials, clients or certifications.\n"
    "- CTA: judge whether the next action fits the offer and the visitor's stage. Never recommend generic text "
    "('Learn more', 'Get started', 'Contact us') without saying which offer and stage it serves.\n"
    "- You have NOT seen the form work. Judge only whether its fields are necessary; never say it works or fails.\n"
    "- No predicted conversion lift, percentages or revenue effects. No claim that an element is losing revenue: "
    "no analytics were measured. Accessibility defects are not proof of lost conversions.\n"
    "- Experiments: each must come from an observed issue with a verbatim quote, a primary metric and a guardrail. "
    "Do not predict the result.\n"
    "- Never invent business facts, prices, clients or certifications.\n"
)


def _key_pages(pages: Sequence[Any], website_url: str) -> List[Any]:
    home = norm_url(website_url)

    def prio(p: Any) -> Tuple[int, int]:
        u = norm_url(_get(p, "url"))
        path = _path(_get(p, "url")).lower()
        if u == home:
            return (0, 0)
        if re.search(r"/(services?|solutions?|products?)/", path + "/"):
            return (1, len(u))
        if re.search(r"contact|about|pricing|quote", path):
            return (2, len(u))
        return (9, len(u))

    ok = [p for p in pages if not _LEGAL_PATH.search(str(_get(p, "url") or "")) and int(_get(p, "status_code") or 200) < 400
          and (str(_get(p, "body_text") or "").strip() or _get(p, "sections"))]
    ranked = sorted(ok, key=prio)
    return [p for p in ranked if prio(p)[0] < 9][:MAX_PAGES]


def validate_page(raw: Dict[str, Any], page: Any, analytics_measured: bool, removed: List[str]) -> Dict[str, Any]:
    corpus = _page_text_corpus(page)
    dropped = 0

    def q(v: Any) -> str:
        nonlocal dropped
        s = _txt(v, 400)
        if not s:
            return ""
        if quote_in_page(s, corpus, min_chars=6):
            return s
        dropped += 1
        return ""

    def t(v: Any, n: int = 500) -> str:
        return scrub_cro(_txt(v, n), analytics_measured=analytics_measured, removed=removed)

    vp = raw.get("value_proposition") or {}
    au = raw.get("audience") or {}
    cta = raw.get("cta") or {}
    tr = raw.get("trust") or {}
    op = raw.get("offer_positioning") or {}
    ff = raw.get("form_fields") or {}
    out: Dict[str, Any] = {
        "url": str(_get(page, "url")),
        "page_role": t(raw.get("page_role"), 200),
        "value_proposition": {"verdict": _enum(vp.get("verdict"), ("clear", "vague", "missing"), "vague"),
                              "quote": q(vp.get("quote")), "reasoning": t(vp.get("reasoning"))},
        "audience": {"verdict": _enum(au.get("verdict"), ("clear", "implied", "missing"), "missing"), "who": t(au.get("who"), 160),
                     "quote": q(au.get("quote")), "reasoning": t(au.get("reasoning"))},
        "offer_positioning": {"verdict": _enum(op.get("verdict"), ("differentiated", "generic"), "generic"),
                              "quote": q(op.get("quote")), "reasoning": t(op.get("reasoning"))},
        "form_fields": {"verdict": _enum(ff.get("verdict"), ("appropriate", "too_many", "unclear", "no_form"), "unclear"),
                        "reasoning": t(ff.get("reasoning"), 300), "unnecessary": [_txt(x, 60) for x in (ff.get("unnecessary") or [])[:6]]},
        "limitations": t(raw.get("limitations"), 300),
    }
    # Verdicts that claim clarity need a verified quote.
    for k in ("value_proposition", "audience", "offer_positioning"):
        if out[k]["verdict"] in ("clear", "differentiated") and not out[k]["quote"]:
            out[k]["verdict"] = "vague" if k == "value_proposition" else ("implied" if k == "audience" else "generic")

    primary = q(cta.get("primary_cta"))
    rec = _txt(cta.get("recommended_text"), 80)
    why = t(cta.get("why_for_this_buyer"), 240)
    rec_ok = bool(rec) and (rec.strip().lower().rstrip(".!") not in _GENERIC_CTA or len(why) > 20) and bool(why)
    out["cta"] = {"primary_cta": primary,
                  "verdict": _enum(cta.get("verdict"), ("appropriate", "unclear", "mismatched", "missing"), "unclear")
                  if (primary or cta.get("verdict") == "missing") else "missing",
                  "reasoning": t(cta.get("reasoning")),
                  "recommended_text": rec if rec_ok else "", "why_for_this_buyer": why if rec_ok else "",
                  "recommendation_withheld": bool(rec) and not rec_ok}

    proof = []
    for p in (tr.get("proof") or [])[:10]:
        if isinstance(p, dict) and (qq := q(p.get("quote"))):
            proof.append({"type": _enum(p.get("type"), ("testimonial", "case_study", "named_client", "certification", "metric",
                                                         "team", "process", "other"), "other"), "quote": qq})
    tv = _enum(tr.get("verdict"), ("strong", "some", "none"), "none")
    if not proof:
        tv = "none"
    elif tv == "strong" and not any(p["type"] in ("testimonial", "case_study", "named_client", "certification", "metric") for p in proof):
        tv = "some"
    out["trust"] = {"verdict": tv, "proof": proof, "missing": [_txt(x, 120) for x in (tr.get("missing") or [])[:6]]}

    objs = []
    for o in (raw.get("objections") or [])[:8]:
        if not isinstance(o, dict):
            continue
        qq = q(o.get("quote"))
        addressed = _enum(o.get("addressed"), ("yes", "partly", "no"), "no")
        if addressed in ("yes", "partly") and not qq:
            addressed = "no"
        objs.append({"concern": _enum(o.get("concern"), ("pricing", "risk", "implementation", "timeline", "support", "fit",
                                                          "security", "other"), "other"),
                     "addressed": addressed, "quote": qq, "note": t(o.get("note"), 200)})
    out["objections"] = objs

    j = raw.get("journey") or {}
    journey = {}
    for key in ("landing", "service_evaluation", "trust", "cta"):
        st = j.get(key) or {}
        state = _enum(st.get("state"), ("works", "weak", "broken"), "weak")
        qq = q(st.get("quote"))
        if state == "works" and key in ("landing", "cta") and not qq:
            state = "weak"
        if key == "trust" and state == "works" and tv == "none":
            state = "broken"
        entry = {"state": state, "reasoning": t(st.get("reasoning"), 300), "quote": qq}
        if key == "service_evaluation":
            entry["explains"] = {k: bool((st.get("explains") or {}).get(k)) for k in ("solution", "process", "outcomes", "proof")}
            if state == "works" and not all(entry["explains"].values()):
                state = entry["state"] = "weak"
        journey[key] = entry
    out["journey"] = journey

    exps = []
    for e in (raw.get("experiments") or [])[:4]:
        if not isinstance(e, dict):
            continue
        qq = q(e.get("evidence_quote"))
        if not qq or not _txt(e.get("primary_metric")):
            continue
        exps.append({"hypothesis": t(e.get("hypothesis"), 300), "observed_issue": t(e.get("observed_issue"), 240),
                     "evidence_quote": qq, "page": _path(_get(page, "url")), "change": t(e.get("change"), 300),
                     "primary_metric": t(e.get("primary_metric"), 120), "guardrail": t(e.get("guardrail"), 120),
                     "needs": t(e.get("needs"), 200)})
    out["experiments"] = exps
    out["dropped_unverified_quotes"] = dropped
    return out


# ---------------------------------------------------------------------------
# Journey assembly
# ---------------------------------------------------------------------------

def build_journey(page_results: List[Dict[str, Any]], forms: Dict[str, Any], interaction: Dict[str, Any],
                  visual_ux: Any, ci: Any) -> Dict[str, Any]:
    by_role = page_results
    landing = page_results[0] if page_results else None
    service = next((p for p in page_results[1:] if re.search(r"/(services?|solutions?|products?)/", p["url"] + "/")), None) or landing
    stages = []

    def ai_stage(key: str, src: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not src:
            return {"state": "not_tested", "evidence": ["No page analysis available for this stage."], "page": ""}
        st = src["journey"].get(key) or {}
        ev = [st.get("reasoning") or ""]
        if st.get("quote"):
            ev.append(f"“{st['quote']}”")
        if key == "service_evaluation" and st.get("explains"):
            ev.append("explains: " + ", ".join(f"{k} {'yes' if v else 'no'}" for k, v in st["explains"].items()))
        return {"state": st.get("state", "weak"), "evidence": [e for e in ev if e], "page": _path(src["url"])}

    stages.append(ai_stage("landing", landing))
    stages.append(ai_stage("service_evaluation", service))
    trust_src = max(by_role, key=lambda p: len(p["trust"]["proof"])) if by_role else None
    t_stage = ai_stage("trust", trust_src)
    if trust_src:
        t_stage["evidence"].append(f"{len(trust_src['trust']['proof'])} verified proof item(s) quoted on {_path(trust_src['url'])}")
    stages.append(t_stage)
    c_stage = ai_stage("cta", landing)
    atf = [(_get(v, "above_the_fold") or {}) for v in (_get(visual_ux, "viewports") or {}).values()]
    if atf:
        none_atf = sum(1 for a in atf if not _get(a, "cta_count"))
        if none_atf:
            c_stage["evidence"].append(f"No call to action above the fold on {none_atf} of {len(atf)} rendered viewports.")
            if c_stage["state"] == "works":
                c_stage["state"] = "weak"
    stages.append(c_stage)

    lead = [f for f in forms["forms"] if f.get("purpose") in ("contact", "lead", "quote", "demo", None)]
    tested = [f for f in lead if f["tested"]]
    if not lead:
        f_stage = {"state": "broken", "evidence": ["No enquiry form was found on the crawled pages."], "page": ""}
    elif not tested:
        why = interaction.get("note") or "The browser did not interact with any enquiry form."
        f_stage = {"state": "not_tested", "page": lead[0]["page"],
                   "evidence": [f"{len(lead)} enquiry form(s) are present in the HTML; none was filled or submitted. {why}",
                                "Presence of a form is not evidence that it works."]}
    else:
        ok = [f for f in tested if f["submits"] in ("VERIFIED", "REQUEST_BLOCKED_BY_AUDIT")]
        bad = [f for f in tested if f["submits"] in ("SUBMISSION_FAILED", "NO_RESPONSE", "VALIDATION_BLOCKED")]
        f_stage = {"state": "broken" if bad else ("works" if ok else "weak"), "page": tested[0]["page"],
                   "evidence": [f"{f['page']}#{f['form_id']}: {f['submits'].replace('_', ' ').lower()} {f['detail']}".strip() for f in tested[:4]]}
    stages.append(f_stage)

    verified = [f for f in lead if f["submits"] == "VERIFIED"]
    if verified:
        conf = {"state": "works" if any(f["detail"] for f in verified) else "weak", "page": verified[0]["page"],
                "evidence": [f"Submission verified in a sandbox: {verified[0]['detail'] or 'no confirmation text recorded'}"]}
    else:
        conf = {"state": "not_tested", "page": "",
                "evidence": ["No submission reached the server in this audit (submissions are blocked outside an authorised "
                             "sandbox), so the confirmation message and next step were not observed."]}
    stages.append(conf)

    for (key, label, q), st in zip(JOURNEY_STAGES, stages):
        st.update({"key": key, "label": label, "question": q})
    first_break = next((s for s in stages if s["state"] == "broken"), None)
    first_untested = next((s for s in stages if s["state"] == "not_tested"), None)
    if first_break:
        summary = (f"The journey breaks at stage {stages.index(first_break) + 1} ({first_break['label']}): "
                   + "; ".join(first_break["evidence"][:2]))
    elif first_untested:
        summary = (f"No measured break before stage {stages.index(first_untested) + 1} ({first_untested['label']}); "
                   "from there the journey was not tested, so it is unverified, not working.")
    else:
        summary = "Every stage was observed working on the pages tested."
    weak = [s["label"] for s in stages if s["state"] == "weak"]
    if weak:
        summary += " Weak stages: " + ", ".join(weak) + "."
    return {"name": "Enquiry journey", "stages": stages, "summary": summary,
            "break_stage": first_break["key"] if first_break else None,
            "untested_from": first_untested["key"] if first_untested else None}


def reconcile_trust(page_results: List[Dict[str, Any]], ci: Any, cro: Any) -> Dict[str, Any]:
    det_a = dict(_get(ci, "trust_signals") or {})
    sp = _get(cro, "social_proof") or {}
    det_b = {"testimonials": _get(sp, "total_testimonials"), "client_logos": _get(sp, "client_logos_detected"),
             "trust_badges": len(_get(sp, "trust_badges_detected") or [])}
    proof = [{"page": _path(p["url"]), **x} for p in page_results for x in p["trust"]["proof"]]
    types = Counter(x["type"] for x in proof)
    disagree = []
    for k_a, k_b, typ in (("testimonials", "testimonials", "testimonial"), ("client_logos_or_named_clients", "client_logos", "named_client"),
                          ("case_studies", None, "case_study"), ("certifications_or_guarantees", "trust_badges", "certification")):
        a = det_a.get(k_a)
        b = det_b.get(k_b) if k_b else None
        if a is not None and b is not None and bool(a) != bool(b):
            disagree.append(f"{typ.replace('_', ' ')}: one detector found it, the other did not; verified quotes: {types.get(typ, 0)}")
    return {"verified_proof": proof[:20], "by_type": dict(types), "detectors_disagree": disagree,
            "note": "Trust proof counts only when a quote from the page was verified. Detector flags alone are not proof."}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

async def build_cro_intelligence(
    *,
    model_router: Any,
    pages: Sequence[Any],
    website_url: str,
    brief: Dict[str, Any],
    conversion_intelligence: Any = None,
    cro_audit: Any = None,
    visual_ux: Any = None,
    seo_intelligence: Any = None,
    site_facts: Optional[Dict[str, Any]] = None,
    model_tier: str = "reasoning_model",
) -> Dict[str, Any]:
    pages = [p for p in (pages or []) if _get(p, "url")]
    ci = conversion_intelligence or {}
    analytics_measured = int(_get(_get(ci, "analytics_coverage") or {}, "measured_funnel_stages") or 0) > 0
    removed: List[str] = []
    interaction = interaction_reliability(ci)
    forms = form_analysis(ci, cro_audit)
    mobile = mobile_conversion(visual_ux, ci)
    nav = navigation_friction(pages, ci, seo_intelligence, mobile)
    visual = visual_assessment(visual_ux)

    brief_small = {k: brief.get(k) for k in ("name", "business_model", "offerings", "audience", "market", "value_proposition",
                                             "primary_conversion", "unknowns") if brief.get(k)}
    key_pages = _key_pages(pages, website_url)
    sem = asyncio.Semaphore(MAX_CONCURRENT)
    forms_by_page: Dict[str, List[Dict[str, Any]]] = {}
    for f in forms["forms"]:
        forms_by_page.setdefault(f["page"], []).append({k: f[k] for k in ("form_id", "purpose", "fields", "required", "submit_label")})

    async def analyse(p: Any) -> Optional[Dict[str, Any]]:
        dig = page_digest(p)
        facts = {"forms_on_page": forms_by_page.get(_path(_get(p, "url")), []),
                 "viewport_layout": visual["viewports"] if norm_url(_get(p, "url")) == norm_url(website_url) else None}
        contract = (
            f"WEBSITE: {website_url}\nBUSINESS BRIEF: {json.dumps(brief_small, ensure_ascii=False)}\n"
            f"PAGE DIGEST: {json.dumps(dig, ensure_ascii=False)}\nMEASURED FACTS: {json.dumps(facts, ensure_ascii=False, default=str)}\n\n"
            "Audit this page as a conversion-experience specialist: what stops the right visitor from taking the "
            "desired business action (an enquiry)? Assess value proposition, audience clarity, CTA, trust, offer "
            "positioning, objection handling, form fields, the journey stages this page serves, and A/B experiments.\n"
            + _CRO_RULES + "Output one JSON object only."
        )
        for tier in (model_tier, "fast_slm"):
            try:
                async with sem:
                    raw = await _call(model_router, capability="content_intelligence", role="Senior CRO & Conversion Journey Auditor",
                                      contract=contract, schema=PAGE_SCHEMA, site_facts=site_facts or {}, max_tokens=CALL_MAX_TOKENS,
                                      grounding=json.dumps(dig, ensure_ascii=False), model_tier=tier)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[CROIntel] page call failed on %s: %s", tier, exc)
                raw = {}
            if raw.get("journey") or raw.get("value_proposition"):
                return validate_page(raw, p, analytics_measured, removed)
        return None

    results = [r for r in await asyncio.gather(*[analyse(p) for p in key_pages]) if r]
    journey = build_journey(results, forms, interaction, visual_ux, ci)
    trust = reconcile_trust(results, ci, cro_audit)

    seen_exp = set()
    experiments = []
    for r in results:
        for e in r["experiments"]:
            k = _norm_text(e["change"])[:60]
            if k in seen_exp:
                continue
            seen_exp.add(k)
            experiments.append(e)
    objections = Counter()
    unaddressed = Counter()
    for r in results:
        for o in r["objections"]:
            objections[o["concern"]] += 1
            if o["addressed"] == "no":
                unaddressed[o["concern"]] += 1

    out = {
        "version": CRO_INTEL_VERSION,
        "status": "analysed" if results else ("ai_unavailable" if key_pages else "no_pages"),
        "analytics_measured": analytics_measured,
        "pages": results,
        "journey": journey,
        "interaction_reliability": interaction,
        "forms": forms,
        "mobile": mobile,
        "navigation": nav,
        "visual": visual,
        "trust": trust,
        "objections_summary": {k: {"seen": v, "unaddressed": unaddressed.get(k, 0)} for k, v in objections.items()},
        "experiments": experiments[:10],
        "integrity": {"removed_unsupported_claims": len(removed), "examples": removed[:10],
                      "dropped_unverified_quotes": sum(r.get("dropped_unverified_quotes", 0) for r in results)},
        "disclaimer": ("No conversion-rate, lift or revenue figures are given: analytics did not measure the funnel. "
                       "Experiments are hypotheses to test, not predictions.") if not analytics_measured else
                      "Funnel figures come from connected analytics only; experiments are hypotheses, not predictions.",
    }
    logger.info("[CROIntel] pages=%d journey_break=%s untested_from=%s experiments=%d removed=%d",
                len(results), journey["break_stage"], journey["untested_from"], len(experiments), len(removed))
    return out
