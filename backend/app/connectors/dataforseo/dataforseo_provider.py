"""
DataForSEO & Majestic Pluggable Provider Interface
Provides live keyword search volumes, difficulty, CPC, and external backlink domain graphs.
Gracefully degrades with explicit unconfigured notices to eliminate fabricated metrics.
"""
import os
import logging
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field

from app.domain.enums import MetricProvenanceState

logger = logging.getLogger(__name__)



def _reported_cost(body: Any) -> Dict[str, Any]:
    """DataForSEO returns the USD cost of each request; record it when present."""
    cost = body.get("cost") if isinstance(body, dict) else None
    if isinstance(cost, (int, float)) and cost >= 0:
        return {"cost_usd": float(cost), "cost_source": "provider_reported"}
    return {}

class KeywordMetric(BaseModel):
    keyword: str
    search_volume: Optional[int] = None
    cpc_usd: Optional[float] = None
    competition: Optional[float] = None  # 0.0 to 1.0 when the API returns a ratio
    keyword_difficulty: Optional[int] = None  # omitted when the endpoint does not return it
    serp_features: List[str] = Field(default_factory=list)
    provenance: MetricProvenanceState = MetricProvenanceState.MEASURED


class KeywordFetchResult(BaseModel):
    domain: str
    connected: bool
    provenance: MetricProvenanceState
    keywords: List[KeywordMetric] = Field(default_factory=list)
    status_notice: str


class BacklinkProfileSummary(BaseModel):
    domain: str
    connected: bool
    provenance: MetricProvenanceState = MetricProvenanceState.NOT_CONNECTED
    referring_domains: Optional[int] = None
    total_backlinks: Optional[int] = None
    domain_rating: Optional[int] = None  # only when a provider actually returns it
    trust_flow: Optional[int] = None
    citation_flow: Optional[int] = None
    top_referring_tlds: List[Dict[str, Any]] = Field(default_factory=list)
    status_notice: str
    source: str = "dataforseo_majestic_link_graph"


def resolve_dataforseo_credentials(
    org_id: Optional[str] = None,
    explicit_login: Optional[str] = None,
    explicit_password: Optional[str] = None,
    credential_mode: Optional[str] = None,
) -> tuple[Optional[str], Optional[str], str]:
    """
    Resolves DataForSEO login and password respecting the user's chosen option ('env' vs 'byok'):
    1. If explicit_login and explicit_password are provided, use them ('byok').
    2. If credential_mode == 'env', use server .env / settings ('env').
    3. Check active DataForSEO integration in connector_store for the given org only:
       - If integration chose 'env', use server .env.
       - If integration chose 'byok', use the stored BYOK credentials without falling back to .env.
    4. Otherwise nothing: an organization without a DataForSEO connection is not connected.
    """
    from app.core.config import settings

    if explicit_login is not None or explicit_password is not None:
        l_val = (explicit_login or "").strip() or None
        p_val = (explicit_password or "").strip() or None
        return l_val, p_val, "byok"

    env_login = (getattr(settings, "DATAFORSEO_LOGIN", None) or os.getenv("DATAFORSEO_LOGIN") or "").strip() or None
    env_pwd = (getattr(settings, "DATAFORSEO_PASSWORD", None) or os.getenv("DATAFORSEO_PASSWORD") or "").strip() or None

    mode = (credential_mode or "").lower().strip()
    if mode == "env":
        return env_login, env_pwd, "env"

    # Inspect connector_store for user's active DataForSEO configuration
    try:
        from app.connectors.store import connector_store
        from app.domain.enums import ConnectorType, ConnectorHealthStatus

        # Tenant isolation: stored (BYOK) credentials are only ever read for the
        # explicitly supplied organization. Without an org there is no stored
        # lookup at all, never a scan across every tenant's integrations.
        resolved_org = (org_id or "").strip() or None
        candidates = connector_store.list_integrations(org_id=resolved_org) if resolved_org else []
        for integ in candidates:
            if integ.provider == ConnectorType.DATAFORSEO and integ.status == ConnectorHealthStatus.CONNECTED:
                integ_mode = str((integ.settings or {}).get("credential_mode") or "auto").lower().strip()
                creds = connector_store.get_credentials(integ.integration_id)
                if integ_mode == "env":
                    return env_login, env_pwd, "env"
                if creds:
                    c_mode = str(getattr(creds, "credential_mode", "") or integ_mode).lower().strip()
                    if c_mode == "env":
                        return env_login, env_pwd, "env"
                    c_login = (creds.username or "").strip() or None
                    c_pwd = (creds.app_password or creds.api_key or "").strip() or None
                    if c_mode == "byok" or (c_login and c_pwd):
                        return c_login, c_pwd, "byok"
    except Exception:
        pass

    # No implicit platform fallback: built-in (metered) credentials are used only
    # when the organization explicitly chose built-in mode.
    return None, None, "none"


