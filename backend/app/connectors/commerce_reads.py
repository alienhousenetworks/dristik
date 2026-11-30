"""Read-only data pulls for commerce and CMS connections (Shopify, WooCommerce, Webflow).

Every function returns normalized rows taken from the provider response, plus
provenance. Missing values stay None. Customer-supplied hosts are SSRF-checked.
Nothing is written to the customer's store or site.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx

from app.core.config import settings

TIMEOUT = httpx.Timeout(20.0, connect=8.0)


class ReadError(RuntimeError):
    def __init__(self, message: str, code: str = "UNAVAILABLE"):
        super().__init__(message)
        self.code = code


def _money(value: Any) -> Optional[float]:
    try:
        return round(float(value), 2) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _since(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 365)))).strftime("%Y-%m-%dT%H:%M:%SZ")


def _status_error(status: int, label: str) -> ReadError:
    if status in (401, 403):
        return ReadError(f"{label} rejected the credentials or the required scope is missing (HTTP {status}).", "AUTH_FAILED")
    if status == 429:
        return ReadError(f"{label} rate-limited the request.", "RATE_LIMITED")
    return ReadError(f"{label} request failed (HTTP {status}).")


# --- Shopify ----------------------------------------------------------------------

_SHOPIFY_ORDERS = """
query Orders($first: Int!, $query: String) {
  orders(first: $first, query: $query, sortKey: CREATED_AT, reverse: true) {
    edges { node {
      id name createdAt displayFinancialStatus cancelledAt
      totalPriceSet { shopMoney { amount currencyCode } }
      totalRefundedSet { shopMoney { amount currencyCode } }
    } }
    pageInfo { hasNextPage }
  }
}
"""


async def shopify_orders(shop: str, token: str, days: int = 30, limit: int = 50) -> Dict[str, Any]:
    from app.connectors.oauth_providers import _shop_host

    host = _shop_host(shop)
    version = getattr(settings, "SHOPIFY_API_VERSION", None) or "2025-01"
    url = f"https://{host}/admin/api/{version}/graphql.json"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as client:
            res = await client.post(
                url,
                headers={"X-Shopify-Access-Token": token, "Content-Type": "application/json"},
                json={"query": _SHOPIFY_ORDERS, "variables": {"first": max(1, min(limit, 250)), "query": f"created_at:>={_since(days)}"}},
            )
    except httpx.HTTPError as exc:
        raise ReadError(f"Shopify could not be reached ({type(exc).__name__}).") from exc
    if res.status_code != 200:
        raise _status_error(res.status_code, "Shopify")
    body = res.json()
    if body.get("errors"):
        raise ReadError("Shopify returned GraphQL errors (check the read_orders scope).", "AUTH_FAILED")
    edges = (((body.get("data") or {}).get("orders") or {}).get("edges")) or []
    rows: List[Dict[str, Any]] = []
    for edge in edges:
        node = edge.get("node") or {}
        total = ((node.get("totalPriceSet") or {}).get("shopMoney")) or {}
        refunded = ((node.get("totalRefundedSet") or {}).get("shopMoney")) or {}
        rows.append({
            "order_id": node.get("id"),
            "order_number": node.get("name"),
            "created_at": node.get("createdAt"),
            "status": (node.get("displayFinancialStatus") or "").lower() or None,
            "cancelled": bool(node.get("cancelledAt")),
            "currency": total.get("currencyCode"),
            "total": _money(total.get("amount")),
            "refunded": _money(refunded.get("amount")),
        })
    has_more = bool((((body.get("data") or {}).get("orders") or {}).get("pageInfo") or {}).get("hasNextPage"))
    return {
        "resource": "orders",
        "rows": rows,
        "complete": not has_more,
        "period_days": days,
        "source": "shopify_admin_graphql",
        "classification": "OBSERVED_REVENUE",
        "note": "Shopify returns the last 60 days of orders unless the app has read_all_orders.",
    }


# --- WooCommerce -------------------------------------------------------------------

def _safe_store_base(url: str) -> str:
    from app.core.security.ssrf import is_safe_url

    raw = (url or "").strip().rstrip("/")
    if not raw.startswith("https://"):
        raise ReadError("WooCommerce store URL must use https://.", "INVALID_INPUT")
    ok, reason = is_safe_url(raw)
    if not ok:
        raise ReadError(f"This store URL is not allowed: {reason}", "INVALID_INPUT")
    return raw


async def woocommerce_orders(site_url: str, consumer_key: str, consumer_secret: str, days: int = 30, limit: int = 50) -> Dict[str, Any]:
    base = _safe_store_base(site_url)
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as client:
            res = await client.get(
                f"{base}/wp-json/wc/v3/orders",
                params={"after": _since(days), "per_page": str(max(1, min(limit, 100))), "orderby": "date", "order": "desc"},
                auth=(consumer_key, consumer_secret),
            )
    except httpx.HTTPError as exc:
        raise ReadError(f"WooCommerce could not be reached ({type(exc).__name__}).") from exc
    if res.status_code != 200:
        raise _status_error(res.status_code, "WooCommerce")
    rows = []
    for order in res.json() or []:
        refunds = order.get("refunds") or []
        refunded = sum(abs(_money(r.get("total")) or 0.0) for r in refunds) if refunds else 0.0
        rows.append({
            "order_id": order.get("id"),
            "order_number": order.get("number"),
            "created_at": order.get("date_created_gmt") or order.get("date_created"),
            "status": order.get("status"),
            "cancelled": order.get("status") in ("cancelled", "failed"),
            "currency": order.get("currency"),
            "total": _money(order.get("total")),
            "refunded": round(refunded, 2),
        })
    total_pages = res.headers.get("x-wp-totalpages")
    return {
        "resource": "orders",
        "rows": rows,
        "complete": total_pages in (None, "0", "1"),
        "period_days": days,
        "source": "woocommerce_rest_v3",
        "classification": "OBSERVED_REVENUE",
    }


# --- Webflow --------------------------------------------------------------------------

async def webflow_pages(token: str, site_id: Optional[str] = None) -> Dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}", "accept": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False) as client:
            sites_res = await client.get("https://api.webflow.com/v2/sites", headers=headers)
            if sites_res.status_code != 200:
                raise _status_error(sites_res.status_code, "Webflow")
            sites = (sites_res.json() or {}).get("sites") or []
            chosen = next((s for s in sites if s.get("id") == site_id), None) if site_id else (sites[0] if len(sites) == 1 else None)
            pages: List[Dict[str, Any]] = []
            if chosen:
                pages_res = await client.get(f"https://api.webflow.com/v2/sites/{chosen['id']}/pages", headers=headers)
                if pages_res.status_code != 200:
                    raise _status_error(pages_res.status_code, "Webflow")
                for page in (pages_res.json() or {}).get("pages") or []:
                    seo = page.get("seo") or {}
                    og = page.get("openGraph") or {}
                    pages.append({
                        "page_id": page.get("id"),
                        "title": page.get("title"),
                        "slug": page.get("slug"),
                        "seo_title": seo.get("title"),
                        "seo_description": seo.get("description"),
                        "og_title": og.get("title"),
                        "draft": page.get("draft"),
                        "last_updated": page.get("lastUpdated"),
                    })
    except httpx.HTTPError as exc:
        raise ReadError(f"Webflow could not be reached ({type(exc).__name__}).") from exc
    return {
        "resource": "pages",
        "sites": [{"site_id": s.get("id"), "name": s.get("displayName"), "short_name": s.get("shortName")} for s in sites],
        "site_id": chosen.get("id") if chosen else None,
        "rows": pages,
        "complete": True,
        "source": "webflow_data_api_v2",
        "note": None if chosen else "Choose a site: this token can access more than one Webflow site.",
    }
