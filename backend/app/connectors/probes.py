"""Live credential probes.

A probe makes one inexpensive, authenticated read request against the provider and
reports whether the credentials actually work. Probes are the only way an
integration becomes VERIFIED; a stored or configured key on its own never does.

Rules:
- Never log or return credential values.
- Customer-supplied hosts (WooCommerce, WordPress, IndexNow) are SSRF-checked and
  redirects are not followed.
- A provider we cannot reach is UNAVAILABLE, a rejected key is AUTH_FAILED,
  a 429 is RATE_LIMITED. None of these are ever reported as success.
"""
from __future__ import annotations

import base64
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Optional
from urllib.parse import urlparse

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

TIMEOUT = httpx.Timeout(12.0, connect=6.0)

# Result codes
OK = "OK"
AUTH_FAILED = "AUTH_FAILED"
RATE_LIMITED = "RATE_LIMITED"
UNAVAILABLE = "UNAVAILABLE"
INVALID_INPUT = "INVALID_INPUT"
NOT_SUPPORTED = "NOT_SUPPORTED"


@dataclass
class ProbeResult:
    ok: bool
    code: str
    message: str
    details: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok, "code": self.code, "message": self.message, "details": self.details}


def _ok(message: str, **details: Any) -> ProbeResult:
    return ProbeResult(True, OK, message, details)


def _fail(code: str, message: str, **details: Any) -> ProbeResult:
    return ProbeResult(False, code, message, details)


def _from_status(status: int, label: str) -> ProbeResult:
    if status in (401, 403):
        return _fail(AUTH_FAILED, f"{label} rejected these credentials (HTTP {status}).")
    if status == 429:
        return _fail(RATE_LIMITED, f"{label} rate-limited the verification request. Try again later.")
    if status >= 500:
        return _fail(UNAVAILABLE, f"{label} is unavailable right now (HTTP {status}).")
    return _fail(AUTH_FAILED, f"{label} verification failed (HTTP {status}).")


async def _request(method: str, url: str, label: str, **kwargs: Any) -> "httpx.Response | ProbeResult":
    """One attempt, then one retry when the TCP connection itself times out.

    DataForSEO and other providers occasionally black-hole the first address.
    A connect failure is not an authentication failure.
    """
    timeouts = (TIMEOUT, httpx.Timeout(20.0, connect=12.0))
    last_exc: BaseException | None = None
    for timeout in timeouts:
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
                return await client.request(method, url, **kwargs)
        except (httpx.ConnectTimeout, httpx.ConnectError) as exc:
            last_exc = exc
            continue
        except httpx.HTTPError as exc:
            return _fail(UNAVAILABLE, f"{label} could not be reached ({type(exc).__name__}).")
    name = type(last_exc).__name__ if last_exc is not None else "HTTPError"
    return _fail(UNAVAILABLE, f"{label} could not be reached ({name}).")


def _need(values: Dict[str, Any], *names: str) -> Optional[ProbeResult]:
    missing = [n for n in names if not str(values.get(n) or "").strip()]
    if missing:
        return _fail(INVALID_INPUT, "Missing required field(s): " + ", ".join(missing))
    return None


def _v(values: Dict[str, Any], name: str) -> str:
    return str(values.get(name) or "").strip()


def _safe_customer_base(url: str) -> "str | ProbeResult":
    from app.core.security.ssrf import is_safe_url

    raw = (url or "").strip().rstrip("/")
    if not raw:
        return _fail(INVALID_INPUT, "Site URL is required.")
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme != "https":
        return _fail(INVALID_INPUT, "Use an https:// site URL so credentials are never sent in clear text.")
    ok, reason = is_safe_url(raw)
    if not ok:
        return _fail(INVALID_INPUT, f"This site URL is not allowed: {reason}")
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}"


# --- Model providers -----------------------------------------------------------

async def _bearer_get(url: str, key: str, label: str, extra_headers: Optional[Dict[str, str]] = None) -> ProbeResult:
    headers = {"Authorization": f"Bearer {key}"}
    headers.update(extra_headers or {})
    res = await _request("GET", url, label, headers=headers)
    if isinstance(res, ProbeResult):
        return res
    if res.status_code == 200:
        return _ok(f"{label} accepted the API key.")
    return _from_status(res.status_code, label)


