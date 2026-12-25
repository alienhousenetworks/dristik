"""Product catalogue ingestion: Shopify, WooCommerce, Google Merchant Center, product feeds, product
structured data on the site, and CSV uploads.

Every importer returns normalised items (one per sellable variant) plus row-level errors. ``sync``
validates them, writes new/changed/removed products, records each changed field in the change
history and the sync itself in the sync history. Nothing is written back to the customer's store.
Missing values stay None: a value is never invented.
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import html as html_mod
import io
import json
import re
import xml.etree.ElementTree as ET
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import httpx

from app.shopping import store

MAX_PRODUCTS = 5000
MAX_PAGES = 100          # structured-data import: product pages fetched per run
TIMEOUT = httpx.Timeout(30.0, connect=8.0)
KINDS = {
    "shopify": "Shopify (Admin API)",
    "woocommerce": "WooCommerce (REST API)",
    "merchant_center": "Google Merchant Center (Merchant API)",
    "feed_url": "Product feed URL (Google XML / RSS / Atom, CSV or TSV)",
    "structured_data": "Product structured data on your pages (schema.org Product)",
    "csv": "CSV upload",
}
MAX_FEED_BYTES = 20_000_000
SYNCABLE = {"shopify", "woocommerce", "merchant_center", "feed_url", "structured_data"}
TRACKED = ("title", "brand", "price", "currency", "availability", "url", "image_url", "gtin", "sku", "mpn",
           "description", "variant_attrs", "rating", "review_count", "category", "group_id")
AVAILABILITY = ("in_stock", "out_of_stock", "preorder", "backorder", "limited")
FetchFn = Callable[[str], Awaitable[Tuple[Optional[int], str, str]]]


class CatalogError(RuntimeError):
    def __init__(self, message: str, code: str = "FAILED"):
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------------------------ normalisation
_AVAIL = {
    "instock": "in_stock", "in_stock": "in_stock", "in stock": "in_stock", "available": "in_stock", "true": "in_stock",
    "outofstock": "out_of_stock", "out_of_stock": "out_of_stock", "out of stock": "out_of_stock", "soldout": "out_of_stock",
    "sold out": "out_of_stock", "discontinued": "out_of_stock", "false": "out_of_stock", "unavailable": "out_of_stock",
    "preorder": "preorder", "pre-order": "preorder", "pre_order": "preorder",
    "backorder": "backorder", "onbackorder": "backorder", "back_order": "backorder",
    "limitedavailability": "limited", "limited_availability": "limited", "limited": "limited",
}


def norm_availability(value: Any) -> Optional[str]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return "in_stock" if value else "out_of_stock"
    v = str(value).strip().lower().rsplit("/", 1)[-1]
    return _AVAIL.get(v) or _AVAIL.get(v.replace(" ", "")) or _AVAIL.get(v.replace("_", ""))


_SYMBOLS = {"₹": "INR", "€": "EUR", "£": "GBP", "rs": "INR", "rs.": "INR", "inr": "INR"}
_DOLLAR = {"US": "USD", "CA": "CAD", "AU": "AUD", "SG": "SGD", "NZ": "NZD", "HK": "HKD", "MX": "MXN"}
_PRICE_RE = re.compile(r"(?P<pre>[₹€£$]|rs\.?|inr|usd|eur|gbp|aud|cad|sgd)?\s?(?P<num>\d[\d,]*(?:\.\d{1,2})?)\s?(?P<post>[A-Z]{3})?", re.I)


def _num(s: str) -> Optional[float]:
    s = s.replace(",", "")
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def parse_price(value: Any, country: str = "") -> Tuple[Optional[float], Optional[str]]:
    """(amount, ISO currency) from a number, "15.00 USD", "₹59,999", "$1,299" or a money object.
    A bare "$" is resolved only when the market's country uses the dollar; otherwise currency stays None."""
    if value is None or value == "":
        return None, None
    if isinstance(value, bool):
        return None, None
    if isinstance(value, (int, float)):
        return round(float(value), 2), None
    if isinstance(value, dict):
        cur = value.get("currencyCode") or value.get("currency_code") or value.get("currency")
        if value.get("amountMicros") is not None:
            try:
                return round(int(value["amountMicros"]) / 1_000_000, 2), cur
            except (TypeError, ValueError):
                return None, cur
        for k in ("amount", "value", "current", "price"):
            if value.get(k) is not None:
                amt, c2 = parse_price(value[k], country)
                return amt, (cur or c2)
        return None, cur
    text = str(value).strip()
    m = _PRICE_RE.search(text)
    if not m:
        return None, None
    amt = _num(m.group("num"))
    pre, post = (m.group("pre") or "").lower(), (m.group("post") or "").upper()
    cur = None
    if post and post.isalpha():
        cur = post
    elif pre in _SYMBOLS:
        cur = _SYMBOLS[pre]
    elif pre and len(pre) == 3:
        cur = pre.upper()
    elif pre == "$":
        cur = _DOLLAR.get((country or "").upper())
    return amt, cur


