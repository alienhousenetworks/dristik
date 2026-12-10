"""AI shopping surfaces and what each collection method can actually observe.

Per field, a method's capability is one of:

* ``EXPOSED``       – the method always reveals it (e.g. the order of products in a response);
* ``IF_PRESENT``    – the method returns it when the surface shows it, but its schema is not documented
                      as always carrying it, so its absence proves nothing;
* ``UNOBSERVABLE``  – the method cannot see it at all.

Per observation each field becomes ``OBSERVED``, ``NOT_IN_RESPONSE`` (the method could carry it, this
response did not) or ``UNOBSERVABLE``. Nothing is filled in for an unobservable field.
"""
from __future__ import annotations

from typing import Any, Dict, List

FIELDS = {
    "product_cards": "Product cards",
    "mentions": "Product mentions in the answer",
    "recommendations": "Recommended products",
    "position": "Product position",
    "price": "Price",
    "image": "Product image",
    "merchant": "Merchant name",
    "purchase_link": "Purchase link",
    "availability": "Availability",
    "purchase_action": "Purchase action (buy / checkout button)",
}
EXPOSED, IF_PRESENT, UNOBSERVABLE = "EXPOSED", "IF_PRESENT", "UNOBSERVABLE"
OBSERVED, NOT_IN_RESPONSE = "OBSERVED", "NOT_IN_RESPONSE"

_ALL_UNOBSERVABLE = {f: UNOBSERVABLE for f in FIELDS}
_SERP_CARDS = {"product_cards": EXPOSED, "mentions": EXPOSED, "recommendations": EXPOSED, "position": EXPOSED,
               "price": IF_PRESENT, "image": IF_PRESENT, "merchant": IF_PRESENT, "purchase_link": IF_PRESENT,
               "availability": IF_PRESENT, "purchase_action": UNOBSERVABLE}

SURFACES: Dict[str, Dict[str, Any]] = {
    "chatgpt_shopping": {
        "name": "ChatGPT Shopping", "vendor": "OpenAI", "provider": "dataforseo",
        "method": "DataForSEO ChatGPT LLM Scraper (the ChatGPT web interface, with its product cards)",
        "path": "/v3/ai_optimization/chat_gpt/llm_scraper/live/advanced",
        "capabilities": {**_SERP_CARDS, "purchase_action": IF_PRESENT},
        "note": "Product cards come from the chat_gpt_products element (merchant names, Google Shopping product ids). "
                "Fields the provider does not document as always present are recorded only when they appear.",
    },
    "google_ai_mode_shopping": {
        "name": "Google AI Mode Shopping", "vendor": "Google", "provider": "dataforseo",
        "method": "DataForSEO Google AI Mode results (ai_overview_shopping elements)",
        "path": "/v3/serp/google/ai_mode/live/advanced",
        "capabilities": dict(_SERP_CARDS),
        "note": "Shopping elements carry title, price, seller, link, image and rating when Google shows them. "
                "Buy buttons are not part of the data.",
    },
    "google_ai_overview_shopping": {
        "name": "Google AI Overview products", "vendor": "Google", "provider": "dataforseo",
        "method": "DataForSEO Google results page (AI Overview and its shopping elements)",
        "path": "/v3/serp/google/organic/live/advanced",
        "capabilities": dict(_SERP_CARDS),
        "note": "Only the AI Overview block is read; ordinary Google Shopping ads and listings are not AI recommendations.",
    },
    "perplexity_shopping": {
        "name": "Perplexity Shopping", "vendor": "Perplexity", "provider": "engine:perplexity",
        "method": "Perplexity answer (Sonar API, or the consumer UI if configured): products named in the text",
        "path": None,
        "capabilities": {**_ALL_UNOBSERVABLE, "mentions": EXPOSED, "recommendations": EXPOSED, "position": EXPOSED,
                         "price": IF_PRESENT, "purchase_link": IF_PRESENT},
        "note": "No supported method returns Perplexity's shopping cards, images, merchants or buy buttons. "
                "Products are read from the answer text; prices only when written in the answer.",
    },
    "amazon_rufus": {
        "name": "Amazon Rufus (Alexa for Shopping)", "vendor": "Amazon", "provider": None,
        "method": None, "path": None, "capabilities": dict(_ALL_UNOBSERVABLE),
        "note": "Amazon offers no API for Rufus (renamed Alexa for Shopping in May 2026), and Dristik does not run "
                "logged-in Amazon sessions. Rufus output is not observed, so no Rufus visibility is reported. "
                "Use the Amazon Listing Optimizer to improve the listing content Rufus reads.",
    },
}
DEFAULT_SURFACES = ["chatgpt_shopping", "google_ai_mode_shopping", "perplexity_shopping"]


def surface(key: str) -> Dict[str, Any]:
    if key not in SURFACES:
        raise ValueError(f"Unknown shopping surface '{key}'.")
    return SURFACES[key]


def public() -> List[Dict[str, Any]]:
    return [{"key": k, "name": s["name"], "vendor": s["vendor"], "method": s["method"], "note": s["note"],
             "observable": s["method"] is not None, "capabilities": s["capabilities"]} for k, s in SURFACES.items()]


_ROW_FIELD = {"price": "price", "image": "image_url", "merchant": "merchant", "purchase_link": "url",
              "availability": "availability", "purchase_action": "purchase_action"}


def field_status(key: str, rows: List[Dict[str, Any]], answer_text: str) -> Dict[str, str]:
    """Per-field status for one observation, from the method's capabilities and what the response held."""
    caps = SURFACES[key]["capabilities"]
    cards = [r for r in rows if r["display"] == "product_card"]
    out: Dict[str, str] = {}
    for f, cap in caps.items():
        if cap == UNOBSERVABLE:
            out[f] = UNOBSERVABLE
            continue
        if f == "product_cards":
            present = bool(cards)
        elif f == "mentions":
            present = any(r["display"] == "text_mention" for r in rows)
        elif f == "recommendations":
            present = any((r.get("checks") or {}).get("recommended") for r in rows)
        elif f == "position":
            present = any(r.get("position") for r in rows)
        elif f == "purchase_action":
            present = any(r.get("purchase_action") == "checkout" for r in rows)
        else:
            present = any(r.get(_ROW_FIELD[f]) for r in rows)
        out[f] = OBSERVED if present else NOT_IN_RESPONSE
    return out
