"""Read-only view of an organization's provider connections, for onboarding and KPI widgets.

Status comes from the integration lifecycle (``compute_status``), so a saved key that has never
been verified is CONNECTED, not OPERATIONAL. Credentials are never read here.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_READY = {"VERIFIED", "OPERATIONAL"}
_LINKED = _READY | {"CONNECTED", "DEGRADED", "RATE_LIMITED"}


def provider_connection(org_id: str, provider_key: str) -> Dict[str, Any]:
    """``{"provider", "status", "ready", "linked", "integration_id", "property_id", ...}``."""
    from app.connectors import catalog as cat
    from app.connectors.integration_status import compute_status
    from app.connectors.store import connector_store

    spec = cat.get_spec(provider_key)
    integ = None
    try:
        matches = [
            i for i in connector_store.list_integrations(org_id)
            if spec is not None and cat.spec_for_connector_type(i.provider) is spec
        ]
        integ = sorted(matches, key=lambda i: i.created_at or "")[-1] if matches else None
    except Exception:
        logger.warning("Connection lookup failed for %s/%s", org_id, provider_key, exc_info=True)
        return {"provider": provider_key, "status": "UNAVAILABLE", "ready": False, "linked": False,
                "integration_id": None, "property_id": None, "last_sync_ok_at": None}
    status = compute_status(spec, integ).value
    settings = (integ.settings or {}) if integ else {}
    if status not in _LINKED and provider_key in _AUTHORITY_OAUTH:
        authority = _authority_connection(org_id, provider_key)
        if authority is not None:
            return {**authority, "label": spec.label if spec else provider_key}
    return {
        "provider": provider_key,
        "label": spec.label if spec else provider_key,
        "status": status,
        "ready": status in _READY,
        "linked": status in _LINKED,
        "integration_id": integ.integration_id if integ else None,
        "property_id": settings.get("property_id"),
        "target_url": integ.target_url if integ else None,
        "last_verified_at": settings.get("last_verified_at"),
        "last_sync_ok_at": settings.get("last_sync_ok_at"),
        "last_error": settings.get("last_error"),
    }


_AUTHORITY_OAUTH = {"google_search_console", "google_analytics_4", "google_business_profile", "bing_webmaster"}


def _authority_connection(org_id: str, provider_key: str) -> Optional[Dict[str, Any]]:
    """The same provider connected through the external-authority OAuth flow (SEO workspace)."""
    try:
        from app.connectors.authority.service import get_service

        row = get_service().store.get_public_connection(org_id, provider_key) or {}
    except Exception:
        return None
    if str(row.get("status") or "").upper() != "CONNECTED":
        return None
    if str(row.get("token_status") or "valid").lower() in ("revoked", "expired", "unreadable"):
        return None
    return {
        "provider": provider_key,
        "status": "CONNECTED",
        "ready": bool(row.get("last_success_at")),
        "linked": True,
        "integration_id": None,
        "property_id": row.get("property_id"),
        "target_url": row.get("domain"),
        "last_verified_at": row.get("last_success_at"),
        "last_sync_ok_at": row.get("last_success_at"),
        "last_error": row.get("last_error"),
    }


def _iso_utc(value: Any) -> Any:
    """PostgreSQL returns audit times as datetimes, SQLite as text ("2026-12-01 10:00:00" when set by the
    database). Everything downstream slices, compares and serialises them as ISO text."""
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
    if isinstance(value, str) and value[10:11] == " ":
        try:
            return _iso_utc(datetime.fromisoformat(value))
        except ValueError:
            return value
    return value


def audits_for_hosts(
    org_id: str, hostnames: List[str], limit: int = 20, *, project_id: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Light audit rows (newest first) of this organization for the given hostnames.

    With ``project_id``, audits linked to that project are returned together with unlinked
    legacy audits of the hostnames; audits linked to another project are excluded.
    """
    from app.orchestration.orchestrator import orchestrator

    if not hostnames and not project_id:
        return []
    try:
        rows = orchestrator.repository.list_run_summaries(
            org_id, domains=hostnames, limit=limit, project_id=project_id
        )
        return [{**r, **{k: _iso_utc(r.get(k)) for k in ("started_at", "completed_at", "created_at")}} for r in rows]
    except Exception:
        logger.warning("Audit lookup failed for %s", org_id, exc_info=True)
        return []


def latest_audit_for_host(org_id: str, hostname: str, *, completed_only: bool = False) -> Optional[Dict[str, Any]]:
    for row in audits_for_hosts(org_id, [hostname], limit=20):
        if not completed_only or str(row.get("status") or "").lower() == "completed":
            return row
    return None