def valid_gtin(value: Optional[str]) -> bool:
    d = re.sub(r"\D", "", value or "")
    if len(d) not in (8, 12, 13, 14) or len(d) != len((value or "").strip()):
        return False
    body, check = d[:-1], int(d[-1])
    total = sum(int(x) * (3 if i % 2 == 0 else 1) for i, x in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def _text(v: Any) -> Optional[str]:
    if v is None:
        return None
    s = re.sub(r"<[^>]+>", " ", html_mod.unescape(str(v)))
    s = re.sub(r"\s+", " ", s).strip()
    return s or None


def _url(v: Any) -> Optional[str]:
    s = (str(v).strip() if v else "")
    return s if re.match(r"^https?://", s) else None


def item(**kw: Any) -> Dict[str, Any]:
    """A normalised catalogue item. ``external_id`` is the source's own id for this sellable variant."""
    out = {k: kw.get(k) for k in ("external_id", "group_id", "sku", "gtin", "mpn", "title", "brand", "description",
                                  "price", "currency", "availability", "url", "image_url", "category", "rating",
                                  "review_count", "merchant")}
    for k in ("external_id", "group_id", "sku", "gtin", "mpn"):
        out[k] = str(out[k]).strip() if out[k] not in (None, "") else None
    out["title"] = _text(out["title"])
    out["brand"] = _text(out["brand"])
    out["description"] = _text(out["description"])
    out["category"] = _text(out["category"])
    out["url"], out["image_url"] = _url(out["url"]), _url(out["image_url"])
    out["currency"] = (str(out["currency"]).upper()[:3] if out["currency"] else None)
    out["availability"] = norm_availability(out["availability"])
    out["group_id"] = out["group_id"] or out["external_id"]
    out["variant_attrs"] = {str(k).lower(): str(v) for k, v in (kw.get("variant_attrs") or {}).items() if v not in (None, "")}
    out["attributes"] = {str(k): v for k, v in (kw.get("attributes") or {}).items() if v not in (None, "", [], {})}
    try:
        out["rating"] = round(float(out["rating"]), 2) if out["rating"] not in (None, "") else None
    except (TypeError, ValueError):
        out["rating"] = None
    try:
        out["review_count"] = int(out["review_count"]) if out["review_count"] not in (None, "") else None
    except (TypeError, ValueError):
        out["review_count"] = None
    return out


def validate(it: Dict[str, Any]) -> Tuple[List[Dict[str, str]], bool]:
    """(issues, importable). Missing id or title rejects the row; everything else is kept and reported."""
    issues: List[Dict[str, str]] = []

    def add(field: str, code: str, msg: str, severity: str = "warning") -> None:
        issues.append({"field": field, "code": code, "message": msg, "severity": severity})

    if not it.get("external_id"):
        add("external_id", "missing_id", "Row has no product id or SKU.", "error")
    if not it.get("title"):
        add("title", "missing_title", "Row has no product title.", "error")
    if it.get("gtin") and not valid_gtin(it["gtin"]):
        add("gtin", "invalid_gtin", f"GTIN {it['gtin']} fails the check-digit test.", "error")
    if it.get("price") is None:
        add("price", "missing_price", "No price.")
    elif it["price"] <= 0:
        add("price", "invalid_price", "Price is zero or negative.", "error")
    if it.get("price") is not None and not it.get("currency"):
        add("currency", "missing_currency", "Price has no currency.")
    if not it.get("availability"):
        add("availability", "unknown_availability", "Availability is missing or not a recognised value.")
    if not it.get("url"):
        add("url", "missing_url", "No product URL (or not http/https).")
    if not it.get("image_url"):
        add("image_url", "missing_image", "No product image.")
    importable = not any(i["code"] in ("missing_id", "missing_title") for i in issues)
    return issues, importable


def content_hash(it: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps({k: it.get(k) for k in TRACKED}, sort_keys=True, default=str).encode()).hexdigest()


# ------------------------------------------------------------------------------ Shopify
_SHOPIFY_PRODUCTS = """
query Products($first: Int!, $after: String) {
  shop { name currencyCode primaryDomain { url } }
  products(first: $first, after: $after) {
    edges { node {
      id title handle vendor productType description onlineStoreUrl status
      featuredImage { url }
      variants(first: 100) { edges { node {
        id title sku barcode price availableForSale inventoryQuantity
        selectedOptions { name value } image { url }
      } } }
    } }
    pageInfo { hasNextPage endCursor }
  }
}
"""


async def shopify_products(shop: str, token: str, *, http: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    from app.connectors.commerce_reads import _status_error
    from app.connectors.oauth_providers import _shop_host
    from app.core.config import settings

    host = _shop_host(shop)
    version = getattr(settings, "SHOPIFY_API_VERSION", None) or "2025-01"
    url = f"https://{host}/admin/api/{version}/graphql.json"
    items: List[Dict[str, Any]] = []
    after, complete, shop_info = None, True, {}
    client = http or httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False)
    try:
        while True:
            try:
                res = await client.post(url, headers={"X-Shopify-Access-Token": token, "Content-Type": "application/json"},
                                        json={"query": _SHOPIFY_PRODUCTS, "variables": {"first": 50, "after": after}})
            except httpx.HTTPError as exc:
                raise CatalogError(f"Shopify could not be reached ({type(exc).__name__}).") from exc
            if res.status_code != 200:
                err = _status_error(res.status_code, "Shopify")
                raise CatalogError(str(err), err.code)
            body = res.json()
            if body.get("errors"):
                raise CatalogError("Shopify returned GraphQL errors (the connection needs the read_products scope).", "AUTH_FAILED")
            data = body.get("data") or {}
            shop_info = data.get("shop") or shop_info
            cur = shop_info.get("currencyCode")
            domain = ((shop_info.get("primaryDomain") or {}).get("url") or f"https://{host}").rstrip("/")
            conn = data.get("products") or {}
            for edge in conn.get("edges") or []:
                p = edge.get("node") or {}
                if str(p.get("status") or "ACTIVE").upper() != "ACTIVE":
                    continue
                purl = p.get("onlineStoreUrl") or (f"{domain}/products/{p['handle']}" if p.get("handle") else None)
                variants = [e.get("node") or {} for e in ((p.get("variants") or {}).get("edges") or [])]
                for v in variants or [{}]:
                    vtitle = v.get("title")
                    opts = {o.get("name"): o.get("value") for o in v.get("selectedOptions") or [] if o.get("value") != "Default Title"}
                    vid = str(v.get("id") or p.get("id") or "").rsplit("/", 1)[-1]
                    avail = v.get("availableForSale")
                    items.append(item(
                        external_id=vid, group_id=str(p.get("id") or "").rsplit("/", 1)[-1], sku=v.get("sku"),
                        gtin=v.get("barcode"), title=p.get("title") + (f" - {vtitle}" if vtitle and vtitle != "Default Title" and len(variants) > 1 else ""),
                        brand=p.get("vendor"), description=p.get("description"), price=parse_price(v.get("price"))[0], currency=cur,
                        availability=avail if isinstance(avail, bool) else None,
                        url=purl + (f"?variant={vid}" if purl and len(variants) > 1 else "") if purl else None,
                        image_url=(v.get("image") or {}).get("url") or (p.get("featuredImage") or {}).get("url"),
                        category=p.get("productType"), variant_attrs=opts, merchant=shop_info.get("name"),
                        attributes={"inventory_quantity": v.get("inventoryQuantity")}))
            page = conn.get("pageInfo") or {}
            if not page.get("hasNextPage") or len(items) >= MAX_PRODUCTS:
                complete = not page.get("hasNextPage")
                break
            after = page.get("endCursor")
    finally:
        if http is None:
            await client.aclose()
    return {"items": items[:MAX_PRODUCTS], "complete": complete, "note": "Shopify has no native reviews; ratings stay empty."}


# ------------------------------------------------------------------------------ WooCommerce
async def woocommerce_products(site_url: str, key: str, secret: str, *, http: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    from app.connectors.commerce_reads import ReadError, _safe_store_base, _status_error

    try:
        base = _safe_store_base(site_url)
    except ReadError as exc:
        raise CatalogError(str(exc), exc.code) from exc
    client = http or httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False)
    items: List[Dict[str, Any]] = []
    auth = (key, secret)
    complete = True
    try:
        async def get(path: str, params: Optional[Dict[str, str]] = None) -> httpx.Response:
            try:
                res = await client.get(f"{base}/wp-json/wc/v3{path}", params=params, auth=auth)
            except httpx.HTTPError as exc:
                raise CatalogError(f"WooCommerce could not be reached ({type(exc).__name__}).") from exc
            if res.status_code != 200:
                err = _status_error(res.status_code, "WooCommerce")
                raise CatalogError(str(err), err.code)
            return res

        currency = None
        try:
            currency = ((await get("/data/currencies/current")).json() or {}).get("code")
        except CatalogError:
            currency = None
        page = 1
        while True:
            res = await get("/products", {"per_page": "100", "page": str(page), "status": "publish"})
            rows = res.json() or []
            for p in rows:
                attrs = {a.get("name"): ", ".join(a.get("options") or []) for a in p.get("attributes") or [] if a.get("name")}
                common = dict(brand=next((v for k, v in attrs.items() if str(k).lower() in ("brand", "pa_brand")), None),
                              description=p.get("description") or p.get("short_description"),
                              category=", ".join(c.get("name") for c in p.get("categories") or [] if c.get("name")) or None,
                              rating=p.get("average_rating") if p.get("rating_count") else None,
                              review_count=p.get("rating_count"), currency=currency)
                if p.get("type") == "variable" and p.get("variations"):
                    vres = await get(f"/products/{p['id']}/variations", {"per_page": "100"})
                    for v in vres.json() or []:
                        opts = {a.get("name"): a.get("option") for a in v.get("attributes") or []}
                        items.append(item(external_id=v.get("id"), group_id=p.get("id"), sku=v.get("sku") or None,
                                          gtin=v.get("global_unique_id") or None,
                                          title=f"{p.get('name')} - {', '.join(str(x) for x in opts.values() if x)}" if opts else p.get("name"),
                                          price=parse_price(v.get("price"))[0], availability=v.get("stock_status"),
                                          url=v.get("permalink") or p.get("permalink"),
                                          image_url=(v.get("image") or {}).get("src") or ((p.get("images") or [{}])[0]).get("src"),
                                          variant_attrs=opts, attributes=attrs, **common))
                else:
                    items.append(item(external_id=p.get("id"), sku=p.get("sku") or None, gtin=p.get("global_unique_id") or None,
                                      title=p.get("name"), price=parse_price(p.get("price"))[0], availability=p.get("stock_status"),
                                      url=p.get("permalink"), image_url=((p.get("images") or [{}])[0]).get("src"),
                                      attributes=attrs, **common))
            total_pages = int(res.headers.get("x-wp-totalpages") or 1)
            if page >= total_pages or len(items) >= MAX_PRODUCTS:
                complete = page >= total_pages
                break
            page += 1
    finally:
        if http is None:
            await client.aclose()
    return {"items": items[:MAX_PRODUCTS], "complete": complete,
            "note": None if any(i["gtin"] for i in items) else "No GTINs: WooCommerce stores them in global_unique_id (WooCommerce 9.2+)."}


# ------------------------------------------------------------------------------ Google Merchant Center
MERCHANT_API = "https://merchantapi.googleapis.com"


def _merchant_item(p: Dict[str, Any], merchant: Optional[str]) -> Dict[str, Any]:
    a = p.get("productAttributes") or p.get("attributes") or {}
    gtins = a.get("gtins") or a.get("gtin") or []
    amt, cur = parse_price(a.get("salePrice") or a.get("price"))
    variant = {k: a.get(k) for k in ("color", "size", "material", "pattern") if a.get(k)}
    rating = None
    return item(external_id=p.get("offerId") or p.get("name"), group_id=a.get("itemGroupId"), sku=p.get("offerId"),
                gtin=gtins[0] if isinstance(gtins, list) and gtins else (gtins or None), mpn=a.get("mpn"),
                title=a.get("title"), brand=a.get("brand"), description=a.get("description"), price=amt, currency=cur,
                availability=a.get("availability"), url=a.get("link"), image_url=a.get("imageLink"),
                category=a.get("googleProductCategory") or (a.get("productTypes") or [None])[0], variant_attrs=variant,
                rating=rating, merchant=merchant,
                attributes={"condition": a.get("condition"), "feed_label": p.get("feedLabel"),
                            "content_language": p.get("contentLanguage"),
                            "merchant_center_issues": [i.get("description") for i in ((p.get("productStatus") or {}).get("itemLevelIssues") or [])][:10]})


async def merchant_center_products(token: str, account_id: str, *, http: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    client = http or httpx.AsyncClient(timeout=TIMEOUT)
    if not account_id:
        # Only one account visible to this Google user: use it. Several: the customer must choose.
        try:
            res = await client.get(f"{MERCHANT_API}/accounts/v1/accounts", headers={"Authorization": f"Bearer {token}"})
            accounts = (res.json() or {}).get("accounts") or [] if res.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            accounts = []
        if len(accounts) == 1:
            account_id = str(accounts[0].get("accountId") or str(accounts[0].get("name") or "").rsplit("/", 1)[-1])
        else:
            if http is None:
                await client.aclose()
            raise CatalogError("Enter your Merchant Center account ID: this Google user can see "
                               f"{len(accounts) or 'no'} accounts.", "INVALID_INPUT")
    if not re.fullmatch(r"\d{3,20}", account_id or ""):
        if http is None:
            await client.aclose()
        raise CatalogError("Enter your Merchant Center account ID (digits only).", "INVALID_INPUT")
    items: List[Dict[str, Any]] = []
    page_token, complete = None, True
    try:
        while True:
            params = {"pageSize": "250", **({"pageToken": page_token} if page_token else {})}
            try:
                res = await client.get(f"{MERCHANT_API}/products/v1/accounts/{account_id}/products",
                                       params=params, headers={"Authorization": f"Bearer {token}"})
            except httpx.HTTPError as exc:
                raise CatalogError(f"Merchant Center could not be reached ({type(exc).__name__}).") from exc
            if res.status_code in (401, 403):
                raise CatalogError(f"Merchant Center rejected the authorization (HTTP {res.status_code}).", "AUTH_FAILED")
            if res.status_code != 200:
                raise CatalogError(f"Merchant Center request failed (HTTP {res.status_code}).")
            body = res.json() or {}
            items += [_merchant_item(p, None) for p in body.get("products") or []]
            page_token = body.get("nextPageToken")
            if not page_token or len(items) >= MAX_PRODUCTS:
                complete = not page_token
                break
    finally:
        if http is None:
            await client.aclose()
    return {"items": items[:MAX_PRODUCTS], "complete": complete, "note": None}


# ------------------------------------------------------------------------------ feeds & CSV
_ALIASES = {
    "external_id": ("id", "product_id", "item_id", "g:id", "offer_id", "variant_id"),
    "sku": ("sku", "variant_sku", "product_sku"),
    "gtin": ("gtin", "barcode", "ean", "upc", "isbn", "gtin13", "gtin12", "gtin14", "gtin8", "variant_barcode"),
    "mpn": ("mpn",),
    "title": ("title", "name", "product_title", "product_name"),
    "brand": ("brand", "vendor", "manufacturer"),
    "description": ("description", "body", "body_html", "product_description"),
    "price": ("sale_price", "price", "variant_price", "regular_price"),
    "currency": ("currency", "price_currency", "currency_code"),
    "availability": ("availability", "stock_status", "in_stock", "stock"),
    "url": ("link", "url", "product_url", "permalink"),
    "image_url": ("image_link", "image", "image_url", "image_src", "variant_image"),
    "group_id": ("item_group_id", "parent_id", "group_id", "parent_sku", "handle"),
    "category": ("product_type", "google_product_category", "category", "type"),
    "rating": ("rating", "product_rating", "average_rating"),
    "review_count": ("review_count", "reviews", "rating_count", "reviews_count"),
}
_VARIANT_KEYS = ("color", "colour", "size", "material", "pattern", "style", "capacity", "storage", "option1", "option2")


def _clean_key(k: str) -> str:
    return re.sub(r"[^a-z0-9:]+", "_", (k or "").strip().lower()).strip("_")


def from_record(rec: Dict[str, Any], *, country: str = "") -> Dict[str, Any]:
    r = {_clean_key(k).removeprefix("g:"): v for k, v in rec.items() if v not in (None, "")}
    pick = {f: next((r[a.removeprefix("g:")] for a in names if r.get(a.removeprefix("g:")) not in (None, "")), None)
            for f, names in _ALIASES.items()}
    amt, cur = parse_price(pick["price"], country)
    known = {a.removeprefix("g:") for names in _ALIASES.values() for a in names}
    variant = {k: r[k] for k in _VARIANT_KEYS if r.get(k)}
    extra = {k: v for k, v in r.items() if k not in known and k not in _VARIANT_KEYS}
    return item(external_id=pick["external_id"] or pick["sku"], group_id=pick["group_id"], sku=pick["sku"], gtin=pick["gtin"],
                mpn=pick["mpn"], title=pick["title"], brand=pick["brand"], description=pick["description"], price=amt,
                currency=pick["currency"] or cur, availability=pick["availability"], url=pick["url"],
                image_url=pick["image_url"], category=pick["category"], rating=pick["rating"],
                review_count=pick["review_count"], variant_attrs=variant, attributes=extra)


def parse_table(text: str, *, country: str = "") -> Dict[str, Any]:
    sample = text[:4096]
    delim = "\t" if sample.count("\t") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    if not reader.fieldnames:
        raise CatalogError("The file has no header row.", "INVALID_INPUT")
    cols = {_clean_key(f).removeprefix("g:") for f in reader.fieldnames}
    if not cols & {"title", "name", "product_title", "product_name"}:
        raise CatalogError("No title/name column found. Required columns: id or sku, and title.", "INVALID_INPUT")
    items = [from_record(row, country=country) for i, row in enumerate(reader) if i < MAX_PRODUCTS]
    return {"items": items, "complete": True, "columns": sorted(cols)}


def parse_xml_feed(text: str, *, country: str = "") -> Dict[str, Any]:
    try:
        root = ET.fromstring(text.encode() if isinstance(text, str) else text)
    except ET.ParseError as exc:
        raise CatalogError(f"The feed is not valid XML ({exc}).", "INVALID_INPUT") from exc
    nodes = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] in ("item", "entry")]
    items = []
    for n in nodes[:MAX_PRODUCTS]:
        rec: Dict[str, Any] = {}
        for ch in n:
            tag = ch.tag.rsplit("}", 1)[-1]
            if tag == "link" and ch.get("href"):
                rec.setdefault("link", ch.get("href"))
                continue
            if tag in ("shipping", "tax", "installment", "product_detail"):
                continue
            val = (ch.text or "").strip()
            if val and tag not in rec:
                rec[tag] = val
        items.append(from_record(rec, country=country))
    if not nodes:
        raise CatalogError("No <item> or <entry> elements: this is not a product feed.", "INVALID_INPUT")
    return {"items": items, "complete": len(nodes) <= MAX_PRODUCTS}


