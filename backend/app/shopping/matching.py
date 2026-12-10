"""Link displayed products to the customer's real SKUs, identify competitors and merchants, and check
the displayed price, link, image and variant against the catalogue.

Order of evidence: GTIN → product URL → SKU / MPN in the text → title similarity. A title score below
``MATCH`` is kept as a *possible* match for a person to confirm; below ``POSSIBLE`` it stays unmatched.
Unmatched rows are never dropped.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

MATCH, POSSIBLE = 0.72, 0.5
MARKETPLACES = ("amazon.", "flipkart.", "walmart.", "ebay.", "etsy.", "target.com", "bestbuy.", "myntra.", "nykaa.",
                "meesho.", "aliexpress.", "jiomart.", "tatacliq.", "croma.", "reliancedigital.", "costco.", "homedepot.")
_STOP = {"the", "a", "an", "and", "or", "for", "with", "of", "in", "by", "to", "new", "best", "buy", "online", "pack",
         "set", "edition", "inch", "-", "&", "+", "|"}
_MODEL = re.compile(r"^(?=.*\d)(?=.*[a-z])[a-z0-9-]{3,}$|^\d{3,}[a-z]*$")


def tokens(text: Optional[str]) -> List[str]:
    return [t for t in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", (text or "").lower()) if t not in _STOP]


def models(toks: List[str]) -> set:
    return {t for t in toks if _MODEL.match(t)}


def norm_url(url: Optional[str]) -> Optional[str]:
    try:
        p = urlsplit(url or "")
    except ValueError:
        return None
    if not p.hostname:
        return None
    return f"{p.hostname.lower().removeprefix('www.')}{p.path.rstrip('/').lower()}"


def host_of(url: Optional[str]) -> Optional[str]:
    try:
        return (urlsplit(url or "").hostname or "").lower().removeprefix("www.") or None
    except ValueError:
        return None


def _host_in(host: Optional[str], hosts: List[str]) -> bool:
    return bool(host) and any(host == h or host.endswith("." + h) for h in hosts if h)


class Index:
    def __init__(self, products: List[Dict[str, Any]], project: Dict[str, Any], settings: Dict[str, Any]):
        self.products = products
        self.by_key = {p["product_key"]: p for p in products}
        self.gtin = {re.sub(r"\D", "", p["gtin"]).lstrip("0"): p for p in products if p.get("gtin")}
        self.url = {norm_url(p["url"]): p for p in products if p.get("url")}
        self.codes: Dict[str, Dict[str, Any]] = {}
        for p in products:
            for code in (p.get("sku"), p.get("mpn")):
                if code and len(code) >= 4 and re.search(r"\d", code):
                    self.codes[code.lower()] = p
        self.toks = {p["product_key"]: tokens(f"{p.get('brand') or ''} {p['title']}") for p in products}
        self.groups: Dict[str, List[Dict[str, Any]]] = {}
        for p in products:
            self.groups.setdefault(p["group_id"], []).append(p)
        brand = project.get("brand") or {}
        self.brand_terms = [t.lower() for t in [brand.get("brand_name") or "", *(brand.get("aliases") or [])] if t and len(t) > 2]
        self.brand_terms += [b.lower() for b in {p.get("brand") for p in products if p.get("brand")} if len(b) > 2]
        self.own_hosts = [d["hostname"] for d in project.get("domains") or []] or [project.get("primary_domain") or ""]
        self.own_hosts = [h.lower().removeprefix("www.") for h in self.own_hosts if h]
        self.competitors = [{"name": c.get("name") or c["hostname"], "hostname": c["hostname"].lower().removeprefix("www.")}
                            for c in project.get("competitors") or [] if c.get("hostname")]
        self.own_merchants = [m.lower() for m in settings.get("own_merchant_names") or [] if m]
        self.approved = [m.lower() for m in settings.get("approved_merchants") or [] if m]
        self.tolerance = float(settings.get("price_tolerance_pct") or 1.0)


def _title_score(row_toks: List[str], prod_toks: List[str]) -> float:
    a, b = set(row_toks), set(prod_toks)
    if not a or not b:
        return 0.0
    overlap = len(a & b) / len(b)          # how much of the product's own name is shown
    precision = len(a & b) / len(a)
    score = 0.6 * overlap + 0.4 * precision
    ma, mb = models(row_toks), models(prod_toks)
    if ma and mb:
        score = score + 0.2 if ma & mb else min(score, 0.4)  # different model numbers are different products
    return round(min(score, 1.0), 3)


def _mentions_brand(text: str, terms: List[str]) -> bool:
    low = f" {text.lower()} "
    return any(re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", low) for t in terms)


def find(row: Dict[str, Any], ix: Index) -> Tuple[Optional[Dict[str, Any]], str, float]:
    for g in row.get("gtins") or []:
        p = ix.gtin.get(re.sub(r"\D", "", g).lstrip("0"))
        if p:
            return p, "gtin", 1.0
    nu = norm_url(row.get("url"))
    if nu and nu in ix.url:
        return ix.url[nu], "url", 1.0
    blob = f"{row.get('title') or ''} {(row.get('evidence') or {}).get('line') or ''}".lower()
    for code, p in ix.codes.items():
        if re.search(rf"(?<![a-z0-9]){re.escape(code)}(?![a-z0-9])", blob):
            return p, "sku", 0.95
    rt = tokens(f"{row.get('brand') or ''} {row.get('title') or ''}")
    best, score = None, 0.0
    for key, pt in ix.toks.items():
        s = _title_score(rt, pt)
        if s > score:
            best, score = ix.by_key[key], s
    return best, "title", score


def _variant(row: Dict[str, Any], p: Dict[str, Any], ix: Index) -> Tuple[Dict[str, Any], str]:
    """Pick the variant the row names; 'mismatch' when it names a value no variant of the product has."""
    siblings = ix.groups.get(p["group_id"]) or [p]
    if len(siblings) < 2:
        return p, "not_applicable"
    text = f" {(row.get('title') or '').lower()} {((row.get('evidence') or {}).get('line') or '').lower()} "
    attr_keys = {k for s in siblings for k in (s.get("variant_attrs") or {})}
    values = {k: {str((s.get('variant_attrs') or {}).get(k, '')).lower() for s in siblings} - {""} for k in attr_keys}

    def named(v: str) -> bool:
        return bool(v) and re.search(rf"(?<![a-z0-9]){re.escape(v)}(?![a-z0-9])", text) is not None

    hits = [s for s in siblings if all(named(str(v).lower()) for v in (s.get("variant_attrs") or {}).values() if v)]
    if hits:
        return hits[0], "match"
    if any(named(v) for vs in values.values() for v in vs):
        partial = max(siblings, key=lambda s: sum(named(str(v).lower()) for v in (s.get("variant_attrs") or {}).values()))
        return partial, "partial"
    return p, "unspecified"


def classify_merchant(row: Dict[str, Any], ix: Index) -> str:
    host, name = row.get("merchant_domain") or host_of(row.get("url")), (row.get("merchant") or "").lower()
    if _host_in(host, ix.own_hosts) or (name and (name in ix.own_merchants or any(t == name for t in ix.brand_terms))):
        return "own"
    if name and any(a in name or name in a for a in ix.approved) or (host and any(a in host for a in ix.approved)):
        return "approved_reseller"
    if any(_host_in(host, [c["hostname"]]) or (name and c["name"].lower() == name) for c in ix.competitors):
        return "competitor"
    if host and any(m in host for m in MARKETPLACES) or (name and any(m.rstrip(".") in name for m in MARKETPLACES)):
        return "marketplace"
    return "other" if (host or name) else "unknown"


def competitor_of(row: Dict[str, Any], ix: Index) -> Optional[str]:
    blob = f"{row.get('brand') or ''} {row.get('title') or ''}"
    host = row.get("merchant_domain") or host_of(row.get("url"))
    for c in ix.competitors:
        names = [c["name"], c["hostname"].split(".")[0]]
        if _host_in(host, [c["hostname"]]) or _mentions_brand(blob, [n.lower() for n in names if len(n) > 2]):
            return c["name"]
    return None


def checks(row: Dict[str, Any], p: Optional[Dict[str, Any]], ix: Index, merchant_class: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if p is None:
        return out
    if row.get("price") is None:
        out["price"] = {"status": "not_shown"}
    elif p.get("price") is None:
        out["price"] = {"status": "no_catalogue_price", "observed": row["price"]}
    elif row.get("currency") and p.get("currency") and row["currency"] != p["currency"]:
        out["price"] = {"status": "currency_differs", "observed": row["price"], "observed_currency": row["currency"],
                        "catalogue": p["price"], "catalogue_currency": p["currency"]}
    else:
        diff = round((row["price"] - p["price"]) / p["price"] * 100, 2) if p["price"] else None
        out["price"] = {"status": "match" if diff is not None and abs(diff) <= ix.tolerance else "mismatch",
                        "observed": row["price"], "catalogue": p["price"], "currency": p.get("currency"), "diff_pct": diff,
                        "currency_assumed": not row.get("currency")}
    if row["display"] == "product_card" or row.get("url"):
        if not row.get("url"):
            out["link"] = {"status": "no_link"}
        elif merchant_class == "own":
            same = norm_url(row["url"]) == norm_url(p.get("url"))
            out["link"] = {"status": "own_site" if same or not p.get("url") else "own_site_other_page", "url": row["url"], "catalogue_url": p.get("url")}
        elif merchant_class == "approved_reseller":
            out["link"] = {"status": "approved_merchant", "url": row["url"]}
        else:
            out["link"] = {"status": "unapproved_merchant", "url": row["url"], "merchant": row.get("merchant") or row.get("merchant_domain")}
    if row["display"] == "product_card":
        out["image"] = {"status": "present" if row.get("image_url") else "missing"}
    if row.get("availability") and p.get("availability"):
        out["availability"] = {"status": "match" if row["availability"] == p["availability"] else "mismatch",
                               "observed": row["availability"], "catalogue": p["availability"]}
    return out


def match_row(row: Dict[str, Any], ix: Index) -> Dict[str, Any]:
    """Annotate one displayed product in place and return it."""
    p, method, score = find(row, ix)
    status = "unmatched"
    if p is not None and method != "title":
        status = "matched"
    elif p is not None and score >= MATCH:
        status = "matched"
    elif p is not None and score >= POSSIBLE:
        status = "possible"
    else:
        p = None
    variant_status = "not_applicable"
    if p is not None and status == "matched":
        p, variant_status = _variant(row, p, ix)
    row["matched_product_key"] = p["product_key"] if p else None
    row["match_method"], row["match_score"], row["match_status"] = (method if p else None), (score if p else None), status
    row["merchant_class"] = classify_merchant(row, ix)
    row["competitor"] = None if status == "matched" else competitor_of(row, ix)
    row["is_own_brand"] = status == "matched" or (row["competitor"] is None and _mentions_brand(f"{row.get('brand') or ''} {row.get('title') or ''}", ix.brand_terms))
    c = checks(row, p if status == "matched" else None, ix, row["merchant_class"])
    c["variant"] = {"status": variant_status}
    row["checks"] = {**(row.get("checks") or {}), **c}
    return row


def recommended(rows: List[Dict[str, Any]], answer: str) -> None:
    """A product is *recommended* when the answer itself names it (not only shown as a card)."""
    low = (answer or "").lower()
    for r in rows:
        if r["display"] == "text_mention":
            r.setdefault("checks", {})["recommended"] = True
            continue
        t = tokens(r.get("title"))
        m = models(t)
        named = bool(t) and (bool(m and any(x in low for x in m)) or " ".join(t[:4]) in " ".join(tokens(low)))
        r.setdefault("checks", {})["recommended"] = named


def merge_mentions(card_rows: List[Dict[str, Any]], mention_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Drop answer-text mentions that are the same product as a card (the card carries more evidence)."""
    out = list(card_rows)
    for m in mention_rows:
        mt = tokens(m["title"])
        if any(_title_score(mt, tokens(c["title"])) >= MATCH for c in card_rows):
            continue
        out.append(m)
    return out
