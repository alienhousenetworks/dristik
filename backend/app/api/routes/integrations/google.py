"""
Integrations API Routes
Manages first-party Google Search Console, Google Analytics 4, and external keyword index providers.
Fail-closed authentication and zero synthetic fallbacks.
"""
import os
from fastapi import APIRouter, Depends, Query, Body, HTTPException
from typing import Dict, Any, Optional
from pydantic import BaseModel
from app.core.config import settings
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user, require_org_context, require_permission
from app.integrations.google_connectors import (
    ga4_connector,
    Ga4PerformanceSummary,
)
from app.domain.enums import MetricProvenanceState
import json

from app.api.deprecation import retired

# Retired 2026-12-21: the Integrations Center (/integrations-center), Real Performance Data
# (/integrations/performance/*) and Position Tracking (/projects/{id}/rankings) replace every route here.
# They keep answering until the sunset date in app.api.deprecation, with Deprecation/Sunset headers.
router = APIRouter(
    prefix="/integrations",
    tags=["First-Party Analytics & External Connectors"],
    deprecated=True,
    # Every route here reads tenant data, so a signed-in user is mandatory.
    dependencies=[Depends(get_current_user), Depends(retired("/api/v1/integrations/performance/status"))],
)


class Ga4ConnectRequest(BaseModel):
    property_id: str


class GscConnectRequest(BaseModel):
    credentials_json_path: Optional[str] = None
    service_account_email: Optional[str] = None


