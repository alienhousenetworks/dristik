"""Shared fact vocabulary: claim categories and comparable values in a sentence.

Used by document claim extraction (to propose claims) and by FactCheck (to compare an AI statement
with approved claims). Values are typed and normalized so "₹49,999" equals "Rs 49999" and
"10,000+ customers" equals "10000 clients", while a year never matches a price.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

CATEGORIES = {
    "company": "Company information", "founder": "Founder information",
    "product_specification": "Product specifications", "pricing": "Pricing", "certification": "Certifications",
    "award": "Awards", "customer_statistics": "Customer statistics", "performance": "Performance claims",
    "geographic_coverage": "Geographic coverage", "policy": "Policies", "partnership": "Partnerships",
}
ISSUE_BY_CATEGORY = {
    "company": "incorrect_company_info", "founder": "incorrect_founder_info", "pricing": "incorrect_pricing",
    "product_specification": "incorrect_product_spec", "certification": "incorrect_certification",
    "partnership": "false_partnership", "geographic_coverage": "incorrect_availability",
    "policy": "incorrect_company_info", "award": "incorrect_company_info", "customer_statistics": "incorrect_company_info",
    "performance": "incorrect_product_spec",
}
ISSUE_LABELS = {
    "incorrect_company_info": "Incorrect company information", "incorrect_founder_info": "Incorrect founder information",
    "incorrect_pricing": "Incorrect pricing", "incorrect_product_spec": "Incorrect product specifications",
    "outdated_services": "Outdated services", "incorrect_certification": "Incorrect certifications",
    "false_partnership": "False partnerships", "incorrect_availability": "Incorrect availability",
    "missing_information": "Missing important information", "misleading_comparison": "Misleading competitive comparison",
    "impersonation": "Possible impersonation",
}

_CAT_RULES = [  # first match wins; order matters
    ("founder", r"\b(?:founders?|co-?found\w*|founded by|ceo|chief executive|managing director|started by)\b"),
    ("certification", r"\b(?:certif\w+|iso[\s-]?\d{4,5}|soc\s?[12]|gdpr|hipaa|pci[\s-]?dss|accredit\w+|compliant|cmmi)\b"),
    ("award", r"\b(?:award\w*|winner|won|recogni[sz]ed|ranked|named (?:a|one of|the))\b"),
    ("partnership", r"\b(?:partner\w*|alliance|reseller|integrat\w+ with|affiliated|authori[sz]ed)\b"),
    ("pricing", r"(?:[$€£₹]|\brs\.?\s?\d|\binr\b|\busd\b|\bpric\w+|\bcost\w*|\bfees?\b|\bper month\b|/mo\b|\bfree (?:plan|trial|tier)\b|\bsubscription\b)"),
    ("customer_statistics", r"\b(?:customers|clients|users|brands|businesses|companies|projects)\b"),
    ("performance", r"\b(?:uptime|%|percent|roi|increase\w*|improv\w+|faster|reduc\w+|growth|results?)\b"),
    ("geographic_coverage", r"\b(?:offices? in|headquarter\w*|based in|located in|serv(?:es|ing) (?:clients )?in|available in|countries|cities|operat\w+ in|presence in)\b"),
    ("policy", r"\b(?:polic\w+|refund|guarantee|warranty|terms|cancel\w*|money[- ]back|privacy|sla)\b"),
    ("product_specification", r"\b(?:features?|supports?|integrat\w+|api|module|specification|capacit\w+|version|platform|offers?|provides?|services?)\b"),
    ("company", r"\b(?:founded|company|agency|firm|employees|team of|staff|registered|incorporated|established|since|subsidiary|owned by|acquired)\b"),
]
_CAT_RULES.insert(1, ("company", r"\b(?:founded|established|incorporated|headquartered)\b"))
_CAT_RX = [(c, re.compile(p, re.I)) for c, p in _CAT_RULES]

_CURRENCY = {"$": "USD", "usd": "USD", "€": "EUR", "eur": "EUR", "£": "GBP", "gbp": "GBP", "₹": "INR", "rs": "INR",
             "rs.": "INR", "inr": "INR"}
_MONEY = re.compile(r"(?P<cur>[$€£₹]|\b(?:rs\.?|inr|usd|eur|gbp)\s?)\s?(?P<num>\d[\d,]*(?:\.\d+)?)\s?(?P<mult>k|lakh|crore|million|m|bn|billion)?\b", re.I)
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s?(?:%|percent\b)", re.I)
_YEAR = re.compile(r"\b(?:in|since|founded|established|est\.?|from|launched|started)\s+(?:in\s+)?((?:19|20)\d\d)\b", re.I)
_COUNT = re.compile(r"\b(\d[\d,]*(?:\.\d+)?)\s?(\+|k\+?|m\+?)?\s+(?:happy\s+|active\s+|satisfied\s+)?"
                    r"(customers|clients|users|brands|businesses|companies|employees|staff|people|projects|countries|"
                    r"cities|offices|locations|integrations|reviews|years)\b", re.I)
_CERT = re.compile(r"\b(iso[\s-]?\d{4,5}(?::\d{4})?|soc\s?[12](?:\s?type\s?(?:i{1,2}|[12]))?|gdpr|hipaa|pci[\s-]?dss|"
                   r"cmmi(?:\s?level\s?\d)?|google (?:premier )?partner|meta business partner|hubspot \w+ partner|"
                   r"b corp|cyber essentials(?: plus)?)\b", re.I)
_PERSON = re.compile(r"\b(?:(?:co-?)?founded(?: in (?:19|20)\d\d)? by|started by|ceo(?: is)?|founder(?: is)?|chief executive(?: is)?|"
                     r"led by|managing director(?: is)?)[\s,]+((?:[A-Z][a-z'’.-]+\s?){1,3}(?:\band\b\s(?:[A-Z][a-z'’.-]+\s?){1,3})?)")
_PARTNER = re.compile(r"\b(?:partner(?:ed|s|ship)? with|an? (?:official |certified |authori[sz]ed )?partner of|"
                      r"reseller of|alliance with)\s+((?:[A-Z][\w&.-]*\s?){1,4})")
_PARTNER_SUFFIX = re.compile(r"\b((?:[A-Z][\w&.-]*\s){1,3})(?:Premier\s)?Partner\b")
_STOP = set("the a an and or of for to in on with by is are was were be been it its this that their they as at from "
            "our your we you has have had also more most very can will which who what when where about into than over".split())
_MULT = {"k": 1e3, "lakh": 1e5, "crore": 1e7, "million": 1e6, "m": 1e6, "bn": 1e9, "billion": 1e9}
_COUNT_NOUN = {"clients": "customers", "users": "customers", "brands": "customers", "businesses": "customers",
               "companies": "customers", "staff": "employees", "people": "employees", "locations": "offices"}


def category_of(text: str) -> Optional[str]:
    for cat, rx in _CAT_RX:
        if rx.search(text):
            return cat
    return None


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _fmt(n: float) -> str:
    return str(int(n)) if n == int(n) else f"{n:g}"


def values(text: str, *, places: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """Typed, normalized values in ``text``: money, percent, year, count, certification, person, partner, place."""
    out: List[Dict[str, Any]] = []
    taken: List[tuple] = []

    def add(kind: str, raw: str, norm: str, span: tuple) -> None:
        if any(span[0] < e and s < span[1] for s, e in taken):
            return
        taken.append(span)
        out.append({"type": kind, "raw": raw.strip(), "norm": norm})

    for m in _MONEY.finditer(text):
        cur = _CURRENCY.get(m.group("cur").strip().lower(), "?")
        n = _num(m.group("num")) * _MULT.get((m.group("mult") or "").lower(), 1)
        add("money", m.group(0), f"{cur}:{_fmt(n)}", m.span())
    for m in _PERCENT.finditer(text):
        add("percent", m.group(0), _fmt(_num(m.group(1))), m.span())
    for m in _YEAR.finditer(text):
        add("year", m.group(1), m.group(1), m.span(1))
    for m in _COUNT.finditer(text):
        n = _num(m.group(1)) * (1e3 if (m.group(2) or "").lower().startswith("k") else 1e6 if (m.group(2) or "").lower().startswith("m") else 1)
        noun = m.group(3).lower()
        add("count", m.group(0), f"{_COUNT_NOUN.get(noun, noun)}:{_fmt(n)}{'+' if '+' in (m.group(2) or '') else ''}", m.span())
    for m in _CERT.finditer(text):
        add("certification", m.group(1), re.sub(r"[\s-]", "", m.group(1).lower()), m.span())
    for m in _PERSON.finditer(text):
        name = m.group(1).strip().rstrip(".")
        for part in re.split(r"\s+and\s+", name):
            if part:
                add("person", part, part.lower(), (m.start(1) + name.find(part), m.start(1) + name.find(part) + len(part)))
    for rx in (_PARTNER, _PARTNER_SUFFIX):
        for m in rx.finditer(text):
            name = m.group(1).strip().rstrip(".,")
            if name and name.lower() not in _STOP:
                add("partner", name, name.lower(), m.span(1))
    for p in places or []:
        for m in re.finditer(rf"(?<![\w-]){re.escape(p)}(?![\w-])", text, re.I):
            add("place", m.group(0), p.lower(), m.span())
    return out


def stems(text: str, exclude: Set[str] = frozenset()) -> Set[str]:
    """Crude stems for relevance: first five letters of content words ("founded" ~ "founding")."""
    return {w[:5] for w in re.findall(r"[a-z][a-z'-]{3,}", text.lower()) if w not in _STOP and w[:5] not in exclude}


def money_equal(a: str, b: str) -> bool:
    ca, va = a.split(":")
    cb, vb = b.split(":")
    return ca == cb and abs(float(va) - float(vb)) < 0.005 * max(1.0, float(vb))


def count_compatible(ai: str, claim: str) -> Optional[bool]:
    """``customers:500+`` vs ``customers:450``. None when nouns differ or the comparison is not decidable.

    Claim "500+" (a floor): AI 500 or "500+" agrees; below 500 contradicts; above 500 is undecidable.
    Claim "500" (exact): equal agrees; AI "400+" is consistent (a lower floor); anything else contradicts."""
    na, va = ai.split(":")
    nc, vc = claim.split(":")
    if na != nc:
        return None
    a, c = float(va.rstrip("+")), float(vc.rstrip("+"))
    if claim.endswith("+"):
        return True if a == c else False if a < c else None
    if ai.endswith("+"):
        return a <= c
    return a == c


def same(a: Dict[str, Any], b: Dict[str, Any]) -> Optional[bool]:
    """True/False when two values of the same type are comparable, None when they are not."""
    if a["type"] != b["type"]:
        return None
    if a["type"] == "money":
        return money_equal(a["norm"], b["norm"]) if a["norm"].split(":")[0] == b["norm"].split(":")[0] else None
    if a["type"] == "count":
        return count_compatible(a["norm"], b["norm"])
    if a["type"] == "percent":
        return abs(float(a["norm"]) - float(b["norm"])) < 0.05
    if a["type"] in ("person", "partner"):
        x, y = a["norm"], b["norm"]
        return x == y or x in y or y in x or x.split()[-1] == y.split()[-1]
    return a["norm"] == b["norm"]


def place_names() -> List[str]:
    """Cities, regions and countries known to the location registry (for availability claims)."""
    from app.ai_visibility import geo_registry

    names = {c["name"] for c in geo_registry.CITIES}
    names |= {r for regions in geo_registry.REGIONS.values() for r in regions}
    names |= {v[0] for v in geo_registry.COUNTRIES.values()}
    return sorted(names, key=len, reverse=True)
