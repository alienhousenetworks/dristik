"""Conversion intelligence: routes, forms, accessibility, UX, funnel (plan §6.1-§6.7).

Aggregates per-page conversion-lab results into one payload and grades every CRO
issue by how strong its evidence is. The four levels are never mixed:

    POTENTIAL_UX_ISSUE       a heuristic says this *might* reduce conversions
    OBSERVED_FAILURE         a browser test or crawl showed something break
    MEASURED_ABANDONMENT     analytics measured people dropping out at this step
    VERIFIED_REVENUE_IMPACT  analytics with revenue attributed the loss

Conversion and revenue numbers appear only when analytics measured them.
"""
from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Optional, Sequence

from app.cro.conversion_lab import ACTION_TYPES, DIMENSIONS, PageLabResult

EVIDENCE_LEVELS = {
    "POTENTIAL_UX_ISSUE": "A heuristic indicates this might reduce conversions. Not observed failing, not measured.",
    "OBSERVED_FAILURE": "A browser test or the crawl observed this failing.",
    "MEASURED_ABANDONMENT": "Analytics measured visitors abandoning at this step.",
    "VERIFIED_REVENUE_IMPACT": "Analytics with revenue data attributed a measured loss to this step.",
}
LEAD_PURPOSES = {"contact", "demo_request", "quote_request", "consultation_booking", "registration", "sign_up",
                 "application", "newsletter"}
COMMERCIAL_ROUTES = {"demo_request", "quote_request", "consultation_booking", "sign_up", "checkout", "contact"}
_TRUST_RX = None


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _issue(issue_id: str, level: str, title: str, detail: str, *, url: str = "", category: str = "ux",
           screenshot: Optional[str] = None, box: Optional[Dict[str, int]] = None, wcag: Optional[List[str]] = None,
           artifact: Optional[str] = None) -> Dict[str, Any]:
    return {"issue_id": issue_id, "evidence_level": level, "title": title, "detail": detail, "url": url,
            "category": category, "screenshot_path": screenshot, "highlight_box": box, "wcag": wcag or [],
            "screenshot_artifact": f"/cro/artifacts/{artifact}" if artifact else None}


def _trust_signals(pages: Sequence[Any]) -> Dict[str, bool]:
    import re
    text = " ".join(((_get(p, "body_text", "") or "") + " " + " ".join(_get(p, "h2", None) or [])).lower() for p in pages)
    return {
        "testimonials": bool(re.search(r"testimonial|what (?:our )?clients say|“[^”]{20,}”\s*[—-]", text)),
        "reviews_or_ratings": bool(re.search(r"\b\d(?:\.\d)?\s*/\s*5\b|\breviews?\b|trustpilot|g2\b|clutch", text)),
        "case_studies": bool(re.search(r"case stud(?:y|ies)|success stor", text)),
        "client_logos_or_named_clients": bool(re.search(r"trusted by|our clients|clients include|worked with", text)),
        "certifications_or_guarantees": bool(re.search(r"iso\s?\d{4,5}|soc\s?2|certified|guarantee|money-back", text)),
        "privacy_policy": bool(re.search(r"privacy policy", text)),
    }


CTA_EVENTS = ("cta_click", "button_click", "contact_click", "select_content", "click")
LEAD_EVENTS = ("generate_lead", "form_submit", "sign_up", "submit_lead_form")