def parse_feed(text: str, *, country: str = "") -> Dict[str, Any]:
    return parse_xml_feed(text, country=country) if text.lstrip().startswith("<") else parse_table(text, country=country)


# ------------------------------------------------------------------------------ structured data
_LD_RE = re.compile(r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.S | re.I)


def _walk(node: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if isinstance(node, list):
        for x in node:
            out += _walk(x)
    elif isinstance(node, dict):
        t = node.get("@type")
        types = t if isinstance(t, list) else [t]
        if any(str(x) in ("Product", "ProductGroup", "IndividualProduct", "ProductModel") for x in types):
            out.append(node)
        else:
            for k in ("@graph", "mainEntity", "itemListElement", "item"):
                if k in node:
                    out += _walk(node[k])
    return out


def jsonld_products(html: str) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    for raw in _LD_RE.findall(html or ""):
        try:
            data = json.loads(raw.strip())
        except ValueError:
            try:
                data = json.loads(re.sub(r",\s*([}\]])", r"\1", raw.strip()))
            except ValueError:
                continue
        found += _walk(data)
    return found


def _first(v: Any) -> Any:
    return v[0] if isinstance(v, list) and v else v


def _brand(v: Any) -> Optional[str]:
    v = _first(v)
    return (v.get("name") if isinstance(v, dict) else v) or None


def _image(v: Any) -> Optional[str]:
    v = _first(v)
    return (v.get("url") or v.get("contentUrl")) if isinstance(v, dict) else v


def schema_offer(node: Dict[str, Any], country: str = "") -> Dict[str, Any]:
    """Price, currency and availability declared by a schema.org Product's offers."""
    offers = node.get("offers")
    offer = _first(offers) if not isinstance(offers, dict) else offers
    if not isinstance(offer, dict):
        return {"price": None, "currency": None, "availability": None}
    if str(offer.get("@type")) == "AggregateOffer" and isinstance(offer.get("offers"), list) and offer["offers"]:
        offer = {**offer, **offer["offers"][0]}
    raw = offer.get("price") if offer.get("price") is not None else offer.get("lowPrice")
    if raw is None and isinstance(offer.get("priceSpecification"), dict):
        raw = offer["priceSpecification"].get("price")
    amt, cur = parse_price(raw, country)
    return {"price": amt, "currency": offer.get("priceCurrency") or cur, "availability": norm_availability(offer.get("availability"))}


def _offer_url(node: Dict[str, Any]) -> Optional[str]:
    o = node.get("offers")
    o = _first(o) if isinstance(o, list) else o
    return o.get("url") if isinstance(o, dict) else None


def schema_to_items(node: Dict[str, Any], page_url: str, country: str = "") -> List[Dict[str, Any]]:
    variants = node.get("hasVariant") if str(node.get("@type")) == "ProductGroup" else None
    rating = node.get("aggregateRating") if isinstance(node.get("aggregateRating"), dict) else {}
    group = node.get("productGroupID") or node.get("sku") or page_url
    nodes = variants if isinstance(variants, list) and variants else [node]
    out = []
    for v in nodes:
        if not isinstance(v, dict):
            continue
        offer = schema_offer(v if v.get("offers") else node, country)
        gtin = next((v.get(k) for k in ("gtin", "gtin13", "gtin12", "gtin14", "gtin8") if v.get(k)), None)
        attrs = {k: v.get(k) for k in ("color", "size", "material", "pattern") if isinstance(v.get(k), str)}
        out.append(item(external_id=v.get("sku") or v.get("@id") or gtin or (page_url if v is node else None),
                        group_id=group if v is not node else None, sku=v.get("sku"), gtin=gtin, mpn=v.get("mpn"),
                        title=v.get("name") or node.get("name"), brand=_brand(v.get("brand") or node.get("brand")),
                        description=v.get("description") or node.get("description"), price=offer["price"],
                        currency=offer["currency"], availability=offer["availability"],
                        url=v.get("url") or _offer_url(v) or page_url,
                        image_url=_image(v.get("image") or node.get("image")), category=node.get("category"),
                        rating=rating.get("ratingValue"), review_count=rating.get("reviewCount") or rating.get("ratingCount"),
                        variant_attrs=attrs))
    for o in out:
        o["url"] = o["url"] or _url(page_url)
    return out


async def structured_data_products(urls: List[str], fetch_fn: FetchFn, *, country: str = "") -> Dict[str, Any]:
    """Products declared in schema.org markup on the given pages, or on pages listed in a sitemap."""
    pages: List[str] = []
    errors: List[Dict[str, Any]] = []
    for u in urls:
        if u.endswith(".xml") or "sitemap" in u:
            try:
                st, fu, body = await fetch_fn(u)
            except Exception as exc:  # noqa: BLE001 - reported per URL
                errors.append({"url": u, "code": "fetch_failed", "message": type(exc).__name__})
                continue
            host = urlsplit(fu or u).hostname
            pages += [x for x in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", body or "") if urlsplit(x).hostname == host]
        else:
            pages.append(u)
    pages = list(dict.fromkeys(pages))
    items: List[Dict[str, Any]] = []
    for u in pages[:MAX_PAGES]:
        try:
            st, fu, body = await fetch_fn(u)
        except PermissionError:
            errors.append({"url": u, "code": "robots_blocked", "message": "robots.txt does not allow fetching this page."})
            continue
        except Exception as exc:  # noqa: BLE001
            errors.append({"url": u, "code": "fetch_failed", "message": type(exc).__name__})
            continue
        if not st or st >= 400:
            errors.append({"url": u, "code": "broken_url", "message": f"HTTP {st}"})
            continue
        nodes = jsonld_products(body)
        if not nodes:
            errors.append({"url": u, "code": "no_product_schema", "message": "No schema.org Product markup on this page."})
        for n in nodes:
            items += schema_to_items(n, fu or u, country)
    return {"items": items, "complete": len(pages) <= MAX_PAGES, "errors": errors, "pages": min(len(pages), MAX_PAGES)}


# ------------------------------------------------------------------------------ credentials
def _integration(org: str, iid: str, expected: Tuple[str, ...]) -> Tuple[Any, Dict[str, Any], Dict[str, Any]]:
    from app.connectors.store import connector_store

    integ = connector_store.get_integration_for_org(iid, org)
    if integ is None:
        raise CatalogError("That connection does not exist in this organization.", "NOT_CONNECTED")
    prov = getattr(integ.provider, "value", integ.provider)
    if prov not in expected:
        raise CatalogError(f"That connection is {prov}, not {' / '.join(expected)}.", "INVALID_INPUT")
    creds = connector_store.get_credentials(integ.integration_id)
    extra = dict((creds.extra or {}) if creds else {})
    raw = (creds.api_key or creds.access_token or "") if creds else ""
    token: Dict[str, Any] = {}
    if raw.lstrip().startswith("{"):
        try:
            token = json.loads(raw)
        except ValueError:
            token = {}
    elif raw:
        token = {"access_token": raw}
    return integ, extra, token


def connections(org: str) -> List[Dict[str, Any]]:
    """Commerce connections this organization already has, usable as catalogue sources."""
    from app.connectors.store import connector_store

    out = []
    for integ in connector_store.list_integrations(org):
        prov = getattr(integ.provider, "value", integ.provider)
        kind = {"shopify": "shopify", "woocommerce": "woocommerce", "google_merchant_center": "merchant_center"}.get(prov)
        if kind:
            out.append({"integration_id": integ.integration_id, "kind": kind, "target": integ.target_url,
                        "settings": {k: v for k, v in (integ.settings or {}).items() if k in ("merchant_account_id",)}})
    return out


async def _google_token(token: Dict[str, Any]) -> str:
    import asyncio

    if token.get("access_token"):
        return token["access_token"]
    if token.get("refresh_token"):
        from app.connectors.google.google_api import refresh_google_access_token

        return await asyncio.to_thread(refresh_google_access_token, token["refresh_token"])
    raise CatalogError("The Merchant Center connection has no token. Reconnect it.", "AUTH_FAILED")


async def fetch_source(org: str, project: Dict[str, Any], source: Dict[str, Any], *, data: Optional[str] = None,
                       fetch_fn: Optional[FetchFn] = None, http: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    """Read one source. ``data`` is the uploaded file for a CSV source."""
    kind, cfg = source["kind"], source.get("config") or {}
    country = (next((m for m in project.get("markets") or [] if m.get("is_default")), {}) or {}).get("country") or ""
    if kind == "csv":
        if not data:
            raise CatalogError("Upload a CSV file to import.", "INVALID_INPUT")
        return parse_table(data, country=country)
    if kind == "shopify":
        integ, extra, tok = _integration(org, cfg.get("integration_id", ""), ("shopify",))
        shop = extra.get("shop") or (integ.target_url or "").replace("https://", "").replace("http://", "").split("/")[0]
        return await shopify_products(shop, extra.get("access_token") or tok.get("access_token") or "", http=http)
    if kind == "woocommerce":
        _, extra, _ = _integration(org, cfg.get("integration_id", ""), ("woocommerce",))
        return await woocommerce_products(extra.get("site_url", ""), extra.get("consumer_key", ""), extra.get("consumer_secret", ""), http=http)
    if kind == "merchant_center":
        integ, _, tok = _integration(org, cfg.get("integration_id", ""), ("google_merchant_center",))
        account = str(cfg.get("merchant_account_id") or (integ.settings or {}).get("merchant_account_id") or "")
        return await merchant_center_products(await _google_token(tok), account, http=http)
    close = None
    if fetch_fn is None:
        from app.source_intel.service import default_fetch

        # one byte over the limit is enough to know the feed was cut
        fetch_fn, close = default_fetch(html_only=False, max_bytes=MAX_FEED_BYTES + 1) if kind == "feed_url" else default_fetch()
    try:
        if kind == "feed_url":
            from app.core.security.ssrf import is_safe_url

            ok, why = is_safe_url(cfg.get("url", ""))
            if not ok:
                raise CatalogError(f"This feed URL is not allowed: {why}", "INVALID_INPUT")
            try:
                st, _, body = await fetch_fn(cfg["url"])
            except PermissionError as exc:
                raise CatalogError("robots.txt does not allow fetching the feed.", "INVALID_INPUT") from exc
            except Exception as exc:  # noqa: BLE001
                raise CatalogError(f"The feed could not be fetched ({type(exc).__name__}).") from exc
            if not st or st >= 400 or not body:
                raise CatalogError(f"The feed URL returned HTTP {st}.")
            if len(body.encode()) > MAX_FEED_BYTES:
                raise CatalogError(f"The feed is larger than {MAX_FEED_BYTES // 1_000_000} MB.", "INVALID_INPUT")
            return await asyncio.to_thread(parse_feed, body, country=country)
        if kind == "structured_data":
            return await structured_data_products(cfg.get("urls") or [], fetch_fn, country=country)
    finally:
        if close:
            await close()
    raise CatalogError(f"Unknown source kind '{kind}'.", "INVALID_INPUT")


# ------------------------------------------------------------------------------ sync
def _store_value(v: Any) -> Optional[str]:
    if v is None:
        return None
    return json.dumps(v, sort_keys=True) if isinstance(v, (dict, list)) else str(v)


def apply(org: str, pid: str, source: Dict[str, Any], fetched: Dict[str, Any], sync_id: str, *,
          merchant_default: Optional[str] = None) -> Tuple[Dict[str, int], List[Dict[str, Any]]]:
    """Write fetched items: create, update (one change row per field), and mark missing items removed
    (only when the read was complete, so a partial read never deletes products)."""
    sid = source["source_id"]
    t = store.now()
    counts = {"fetched": 0, "created": 0, "updated": 0, "unchanged": 0, "removed": 0, "restored": 0, "rejected": 0, "duplicates_in_source": 0}
    errors: List[Dict[str, Any]] = list(fetched.get("errors") or [])
    seen: set = set()
    with store.connect() as c:
        existing = store.source_products(c, org, pid, sid)
        for it in fetched.get("items") or []:
            counts["fetched"] += 1
            issues, ok = validate(it)
            ref = it.get("external_id") or it.get("sku") or it.get("title") or f"row {counts['fetched']}"
            errors += [{"ref": str(ref), **i} for i in issues if i["severity"] == "error"]
            if not ok:
                counts["rejected"] += 1
                continue
            if it["external_id"] in seen:
                counts["duplicates_in_source"] += 1
                errors.append({"ref": it["external_id"], "field": "external_id", "code": "duplicate_id",
                               "message": "The same product id appears more than once in this source; the first was kept.", "severity": "error"})
                continue
            seen.add(it["external_id"])
            it["merchant"] = it.get("merchant") or merchant_default
            h = content_hash(it)
            old = existing.get(it["external_id"])
            vals = (it["group_id"], it["sku"], it["gtin"], it["mpn"], it["title"], it["brand"], it["description"], it["price"],
                    it["currency"], it["availability"], it["url"], it["image_url"], it["category"],
                    json.dumps(it["variant_attrs"]), json.dumps(it["attributes"], default=str), it["rating"], it["review_count"],
                    it["merchant"], h)
            if old is None:
                key = store.new_id("prd")
                c.execute("""INSERT INTO shp_products (product_key, org_id, project_id, source_id, source_kind, external_id, group_id,
                             sku, gtin, mpn, title, brand, description, price, currency, availability, url, image_url, category,
                             variant_attrs_json, attributes_json, rating, review_count, merchant, content_hash, first_seen, last_seen,
                             updated_at, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'active')""",
                          (key, org, pid, sid, source["kind"], it["external_id"], *vals, t, t, t))
                c.execute("INSERT INTO shp_changes VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (store.new_id("chg"), org, pid, key, sync_id, "created", None, None, it["title"], t))
                counts["created"] += 1
                continue
            key = old["product_key"]
            if old["status"] != "active":
                c.execute("INSERT INTO shp_changes VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (store.new_id("chg"), org, pid, key, sync_id, "restored", None, None, None, t))
                counts["restored"] += 1
            if old["content_hash"] == h:
                c.execute("UPDATE shp_products SET last_seen=?, status='active', removed_at=NULL WHERE product_key=? AND org_id=?", (t, key, org))
                counts["unchanged"] += 1
                continue
            for f in TRACKED:
                a, b = old.get(f), it.get(f)
                if _store_value(a) != _store_value(b) and not (a in (None, {}, "") and b in (None, {}, "")):
                    c.execute("INSERT INTO shp_changes VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (store.new_id("chg"), org, pid, key, sync_id, "updated", f,
                               (_store_value(a) or "")[:500] or None, (_store_value(b) or "")[:500] or None, t))
            c.execute("""UPDATE shp_products SET group_id=?, sku=?, gtin=?, mpn=?, title=?, brand=?, description=?, price=?, currency=?,
                         availability=?, url=?, image_url=?, category=?, variant_attrs_json=?, attributes_json=?, rating=?, review_count=?,
                         merchant=?, content_hash=?, last_seen=?, updated_at=?, status='active', removed_at=NULL
                         WHERE product_key=? AND org_id=? AND project_id=?""", (*vals, t, t, key, org, pid))
            counts["updated"] += 1
        if fetched.get("complete", True):
            for ext, old in existing.items():
                if ext not in seen and old["status"] == "active":
                    c.execute("UPDATE shp_products SET status='removed', removed_at=? WHERE product_key=? AND org_id=?", (t, old["product_key"], org))
                    c.execute("INSERT INTO shp_changes VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (store.new_id("chg"), org, pid, old["product_key"], sync_id, "removed", None, None, None, t))
                    counts["removed"] += 1
    return counts, errors


async def sync(org: str, project: Dict[str, Any], source_id: str, *, trigger: str = "manual", data: Optional[str] = None,
               fetch_fn: Optional[FetchFn] = None, http: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
    pid = project["project_id"]
    source = store.get_source(org, pid, source_id)
    if source is None:
        raise KeyError(source_id)
    sync_id = store.insert_sync(org, pid, source_id, trigger)
    try:
        fetched = await fetch_source(org, project, source, data=data, fetch_fn=fetch_fn, http=http)
    except CatalogError as exc:
        store.finish_sync(org, pid, sync_id, "FAILED", {}, [], f"{exc.code}: {exc}")
        store.update_source(org, pid, source_id, last_sync_at=store.now(), last_status="FAILED")
        return {"sync_id": sync_id, "status": "FAILED", "reason": str(exc), "code": exc.code}
    settings = store.settings(org, pid)
    merchant = (settings.get("own_merchant_names") or [None])[0] or (project.get("brand") or {}).get("brand_name")
    counts, errors = apply(org, pid, source, fetched, sync_id, merchant_default=merchant)
    status = "COMPLETED" if fetched.get("complete", True) and not counts["rejected"] else "PARTIAL"
    reason = None if fetched.get("complete", True) else f"Read stopped at {MAX_PRODUCTS} products (or {MAX_PAGES} pages); missing products were not marked removed."
    if fetched.get("note"):
        reason = f"{reason + ' ' if reason else ''}{fetched['note']}"
    store.finish_sync(org, pid, sync_id, status, counts, errors, reason)
    store.update_source(org, pid, source_id, last_sync_at=store.now(), last_status=status)
    return {"sync_id": sync_id, "status": status, "counts": counts, "errors": errors[:50], "reason": reason}


async def sync_all_due() -> int:
    """Scheduler entry: sync every source with automatic sync due."""
    import logging

    from app.workspace.store import ProjectNotFound, get_registry

    log = logging.getLogger(__name__)
    n = 0
    for s in store.due_sources():
        if s["kind"] not in SYNCABLE:
            continue
        try:
            project = get_registry().get_project(s["org_id"], s["project_id"])
        except ProjectNotFound:
            continue
        try:
            await sync(s["org_id"], project, s["source_id"], trigger="scheduled")
            n += 1
        except Exception as exc:  # one source must not stop the others
            log.warning("Catalogue sync failed for %s: %s", s["source_id"], type(exc).__name__)
    return n
