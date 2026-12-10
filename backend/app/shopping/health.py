"""Product data health: catalogue completeness, the product pages themselves (status, schema.org markup),
and conflicts between the catalogue, the page and what AI shopping surfaces displayed.

Page checks fetch each product URL (robots.txt respected, rate-limited). A product whose page was never
checked shows its page issues as NOT_CHECKED, not as passing.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional

from app.shopping import catalog, insights, matching, monitor, store

MIN_DESCRIPTION_WORDS = 30
MAX_PAGE_CHECKS = 100
SEVERITY = {"high": 3, "medium": 2, "low": 1}
CHECKS = {
    "missing_gtin": ("Missing GTIN", "medium"),
    "invalid_gtin": ("Invalid GTIN", "high"),
    "missing_schema": ("Missing product schema", "high"),
    "incorrect_availability": ("Incorrect availability", "high"),
    "incorrect_pricing": ("Incorrect pricing", "high"),
    "missing_image": ("Missing product image", "high"),
    "incomplete_description": ("Incomplete description", "medium"),
    "missing_attributes": ("Missing product attributes", "medium"),
    "broken_url": ("Broken product URL", "high"),
    "variant_inconsistency": ("Variant inconsistency", "medium"),
    "brand_inconsistency": ("Brand-name inconsistency", "medium"),
    "duplicate_sku": ("Duplicate SKU", "high"),
    "competitor_dominance": ("Competitor product dominance", "medium"),
}


async def check_pages(org: str, project: Dict[str, Any], *, limit: int = 50, fetch_fn=None,
                      product_keys: Optional[List[str]] = None) -> Dict[str, Any]:
    """Fetch product pages (oldest check first) and record HTTP status and schema.org Product markup."""
    pid = project["project_id"]
    prods = [p for p in store.products(org, pid) if p.get("url") and (not product_keys or p["product_key"] in product_keys)]
    done = store.page_checks(org, pid)
    prods.sort(key=lambda p: (done.get(p["product_key"]) or {}).get("checked_at") or "")
    country = (next((m for m in project.get("markets") or [] if m.get("is_default")), {}) or {}).get("country") or ""
    close = None
    if fetch_fn is None:
        from app.source_intel.service import default_fetch

        fetch_fn, close = default_fetch()
    n = Counter()
    try:
        for p in prods[: max(1, min(limit, MAX_PAGE_CHECKS))]:
            row: Dict[str, Any] = {"product_key": p["product_key"], "url": p["url"]}
            try:
                st, fu, body = await fetch_fn(p["url"])
                row.update(http_status=st, final_url=fu)
                if st and st < 400:
                    nodes = catalog.jsonld_products(body or "")
                    row["schema_found"] = int(bool(nodes))
                    if nodes:
                        node = _pick_node(nodes, p)
                        offer = catalog.schema_offer(node, country)
                        row.update(schema_json=node, schema_price=offer["price"], schema_currency=offer["currency"],
                                   schema_availability=offer["availability"],
                                   schema_gtin=next((str(node.get(k)) for k in ("gtin", "gtin13", "gtin12", "gtin14", "gtin8") if node.get(k)), None))
                n["checked"] += 1
            except PermissionError:
                row["error"] = "robots_blocked"
                n["robots_blocked"] += 1
            except Exception as exc:  # noqa: BLE001 - recorded per page
                row["error"] = type(exc).__name__
                n["errors"] += 1
            store.save_page_check(org, pid, row)
    finally:
        if close:
            await close()
    return {"checked": n["checked"], "errors": n["errors"], "robots_blocked": n["robots_blocked"],
            "remaining": max(0, len(prods) - limit)}


def _pick_node(nodes: List[Dict[str, Any]], p: Dict[str, Any]) -> Dict[str, Any]:
    """On a page with several Product nodes (or a ProductGroup) take the one for this SKU/GTIN."""
    flat: List[Dict[str, Any]] = []
    for n in nodes:
        flat.append(n)
        if isinstance(n.get("hasVariant"), list):
            flat += [{**n, **v} for v in n["hasVariant"] if isinstance(v, dict)]
    for n in flat:
        if (p.get("sku") and str(n.get("sku")) == p["sku"]) or (p.get("gtin") and p["gtin"] in {str(n.get(k)) for k in ("gtin", "gtin13", "gtin12", "gtin14", "gtin8")}):
            return n
    return flat[0]


def _issue(code: str, detail: str, evidence: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    label, sev = CHECKS[code]
    return {"code": code, "label": label, "severity": sev, "detail": detail, "evidence": evidence or {}}


def _slug(s: Optional[str]) -> str:
    s = re.sub(r"\b(inc|llc|ltd|limited|pvt|private|gmbh|co|corp|corporation)\b\.?", "", (s or "").lower())
    return re.sub(r"[^a-z0-9]", "", s)


def report(org: str, project: Dict[str, Any], days: int = 30) -> Dict[str, Any]:
    pid = project["project_id"]
    prods = store.products(org, pid)
    pages = store.page_checks(org, pid)
    settings = store.settings(org, pid)
    tol = float(settings.get("price_tolerance_pct") or 1.0)
    brand = project.get("brand") or {}
    own_brands = {_slug(b) for b in [brand.get("brand_name"), *(brand.get("aliases") or [])] if b}
    rows = store.obs_products(org, pid, since=monitor.recent_cutoff(days))
    observed_by: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if r["match_status"] in insights.MATCHED:
            observed_by[r["matched_product_key"]].append(r)
    sku_count = Counter(p["sku"].strip().lower() for p in prods if p.get("sku"))
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for p in prods:
        groups[p["group_id"]].append(p)
    brand_spellings: Dict[str, Counter] = defaultdict(Counter)
    for p in prods:
        if p.get("brand"):
            brand_spellings[_slug(p["brand"])][p["brand"]] += 1

    out = []
    for p in prods:
        issues: List[Dict[str, Any]] = []
        pg = pages.get(p["product_key"])
        if not p.get("gtin"):
            issues.append(_issue("missing_gtin", "No GTIN" + (" (an MPN is set)." if p.get("mpn") else " and no MPN: AI shopping surfaces match products to Google's catalogue by GTIN.")))
        elif not catalog.valid_gtin(p["gtin"]):
            issues.append(_issue("invalid_gtin", f"GTIN {p['gtin']} fails the check-digit test."))
        if not p.get("image_url"):
            issues.append(_issue("missing_image", "The catalogue has no image for this product."))
        words = len((p.get("description") or "").split())
        if words < MIN_DESCRIPTION_WORDS:
            issues.append(_issue("incomplete_description", f"Description has {words} words (fewer than {MIN_DESCRIPTION_WORDS})."))
        missing = [f for f in ("brand", "category") if not p.get(f)]
        if not p.get("gtin") and not p.get("mpn"):
            missing.append("gtin or mpn")
        if len(groups[p["group_id"]]) > 1 and not p.get("variant_attrs"):
            missing.append("variant attributes (size, colour …)")
        if missing:
            issues.append(_issue("missing_attributes", "Missing: " + ", ".join(missing) + "."))
        if p.get("sku") and sku_count[p["sku"].strip().lower()] > 1:
            others = [x["title"] for x in prods if x.get("sku") and x["sku"].strip().lower() == p["sku"].strip().lower() and x["product_key"] != p["product_key"]]
            issues.append(_issue("duplicate_sku", f"SKU {p['sku']} is also used by: {'; '.join(others[:3])}."))
        if p.get("brand") and own_brands and _slug(p["brand"]) not in own_brands:
            issues.append(_issue("brand_inconsistency", f"Brand \"{p['brand']}\" differs from the project brand.", {"brand": p["brand"]}))
        elif p.get("brand") and len(brand_spellings[_slug(p["brand"])]) > 1:
            spell = ", ".join(f'"{b}"' for b in brand_spellings[_slug(p["brand"])])
            issues.append(_issue("brand_inconsistency", f"The brand is spelled several ways in the catalogue: {spell}."))
        # Page
        if pg:
            if pg.get("error") == "robots_blocked":
                pass
            elif pg.get("error") or (pg.get("http_status") or 0) >= 400 or not pg.get("http_status"):
                issues.append(_issue("broken_url", f"The product URL returned {pg.get('http_status') or pg.get('error')}.", {"url": pg["url"], "checked_at": pg["checked_at"]}))
            elif not pg.get("schema_found"):
                issues.append(_issue("missing_schema", "The product page has no schema.org Product markup.", {"url": pg["url"], "checked_at": pg["checked_at"]}))
            else:
                if pg.get("schema_price") is not None and p.get("price"):
                    diff = abs(pg["schema_price"] - p["price"]) / p["price"] * 100
                    if diff > tol:
                        issues.append(_issue("incorrect_pricing", f"Page markup says {pg['schema_price']} {pg.get('schema_currency') or ''}, catalogue says {p['price']} {p.get('currency') or ''}.",
                                             {"source": "page_schema", "url": pg["url"], "checked_at": pg["checked_at"]}))
                if pg.get("schema_availability") and p.get("availability") and pg["schema_availability"] != p["availability"]:
                    issues.append(_issue("incorrect_availability", f"Page markup says {pg['schema_availability']}, catalogue says {p['availability']}.",
                                         {"source": "page_schema", "url": pg["url"], "checked_at": pg["checked_at"]}))
                if pg.get("schema_gtin") and p.get("gtin") and pg["schema_gtin"].lstrip("0") != p["gtin"].lstrip("0"):
                    issues.append(_issue("invalid_gtin", f"Page markup GTIN {pg['schema_gtin']} differs from catalogue GTIN {p['gtin']}.", {"url": pg["url"]}))
        # What AI shopping surfaces displayed
        for r in observed_by.get(p["product_key"], []):
            c = r.get("checks") or {}
            if (c.get("price") or {}).get("status") == "mismatch":
                issues.append(_issue("incorrect_pricing", f"{r['surface'].replace('_', ' ')} showed {r['price']} {r.get('currency') or ''} (catalogue {p['price']}).",
                                     {"source": "ai_observation", "row_id": r["row_id"], "obs_id": r["obs_id"], "observed_at": r["observed_at"]}))
            if (c.get("availability") or {}).get("status") == "mismatch":
                issues.append(_issue("incorrect_availability", f"{r['surface'].replace('_', ' ')} showed {r['availability']} (catalogue {p['availability']}).",
                                     {"source": "ai_observation", "row_id": r["row_id"], "obs_id": r["obs_id"]}))
        out.append({"product_key": p["product_key"], "title": p["title"], "sku": p["sku"], "group_id": p["group_id"],
                    "url": p.get("url"), "page_checked_at": (pg or {}).get("checked_at"),
                    "page_status": "NOT_CHECKED" if not pg else ("ROBOTS_BLOCKED" if pg.get("error") == "robots_blocked" else "CHECKED"),
                    "issues": issues, "score": max(0, 100 - sum(SEVERITY[i["severity"]] * 8 for i in issues))})
    # Variant groups
    group_issues = []
    for gid, members in groups.items():
        if len(members) < 2:
            continue
        problems = []
        if len({_slug(m.get("brand")) for m in members}) > 1:
            problems.append("different brands across variants")
        keys = [tuple(sorted((m.get("variant_attrs") or {}).keys())) for m in members]
        if len(set(keys)) > 1:
            problems.append("variants use different attribute names")
        combos = Counter(tuple(sorted((m.get("variant_attrs") or {}).items())) for m in members)
        if any(n > 1 for n in combos.values()):
            problems.append("two or more variants have identical attributes")
        if len({m.get("currency") for m in members if m.get("currency")}) > 1:
            problems.append("variants priced in different currencies")
        if problems:
            group_issues.append({"group_id": gid, "titles": [m["title"] for m in members][:6], "problems": problems})
            for m in members:
                rec = next(x for x in out if x["product_key"] == m["product_key"])
                rec["issues"].append(_issue("variant_inconsistency", "; ".join(problems).capitalize() + "."))
    # Competitor product dominance, per shopping question (from observations)
    vis = insights.sku_visibility(org, project, days)
    dominated = [d for d in vis["prompts"] if d["dominated_by"]]
    counts = Counter(i["code"] for x in out for i in x["issues"])
    counts["competitor_dominance"] = len(dominated)
    if not prods:
        state = "NO_CATALOGUE"
    else:
        state = "OK"
    return {"status": state, "products": sorted(out, key=lambda x: x["score"]), "counts": dict(counts), "checks": {k: {"label": v[0], "severity": v[1]} for k, v in CHECKS.items()},
            "variant_groups": group_issues, "competitor_dominance": dominated,
            "pages": {"checked": sum(1 for x in out if x["page_status"] == "CHECKED"), "not_checked": sum(1 for x in out if x["page_status"] == "NOT_CHECKED"),
                      "robots_blocked": sum(1 for x in out if x["page_status"] == "ROBOTS_BLOCKED")},
            "catalogue_errors": [s for s in store.syncs(org, pid, limit=5) if s.get("errors")][:1]}


def duplicates(org: str, pid: str) -> List[Dict[str, Any]]:
    prods = store.products(org, pid)
    by = defaultdict(list)
    for p in prods:
        if p.get("sku"):
            by[p["sku"].strip().lower()].append(p)
    return [{"sku": v[0]["sku"], "products": [{"product_key": x["product_key"], "title": x["title"], "source_kind": x["source_kind"]} for x in v]}
            for v in by.values() if len(v) > 1]


def variant_groups(org: str, pid: str) -> List[Dict[str, Any]]:
    by = defaultdict(list)
    for p in store.products(org, pid):
        by[p["group_id"]].append(p)
    return [{"group_id": g, "title": matching.tokens(v[0]["title"]) and v[0]["title"].split(" - ")[0], "variants": [
        {"product_key": x["product_key"], "title": x["title"], "sku": x["sku"], "attrs": x["variant_attrs"], "price": x["price"],
         "availability": x["availability"]} for x in v]} for g, v in by.items() if len(v) > 1]
