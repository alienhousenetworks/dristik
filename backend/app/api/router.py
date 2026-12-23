"""HTTP mount point.

Route modules live under ``app.api.routes``, grouped by product area.
Engines that still own a small router are imported here so ``main`` stays
an application factory.
"""
from fastapi import FastAPI

from app.api.routes.audits.analyses import router as analyses_router
from app.api.routes.audits.enterprise_contract import router as enterprise_contract_router
from app.api.routes.audits.deep_crawls import router as deep_crawls_router
from app.api.routes.audits.public_grader import router as public_grader_router
from app.api.routes.audits.recurring import router as recurring_audits_router
from app.api.routes.audits.stream import router as stream_router
from app.api.routes.audits.visuals import router as visuals_router
from app.api.routes.audits.behavior import router as behavior_router
from app.api.routes.identity.auth import router as auth_router
from app.api.routes.identity.orgs import router as orgs_router
from app.identity.api_keys import router as api_keys_router
from app.api.routes.platform.commercial import router as commercial_router
from app.api.routes.platform.contact import router as contact_router
from app.api.routes.platform.meta import router as meta_router
from app.api.routes.platform.payments import router as payments_router
from app.api.routes.platform.system import router as system_router
from app.api.routes.platform.workspaces import router as workspaces_router
from app.geo.api.routes import router as geo_pipeline_router
from app.geo.api.analytics import router as geo_analytics_router
from app.api.routes.intelligence.keywords import router as keywords_router
from app.api.routes.intelligence.continuous import router as continuous_intelligence_router
from app.api.routes.intelligence.outcomes import router as outcomes_router
from app.api.routes.intelligence.radar import router as radar_router
from app.api.routes.intelligence.strategic import router as intelligence_router
from app.api.routes.integrations.connectors import router as connectors_router
from app.api.routes.integrations.universal_connect import router as universal_connect_router
from app.api.routes.integrations.ai_onboarding import router as ai_onboarding_router
from app.api.routes.integrations.connect_chat import router as connect_chat_router
from app.api.routes.integrations.provider_adapters import router as provider_adapters_router
from app.api.routes.integrations.external_authority import router as external_authority_router
from app.api.routes.integrations.google import router as integrations_router
from app.api.routes.integrations.hub import router as integration_hub_router
from app.api.routes.integrations.performance_data import router as performance_data_router
from app.api.routes.remediation.patches import router as remediation_router
from app.api.routes.content_studio import router as content_studio_router
from app.api.routes.cro_experiments import router as cro_experiments_router
from app.api.routes.authority_growth import router as authority_growth_router
from app.api.routes.agency_desk import router as agency_desk_router
from app.aeo.router import router as aeo_reports_router
from app.core.security.enterprise_audit_logger import router as audit_logs_router
from app.intelligence.citations.live import router as live_ai_citation_router
from app.remediation.sync_engine import router as developer_sync_router
from app.reports.pdf_generator import router as reports_router
from app.api.routes.audits.reports_progressive import router as reports_progressive_router
from app.tenancy.white_label import router as white_label_router
from app.api.copilot import router as copilot_router
from app.api.routes.platform.seo_tools import router as seo_tools_router
from app.routers.seo_orchestrator_router import router as seo_orchestrator_router
from app.routers.cro_router import router as cro_enterprise_router
from app.routers.geo_router import router as geo_enterprise_router
from app.routers.seo_connectors_router import router as seo_connectors_router
from app.routers.seo_unified_api_router import router as seo_unified_api_router
from app.api.routes.intelligence.enterprise_platform import router as enterprise_platform_router
from app.analytics.ingestion_router import router as analytics_ingestion_router
from app.api.routes.workspace.projects import router as projects_router
from app.api.routes.workspace.projects import search_router as workspace_search_router
from app.api.routes.workspace.ai_visibility import router as ai_visibility_router
from app.api.routes.workspace.source_intelligence import router as source_intelligence_router
from app.api.routes.workspace.geo_intelligence import router as geo_intelligence_router
from app.api.routes.workspace.perception import router as perception_router
from app.api.routes.workspace.brand_vault import router as brand_vault_router
from app.api.routes.workspace.journeys import router as journeys_router
from app.api.routes.workspace.shopping import router as shopping_router
from app.api.routes.workspace.agent_pages import edge_router as agent_pages_edge_router
from app.api.routes.workspace.agent_pages import router as agent_pages_router
from app.api.routes.workspace.ai_files import router as ai_files_router
from app.api.routes.workspace.ai_files import serve_router as ai_files_serve_router
from app.api.routes.workspace.readiness import router as readiness_router
from app.api.routes.workspace.workflows import router as workflows_router
from app.api.routes.workspace.geo_studio import router as geo_studio_router
from app.api.routes.agency_pitch import router as agency_pitch_router
from app.api.routes.bi import router as bi_router
from app.api.routes.enterprise_integrations import root_router as ig_root_router
from app.api.routes.enterprise_integrations import router as ig_router
from app.api.routes.data_platform import router as data_platform_router
from app.api.routes.platform.client_errors import router as client_errors_router
from app.api.routes.workspace.module_reports import router as module_reports_router
from app.api.routes.workspace.ask_ai import router as ask_ai_router
from app.api.routes.workspace.crawler_telemetry import ingest_router as crawler_ingest_router
from app.api.routes.workspace.crawler_telemetry import root_router as crawler_root_router
from app.api.routes.workspace.crawler_telemetry import router as crawler_telemetry_router
from app.identity.scim import admin_router as scim_admin_router, router as scim_router
from app.identity.saml import router as saml_router

