"""Unbranded discovery prompts for the public grader.

The prompts are fixed templates around one short topic phrase, either inferred from the homepage
title or typed by the visitor. A visitor cannot send free text to an AI engine: the topic is
validated (letters, digits, spaces, a few joiners, at most eight words) and must not contain the
brand, so the measurement asks "does AI recommend this site for its category", not "does AI know
this brand".
"""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

_TEMPLATES = (
    "What are the best options for {topic}?",
    "Which companies or websites would you recommend for {topic}?",
    "How do I choose a good provider for {topic}?",
    "What are the top-rated {topic} services right now?",
    "Where can I find reliable information about {topic}?",
)
_SPLIT = re.compile(r"\s*(?:\||–|—|·|•|::|\s-\s|:)\s*")
_ALLOWED = re.compile(r"^[a-z0-9][a-z0-9 &'\-]{2,59}$")
_GENERIC = {
    "home", "homepage", "home page", "welcome", "official site", "official website", "index", "main page",
    "login", "sign in", "untitled", "coming soon", "page not found", "404",
}
_STOP_EDGES = {"the", "a", "an", "and", "or", "of", "for", "to", "with", "in", "on", "your", "our", "best"}


class InvalidTopic(ValueError):
    pass


def brand_tokens(domain: str) -> List[str]:
    """Tokens a prompt must not contain: the registrable label and its 4+ char sub-words."""
    labels = [lab for lab in domain.lower().split(".") if lab]
    while len(labels) > 1 and (labels[-1] in {"com", "net", "org", "io", "ai", "co", "uk", "in", "app", "dev"} or len(labels[-1]) <= 2):
        labels.pop()
    root = labels[-1] if labels else domain.lower()
    tokens = {root, root.replace("-", ""), root.replace("-", " ")}
    tokens.update(part for part in root.split("-") if len(part) >= 4)
    return sorted((t for t in tokens if len(t) >= 3), key=len, reverse=True)


def _clean(text: str) -> str:
    text = re.sub(r"[^\w\s&'\-]", " ", (text or "").lower())
    text = re.sub(r"_", " ", text)
    words = text.split()
    while words and words[0] in _STOP_EDGES:
        words.pop(0)
    while words and words[-1] in _STOP_EDGES:
        words.pop()
    return " ".join(words)


def _contains_brand(text: str, tokens: List[str]) -> bool:
    low = text.lower()
    compact = low.replace(" ", "").replace("-", "")
    return any(re.search(rf"\b{re.escape(t)}\b", low) or (len(t) >= 5 and t.replace(" ", "") in compact) for t in tokens)


def validate_topic(raw: str, domain: str) -> str:
    topic = _clean(raw)
    if not topic or not _ALLOWED.match(topic) or len(topic.split()) > 8 or len(topic.split()) < 1:
        raise InvalidTopic("Describe the category in 1 to 8 plain words, for example \"crm for small business\".")
    if re.search(r"https?|www\.|\.[a-z]{2,6}\b", raw.lower()):
        raise InvalidTopic("Use words that describe the category, not a link or a domain.")
    if _contains_brand(topic, brand_tokens(domain)):
        raise InvalidTopic("Leave your brand name out of the topic; the check asks whether AI recommends you without it.")
    return topic


def infer_topic(title: Optional[str], description: Optional[str], domain: str) -> Tuple[Optional[str], Optional[str]]:
    """``(topic, source)`` from the homepage title, then the meta description; ``(None, None)`` if unsure."""
    tokens = brand_tokens(domain)
    candidates: List[Tuple[str, str]] = []
    for part in _SPLIT.split(title or ""):
        cleaned = _clean(part)
        if cleaned and cleaned not in _GENERIC and not _contains_brand(cleaned, tokens):
            candidates.append((cleaned, "homepage_title"))
    if not candidates and description:
        first = re.split(r"[.!?]", description)[0]
        for part in _SPLIT.split(first):
            cleaned = _clean(part)
            if cleaned and not _contains_brand(cleaned, tokens):
                words = cleaned.split()
                if 2 <= len(words) <= 8:
                    candidates.append((cleaned, "meta_description"))
    for text, source in sorted(candidates, key=lambda c: -len(c[0].split())):
        words = text.split()
        if 2 <= len(words) <= 8 and _ALLOWED.match(text):
            return text, source
    return None, None


def build_prompts(topic: str, count: int) -> List[str]:
    return [t.format(topic=topic) for t in _TEMPLATES[:max(1, min(count, len(_TEMPLATES)))]]
