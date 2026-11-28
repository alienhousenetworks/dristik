"""Single source of truth for Dristik's third-party integration directory.

A registry entry describes intended operations; it does not imply that an API is
configured, authorized, or live. Runtime state is supplied separately by connector
health checks. Capabilities marked unavailable must never be presented as working.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    category: str
    auth_methods: tuple[str, ...]
    operations: tuple[str, ...]
    adapter_key: str | None
    docs_url: str
    notes: str = ""


# Operation names are deliberately granular. An adapter can support read but not write.
PROVIDERS: tuple[ProviderSpec, ...] = (
    ProviderSpec("wordpress", "WordPress", "cms", ("application_password", "bridge_token", "oauth"), ("health", "discover_pages", "read_seo_metadata", "update_seo_metadata", "publish_draft", "verify_deployment", "rollback"), "wordpress", "https://developer.wordpress.org/rest-api/"),
    ProviderSpec("webflow", "Webflow", "cms", ("oauth", "api_token"), ("health", "discover_sites", "discover_collections", "read_seo_metadata", "update_seo_metadata", "publish", "verify_deployment"), "webflow", "https://developers.webflow.com/"),
    ProviderSpec("framer", "Framer", "cms", ("api_token", "oauth"), ("health", "discover_sites", "sync_content", "verify_deployment"), None, "https://www.framer.com/developers/"),
    ProviderSpec("wix", "Wix", "cms", ("oauth", "api_token"), ("health", "discover_site", "read_content", "update_seo_metadata", "publish", "verify_deployment"), None, "https://dev.wix.com/"),
    ProviderSpec("sanity", "Sanity", "cms", ("api_token",), ("health", "discover_datasets", "discover_schema", "read_documents", "mutate_documents", "verify_publish_state", "rollback"), "provider_api", "https://www.sanity.io/docs/http-api"),
    ProviderSpec("shopify", "Shopify", "cms", ("oauth", "admin_api_token", "env"), ("health", "read_products", "read_collections", "read_themes", "read_seo_metadata", "update_seo_metadata", "publish", "verify_deployment", "rollback"), "shopify", "https://shopify.dev/docs/api"),
    ProviderSpec("generic", "Generic Web / Custom Website", "cms", ("none_for_read", "sftp", "ftp", "deployment_api", "github"), ("health", "crawl", "generate_patch_pack", "deploy_when_configured", "verify_live_html", "rollback_when_supported"), "generic", "https://developer.mozilla.org/"),
    ProviderSpec("google_search_console", "Google Search Console", "seo_analytics", ("google_oauth", "service_account", "env"), ("health", "search_queries", "clicks", "impressions", "ctr", "position", "url_inspection_where_available"), "google_search_console", "https://developers.google.com/webmaster-tools"),
    ProviderSpec("google_analytics_4", "Google Analytics 4", "seo_analytics", ("google_oauth", "service_account", "env"), ("health", "organic_sessions", "landing_pages", "events", "conversions", "attribution"), "google_analytics_4", "https://developers.google.com/analytics"),
    ProviderSpec("crux", "Google CrUX", "seo_analytics", ("api_key", "env"), ("health", "field_core_web_vitals", "reporting_period_validation"), "crux", "https://developer.chrome.com/docs/crux/api"),
    ProviderSpec("dataforseo", "DataForSEO", "seo_analytics", ("http_basic", "env"), ("health", "live_serp", "keywords", "rankings", "backlinks", "competitors"), "dataforseo", "https://docs.dataforseo.com/v3/"),
    ProviderSpec("live_ai_search", "Live AI Citations", "ai_visibility", ("api_key", "env"), ("health", "live_answer_retrieval", "extract_citations"), "live_ai_search", "https://docs.perplexity.ai/"),
    ProviderSpec("crm", "CRM & Revenue Pipeline", "crm_revenue", ("api_key", "oauth", "env"), ("health", "contacts", "deals", "revenue_attribution"), "crm", "https://developers.hubspot.com/"),
    ProviderSpec("openai_search", "OpenAI / ChatGPT supported APIs", "ai_visibility", ("api_key", "env"), ("health", "model_evaluation", "search_citations_only_when_api_returns_them"), "provider_api", "https://platform.openai.com/docs/"),
    ProviderSpec("perplexity", "Perplexity", "ai_visibility", ("api_key", "env"), ("health", "live_answer_retrieval", "source_urls_when_returned"), "provider_api", "https://docs.perplexity.ai/"),
    ProviderSpec("claude", "Anthropic Claude", "ai_visibility", ("api_key", "env", "oauth_where_available"), ("health", "model_evaluation", "web_search_evidence_only_when_tool_is_enabled"), "provider_api", "https://docs.anthropic.com/"),
    ProviderSpec("gemini", "Google Gemini", "ai_visibility", ("api_key", "env", "google_oauth"), ("health", "model_evaluation", "grounding_sources_only_when_returned"), "provider_api", "https://ai.google.dev/gemini-api/docs"),
    ProviderSpec("github", "GitHub", "developer", ("oauth", "fine_grained_pat", "env"), ("health", "discover_repositories", "branches", "commits", "pull_requests", "ci_checks", "diffs", "rollback_instructions"), "github", "https://docs.github.com/en/rest"),
    ProviderSpec("linkedin", "LinkedIn", "social", ("oauth", "env"), ("health", "publish_when_scoped", "post_analytics_when_granted"), "provider_api", "https://learn.microsoft.com/linkedin/"),
    ProviderSpec("x", "X", "social", ("oauth",), ("health", "publish_posts_threads_when_scoped", "status", "engagement_metrics_when_granted"), "provider_api", "https://developer.x.com/en/docs"),
    ProviderSpec("tiktok", "TikTok", "social", ("oauth",), ("health", "media_upload_when_approved", "publish_when_approved", "publication_status"), "provider_api", "https://developers.tiktok.com/"),
    ProviderSpec("instagram", "Instagram Professional", "social", ("meta_oauth",), ("health", "publish_media_carousel_reels_when_granted", "insights_when_granted"), "provider_api", "https://developers.facebook.com/docs/instagram-platform/"),
    ProviderSpec("whatsapp_business", "WhatsApp Business Platform", "messaging", ("meta_oauth",), ("health", "template_messaging", "delivery_status_webhooks", "approval_actions"), "provider_api", "https://developers.facebook.com/docs/whatsapp/"),
    ProviderSpec("telegram", "Telegram Bot", "messaging", ("bot_token",), ("health", "send_messages", "inline_approval_buttons", "callback_validation", "webhooks"), "provider_api", "https://core.telegram.org/bots/api"),
    ProviderSpec("slack", "Slack", "messaging", ("oauth", "bot_token"), ("health", "block_kit_messages", "signed_interactions", "approval_workflows"), "provider_api", "https://api.slack.com/"),
    ProviderSpec("hubspot", "HubSpot", "crm_revenue", ("oauth", "private_app_token", "env"), ("health", "contacts", "companies", "deals", "pipeline_stages", "revenue_attribution"), "provider_api", "https://developers.hubspot.com/"),
    ProviderSpec("salesforce", "Salesforce", "crm_revenue", ("oauth",), ("health", "accounts", "leads", "opportunities", "campaign_data", "revenue_reporting"), "provider_api", "https://developer.salesforce.com/docs/"),
    ProviderSpec("stripe", "Stripe", "crm_revenue", ("restricted_key", "oauth", "env"), ("health", "customers", "subscriptions", "payments", "revenue_attribution_inputs"), "provider_api", "https://docs.stripe.com/api"),
)

_BY_ID = {provider.id: provider for provider in PROVIDERS}


def _has_val(val: Any) -> bool:
    return bool(val and str(val).strip())


def check_provider_env_readiness(provider_id: str) -> dict[str, Any]:
    """Inspect server environment / settings for pre-configured provider credentials without leaking secrets."""
    from app.core.config import settings

    pid = str(provider_id).lower().strip()
    def _env_or_cfg(*names: str) -> bool:
        for name in names:
            if _has_val(getattr(settings, name, None)) or _has_val(os.getenv(name)):
                return True
        return False

    env_map: dict[str, tuple[bool, list[str], bool]] = {
        "dataforseo": (
            _env_or_cfg("DATAFORSEO_LOGIN") and _env_or_cfg("DATAFORSEO_PASSWORD"),
            ["DATAFORSEO_LOGIN", "DATAFORSEO_PASSWORD"],
            True,
        ),
        "crux": (
            _env_or_cfg("CRUX_API_KEY", "GOOGLE_CRUX_API_KEY", "PAGESPEED_API_KEY", "GOOGLE_PAGESPEED_API_KEY", "GOOGLE_API_KEY"),
            ["CRUX_API_KEY", "PAGESPEED_API_KEY"],
            True,
        ),
        "live_ai_search": (
            _env_or_cfg("PERPLEXITY_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"),
            ["PERPLEXITY_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"],
            True,
        ),
        "openai_search": (
            _env_or_cfg("OPENAI_API_KEY", "AI_CITATION_CHATGPT_API_KEY"),
            ["OPENAI_API_KEY"],
            True,
        ),
        "perplexity": (
            _env_or_cfg("PERPLEXITY_API_KEY", "AI_CITATION_PERPLEXITY_API_KEY"),
            ["PERPLEXITY_API_KEY"],
            True,
        ),
        "claude": (
            _env_or_cfg("ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "AI_CITATION_CLAUDE_API_KEY"),
            ["ANTHROPIC_API_KEY"],
            True,
        ),
        "gemini": (
            _env_or_cfg("GEMINI_API_KEY", "GOOGLE_API_KEY", "AI_CITATION_GEMINI_API_KEY"),
            ["GEMINI_API_KEY"],
            True,
        ),
        "hubspot": (
            _env_or_cfg("HUBSPOT_API_KEY"),
            ["HUBSPOT_API_KEY"],
            True,
        ),
        "stripe": (
            _env_or_cfg("STRIPE_API_KEY"),
            ["STRIPE_API_KEY"],
            True,
        ),
        "crm": (
            _env_or_cfg("HUBSPOT_API_KEY", "STRIPE_API_KEY"),
            ["HUBSPOT_API_KEY", "STRIPE_API_KEY"],
            True,
        ),
        "shopify": (
            _env_or_cfg("SHOPIFY_ACCESS_TOKEN"),
            ["SHOPIFY_ACCESS_TOKEN", "SHOPIFY_STORE_DOMAIN"],
            True,
        ),
        "google_search_console": (
            _env_or_cfg("GOOGLE_APPLICATION_CREDENTIALS"),
            ["GOOGLE_APPLICATION_CREDENTIALS"],
            True,
        ),
        "google_analytics_4": (
            _env_or_cfg("GOOGLE_APPLICATION_CREDENTIALS") and _env_or_cfg("GA4_PROPERTY_ID"),
            ["GOOGLE_APPLICATION_CREDENTIALS", "GA4_PROPERTY_ID"],
            True,
        ),
        "linkedin": (
            _env_or_cfg("LINKEDIN_API_KEY"),
            ["LINKEDIN_API_KEY"],
            True,
        ),
        "github": (
            _env_or_cfg("GITHUB_TOKEN", "GH_TOKEN"),
            ["GITHUB_TOKEN"],
            True,
        ),
    }

    if pid in env_map:
        configured, vars_list, supports_env = env_map[pid]
    else:
        configured, vars_list, supports_env = False, [], False

    oauth_supported = pid in {
        "google_search_console",
        "google_analytics_4",
        "github",
        "shopify",
        "webflow",
        "hubspot",
        "salesforce",
        "stripe",
        "linkedin",
        "slack",
        "instagram",
        "whatsapp_business",
        "wordpress",
    }

    return {
        "env_configured": bool(configured),
        "env_vars": vars_list,
        "supports_env": supports_env,
        "supports_byok": pid != "generic",
        "supports_oauth": oauth_supported,
    }


def get_provider(provider_id: str) -> ProviderSpec | None:
    return _BY_ID.get(str(provider_id).lower())


def list_provider_specs() -> list[ProviderSpec]:
    return list(PROVIDERS)


def registry_payload(adapter_keys: set[str] | None = None) -> list[dict[str, Any]]:
    """Return truthful directory metadata without leaking credentials or claiming connection."""
    keys = adapter_keys or set()
    result = []
    for provider in PROVIDERS:
        adapter_registered = provider.adapter_key is not None or provider.id in keys
        if not adapter_registered:
            registered_operations: list[str] = []
        elif provider.adapter_key == "provider_api":
            registered_operations = ["health", "live_resource_discovery"]
            if provider.id in {"slack", "whatsapp_business", "telegram"}:
                registered_operations.append("webhook_ingress")
        else:
            # Legacy adapters expose the common lifecycle interface, but are not certified
            # until provider contract tests have passed against real/sandbox accounts.
            registered_operations = ["health", "resource_discovery", "preview_patch", "apply_patch", "rollback_patch"]
        operation_status = {
            operation: ("REGISTERED_UNVERIFIED" if operation in registered_operations else "NOT_IMPLEMENTED_OR_NOT_VERIFIED")
            for operation in provider.operations
        }
        for operation in registered_operations:
            operation_status.setdefault(operation, "REGISTERED_UNVERIFIED")
        env_info = check_provider_env_readiness(provider.id)
        result.append({
            "id": provider.id,
            "label": provider.label,
            "category": provider.category,
            "auth_methods": list(provider.auth_methods),
            "target_operations": list(provider.operations),
            "operations": registered_operations,
            "verified_operations": [],
            "operation_status": operation_status,
            "adapter_registered": adapter_registered,
            "implementation_status": "adapter_registered_unverified" if adapter_registered else "adapter_required",
            "connection_status": "DISCONNECTED",
            "docs_url": provider.docs_url,
            "notes": provider.notes or None,
            **env_info,
        })
    return result
