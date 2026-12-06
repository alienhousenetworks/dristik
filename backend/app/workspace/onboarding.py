"""Project setup checklist derived from actual state.

No step can be marked done by hand. Each step reads a stored record (registry row, verified
connection, completed audit) and reports the evidence it found:

1. domain          - project exists with a primary domain
2. brand           - brand profile saved
3. focus           - focus areas chosen (what the business sells / wants to be found for)
4. competitors     - at least one competitor registered
5. market          - a default market is configured (always true after creation, shown for review)
6. search_console  - Search Console connected and verified
7. analytics       - Google Analytics 4 connected and verified
8. first_audit     - a completed audit exists for the primary domain

Steps 1-4 are the guided "core setup"; 6-8 are "data connections".
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.workspace.connections import latest_audit_for_host, provider_connection

CORE_STEPS = ("domain", "brand", "focus", "competitors")


def _step(key: str, label: str, done: bool, evidence: str, *, group: str, action: Dict[str, Any] | None = None,
          state: str | None = None) -> Dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "group": group,
        "state": state or ("DONE" if done else "TODO"),
        "done": done,
        "evidence": evidence,
        "action": None if done else action,
    }


def onboarding_status(org_id: str, project: Dict[str, Any]) -> Dict[str, Any]:
    pid = project["project_id"]
    host = project["primary_domain"]
    brand = project.get("brand") or {}
    competitors = project.get("competitors") or []
    markets = project.get("markets") or []
    default_market = next((m for m in markets if m.get("is_default")), None)

    steps: List[Dict[str, Any]] = [
        _step("domain", "Add your domain", True, f"Project tracks {host}.", group="core"),
        _step(
            "brand", "Brand profile", bool(brand.get("brand_name")),
            f"Brand '{brand['brand_name']}' with {len(brand.get('aliases') or [])} alias(es)." if brand.get("brand_name")
            else "No brand name saved. AI answers are matched against your brand name and aliases.",
            group="core", action={"type": "edit_brand", "project_id": pid},
        ),
        _step(
            "focus", "Focus areas", bool(brand.get("focus_areas")),
            f"{len(brand.get('focus_areas') or [])} focus area(s) saved." if brand.get("focus_areas")
            else "No focus areas. They seed prompt research and keyword discovery.",
            group="core", action={"type": "edit_brand", "project_id": pid},
        ),
        _step(
            "competitors", "Competitors", bool(competitors),
            f"{len(competitors)} competitor(s): " + ", ".join(c["hostname"] for c in competitors[:4]) if competitors
            else "No competitors. Choice Share, keyword gap and citation gap need at least one.",
            group="core", action={"type": "edit_competitors", "project_id": pid},
        ),
        _step(
            "market", "Market", default_market is not None,
            (f"Default market {default_market['country']} / {default_market['language']} / {default_market['device']}."
             if default_market else "No default market."),
            group="core", action={"type": "edit_markets", "project_id": pid},
        ),
    ]

    for key, provider, label in (
        ("search_console", "google_search_console", "Connect Google Search Console"),
        ("analytics", "google_analytics_4", "Connect Google Analytics 4"),
    ):
        conn = provider_connection(org_id, provider)
        if conn["ready"]:
            evidence = f"{conn['label']} verified" + (f" (property {conn['property_id']})." if conn.get("property_id") else ".")
            steps.append(_step(key, label, True, evidence, group="data"))
        elif conn["linked"]:
            steps.append(_step(key, label, False,
                               f"{conn['label']} is {conn['status'].lower().replace('_', ' ')} but not verified yet.",
                               group="data", state="IN_PROGRESS",
                               action={"type": "verify_connection", "provider": provider,
                                       "integration_id": conn["integration_id"]}))
        else:
            steps.append(_step(key, label, False, f"{conn['label']}: {conn['status'].lower().replace('_', ' ')}.",
                               group="data", action={"type": "connect", "provider": provider}))

    audit = latest_audit_for_host(org_id, host)
    completed = latest_audit_for_host(org_id, host, completed_only=True)
    if completed:
        steps.append(_step("first_audit", "Run your first audit", True,
                           f"Audit {completed['analysis_id']} completed {completed.get('completed_at') or ''}".strip() + ".",
                           group="data"))
    elif audit:
        steps.append(_step("first_audit", "Run your first audit", False,
                           f"Audit {audit['analysis_id']} is {audit.get('status')}.", group="data",
                           state="IN_PROGRESS", action={"type": "open_audit", "analysis_id": audit["analysis_id"]}))
    else:
        steps.append(_step("first_audit", "Run your first audit", False, f"No audit has run for {host} yet.",
                           group="data", action={"type": "start_audit", "url": f"https://{host}"}))

    done = sum(1 for s in steps if s["done"])
    core_done = sum(1 for s in steps if s["key"] in CORE_STEPS and s["done"])
    next_step = next((s for s in steps if not s["done"]), None)
    return {
        "project_id": pid,
        "steps": steps,
        "completed": done,
        "total": len(steps),
        "percent": round(100.0 * done / len(steps), 1),
        "core_setup_complete": core_done == len(CORE_STEPS),
        "next_step": next_step["key"] if next_step else None,
    }