def revenue_attribution(analytics: Any) -> Dict[str, Any]:
    """Revenue by channel, device and landing page, only when GA4 shows revenue is tracked.

    Attribution, not impact: it says where revenue arrived, not what an issue cost.
    """
    measured = str(_get(analytics, "state", "") or "").upper() == "MEASURED"
    rev = _get(analytics, "revenue") or {} if measured else {}
    events = _get(analytics, "events") or {} if measured else {}
    tracked = bool((rev.get("transactions") or 0) > 0 or events.get("purchase") or (rev.get("total_revenue") or 0) > 0)
    if not measured:
        return {"status": "NOT_CONNECTED", "note": "Analytics is not connected."}
    if not tracked:
        return {"status": "NOT_TRACKED", "note": "GA4 reports no transactions, purchase events or revenue; ecommerce/revenue tracking is not set up."}

    def ranked(rows: Any) -> List[Dict[str, Any]]:
        rows = [r for r in (rows or []) if r.get("revenue") is not None]
        total = sum(r["revenue"] for r in rows) or 0.0
        return [{**r, "share_pct": round(r["revenue"] / total * 100.0, 1) if total else None}
                for r in sorted(rows, key=lambda r: -r["revenue"])][:10]

    return {
        "status": "MEASURED",
        "total_revenue": rev.get("total_revenue"),
        "purchase_revenue": rev.get("purchase_revenue"),
        "transactions": rev.get("transactions"),
        "by_channel": ranked(_get(analytics, "sources")),
        "by_device": ranked(_get(analytics, "devices")),
        "by_landing_page": ranked([{"segment": r.get("page"), **r} for r in (_get(analytics, "landing_page_revenue") or [])]),
        "note": "Revenue attributed by GA4 (last 30 days). This shows where revenue arrived, not the cost of any issue.",
    }


def build_funnel(analytics: Any) -> Dict[str, Any]:
    """Funnel stages from analytics. A stage without data is unmeasured, never estimated."""
    state = str(_get(analytics, "state", "") or _get(analytics, "status", "") or "NOT_CONNECTED").upper()
    events = dict(_get(analytics, "events", None) or {})
    measured = state == "MEASURED"
    sessions = _get(analytics, "sessions") if measured else None
    key_events = _get(analytics, "key_events") if measured else None

    def ev(*names: str) -> Optional[int]:
        for n in names:
            if events.get(n) is not None:
                return int(events[n])
        return None

    stages = [
        {"stage": "Visitors", "value": sessions, "source": "GA4 sessions"},
        {"stage": "CTA interactions", "value": ev(*CTA_EVENTS) if measured else None, "source": "GA4 event: " + " / ".join(CTA_EVENTS)},
        {"stage": "Form starts", "value": ev("form_start") if measured else None, "source": "GA4 enhanced measurement form_start"},
        {"stage": "Completed leads", "value": (ev(*LEAD_EVENTS) if measured else None) if ev(*LEAD_EVENTS) is not None else
         (key_events if measured else None), "source": "GA4 " + " / ".join(LEAD_EVENTS) + ", else key events"},
    ]
    for s_ in stages:
        s_["measured"] = s_["value"] is not None
    attribution = revenue_attribution(analytics)
    revenue = attribution.get("total_revenue") if attribution.get("status") == "MEASURED" else None
    conv_rate = None
    if sessions and stages[3]["value"] is not None:
        conv_rate = round(stages[3]["value"] / sessions * 100.0, 2)
    abandonment = None
    if stages[2]["value"] and stages[3]["value"] is not None and stages[2]["value"] > 0:
        abandonment = round(max(0.0, 1 - stages[3]["value"] / stages[2]["value"]) * 100.0, 1)
    cta_ctr = round(stages[1]["value"] / sessions * 100.0, 2) if sessions and stages[1]["value"] is not None else None

    def seg_rates(rows: Any) -> List[Dict[str, Any]]:
        return [{**r, "conversion_rate_pct": round(r["key_events"] / r["sessions"] * 100.0, 2) if r.get("sessions") and r.get("key_events") is not None else None}
                for r in (rows or [])]

    return {
        "analytics_state": state,
        "stages": stages,
        "measured_stages": sum(1 for s_ in stages if s_["measured"]),
        "conversion_rate_pct": conv_rate,
        "cta_click_through_pct": cta_ctr,
        "form_abandonment_pct": abandonment,
        "revenue": revenue,
        "revenue_attribution": attribution,
        "events_seen": sorted(events)[:60] if measured else [],
        "landing_pages": list(_get(analytics, "landing_page_revenue", None) or _get(analytics, "landing_pages", None) or [])[:10] if measured else [],
        "segments": {"devices": seg_rates(_get(analytics, "devices")), "sources": seg_rates(_get(analytics, "sources"))} if measured else {},
        "note": "Stages without analytics data are not estimated. Revenue appears only when GA4 tracks it.",
    }