async def probe_openai(v: Dict[str, Any]) -> ProbeResult:
    return _need(v, "api_key") or await _bearer_get("https://api.openai.com/v1/models", _v(v, "api_key"), "OpenAI")


async def probe_anthropic(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "api_key")):
        return err
    res = await _request(
        "GET", "https://api.anthropic.com/v1/models", "Anthropic",
        headers={"x-api-key": _v(v, "api_key"), "anthropic-version": "2023-06-01"},
    )
    if isinstance(res, ProbeResult):
        return res
    return _ok("Anthropic accepted the API key.") if res.status_code == 200 else _from_status(res.status_code, "Anthropic")


async def probe_gemini(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "api_key")):
        return err
    res = await _request(
        "GET", "https://generativelanguage.googleapis.com/v1beta/models", "Gemini",
        headers={"x-goog-api-key": _v(v, "api_key")},
    )
    if isinstance(res, ProbeResult):
        return res
    if res.status_code == 400:
        return _fail(AUTH_FAILED, "Gemini rejected this API key.")
    return _ok("Gemini accepted the API key.") if res.status_code == 200 else _from_status(res.status_code, "Gemini")


async def probe_perplexity(v: Dict[str, Any]) -> ProbeResult:
    # Perplexity has no free key-introspection endpoint; a one-token request is the cheapest real check.
    if (err := _need(v, "api_key")):
        return err
    model = _v(v, "model") or (getattr(settings, "PERPLEXITY_MODEL", None) or "sonar")
    res = await _request(
        "POST", "https://api.perplexity.ai/chat/completions", "Perplexity",
        headers={"Authorization": f"Bearer {_v(v, 'api_key')}"},
        json={"model": model, "max_tokens": 1, "messages": [{"role": "user", "content": "ping"}]},
    )
    if isinstance(res, ProbeResult):
        return res
    return _ok("Perplexity accepted the API key.", model=model) if res.status_code == 200 else _from_status(res.status_code, "Perplexity")


async def probe_groq(v: Dict[str, Any]) -> ProbeResult:
    return _need(v, "api_key") or await _bearer_get("https://api.groq.com/openai/v1/models", _v(v, "api_key"), "Groq")


async def probe_openrouter(v: Dict[str, Any]) -> ProbeResult:
    return _need(v, "api_key") or await _bearer_get("https://openrouter.ai/api/v1/key", _v(v, "api_key"), "OpenRouter")


async def probe_together(v: Dict[str, Any]) -> ProbeResult:
    return _need(v, "api_key") or await _bearer_get("https://api.together.xyz/v1/models", _v(v, "api_key"), "Together AI")


async def probe_nvidia(v: Dict[str, Any]) -> ProbeResult:
    # The NVIDIA model list is public, so it cannot validate a key. Use a one-token call.
    if (err := _need(v, "api_key")):
        return err
    model = _v(v, "model") or (getattr(settings, "NVIDIA_MODEL", None) or "meta/llama-3.1-8b-instruct")
    res = await _request(
        "POST", "https://integrate.api.nvidia.com/v1/chat/completions", "NVIDIA NIM",
        headers={"Authorization": f"Bearer {_v(v, 'api_key')}"},
        json={"model": model, "max_tokens": 1, "messages": [{"role": "user", "content": "ping"}]},
    )
    if isinstance(res, ProbeResult):
        return res
    return _ok("NVIDIA NIM accepted the API key.", model=model) if res.status_code == 200 else _from_status(res.status_code, "NVIDIA NIM")


async def probe_deepseek(v: Dict[str, Any]) -> ProbeResult:
    return _need(v, "api_key") or await _bearer_get("https://api.deepseek.com/models", _v(v, "api_key"), "DeepSeek")


async def probe_xai(v: Dict[str, Any]) -> ProbeResult:
    return _need(v, "api_key") or await _bearer_get("https://api.x.ai/v1/models", _v(v, "api_key"), "xAI")


async def probe_moonshot(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "api_key")):
        return err
    base = (getattr(settings, "MOONSHOT_BASE_URL", None) or "https://api.moonshot.ai/v1").rstrip("/")
    return await _bearer_get(f"{base}/models", _v(v, "api_key"), "Moonshot")


# --- SEO and web data -----------------------------------------------------------