class KeywordAndBacklinkProvider:
    """Manages live external search index and backlink crawler API requests."""

    def __init__(
        self,
        login: Optional[str] = "__UNSET__",
        password: Optional[str] = "__UNSET__",
        credential_mode: Optional[str] = None,
        org_id: Optional[str] = None,
    ):
        self._explicit_mode = login != "__UNSET__" or password != "__UNSET__"
        self._credential_mode = credential_mode
        self._org_id = org_id
        if self._explicit_mode:
            l_arg = None if login == "__UNSET__" else login
            p_arg = None if password == "__UNSET__" else password
            self.login = (l_arg or "").strip() or None
            self.password = (p_arg or "").strip() or None
            if not (self.login or self.password):
                self.credential_source = "none"
            elif str(credential_mode or "").lower() in ("env", "builtin"):
                self.credential_source = "env"
            else:
                self.credential_source = "byok"
        else:
            self.login, self.password, self.credential_source = resolve_dataforseo_credentials(
                org_id=org_id,
                credential_mode=credential_mode,
            )
        self._connected = bool(self.login and self.password)

    def _refresh_credentials_if_dynamic(self) -> None:
        if not self._explicit_mode:
            self.login, self.password, self.credential_source = resolve_dataforseo_credentials(
                org_id=self._org_id,
                credential_mode=self._credential_mode,
            )
            self._connected = bool(self.login and self.password)

    @property
    def is_connected(self) -> bool:
        self._refresh_credentials_if_dynamic()
        return self._connected

    def _seeds(self, clean_domain: str, seed_keywords: Optional[List[str]]) -> List[str]:
        brand = clean_domain.split(".")[0]
        return seed_keywords or [
            brand,
            f"{brand} platform",
            f"{brand} pricing",
            f"enterprise {brand}",
            f"{brand} alternatives",
        ]

    def _post(self, path: str, payload: List[Dict[str, Any]]) -> Dict[str, Any]:
        import httpx
        from app.connectors import gateway

        mode = gateway.BUILTIN if self.credential_source == "env" else gateway.BYOK
        # Budget and (built-in) credits are reserved before the request; refused when exhausted.
        reservation = gateway.reserve(self._org_id, "dataforseo", path, mode)
        try:
            response = httpx.post(
                f"https://api.dataforseo.com{path}",
                json=payload,
                auth=(self.login or "", self.password or ""),
                timeout=20.0,
            )
        except Exception:
            gateway.release(reservation, "request failed")
            raise
        if response.status_code != 200:
            gateway.release(reservation, f"HTTP {response.status_code}")
            raise RuntimeError(f"DataForSEO HTTP {response.status_code}")
        body = response.json()
        gateway.settle(reservation, **_reported_cost(body))
        tasks = body.get("tasks") or []
        if not tasks:
            raise RuntimeError("DataForSEO returned no tasks.")
        task = tasks[0]
        if task.get("status_code") != 20000:
            raise RuntimeError(task.get("status_message") or f"DataForSEO task status {task.get('status_code')}")
        return task

    @staticmethod
    def _competition_ratio(value: Any) -> Optional[float]:
        if isinstance(value, (int, float)):
            number = float(value)
            return round(number / 100.0, 4) if number > 1 else number
        label = str(value or "").upper()
        return {"LOW": 0.33, "MEDIUM": 0.66, "HIGH": 1.0}.get(label)

    def fetch_keywords(self, target_domain: str, seed_keywords: Optional[List[str]] = None) -> KeywordFetchResult:
        """Live search volume and CPC. Unconfigured and failed calls are not MEASURED."""
        clean_domain = target_domain.replace("https://", "").replace("http://", "").split("/")[0]
        seeds = self._seeds(clean_domain, seed_keywords)
        if not self._connected:
            logger.info("[DataForSEO] Unconnected. Refusing keyword metrics for %s.", clean_domain)
            return KeywordFetchResult(
                domain=clean_domain,
                connected=False,
                provenance=MetricProvenanceState.NOT_CONNECTED,
                keywords=[],
                status_notice="Keywords provider unconnected. Configure DATAFORSEO_LOGIN and DATAFORSEO_PASSWORD.",
            )
        try:
            task = self._post(
                "/v3/keywords_data/google_ads/search_volume/live",
                [{"keywords": seeds[:20], "location_code": 2840, "language_code": "en"}],
            )
        except Exception as exc:
            logger.warning("[DataForSEO] Keyword query failed for %s: %s", clean_domain, exc)
            return KeywordFetchResult(
                domain=clean_domain,
                connected=True,
                provenance=MetricProvenanceState.FAILED,
                keywords=[],
                status_notice=f"DataForSEO keyword query failed: {exc}",
            )
        keywords: List[KeywordMetric] = []
        for row in task.get("result") or []:
            if not isinstance(row, dict) or not row.get("keyword"):
                continue
            volume = row.get("search_volume")
            cpc = row.get("cpc")
            keywords.append(KeywordMetric(
                keyword=str(row["keyword"]),
                search_volume=int(volume) if isinstance(volume, (int, float)) else None,
                cpc_usd=float(cpc) if isinstance(cpc, (int, float)) else None,
                competition=self._competition_ratio(row.get("competition_index") if row.get("competition_index") is not None else row.get("competition")),
                keyword_difficulty=int(row["keyword_difficulty"]) if isinstance(row.get("keyword_difficulty"), (int, float)) else None,
                serp_features=[str(item) for item in (row.get("serp_features") or []) if item],
                provenance=MetricProvenanceState.MEASURED,
            ))
        return KeywordFetchResult(
            domain=clean_domain,
            connected=True,
            provenance=MetricProvenanceState.MEASURED,
            keywords=keywords,
            status_notice="Live keyword metrics from DataForSEO Google Ads search volume.",
        )

    def fetch_backlink_profile(self, target_domain: str) -> BacklinkProfileSummary:
        """Fetches referring domains and link counts. Does not invent domain rating."""
        clean_domain = target_domain.replace("https://", "").replace("http://", "").split("/")[0]
        if not self._connected:
            return BacklinkProfileSummary(
                domain=clean_domain,
                connected=False,
                provenance=MetricProvenanceState.NOT_CONNECTED,
                top_referring_tlds=[],
                status_notice="Backlink index unconnected. Configure DataForSEO credentials. On-page trust is still evaluated from crawl evidence (HTTPS, schema, NAP).",
                source="unconnected_notice",
            )
        try:
            task = self._post(
                "/v3/backlinks/summary/live",
                [{"target": clean_domain, "internal_list_limit": 10, "include_subdomains": True}],
            )
        except Exception as exc:
            logger.warning("[DataForSEO] Backlink query failed for %s: %s", clean_domain, exc)
            return BacklinkProfileSummary(
                domain=clean_domain,
                connected=True,
                provenance=MetricProvenanceState.FAILED,
                top_referring_tlds=[],
                status_notice=f"DataForSEO backlink query failed: {exc}",
                source="dataforseo_live_api",
            )
        rows = task.get("result") or []
        row = rows[0] if rows and isinstance(rows[0], dict) else {}
        referring = row.get("referring_domains")
        backlinks = row.get("backlinks")
        return BacklinkProfileSummary(
            domain=clean_domain,
            connected=True,
            provenance=MetricProvenanceState.MEASURED,
            referring_domains=int(referring) if isinstance(referring, (int, float)) else None,
            total_backlinks=int(backlinks) if isinstance(backlinks, (int, float)) else None,
            top_referring_tlds=[],
            status_notice="Live backlink summary from DataForSEO. Domain rating, trust flow, and citation flow are not returned by this endpoint.",
            source="dataforseo_live_api",
        )


