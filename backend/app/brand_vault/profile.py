"""Brand profile: fields, validation, draft/approve, and sync of the approved version.

Competitors and geographic markets stay in the project registry (they drive tracking); the profile
records them as they were when the version was approved, so consumers see one consistent snapshot.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from app.brand_vault import store

TEXT_FIELDS = {  # field -> max length
    "brand_name": 120, "legal_name": 200, "website": 300, "industry": 80, "official_description": 2000,
    "brand_positioning": 1500, "brand_tone": 500, "writing_guidelines": 4000,
}
LIST_FIELDS = {  # field -> (max items, max item length)
    "aliases": (20, 120), "products": (100, 200), "services": (100, 200), "target_customers": (30, 200),
    "differentiators": (30, 300), "approved_terminology": (200, 120), "forbidden_terminology": (200, 120),
    "compliance_restrictions": (50, 500), "official_domains": (30, 253), "official_social_profiles": (30, 300),
}
ICP_KEYS = ("name", "description", "company_size", "industries", "pain_points", "buying_triggers")
FIELDS = list(TEXT_FIELDS) + list(LIST_FIELDS) + ["ideal_customer_profiles", "competitors", "geographic_markets"]
_DOMAIN = re.compile(r"^(?=.{3,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def _host(v: str) -> str:
    v = (v or "").strip().lower()
    v = re.sub(r"^https?://", "", v).split("/")[0].split(":")[0]
    return v[4:] if v.startswith("www.") else v


def validate(data: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    unknown = set(data) - set(FIELDS)
    if unknown:
        raise ValueError(f"Unknown profile field(s): {', '.join(sorted(unknown))}.")
    for k, n in TEXT_FIELDS.items():
        v = " ".join(str(data.get(k) or "").split()) if k != "writing_guidelines" else str(data.get(k) or "").strip()
        if len(v) > n:
            raise ValueError(f"{k} is longer than {n} characters.")
        out[k] = v
    for k, (n, m) in LIST_FIELDS.items():
        items = []
        for x in data.get(k) or []:
            x = " ".join(str(x).split())
            if not x:
                continue
            if len(x) > m:
                raise ValueError(f"An item in {k} is longer than {m} characters.")
            if x.lower() not in {i.lower() for i in items}:
                items.append(x)
        if len(items) > n:
            raise ValueError(f"{k} has more than {n} items.")
        out[k] = items
    out["official_domains"] = [_host(d) for d in out["official_domains"]]
    bad = [d for d in out["official_domains"] if not _DOMAIN.match(d)]
    if bad:
        raise ValueError(f"Not a domain: {', '.join(bad)}.")
    clash = {t.lower() for t in out["approved_terminology"]} & {t.lower() for t in out["forbidden_terminology"]}
    if clash:
        raise ValueError(f"A term cannot be both approved and forbidden: {', '.join(sorted(clash))}.")
    icps = []
    for icp in (data.get("ideal_customer_profiles") or [])[:20]:
        if not isinstance(icp, dict) or not str(icp.get("name") or "").strip():
            raise ValueError("Each ideal customer profile needs a name.")
        icps.append({k: ([str(x).strip()[:200] for x in icp[k][:30] if str(x).strip()] if isinstance(icp.get(k), list)
                         else str(icp.get(k) or "").strip()[:1000]) for k in ICP_KEYS})
    out["ideal_customer_profiles"] = icps
    if not out["brand_name"]:
        raise ValueError("brand_name is required.")
    return out


def defaults_from_project(project: Dict[str, Any]) -> Dict[str, Any]:
    """Starting values for a project with no profile yet: what the registry already knows."""
    b = project.get("brand") or {}
    return {
        **{k: "" for k in TEXT_FIELDS}, **{k: [] for k in LIST_FIELDS}, "ideal_customer_profiles": [],
        "brand_name": b.get("brand_name") or project.get("name") or "", "aliases": b.get("aliases") or [],
        "industry": b.get("industry") or "", "official_description": b.get("description") or "",
        "services": b.get("focus_areas") or [], "website": f"https://{project.get('primary_domain')}" if project.get(
            "primary_domain") else "",
        "official_domains": [d["hostname"] for d in project.get("domains") or []] or (
            [project["primary_domain"]] if project.get("primary_domain") else []),
    }


def _snapshot(project: Dict[str, Any]) -> Dict[str, Any]:
    return {"competitors": [{"name": c.get("name") or c.get("hostname"), "domain": c.get("hostname")}
                            for c in project.get("competitors") or []],
            "geographic_markets": [{k: m.get(k) for k in ("country", "language", "device")} for m in project.get("markets") or []]}


def view(org_id: str, project: Dict[str, Any]) -> Dict[str, Any]:
    versions = store.profile_versions(org_id, project["project_id"])
    approved = next((v for v in versions if v["status"] == "approved"), None)
    draft = next((v for v in versions if v["status"] == "draft"), None)
    return {"approved": approved, "draft": draft, "defaults": None if versions else defaults_from_project(project),
            "registry": _snapshot(project), "fields": FIELDS,
            "history": [{k: v[k] for k in ("version", "status", "note", "created_by", "created_at", "approved_by",
                                            "approved_at")} for v in versions]}


def save_draft(org_id: str, project: Dict[str, Any], data: Dict[str, Any], actor: str, note: str = "") -> Dict[str, Any]:
    clean = validate({k: v for k, v in data.items() if k not in ("competitors", "geographic_markets")})
    return store.save_profile_draft(org_id, project["project_id"], {**clean, **_snapshot(project)}, actor, note)


def approve(org_id: str, project: Dict[str, Any], version: int, actor: str) -> Dict[str, Any]:
    from app.workspace.store import get_registry

    ver = next((v for v in store.profile_versions(org_id, project["project_id"]) if v["version"] == version), None)
    if ver is None:
        raise KeyError(version)
    data = {**ver["data"], **_snapshot(project)}  # competitors/markets as they are at approval time
    approved = store.approve_profile(org_id, project["project_id"], version, actor)
    with store.connect() as c:
        c.execute("UPDATE brand_profile_versions SET data_json = ? WHERE org_id = ? AND project_id = ? AND version = ?",
                  (json.dumps(data), org_id, project["project_id"], version))
    # Existing consumers read the registry brand record: keep it equal to the approved profile.
    get_registry().set_brand(org_id, project["project_id"], brand_name=data["brand_name"], aliases=data["aliases"][:10],
                             description=data["official_description"][:1000], industry=data["industry"][:80],
                             focus_areas=(data["services"] + data["products"])[:12], actor=actor)
    return {**approved, "data": data}


def approved_data(org_id: str, project_id: str) -> Optional[Dict[str, Any]]:
    p = store.approved_profile(org_id, project_id)
    return {**p["data"], "_version": p["version"]} if p else None


def brand_terms(org_id: str, project: Dict[str, Any]) -> List[str]:
    p = approved_data(org_id, project["project_id"]) or defaults_from_project(project)
    return [t for t in [p.get("brand_name"), p.get("legal_name"), *(p.get("aliases") or [])] if t]