async def probe_dataforseo(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "login", "password")):
        return err
    res = await _request(
        "GET", "https://api.dataforseo.com/v3/appendix/user_data", "DataForSEO",
        auth=(_v(v, "login"), _v(v, "password")),
    )
    if isinstance(res, ProbeResult):
        return res
    if res.status_code != 200:
        return _from_status(res.status_code, "DataForSEO")
    try:
        body = res.json()
        task = (body.get("tasks") or [{}])[0]
    except (ValueError, IndexError, AttributeError):
        return _fail(UNAVAILABLE, "DataForSEO returned an unreadable response.")
    if task.get("status_code") not in (None, 20000):
        return _fail(AUTH_FAILED, f"DataForSEO verification failed (status {task.get('status_code')}).")
    return _ok("DataForSEO accepted the API login and password.")


async def probe_crux(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "api_key")):
        return err
    res = await _request(
        "POST", "https://chromeuxreport.googleapis.com/v1/records:queryRecord", "Chrome UX Report",
        headers={"x-goog-api-key": _v(v, "api_key")},
        json={"origin": "https://www.google.com"},
    )
    if isinstance(res, ProbeResult):
        return res
    # 404 means the key works and the origin simply has no record.
    if res.status_code in (200, 404):
        return _ok("Chrome UX Report accepted the API key.")
    if res.status_code == 400:
        return _fail(AUTH_FAILED, "Chrome UX Report rejected this API key (or the API is not enabled for its project).")
    return _from_status(res.status_code, "Chrome UX Report")


async def probe_pagespeed(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "api_key")):
        return err
    res = await _request(
        "GET", "https://www.googleapis.com/pagespeedonline/v5/runPagespeed", "PageSpeed Insights",
        params={"url": "https://www.google.com", "category": "performance", "strategy": "mobile"},
        headers={"x-goog-api-key": _v(v, "api_key")},
    )
    if isinstance(res, ProbeResult):
        return res
    if res.status_code == 200:
        return _ok("PageSpeed Insights accepted the API key.")
    if res.status_code == 400:
        return _fail(AUTH_FAILED, "PageSpeed Insights rejected this API key.")
    return _from_status(res.status_code, "PageSpeed Insights")


async def probe_firecrawl(v: Dict[str, Any]) -> ProbeResult:
    return _need(v, "api_key") or await _bearer_get(
        "https://api.firecrawl.dev/v1/team/credit-usage", _v(v, "api_key"), "Firecrawl"
    )


async def probe_ahrefs(v: Dict[str, Any]) -> ProbeResult:
    return _need(v, "api_key") or await _bearer_get(
        "https://api.ahrefs.com/v3/subscription-info/limits-and-usage", _v(v, "api_key"), "Ahrefs"
    )


async def probe_semrush(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "api_key")):
        return err
    res = await _request(
        "GET", "https://www.semrush.com/users/countapiunits.html", "Semrush", params={"key": _v(v, "api_key")}
    )
    if isinstance(res, ProbeResult):
        return res
    text = (res.text or "").strip()
    if res.status_code == 200 and text.isdigit():
        return _ok("Semrush accepted the API key.", api_units=int(text))
    if "ERROR" in text.upper():
        return _fail(AUTH_FAILED, "Semrush rejected this API key.")
    return _from_status(res.status_code, "Semrush")


async def probe_majestic(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "api_key")):
        return err
    res = await _request(
        "GET", "https://api.majestic.com/api/json", "Majestic",
        params={"app_api_key": _v(v, "api_key"), "cmd": "GetSubscriptionInfo"},
    )
    if isinstance(res, ProbeResult):
        return res
    if res.status_code != 200:
        return _from_status(res.status_code, "Majestic")
    try:
        code = str(res.json().get("Code") or "")
    except ValueError:
        code = ""
    return _ok("Majestic accepted the API key.") if code == "OK" else _fail(AUTH_FAILED, "Majestic rejected this API key.")


async def probe_moz(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "api_key")):
        return err
    res = await _request(
        "POST", "https://api.moz.com/jsonrpc", "Moz",
        headers={"x-moz-token": _v(v, "api_key")},
        json={"jsonrpc": "2.0", "id": "dristik-probe", "method": "quota.lookup",
              "params": {"data": {"path": "api.limits.data.rows"}}},
    )
    if isinstance(res, ProbeResult):
        return res
    if res.status_code != 200:
        return _from_status(res.status_code, "Moz")
    try:
        body = res.json()
    except ValueError:
        body = {}
    if body.get("error"):
        return _fail(AUTH_FAILED, "Moz rejected this API token.")
    return _ok("Moz accepted the API token.")


