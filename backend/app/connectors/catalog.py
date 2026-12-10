"""Integration catalog: the single source of truth for how each provider connects.

Each entry declares the connection modes it supports:

- ``oauth``   – the customer authorizes Dristik with the provider ("Connect with X").
- ``byok``    – the customer pastes their own API credentials (bring your own key).
- ``builtin`` – Dristik's platform credentials are used on the customer's behalf and
                metered against the organization's credits.

The frontend renders the Connect UI from this catalog; the backend uses it to
validate input, run live probes and meter built-in usage. Nothing here marks a
provider as connected: status comes from the tenant's own integration record.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import settings
from app.domain.enums import ConnectorType

OAUTH = "oauth"
BYOK = "byok"
BUILTIN = "builtin"


@dataclass(frozen=True)
class CredentialField:
    name: str
    label: str
    secret: bool = True
    required: bool = True
    placeholder: str = ""
    help: str = ""

    def public(self) -> Dict[str, Any]:
        return {
            "name": self.name, "label": self.label, "secret": self.secret,
            "required": self.required, "placeholder": self.placeholder, "help": self.help,
        }


@dataclass(frozen=True)
class OAuthSpec:
    flow: str            # "connector" (/connectors/oauth/...) or "external_authority"
    provider: str        # key in that flow's provider registry
    client_id_env: str
    client_secret_env: str
    needs_shop: bool = False


@dataclass(frozen=True)
class ProviderSpec:
    key: str
    label: str
    category: str
    connector_type: ConnectorType
    description: str
    modes: Tuple[str, ...]
    byok_fields: Tuple[CredentialField, ...] = ()
    # Built-in credential mapping: field name -> env var names tried in order.
    builtin_env: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    builtin_cost_credits: int = 0
    builtin_cost_note: str = ""
    oauth: Optional[OAuthSpec] = None
    probe: Optional[str] = None
    docs_url: str = ""
    # Capabilities that are not implemented end to end are reported honestly.
    unimplemented: Tuple[str, ...] = ()
    platform_only: bool = False

    # -- built-in availability ------------------------------------------------
    def builtin_values(self) -> Optional[Dict[str, str]]:
        if BUILTIN not in self.modes or not self.builtin_env:
            return None
        values: Dict[str, str] = {}
        for name, env_names in self.builtin_env.items():
            value = ""
            for env_name in env_names:
                value = (getattr(settings, env_name, None) or os.getenv(env_name) or "")
                value = str(value).strip()
                if value:
                    break
            if not value:
                return None
            values[name] = value
        return values

    def builtin_configured(self) -> bool:
        return self.builtin_values() is not None

    def oauth_configured(self) -> bool:
        if not self.oauth:
            return False
        cid = (getattr(settings, self.oauth.client_id_env, None) or "").strip()
        sec = (getattr(settings, self.oauth.client_secret_env, None) or "").strip()
        return bool(cid and sec)

    def available_modes(self) -> List[str]:
        out: List[str] = []
        for mode in self.modes:
            if mode == OAUTH and not self.oauth_configured():
                continue
            if mode == BUILTIN and not self.builtin_configured():
                continue
            out.append(mode)
        return out

    def public(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "category": self.category,
            "description": self.description,
            "modes": list(self.modes),
            "available_modes": self.available_modes(),
            "byok_fields": [f.public() for f in self.byok_fields],
            "builtin": {
                "supported": BUILTIN in self.modes,
                "configured": self.builtin_configured(),
                "cost_credits_per_call": self.builtin_cost_credits,
                "cost_note": self.builtin_cost_note,
            },
            "oauth": {
                "supported": OAUTH in self.modes,
                "configured": self.oauth_configured(),
                "needs_shop": bool(self.oauth and self.oauth.needs_shop),
            },
            "live_verification": bool(self.probe),
            "github_app": {"configured": _github_app_configured()} if self.key == "github" else None,
            "docs_url": self.docs_url,
            "unimplemented": list(self.unimplemented),
        }


def _key_field(label: str = "API key", help: str = "") -> CredentialField:
    return CredentialField("api_key", label, help=help)


def _model_field() -> CredentialField:
    return CredentialField("model", "Model ID", secret=False, required=False,
                           help="Optional. Uses the deployment default model when empty.")


_GOOGLE = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET")
_LLM_NOTE = "Included in audit credits; no separate per-call charge."


def _llm(key: str, label: str, ct: ConnectorType, env: Tuple[str, ...], docs: str, desc: str) -> ProviderSpec:
    return ProviderSpec(
        key=key, label=label, category="ai", connector_type=ct, description=desc,
        modes=(BYOK, BUILTIN), byok_fields=(_key_field(), _model_field()),
        builtin_env={"api_key": env}, builtin_cost_credits=0, builtin_cost_note=_LLM_NOTE,
        probe=key, docs_url=docs,
    )


CATALOG: Dict[str, ProviderSpec] = {s.key: s for s in [
    # --- Search & web traffic ----------------------------------------------------
    ProviderSpec(
        key="google_search_console", label="Google Search Console", category="search",
        connector_type=ConnectorType.GOOGLE_SEARCH_CONSOLE,
        description="Verified queries, clicks, impressions and indexing for your own properties.",
        modes=(OAUTH,), oauth=OAuthSpec("connector", "google_search_console", *_GOOGLE),
        docs_url="https://developers.google.com/webmaster-tools",
    ),
    ProviderSpec(
        key="google_analytics_4", label="Google Analytics 4", category="search",
        connector_type=ConnectorType.GOOGLE_ANALYTICS_4,
        description="Sessions, landing pages, AI referrals and key events from your GA4 property.",
        modes=(OAUTH,), oauth=OAuthSpec("connector", "google_analytics_4", *_GOOGLE),
        docs_url="https://developers.google.com/analytics",
    ),
    ProviderSpec(
        key="google_business_profile", label="Google Business Profile", category="search",
        connector_type=ConnectorType.GOOGLE_BUSINESS_PROFILE,
        description="Local listing details and performance for locations you manage.",
        modes=(OAUTH,), oauth=OAuthSpec("external_authority", "google_business_profile", *_GOOGLE),
        docs_url="https://developers.google.com/my-business",
    ),
    ProviderSpec(
        key="bing_webmaster", label="Bing Webmaster Tools", category="search",
        connector_type=ConnectorType.BING_WEBMASTER,
        description="Bing clicks, impressions, crawl and index information.",
        modes=(BYOK,), byok_fields=(_key_field(help="Bing Webmaster Tools → Settings → API access."),),
        probe="bing_webmaster", docs_url="https://learn.microsoft.com/en-us/bingwebmaster/",
        unimplemented=("oauth_sign_in",),
    ),
    ProviderSpec(
        key="indexnow", label="IndexNow", category="search", connector_type=ConnectorType.INDEXNOW,
        description="Notify search engines of changed URLs. Submission is not a guarantee of indexing.",
        modes=(BYOK,),
        byok_fields=(
            CredentialField("api_key", "IndexNow key", secret=False, help="The key hosted at https://your-site/<key>.txt"),
            CredentialField("site_url", "Site URL", secret=False, placeholder="https://example.com"),
            CredentialField("key_location", "Key file URL", secret=False, required=False),
        ),
        probe="indexnow", docs_url="https://www.indexnow.org/",
    ),
    ProviderSpec(
        key="crux", label="Chrome UX Report", category="search", connector_type=ConnectorType.CRUX,
        description="Real-user Core Web Vitals (28-day, p75). Reports UNMEASURED when Google has too little data.",
        modes=(BYOK, BUILTIN), byok_fields=(_key_field("Google API key"),),
        builtin_env={"api_key": ("CRUX_API_KEY", "GOOGLE_CRUX_API_KEY")},
        builtin_cost_credits=0, builtin_cost_note="Free Google API; usage is tracked but not charged.",
        probe="crux", docs_url="https://developer.chrome.com/docs/crux/api",
    ),
    ProviderSpec(
        key="pagespeed", label="PageSpeed Insights", category="search", connector_type=ConnectorType.PAGESPEED,
        description="Lighthouse lab diagnostics. Kept separate from CrUX field data.",
        modes=(BYOK, BUILTIN), byok_fields=(_key_field("Google API key"),),
        builtin_env={"api_key": ("PAGESPEED_API_KEY", "GOOGLE_PAGESPEED_API_KEY")},
        builtin_cost_credits=0, builtin_cost_note="Free Google API; usage is tracked but not charged.",
        probe="pagespeed", docs_url="https://developers.google.com/speed/docs/insights/v5/get-started",
    ),
    # --- Authority & backlinks ------------------------------------------------------
    ProviderSpec(
        key="dataforseo", label="DataForSEO", category="authority", connector_type=ConnectorType.DATAFORSEO,
        description="Backlinks, referring domains, SERP and keyword data.",
        modes=(BYOK, BUILTIN),
        byok_fields=(
            CredentialField("login", "API login", secret=False, placeholder="you@company.com"),
            CredentialField("password", "API password", help="The API password from the DataForSEO dashboard, not your website password."),
        ),
        builtin_env={"login": ("DATAFORSEO_LOGIN",), "password": ("DATAFORSEO_PASSWORD",)},
        builtin_cost_credits=2, builtin_cost_note="2 credits per DataForSEO request made with Dristik's key.",
        probe="dataforseo", docs_url="https://docs.dataforseo.com/",
    ),
    ProviderSpec(
        key="ahrefs", label="Ahrefs", category="authority", connector_type=ConnectorType.AHREFS,
        description="Domain Rating, referring domains and backlink history (requires an Ahrefs API plan).",
        modes=(BYOK,), byok_fields=(_key_field("API v3 key"),), probe="ahrefs", docs_url="https://docs.ahrefs.com/",
    ),
    ProviderSpec(
        key="semrush", label="Semrush", category="authority", connector_type=ConnectorType.SEMRUSH,
        description="Authority Score, organic competitors and keyword gaps (requires Semrush API units).",
        modes=(BYOK,), byok_fields=(_key_field(),), probe="semrush", docs_url="https://developer.semrush.com/",
    ),
    ProviderSpec(
        key="majestic", label="Majestic", category="authority", connector_type=ConnectorType.MAJESTIC,
        description="Trust Flow, Citation Flow and link graph data.",
        modes=(BYOK,), byok_fields=(_key_field(),), probe="majestic", docs_url="https://developer-support.majestic.com/",
    ),
    ProviderSpec(
        key="moz", label="Moz", category="authority", connector_type=ConnectorType.MOZ,
        description="Domain Authority, Page Authority and Spam Score.",
        modes=(BYOK,), byok_fields=(_key_field("API token"),), probe="moz", docs_url="https://moz.com/api",
        unimplemented=("verified_api_contract",),
    ),
    # --- AI providers -----------------------------------------------------------------
    _llm("openai", "OpenAI", ConnectorType.OPENAI, ("OPENAI_API_KEY",), "https://platform.openai.com/docs",
         "Model reasoning. A plain model call is not a ChatGPT Search visibility measurement."),
    _llm("anthropic", "Anthropic Claude", ConnectorType.ANTHROPIC, ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY"),
         "https://docs.anthropic.com/", "Evidence criticism, synthesis and structured recommendations."),
    _llm("gemini", "Google Gemini", ConnectorType.GEMINI, ("GEMINI_API_KEY",), "https://ai.google.dev/gemini-api/docs",
         "Classification, content analysis and structured reports."),
    _llm("perplexity", "Perplexity", ConnectorType.PERPLEXITY, ("PERPLEXITY_API_KEY",), "https://docs.perplexity.ai/",
         "Search-grounded answers with source URLs for citation tracking."),
    _llm("groq", "Groq", ConnectorType.GROQ, ("GROQ_API_KEY",), "https://console.groq.com/docs",
         "Low-latency inference for classification and short analysis."),
    _llm("openrouter", "OpenRouter", ConnectorType.OPENROUTER, ("OPENROUTER_API_KEY",), "https://openrouter.ai/docs",
         "Multi-provider gateway. Its key only authenticates OpenRouter requests."),
    _llm("together", "Together AI", ConnectorType.TOGETHER, ("TOGETHER_API_KEY",), "https://docs.together.ai/",
         "Hosted open models."),
    _llm("nvidia", "NVIDIA NIM", ConnectorType.NVIDIA, ("NVIDIA_API_KEY",), "https://docs.api.nvidia.com/",
         "Hosted NIM models."),
    _llm("deepseek", "DeepSeek", ConnectorType.DEEPSEEK, ("DEEPSEEK_API_KEY",), "https://api-docs.deepseek.com/",
         "DeepSeek chat models."),
    _llm("xai", "xAI Grok", ConnectorType.XAI, ("XAI_API_KEY",), "https://docs.x.ai/", "Grok models."),
    _llm("moonshot", "Moonshot Kimi", ConnectorType.MOONSHOT, ("MOONSHOT_API_KEY", "KIMI_API_KEY"),
         "https://platform.moonshot.ai/docs", "Kimi models."),
    # --- Behaviour & experiments ------------------------------------------------------
    ProviderSpec(
        key="posthog", label="PostHog", category="analytics", connector_type=ConnectorType.POSTHOG,
        description="Click, rage-click and scroll heatmaps for CRO, plus events and recordings. posthog-js must run on the site; use a personal API key with read access (not the project key).",
        modes=(BYOK,),
        byok_fields=(
            _key_field("Personal API key", "Starts with phx_. Project ingestion keys cannot read data."),
            CredentialField("project_id", "Project ID", secret=False),
            CredentialField("host", "Host", secret=False, required=False, placeholder="https://us.posthog.com"),
        ),
        probe="posthog", docs_url="https://posthog.com/docs/api",
    ),
    ProviderSpec(
        key="clarity", label="Microsoft Clarity", category="analytics", connector_type=ConnectorType.CLARITY,
        description="Per-page scroll depth, dead, rage and error clicks for CRO (last 3 days). Clarity code must run on the site; a project admin creates the Data Export token. About 10 requests per day.",
        modes=(BYOK,),
        byok_fields=(_key_field("Data export API token"), CredentialField("project_id", "Project ID", secret=False, required=False)),
        probe="clarity", docs_url="https://learn.microsoft.com/en-us/clarity/setup-and-installation/clarity-data-export-api",
    ),
    ProviderSpec(
        key="growthbook", label="GrowthBook", category="analytics", connector_type=ConnectorType.GROWTHBOOK,
        description="Feature flags and experiment results.",
        modes=(BYOK,),
        byok_fields=(_key_field("Secret API key"), CredentialField("host", "API host", secret=False, required=False, placeholder="https://api.growthbook.io")),
        probe="growthbook", docs_url="https://docs.growthbook.io/api",
    ),
    # --- Crawling -------------------------------------------------------------------
    ProviderSpec(
        key="firecrawl", label="Firecrawl", category="crawl", connector_type=ConnectorType.FIRECRAWL,
        description="Cloud rendering for sites that block the built-in crawler.",
        modes=(BYOK, BUILTIN), byok_fields=(_key_field(),),
        builtin_env={"api_key": ("FIRECRAWL_API_KEY",)},
        builtin_cost_credits=1, builtin_cost_note="1 credit per page fetched with Dristik's Firecrawl key.",
        probe="firecrawl", docs_url="https://docs.firecrawl.dev/",
    ),
    # --- Commerce & CRM ---------------------------------------------------------------
    ProviderSpec(
        key="shopify", label="Shopify", category="commerce", connector_type=ConnectorType.SHOPIFY,
        description="Orders, refunds and products for revenue attribution and the AI Shopping catalogue.",
        modes=(OAUTH, BYOK),
        oauth=OAuthSpec("connector", "shopify", "SHOPIFY_CLIENT_ID", "SHOPIFY_CLIENT_SECRET", needs_shop=True),
        byok_fields=(
            CredentialField("shop", "Store address", secret=False, placeholder="your-store.myshopify.com"),
            CredentialField("access_token", "Admin API access token", help="From a custom app in your Shopify admin."),
        ),
        probe="shopify", docs_url="https://shopify.dev/docs/api/admin-graphql",
        unimplemented=("theme_write",),
    ),
    ProviderSpec(
        key="google_merchant_center", label="Google Merchant Center", category="commerce",
        connector_type=ConnectorType.GOOGLE_MERCHANT_CENTER,
        description="Your product catalogue (titles, GTINs, prices, availability, images, variants) read through the Merchant API.",
        modes=(OAUTH,), oauth=OAuthSpec("connector", "google_merchant_center", *_GOOGLE),
        docs_url="https://developers.google.com/merchant/api",
    ),
    ProviderSpec(
        key="woocommerce", label="WooCommerce", category="commerce", connector_type=ConnectorType.WOOCOMMERCE,
        description="Orders, refunds and products from your WooCommerce store.",
        modes=(BYOK,),
        byok_fields=(
            CredentialField("site_url", "Store URL", secret=False, placeholder="https://shop.example.com"),
            CredentialField("consumer_key", "Consumer key"),
            CredentialField("consumer_secret", "Consumer secret"),
        ),
        probe="woocommerce", docs_url="https://woocommerce.github.io/woocommerce-rest-api-docs/",
    ),
    ProviderSpec(
        key="stripe", label="Stripe", category="commerce", connector_type=ConnectorType.STRIPE,
        description="Payments, refunds and disputes for revenue reconciliation (Stripe Connect).",
        modes=(OAUTH,), oauth=OAuthSpec("connector", "stripe", "STRIPE_CLIENT_ID", "STRIPE_CLIENT_SECRET"),
        docs_url="https://docs.stripe.com/connect", unimplemented=("revenue_sync",),
    ),
    ProviderSpec(
        key="hubspot", label="HubSpot", category="commerce", connector_type=ConnectorType.HUBSPOT,
        description="Contacts, deals and closed-won revenue.",
        modes=(OAUTH, BYOK), oauth=OAuthSpec("connector", "hubspot", "HUBSPOT_CLIENT_ID", "HUBSPOT_CLIENT_SECRET"),
        byok_fields=(_key_field("Private app access token"),), probe="hubspot",
        docs_url="https://developers.hubspot.com/docs/api/overview", unimplemented=("revenue_sync",),
    ),
    ProviderSpec(
        key="salesforce", label="Salesforce", category="commerce", connector_type=ConnectorType.SALESFORCE,
        description="Leads, opportunities and closed-won revenue.",
        modes=(OAUTH,), oauth=OAuthSpec("connector", "salesforce", "SALESFORCE_CLIENT_ID", "SALESFORCE_CLIENT_SECRET"),
        docs_url="https://developer.salesforce.com/docs", unimplemented=("revenue_sync",),
    ),
    # --- CMS & code ----------------------------------------------------------------------
    ProviderSpec(
        key="github", label="GitHub", category="cms", connector_type=ConnectorType.GITHUB,
        description="Repository access for reviewed remediation pull requests.",
        modes=(OAUTH, BYOK), oauth=OAuthSpec("connector", "github", "GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET"),
        byok_fields=(_key_field("Fine-grained personal access token"),), probe="github",
        docs_url="https://docs.github.com/en/apps",
    ),
    ProviderSpec(
        key="webflow", label="Webflow", category="cms", connector_type=ConnectorType.WEBFLOW,
        description="Sites and pages in your Webflow workspace.",
        modes=(OAUTH, BYOK), oauth=OAuthSpec("connector", "webflow", "WEBFLOW_CLIENT_ID", "WEBFLOW_CLIENT_SECRET"),
        byok_fields=(CredentialField("access_token", "Site API token"),), probe="webflow",
        docs_url="https://developers.webflow.com/", unimplemented=("publish",),
    ),
    ProviderSpec(
        key="wordpress", label="WordPress.com", category="cms", connector_type=ConnectorType.WORDPRESS,
        description="Sites hosted on WordPress.com.",
        modes=(OAUTH,), oauth=OAuthSpec("connector", "wordpress", "WORDPRESS_CLIENT_ID", "WORDPRESS_CLIENT_SECRET"),
        docs_url="https://developer.wordpress.com/docs/oauth2/",
    ),
    ProviderSpec(
        key="wordpress_self_hosted", label="WordPress (self-hosted)", category="cms",
        connector_type=ConnectorType.WORDPRESS_SELF_HOSTED,
        description="Your own WordPress site via an Application Password.",
        modes=(BYOK,),
        byok_fields=(
            CredentialField("site_url", "Site URL", secret=False, placeholder="https://example.com"),
            CredentialField("username", "Username", secret=False),
            CredentialField("app_password", "Application password", help="Users → Profile → Application Passwords."),
        ),
        probe="wordpress_self_hosted", docs_url="https://developer.wordpress.org/rest-api/",
    ),
    # --- Messaging & social -----------------------------------------------------------------
    ProviderSpec(
        key="slack", label="Slack", category="messaging", connector_type=ConnectorType.SLACK,
        description="Audit alerts and approval notifications.",
        modes=(OAUTH,), oauth=OAuthSpec("connector", "slack", "SLACK_CLIENT_ID", "SLACK_CLIENT_SECRET"),
        docs_url="https://api.slack.com/apps",
    ),
    ProviderSpec(
        key="instagram", label="Instagram", category="messaging", connector_type=ConnectorType.INSTAGRAM,
        description="Professional account insights and approved publishing.",
        modes=(OAUTH,), oauth=OAuthSpec("connector", "instagram", "INSTAGRAM_CLIENT_ID", "INSTAGRAM_CLIENT_SECRET"),
        docs_url="https://developers.facebook.com/docs/instagram-platform",
    ),
    ProviderSpec(
        key="whatsapp_business", label="WhatsApp Business", category="messaging",
        connector_type=ConnectorType.WHATSAPP_BUSINESS,
        description="Approved transactional notifications.",
        modes=(OAUTH,),
        oauth=OAuthSpec("connector", "whatsapp_business", "WHATSAPP_BUSINESS_CLIENT_ID", "WHATSAPP_BUSINESS_CLIENT_SECRET"),
        docs_url="https://developers.facebook.com/docs/whatsapp",
    ),
    ProviderSpec(
        key="linkedin", label="LinkedIn", category="messaging", connector_type=ConnectorType.LINKEDIN,
        description="Company page distribution.",
        modes=(OAUTH,), oauth=OAuthSpec("connector", "linkedin", "LINKEDIN_CLIENT_ID", "LINKEDIN_CLIENT_SECRET"),
        docs_url="https://learn.microsoft.com/linkedin/",
    ),
]}

# Platform services with no tenant connection; listed for the admin health view only.
PLATFORM_SERVICES: Dict[str, Dict[str, Any]] = {
    "playwright": {"label": "Playwright rendering", "env": ("PLAYWRIGHT_ENABLED",)},
    "embeddings": {"label": "Embeddings (Hugging Face)", "env": ("EMBEDDING_MODEL",)},
    "razorpay": {"label": "Razorpay billing", "env": ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET")},
    "smtp": {"label": "Email (SMTP)", "env": ("SMTP_HOST", "SMTP_FROM")},
}


def _github_app_configured() -> bool:
    try:
        from app.connectors.github.app_auth import configured
        return configured()
    except Exception:
        return False


def get_spec(key: str) -> Optional[ProviderSpec]:
    return CATALOG.get((key or "").strip().lower())


def spec_for_connector_type(provider: Any) -> Optional[ProviderSpec]:
    value = getattr(provider, "value", provider)
    if value == ConnectorType.GOOGLE_ANALYTICS.value:
        value = ConnectorType.GOOGLE_ANALYTICS_4.value
    for spec in CATALOG.values():
        if spec.connector_type.value == value:
            return spec
    return None


def builtin_cost(key: str) -> int:
    spec = get_spec(key)
    return spec.builtin_cost_credits if spec else 0
