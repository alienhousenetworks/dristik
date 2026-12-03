"""Google Tag Manager container inspection (CRO §6.6).

Reads the *published* container (``googletagmanager.com/gtm.js?id=GTM-…``), the same
public file every visitor's browser downloads. No GTM API access or credentials are used,
so it shows what is live, not drafts or workspace history.

Reports, per container: GA4 measurement IDs, the GA4 event names configured, Ads conversion
tags, custom HTML tags, and which auto-event listeners are present (form submit, link and
element clicks, element visibility, scroll, video, history). Coverage is then compared with
the conversion actions the lab found, so "forms exist but no form-submit or lead event is
configured" is an observed measurement gap, not a guess.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Sequence

GTM_ID_RX = re.compile(r"\bGTM-[A-Z0-9]{4,10}\b")
GA4_ID_RX = re.compile(r"\bG-[A-Z0-9]{6,12}\b")
_LISTENERS = {
    "__fsl": "form_submit", "__lcl": "link_click", "__cl": "click", "__evl": "element_visibility",
    "__sdl": "scroll_depth", "__ytl": "youtube", "__hl": "history_change", "__tl": "timer", "__jel": "js_error",
}
_TAG_KINDS = {
    "__googtag": "google_tag", "__gaawc": "ga4_config", "__ga4e": "ga4_event", "__gaawe": "ga4_event",
    "__awct": "ads_conversion", "__sp": "ads_remarketing", "__html": "custom_html", "__img": "custom_image",
    "__flc": "floodlight", "__fls": "floodlight", "__bzi": "linkedin_insight", "__hjtc": "hotjar",
}
LEAD_EVENT_RX = re.compile(r"lead|submit|sign_?up|register|contact|demo|quote|book|schedul|purchase|checkout|enquir|inquir", re.I)


def is_lead_event(name: str) -> bool:
    return bool(LEAD_EVENT_RX.search(name or ""))


def container_ids(html: str) -> Dict[str, List[str]]:
    text = html or ""
    return {"gtm": sorted(set(GTM_ID_RX.findall(text))), "ga4": sorted(set(GA4_ID_RX.findall(text)))}


def _resource(js: str) -> Optional[Dict[str, Any]]:
    """The container's ``data.resource`` object, decoded without executing any JavaScript."""
    idx = js.find('"resource"')
    if idx < 0:
        return None
    start = js.find("{", idx)
    if start < 0:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(js[start:])
        return obj if isinstance(obj, dict) else None
    except ValueError:
        return None


def _literal(value: Any, macros: Sequence[Any]) -> Optional[str]:
    """Resolve a vtp value: a string, or ["macro", n] pointing at a constant macro."""
    if isinstance(value, str):
        return value
    if isinstance(value, list) and len(value) == 2 and value[0] == "macro" and isinstance(value[1], int):
        m = macros[value[1]] if 0 <= value[1] < len(macros) else None
        if isinstance(m, dict) and m.get("function") == "__c" and isinstance(m.get("vtp_value"), str):
            return m["vtp_value"]
    return None


def parse_container(js: str, container_id: str = "") -> Dict[str, Any]:
    res = _resource(js)
    if res is None:
        return {"container_id": container_id, "status": "UNPARSEABLE",
                "note": "The container file was fetched but its tag data could not be read."}
    tags = [t for t in res.get("tags") or [] if isinstance(t, dict)]
    macros = res.get("macros") or []
    kinds: Dict[str, int] = {}
    listeners: List[str] = []
    events: List[str] = []
    ga4_ids = set(GA4_ID_RX.findall(js))
    for t in tags:
        fn = str(t.get("function") or "")
        if fn in _LISTENERS:
            listeners.append(_LISTENERS[fn])
            continue
        kind = _TAG_KINDS.get(fn, "template" if fn.startswith("__cvt_") else "other")
        kinds[kind] = kinds.get(kind, 0) + 1
        if kind == "ga4_event":
            name = _literal(t.get("vtp_eventName"), macros)
            if name:
                events.append(name)
        for key in ("vtp_tagId", "vtp_measurementId", "vtp_measurementIdOverride"):
            val = _literal(t.get(key), macros)
            if val and GA4_ID_RX.fullmatch(val):
                ga4_ids.add(val)
    events = sorted(set(events))
    return {
        "container_id": container_id,
        "status": "INSPECTED",
        "version": str(res.get("version") or ""),
        "ga4_measurement_ids": sorted(ga4_ids),
        "ga4_events": events,
        "lead_events": [e for e in events if is_lead_event(e)],
        "tag_types": kinds,
        "listeners": sorted(set(listeners)),
        "ads_conversion_tags": kinds.get("ads_conversion", 0),
        "custom_html_tags": kinds.get("custom_html", 0),
    }


def fetch_and_parse(container_id: str, timeout: float = 8.0, max_bytes: int = 4_000_000) -> Dict[str, Any]:
    """Fetch the public container file. Only googletagmanager.com is contacted."""
    import httpx

    if not GTM_ID_RX.fullmatch(container_id or ""):
        return {"container_id": container_id, "status": "INVALID_ID"}
    url = f"https://www.googletagmanager.com/gtm.js?id={container_id}"
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            r = client.get(url, headers={"User-Agent": "Mozilla/5.0 (compatible; Dristik audit)"})
        if r.status_code == 404:
            return {"container_id": container_id, "status": "NOT_PUBLISHED", "note": "GTM returned 404: the container is not published."}
        if r.status_code != 200:
            return {"container_id": container_id, "status": "FETCH_FAILED", "note": f"HTTP {r.status_code}"}
        return parse_container(r.text[:max_bytes], container_id)
    except Exception as exc:
        return {"container_id": container_id, "status": "FETCH_FAILED", "note": type(exc).__name__}


def measurement_coverage(containers: Sequence[Dict[str, Any]], page_ga4_ids: Sequence[str],
                         lead_forms: int, cta_actions: int, ga4_events_seen: Sequence[str] = ()) -> Dict[str, Any]:
    """What the published tags can measure, compared with what the site offers."""
    inspected = [c for c in containers if c.get("status") == "INSPECTED"]
    listeners = {x for c in inspected for x in c.get("listeners") or []}
    lead_events = {x for c in inspected for x in c.get("lead_events") or []} | {e for e in ga4_events_seen if is_lead_event(e)}
    ga4_ids = sorted({x for c in inspected for x in c.get("ga4_measurement_ids") or []} | set(page_ga4_ids))
    gaps: List[str] = []
    if not ga4_ids and not inspected:
        gaps.append("No GA4 measurement ID or published GTM container was found.")
    if lead_forms and not ({"form_submit"} & listeners) and not lead_events:
        gaps.append(f"{lead_forms} lead form(s) found, but no form-submit trigger or lead event is configured.")
    if cta_actions and not ({"click", "link_click"} & listeners):
        gaps.append(f"{cta_actions} conversion CTA(s) found, but no click trigger is configured, so CTA clicks are not tracked.")
    return {
        "containers": list(containers),
        "ga4_measurement_ids": ga4_ids,
        "lead_events_configured": sorted(lead_events),
        "listeners": sorted(listeners),
        "gaps": gaps,
        "note": "Inspected from the published container file. Draft workspaces, server-side tagging and consent settings are not visible this way.",
    }
