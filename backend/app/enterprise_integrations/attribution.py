"""Unified CRM and connected-analytics rows for the BI layer.

Leads are counted on the day they were created; won deals on their close date. A deal's attribution is the first touch
of the earliest-created contact associated with it (HubSpot) or of the lead it was converted from (Salesforce), and
otherwise the opportunity's campaign and lead source. Amounts are reported in the CRM's currency; mixed currencies
are flagged rather than converted.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.enterprise_integrations import framework

CRM = ("hubspot", "salesforce")
SOURCE_LABEL = {"hubspot": "HubSpot", "salesforce": "Salesforce", "adobe_analytics": "Adobe Analytics"}


def _connected(org: str, providers: tuple) -> List[Dict[str, Any]]:
    from app.enterprise_integrations import store

    marks = ",".join("?" * len(providers))
    return store.select(f"SELECT connection_id, provider, status, last_success_at, project_id FROM ig_connections WHERE org_id=? AND provider IN ({marks})",
                        (org, *providers))


def _d(v: Any) -> Optional[str]:
    return str(v)[:10] if v else None


def crm_rows(org: str, project_id: str, start: str, end: str) -> Dict[str, Any]:
    conns = _connected(org, CRM)
    if not conns:
        return {"status": "NOT_CONNECTED", "rows": [], "reason": "No CRM is connected. Connect HubSpot or Salesforce in the Integrations Center."}
    synced = [c for c in conns if c.get("last_success_at")]
    if not synced:
        return {"status": "NOT_MEASURED", "rows": [], "reason": "The CRM connection has not completed a synchronisation yet."}
    rows: List[Dict[str, Any]] = []
    rec = lambda entity, **kw: framework.records(org, entity, providers=CRM, project_id=project_id, **kw)  # noqa: E731
    # leads
    for c in rec("crm_contact", since=start, until=end):
        if c["_provider"] != "hubspot":
            continue
        rows.append({"kind": "lead", "date": _d(c.get("created_at")), "source_system": "hubspot", "channel": c.get("channel") or "unknown",
                     "ai_engine": c.get("ai_engine"), "page": c.get("landing_page"), "campaign": c.get("campaign"),
                     "converted": 1 if (c.get("first_conversion") or c.get("customer_at")) else 0, "crm_stage": c.get("lifecycle_stage")})
    for c in rec("crm_lead", since=start, until=end):
        rows.append({"kind": "lead", "date": _d(c.get("created_at")), "source_system": "salesforce", "channel": c.get("channel") or "unknown",
                     "ai_engine": c.get("ai_engine"), "page": c.get("landing_page"), "campaign": c.get("campaign"),
                     "converted": 1 if c.get("converted") else 0, "crm_stage": c.get("status")})
    # won deals, attributed
    hs_contacts = {c["_id"]: c for c in rec("crm_contact") if c["_provider"] == "hubspot"}
    sf_leads_by_opp = {c.get("opportunity_id"): c for c in rec("crm_lead") if c.get("opportunity_id")}
    sf_campaigns = {c["_id"]: c.get("name") for c in rec("crm_campaign")}
    currencies = set()
    for dl in rec("crm_deal", since=start, until=end):
        if not dl.get("won") or dl.get("amount") is None:
            continue
        currencies.add(dl.get("currency") or "?")
        att: Dict[str, Any] = {}
        if dl["_provider"] == "hubspot":
            linked = sorted((hs_contacts[i] for i in dl.get("contact_ids") or [] if i in hs_contacts), key=lambda c: c.get("created_at") or "")
            if linked:
                f = linked[0]
                att = {"channel": f.get("channel"), "ai_engine": f.get("ai_engine"), "page": f.get("landing_page"), "campaign": f.get("campaign")}
        else:
            lead = sf_leads_by_opp.get(dl["_id"])
            if lead:
                att = {"channel": lead.get("channel"), "ai_engine": lead.get("ai_engine"), "page": lead.get("landing_page"), "campaign": lead.get("campaign")}
            if not att.get("campaign") and dl.get("campaign_id"):
                att["campaign"] = sf_campaigns.get(dl["campaign_id"]) or dl["campaign_id"]
        rows.append({"kind": "deal_won", "date": _d(dl.get("close_date")), "source_system": dl["_provider"], "channel": att.get("channel") or "unattributed",
                     "ai_engine": att.get("ai_engine"), "page": att.get("page"), "campaign": att.get("campaign"), "amount": dl["amount"],
                     "currency": dl.get("currency"), "crm_stage": dl.get("stage")})
    notes = []
    if len(currencies - {"?"}) > 1:
        notes.append(f"Deals are in several currencies ({', '.join(sorted(currencies - {'?'}))}); amounts are summed as reported, not converted. "
                     "Filter by connected system or compare like with like.")
    if any(c["provider"] == "salesforce" for c in conns):
        notes.append("Salesforce leads carry landing page and AI referrer only when those fields are mapped on the connection.")
    stale = [c for c in conns if c["status"] not in ("OPERATIONAL", "DEGRADED")]
    if stale:
        notes.append(f"{len(stale)} CRM connection(s) are not operational ({', '.join(sorted({c['status'].lower() for c in stale}))}); "
                     "their last synchronised data is used.")
    last = max((c["last_success_at"] for c in synced), default=None)
    return {"status": "MEASURED", "rows": [r for r in rows if r["date"]], "last": last, "notes": notes,
            "reason": None if rows else "No CRM leads or won deals in this period."}


ANALYTICS_DIMS = {"page": "landing_page", "campaign": "campaign", "channel": "channel"}


def analytics_rows(org: str, project_id: str, start: str, end: str, dims: List[str]) -> Dict[str, Any]:
    conns = _connected(org, ("adobe_analytics",))
    if not conns:
        return {"status": "NOT_CONNECTED", "rows": [], "reason": "No analytics platform is connected. Connect Adobe Analytics in the Integrations Center."}
    if not any(c.get("last_success_at") for c in conns):
        return {"status": "NOT_MEASURED", "rows": [], "reason": "Adobe Analytics has not completed a synchronisation yet."}
    wanted = [d for d in dims if d in ANALYTICS_DIMS]
    if len(wanted) > 1:
        return {"status": "NOT_MEASURED", "rows": [], "reason": "Adobe Analytics data is reported by landing page, campaign or channel separately; "
                                                                "group by one of them at a time."}
    dimension = ANALYTICS_DIMS[wanted[0]] if wanted else "total"
    rows = []
    for r in framework.records(org, "analytics_daily", providers=("adobe_analytics",), project_id=project_id, since=start, until=end):
        if r.get("dimension") != dimension:
            continue
        row = {"date": r.get("date"), "source_system": "adobe_analytics", "sessions": r.get("sessions"), "conversions": r.get("conversions"),
               "revenue": r.get("revenue"), "pageviews": r.get("pageviews"), "page": None, "campaign": None, "channel": None}
        if wanted:
            row[wanted[0]] = r.get("value")
        rows.append(row)
    last = max((c["last_success_at"] for c in conns if c.get("last_success_at")), default=None)
    return {"status": "MEASURED", "rows": rows, "last": last, "notes": [],
            "reason": None if rows else "No Adobe Analytics data synchronised for this period."}
