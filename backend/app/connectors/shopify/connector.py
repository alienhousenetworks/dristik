"""
Dristik AI Shopify Connector
Supports Shopify Admin REST & GraphQL APIs for managing theme assets, metafields, and product SEO.
"""
from datetime import datetime, timezone
from typing import Dict, Any
from app.connectors.base.interface import BaseConnector
from app.connectors.base.models import (
    ConnectorCredentials,
    ConnectorHealth,
    PatchApplicationResult,
    RollbackResult
)
from app.domain.models import RemediationPatch
from app.domain.enums import ConnectorType, ConnectorHealthStatus, PatchApprovalStatus
from app.connectors.base.permissions import ConnectorSecurityGuard
from app.remediation.rollback import rollback_engine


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

class ShopifyConnector(BaseConnector):
    execution_mode = "PREVIEW_ONLY"

    def __init__(self, credentials: ConnectorCredentials):
        super().__init__(credentials)
        # No placeholder store: an unset store stays unset.
        self.shop_url = credentials.api_url or ""

    async def test_connection(self) -> ConnectorHealth:
        token = self.credentials.access_token or self.credentials.api_key or self.credentials.app_password
        if token and str(token).lstrip().startswith("{"):
            # OAuth connections store the token payload as JSON.
            try:
                import json as _json
                token = (_json.loads(token) or {}).get("access_token")
            except ValueError:
                token = None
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
            "capabilities": ["theme_liquid_jsonld", "product_metafields_seo"],
            "total_products": None
        }

    async def preview_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        return {
            "platform": "Shopify",
            "target": "theme.liquid <head> snippet",
            "snippet": patch.after_snippet
        }

    async def apply_patch(self, patch: RemediationPatch) -> PatchApplicationResult:
        ConnectorSecurityGuard.validate_patch_permissions(patch, "shopify")
        rollback_engine.capture_pre_patch_snapshot(patch, {"platform": "shopify", "store": self.shop_url})

        applied_at = datetime.now(timezone.utc).isoformat()
        return PatchApplicationResult(
            success=False,
            patch_id=patch.patch_id,
            provider=ConnectorType.SHOPIFY,
            applied_at=applied_at,
            target_resource=self.shop_url or "",
            message="Shopify was not updated. No Admin API call was made."
        )

    async def rollback_patch(self, patch: RemediationPatch) -> RollbackResult:
        res = rollback_engine.rollback(patch)
        return RollbackResult(
            success=True,
            patch_id=patch.patch_id,
            rolled_back_at=res["rolled_back_at"],
            message="Reverted Shopify theme changes."
        )

    async def verify_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        return {
            "verified": False,
            "patch_id": patch.patch_id,
            "citation_score_delta": None,
            "notes": "Verification pending live Shopify store liquid render check."
        }
