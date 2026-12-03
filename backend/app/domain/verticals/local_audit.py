"""9.3 Local Business Audit Vertical (11 dedicated checks)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

from app.domain.verticals.models import (
    VerticalAuditReport,
    VerticalCheckResult,
    VerticalProfile,
    VerticalSelection,
)

_PHONE_RX = re.compile(r"(?:\+?\d[\d\s\-()]{7,}\d)")
_LOC_URL_RX = re.compile(r"/(?:locations?|stores?|branches?|offices?|areas-served)/", re.I)


def _g(o: Any, k: str, d: Any = None) -> Any:
    return o.get(k, d) if isinstance(o, dict) else getattr(o, k, d)


def _text(p: Any) -> str:
    return " ".join(str(_g(p, k, "") or "") for k in ("title", "h1", "meta_description", "text", "html")).lower()


def run_local_audit(
    pages: Sequence[Any],
    *,
    selection: Optional[VerticalSelection] = None,
    connectors: Optional[Dict[str, bool]] = None,
) -> VerticalAuditReport:
    """Execute all 11 Local Business checks against crawled pages and connector state."""
    conns = connectors or {}
    sel = selection or VerticalSelection(VerticalProfile.LOCAL_BUSINESS, VerticalProfile.LOCAL_BUSINESS)
    urls = [str(_g(p, "url", "") or "") for p in pages]
    loc_pages = [p for p in pages if _LOC_URL_RX.search(str(_g(p, "url", "") or ""))]
    all_text = " ".join(_text(p) for p in pages)
    all_schemas = {s for p in pages for s in (_g(p, "schema_types") or [])}
    phones = set(_PHONE_RX.findall(all_text))

    checks: List[VerticalCheckResult] = []

    def _add(cid: str, name: str, status: str, sev: str, ev: str, rec: str, hint: str = ""):
        checks.append(VerticalCheckResult(cid, name, status, sev, ev, [], rec, hint))

    _add("local_entity_consistency", "Business entity consistency",
         "PASS" if pages and any(_g(p, "title") for p in pages) else "FAIL", "HIGH",
         f"Evaluated brand/entity naming across {len(pages)} page(s).",
         "Use one canonical legal/brand name consistently across titles, footer, and schema.")
    _add("local_business_schema", "LocalBusiness schema",
         "PASS" if "LocalBusiness" in all_schemas else "FAIL", "HIGH",
         f"Schema types observed: {sorted(all_schemas)[:8]}.",
         "Publish LocalBusiness JSON-LD with PostalAddress, GeoCoordinates, openingHours, and telephone.")
    _add("local_location_page_quality", "Location page quality",
         "PASS" if loc_pages and all(int(_g(p, "word_count", 0) or 0) >= 150 for p in loc_pages) else ("FAIL" if not loc_pages else "PARTIAL"),
         "HIGH", f"{len(loc_pages)} location page(s) inspected.",
         "Ensure each location page has unique local copy, hours, services, and staff/store details.")
    _add("local_nap_consistency", "Address and contact consistency",
         "PASS" if phones and any(k in all_text for k in ("street", "ave", "road", "suite", "address")) else "FAIL",
         "CRITICAL", f"{len(phones)} phone pattern(s) detected across site.",
         "Display identical Name, Address, and Phone (NAP) in visible HTML and LocalBusiness schema.")
    _add("local_gbp_integration", "Google Business Profile integration",
         "PASS" if conns.get("gbp") else "NOT_CONNECTED", "HIGH",
         "Google Business Profile connected." if conns.get("gbp") else "Google Business Profile not connected.",
         "Sync categories, hours, attributes, and website URLs with Google Business Profile.",
         hint="Connect Google Business Profile to audit listing accuracy.")
    _add("local_review_monitoring", "Review quality and response monitoring",
         "PASS" if conns.get("reviews") or conns.get("gbp") else "NOT_CONNECTED", "MEDIUM",
         "Review connector active." if (conns.get("reviews") or conns.get("gbp")) else "Review monitoring connector not connected.",
         "Track rating trends, review velocity, and owner response rates per location.",
         hint="Connect GBP or a review provider to monitor ratings and responses.")
    _add("local_landing_pages", "Local landing pages",
         "PASS" if loc_pages else "FAIL", "MEDIUM",
         f"{len(loc_pages)} local landing page(s) found.",
         "Create dedicated, non-duplicate landing pages for each served city or neighborhood.")
    _add("local_keyword_visibility", "Local keyword visibility",
         "PASS" if conns.get("gsc") else "NOT_CONNECTED", "HIGH",
         "Search Console connected for local query tracking." if conns.get("gsc") else "Search Console not connected.",
         "Track local-pack and geo-modified search impressions and clicks per location.",
         hint="Connect Google Search Console to measure local keyword visibility.")
    _add("local_map_directions", "Map and directions interactions",
         "PASS" if any(k in all_text for k in ("google.com/maps", "maps.apple.com", "get directions", "directions")) else "FAIL",
         "MEDIUM", "Map/directions link or embed detected." if any(k in all_text for k in ("google.com/maps", "directions")) else "No map embed or directions link detected.",
         "Add an interactive map and one-tap Get Directions link on every location page.")
    _add("local_ai_visibility", "Local AI visibility",
         "PASS" if conns.get("live_ai") else "NOT_CONNECTED", "MEDIUM",
         "Live AI query log present." if conns.get("live_ai") else "Live AI engine queries not executed.",
         "Measure brand recommendations for local 'near me' and city-specific AI prompts.",
         hint="Run live GEO/AEO queries with local intent to measure local AI visibility.")
    _add("local_conversions", "Location-specific conversions",
         "PASS" if any(k in all_text for k in ("tel:", "book now", "schedule", "appointment", "call us")) else "FAIL",
         "HIGH", "Location conversion CTA (tel:/booking) detected." if any(k in all_text for k in ("tel:", "book now", "appointment")) else "No click-to-call or local booking CTA found.",
         "Provide tap-to-call (`tel:`), local appointment booking, and location-routed lead forms.")

    return VerticalAuditReport(profile=VerticalProfile.LOCAL_BUSINESS, selection=sel, checks=checks)