@router.get("/status")
def get_integrations_status(user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    """Returns provider status for the signed-in organization."""
    from app.connectors.store import connector_store
    from app.domain.enums import ConnectorType, ConnectorHealthStatus

    org_id = require_org_context(user)
    integrations = connector_store.list_integrations(org_id)
    ga4_integ = [i for i in integrations if i.provider == ConnectorType.GOOGLE_ANALYTICS_4]
    ga4_connected = any(i.status == ConnectorHealthStatus.CONNECTED for i in ga4_integ)
    ga4_prop = None
    for integration in ga4_integ:
        property_id = (integration.settings or {}).get("property_id")
        if property_id:
            ga4_prop = property_id
            break

    gsc_integ = [i for i in integrations if i.provider == ConnectorType.GOOGLE_SEARCH_CONSOLE]
    gsc_connected = any(i.status == ConnectorHealthStatus.CONNECTED for i in gsc_integ)

    return {
        "google_search_console": {
            "connected": gsc_connected,
            "provider": "Google Search Console API v1",
            "capabilities": ["real_search_queries", "impressions", "clicks", "average_position", "crawl_coverage"],
        },
        "google_analytics_4": {
            "connected": ga4_connected,
            "property_id": ga4_prop,
            "provider": "Google Analytics 4 Data API",
            "capabilities": ["real_sessions", "bounce_rate", "dwell_time", "conversion_rate", "landing_pages"],
        },
        "dataforseo_keyword_index": {
            "connected": any(
                i.provider == ConnectorType.DATAFORSEO and i.status == ConnectorHealthStatus.CONNECTED
                for i in integrations
            ),
            "builtin_key_configured": bool(
                (settings.DATAFORSEO_LOGIN or os.getenv("DATAFORSEO_LOGIN"))
                and (settings.DATAFORSEO_PASSWORD or os.getenv("DATAFORSEO_PASSWORD"))
            ),
            "provider": "DataForSEO Live SERP & Backlink API",
            "capabilities": ["search_volume", "keyword_difficulty", "cpc", "referring_domains", "backlink_count"],
        },
        "ahrefs": {
            "connected": bool(settings.AHREFS_API_KEY or (settings.AHREFS_CLIENT_ID and settings.AHREFS_CLIENT_SECRET)),
            "builtin_key_configured": bool(settings.AHREFS_API_KEY or (settings.AHREFS_CLIENT_ID and settings.AHREFS_CLIENT_SECRET)),
            "reason": None if (settings.AHREFS_API_KEY or (settings.AHREFS_CLIENT_ID and settings.AHREFS_CLIENT_SECRET)) else "AHREFS_API_KEY (or client credentials) not configured.",
            "provider": "Ahrefs API v3",
            "capabilities": ["referring_domains", "domain_rating", "backlink_growth", "anchor_distribution"],
        },
        "semrush": {
            "connected": bool(settings.SEMRUSH_API_KEY or (settings.SEMRUSH_CLIENT_ID and settings.SEMRUSH_CLIENT_SECRET)),
            "builtin_key_configured": bool(settings.SEMRUSH_API_KEY or (settings.SEMRUSH_CLIENT_ID and settings.SEMRUSH_CLIENT_SECRET)),
            "reason": None if (settings.SEMRUSH_API_KEY or (settings.SEMRUSH_CLIENT_ID and settings.SEMRUSH_CLIENT_SECRET)) else "SEMRUSH_API_KEY (or client credentials) not configured.",
            "provider": "Semrush Authority & Backlinks API",
            "capabilities": ["authority_score", "referring_domains", "toxic_backlinks", "keyword_trends"],
        },
        "majestic": {
            "connected": bool(settings.MAJESTIC_API_KEY),
            "builtin_key_configured": bool(settings.MAJESTIC_API_KEY),
            "reason": None if settings.MAJESTIC_API_KEY else "MAJESTIC_API_KEY not configured.",
            "provider": "Majestic SEO Flow Metrics",
            "capabilities": ["trust_flow", "citation_flow", "topical_trust", "referring_subnets"],
        },
        "google_business_profile": {
            "connected": False,
            "reason": "Google Business Profile OAuth connector not configured for this workspace.",
            "provider": "Google Business Profile API",
            "capabilities": ["local_reviews", "rating_aggregation", "business_attributes", "local_search_impressions"],
        },
        "brand_mentions": {
            "connected": bool(settings.BRAND_MENTIONS_ENABLED and (settings.BRAND_MENTIONS_API_KEY or settings.BRAND_MENTIONS_PROVIDER)),
            "builtin_key_configured": bool(settings.BRAND_MENTIONS_ENABLED and (settings.BRAND_MENTIONS_API_KEY or settings.BRAND_MENTIONS_PROVIDER)),
            "reason": None if (settings.BRAND_MENTIONS_ENABLED and (settings.BRAND_MENTIONS_API_KEY or settings.BRAND_MENTIONS_PROVIDER)) else "BRAND_MENTIONS_ENABLED / API key not configured.",
            "provider": settings.BRAND_MENTIONS_PROVIDER or "Brand Entity Tracker",
            "capabilities": ["unlinked_mentions", "sentiment_analysis", "co_citation_volume"],
        },
        "citations_directories": {
            "connected": bool(settings.CITATIONS_ENABLED and (settings.CITATIONS_API_KEY or settings.CITATIONS_PROVIDER)),
            "builtin_key_configured": bool(settings.CITATIONS_ENABLED and (settings.CITATIONS_API_KEY or settings.CITATIONS_PROVIDER)),
            "reason": None if (settings.CITATIONS_ENABLED and (settings.CITATIONS_API_KEY or settings.CITATIONS_PROVIDER)) else "CITATIONS_ENABLED / API key not configured.",
            "provider": settings.CITATIONS_PROVIDER or "Directory & Citation Aggregator",
            "capabilities": ["nap_consistency", "business_directory_citations", "local_directory_listing"],
        },
    }


@router.get("/gsc/performance")
def get_gsc_performance(
    domain: str = Query(..., description="Target domain to inspect GSC search performance for"),
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    """Search Console performance from the signed-in organization's own GSC connection."""
    from app.connectors.google.google_report import load_search_console, map_search_console

    org_id = require_org_context(user)
    clean = domain.replace("https://", "").replace("http://", "").split("/")[0]
    channel = map_search_console(load_search_console(clean, org_id=org_id))
    return {"domain": clean, **channel}


@router.get("/ga4/performance", response_model=Ga4PerformanceSummary)
def get_ga4_performance(
    domain: str = Query(..., description="Target domain to inspect GA4 conversion metrics for"),
    user: UserIdentity = Depends(get_current_user),
):
    """GA4 engagement and conversions from the signed-in organization's own GA4 connection."""
    org_id = require_org_context(user)
    return ga4_connector.fetch_performance(domain, org_id=org_id)


@router.post("/gsc/connect")
def connect_gsc(payload: GscConnectRequest, user: UserIdentity = Depends(require_permission("org:manage"))):
    """Server file-path credentials are not accepted. Customers authorize with Google OAuth."""
    require_org_context(user)
    raise HTTPException(
        status_code=410,
        detail="Connect Google Search Console with Google sign-in from the Integrations page.",
    )


@router.post("/ga4/connect")
def connect_ga4(payload: Ga4ConnectRequest, user: UserIdentity = Depends(require_permission("org:manage"))):
    """Configures GA4 property ID with format verification across OAuth, service account, and environment credentials."""
    if not payload.property_id or not payload.property_id.strip():
        raise HTTPException(status_code=400, detail="property_id is required")
    clean_prop = payload.property_id.strip()
    if not ga4_connector.verify_property_id(clean_prop):
        raise HTTPException(
            status_code=400,
            detail="Invalid GA4 property ID format. Must be numeric ID (e.g. 123456789) or properties/123456789"
        )

    from app.connectors.store import connector_store
    from app.domain.enums import ConnectorType, ConnectorHealthStatus
    from app.integrations.google_api import query_ga4_with_token, query_ga4, refresh_google_access_token

    org_id = require_org_context(user)
    integrations = connector_store.list_integrations(org_id)
    ga4_integs = [i for i in integrations if i.provider in (ConnectorType.GOOGLE_ANALYTICS_4, ConnectorType.GOOGLE_ANALYTICS)]

    probe_success = False
    error_msg = None

    if ga4_integs:
        for integ in ga4_integs:
            connector = connector_store.get_connector(integ.integration_id)
            creds = getattr(connector, "credentials", None)
            raw = getattr(creds, "api_key", None) or getattr(creds, "app_password", None) or ""
            parsed = {}
            if raw:
                try:
                    parsed = json.loads(raw) if isinstance(raw, str) else raw
                except Exception:
                    parsed = {}
            if isinstance(parsed, dict) and (parsed.get("access_token") or parsed.get("refresh_token")):
                token = parsed.get("access_token")
                refresh = parsed.get("refresh_token")
                try:
                    query_ga4_with_token(token, clean_prop)
                    probe_success = True
                except Exception as exc:
                    if refresh and ("401" in str(exc) or "expired" in str(exc).lower()):
                        try:
                            token = refresh_google_access_token(refresh)
                            query_ga4_with_token(token, clean_prop)
                            probe_success = True
                            parsed["access_token"] = token
                        except Exception as ref_exc:
                            error_msg = str(ref_exc)
                    else:
                        error_msg = str(exc)
                if probe_success:
                    parsed["property_id"] = clean_prop
                    if creds:
                        creds.api_key = json.dumps(parsed)
                    integ.settings = integ.settings or {}
                    integ.settings["property_id"] = clean_prop
                    integ.status = ConnectorHealthStatus.CONNECTED
                    connector_store.persist(integ)
                    break
            elif isinstance(parsed, dict) and parsed.get("type") == "service_account":
                try:
                    query_ga4(parsed, clean_prop)
                    probe_success = True
                    parsed["property_id"] = clean_prop
                    if creds:
                        creds.api_key = json.dumps(parsed)
                    integ.settings = integ.settings or {}
                    integ.settings["property_id"] = clean_prop
                    integ.status = ConnectorHealthStatus.CONNECTED
                    connector_store.persist(integ)
                    break
                except Exception as exc:
                    error_msg = str(exc)

    if not probe_success:
        if error_msg:
            raise HTTPException(status_code=400, detail="GA4 Data API probe failed for this property.")
        else:
            raise HTTPException(
                status_code=400,
                detail="GA4 requires Google OAuth authorization or a Google Service Account key. Please click 'Sign in with Google' or upload your service account credentials.",
            )

    return {
        "status": "authenticated",
        "property_id": clean_prop,
        "provenance": MetricProvenanceState.MEASURED,
        "detail": "GA4 Data API probe succeeded and property connected.",
    }


@router.get("/keywords")
def get_keywords(
    domain: str = Query(..., description="Target domain to inspect keyword metrics for"),
    user: UserIdentity = Depends(get_current_user),
):
    """Search volume, CPC and difficulty using this organization's DataForSEO connection."""
    from app.connectors.dataforseo.dataforseo_provider import KeywordAndBacklinkProvider
    org_id = require_org_context(user)
    return KeywordAndBacklinkProvider(org_id=org_id).fetch_keywords(domain).model_dump()


@router.get("/backlinks")
def get_backlinks(
    domain: str = Query(..., description="Target domain to inspect backlink profile for"),
    user: UserIdentity = Depends(get_current_user),
):
    """Referring domains and backlinks using this organization's DataForSEO connection."""
    from app.connectors.dataforseo.dataforseo_provider import KeywordAndBacklinkProvider
    org_id = require_org_context(user)
    return KeywordAndBacklinkProvider(org_id=org_id).fetch_backlink_profile(domain).model_dump()


@router.get("/telemetry/{domain}")
async def get_domain_telemetry(domain: str, user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    """GSC, GA4, CrUX and DataForSEO telemetry built only from this organization's integrations."""
    from app.connectors.store import connector_store
    org_id = require_org_context(user)
    telemetry_svc = connector_store.get_telemetry_service(org_id=org_id)
    package = await telemetry_svc.fetch_all_telemetry(domain)
    return package.model_dump()


@router.get("/crux/{domain}")
async def get_crux_telemetry(domain: str, user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    """CrUX origin Core Web Vitals using this organization's CrUX key, when it has one."""
    from app.connectors.crux.connector import CruxConnector
    from app.connectors.base.models import ConnectorCredentials
    from app.domain.enums import ConnectorType
    from app.connectors.store import connector_store

    org_id = require_org_context(user)
    stored_key = None
    for integration in connector_store.list_integrations(org_id=org_id):
        status = getattr(integration.status, "value", integration.status)
        if integration.provider == ConnectorType.CRUX and str(status).lower() == "connected":
            live = connector_store.get_connector(integration.integration_id)
            candidate = live.credentials.api_key if live and live.credentials else None
            if candidate and str(candidate).strip():
                stored_key = str(candidate).strip()
                break
    connector = CruxConnector(ConnectorCredentials(provider=ConnectorType.CRUX, api_key=stored_key))
    res = await connector.fetch_telemetry(domain)
    return res.model_dump()
