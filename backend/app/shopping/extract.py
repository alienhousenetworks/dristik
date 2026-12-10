"""Products displayed in a shopping response: structured product cards, and products named in the answer.

Every row keeps ``evidence``: the raw card object, or the answer line it came from. Prices, positions,
merchants and links are read from that evidence only.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from app.shopping.catalog import norm_availability, parse_price

_CARD_CONTAINER = re.compile(r"product|shopping", re.I)
_PAID = re.compile(r"paid|ads?$|sponsor", re.I)
_TITLE_KEYS = ("title", "name", "product_name", "product_title")
_URL_KEYS = ("url", "link", "product_url", "offer_url", "merchant_url", "marketplace_url", "shopping_url")
_IMG_KEYS = ("image_url", "image", "thumbnail", "thumbnail_url", "img", "images")
_MERCHANT_KEYS = ("seller", "merchant", "merchant_name", "merchants", "store", "source", "marketplace", "retailer", "domain")
_CHECKOUT_KEYS = ("checkout", "instant_checkout", "buy_button", "add_to_cart", "checkout_url", "buy_url", "is_checkout_available")
_AVAIL_TEXT = re.compile(r"\b(in stock|out of stock|sold out|pre-?order|back-?order(?:ed)?|limited stock)\b", re.I)


def _host(url: Optional[str]) -> Optional[str]:
    try:
        h = (urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return None
    return h.removeprefix("www.") or None


def _first_str(d: Dict[str, Any], keys) -> Optional[str]:
    for k in keys:
        v = d.get(k)
        if isinstance(v, list) and v:
            v = v[0]
        if isinstance(v, dict):
            v = v.get("url") or v.get("name") or v.get("title")
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _is_card(d: Dict[str, Any]) -> bool:
    return bool(_first_str(d, _TITLE_KEYS)) and any(d.get(k) not in (None, "", [], {}) for k in
                                                     ("price", "seller", "merchant", "merchants", "url", "link", "image_url", "rating", "product_id", "offers"))


def _collect(node: Any, inside: bool, out: List[Dict[str, Any]], path: str) -> None:
    if isinstance(node, list):
        for x in node:
            _collect(x, inside, out, path)
        return
    if not isinstance(node, dict):
        return
    t = str(node.get("type") or "")
    if _PAID.search(t):
        return
    here = inside or bool(_CARD_CONTAINER.search(t))
    if here and _is_card(node) and not isinstance(node.get("items"), list):
        out.append({"card": node, "container": path or t})
        return
    for k, v in node.items():
        if isinstance(v, (list, dict)):
            _collect(v, here or bool(_CARD_CONTAINER.search(k)) and k not in ("references", "links"), out, t or path)


def _rating(card: Dict[str, Any]) -> Tuple[Optional[float], Optional[int]]:
    r = card.get("rating") or card.get("product_rating")
    val, cnt = None, None
    if isinstance(r, dict):
        val, cnt = r.get("value") or r.get("rating"), r.get("votes_count") or r.get("reviews_count") or r.get("count")
    elif isinstance(r, (int, float, str)):
        val = r
    cnt = cnt or card.get("reviews_count") or card.get("review_count") or card.get("reviews")
    try:
        val = round(float(val), 2) if val not in (None, "") else None
    except (TypeError, ValueError):
        val = None
    try:
        cnt = int(re.sub(r"\D", "", str(cnt))) if cnt not in (None, "") and re.search(r"\d", str(cnt)) else None
    except ValueError:
        cnt = None
    return val, cnt


def card_row(card: Dict[str, Any], position: int, country: str) -> Dict[str, Any]:
    offer = None
    for k in ("offers", "merchants", "sellers"):
        v = card.get(k)
        if isinstance(v, list) and v and isinstance(v[0], dict):
            offer = v[0]
            break
    src = {**(offer or {}), **{k: v for k, v in card.items() if v not in (None, "", [], {})}}
    price_raw = src.get("price")
    price_text = None
    if isinstance(price_raw, dict):
        price_text = price_raw.get("displayed_price")
        amt, cur = parse_price(price_raw.get("current") if price_raw.get("current") is not None else price_raw, country)
        cur = price_raw.get("currency") or cur
    else:
        price_text = str(price_raw) if price_raw not in (None, "") else None
        amt, cur = parse_price(price_raw, country)
    if amt is None and src.get("displayed_price"):
        price_text = src["displayed_price"]
        amt, cur = parse_price(price_text, country)
    cur = src.get("currency") or cur
    merchant = _first_str(src, _MERCHANT_KEYS)
    if merchant:
        merchant = re.sub(r"\s*\+\s*(others?|more).*$", "", merchant, flags=re.I).strip() or None
    url = _first_str(src, _URL_KEYS)
    url = url if url and re.match(r"^https?://", url) else None
    image = _first_str(src, _IMG_KEYS)
    image = image if image and re.match(r"^https?://", image) else None
    avail = norm_availability(src.get("availability") or src.get("stock_status"))
    if avail is None:
        m = _AVAIL_TEXT.search(" ".join(str(src.get(k) or "") for k in ("snippet", "text", "description", "delivery_info")))
        avail = norm_availability(m.group(1).replace("-", "")) if m else None
    rating, reviews = _rating(src)
    checkout = next((k for k in _CHECKOUT_KEYS if src.get(k)), None)
    merchant_domain = _host(src.get("domain") if isinstance(src.get("domain"), str) and "." in str(src.get("domain")) else None) or _host(url)
    return {"display": "product_card", "position": position, "title": _first_str(src, _TITLE_KEYS),
            "brand": src.get("brand") if isinstance(src.get("brand"), str) else None,
            "price": amt, "currency": (str(cur).upper()[:3] if cur else None), "price_text": price_text,
            "merchant": merchant, "merchant_domain": merchant_domain, "url": url, "image_url": image,
            "rating": rating, "review_count": reviews, "availability": avail,
            "purchase_action": "checkout" if checkout else ("link" if url else None),
            "gtins": [str(g) for g in (src.get("gtins") or ([src["gtin"]] if src.get("gtin") else []))],
            "evidence": {"source": "product_card", "card": card, "provider_rank": card.get("rank_group") or card.get("rank_absolute") or card.get("position")}}


def cards(payload: Any, country: str = "") -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    _collect(payload, False, found, "")
    rows, seen = [], set()
    for f in found:
        r = card_row(f["card"], len(rows) + 1, country)
        sig = (r["title"] or "").lower(), r["merchant"], r["price"]
        if not r["title"] or sig in seen:
            continue
        seen.add(sig)
        r["position"] = len(rows) + 1
        r["evidence"]["container"] = f["container"]
        rows.append(r)
    return rows


def answer_text(payload: Any) -> str:
    """The answer text in a provider result: markdown/text of text-like elements, AI Overview text."""
    parts: List[str] = []

    def walk(n: Any) -> None:
        if isinstance(n, list):
            for x in n:
                walk(x)
        elif isinstance(n, dict):
            t = str(n.get("type") or "")
            if _CARD_CONTAINER.search(t) or _PAID.search(t):
                return
            if (re.search(r"text|ai_overview|answer|ai_mode", t) or not t) and isinstance(n.get("markdown"), str):
                parts.append(n["markdown"])
                return
            if re.search(r"text|paragraph|answer", t) and isinstance(n.get("text"), str):
                parts.append(n["text"])
                return
            for v in n.values():
                if isinstance(v, (list, dict)):
                    walk(v)

    walk(payload)
    return "\n".join(dict.fromkeys(p.strip() for p in parts if p and p.strip()))


_LIST_LINE = re.compile(r"^\s*(?:\d+[.)]|[-*•]|#{2,4})\s+(.*)$")
_BOLD = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_MD_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_PRICE_IN_TEXT = re.compile(r"(?:[₹€£$]|rs\.?\s?|inr\s?|usd\s?)\s?\d[\d,]*(?:\.\d{1,2})?|\d[\d,]*(?:\.\d{1,2})?\s?(?:USD|EUR|GBP|INR|AUD|CAD)\b", re.I)
_NOT_PRODUCT = re.compile(r"^(pros|cons|price|key features?|features|why|best for|verdict|summary|conclusion|bottom line|"
                          r"overview|specs?|specifications|note|tip|budget|considerations?|what to look for|faqs?)\b", re.I)


def _head(line: str) -> Optional[str]:
    m = _BOLD.search(line)
    head = (m.group(1) or m.group(2)) if m else None
    if not head:
        lk = _MD_LINK.search(line)
        head = lk.group(1) if lk and lk.start() < 5 else None
    if not head:
        head = re.split(r"\s[–—-]\s|:\s|\s\(", line, maxsplit=1)[0]
    head = re.sub(r"[*_`#]", "", head or "").strip(" .:-–—")
    if not head or len(head) < 3 or len(head) > 120 or _NOT_PRODUCT.match(head) or not re.search(r"[A-Za-z]", head):
        return None
    if len(head.split()) > 14:
        return None
    return head


def text_mentions(text: str, country: str = "") -> List[Dict[str, Any]]:
    """Product-like names from list items / headings in the answer, in order, with the price on the same line."""
    rows: List[Dict[str, Any]] = []
    seen = set()
    for line in (text or "").splitlines():
        m = _LIST_LINE.match(line)
        if not m:
            continue
        head = _head(m.group(1))
        if not head or head.lower() in seen:
            continue
        seen.add(head.lower())
        pm = _PRICE_IN_TEXT.search(line)
        amt, cur = parse_price(pm.group(0), country) if pm else (None, None)
        lk = _MD_LINK.search(line)
        rows.append({"display": "text_mention", "position": len(rows) + 1, "title": head, "brand": None,
                     "price": amt, "currency": cur, "price_text": pm.group(0) if pm else None, "merchant": None,
                     "merchant_domain": _host(lk.group(2)) if lk else None, "url": lk.group(2) if lk else None,
                     "image_url": None, "rating": None, "review_count": None, "availability": None,
                     "purchase_action": None, "gtins": [],
                     "evidence": {"source": "answer_text", "line": line.strip()[:600]}})
    return rows[:30]
