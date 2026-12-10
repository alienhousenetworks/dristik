"""Salesforce: accounts, contacts, leads, opportunities, campaigns and opportunity stages.

Every supported operation is verified individually during validation by describing the object (and any mapped custom
fields) and recording whether it is queryable; unsupported operations are reported, not assumed. Sync is incremental
on SystemModstamp with SOQL built only from fixed object and field names (mapped custom fields must exist in the
object's describe result), following nextRecordsUrl for pagination. Leads and contacts are stored pseudonymised.

Salesforce has no standard landing-page or referrer field: landing-page and AI-referral attribution work only when the
org stores them in fields mapped in this connection's settings, and the support matrix says so.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from app.enterprise_integrations import store
from app.enterprise_integrations.framework import Check, Ctx, OAuthApp, Provider, ProviderError, Record, register
from app.enterprise_integrations.providers import email_hash, num, touch

LOGIN = "https://login.salesforce.com"
SANDBOX = "https://test.salesforce.com"
FIELD_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,79}$")
OBJECTS: Dict[str, Tuple[List[str], bool, str]] = {
    # object: (fields, required for OPERATIONAL, operation it verifies)
    "Account": (["Id", "Name", "Website", "Industry", "Type", "CreatedDate", "SystemModstamp"], True, "account_mapping"),
    "Contact": (["Id", "AccountId", "Email", "LeadSource", "CreatedDate", "SystemModstamp"], True, "contact_mapping"),
    "Opportunity": (["Id", "Name", "AccountId", "StageName", "Amount", "CloseDate", "IsClosed", "IsWon", "LeadSource", "CampaignId", "CreatedDate",
                     "SystemModstamp"], True, "opportunity_sync"),
    "Lead": (["Id", "Email", "Status", "LeadSource", "IsConverted", "ConvertedDate", "ConvertedOpportunityId", "ConvertedAccountId",
              "ConvertedContactId", "CreatedDate", "SystemModstamp"], False, "lead_attribution"),
    "Campaign": (["Id", "Name", "Type", "Status", "StartDate", "EndDate", "IsActive", "SystemModstamp"], False, "campaign_association"),
    "OpportunityStage": (["Id", "MasterLabel", "ApiName", "IsClosed", "IsWon", "DefaultProbability", "SortOrder", "IsActive"], False, "conversion_stages"),
}
ENTITY = {"Account": "crm_account", "Contact": "crm_contact", "Opportunity": "crm_deal", "Lead": "crm_lead", "Campaign": "crm_campaign",
          "OpportunityStage": "crm_stage"}
MAPPABLE = {"lead_landing_page_field": "Lead", "lead_referrer_field": "Lead", "contact_landing_page_field": "Contact", "contact_referrer_field": "Contact"}


def _instance_ok(url: str) -> bool:
    u = urlparse(url or "")
    host = (u.hostname or "").lower()
    return u.scheme == "https" and (host.endswith(".salesforce.com") or host.endswith(".salesforce.mil") or host.endswith(".force.com"))


class Salesforce(Provider):
    key = "salesforce"
    label = "Salesforce"
    category = "crm"
    description = "Accounts, contacts, leads, opportunities, campaigns and stages: lead attribution, campaign association and revenue."
    docs_url = "https://developer.salesforce.com/docs/atlas.en-us.api_rest.meta/api_rest/"
    hosts = ("login.salesforce.com", "test.salesforce.com", ".my.salesforce.com", ".salesforce.com", ".force.com")
    oauth = OAuthApp(authorize_url=f"{LOGIN}/services/oauth2/authorize", token_url=f"{LOGIN}/services/oauth2/token", scopes=("api", "refresh_token"),
                     client_id_env="SALESFORCE_CLIENT_ID", client_secret_env="SALESFORCE_CLIENT_SECRET", revoke_url=f"{LOGIN}/services/oauth2/revoke")
    entities = tuple(ENTITY.values())
    operations = (("account_mapping", "Account and contact mapping (Contact.AccountId)"), ("contact_mapping", "Contacts (pseudonymised)"),
                  ("opportunity_sync", "Opportunity synchronisation"), ("lead_attribution", "Leads with source, conversion and (mapped) first touch"),
                  ("campaign_association", "Opportunity.CampaignId → Campaign"), ("conversion_stages", "OpportunityStage: order, closed, won"),
                  ("revenue_association", "Won opportunity amount → account, campaign and converted lead"))
    default_interval_min = 180

    def account_from_token(self, token: Dict[str, Any]) -> Dict[str, Any]:
        return {"instance_url": token.get("instance_url"), "identity_url": token.get("id")}

    def credentials_from_token(self, token: Dict[str, Any], prev: Dict[str, Any]) -> Dict[str, Any]:
        out = super().credentials_from_token(token, prev)
        inst = token.get("instance_url") or prev.get("instance_url")
        if not _instance_ok(inst or ""):
            raise ProviderError("invalid", "Salesforce returned an unexpected instance URL.")
        out["instance_url"] = inst
        out["_hosts"] = [urlparse(inst).hostname]
        return out

    async def refresh(self, ctx: Ctx) -> Optional[Dict[str, Any]]:
        if not ctx.creds.get("refresh_token"):
            return None
        login = SANDBOX if (ctx.conn.get("settings") or {}).get("sandbox") else LOGIN
        token = await ctx.token_request(f"{login}/services/oauth2/token", {"grant_type": "refresh_token", "refresh_token": ctx.creds["refresh_token"]})
        return self.credentials_from_token(token, ctx.creds)

    def _base(self, ctx: Ctx) -> str:
        inst = ctx.creds.get("instance_url") or ""
        if not _instance_ok(inst):
            raise ProviderError("invalid", "The Salesforce instance URL is missing or not a Salesforce host; reconnect.")
        return inst.rstrip("/")

    async def _version(self, ctx: Ctx) -> str:
        if ctx.creds.get("_version"):
            return ctx.creds["_version"]
        rows = await ctx.request("GET", f"{self._base(ctx)}/services/data/")
        versions = [r["version"] for r in rows if isinstance(r, dict) and r.get("version")] if isinstance(rows, list) else []
        if not versions:
            raise ProviderError("unavailable", "Salesforce returned no API versions.")
        ctx.creds["_version"] = max(versions, key=float)
        return ctx.creds["_version"]

    async def authenticate(self, ctx: Ctx) -> Dict[str, Any]:
        u = await ctx.request("GET", f"{self._base(ctx)}/services/oauth2/userinfo")
        v = await self._version(ctx)
        return {"id": u.get("organization_id"), "name": u.get("name") and f"{u.get('name')} ({u.get('preferred_username')})",
                "org_id": u.get("organization_id"), "api_version": v, "instance_url": self._base(ctx)}

    async def _describe(self, ctx: Ctx, obj: str) -> Optional[Dict[str, Any]]:
        v = await self._version(ctx)
        try:
            return await ctx.request("GET", f"{self._base(ctx)}/services/data/v{v}/sobjects/{obj}/describe")
        except ProviderError as exc:
            if exc.kind in ("not_found", "permission", "invalid"):
                return None
            raise

    async def validate(self, ctx: Ctx) -> List[Check]:
        checks: List[Check] = []
        settings = ctx.conn.get("settings") or {}
        ops: Dict[str, Dict[str, Any]] = {}
        fields_by_obj: Dict[str, List[str]] = {}
        for obj, (fields, required, op) in OBJECTS.items():
            d = await self._describe(ctx, obj)
            have = {f["name"] for f in (d or {}).get("fields") or []}
            ok = bool(d and d.get("queryable"))
            missing = [f for f in fields if f not in have] if ok else []
            if ok and obj == "Opportunity" and "CurrencyIsoCode" in have:
                fields_by_obj.setdefault(obj, []).append("CurrencyIsoCode")
            usable = ok and not [f for f in missing if f in ("Id", "SystemModstamp")]
            detail = (f"{obj} is queryable" + (f"; missing fields skipped: {', '.join(missing)}" if missing else "")) if usable else \
                f"{obj} is not queryable by this user (object or field permissions)."
            checks.append(Check(f"{obj} access", usable, detail, required=required))
            ops[op] = {"verified": usable, "detail": detail}
            fields_by_obj[obj] = [f for f in fields if f in have] + fields_by_obj.get(obj, []) if usable else []
            for key, mobj in MAPPABLE.items():
                if mobj == obj and settings.get(key):
                    name = settings[key]
                    good = bool(FIELD_RE.match(name)) and name in have
                    checks.append(Check(f"mapped field {obj}.{name}", good, "found" if good else f"{obj}.{name} does not exist or is not readable.",
                                        required=False))
                    if good:
                        fields_by_obj[obj].append(name)
        ops["revenue_association"] = {"verified": ops["opportunity_sync"]["verified"], "detail": "Uses Opportunity.Amount, IsWon, AccountId, CampaignId."}
        lp = any(settings.get(k) for k in ("lead_landing_page_field", "contact_landing_page_field"))
        ops["landing_page_attribution"] = {"verified": lp and all(c.passed for c in checks if c.check.startswith("mapped field")),
                                           "detail": "Mapped custom fields" if lp else "Not available: Salesforce has no standard landing-page field. "
                                                                                       "Map the field your forms write to."}
        store.update("ig_connections", "connection_id", ctx.conn["connection_id"],
                     {"discovery_json": store.j({**(ctx.conn.get("discovery") or {}), "operations": ops, "fields": fields_by_obj})})
        ctx.conn["discovery"] = {**(ctx.conn.get("discovery") or {}), "operations": ops, "fields": fields_by_obj}
        return checks

    async def discover(self, ctx: Ctx) -> Dict[str, Any]:
        disc = dict(ctx.conn.get("discovery") or {})
        try:
            stages = await self._query(ctx, "SELECT MasterLabel, ApiName, IsClosed, IsWon, SortOrder FROM OpportunityStage WHERE IsActive = true "
                                            "ORDER BY SortOrder")
            disc["stages"] = [{"label": s.get("MasterLabel"), "api_name": s.get("ApiName"), "closed": s.get("IsClosed"), "won": s.get("IsWon"),
                               "order": s.get("SortOrder")} for s in stages]
        except ProviderError as exc:
            if exc.kind not in ("permission", "invalid", "not_found"):
                raise
            disc["stages"] = []
        return disc

    async def _query(self, ctx: Ctx, soql: str) -> List[Dict[str, Any]]:
        v = await self._version(ctx)
        base = self._base(ctx)
        res = await ctx.request("GET", f"{base}/services/data/v{v}/query", params={"q": soql})
        rows = list(res.get("records") or [])
        pages = 0
        while not res.get("done", True) and res.get("nextRecordsUrl") and pages < 500:
            nxt = str(res["nextRecordsUrl"])
            if not nxt.startswith("/services/data/"):
                raise ProviderError("invalid", "Unexpected Salesforce pagination URL.")
            res = await ctx.request("GET", base + nxt)
            rows += res.get("records") or []
            pages += 1
        return rows

    async def sync(self, ctx: Ctx, since: Optional[str], until: str) -> List[Record]:
        disc = ctx.conn.get("discovery") or {}
        fields_by_obj: Dict[str, List[str]] = disc.get("fields") or {}
        if not fields_by_obj:
            await self.validate(ctx)
            fields_by_obj = (ctx.conn.get("discovery") or {}).get("fields") or {}
        settings = ctx.conn.get("settings") or {}
        lo = _soql_dt(since) if since else None
        hi = _soql_dt(until)
        recs: List[Record] = []
        for obj in ("Account", "Contact", "Lead", "Campaign", "Opportunity"):
            fields = fields_by_obj.get(obj) or []
            if not fields or not all(FIELD_RE.match(f) for f in fields):
                continue
            where = f" WHERE SystemModstamp < {hi}" + (f" AND SystemModstamp >= {lo}" if lo else "")
            for r in await self._query(ctx, f"SELECT {', '.join(dict.fromkeys(fields))} FROM {obj}{where} ORDER BY SystemModstamp ASC"):
                recs.append(self._normalise(obj, r, settings))
        fields = fields_by_obj.get("OpportunityStage") or []
        if fields:
            for s in await self._query(ctx, f"SELECT {', '.join(fields)} FROM OpportunityStage"):
                recs.append(self._normalise("OpportunityStage", s, settings))
        return recs

    def _normalise(self, obj: str, r: Dict[str, Any], settings: Dict[str, Any]) -> Record:
        rid = str(r.get("Id") or r.get("ApiName"))
        if obj == "Account":
            data = {"name": r.get("Name"), "domain": _domain(r.get("Website")), "industry": r.get("Industry"), "type": r.get("Type"),
                    "created_at": r.get("CreatedDate")}
        elif obj == "Contact":
            t = touch(r.get(settings.get("contact_landing_page_field") or "_"), r.get(settings.get("contact_referrer_field") or "_"))
            data = {**email_hash(r.get("Email")), "account_id": r.get("AccountId"), "source": r.get("LeadSource"), "created_at": r.get("CreatedDate"),
                    **(t if settings.get("contact_landing_page_field") or settings.get("contact_referrer_field") else {})}
        elif obj == "Lead":
            mapped = settings.get("lead_landing_page_field") or settings.get("lead_referrer_field")
            t = touch(r.get(settings.get("lead_landing_page_field") or "_"), r.get(settings.get("lead_referrer_field") or "_"),
                      _source_channel(r.get("LeadSource")))
            if not mapped:
                t = {"landing_page": None, "referrer_host": None, "ai_engine": None, "channel": _source_channel(r.get("LeadSource")), "campaign": None}
            data = {**email_hash(r.get("Email")), "status": r.get("Status"), "source": r.get("LeadSource"), "converted": bool(r.get("IsConverted")),
                    "converted_at": r.get("ConvertedDate"), "opportunity_id": r.get("ConvertedOpportunityId"), "account_id": r.get("ConvertedAccountId"),
                    "contact_id": r.get("ConvertedContactId"), "created_at": r.get("CreatedDate"), **t}
        elif obj == "Campaign":
            data = {"name": r.get("Name"), "type": r.get("Type"), "status": r.get("Status"), "start": r.get("StartDate"), "end": r.get("EndDate"),
                    "active": r.get("IsActive")}
        elif obj == "Opportunity":
            data = {"name": r.get("Name"), "account_id": r.get("AccountId"), "stage": r.get("StageName"), "amount": num(r.get("Amount")),
                    "currency": r.get("CurrencyIsoCode"), "close_date": r.get("CloseDate"), "closed": bool(r.get("IsClosed")), "won": bool(r.get("IsWon")),
                    "source": r.get("LeadSource"), "campaign_id": r.get("CampaignId"), "created_at": r.get("CreatedDate")}
        else:
            data = {"label": r.get("MasterLabel"), "api_name": r.get("ApiName"), "closed": r.get("IsClosed"), "won": r.get("IsWon"),
                    "probability": r.get("DefaultProbability"), "order": r.get("SortOrder"), "active": r.get("IsActive")}
        occurred = {"Opportunity": (r.get("CloseDate") if r.get("IsWon") else r.get("CreatedDate"))}.get(obj, r.get("CreatedDate"))
        return Record(ENTITY[obj], rid, data, occurred_at=occurred)

    async def revoke(self, ctx: Ctx) -> bool:
        token = ctx.creds.get("refresh_token") or ctx.creds.get("access_token")
        if not token:
            return False
        login = SANDBOX if (ctx.conn.get("settings") or {}).get("sandbox") else LOGIN
        async with ctx.client() as c:
            r = await c.post(f"{login}/services/oauth2/revoke", data={"token": token})
        return r.status_code == 200


def _soql_dt(iso: str) -> str:
    d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    d = d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")  # SOQL datetime literal: digits only, never user text


def _domain(website: Any) -> Optional[str]:
    if not website:
        return None
    w = str(website)
    host = urlparse(w if "://" in w else f"https://{w}").hostname
    return host[4:] if host and host.startswith("www.") else host


def _source_channel(source: Any) -> Optional[str]:
    s = str(source or "").lower()
    if not s:
        return None
    if any(k in s for k in ("chatgpt", "perplexity", "gemini", "copilot", "claude", "ai ")):
        return "ai"
    for k, v in (("organic", "organic_search"), ("search", "organic_search"), ("paid", "paid"), ("email", "email"), ("social", "social"),
                 ("referral", "referral"), ("partner", "referral"), ("web", "direct"), ("event", "offline"), ("trade show", "offline")):
        if k in s:
            return v
    return "other"


register(Salesforce())