async def probe_bing(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "api_key")):
        return err
    res = await _request(
        "GET", "https://ssl.bing.com/webmaster/api.svc/json/GetUserSites", "Bing Webmaster",
        params={"apikey": _v(v, "api_key")},
    )
    if isinstance(res, ProbeResult):
        return res
    return _ok("Bing Webmaster accepted the API key.") if res.status_code == 200 else _from_status(res.status_code, "Bing Webmaster")


async def probe_indexnow(v: Dict[str, Any]) -> ProbeResult:
    """Verify the per-site IndexNow key file is publicly hosted with the exact key."""
    if (err := _need(v, "api_key", "site_url")):
        return err
    base = _safe_customer_base(_v(v, "site_url"))
    if isinstance(base, ProbeResult):
        return base
    key = _v(v, "api_key")
    location = _v(v, "key_location") or f"{base}/{key}.txt"
    loc = _safe_customer_base(location)
    if isinstance(loc, ProbeResult):
        return loc
    res = await _request("GET", location, "IndexNow key file")
    if isinstance(res, ProbeResult):
        return res
    if res.status_code == 200 and (res.text or "").strip() == key:
        return _ok("IndexNow key file is hosted and matches.", key_location=location)
    return _fail(INVALID_INPUT, f"The key file at {location} was not found or does not contain the key.")


# --- Analytics, experiments -----------------------------------------------------

async def probe_posthog(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "api_key", "project_id")):
        return err
    host = (_v(v, "host") or "https://us.posthog.com").rstrip("/")
    if not host.startswith("https://"):
        return _fail(INVALID_INPUT, "PostHog host must be an https:// URL.")
    res = await _request(
        "GET", f"{host}/api/projects/{_v(v, 'project_id')}/", "PostHog",
        headers={"Authorization": f"Bearer {_v(v, 'api_key')}"},
    )
    if isinstance(res, ProbeResult):
        return res
    if res.status_code == 200:
        return _ok("PostHog accepted the personal API key for this project.")
    if res.status_code == 404:
        return _fail(INVALID_INPUT, "PostHog project was not found for this key.")
    return _from_status(res.status_code, "PostHog")


async def probe_clarity(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "api_key")):
        return err
    res = await _request(
        "GET", "https://www.clarity.ms/export-data/api/v1/project-live-insights", "Microsoft Clarity",
        params={"numOfDays": "1"}, headers={"Authorization": f"Bearer {_v(v, 'api_key')}"},
    )
    if isinstance(res, ProbeResult):
        return res
    return _ok("Microsoft Clarity accepted the API token.") if res.status_code == 200 else _from_status(res.status_code, "Microsoft Clarity")


async def probe_growthbook(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "api_key")):
        return err
    host = (_v(v, "host") or "https://api.growthbook.io").rstrip("/")
    if not host.startswith("https://"):
        return _fail(INVALID_INPUT, "GrowthBook API host must be an https:// URL.")
    return await _bearer_get(f"{host}/api/v1/features?limit=1", _v(v, "api_key"), "GrowthBook")


# --- Commerce, CRM, CMS --------------------------------------------------------

async def probe_woocommerce(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "site_url", "consumer_key", "consumer_secret")):
        return err
    base = _safe_customer_base(_v(v, "site_url"))
    if isinstance(base, ProbeResult):
        return base
    res = await _request(
        "GET", f"{base}/wp-json/wc/v3/orders", "WooCommerce",
        params={"per_page": "1"}, auth=(_v(v, "consumer_key"), _v(v, "consumer_secret")),
    )
    if isinstance(res, ProbeResult):
        return res
    return _ok("WooCommerce accepted the REST API keys.") if res.status_code == 200 else _from_status(res.status_code, "WooCommerce")


async def probe_wordpress_self_hosted(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "site_url", "username", "app_password")):
        return err
    base = _safe_customer_base(_v(v, "site_url"))
    if isinstance(base, ProbeResult):
        return base
    token = base64.b64encode(f"{_v(v, 'username')}:{_v(v, 'app_password')}".encode()).decode()
    res = await _request(
        "GET", f"{base}/wp-json/wp/v2/users/me", "WordPress",
        params={"context": "edit"}, headers={"Authorization": f"Basic {token}"},
    )
    if isinstance(res, ProbeResult):
        return res
    if res.status_code == 200:
        try:
            caps = res.json().get("capabilities") or {}
        except ValueError:
            caps = {}
        return _ok("WordPress accepted the application password.", can_edit_posts=bool(caps.get("edit_posts")))
    return _from_status(res.status_code, "WordPress")


