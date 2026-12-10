"""Adobe Analytics (Analytics 2.0 API).

Authentication: a user OAuth sign-in through Adobe IMS (the platform's Adobe Developer Console "OAuth Web App"
credential), or the customer's own OAuth Server-to-Server credential (client ID + secret: an API credential that
does not expire with a user session). Discovery lists the companies and report suites the account can read; sync
pulls daily visits, orders, revenue and page views as totals and broken down by entry page, tracking code
(campaign) and referrer type, mapped into Dristik's unified analytics model (entity ``analytics_daily``).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.enterprise_integrations.framework import Check, Ctx, Field_, OAuthApp, Provider, ProviderError, Record, _setting, register
from app.enterprise_integrations.providers import num

IMS = "https://ims-na1.adobelogin.com"
API = "https://analytics.adobe.io"
S2S_SCOPES = "openid,AdobeID,additional_info.projectedProductContext"
DIMENSIONS = {"landing_page": "variables/entrypage", "campaign": "variables/campaign", "channel": "variables/referrertype"}
CHANNEL_MAP = {"search engines": "organic_search", "other web sites": "referral", "typed/bookmarked": "direct", "social networks": "social",
               "email": "email", "paid search": "paid", "inside the site": "internal"}


class Adobe(Provider):
    key = "adobe_analytics"
    label = "Adobe Analytics"
    category = "analytics"
    description = "Visits, landing pages, conversions, revenue and campaign attribution from your Adobe Analytics report suites."
    docs_url = "https://developer.adobe.com/analytics-apis/docs/2.0/"
    hosts = ("ims-na1.adobelogin.com", "analytics.adobe.io")
    oauth = OAuthApp(authorize_url=f"{IMS}/ims/authorize/v2", token_url=f"{IMS}/ims/token/v3",
                     scopes=("openid", "AdobeID", "read_organizations", "additional_info.projectedProductContext"), scope_sep=",",
                     client_id_env="ADOBE_CLIENT_ID", client_secret_env="ADOBE_CLIENT_SECRET", revoke_url=f"{IMS}/ims/revoke")
    credential_fields = (
        Field_("client_id", "Client ID (OAuth Server-to-Server credential)", secret=False, pattern=r"[A-Za-z0-9]{16,64}"),
        Field_("client_secret", "Client secret"),
        Field_("scopes", "Scopes", secret=False, required=False, help=f"Leave empty for {S2S_SCOPES}."),
    )
    entities = ("analytics_daily",)
    operations = (("discover_report_suites", "List companies and report suites"), ("traffic", "Daily visits and page views"),
                  ("landing_pages", "Visits, orders and revenue by entry page"), ("conversions", "Orders (or a chosen success event)"),
                  ("campaigns", "Visits, orders and revenue by tracking code"), ("channels", "Visits by referrer type"),
                  ("historical_sync", "Backfill up to the configured history"))
    default_interval_min = 720
    history_days = 30

    def headers(self, creds: Dict[str, Any]) -> Dict[str, str]:
        h = {"Authorization": f"Bearer {creds.get('access_token', '')}", "x-api-key": creds.get("client_id") or _setting("ADOBE_CLIENT_ID")}
        if creds.get("_company"):
            h["x-proxy-global-company-id"] = creds["_company"]
        return h

    def credentials_from_token(self, token: Dict[str, Any], prev: Dict[str, Any]) -> Dict[str, Any]:
        out = super().credentials_from_token(token, prev)
        if token.get("expires_in"):
            out["_expires_in"] = int(token["expires_in"]) if int(token["expires_in"]) < 10**6 else int(token["expires_in"]) // 1000
        return out

    async def credentials_from_fields(self, ctx: Ctx, fields: Dict[str, str]) -> Dict[str, Any]:
        creds = {"mode": "server_to_server", "client_id": fields["client_id"], "client_secret": fields["client_secret"],
                 "scopes": fields.get("scopes") or S2S_SCOPES}
        return {**creds, **await self._s2s_token(ctx, creds)}

    async def _s2s_token(self, ctx: Ctx, creds: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{IMS}/ims/token/v3"
        async with ctx.client() as c:
            try:
                r = await c.post(url, data={"grant_type": "client_credentials", "client_id": creds["client_id"], "client_secret": creds["client_secret"],
                                            "scope": creds["scopes"]})
            except Exception as exc:  # noqa: BLE001
                raise ProviderError("unavailable", f"Adobe IMS unreachable: {type(exc).__name__}")
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code >= 400 or not body.get("access_token"):
            raise ProviderError("auth", f"Adobe IMS rejected the Server-to-Server credential ({body.get('error') or r.status_code}).")
        return {"access_token": body["access_token"], "_expires_in": int(body.get("expires_in") or 86399)}

    async def refresh(self, ctx: Ctx) -> Optional[Dict[str, Any]]:
        if ctx.creds.get("mode") == "server_to_server":
            return {**ctx.creds, **await self._s2s_token(ctx, ctx.creds)}
        return await super().refresh(ctx)

    async def revoke(self, ctx: Ctx) -> bool:
        if ctx.creds.get("mode") == "server_to_server" or not ctx.creds.get("refresh_token"):
            return False  # server-to-server credentials are managed in the customer's Adobe console
        async with ctx.client() as c:
            r = await c.post(f"{IMS}/ims/revoke", data={"token": ctx.creds["refresh_token"], "token_type": "refresh_token",
                                                         "client_id": _setting("ADOBE_CLIENT_ID"), "client_secret": _setting("ADOBE_CLIENT_SECRET")})
        return r.status_code < 300

    # ---- lifecycle
    async def _companies(self, ctx: Ctx) -> List[Dict[str, Any]]:
        me = await ctx.request("GET", f"{API}/discovery/me")
        out = []
        for org in me.get("imsOrgs") or []:
            for co in org.get("companies") or []:
                out.append({"id": co.get("globalCompanyId"), "name": co.get("companyName"), "ims_org": org.get("imsOrgId")})
        return [c for c in out if c["id"]]

    async def authenticate(self, ctx: Ctx) -> Dict[str, Any]:
        companies = await self._companies(ctx)
        if not companies:
            raise ProviderError("permission", "This Adobe account has no Analytics company access (product profile missing).")
        chosen = (ctx.conn.get("settings") or {}).get("company_id") or companies[0]["id"]
        co = next((c for c in companies if c["id"] == chosen), companies[0])
        ctx.creds["_company"] = co["id"]
        return {"id": co["id"], "name": co["name"], "ims_org": co["ims_org"], "companies": companies}

    async def discover(self, ctx: Ctx) -> Dict[str, Any]:
        suites, page = [], 0
        while page < 20:
            res = await ctx.request("GET", f"{API}/api/{ctx.creds['_company']}/reportsuites/collections/suites",
                                    params={"limit": 100, "page": page})
            suites += [{"rsid": s.get("rsid"), "name": s.get("name") or s.get("rsid")} for s in res.get("content") or []]
            if res.get("lastPage", True):
                break
            page += 1
        return {"report_suites": suites}

    async def validate(self, ctx: Ctx) -> List[Check]:
        rsid = (ctx.conn.get("settings") or {}).get("rsid")
        if not rsid:
            return [Check("report suite selected", False, "Choose the report suite to synchronise.", required=False)]
        try:
            yday = (datetime.now(timezone.utc).date() - timedelta(days=1))
            await self._report(ctx, rsid, None, yday, yday + timedelta(days=1), limit=1)
            checks = [Check("report API access", True, f"Ran a one-day report on {rsid}.")]
        except ProviderError as exc:
            return [Check("report API access", False, f"Reports on {rsid} failed: {exc}")]
        metric = (ctx.conn.get("settings") or {}).get("conversion_metric") or "metrics/orders"
        try:
            await self._report(ctx, rsid, None, yday, yday + timedelta(days=1), limit=1, metrics=["metrics/visits", metric])
            checks.append(Check("conversion metric", True, f"{metric} is readable."))
        except ProviderError as exc:
            checks.append(Check("conversion metric", False, f"{metric} is not readable: {exc}", required=False))
        return checks

    async def _report(self, ctx: Ctx, rsid: str, dimension: Optional[str], start: date, end: date, *, limit: int = 400,
                      metrics: Optional[List[str]] = None) -> List[Tuple[str, List[float]]]:
        metrics = metrics or self._metrics(ctx)
        out: List[Tuple[str, List[float]]] = []
        page = 0
        while True:
            body = {"rsid": rsid, "globalFilters": [{"type": "dateRange", "dateRange": f"{start.isoformat()}T00:00:00.000/{end.isoformat()}T00:00:00.000"}],
                    "metricContainer": {"metrics": [{"columnId": str(i), "id": m} for i, m in enumerate(metrics)]},
                    "dimension": dimension or "variables/daterangeday", "settings": {"limit": limit, "page": page, "dimensionSort": "asc"}}
            res = await ctx.request("POST", f"{API}/api/{ctx.creds['_company']}/reports", json=body)
            if res.get("errorCode"):
                raise ProviderError("invalid", f"Adobe report error {res.get('errorCode')}: {res.get('errorDescription')}")
            for row in res.get("rows") or []:
                out.append((str(row.get("value")), [num(x) or 0.0 for x in row.get("data") or []]))
            if res.get("lastPage", True) or page >= 9 or limit == 1:
                return out
            page += 1

    def _metrics(self, ctx: Ctx) -> List[str]:
        conv = (ctx.conn.get("settings") or {}).get("conversion_metric") or "metrics/orders"
        return ["metrics/visits", conv, "metrics/revenue", "metrics/pageviews"]

    async def sync(self, ctx: Ctx, since: Optional[str], until: str) -> List[Record]:
        settings = ctx.conn.get("settings") or {}
        rsid = settings.get("rsid")
        if not rsid:
            raise ProviderError("invalid", "Choose the report suite to synchronise first.")
        if not ctx.creds.get("_company"):
            await self.authenticate(ctx)
        end = datetime.fromisoformat(until).date()
        hist = int(settings.get("history_days") or self.history_days)
        start = max(datetime.fromisoformat(since).date() - timedelta(days=3) if since else end - timedelta(days=hist), end - timedelta(days=hist))
        recs: List[Record] = []
        d = start
        while d < end:
            nxt = d + timedelta(days=1)
            totals = await self._report(ctx, rsid, None, d, nxt, limit=1)
            if totals:
                recs.append(self._rec(rsid, d, "total", None, totals[0][1]))
            for dim, var in DIMENSIONS.items():
                for value, data in await self._report(ctx, rsid, var, d, nxt):
                    v = CHANNEL_MAP.get(value.lower(), value.lower().replace(" ", "_")) if dim == "channel" else value
                    if dim == "landing_page" and value.lower() in ("unspecified", "none"):
                        continue
                    recs.append(self._rec(rsid, d, dim, v, data))
            d = nxt
        return recs

    def _rec(self, rsid: str, d: date, dim: str, value: Optional[str], data: List[float]) -> Record:
        vals = (data + [0.0] * 4)[:4]
        page = value
        if dim == "landing_page" and value and "://" in value:
            from app.bi.sources import page_label

            page = page_label(value)
        return Record("analytics_daily", f"{rsid}|{d.isoformat()}|{dim}|{page or ''}",
                      {"date": d.isoformat(), "dimension": dim, "value": page, "sessions": vals[0], "conversions": vals[1], "revenue": vals[2],
                       "pageviews": vals[3], "source_system": "adobe_analytics", "report_suite": rsid}, occurred_at=f"{d.isoformat()}T00:00:00+00:00")


register(Adobe())
