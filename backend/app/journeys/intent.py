"""Intent classification, facets and topic identification for questions (rule-based, explainable).

Intent is the searcher's primary goal; facets are what the question narrows on (pricing, features,
audience, geography, comparison). Every label carries the words that triggered it.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set

from app.research.strategy import tokens

METHOD = "intent_rules_v1"
INTENTS = {
    "comparison": "Comparison",
    "transactional": "Transactional",
    "navigational": "Navigational",
    "local": "Local",
    "commercial_investigation": "Commercial investigation",
    "informational": "Informational",
}
_RULES = [  # first match wins
    ("comparison", r"\b(?:vs\.?|versus|compar\w*|difference between|alternatives? to|better than)\b"),
    ("transactional", r"\b(?:buy|purchase|order|sign ?up|subscribe|free trial|book a demo|request a demo|get a quote|coupon|discount code|pricing page|download)\b"),
    ("navigational", r"\b(?:login|log in|sign in|official (?:site|website)|website|contact (?:number|details)|customer care number|app download)\b"),
    ("local", r"\b(?:near me|nearby|in my (?:area|city)|local)\b"),
    ("commercial_investigation", r"\b(?:best|top|leading|popular|recommend\w*|review\w*|which|good|affordable|cheap\w*|worth it|rated|for (?:startups?|small businesses?|smbs?|teams?|enterprises?|agencies|beginners))\b"),
]
_RX = [(k, re.compile(p, re.I)) for k, p in _RULES]
FACETS = {
    "pricing": r"\b(?:price\w*|pricing|cost\w*|affordable|cheap\w*|budget|free|plans?|fees?|expensive|value for money)\b",
    "features": r"\b(?:automation|automat\w+|integrat\w+|features?|api|reporting|analytics|dashboards?|workflows?)\b",
    "audience": r"\b(?:startups?|small business\w*|smbs?|teams?|enterprises?|agencies|freelancers?|beginners|developers|b2b|b2c|d2c)\b",
    "support": r"\b(?:customer support|support team|helpdesk|onboarding|service quality)\b",
    "trust": r"\b(?:reliable|reliability|secure|security|safe|trust\w*|reviews?|complaints?|legit)\b",
    "comparison": r"\b(?:vs\.?|versus|compar\w*|alternatives?|difference)\b",
}
_FACET_RX = {k: re.compile(p, re.I) for k, p in FACETS.items()}
# Words that describe a facet or an intent, not the subject of the question.
GENERIC = tokens("best top leading popular good great affordable cheap cheapest budget free price pricing cost plan plans "
                 "review reviews recommend recommended which compare comparison versus alternative alternatives difference "
                 "support supports supported business businesses company companies startup startups team teams enterprise "
                 "enterprises small large tool tools software service services solution solutions option options "
                 "provider providers platform platforms app apps has have good automation feature features need needs "
                 "indian india local near nearby use using like more most really worth get better login buy subscription")


def _places() -> Dict[str, str]:
    from app.workspace.markets import COUNTRIES

    out: Dict[str, str] = {}
    for code, (name, _, _) in COUNTRIES.items():
        out[name.lower()] = code
    out.update({"indian": "IN", "american": "US", "british": "GB", "uk": "GB", "usa": "US", "australian": "AU",
                "canadian": "CA", "german": "DE", "french": "FR", "singapore": "SG", "uae": "AE", "dubai": "AE"})
    return out


_PLACE_CACHE: Dict[str, str] = {}


def places_in(text: str) -> List[str]:
    if not _PLACE_CACHE:
        _PLACE_CACHE.update(_places())
    low = (text or "").lower()
    return sorted({code for name, code in _PLACE_CACHE.items() if re.search(rf"(?<![a-z]){re.escape(name)}(?![a-z])", low)})


def classify(query: str, *, brand_names: Sequence[str] = (), competitor_names: Sequence[str] = ()) -> Dict[str, Any]:
    q = (query or "").strip()
    intent, cue = "informational", None
    names = [n for n in list(brand_names) + list(competitor_names) if n and len(n) >= 2]
    named = [n for n in names if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", q, re.I)]
    for key, rx in _RX:
        m = rx.search(q)
        if m:
            if key == "navigational" and not named:
                continue  # "website" etc. only means navigation when a company is named
            intent, cue = key, m.group(0)
            break
    if intent == "informational" and len(named) >= 2:
        intent, cue = "comparison", " and ".join(named[:2])
    geo = places_in(q)
    if intent == "informational" and geo:
        intent, cue = "local", ", ".join(geo)
    facets = {k: m.group(0) for k, rx in _FACET_RX.items() if (m := rx.search(q))}
    if geo:
        facets["geography"] = ", ".join(geo)
    return {"intent": intent, "intent_label": INTENTS[intent], "cue": cue, "facets": facets, "named_entities": named,
            "method": METHOD}


def topic_tokens(query: str) -> Set[str]:
    """Subject words of a question: tokens without facet / intent vocabulary or place names."""
    places = set(_PLACE_CACHE or _places())
    return {t for t in tokens(query) if t not in GENERIC and t not in places and not t.isdigit()}


def topic_of(queries: Iterable[str]) -> Dict[str, Any]:
    """Shared topic of a set of related questions: subject words used by at least half of them."""
    qs = [q for q in queries if q]
    counts: Counter = Counter()
    for q in qs:
        counts.update(topic_tokens(q))
    if not counts:
        return {"topic": None, "terms": []}
    need = max(1, len(qs) // 2)
    core = [w for w, n in counts.most_common() if n >= need][:3] or [w for w, _ in counts.most_common(2)]
    return {"topic": " ".join(core), "terms": core}


def key(text: str) -> str:
    """Normalised form used to match the same question across sources."""
    t = re.sub(r"[^\w\s]", " ", (text or "").lower())
    return re.sub(r"\s+", " ", t).strip()[:300]


def facet_shift(parent: Dict[str, Any], child: Dict[str, Any]) -> Dict[str, Any]:
    """How a follow-up question narrows or changes the previous one."""
    added = sorted(set(child["facets"]) - set(parent["facets"]))
    return {"intent_changed": parent["intent"] != child["intent"], "from": parent["intent"], "to": child["intent"],
            "narrows_by": added}


def similar(a: str, b: str, threshold: float = 0.5) -> bool:
    ta, tb = tokens(a), tokens(b)
    return bool(ta and tb) and len(ta & tb) / len(ta | tb) >= threshold


def best_match(text: str, candidates: Sequence[str]) -> Optional[str]:
    ta = tokens(text)
    best, score = None, 0.0
    for c in candidates:
        tc = tokens(c)
        if ta and tc:
            s = len(ta & tc) / len(ta | tc)
            if s > score:
                best, score = c, s
    return best if score >= 0.5 else None