def build_conversion_intelligence(
    labs: Sequence[PageLabResult],
    *,
    pages: Sequence[Any] = (),
    analytics: Any = None,
    previous: Optional[Dict[str, Any]] = None,
    measurement: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    labs = list(labs)
    actions = [a for lab in labs for a in lab.actions]
    forms = [f for lab in labs for f in lab.forms]
    live = [lab for lab in labs if lab.mode == "playwright_live"]
    issues: List[Dict[str, Any]] = []

    # --- routes ------------------------------------------------------------------
    routes: Dict[str, Dict[str, Any]] = {}
    for t in ACTION_TYPES:
        acts = [a for a in actions if a.action_type == t]
        routes[t] = {"found": bool(acts), "count": len(acts), "pages": sorted({a.page_url for a in acts})[:10]}
    for a in actions:
        for dim in DIMENSIONS:
            a.checks.setdefault(dim, None)
    dim_summary = {}
    for dim in DIMENSIONS:
        vals = [a.checks.get(dim) for a in actions if a.checks.get(dim) is not None]
        dim_summary[dim] = {"passed": sum(1 for v in vals if v), "checked": len(vals),
                            "pct": round(sum(1 for v in vals if v) / len(vals) * 100.0, 1) if vals else None}

    # --- forms (CRO-01) ------------------------------------------------------------
    lead_forms = [f for f in forms if f.purpose in LEAD_PURPOSES]
    form_states = {
        "present": len(lead_forms),
        "visible": sum(1 for f in lead_forms if f.visible in ("VISIBLE", "VISIBLE_AFTER_TRIGGER")),
        "visible_measured": sum(1 for f in lead_forms if f.visible is not None),
        "operable": sum(1 for f in lead_forms if f.operable),
        "operable_measured": sum(1 for f in lead_forms if f.operable is not None),
        "submission": {k: sum(1 for f in lead_forms if f.submits == k) for k in
                       ("VERIFIED", "SUBMISSION_FAILED", "REQUEST_BLOCKED_BY_AUDIT", "VALIDATION_BLOCKED", "NO_RESPONSE", "NOT_TESTED")},
    }

    for lab in labs:
        ev_by_check = {}
        for e in lab.evidence:
            ev_by_check.setdefault(e.check, e)
        for f in lab.forms:
            if f.purpose not in LEAD_PURPOSES:
                continue
            if f.visible == "HIDDEN":
                issues.append(_issue(f"form_hidden:{f.form_id}", "OBSERVED_FAILURE", "Lead form is in the page but not visible",
                                     f"{f.purpose} form {f.form_id} is present in the DOM but rendered hidden, and no trigger revealed it.",
                                     url=f.page_url, category="forms"))
            elif f.visible == "VISIBLE_AFTER_TRIGGER":
                issues.append(_issue(f"form_behind_trigger:{f.form_id}", "POTENTIAL_UX_ISSUE", "Lead form only appears after a click",
                                     f"{f.purpose} form {f.form_id} is hidden until a trigger opens it.", url=f.page_url, category="forms"))
            if f.operable is False:
                issues.append(_issue(f"form_inoperable:{f.form_id}", "OBSERVED_FAILURE", "Form fields cannot be used by everyone",
                                     "; ".join(f.operable_issues), url=f.page_url, category="accessibility", wcag=["1.3.1", "4.1.2", "3.3.2"]))
            if f.submits == "NO_RESPONSE":
                e = ev_by_check.get("form_no_response")
                issues.append(_issue(f"form_no_response:{f.form_id}", "OBSERVED_FAILURE", "Form submit does nothing",
                                     f.submission_detail, url=f.page_url, category="forms",
                                     screenshot=e.screenshot_path if e else None, box=e.box if e else None,
                                     artifact=e.artifact_hash if e else None))
            if f.submits == "SUBMISSION_FAILED":
                issues.append(_issue(f"form_submission_failed:{f.form_id}", "OBSERVED_FAILURE", "Authorised test submission failed",
                                     f.submission_detail, url=f.page_url, category="forms"))
            if f.errors_identified is False:
                issues.append(_issue(f"form_errors:{f.form_id}", "OBSERVED_FAILURE", "Empty submit shows no error message",
                                     "Submitting the empty form produced no visible error identification.", url=f.page_url,
                                     category="accessibility", wcag=["3.3.1"]))
            if f.unlabeled_fields or f.missing_autocomplete or f.generic_text_inputs_for_typed_data:
                issues.append(_issue(f"form_semantics:{f.form_id}", "OBSERVED_FAILURE" if f.unlabeled_fields else "POTENTIAL_UX_ISSUE",
                                     "Form inputs lack labels, autocomplete or input types",
                                     f"unlabeled: {', '.join(f.unlabeled_fields) or 'none'}; missing autocomplete: "
                                     f"{', '.join(f.missing_autocomplete) or 'none'}; text inputs for email/phone: "
                                     f"{', '.join(f.generic_text_inputs_for_typed_data) or 'none'}",
                                     url=f.page_url, category="forms", wcag=["1.3.5", "3.3.2"]))
            if f.fields > 7:
                issues.append(_issue(f"form_friction:{f.form_id}", "POTENTIAL_UX_ISSUE", "Long form", f"{f.fields} fields.",
                                     url=f.page_url, category="forms"))
        for a in lab.actions:
            if a.click_outcome == "no_observable_effect":
                issues.append(_issue(f"dead_cta:{a.action_id}", "OBSERVED_FAILURE", "Button does nothing when clicked",
                                     f"{a.action_type} “{a.label}” produced no navigation, dialog or page change.", url=a.page_url,
                                     category="conversion_paths", box=(a.viewports.get(lab.viewports[0]) or {}).get("box") if lab.viewports else None))
            if a.checks.get("destination") is False:
                issues.append(_issue(f"broken_destination:{a.action_id}", "OBSERVED_FAILURE", "Conversion link leads to an error",
                                     f"{a.action_type} “{a.label}” → {a.href} ({a.notes.get('destination', '')}).", url=a.page_url,
                                     category="conversion_paths"))
            if a.checks.get("clarity") is False and a.element != "form":
                issues.append(_issue(f"vague_cta:{a.action_id}", "POTENTIAL_UX_ISSUE", "CTA label does not say what happens",
                                     a.notes.get("clarity", ""), url=a.page_url, category="ux"))
        kb = lab.keyboard
        if kb:
            if not kb.get("skip_link"):
                issues.append(_issue(f"no_skip_link:{lab.url}", "OBSERVED_FAILURE", "No skip link as the first keyboard stop",
                                     "The first Tab stop is not a skip-navigation link.", url=lab.url, category="accessibility", wcag=["2.4.1"]))
            elif kb.get("skip_link_target_exists") is False:
                issues.append(_issue(f"broken_skip_link:{lab.url}", "OBSERVED_FAILURE", "Skip link target does not exist",
                                     "The skip link points to an id that is not on the page.", url=lab.url, category="accessibility", wcag=["2.4.1"]))
            if kb.get("focus_not_visible"):
                e = ev_by_check.get("focus_not_visible")
                issues.append(_issue(f"focus_not_visible:{lab.url}", "OBSERVED_FAILURE", "Keyboard focus is not visible",
                                     f"{kb['focus_not_visible']} of {kb.get('tab_stops_sampled')} sampled Tab stops show no focus indicator.",
                                     url=lab.url, category="accessibility", wcag=["2.4.7"],
                                     screenshot=e.screenshot_path if e else None, box=e.box if e else None,
                                     artifact=e.artifact_hash if e else None))
        if lab.mobile_menu.get("toggle_found") and lab.mobile_menu.get("opens") is False:
            issues.append(_issue(f"mobile_menu:{lab.url}", "OBSERVED_FAILURE", "Mobile menu does not open",
                                 "Tapping the menu toggle revealed no navigation links.", url=lab.url, category="mobile"))
        if lab.modals.get("opened") and lab.modals.get("escape_closes") is False:
            issues.append(_issue(f"modal_escape:{lab.url}", "OBSERVED_FAILURE", "Dialog cannot be closed with Escape",
                                 f"Dialog opened; focus moved inside: {lab.modals.get('focus_moved_inside')}; Escape closed it: no.",
                                 url=lab.url, category="accessibility", wcag=["2.1.2", "2.4.3"]))
        if lab.reflow_320 is False:
            issues.append(_issue(f"reflow:{lab.url}", "OBSERVED_FAILURE", "Page scrolls sideways at 320 px",
                                 "Content does not reflow at 320 CSS px.", url=lab.url, category="mobile", wcag=["1.4.10"]))
        for vp, af in lab.above_fold.items():
            if af.get("horizontal_overflow"):
                issues.append(_issue(f"overflow:{lab.url}:{vp}", "OBSERVED_FAILURE", f"Horizontal overflow on {vp}",
                                     "The page is wider than the viewport.", url=lab.url, category="mobile"))
        if lab.mode == "playwright_live" and lab.actions and not any(
                (a.viewports.get(lab.viewports[0]) or {}).get("above_fold") for a in lab.actions if lab.viewports):
            issues.append(_issue(f"no_cta_above_fold:{lab.url}", "POTENTIAL_UX_ISSUE", "No conversion action above the fold",
                                 "No conversion CTA is visible in the first desktop screen.", url=lab.url, category="ux"))

    # --- accessibility (automated vs manual) -----------------------------------------
    violations: Dict[str, Dict[str, Any]] = {}
    for lab in labs:
        for v in lab.accessibility.violations:
            agg = violations.setdefault(v["rule"], {**{k: v[k] for k in ("rule", "impact", "help", "help_url", "wcag")}, "pages": [], "nodes": 0,
                                                    "examples": []})
            agg["pages"].append(lab.url)
            agg["nodes"] += v["node_count"]
            agg["examples"].extend(v["nodes"][:2])
    axe_runs = [lab for lab in labs if lab.accessibility.status == "RUN"]
    accessibility = {
        "engine": labs[0].accessibility.engine if labs else None,
        "pages_tested": len(axe_runs),
        "status": "RUN" if axe_runs else "NOT_RUN",
        "violations": sorted(violations.values(), key=lambda v: ({"critical": 0, "serious": 1, "moderate": 2, "minor": 3}.get(v["impact"] or "", 4), -v["nodes"])),
        "manual_review": labs[0].accessibility.manual_review if labs else [],
        "disclaimer": labs[0].accessibility.disclaimer if labs else "",
        "reproduce": "Run axe-core 4.14.1 with tags wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa on the listed URLs.",
    }
    for v in accessibility["violations"]:
        issues.append(_issue(f"axe:{v['rule']}", "OBSERVED_FAILURE", v["help"] or v["rule"],
                             f"{v['nodes']} element(s) on {len(set(v['pages']))} page(s); impact {v['impact']}.",
                             url=v["pages"][0] if v["pages"] else "", category="accessibility", wcag=v["wcag"]))

    # --- UX from crawl ---------------------------------------------------------------
    trust = _trust_signals(pages)
    if not any(v for k, v in trust.items() if k != "privacy_policy"):
        issues.append(_issue("no_trust_signals", "POTENTIAL_UX_ISSUE", "No customer proof found",
                             "No testimonials, reviews, case studies or named clients were found on the crawled pages.", category="ux"))
    commercial = {t for t in COMMERCIAL_ROUTES if routes[t]["found"]}
    pricing_page = any("pric" in str(_get(p, "url", "")).lower() or "pricing" in " ".join(_get(p, "h1", None) or []).lower() for p in pages)
    if not (commercial - {"contact"}) and not pricing_page:
        issues.append(_issue("no_commercial_destination", "POTENTIAL_UX_ISSUE", "No pricing, demo, quote or booking route found",
                             f"Routes found: {', '.join(sorted(commercial)) or 'none'}. Pricing page: no.", category="conversion_paths"))
    conv_pages = {a.page_url for a in actions}
    for p in pages:
        if _get(p, "url") and _get(p, "url") not in conv_pages and not (_get(p, "internal_links", None) or []):
            issues.append(_issue(f"dead_end:{_get(p, 'url')}", "POTENTIAL_UX_ISSUE", "Dead-end page",
                                 "No conversion action and no internal links.", url=_get(p, "url"), category="ux"))
    analytics_tags = sorted({t for lab in labs for t in lab.analytics_detected})
    for gap in (measurement or {}).get("gaps") or []:
        issues.append(_issue(f"measurement_gap:{hashlib.sha1(gap.encode()).hexdigest()[:8]}", "OBSERVED_FAILURE", "Conversion is not tracked",
                             gap + " (from the published GTM container and page tags).", category="measurement"))
    if labs and not analytics_tags and not (measurement or {}).get("ga4_measurement_ids"):
        issues.append(_issue("no_analytics_tag", "OBSERVED_FAILURE", "Conversions cannot be measured",
                             "No analytics or tag-manager script was found on the tested pages.", category="measurement"))

    # --- analytics funnel ----------------------------------------------------------------
    funnel = build_funnel(analytics)
    if funnel["form_abandonment_pct"] is not None:
        issues.append(_issue("measured_form_abandonment", "MEASURED_ABANDONMENT", "Measured form abandonment",
                             f"{funnel['form_abandonment_pct']}% of form starts did not complete (GA4).", category="analytics"))
    comparison = None
    if previous and previous.get("conversion_rate_pct") is not None and funnel["conversion_rate_pct"] is not None:
        comparison = {"previous_conversion_rate_pct": previous["conversion_rate_pct"],
                      "current_conversion_rate_pct": funnel["conversion_rate_pct"],
                      "change_pts": round(funnel["conversion_rate_pct"] - previous["conversion_rate_pct"], 2)}

    # Revenue context for observed failures: the share of attributed revenue that lands on that page.
    # This is attribution (where revenue arrives), never an estimate of what the failure costs.
    attribution = funnel.get("revenue_attribution") or {}
    if attribution.get("status") == "MEASURED":
        from urllib.parse import urlparse as _up
        by_path = {}
        for row in attribution.get("by_landing_page") or []:
            path = (_up(str(row.get("segment") or "")).path or str(row.get("segment") or "")).rstrip("/") or "/"
            by_path[path] = row
        for i in issues:
            if i["evidence_level"] != "OBSERVED_FAILURE" or not i.get("url"):
                continue
            row = by_path.get((_up(i["url"]).path or "/").rstrip("/") or "/")
            if row and row.get("revenue"):
                i["page_attributed_revenue"] = row["revenue"]
                i["page_revenue_share_pct"] = row.get("share_pct")

    by_level = {lvl: sum(1 for i in issues if i["evidence_level"] == lvl) for lvl in EVIDENCE_LEVELS}
    return {
        "evidence_levels": EVIDENCE_LEVELS,
        "pages_tested_live": [lab.url for lab in live],
        "pages_static_only": [lab.url for lab in labs if lab.mode != "playwright_live"],
        "routes": routes,
        "commercial_routes_found": sorted(commercial),
        "dimension_summary": dim_summary,
        "actions": [a.model_dump() for a in actions],
        "forms": [f.model_dump() for f in forms],
        "form_states": form_states,
        "accessibility": accessibility,
        "trust_signals": trust,
        "analytics_coverage": {
            "tags_detected": analytics_tags,
            "connector_state": funnel["analytics_state"],
            "measured_funnel_stages": funnel["measured_stages"],
            "tag_manager": measurement,
            "disclosure": ("Conversion rate, abandonment and revenue are reported only from connected analytics; "
                           "UX issues are not converted into estimated revenue."),
        },
        "funnel": funnel,
        "before_after": comparison,
        "issues": issues,
        "issues_by_evidence_level": by_level,
        "transcripts": {lab.url: [s.model_dump() for s in lab.transcript] for lab in live},
        "videos": {lab.url: [{"viewport": v.get("viewport"), "artifact": f"/cro/artifacts/{v['artifact_hash']}" if v.get("artifact_hash") else None}
                             for v in lab.videos] for lab in live if lab.videos},
        "authorization": next(({"authorization_id": lab.authorization_id, "mode": "authorised sandbox submissions"}
                               for lab in live if lab.authorization_id), {"mode": "no authorisation: every submission blocked"}),
        "logged_in_pages_tested": [lab.url for lab in live if lab.auth_context == "logged_in"],
        "console_errors": {lab.url: lab.console_errors for lab in live if lab.console_errors},
        "network_failures": {lab.url: lab.network_failures for lab in live if lab.network_failures},
        "safety": ("Mutating requests and analytics/ad collection endpoints were blocked throughout, so the audit added "
                   "no pageviews or events to your analytics. Form submit probes ran with every network request blocked, "
                   "using test values only; no enquiry or payment left the browser."),
    }


# --------------------------------------------------------------------------- #
# Deterministic CRO findings (replaces LLM-only CRO-01..06 judgements)
# --------------------------------------------------------------------------- #

_FINDING_SPECS: Dict[str, Dict[str, Any]] = {
    # issue prefix: title, severity, recommendation, why
    "form_hidden": ("Lead form present but not visible", "HIGH",
                    "Render the form on page load or give it a visible, labelled trigger.",
                    "A form visitors cannot see captures no leads, even though it exists in the HTML."),
    "form_no_response": ("Lead form submit produces no response", "HIGH",
                         "Fix the submit handler and show a confirmation or error after every submit.",
                         "Visitors who complete the form get no confirmation and no lead is sent."),
    "form_inoperable": ("Form fields lack accessible names or keyboard focus", "MEDIUM",
                        "Give every field a <label for> (or aria-label) and keep it focusable.",
                        "Screen-reader and keyboard users cannot complete the form (WCAG 1.3.1, 4.1.2)."),
    "form_errors": ("Form errors are not identified", "MEDIUM",
                    "Show a text error next to each invalid field and expose it with aria-invalid / aria-describedby.",
                    "Visitors cannot tell why the form did not send (WCAG 3.3.1)."),
    "form_semantics": ("Inputs lack labels, autocomplete or input types", "MEDIUM",
                       "Add <label>, autocomplete (email, tel, name, organization) and type=email / type=tel.",
                       "Missing input purpose slows completion and fails WCAG 1.3.5."),
    "form_submission_failed": ("Lead form submission fails", "HIGH",
                               "Fix the form endpoint; the authorised sandbox submission returned an error.",
                               "Completed forms are lost: the authorised test submission was rejected by the server."),
    "dead_cta": ("Conversion button does nothing when clicked", "HIGH",
                 "Wire the button to its destination or remove it.",
                 "A call to action that does nothing loses the visitor at the moment of intent."),
    "broken_destination": ("Conversion link leads to an error page", "HIGH",
                           "Point the link at a live page.", "Visitors who click the CTA land on an error."),
    "no_commercial_destination": ("No pricing, demo, quote or booking destination", "MEDIUM",
                                  "Add the route buyers expect for this offer: pricing, a demo request, a quote or a booking page.",
                                  "Buyers ready to act have nowhere to go except a general contact route."),
    "no_skip_link": ("No working skip link", "MEDIUM", "Add a 'Skip to content' link as the first focusable element, targeting <main id>.",
                     "Keyboard users must tab through the whole header on every page (WCAG 2.4.1)."),
    "broken_skip_link": ("Skip link target missing", "MEDIUM", "Point the skip link at an id that exists, e.g. <main id=\"main\">.",
                         "The skip link moves focus nowhere (WCAG 2.4.1)."),
    "focus_not_visible": ("Keyboard focus is not visible", "MEDIUM", "Restore a visible :focus-visible style on links and buttons.",
                          "Keyboard users cannot see where they are (WCAG 2.4.7)."),
    "mobile_menu": ("Mobile menu does not open", "HIGH", "Fix the menu toggle so it reveals the navigation.",
                    "Mobile visitors cannot reach other pages."),
    "modal_escape": ("Dialog traps or loses keyboard users", "MEDIUM", "Move focus into dialogs and close them on Escape.",
                     "Keyboard users get stuck behind an open dialog (WCAG 2.1.2)."),
    "measurement_gap": ("Conversion actions are not tracked", "MEDIUM",
                        "Add a GA4 lead event (generate_lead) on form success and a click trigger for primary CTAs.",
                        "The site offers conversions that its published tags cannot count, so changes cannot be measured."),
    "no_analytics_tag": ("Conversions are not measured", "MEDIUM", "Install GA4 (or another analytics tool) and track the lead event.",
                         "Without measurement no conversion problem can be quantified or verified fixed."),
}


def conversion_findings(payload: Dict[str, Any]) -> List[Any]:
    """One finding per issue type with every affected URL as evidence. axe rules become one finding each."""
    from app.domain.enums import Category, EvidenceClass, RubricConfidence, Severity
    from app.domain.models import Finding, FindingEvidence

    groups: Dict[str, List[Dict[str, Any]]] = {}
    for issue in payload.get("issues") or []:
        groups.setdefault(issue["issue_id"].split(":")[0], []).append(issue)
    out: List[Any] = []
    stake: Dict[str, float] = {}
    for prefix, items in groups.items():
        if prefix == "axe":
            for it in items:
                impact = next((v.get("impact") for v in payload["accessibility"]["violations"] if f"axe:{v['rule']}" == it["issue_id"]), None)
                out.append(Finding(
                    finding_id=f"cro_{it['issue_id'].replace(':', '_')}", category=Category.UX_CONVERSION,
                    severity=Severity.HIGH if impact in ("critical", "serious") else Severity.MEDIUM,
                    title=f"WCAG: {it['title']}", description=it["detail"],
                    recommendation="Fix every listed element; re-run axe-core to confirm.",
                    why_it_matters="Automated accessibility violation; affects visitors using assistive technology.",
                    validation_criteria=payload["accessibility"]["reproduce"],
                    evidence=[FindingEvidence(url=it["url"] or None, element="axe-core", value=it["issue_id"].split(":", 1)[1],
                                              snippet=it["detail"], source="browser", evidence_class=EvidenceClass.OBSERVED,
                                              evidence_subtype="DOM")],
                    evidence_refs=["conversion_lab", "axe-core"], rule_id=it["issue_id"], confidence=0.95,
                    confidence_rubric=RubricConfidence.VERIFIED, evidence_class=EvidenceClass.OBSERVED, evidence_subtype="DOM",
                    impact=6, effort=3, priority=6,
                ))
            continue
        spec = _FINDING_SPECS.get(prefix)
        if not spec:
            continue
        title, sev, rec, why = spec
        level = items[0]["evidence_level"]
        revenue, share = _revenue_at_stake(items)
        base_priority = 8 if sev == "HIGH" else 5
        if share >= 10:
            base_priority = min(10, base_priority + 2)  # the page carries a material share of measured revenue
        elif share >= 2:
            base_priority = min(10, base_priority + 1)
        if revenue:
            why = (f"{why} The affected page(s) receive {revenue:,.0f} in GA4-attributed revenue "
                   f"({share:.1f}% of the site's); this is where that revenue arrives, not what the defect costs.")
        out.append(Finding(
            finding_id=f"cro_{prefix}", category=Category.UX_CONVERSION, severity=getattr(Severity, sev),
            title=title, description="; ".join(f"{i['url'] or 'site'}: {i['detail']}" for i in items[:6]),
            recommendation=rec, why_it_matters=why,
            validation_criteria="Re-run the conversion lab; the check passes on every listed URL.",
            evidence=[FindingEvidence(url=i["url"] or None, element=prefix, value=i["title"], snippet=i["detail"][:300],
                                      source="browser" if level == "OBSERVED_FAILURE" else "crawl",
                                      evidence_class=EvidenceClass.OBSERVED if level == "OBSERVED_FAILURE" else EvidenceClass.HYPOTHESIS,
                                      evidence_subtype="DOM") for i in items[:10]],
            evidence_refs=["conversion_lab", f"evidence_level:{level}"], rule_id=f"cro_{prefix}", confidence=0.9 if level == "OBSERVED_FAILURE" else 0.6,
            confidence_rubric=RubricConfidence.VERIFIED if level == "OBSERVED_FAILURE" else RubricConfidence.MEDIUM_CONFIDENCE,
            evidence_class=EvidenceClass.OBSERVED if level == "OBSERVED_FAILURE" else EvidenceClass.HYPOTHESIS, evidence_subtype="DOM",
            impact=8 if sev == "HIGH" else 5, effort=2, priority=base_priority,
        ))
        stake[out[-1].finding_id] = revenue
    # Where the money lands first: findings on revenue-carrying pages, then by priority.
    out.sort(key=lambda f: (-stake.get(f.finding_id, 0.0), -(f.priority or 0)))
    return out


def _revenue_at_stake(items: List[Dict[str, Any]]) -> tuple:
    """GA4-attributed revenue and share across the distinct pages an issue affects."""
    seen: Dict[str, tuple] = {}
    for i in items:
        if i.get("page_attributed_revenue") and i.get("url"):
            seen[i["url"]] = (float(i["page_attributed_revenue"] or 0.0), float(i.get("page_revenue_share_pct") or 0.0))
    return sum(v[0] for v in seen.values()), sum(v[1] for v in seen.values())
