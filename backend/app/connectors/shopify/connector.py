"""
Dristik AI Shopify Connector
Supports live Shopify Admin REST & GraphQL APIs for SEO metadata, URL redirects,
and theme Liquid JSON-LD snippets with durable pre-patch snapshots and remote rollback.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

import httpx

from app.connectors.base.interface import BaseConnector
from app.connectors.base.models import (
    ConnectorCredentials,
    ConnectorHealth,
    PatchApplicationResult,
    RollbackResult,
)
from app.connectors.base.permissions import ConnectorSecurityGuard
from app.core.security.ssrf import is_safe_url
from app.domain.enums import ConnectorHealthStatus, ConnectorType, PatchApprovalStatus, PatchOperation
from app.domain.models import RemediationPatch
from app.remediation.rollback import rollback_engine

SHOPIFY_API_VERSION = "2025-01"


def _health_from_probe(provider, result, source=None):
    """Map a live probe result to ConnectorHealth. Only a passing probe is CONNECTED."""
    from app.connectors import probes as _p

    status = {
        _p.OK: ConnectorHealthStatus.CONNECTED,
        _p.AUTH_FAILED: ConnectorHealthStatus.UNAUTHORIZED,
        _p.RATE_LIMITED: ConnectorHealthStatus.DEGRADED,
        _p.UNAVAILABLE: ConnectorHealthStatus.UNAVAILABLE,
    }.get(result.code, ConnectorHealthStatus.ERROR)
    kwargs = dict(
        provider=provider,
        status=status,
        authenticated=bool(result.ok),
        message=result.message,
        last_checked_at=datetime.now(timezone.utc).isoformat(),
    )
    if source is not None:
        kwargs["credential_source"] = source
    return ConnectorHealth(**kwargs)


def _normalize_shop_base(shop_url: str) -> str:
    raw = (shop_url or "").strip().rstrip("/")
    if not raw:
        return ""
    if not raw.startswith("http://") and not raw.startswith("https://"):
        raw = f"https://{raw}"
    return raw


def _handle_from_url(target_url: Optional[str]) -> Tuple[str, str]:
    """Infer ('products'|'pages'|'collections', handle) from a Shopify storefront URL."""
    if not target_url:
        return "pages", ""
    parts = [p for p in urlparse(target_url).path.strip("/").split("/") if p]
    if len(parts) >= 2 and parts[0] in ("products", "pages", "collections"):
        return parts[0], parts[1]
    return "pages", (parts[-1] if parts else "")


class ShopifyConnector(BaseConnector):
    execution_mode = "LIVE"

    def __init__(self, credentials: ConnectorCredentials):
        super().__init__(credentials)
        self.shop_url = (credentials.api_url or "").strip()

    def _extract_token(self) -> str:
        token = self.credentials.access_token or self.credentials.api_key or self.credentials.app_password or ""
        if token and str(token).lstrip().startswith("{"):
            try:
                token = (json.loads(token) or {}).get("access_token") or ""
            except ValueError:
                token = ""
        return str(token).strip()

    def _headers(self, token: str) -> Dict[str, str]:
        return {
            "X-Shopify-Access-Token": token,
            "Content-Type": "application/json",
            "User-Agent": "Dristik-AI-Connector/3.0",
        }

    async def test_connection(self) -> ConnectorHealth:
        token = self._extract_token()
        if not token:
            return ConnectorHealth(
                provider=ConnectorType.SHOPIFY,
                status=ConnectorHealthStatus.UNAUTHORIZED,
                authenticated=False,
                message="Shopify Admin Access Token is required to authenticate.",
            )
        if not self.shop_url:
            return ConnectorHealth(
                provider=ConnectorType.SHOPIFY,
                status=ConnectorHealthStatus.AUTH_REQUIRED,
                authenticated=False,
                message="Shopify store address is not set for this connection.",
            )
        from app.connectors.probes import run_probe

        result = await run_probe("shopify", {"shop": self.shop_url, "access_token": token})
        health = _health_from_probe(ConnectorType.SHOPIFY, result)
        granted = str(result.details.get("granted_scopes") or "")
        health.permissions_granted = [s.strip() for s in granted.split(",") if s.strip()]
        return health

    async def discover_site_structure(self) -> Dict[str, Any]:
        return {
            "platform": "Shopify",
            "store": self.shop_url,
            "theme": None,
            "capabilities": ["theme_liquid_jsonld", "product_page_seo_meta", "url_redirects"],
            "total_products": None,
        }

    async def preview_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        resource_type, handle = _handle_from_url(patch.target_url)
        target = (
            "snippets/dristik-schema.liquid (main theme)"
            if patch.operation == PatchOperation.UPDATE_JSONLD
            else f"{resource_type}/{handle or 'store'} SEO metadata"
        )
        return {
            "platform": "Shopify",
            "store": self.shop_url,
            "target": target,
            "operation": patch.operation.value,
            "snippet": patch.after_snippet,
            "reversible": True,
        }

    async def apply_patch(
        self,
        patch: RemediationPatch,
        *,
        dry_run: bool = False,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> PatchApplicationResult:
        ConnectorSecurityGuard.validate_patch_permissions(patch, "shopify")

        applied_at = datetime.now(timezone.utc).isoformat()
        token = self._extract_token()
        shop_base = _normalize_shop_base(self.shop_url)

        if dry_run or not token or not shop_base:
            return PatchApplicationResult(
                success=False,
                patch_id=patch.patch_id,
                provider=ConnectorType.SHOPIFY,
                applied_at=applied_at,
                target_resource=self.shop_url or "",
                execution_mode="PREVIEW_ONLY",
                message="Shopify was not updated (dry_run enabled or missing store URL/Admin token).",
            )

        api_base = f"{shop_base}/admin/api/{SHOPIFY_API_VERSION}"
        safe, reason = is_safe_url(f"{api_base}/themes.json")
        if not safe:
            return PatchApplicationResult(
                success=False,
                patch_id=patch.patch_id,
                provider=ConnectorType.SHOPIFY,
                applied_at=applied_at,
                target_resource=shop_base,
                execution_mode="LIVE",
                message=f"Shopify update blocked by SSRF guard: {reason}",
            )

        headers = self._headers(token)

        async def _execute(client: httpx.AsyncClient) -> PatchApplicationResult:
            # 1. Theme Liquid JSON-LD snippet injection
            if patch.operation == PatchOperation.UPDATE_JSONLD:
                themes_r = await client.get(f"{api_base}/themes.json", headers=headers, timeout=20.0)
                if themes_r.status_code != 200:
                    return PatchApplicationResult(
                        success=False, patch_id=patch.patch_id, provider=ConnectorType.SHOPIFY,
                        applied_at=applied_at, target_resource=shop_base, execution_mode="LIVE",
                        message=f"Shopify themes lookup failed: HTTP {themes_r.status_code}",
                    )
                themes = themes_r.json().get("themes") or []
                main_theme = next((t for t in themes if t.get("role") == "main"), themes[0] if themes else None)
                if not main_theme:
                    return PatchApplicationResult(
                        success=False, patch_id=patch.patch_id, provider=ConnectorType.SHOPIFY,
                        applied_at=applied_at, target_resource=shop_base, execution_mode="LIVE",
                        message="No active Shopify theme found.",
                    )
                theme_id = main_theme["id"]
                asset_key = f"snippets/dristik-schema-{patch.patch_id.lower()[:12]}.liquid"
                asset_url = f"{api_base}/themes/{theme_id}/assets.json"

                prev_r = await client.get(asset_url, headers=headers, params={"asset[key]": asset_key}, timeout=20.0)
                prev_value = prev_r.json().get("asset", {}).get("value") if prev_r.status_code == 200 else None

                snippet_val = patch.after_snippet or ""
                if "<script" not in snippet_val.lower():
                    snippet_val = f'<script type="application/ld+json">{snippet_val}</script>'
                put_r = await client.put(
                    asset_url,
                    headers=headers,
                    json={"asset": {"key": asset_key, "value": snippet_val}},
                    timeout=20.0,
                )
                if put_r.status_code in (200, 201):
                    rollback_engine.capture_pre_patch_snapshot(
                        patch,
                        {
                            "platform": "shopify",
                            "shop_base": shop_base,
                            "mode": "theme_asset",
                            "theme_id": theme_id,
                            "asset_key": asset_key,
                            "had_previous": prev_value is not None,
                            "previous_value": prev_value,
                        },
                    )
                    patch.approval_status = PatchApprovalStatus.APPLIED
                    patch.applied_via = "shopify"
                    return PatchApplicationResult(
                        success=True,
                        patch_id=patch.patch_id,
                        provider=ConnectorType.SHOPIFY,
                        applied_at=applied_at,
                        target_resource=f"{shop_base} ({asset_key})",
                        execution_mode="LIVE",
                        diff_summary={"mode": "theme_asset", "theme_id": theme_id, "asset_key": asset_key},
                        message=f"Published Shopify Liquid schema snippet '{asset_key}' on theme {theme_id}.",
                    )
                return PatchApplicationResult(
                    success=False, patch_id=patch.patch_id, provider=ConnectorType.SHOPIFY,
                    applied_at=applied_at, target_resource=asset_url, execution_mode="LIVE",
                    message=f"Shopify theme asset write returned HTTP {put_r.status_code}: {put_r.text[:200]}",
                )

            # 2. URL Redirect creation when redirect metadata is provided
            redirect_to = (patch.metadata_payload or {}).get("redirect_to")
            if redirect_to and patch.target_url:
                path = urlparse(patch.target_url).path or "/"
                red_r = await client.post(
                    f"{api_base}/redirects.json",
                    headers=headers,
                    json={"redirect": {"path": path, "target": str(redirect_to)}},
                    timeout=20.0,
                )
                if red_r.status_code in (200, 201):
                    rid = red_r.json().get("redirect", {}).get("id")
                    rollback_engine.capture_pre_patch_snapshot(
                        patch,
                        {"platform": "shopify", "shop_base": shop_base, "mode": "redirect", "redirect_id": rid},
                    )
                    patch.approval_status = PatchApprovalStatus.APPLIED
                    patch.applied_via = "shopify"
                    return PatchApplicationResult(
                        success=True,
                        patch_id=patch.patch_id,
                        provider=ConnectorType.SHOPIFY,
                        applied_at=applied_at,
                        target_resource=f"{shop_base}{path}",
                        execution_mode="LIVE",
                        diff_summary={"mode": "redirect", "redirect_id": rid, "path": path, "target": str(redirect_to)},
                        message=f"Created Shopify 301 redirect (id={rid}) from {path} to {redirect_to}.",
                    )
                return PatchApplicationResult(
                    success=False, patch_id=patch.patch_id, provider=ConnectorType.SHOPIFY,
                    applied_at=applied_at, target_resource=shop_base, execution_mode="LIVE",
                    message=f"Shopify redirect creation failed: HTTP {red_r.status_code}",
                )

            # 3. Product / Page SEO metadata or body_html update
            resource_type, handle = _handle_from_url(patch.target_url)
            singular = "product" if resource_type == "products" else "page"
            rest_resource = "products" if singular == "product" else "pages"
            list_r = await client.get(
                f"{api_base}/{rest_resource}.json",
                headers=headers,
                params={"handle": handle} if handle else {"limit": 1},
                timeout=20.0,
            )
            if list_r.status_code != 200:
                return PatchApplicationResult(
                    success=False, patch_id=patch.patch_id, provider=ConnectorType.SHOPIFY,
                    applied_at=applied_at, target_resource=shop_base, execution_mode="LIVE",
                    message=f"Shopify {rest_resource} lookup failed: HTTP {list_r.status_code}",
                )
            items = list_r.json().get(rest_resource) or []
            if not items:
                return PatchApplicationResult(
                    success=False, patch_id=patch.patch_id, provider=ConnectorType.SHOPIFY,
                    applied_at=applied_at, target_resource=shop_base, execution_mode="LIVE",
                    message=f"No Shopify {singular} found for handle '{handle}'.",
                )
            existing = items[0]
            item_id = existing["id"]
            update_fields: Dict[str, Any] = {"id": item_id}
            prev_fields: Dict[str, Any] = {"id": item_id}

            if patch.operation == PatchOperation.INSERT_HEAD or any(
                k in (patch.title or "").lower() for k in ("title", "meta", "description")
            ):
                field_key = (
                    "metafields_global_title_tag"
                    if "title" in (patch.title or "").lower()
                    else "metafields_global_description_tag"
                )
                prev_fields[field_key] = existing.get(field_key, "")
                update_fields[field_key] = (patch.after_snippet or "").strip()
            else:
                prev_body = existing.get("body_html") or ""
                prev_fields["body_html"] = prev_body
                before = (patch.before_snippet or "").strip()
                after = patch.after_snippet or ""
                update_fields["body_html"] = (
                    prev_body.replace(before, after, 1) if before and before in prev_body else f"{prev_body}\n{after}".strip()
                )

            put_r = await client.put(
                f"{api_base}/{rest_resource}/{item_id}.json",
                headers=headers,
                json={singular: update_fields},
                timeout=20.0,
            )
            if put_r.status_code in (200, 201):
                rollback_engine.capture_pre_patch_snapshot(
                    patch,
                    {
                        "platform": "shopify",
                        "shop_base": shop_base,
                        "mode": "resource_update",
                        "rest_resource": rest_resource,
                        "singular": singular,
                        "item_id": item_id,
                        "previous_fields": prev_fields,
                    },
                )
                patch.approval_status = PatchApprovalStatus.APPLIED
                patch.applied_via = "shopify"
                return PatchApplicationResult(
                    success=True,
                    patch_id=patch.patch_id,
                    provider=ConnectorType.SHOPIFY,
                    applied_at=applied_at,
                    target_resource=f"{shop_base}/{rest_resource}/{item_id}",
                    execution_mode="LIVE",
                    diff_summary={"mode": "resource_update", "resource": rest_resource, "item_id": item_id},
                    message=f"Updated Shopify {singular} (id={item_id}).",
                )
            return PatchApplicationResult(
                success=False, patch_id=patch.patch_id, provider=ConnectorType.SHOPIFY,
                applied_at=applied_at, target_resource=shop_base, execution_mode="LIVE",
                message=f"Shopify {singular} update returned HTTP {put_r.status_code}: {put_r.text[:200]}",
            )

        try:
            if http_client is not None:
                return await _execute(http_client)
            async with httpx.AsyncClient(timeout=20.0) as client:
                return await _execute(client)
        except Exception as exc:
            return PatchApplicationResult(
                success=False, patch_id=patch.patch_id, provider=ConnectorType.SHOPIFY,
                applied_at=applied_at, target_resource=shop_base, execution_mode="LIVE",
                message=f"Shopify API update failed: {exc}",
            )

    async def rollback_patch(
        self,
        patch: RemediationPatch,
        *,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> RollbackResult:
        snapshot = rollback_engine.get_latest_snapshot(patch.patch_id)
        state = (snapshot or {}).get("original_state") or {}
        token = self._extract_token()
        shop_base = _normalize_shop_base(state.get("shop_base") or self.shop_url)
        mode = state.get("mode")

        if not token or not shop_base or not mode:
            res = rollback_engine.rollback(
                patch,
                remote_confirmed=False,
                message="Cannot rollback Shopify patch: missing Admin token or durable snapshot.",
            )
            return RollbackResult(
                success=False,
                patch_id=patch.patch_id,
                rolled_back_at=res["rolled_back_at"],
                message=res["message"],
            )

        api_base = f"{shop_base}/admin/api/{SHOPIFY_API_VERSION}"
        headers = self._headers(token)

        async def _execute(client: httpx.AsyncClient) -> RollbackResult:
            if mode == "theme_asset":
                asset_url = f"{api_base}/themes/{state['theme_id']}/assets.json"
                if state.get("had_previous"):
                    resp = await client.put(
                        asset_url,
                        headers=headers,
                        json={"asset": {"key": state["asset_key"], "value": state.get("previous_value") or ""}},
                        timeout=20.0,
                    )
                else:
                    resp = await client.delete(
                        asset_url,
                        headers=headers,
                        params={"asset[key]": state["asset_key"]},
                        timeout=20.0,
                    )
            elif mode == "redirect":
                resp = await client.delete(f"{api_base}/redirects/{state['redirect_id']}.json", headers=headers, timeout=20.0)
            else:
                rest_resource = state["rest_resource"]
                singular = state["singular"]
                item_id = state["item_id"]
                resp = await client.put(
                    f"{api_base}/{rest_resource}/{item_id}.json",
                    headers=headers,
                    json={singular: state.get("previous_fields") or {"id": item_id}},
                    timeout=20.0,
                )

            if resp.status_code in (200, 201, 204):
                res = rollback_engine.rollback(
                    patch,
                    remote_confirmed=True,
                    message=f"Reverted Shopify {mode} change from durable snapshot.",
                )
                return RollbackResult(
                    success=True, patch_id=patch.patch_id, rolled_back_at=res["rolled_back_at"], message=res["message"]
                )
            res = rollback_engine.rollback(
                patch,
                remote_confirmed=False,
                message=f"Shopify rollback failed: HTTP {resp.status_code}",
            )
            return RollbackResult(
                success=False, patch_id=patch.patch_id, rolled_back_at=res["rolled_back_at"], message=res["message"]
            )

        try:
            if http_client is not None:
                return await _execute(http_client)
            async with httpx.AsyncClient(timeout=20.0) as client:
                return await _execute(client)
        except Exception as exc:
            res = rollback_engine.rollback(patch, remote_confirmed=False, message=f"Shopify rollback failed: {exc}")
            return RollbackResult(
                success=False, patch_id=patch.patch_id, rolled_back_at=res["rolled_back_at"], message=res["message"]
            )

    async def verify_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        return {
            "verified": patch.approval_status == PatchApprovalStatus.APPLIED,
            "patch_id": patch.patch_id,
            "citation_score_delta": None,
            "notes": "Run T+1d live recrawl verification to certify rendered storefront HTML.",
        }
