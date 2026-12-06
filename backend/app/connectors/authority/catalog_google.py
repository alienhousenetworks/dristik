"""Use the organization's own Google sign-in (Integrations page) for snapshot collection.

Search Console and GA4 can be connected in two places: the Integrations catalog
(``connector_store``) and the external-authority OAuth flow. Both hold the same customer's
own Google token. When the authority store has no token for a provider, collection reads the
catalog token of the same organization. This is not a platform fallback: a missing org, a
default org or a non-usable integration returns ``None``, and no other tenant is ever scanned.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_USABLE = {"CONNECTED", "VERIFIED", "OPERATIONAL", "DEGRADED", "HEALTHY", "ACTIVE"}
_FORBIDDEN_ORGS = {"", "org_default", "default"}


def _types_for(provider_id: str):
    from app.domain.enums import ConnectorType

    if provider_id == "google_search_console":
        return {ConnectorType.GOOGLE_SEARCH_CONSOLE}
    if provider_id == "google_analytics_4":
        return {ConnectorType.GOOGLE_ANALYTICS_4, getattr(ConnectorType, "GOOGLE_ANALYTICS", ConnectorType.GOOGLE_ANALYTICS_4)}
    return set()


def _status_text(status: Any) -> str:
    return str(getattr(status, "value", status) or "").upper()


def _parse(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def catalog_google_credentials(org_id: str, provider_id: str) -> Optional[Dict[str, Any]]:
    """``{"access_token", "refresh_token", "property_id", "integration_id"}`` or ``None``.

    The newest usable integration of the organization wins. A refresh token is exchanged for a
    fresh access token when possible; if the exchange fails the stored access token is used and
    the provider call itself reports an authorization error.
    """
    org = (org_id or "").strip()
    types = _types_for(provider_id)
    if org in _FORBIDDEN_ORGS or not types:
        return None
    try:
        from app.connectors.store import connector_store

        candidates = [
            integ for integ in connector_store.list_integrations(org)
            if getattr(integ, "provider", None) in types and _status_text(getattr(integ, "status", "")) in _USABLE
        ]
    except Exception:
        logger.warning("Catalog Google lookup failed provider=%s", provider_id, exc_info=True)
        return None
    for integ in sorted(candidates, key=lambda i: str(getattr(i, "created_at", "") or ""), reverse=True):
        try:
            connector = connector_store.get_connector(integ.integration_id)
        except Exception:
            continue
        creds = getattr(connector, "credentials", None)
        parsed = _parse(getattr(creds, "api_key", None) or getattr(creds, "app_password", None))
        access = str(parsed.get("access_token") or parsed.get("token") or "")
        refresh_token = str(parsed.get("refresh_token") or "")
        if not (access or refresh_token):
            continue  # a service-account key is read by the legacy engine, not by this collector
        if refresh_token:
            try:
                from app.connectors.google.google_api import refresh_google_access_token

                access = refresh_google_access_token(refresh_token)
            except Exception:
                logger.info("Catalog Google token refresh failed provider=%s", provider_id)
        if not access:
            continue
        settings = getattr(integ, "settings", None) or {}
        return {
            "access_token": access,
            "property_id": settings.get("property_id") or parsed.get("property_id"),
            "integration_id": integ.integration_id,
            "credential_source": "integrations_catalog",
        }
    return None
