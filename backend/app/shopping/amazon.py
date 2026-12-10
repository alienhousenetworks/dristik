"""Amazon listing content analysis (for Rufus / Alexa for Shopping, which reads the listing).

Rufus output itself is not observed (no API), so nothing here reports Rufus visibility: every analysis
carries ``rufus_visibility: UNOBSERVABLE``. What is measured is the listing content the customer
supplies (pasted or CSV), checked for completeness, consistency and accuracy against the catalogue and
the Brand Knowledge Vault.
"""
from __future__ import annotations

import csv
import io
import re
from typing import Any, Dict, List

from app.shopping import matching, store

MARKETPLACES = {"amazon.com": "US", "amazon.in": "IN", "amazon.co.uk": "GB", "amazon.de": "DE", "amazon.ca": "CA",
                "amazon.com.au": "AU", "amazon.fr": "FR", "amazon.it": "IT", "amazon.es": "ES", "amazon.co.jp": "JP",
                "amazon.ae": "AE", "amazon.sg": "SG", "amazon.com.mx": "MX", "amazon.com.br": "BR", "amazon.nl": "NL"}
TITLE_MAX = 200
BULLETS = 5
BULLET_MAX = 500
PROMO = re.compile(r"\b(best[- ]?seller|best|cheapest|sale|discount|free shipping|guarantee[d]?|#1|top[- ]rated|limited time|hot deal)\b", re.I)
CORE_SPECS = {
    "brand": ("brand", "manufacturer"),
    "model": ("model", "model number", "model_number", "item model number", "part number", "mpn"),
    "dimensions": ("dimensions", "product dimensions", "item dimensions", "size", "length"),
    "weight": ("weight", "item weight", "net weight"),
    "material_or_colour": ("material", "colour", "color", "finish", "fabric"),
    "warranty": ("warranty", "guarantee"),
    "in_the_box": ("in the box", "included components", "what's in the box", "contents", "package contents"),
}
RUFUS = {"status": "UNOBSERVABLE",
         "reason": "Amazon provides no API for Rufus (Alexa for Shopping), so its answers are not observed. "
                   "This analysis covers the listing content only and does not claim Rufus visibility."}


