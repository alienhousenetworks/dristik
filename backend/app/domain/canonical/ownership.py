"""Single pillar-ownership rule shared by books, decks, narrators and counts.

Every finding has exactly ONE owner pillar (counted there) and zero or more linked pillars
(shown there, never counted twice). Before this module the narrator used its own
category-keyword filter and the books used title heuristics, so the same finding could be
"SEO" in one document and "GEO" in another.
"""

from __future__ import annotations

from typing import Any, List, Tuple

PILLARS = ("SEO", "GEO", "AEO", "CRO")


def classify_pillars(category: str, title: str) -> Tuple[str, Tuple[str, ...]]:
    cat = category.upper()
    t = title.lower()
    extra: List[str] = []
    if "alt text" in t or "alternative text" in t or ("image" in t and "accessib" in t):
        primary = "SEO"
        extra.append("CRO")
    elif _is_document_structure(t):
        # GEO-01: heading hierarchy / document outline is a WCAG 1.3.1 structure issue.
        # It is owned by CRO (accessibility). GEO is linked only when the title itself
        # says the structure blocks answer extraction; the heading alone does not justify it.
        primary = "CRO"
        extra.append("SEO")
        if any(k in t for k in ("extract", "passage", "citable", "citation", "answer engine", "ai engine", "llm")):
            extra.append("GEO")
    elif "wcag" in t or "accessib" in t or "contrast" in t or "keyboard" in t:
        primary = "CRO"
        if cat != "UX_CONVERSION":
            extra.append("SEO")
    elif cat == "UX_CONVERSION":
        primary = "CRO"
    elif cat == "TRUST_AUTHORITY":
        primary = "CRO"
        extra.append("GEO")
    elif cat == "EXTERNAL_AUTHORITY":
        primary = "GEO"
        extra += ["SEO", "AEO"]
    elif cat == "GEO":
        primary = "GEO"
        extra.append("AEO")
    elif cat == "AI_SEARCH":
        if any(k in t for k in ("faq", "question", "answer", "voice", "conversational", "citation", "snippet", "contradiction", "grounding")):
            primary = "AEO"
            extra.append("GEO")
        else:
            primary = "GEO"
            extra.append("AEO")
    elif cat == "SCHEMA":
        primary = "SEO"
        extra += ["GEO", "AEO"]
    elif cat == "COMPETITIVE":
        if any(k in t for k in ("meta description", " title", "h1", "heading")):
            primary = "SEO"
            if "claim" in t or "approved" in t or "proof" in t:
                extra += ["CRO", "GEO"]
            if "h1" in t:
                extra.append("GEO")
        elif any(k in t for k in ("claim", "proof", "pricing", "business model", "conversion", "buy now", "cart")):
            primary = "CRO"
            extra.append("GEO")
        else:
            primary = "GEO"
    else:
        primary = "SEO"
        if "cannibal" in t or "duplicate" in t:
            extra.append("GEO")
    return primary, tuple(p for p in dict.fromkeys(extra) if p != primary)


def _is_document_structure(t: str) -> bool:
    if "1.3.1" in t:
        return True
    if "heading" not in t and "outline" not in t:
        return False
    return any(k in t for k in ("outline", "hierarchy", "skipped", "skips", "heading level", "heading order",
                                "out of order", "document structure", "nested"))


def _v(finding: Any, key: str) -> str:
    val = finding.get(key) if isinstance(finding, dict) else getattr(finding, key, None)
    return str(getattr(val, "value", val) or "")


def owner_pillar(finding: Any) -> Tuple[str, Tuple[str, ...]]:
    """(owner, linked) for a raw finding record."""
    title = _v(finding, "title") or _v(finding, "finding_title") or _v(finding, "description")
    return classify_pillars(_v(finding, "category"), title)
