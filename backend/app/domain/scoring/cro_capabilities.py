"""CRO capability measurements from the conversion lab (remediation plan §6).

Each capability has one source:

    accessibility_automated  axe-core rule results (static WCAG checks only as a PARTIAL fallback)
    ux_intelligence          the measured UX category score
    conversion_paths         the ten §6.2 dimensions over every discovered conversion action
    interactive_testing      browser interactions that worked / browser interactions tested
    form_intelligence        the four CRO-01 states plus static form quality, per lead form
    funnel_analytics         share of funnel stages analytics measured (measurement coverage, not performance)

None of these is a conversion rate, and none estimates revenue.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app.domain.scoring.geo_capabilities import _cap, _get, _score

_IMPACT_WEIGHT = {"critical": 4, "serious": 3, "moderate": 2, "minor": 1}


def _ci(report: Any) -> Dict[str, Any]:
    ci = _get(report, "conversion_intelligence") or {}
    return ci if isinstance(ci, dict) else {}


def _cro_cap(cid: str, score: Optional[float], **kw: Any) -> Dict[str, Any]:
    c = _cap(cid, score, **kw)
    c["pillar"] = "CRO"
    return c


def accessibility_capability(report: Any) -> Dict[str, Any]:
    acc = _ci(report).get("accessibility") or {}
    if acc.get("status") == "RUN":
        violations = acc.get("violations") or []
        weight = sum(_IMPACT_WEIGHT.get(v.get("impact") or "", 1) for v in violations)
        # Impact-weighted: each violated rule subtracts its weight from a 100-point budget of 25 units.
        score = max(0.0, 100.0 - weight * 4.0)
        return _cro_cap("accessibility_automated", round(score, 1), evidence=int(acc.get("pages_tested") or 0),
                        data_source="browser",
                        note=f"axe-core on {acc.get('pages_tested')} page(s): {len(violations)} rule(s) violated "
                             f"(impact-weighted). Automated rules only; {len(acc.get('manual_review') or [])} criteria need manual review.",
                        note_missing="")
    w = _get(report, "wcag_audit")
    checks = int(_get(w, "total_checks_performed", 0) or 0)
    comp = _score(_get(w, "compliance_score")) if checks > 0 else None
    if comp is not None:
        return _cro_cap("accessibility_automated", comp, evidence=checks, status="PARTIAL", accept=False, note_missing="",
                        note=f"Static HTML checks only ({checks}); no browser accessibility engine ran.")
    return _cro_cap("accessibility_automated", None, note_missing="No accessibility testing ran.")


def _form_score(f: Dict[str, Any]) -> Optional[float]:
    parts: List[bool] = []
    if f.get("visible") is not None:
        parts.append(f["visible"] != "HIDDEN")
    if f.get("operable") is not None:
        parts.append(bool(f["operable"]))
    if f.get("submits") not in (None, "NOT_TESTED", "VALIDATION_BLOCKED"):
        parts.append(f["submits"] not in ("NO_RESPONSE", "SUBMISSION_FAILED"))
    parts.append(not f.get("unlabeled_fields"))
    parts.append(not f.get("generic_text_inputs_for_typed_data"))
    return sum(parts) / len(parts) * 100.0 if parts else None


def form_capability(report: Any, legacy: Tuple[Optional[float], int, str]) -> Dict[str, Any]:
    from app.cro.conversion_intelligence import LEAD_PURPOSES

    forms = [f for f in (_ci(report).get("forms") or []) if f.get("purpose") in LEAD_PURPOSES]
    if forms:
        scores = [s for s in (_form_score(f) for f in forms) if s is not None]
        st = _ci(report).get("form_states") or {}
        return _cro_cap("form_intelligence", round(sum(scores) / len(scores), 1), evidence=len(forms), note_missing="",
                        note=(f"{st.get('present', len(forms))} lead form(s) present; {st.get('visible')} visible of "
                              f"{st.get('visible_measured')} checked; {st.get('operable')} operable of {st.get('operable_measured')} checked; "
                              f"submission: {st.get('submission')}."))
    score, n, note = legacy
    return _cro_cap("form_intelligence", score, evidence=n, note=note, note_missing=note)


def cro_capabilities(report: Any, *, ux_score: Optional[float], legacy_forms: Tuple[Optional[float], int, str]) -> List[Dict[str, Any]]:
    ci = _ci(report)
    live_pages = list(ci.get("pages_tested_live") or [])

    dims = ci.get("dimension_summary") or {}
    pcts = [d["pct"] for d in dims.values() if d.get("pct") is not None]
    routes_found = sum(1 for r in (ci.get("routes") or {}).values() if r.get("found"))
    if ci and not routes_found and ci.get("actions") == []:
        paths = _cro_cap("conversion_paths", 0.0, note_missing="", note="No conversion action was found on the tested pages.")
    else:
        paths = _cro_cap("conversion_paths", round(sum(pcts) / len(pcts), 1) if pcts else None, evidence=len(ci.get("actions") or []),
                         note=f"{routes_found} route type(s) found; mean pass rate over {len(pcts)} measured dimension(s).",
                         note_missing="Conversion routes were not discovered for this run.")

    tested: List[bool] = []
    for a in ci.get("actions") or []:
        if a.get("click_outcome"):
            tested.append(a["click_outcome"].startswith(("navigated", "opened_dialog", "changed_page")))
    for f in ci.get("forms") or []:
        if f.get("submits") in ("VERIFIED", "REQUEST_BLOCKED_BY_AUDIT", "NO_RESPONSE", "SUBMISSION_FAILED"):
            tested.append(f["submits"] not in ("NO_RESPONSE", "SUBMISSION_FAILED"))
    for i in ci.get("issues") or []:
        if i["issue_id"].split(":")[0] in ("mobile_menu", "modal_escape", "focus_not_visible", "no_skip_link", "broken_skip_link", "reflow"):
            tested.append(False)
    interactive = _cro_cap(
        "interactive_testing", round(sum(tested) / len(tested) * 100.0, 1) if (live_pages and tested) else None,
        evidence=len(tested), data_source="browser",
        note=f"{sum(tested)} of {len(tested)} browser interactions worked on {len(live_pages)} page(s).",
        note_missing="No page was tested in a live browser; static DOM inspection cannot show that interactions work.")

    funnel = ci.get("funnel") or {}
    stages = int(funnel.get("measured_stages") or 0)
    funnel_cap = _cro_cap("funnel_analytics", round(stages / 4 * 100.0, 1) if stages else None, evidence=stages, data_source="analytics",
                          status_missing="NOT_CONNECTED",
                          note=f"{stages} of 4 funnel stages measured by analytics (measurement coverage, not conversion performance).",
                          note_missing="No funnel stage was measured by connected analytics.")

    attribution = funnel.get("revenue_attribution") or {}
    if attribution.get("status") == "MEASURED":
        dims_avail = sum(1 for k in ("by_channel", "by_device", "by_landing_page") if attribution.get(k))
        revenue_cap = _cro_cap("revenue_attribution", round(dims_avail / 3 * 100.0, 1), evidence=dims_avail, data_source="analytics",
                               note_missing="", note=f"GA4 revenue attributed by {dims_avail} of 3 dimensions (channel, device, landing page). "
                                                      "Attribution coverage, not revenue performance.")
    else:
        revenue_cap = _cro_cap("revenue_attribution", None, data_source="analytics",
                               status_missing="NOT_CONNECTED" if attribution.get("status") in (None, "NOT_CONNECTED") else "CONNECTED_NOT_MEASURED",
                               note_missing=attribution.get("note") or "No revenue data from analytics.")

    ux = _cro_cap("ux_intelligence", ux_score, note="Measured UX category score; UX issues are listed with their evidence level.",
                  note_missing="No UX measurement recorded.")
    return [accessibility_capability(report), ux, paths, interactive, form_capability(report, legacy_forms), funnel_cap, revenue_cap]