def _asin(v: Any) -> str:
    a = str(v or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{10}", a):
        raise ValueError("ASIN must be 10 letters/digits.")
    return a


def clean(body: Dict[str, Any]) -> Dict[str, Any]:
    def strs(v: Any, n: int) -> List[str]:
        if isinstance(v, str):
            v = [x for x in re.split(r"\n+", v)]
        return [re.sub(r"\s+", " ", str(x)).strip(" •-*\t") for x in (v or []) if str(x).strip()][:n]

    specs = body.get("specs") or {}
    if isinstance(specs, str):
        specs = dict(tuple(x.strip() for x in line.split(":", 1)) for line in specs.splitlines() if ":" in line)
    questions = body.get("questions") or []
    if isinstance(questions, str):
        questions = [{"question": q} for q in strs(questions, 100)]
    variations = body.get("variations") or []
    reviews = body.get("reviews") or {}
    data = {
        "title": re.sub(r"\s+", " ", str(body.get("title") or "")).strip()[:500],
        "brand": str(body.get("brand") or "").strip()[:120] or None,
        "bullets": strs(body.get("bullets"), 10),
        "description": str(body.get("description") or "").strip()[:10000],
        "specs": {str(k).strip()[:80]: str(v).strip()[:300] for k, v in dict(specs).items() if str(k).strip() and str(v).strip()},
        "variations": [{"asin": str(v.get("asin") or "").upper()[:10], "attrs": {str(k): str(x) for k, x in (v.get("attrs") or {}).items()},
                        "title": str(v.get("title") or "")[:300]} for v in variations if isinstance(v, dict)][:200],
        "price": body.get("price"), "currency": (str(body.get("currency") or "").upper()[:3] or None),
        "images": int(body.get("images") or 0) if str(body.get("images") or "0").isdigit() else 0,
        "reviews": {"rating": reviews.get("rating"), "count": reviews.get("count")} if isinstance(reviews, dict) and (reviews.get("rating") or reviews.get("count")) else None,
        "questions": [{"question": str(q.get("question") if isinstance(q, dict) else q)[:300],
                       "answer": str((q.get("answer") if isinstance(q, dict) else "") or "")[:1000]} for q in questions][:100],
    }
    if not data["title"]:
        raise ValueError("A listing title is required.")
    return data


def save(org: str, project: Dict[str, Any], body: Dict[str, Any], actor: str) -> Dict[str, Any]:
    pid = project["project_id"]
    asin = _asin(body.get("asin"))
    mk = str(body.get("marketplace") or "amazon.com").lower()
    if mk not in MARKETPLACES:
        raise ValueError(f"Unknown marketplace. Use one of: {', '.join(MARKETPLACES)}.")
    key = body.get("product_key") or None
    if key and store.get_product(org, pid, key) is None:
        raise ValueError("Linked catalogue product not found.")
    return store.upsert_listing(org, pid, asin, mk, key, clean(body), body.get("source") or "manual", actor)


def import_csv(org: str, project: Dict[str, Any], text: str, actor: str) -> Dict[str, Any]:
    """Columns: asin, marketplace, title, brand, bullet_1..bullet_10 (or bullets separated by |), description,
    price, currency, sku (links the catalogue product with that SKU)."""
    reader = csv.DictReader(io.StringIO(text))
    by_sku = {p["sku"].lower(): p["product_key"] for p in store.products(org, project["project_id"]) if p.get("sku")}
    saved, errors = 0, []
    for i, row in enumerate(reader, start=2):
        r = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        bullets = [r[k] for k in sorted(r) if k.startswith("bullet") and r[k]] or [b for b in r.get("bullets", "").split("|") if b.strip()]
        try:
            save(org, project, {"asin": r.get("asin"), "marketplace": r.get("marketplace") or "amazon.com", "title": r.get("title"),
                                "brand": r.get("brand"), "bullets": bullets, "description": r.get("description"),
                                "price": r.get("price") or None, "currency": r.get("currency"),
                                "product_key": by_sku.get(r.get("sku", "").lower()), "source": "csv"}, actor)
            saved += 1
        except ValueError as exc:
            errors.append({"line": i, "error": str(exc)})
    return {"saved": saved, "errors": errors[:100]}


def _has(text: str, term: str) -> bool:
    return bool(term) and re.search(rf"(?<![a-z0-9]){re.escape(term.lower())}(?![a-z0-9])", text.lower()) is not None


def _question_terms(q: str) -> List[str]:
    from app.journeys.intent import topic_tokens

    return sorted(topic_tokens(q))


def analyse(org: str, project: Dict[str, Any], listing: Dict[str, Any]) -> Dict[str, Any]:
    pid = project["project_id"]
    d = listing["data"]
    product = store.get_product(org, pid, listing["product_key"]) if listing.get("product_key") else None
    text = " ".join([d["title"], *d["bullets"], d["description"], " ".join(f"{k} {v}" for k, v in d["specs"].items())])
    brand = d.get("brand") or (product or {}).get("brand") or (project.get("brand") or {}).get("brand_name") or ""
    dims: Dict[str, Dict[str, Any]] = {}

    # Title
    t = d["title"]
    findings = []
    if len(t) > TITLE_MAX:
        findings.append(f"Title is {len(t)} characters; Amazon's limit for most categories is {TITLE_MAX}.")
    if brand and not t.lower().startswith(brand.lower()) and not _has(t, brand):
        findings.append(f"Title does not include the brand \"{brand}\".")
    if PROMO.search(t):
        findings.append(f"Title has promotional wording (\"{PROMO.search(t).group(0)}\"), which Amazon disallows.")
    if t.isupper() and len(t) > 15:
        findings.append("Title is all capitals.")
    attrs = {**((product or {}).get("variant_attrs") or {})}
    missing_attrs = [v for v in attrs.values() if v and not _has(t, str(v))]
    if missing_attrs:
        findings.append("Title does not state: " + ", ".join(missing_attrs) + ".")
    if len(t) < 60:
        findings.append(f"Title is short ({len(t)} characters): add product type and key attributes.")
    dims["title"] = {"score": max(0, 100 - 20 * len(findings)), "findings": findings, "length": len(t)}

    # Bullets
    b = d["bullets"]
    findings = []
    if len(b) < BULLETS:
        findings.append(f"{len(b)} bullet points; Amazon shows up to {BULLETS}.")
    long = [i + 1 for i, x in enumerate(b) if len(x) > BULLET_MAX]
    if long:
        findings.append(f"Bullets {', '.join(map(str, long))} exceed {BULLET_MAX} characters.")
    short = [i + 1 for i, x in enumerate(b) if len(x) < 40]
    if short:
        findings.append(f"Bullets {', '.join(map(str, short))} are under 40 characters.")
    spec_terms = [k for k in d["specs"]] + list(((product or {}).get("attributes") or {}).keys())
    covered = [k for k in spec_terms if any(_has(x, str(k).replace("_", " ")) or _has(x, str(d["specs"].get(k, ""))) for x in b)]
    dims["bullets"] = {"score": max(0, 100 - 20 * len(findings)), "findings": findings, "count": len(b),
                       "attribute_coverage": round(len(covered) / len(spec_terms) * 100, 1) if spec_terms else None}

    # Specs
    keys = " | ".join(k.lower() for k in d["specs"])
    present = {c: any(a in keys for a in aliases) or (c == "brand" and bool(d.get("brand"))) for c, aliases in CORE_SPECS.items()}
    dims["specifications"] = {"score": round(sum(present.values()) / len(present) * 100), "present": [k for k, v in present.items() if v],
                              "missing": [k.replace("_", " ") for k, v in present.items() if not v], "count": len(d["specs"])}

    # Variations
    v = d["variations"]
    findings = []
    if v:
        names = {tuple(sorted(x["attrs"])) for x in v}
        if len(names) > 1:
            findings.append("Variations use different attribute names.")
        combos = [tuple(sorted(x["attrs"].items())) for x in v]
        if len(combos) != len(set(combos)):
            findings.append("Two or more variations have identical attributes.")
        if any(not x["attrs"] for x in v):
            findings.append("Some variations have no attributes.")
        if product:
            siblings = [p for p in store.products(org, pid) if p["group_id"] == product["group_id"]]
            if len(siblings) > 1 and len(siblings) != len(v):
                findings.append(f"Amazon lists {len(v)} variations; your catalogue has {len(siblings)}.")
        dims["variations"] = {"score": max(0, 100 - 30 * len(findings)), "findings": findings, "count": len(v)}
    else:
        dims["variations"] = {"score": None, "findings": [], "count": 0, "note": "No variations supplied."}

    # Attributes (all structured facts available to Rufus)
    dims["attributes"] = {"score": min(100, len(d["specs"]) * 8), "count": len(d["specs"]),
                          "note": "Rufus answers from structured attributes; more complete attributes leave less to guess."}

    # Reviews
    dims["reviews"] = ({"score": None, "status": "NOT_PROVIDED", "note": "Review data was not supplied."} if not d.get("reviews")
                       else {"score": None, "status": "PROVIDED", **d["reviews"]})

    # Customer questions: the listing's Q&A plus the project's shopping questions
    qs = [q["question"] for q in d["questions"]] + [p["prompt_text"] for p in store.prompts(org, pid)]
    q_rows = []
    for q in dict.fromkeys(qs):
        terms = _question_terms(q)
        hit = [x for x in terms if _has(text, x)]
        q_rows.append({"question": q, "terms": terms, "answered_terms": hit,
                       "covered": bool(terms) and len(hit) / len(terms) >= 0.6})
    dims["customer_questions"] = {"score": round(sum(r["covered"] for r in q_rows) / len(q_rows) * 100) if q_rows else None,
                                  "questions": q_rows[:50]}

    # Accuracy against the catalogue and the approved Brand Knowledge Vault facts
    conflicts = []
    if product:
        from app.shopping.catalog import parse_price

        amt, cur = parse_price(d.get("price"))
        if amt is not None and product.get("price") and abs(amt - product["price"]) / product["price"] * 100 > float(store.settings(org, pid).get("price_tolerance_pct") or 1):
            conflicts.append({"field": "price", "listing": f"{amt} {d.get('currency') or cur or ''}".strip(),
                              "catalogue": f"{product['price']} {product.get('currency') or ''}".strip()})
        if d.get("brand") and product.get("brand") and d["brand"].lower() != product["brand"].lower():
            conflicts.append({"field": "brand", "listing": d["brand"], "catalogue": product["brand"]})
        if product.get("gtin") and not _has(text, product["gtin"]) and any(re.fullmatch(r"\d{12,14}", str(x)) for x in d["specs"].values()):
            conflicts.append({"field": "gtin", "listing": next(str(x) for x in d["specs"].values() if re.fullmatch(r"\d{12,14}", str(x))),
                              "catalogue": product["gtin"]})
    fact_issues: List[Dict[str, Any]] = []
    try:
        from app.brand_vault import factcheck

        fact_issues = [{"statement": r.get("statement"), "status": r["status"], "explanation": r.get("explanation")}
                       for r in factcheck.check_text(org, project, text) if r.get("status") in ("CONTRADICTED", "OUTDATED")]
    except Exception:  # noqa: BLE001 - the vault is optional; accuracy still covers the catalogue
        fact_issues = []
    dims["accuracy"] = {"score": max(0, 100 - 25 * (len(conflicts) + len(fact_issues))), "catalogue_conflicts": conflicts,
                        "brand_fact_conflicts": fact_issues, "linked_product": bool(product)}

    scored = [x["score"] for x in dims.values() if isinstance(x.get("score"), (int, float))]
    return {"listing_id": listing["listing_id"], "asin": listing["asin"], "marketplace": listing["marketplace"],
            "product_key": listing.get("product_key"), "title": d["title"], "dimensions": dims,
            "content_score": round(sum(scored) / len(scored)) if scored else None, "rufus_visibility": RUFUS,
            "linked_product": {"title": product["title"], "sku": product.get("sku")} if product else None}


def suggest_questions(org: str, project: Dict[str, Any], listing: Dict[str, Any]) -> List[str]:
    """Questions shoppers ask about this kind of product (fanout children of the shopping questions)."""
    from app.journeys import fanout

    out: List[str] = []
    for p in store.prompts(org, project["project_id"]):
        try:
            from app.journeys.intent import key

            out += [c["query_text"] for c in fanout.children(org, project, key(p["prompt_text"]))]
        except Exception:  # noqa: BLE001
            continue
    title = matching.tokens(listing["data"]["title"])
    return [q for q in dict.fromkeys(out) if set(matching.tokens(q)) & set(title)][:30]
