"""Crawler identities that robots.txt can address, grouped by operator and purpose.

Purposes are kept apart on purpose: blocking an operator's training crawler does not block its
search crawler, and the other way round. ``user_fetch`` agents act on a person's request; several
operators state that robots.txt may not be applied to them, so a robots rule alone is not enforcement.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

TRAINING, SEARCH, USER_FETCH, SEARCH_ENGINE = "training", "search", "user_fetch", "search_engine"

PURPOSE_LABELS = {
    TRAINING: "Model training",
    SEARCH: "AI search and citations",
    USER_FETCH: "User-requested fetch",
    SEARCH_ENGINE: "Classic search engine (also feeds AI answers)",
}

_USER_FETCH_NOTE = ("Fetches on a person's request. The operator says robots.txt may not be applied to "
                    "user-initiated fetches; enforce a block with a WAF rule if it matters.")

CRAWLERS: List[Dict[str, Any]] = [
    {"token": "GPTBot", "operator": "OpenAI", "purpose": TRAINING,
     "effect": "Content may be used to train OpenAI models. Does not control ChatGPT search."},
    {"token": "OAI-SearchBot", "operator": "OpenAI", "purpose": SEARCH,
     "effect": "Pages can appear and be cited in ChatGPT search results."},
    {"token": "ChatGPT-User", "operator": "OpenAI", "purpose": USER_FETCH, "effect": "ChatGPT opens a page a user asked about.",
     "note": _USER_FETCH_NOTE},
    {"token": "ClaudeBot", "operator": "Anthropic", "purpose": TRAINING,
     "effect": "Content may be used to train Anthropic models."},
    {"token": "Claude-SearchBot", "operator": "Anthropic", "purpose": SEARCH,
     "effect": "Pages can be indexed and cited in Claude's search results."},
    {"token": "Claude-User", "operator": "Anthropic", "purpose": USER_FETCH, "effect": "Claude opens a page a user asked about.",
     "note": _USER_FETCH_NOTE},
    {"token": "PerplexityBot", "operator": "Perplexity", "purpose": SEARCH,
     "effect": "Pages can be indexed and cited in Perplexity answers."},
    {"token": "Perplexity-User", "operator": "Perplexity", "purpose": USER_FETCH,
     "effect": "Perplexity opens a page a user asked about.", "note": _USER_FETCH_NOTE},
    {"token": "Google-Extended", "operator": "Google", "purpose": TRAINING,
     "effect": "Controls use for Gemini training and grounding. Does not affect Google Search or AI Overviews.",
     "note": "Robots token only: there is no Google-Extended user agent in access logs."},
    {"token": "Googlebot", "operator": "Google", "purpose": SEARCH_ENGINE,
     "effect": "Google Search and AI Overviews. Blocking it removes the site from Google."},
    {"token": "Bingbot", "operator": "Microsoft", "purpose": SEARCH_ENGINE,
     "effect": "Bing search and Microsoft Copilot answers. Blocking it removes the site from Bing."},
    {"token": "Applebot-Extended", "operator": "Apple", "purpose": TRAINING,
     "effect": "Controls use for Apple model training. Does not affect Siri or Spotlight search.",
     "note": "Robots token only: Applebot does the crawling."},
    {"token": "Applebot", "operator": "Apple", "purpose": SEARCH_ENGINE, "effect": "Siri and Spotlight suggestions."},
    {"token": "Amazonbot", "operator": "Amazon", "purpose": SEARCH, "effect": "Alexa and Amazon answers."},
    {"token": "Meta-ExternalAgent", "operator": "Meta", "purpose": TRAINING, "effect": "Content may be used to train Meta models."},
    {"token": "Meta-ExternalFetcher", "operator": "Meta", "purpose": USER_FETCH, "effect": "Meta AI opens a page a user shared.",
     "note": _USER_FETCH_NOTE},
    {"token": "DuckAssistBot", "operator": "DuckDuckGo", "purpose": SEARCH, "effect": "DuckDuckGo AI-assisted answers."},
    {"token": "MistralAI-User", "operator": "Mistral", "purpose": USER_FETCH, "effect": "Le Chat opens a page a user asked about.",
     "note": _USER_FETCH_NOTE},
    {"token": "CCBot", "operator": "Common Crawl", "purpose": TRAINING,
     "effect": "Common Crawl's open dataset, used to train many models."},
    {"token": "Bytespider", "operator": "ByteDance", "purpose": TRAINING, "effect": "ByteDance model training."},
    {"token": "cohere-ai", "operator": "Cohere", "purpose": TRAINING, "effect": "Cohere model training."},
]
BY_TOKEN: Dict[str, Dict[str, Any]] = {c["token"].lower(): c for c in CRAWLERS}

# Agents whose loss hurts AI visibility directly (citations / answers).
RETRIEVAL_PURPOSES = (SEARCH, USER_FETCH, SEARCH_ENGINE)

_TOKEN_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-/]{0,63}$")


def get(token: str) -> Optional[Dict[str, Any]]:
    return BY_TOKEN.get((token or "").strip().lower())


def is_valid_token(token: str) -> bool:
    return bool(_TOKEN_RX.match((token or "").strip())) and token.strip() != "*"


def public() -> List[Dict[str, Any]]:
    return [{**c, "purpose_label": PURPOSE_LABELS[c["purpose"]], "note": c.get("note")} for c in CRAWLERS]


def by_operator() -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    for c in CRAWLERS:
        out.setdefault(c["operator"], []).append(c)
    return out