dataforseo_provider = KeywordAndBacklinkProvider()


def dataforseo_post(org_id: Optional[str], path: str, payload: List[Dict[str, Any]], timeout: float = 20.0):
    """POST to DataForSEO with the organization's own credentials (or its chosen
    built-in key), metered through the provider gateway.

    Returns the httpx response, or None when the organization has no DataForSEO
    connection. Never falls back to platform keys for an organization that did not
    choose built-in mode, and never runs without an organization to bill.
    """
    import httpx
    from app.connectors import gateway

    clean_org = (org_id or "").strip()
    if not clean_org:
        return None
    login, password, source = resolve_dataforseo_credentials(org_id=clean_org)
    if not (login and password):
        return None
    mode = gateway.BUILTIN if source == "env" else gateway.BYOK
    reservation = gateway.reserve(clean_org, "dataforseo", path, mode)
    try:
        response = httpx.post(f"https://api.dataforseo.com{path}", json=payload, auth=(login, password), timeout=timeout)
    except Exception:
        gateway.release(reservation, "request failed")
        raise
    if response.status_code != 200:
        gateway.release(reservation, f"HTTP {response.status_code}")
        return response
    try:
        body = response.json()
    except ValueError:
        body = {}
    gateway.settle(reservation, **_reported_cost(body))
    return response
