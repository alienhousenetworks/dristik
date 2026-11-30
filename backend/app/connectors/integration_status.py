"""Integration lifecycle status (Integration Manual v3.0, section 1.2)."""
from __future__ import annotations

from typing import Optional

from app.connectors import catalog as cat
from app.connectors import probes
from app.domain.enums import ConnectorHealthStatus, IntegrationStatus
from app.domain.models import Integration


def mode_of(integ: Integration) -> str:
    s = integ.settings or {}
    raw = str(s.get("credential_mode") or s.get("auth_mode") or "").lower()
    if raw in ("env", "builtin"):
        return cat.BUILTIN
    if raw in ("oauth2", "oauth", "github_app"):
        return cat.OAUTH
    return cat.BYOK


def compute_status(spec: Optional[cat.ProviderSpec], integ: Optional[Integration]) -> IntegrationStatus:
    """Derive the manual's lifecycle status. Key presence alone never yields VERIFIED/OPERATIONAL."""
    if integ is None:
        if spec is None:
            return IntegrationStatus.NOT_CONFIGURED
        return IntegrationStatus.NOT_CONNECTED if spec.available_modes() else IntegrationStatus.NOT_CONFIGURED
    s = integ.settings or {}
    if s.get("disabled"):
        return IntegrationStatus.DISABLED
    if s.get("revoked"):
        return IntegrationStatus.REVOKED
    if s.get("last_error_code") == probes.RATE_LIMITED:
        return IntegrationStatus.RATE_LIMITED
    health = integ.status
    if health == ConnectorHealthStatus.CONNECTED:
        if s.get("last_sync_ok_at"):
            return IntegrationStatus.OPERATIONAL
        if s.get("last_verified_at"):
            return IntegrationStatus.VERIFIED
        return IntegrationStatus.CONNECTED
    if health == ConnectorHealthStatus.DEGRADED:
        return IntegrationStatus.DEGRADED
    if health in (ConnectorHealthStatus.UNAUTHORIZED, ConnectorHealthStatus.AUTH_REQUIRED):
        return IntegrationStatus.EXPIRED if mode_of(integ) == cat.OAUTH else IntegrationStatus.FAILED
    if health == ConnectorHealthStatus.DISCONNECTED and not s.get("last_verified_at"):
        return IntegrationStatus.NOT_CONNECTED
    return IntegrationStatus.FAILED