# Mounted at both /api/v1 and /api.
# SCIM 2.0 (app.identity.scim) authenticates with per-org bearer tokens and provisions real members.
# SAML 2.0 sign-in (app.identity.saml) verifies XML signatures with signxml. The legacy
# app.identity.sso routes (in-memory SCIM, unverified SAML configure) stay unmounted.
_PREFIXED_ROUTERS = (
    ig_router,
    data_platform_router,
    client_errors_router,
    analyses_router,
    enterprise_contract_router,
    deep_crawls_router,
    public_grader_router,
    recurring_audits_router,
    stream_router,
    visuals_router,
    behavior_router,
    commercial_router,
    payments_router,
    auth_router,
    orgs_router,
    api_keys_router,
    contact_router,
    system_router,
    radar_router,
    connectors_router,
    universal_connect_router,
    ai_onboarding_router,
    connect_chat_router,
    provider_adapters_router,
    external_authority_router,
    remediation_router,
    content_studio_router,
    cro_experiments_router,
    authority_growth_router,
    agency_desk_router,
    intelligence_router,
    outcomes_router,
    geo_pipeline_router,
    geo_analytics_router,
    keywords_router,
    continuous_intelligence_router,
    meta_router,
    integrations_router,
    integration_hub_router,
    performance_data_router,
    workspaces_router,
    live_ai_citation_router,
    developer_sync_router,
    reports_router,
    reports_progressive_router,
    aeo_reports_router,
    audit_logs_router,
    white_label_router,
    copilot_router,
    seo_tools_router,
    seo_connectors_router,
    seo_unified_api_router,
    cro_enterprise_router,
    geo_enterprise_router,
    enterprise_platform_router,
    analytics_ingestion_router,
    projects_router,
    ai_visibility_router,
    source_intelligence_router,
    geo_intelligence_router,
    perception_router,
    brand_vault_router,
    journeys_router,
    shopping_router,
    agent_pages_router,
    agent_pages_edge_router,
    ai_files_router,
    ai_files_serve_router,
    readiness_router,
    workflows_router,
    geo_studio_router,
    agency_pitch_router,
    bi_router,
    module_reports_router,
    ask_ai_router,
    crawler_telemetry_router,
    crawler_ingest_router,
    workspace_search_router,
    scim_router,
    scim_admin_router,
    saml_router,
)


def mount_http(app: FastAPI) -> None:
    for router in _PREFIXED_ROUTERS:
        app.include_router(router, prefix="/api/v1")
    # Unversioned alias kept for existing API-key clients; hidden so the published schema,
    # generated clients and docs list each operation once, under /api/v1.
    for router in _PREFIXED_ROUTERS:
        app.include_router(router, prefix="/api", include_in_schema=False)
    # Also mount universal_connect_router at root so /mcp and /connect are directly accessible
    app.include_router(universal_connect_router)
    app.include_router(ig_root_router)  # RFC 8414 / RFC 9728 metadata must live at the origin root
    app.include_router(seo_orchestrator_router)
    app.include_router(crawler_root_router)  # Fastly endpoint-ownership challenge lives at the domain root
