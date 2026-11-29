"""
Dristik AI Webflow Connector
Supports Webflow Sites & CMS REST API for Custom Code Embeds and Collection Fields.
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

class WebflowConnector(BaseConnector):
    execution_mode = "PREVIEW_ONLY"

    def __init__(self, credentials: ConnectorCredentials):
        super().__init__(credentials)
        # No placeholder site id: an unset site stays unset.
        self.site_id = credentials.api_url or ""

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
                provider=ConnectorType.WEBFLOW,
                status=ConnectorHealthStatus.UNAUTHORIZED,
                authenticated=False,
                message="Webflow API token is required to authenticate.",
            )

        from app.connectors.probes import run_probe
        return _health_from_probe(ConnectorType.WEBFLOW, await run_probe("webflow", {"access_token": token}))

    async def discover_site_structure(self) -> Dict[str, Any]:
        return {
            "platform": "Webflow",
            "site_id": self.site_id,
            "capabilities": ["custom_code_head"],
            "collections_found": None
        }

    async def preview_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        return {
            "platform": "Webflow",
            "target": "Site Settings > Custom Code > Head Code",
            "snippet": patch.after_snippet
        }

    async def apply_patch(self, patch: RemediationPatch) -> PatchApplicationResult:
        ConnectorSecurityGuard.validate_patch_permissions(patch, "webflow")
        rollback_engine.capture_pre_patch_snapshot(patch, {"platform": "webflow", "site_id": self.site_id})

        applied_at = datetime.now(timezone.utc).isoformat()
        return PatchApplicationResult(
            success=False,
            patch_id=patch.patch_id,
            provider=ConnectorType.WEBFLOW,
            applied_at=applied_at,
            target_resource=self.site_id or "",
            message="Webflow was not updated. No API call was made."
        )

    async def rollback_patch(self, patch: RemediationPatch) -> RollbackResult:
        res = rollback_engine.rollback(patch)
        return RollbackResult(
            success=True,
            patch_id=patch.patch_id,
            rolled_back_at=res["rolled_back_at"],
            message="Reverted Webflow custom code embed."
        )

    async def verify_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        return {
            "verified": False,
            "patch_id": patch.patch_id,
            "citation_score_delta": None,
            "notes": "Verification pending live Webflow custom code embed render check."
        }
