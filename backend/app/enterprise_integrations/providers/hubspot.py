"""HubSpot CRM: contacts, companies and deals, with first-touch attribution.

OAuth (30-minute access tokens, refreshed automatically) or a private-app token. Sync is incremental through the CRM
search API on last-modified date (windowed past the search API's 10,000-result cap), deals are joined to their
contacts through the associations API, and every contact's first touch (HubSpot's first URL and first referrer) is
classified into channel, AI engine, landing page and campaign. Contacts are stored pseudonymised (email hash and
domain only).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from app.enterprise_integrations.framework import Check, Ctx, Field_, OAuthApp, Provider, ProviderError, Record, register
from app.enterprise_integrations.providers import day, email_hash, num, touch

API = "https://api.hubapi.com"
SOURCE_CHANNEL = {"ORGANIC_SEARCH": "organic_search", "PAID_SEARCH": "paid", "PAID_SOCIAL": "social", "SOCIAL_MEDIA": "social",
                  "EMAIL_MARKETING": "email", "REFERRALS": "referral", "DIRECT_TRAFFIC": "direct", "AI_REFERRALS": "ai", "OTHER_CAMPAIGNS": "referral",
                  "OFFLINE": "offline"}
PROPS = {
    "contacts": ["email", "lifecyclestage", "createdate", "lastmodifieddate", "hs_analytics_source", "hs_analytics_source_data_1",
                 "hs_analytics_first_url", "hs_analytics_first_referrer", "first_conversion_event_name", "first_conversion_date",
                 "hs_lifecyclestage_lead_date", "hs_lifecyclestage_customer_date", "associatedcompanyid", "hs_latest_source"],
    "companies": ["name", "domain", "industry", "createdate", "hs_lastmodifieddate", "lifecyclestage", "hs_analytics_source", "total_revenue"],
    "deals": ["dealname", "amount", "dealstage", "pipeline", "closedate", "createdate", "hs_lastmodifieddate", "hs_is_closed_won", "hs_is_closed",
              "deal_currency_code", "hs_analytics_source", "hs_analytics_source_data_1"],
}
MODIFIED = {"contacts": "lastmodifieddate", "companies": "hs_lastmodifieddate", "deals": "hs_lastmodifieddate"}


class HubSpot(Provider):
    key = "hubspot"
    label = "HubSpot"
    category = "crm"
    description = "Contacts, companies and deals with landing-page, AI-referral and campaign attribution and revenue reporting."
    docs_url = "https://developers.hubspot.com/docs/api/crm/understanding-the-crm"
    hosts = ("api.hubapi.com", "app.hubspot.com")
    oauth = OAuthApp(authorize_url="https://app.hubspot.com/oauth/authorize", token_url=f"{API}/oauth/v1/token",
                     scopes=("oauth", "crm.objects.contacts.read", "crm.objects.companies.read", "crm.objects.deals.read"),
                     client_id_env="HUBSPOT_CLIENT_ID", client_secret_env="HUBSPOT_CLIENT_SECRET")
    credential_fields = (Field_("access_token", "Private app access token", pattern=r"pat-[a-z0-9-]+", help="Settings → Integrations → Private apps. "
                                "Grant crm.objects.contacts.read, companies.read and deals.read."),)
    entities = ("crm_contact", "crm_company", "crm_deal", "crm_stage")
    operations = (("contacts", "Contact synchronisation (pseudonymised)"), ("companies", "Company synchronisation"),
                  ("deals", "Deal synchronisation with contact associations"), ("landing_page_attribution", "First-touch landing page"),
                  ("ai_referral_attribution", "First-touch AI referrer"), ("campaign_attribution", "First-touch campaign"),
                  ("conversion_tracking", "First conversion event and lifecycle stages"), ("revenue_reporting", "Closed-won revenue by first touch"))
    default_interval_min = 180

    def credentials_from_token(self, token: Dict[str, Any], prev: Dict[str, Any]) -> Dict[str, Any]:
        out = super().credentials_from_token(token, prev)
        if token.get("expires_in"):
            out["_expires_in"] = int(token["expires_in"])
        return out

    async def authenticate(self, ctx: Ctx) -> Dict[str, Any]:
        d = await ctx.request("GET", f"{API}/account-info/v3/details")
        return {"id": str(d.get("portalId")), "name": f"HubSpot portal {d.get('portalId')}", "time_zone": d.get("timeZone"),
                "currency": d.get("companyCurrency"), "data_hosting": d.get("dataHostingLocation")}

    async def validate(self, ctx: Ctx) -> List[Check]:
        checks = []
        for obj, req in (("contacts", True), ("deals", True), ("companies", False)):
            try:
                await ctx.request("GET", f"{API}/crm/v3/objects/{obj}", params={"limit": 1})
                checks.append(Check(f"read {obj}", True, f"{obj.capitalize()} are readable.", required=req))
            except ProviderError as exc:
                if exc.kind not in ("permission", "invalid", "not_found"):
                    raise
                checks.append(Check(f"read {obj}", False, f"{obj.capitalize()} are not readable: {exc}", required=req))
        return checks

    async def discover(self, ctx: Ctx) -> Dict[str, Any]:
        d = await ctx.request("GET", f"{API}/crm/v3/pipelines/deals")
        pipes = []
        for p in d.get("results") or []:
            pipes.append({"id": p["id"], "label": p.get("label"), "stages": [
                {"id": s["id"], "label": s.get("label"), "order": s.get("displayOrder"), "closed": (s.get("metadata") or {}).get("isClosed") == "true",
                 "probability": num((s.get("metadata") or {}).get("probability"))} for s in p.get("stages") or []]})
        return {"pipelines": pipes}

    async def _search(self, ctx: Ctx, obj: str, since: Optional[str], until: str) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        lo = int(datetime.fromisoformat(since).timestamp() * 1000) if since else 0
        hi = int(datetime.fromisoformat(until).timestamp() * 1000)
        prop = MODIFIED[obj]
        for _window in range(50):
            after: Optional[str] = None
            got_window, last_mod = 0, lo
            while True:
                body: Dict[str, Any] = {"filterGroups": [{"filters": [{"propertyName": prop, "operator": "GTE", "value": str(lo)},
                                                                      {"propertyName": prop, "operator": "LT", "value": str(hi)}]}],
                                        "sorts": [{"propertyName": prop, "direction": "ASCENDING"}], "properties": PROPS[obj], "limit": 100}
                if after:
                    body["after"] = after
                r = await ctx.request("POST", f"{API}/crm/v3/objects/{obj}/search", json=body)
                rows = r.get("results") or []
                out += rows
                got_window += len(rows)
                if rows:
                    last_mod = int(datetime.fromisoformat(str((rows[-1].get("properties") or {}).get(prop) or rows[-1].get("updatedAt"))
                                                          .replace("Z", "+00:00")).timestamp() * 1000)
                after = ((r.get("paging") or {}).get("next") or {}).get("after")
                if not after:
                    return out
                if got_window >= 9900:  # the search API stops at 10,000 results: restart from the last modified time
                    break
            if last_mod <= lo:
                return out
            lo = last_mod
        return out

    async def _deal_contacts(self, ctx: Ctx, deal_ids: List[str]) -> Dict[str, List[str]]:
        out: Dict[str, List[str]] = {}
        for i in range(0, len(deal_ids), 100):
            r = await ctx.request("POST", f"{API}/crm/v4/associations/deals/contacts/batch/read",
                                  json={"inputs": [{"id": x} for x in deal_ids[i:i + 100]]})
            for row in r.get("results") or []:
                out[str((row.get("from") or {}).get("id"))] = [str(t.get("toObjectId")) for t in row.get("to") or []]
        return out

    async def sync(self, ctx: Ctx, since: Optional[str], until: str) -> List[Record]:
        recs: List[Record] = []
        for c in await self._search(ctx, "contacts", since, until):
            p = c.get("properties") or {}
            t = touch(p.get("hs_analytics_first_url"), p.get("hs_analytics_first_referrer"), SOURCE_CHANNEL.get(p.get("hs_analytics_source") or ""))
            if t["channel"] in ("direct", "referral") and p.get("hs_analytics_source") == "AI_REFERRALS":
                t["channel"] = "ai"
            if not t["campaign"] and p.get("hs_analytics_source") in ("PAID_SEARCH", "EMAIL_MARKETING", "OTHER_CAMPAIGNS", "PAID_SOCIAL"):
                t["campaign"] = p.get("hs_analytics_source_data_1")
            recs.append(Record("crm_contact", str(c["id"]), {
                **email_hash(p.get("email")), "lifecycle_stage": p.get("lifecyclestage"), "created_at": day(p.get("createdate")),
                "company_id": p.get("associatedcompanyid"), "source": p.get("hs_analytics_source"), **t,
                "first_conversion": p.get("first_conversion_event_name"), "first_conversion_at": day(p.get("first_conversion_date")),
                "lead_at": day(p.get("hs_lifecyclestage_lead_date")), "customer_at": day(p.get("hs_lifecyclestage_customer_date"))},
                occurred_at=day(p.get("createdate"))))
        for c in await self._search(ctx, "companies", since, until):
            p = c.get("properties") or {}
            recs.append(Record("crm_company", str(c["id"]), {"name": p.get("name"), "domain": p.get("domain"), "industry": p.get("industry"),
                                                             "lifecycle_stage": p.get("lifecyclestage"), "source": p.get("hs_analytics_source"),
                                                             "created_at": day(p.get("createdate"))}, occurred_at=day(p.get("createdate"))))
        deals = await self._search(ctx, "deals", since, until)
        assoc = await self._deal_contacts(ctx, [str(d["id"]) for d in deals]) if deals else {}
        stages = {s["id"]: (s, p["label"]) for p in (ctx.conn.get("discovery") or {}).get("pipelines") or [] for s in p["stages"]}
        for d in deals:
            p = d.get("properties") or {}
            st = stages.get(p.get("dealstage") or "")
            won = str(p.get("hs_is_closed_won")).lower() == "true"
            recs.append(Record("crm_deal", str(d["id"]), {
                "name": p.get("dealname"), "amount": num(p.get("amount")), "currency": p.get("deal_currency_code") or (ctx.conn.get("account") or {}).get("currency"),
                "stage": (st[0]["label"] if st else p.get("dealstage")), "stage_id": p.get("dealstage"), "pipeline": st[1] if st else p.get("pipeline"),
                "closed": str(p.get("hs_is_closed")).lower() == "true", "won": won, "close_date": day(p.get("closedate")),
                "created_at": day(p.get("createdate")), "contact_ids": assoc.get(str(d["id"]), []), "source": p.get("hs_analytics_source")},
                occurred_at=day(p.get("closedate") if won else p.get("createdate"))))
        for pid, (s, plabel) in stages.items():
            recs.append(Record("crm_stage", pid, {"label": s["label"], "pipeline": plabel, "order": s.get("order"), "closed": s.get("closed"),
                                                  "probability": s.get("probability")}))
        return recs

    async def revoke(self, ctx: Ctx) -> bool:
        rt = ctx.creds.get("refresh_token")
        if not rt:
            return False
        async with ctx.client() as c:
            r = await c.delete(f"{API}/oauth/v1/refresh-tokens/{rt}")
        return r.status_code in (200, 204)

    def expires_in(self, token: Dict[str, Any]) -> Optional[int]:
        return int(token.get("expires_in") or 1800)


register(HubSpot())