async def probe_hubspot_token(v: Dict[str, Any]) -> ProbeResult:
    return _need(v, "api_key") or await _bearer_get(
        "https://api.hubapi.com/account-info/v3/details", _v(v, "api_key"), "HubSpot"
    )


async def probe_github_token(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "api_key")):
        return err
    res = await _request(
        "GET", "https://api.github.com/user", "GitHub",
        headers={"Authorization": f"Bearer {_v(v, 'api_key')}", "Accept": "application/vnd.github+json",
                 "User-Agent": "Dristik-Integrations"},
    )
    if isinstance(res, ProbeResult):
        return res
    if res.status_code == 200:
        scopes = [s.strip() for s in (res.headers.get("x-oauth-scopes") or "").split(",") if s.strip()]
        return _ok("GitHub accepted the token.", scopes=scopes)
    return _from_status(res.status_code, "GitHub")


async def probe_shopify_token(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "shop", "access_token")):
        return err
    from app.connectors.oauth_providers import _shop_host
    try:
        shop = _shop_host(_v(v, "shop"))
    except Exception:
        return _fail(INVALID_INPUT, "Shopify needs a storename.myshopify.com address.")
    version = getattr(settings, "SHOPIFY_API_VERSION", None) or "2025-01"
    res = await _request(
        "GET", f"https://{shop}/admin/api/{version}/shop.json", "Shopify",
        headers={"X-Shopify-Access-Token": _v(v, "access_token")},
    )
    if isinstance(res, ProbeResult):
        return res
    if res.status_code == 200:
        return _ok("Shopify accepted the access token.", granted_scopes=res.headers.get("x-shopify-access-scopes", ""))
    return _from_status(res.status_code, "Shopify")


async def probe_webflow_token(v: Dict[str, Any]) -> ProbeResult:
    if (err := _need(v, "access_token")):
        return err
    return await _bearer_get("https://api.webflow.com/v2/sites", _v(v, "access_token"), "Webflow")


PROBES: Dict[str, Callable[[Dict[str, Any]], Awaitable[ProbeResult]]] = {
    "openai": probe_openai,
    "anthropic": probe_anthropic,
    "gemini": probe_gemini,
    "perplexity": probe_perplexity,
    "groq": probe_groq,
    "openrouter": probe_openrouter,
    "together": probe_together,
    "nvidia": probe_nvidia,
    "deepseek": probe_deepseek,
    "xai": probe_xai,
    "moonshot": probe_moonshot,
    "dataforseo": probe_dataforseo,
    "crux": probe_crux,
    "pagespeed": probe_pagespeed,
    "firecrawl": probe_firecrawl,
    "ahrefs": probe_ahrefs,
    "semrush": probe_semrush,
    "majestic": probe_majestic,
    "moz": probe_moz,
    "bing_webmaster": probe_bing,
    "indexnow": probe_indexnow,
    "posthog": probe_posthog,
    "clarity": probe_clarity,
    "growthbook": probe_growthbook,
    "woocommerce": probe_woocommerce,
    "wordpress_self_hosted": probe_wordpress_self_hosted,
    "hubspot": probe_hubspot_token,
    "github": probe_github_token,
    "shopify": probe_shopify_token,
    "webflow": probe_webflow_token,
}


async def run_probe(probe_key: str, values: Dict[str, Any]) -> ProbeResult:
    fn = PROBES.get(probe_key)
    if fn is None:
        return _fail(NOT_SUPPORTED, "No live verification is implemented for this provider yet.")
    try:
        return await fn(values)
    except Exception as exc:  # never leak credentials through exception text
        logger.warning("probe %s raised %s", probe_key, type(exc).__name__)
        return _fail(UNAVAILABLE, f"Verification could not complete ({type(exc).__name__}).")


def run_probe_sync(probe_key: str, values: Dict[str, Any]) -> ProbeResult:
    """Run a probe from synchronous code, including code already inside an event loop."""
    import asyncio
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(run_probe(probe_key, values))).result(timeout=30)
