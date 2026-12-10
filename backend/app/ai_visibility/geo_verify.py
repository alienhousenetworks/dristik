"""Location verification for one observation.

Three separate questions, recorded separately:

1. What was requested (country / region / city / language)?
2. What was applied, and how (provider location parameter, provider country routing, prompt text,
   nothing)? A location parameter or a proxy exit country is a *request*: it is never treated as
   proof of where the answer was produced.
3. What in the response supports or contradicts the location?
   * the provider's own location field (``observed_country``), when an adapter has one;
   * local results the provider put on the page (Google local pack addresses);
   * cited sources on the country's domains (ccTLD);
   * the place, its currency or phone prefix named in the answer, counted only when the asked
     prompt did not itself name the place (otherwise the answer may simply repeat it);
   * other places named in the answer instead.

``evidence_strength``: strong (provider's own location field, or local results naming the place),
moderate (independent content signals), weak (only targeting, no signal), none (no geographic
control). The verdict never upgrades a request into a verification.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

from app.ai_visibility import geo_registry
from app.ai_visibility.sources import host_of

METHOD = "geo_evidence_v1"


def _mentions(text: str, terms: Iterable[str]) -> List[str]:
    found = []
    for t in terms:
        t = (t or "").strip()
        if len(t) >= 3 and re.search(rf"(?<![\w-]){re.escape(t)}(?![\w-])", text, re.I):
            found.append(t)
    return found


def verify(location: Dict[str, Any], *, answer: str, asked_prompt: str, cited_domains: Iterable[str],
           geo_status: str, applied: Optional[Dict[str, Any]], provider_meta: Optional[Dict[str, Any]],
           verified_geo: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    place = geo_registry.resolve(location)
    cc = place["country"]
    applied = applied or {"requested_level": place["level"], "level": "none", "mechanism": "none"}
    meta = provider_meta or {}
    text = answer or ""
    asked = asked_prompt or ""

    place_terms = list(dict.fromkeys(place.get("aliases") or []))
    if place["level"] == "city" and place.get("region"):
        place_terms.append(place["region"])
    country_terms = [place["country_name"]]
    named_in_prompt = bool(_mentions(asked, place_terms + (country_terms if place["level"] == "country" else [])))

    found_place = _mentions(text, place_terms)
    found_country = _mentions(text, country_terms)
    others: List[str] = []
    for term, city in geo_registry.all_place_terms():
        if city["name"] in (place.get("city") or "",) or term in found_place:
            continue
        if place["level"] == "country" and city["country"] == cc:
            continue
        if place["level"] == "region" and city["country"] == cc and city["region"] == place.get("region"):
            continue
        if city["name"] not in others and _mentions(text, [term]):
            others.append(city["name"])
    tlds = geo_registry.CCTLD.get(cc, ())
    domains = [d for d in dict.fromkeys(cited_domains) if d]
    local_domains = [d for d in domains if any(d.endswith(t) for t in tlds)]
    currency = _mentions(text, [c for c in geo_registry.CURRENCY.get(cc, ()) if c.isalpha()]) + [
        c for c in geo_registry.CURRENCY.get(cc, ()) if not c.isalpha() and c in text]
    phone = geo_registry.PHONE_PREFIX.get(cc)
    phone_hit = bool(phone and re.search(rf"\{phone}[\s-]?\d", text))
    local_results = meta.get("serp_local_results") or []
    local_text = " ".join(f"{r.get('title', '')} {r.get('description', '')}" for r in local_results if isinstance(r, dict))
    local_hits = _mentions(local_text, place_terms if place["level"] != "country" else country_terms + place_terms)

    signals: List[Dict[str, Any]] = []
    if verified_geo:
        signals.append({"signal": "provider_location_field", "supports": verified_geo.get("country") == cc,
                        "detail": f"Provider reported {verified_geo.get('country')} ({verified_geo.get('source')})."})
    if local_results:
        signals.append({"signal": "provider_local_results", "supports": bool(local_hits),
                        "detail": f"{len(local_results)} local result(s) on the page; "
                                  + (f"they name {', '.join(local_hits)}." if local_hits else "none names the requested place.")})
    if local_domains:
        signals.append({"signal": "local_domains_cited", "supports": True,
                        "detail": f"{len(local_domains)} of {len(domains)} cited domains use {', '.join(tlds)}: "
                                  + ", ".join(local_domains[:5])})
    if found_place and not named_in_prompt:
        signals.append({"signal": "place_named_in_answer", "supports": True, "detail": ", ".join(found_place)})
    elif found_place:
        signals.append({"signal": "place_named_in_answer", "supports": None,
                        "detail": "The answer names the place, but so did the prompt; not counted as evidence."})
    if place["level"] == "country" and found_country and not named_in_prompt:
        signals.append({"signal": "country_named_in_answer", "supports": True, "detail": ", ".join(found_country)})
    if currency:
        signals.append({"signal": "local_currency", "supports": True, "detail": ", ".join(dict.fromkeys(currency))})
    if phone_hit:
        signals.append({"signal": "local_phone_prefix", "supports": True, "detail": phone})
    if others:
        signals.append({"signal": "other_places_named", "supports": False, "detail": ", ".join(others[:8])})

    supporting = [s for s in signals if s["supports"] is True]
    contradicting = [s for s in signals if s["supports"] is False]
    strong = any(s["signal"] in ("provider_location_field", "provider_local_results") and s["supports"] for s in signals)
    if verified_geo and verified_geo.get("country") != cc:
        verdict = "provider_reports_other_location"
    elif supporting and contradicting:
        verdict = "mixed_signals"
    elif supporting:
        verdict = "consistent"
    elif contradicting:
        verdict = "contradicted"
    else:
        verdict = "no_location_signal"
    if applied.get("level") in ("none", None) and not applied.get("hinted_in_prompt"):
        strength = "none"
    elif strong:
        strength = "strong"
    elif supporting:
        strength = "moderate"
    else:
        strength = "weak"

    limitations = ["A location parameter, proxy or routing country is a request, not proof of where the answer "
                   "was produced."]
    if applied.get("mechanism") == "none":
        limitations.append("This engine has no location control: the answer is not specific to the requested place.")
    if applied.get("hinted_in_prompt") or applied.get("mechanism") == "prompt_hint":
        limitations.append("The location was stated in the prompt; the engine may only echo it.")
    rank = {"country": 1, "region": 2, "city": 3}
    if rank.get(applied.get("level") or "", 0) < rank.get(place["level"], 0) and applied.get("level") not in ("none", "prompt"):
        limitations.append(f"A {place['level']} was requested; only the {applied.get('level')} could be targeted.")
    if not place["registered"]:
        limitations.append("This place is not in the location registry; it cannot be sent as a provider location.")
    if named_in_prompt:
        limitations.append("The prompt names the place, so the answer naming it is not counted as evidence.")

    return {
        "method": METHOD,
        "requested": {k: place.get(k) for k in ("level", "country", "region", "city", "language")},
        "applied": applied, "geo_status": geo_status, "signals": signals, "verdict": verdict,
        "evidence_strength": strength, "limitations": limitations,
        "cited_domains": len(domains), "local_domains": local_domains[:10],
    }


def cited_domains_of(records: Iterable[Dict[str, Any]]) -> List[str]:
    return [r.get("domain") or host_of(r.get("url") or "") for r in records
            if r.get("state") in ("cited_inline", "cited_footnote")]
