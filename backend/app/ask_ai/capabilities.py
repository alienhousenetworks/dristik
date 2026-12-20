"""Subscription-, permission-, credit-, and integration-aware capability evaluator for Ask AI.

Single read-through layer over Dristik's existing sources of truth:
- app.domain.commercial.tiers (audit tiers, feature flags, credit quotes)
- app.identity.store (org plan, credit balance, ledger)
- app.api.routes.integrations.hub / connector store (connected OAuth/API integrations)
- app.workspace.store (project configuration)

Never hardcodes subscription balances, feature availability, or credit costs.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from app.domain.commercial.tiers import (
    AuditTierId,
    estimate_audit_quote,
    get_tier_spec,
    list_serialized_tiers,
)

logger = logging.getLogger("dristik.ask_ai.capabilities")

# Explicit availability states required by Ask AI spec §3.2
AVAILABLE = "AVAILABLE"
AVAILABLE_WITH_LIMITATIONS = "AVAILABLE_WITH_LIMITATIONS"
UPGRADE_REQUIRED = "UPGRADE_REQUIRED"
INTEGRATION_REQUIRED = "INTEGRATION_REQUIRED"
PERMISSION_REQUIRED = "PERMISSION_REQUIRED"
INSUFFICIENT_CREDITS = "INSUFFICIENT_CREDITS"
CONFIGURATION_REQUIRED = "CONFIGURATION_REQUIRED"
TEMPORARILY_UNAVAILABLE = "TEMPORARILY_UNAVAILABLE"
NOT_IMPLEMENTED = "NOT_IMPLEMENTED"

_PLAN_RANK: Dict[str, int] = {
    "basic": 0,
    "free": 0,
    "starter": 1,
    "growth": 2,
    "professional": 2,
    "pro": 2,
    "premium": 3,
    "enterprise": 4,
}


def _org_plan_and_credits(org_id: str) -> Tuple[str, int]:
    """Read authoritative org plan and credit balance from identity store."""
    try:
        from app.identity.store import get_store

        st = get_store()
        row = st.get_organization(org_id)
        plan = str(row["plan"] or "basic").lower() if row and "plan" in row.keys() else "basic"
        credits = int(st.get_credit_balance(org_id))
        return plan, credits
    except Exception as exc:
        logger.debug("Could not read org wallet for %s: %s", org_id, exc)
        return "basic", 0


def _connected_integrations(org_id: str) -> Dict[str, Dict[str, Any]]:
    """Read real integration connection statuses for an org without exposing secrets."""
    statuses: Dict[str, Dict[str, Any]] = {}
    try:
        from app.connectors.store import get_connector_store

        store = get_connector_store()
        rows = store.list_integrations(org_id) if hasattr(store, "list_integrations") else []
        for r in rows or []:
            item = dict(r) if not isinstance(r, dict) else r
            provider = str(item.get("provider") or item.get("connector_type") or "").strip().lower()
            if not provider:
                continue
            state = str(item.get("status") or "").strip().lower()
            statuses[provider] = {
                "provider": provider,
                "status": "connected" if state in ("connected", "active", "verified") else (state or "not_connected"),
                "connected": state in ("connected", "active", "verified"),
                "label": item.get("display_name") or provider.replace("_", " ").title(),
                "oauth_start_path": f"/api/v1/integrations/hub/oauth/{provider}/start",
            }
    except Exception as exc:
        logger.debug("Connector store unavailable for %s: %s", org_id, exc)
    return statuses


def _integration_connected(conns: Dict[str, Dict[str, Any]], key: str) -> bool:
    norm = key.lower()
    for provider, info in conns.items():
        if norm in provider and info.get("connected"):
            return True
    return False


def _user_has_permission(user: Any, permission: str) -> bool:
    if not permission:
        return True
    if user is None:
        return False
    role = str(getattr(user, "role", "") or "").lower()
    if role in ("owner", "admin", "system_admin") or getattr(user, "is_system_admin", False):
        return True
    try:
        from app.identity.authorizer import Authorizer

        return bool(Authorizer.has_permission(user, permission))
    except Exception:
        return role in ("owner", "admin", "editor", "analyst", "member")


def _tier_min_rank(tier_id: str) -> int:
    return _PLAN_RANK.get((tier_id or "basic").lower(), 0)


def _quote_credits(tier_id: str, pages: int = 10, audit_depth: str = "light") -> int:
    try:
        quote = estimate_audit_quote(tier_id, pages, audit_depth=audit_depth)
        return int(quote.get("required_credits") or quote.get("credits") or 0)
    except Exception:
        return 0


def evaluate_capabilities(
    org_id: str,
    project_id: Optional[str],
    user: Any,
    *,
    requested_pages: int = 10,
) -> Dict[str, Any]:
    """Evaluate every Ask AI executable capability against real org entitlements & state."""
    plan, available_credits = _org_plan_and_credits(org_id)
    plan_rank = _tier_min_rank(plan)
    conns = _connected_integrations(org_id)
    has_project = bool(project_id)

    has_gsc = _integration_connected(conns, "search_console") or _integration_connected(conns, "gsc")
    has_ga4 = _integration_connected(conns, "ga4") or _integration_connected(conns, "analytics")
    has_keyword = _integration_connected(conns, "dataforseo") or _integration_connected(conns, "keyword")

    # Build dynamic audit tier options straight from tiers.py (never hardcoded)
    audit_options: List[Dict[str, Any]] = []
    for tier in list_serialized_tiers():
        tid = str(tier.get("id") or "basic")
        tier_rank = _tier_min_rank(tid)
        est = _quote_credits(tid, pages=min(requested_pages, int((tier.get("features") or {}).get("max_pages") or 25)))
        can_create = _user_has_permission(user, "audit:create")
        if not has_project:
            state = CONFIGURATION_REQUIRED
            reason = "Select or create a project first."
        elif not can_create:
            state = PERMISSION_REQUIRED
            reason = "Your role does not have permission to start audits."
        elif tid == AuditTierId.ENTERPRISE.value and plan_rank < _tier_min_rank("enterprise"):
            state = UPGRADE_REQUIRED
            reason = f"Requires Enterprise plan (current plan: {plan})."
        elif est > available_credits:
            state = INSUFFICIENT_CREDITS
            reason = f"Requires {est} credits; {available_credits} available."
        else:
            state = AVAILABLE
            reason = ""
        audit_options.append({
            "id": f"audit_tier:{tid}",
            "tier_id": tid,
            "name": tier.get("name") or tid.title(),
            "tagline": tier.get("tagline") or "",
            "availability": state,
            "plan_eligible": not (tid == AuditTierId.ENTERPRISE.value and plan_rank < _tier_min_rank("enterprise")),
            "permission_granted": can_create,
            "credits": {
                "available": available_credits,
                "estimated_required": est,
                "remaining_after": max(0, available_credits - est),
            },
            "execution_ready": state == AVAILABLE,
            "reason": reason,
            "max_pages": (tier.get("features") or {}).get("max_pages"),
            "highlights": (tier.get("highlights") or [])[:4],
        })

    def _cap(
        cap_id: str,
        name: str,
        category: str,
        description: str,
        *,
        permission: str = "audit:read",
        est_credits: int = 0,
        required_integrations: Optional[List[str]] = None,
        optional_integrations: Optional[List[str]] = None,
        min_plan: str = "basic",
        implemented: bool = True,
        requires_project: bool = True,
    ) -> Dict[str, Any]:
        req_int = required_integrations or []
        opt_int = optional_integrations or []
        missing_req = [i for i in req_int if not _integration_connected(conns, i)]
        missing_opt = [i for i in opt_int if not _integration_connected(conns, i)]
        perm_ok = _user_has_permission(user, permission)
        plan_ok = plan_rank >= _tier_min_rank(min_plan)

        if not implemented:
            avail = NOT_IMPLEMENTED
            reason = "This capability is not yet implemented."
        elif requires_project and not has_project:
            avail = CONFIGURATION_REQUIRED
            reason = "Select or create a project to use this capability."
        elif not perm_ok:
            avail = PERMISSION_REQUIRED
            reason = f"Requires '{permission}' permission."
        elif not plan_ok:
            avail = UPGRADE_REQUIRED
            reason = f"Requires {min_plan.title()} plan or higher (current: {plan})."
        elif est_credits > available_credits:
            avail = INSUFFICIENT_CREDITS
            reason = f"Requires {est_credits} credits; {available_credits} available."
        elif missing_req:
            avail = INTEGRATION_REQUIRED
            reason = f"Connect required integration(s): {', '.join(missing_req)}."
        elif missing_opt:
            avail = AVAILABLE_WITH_LIMITATIONS
            reason = f"Runs with available audit data; connect {', '.join(missing_opt)} for live external telemetry."
        else:
            avail = AVAILABLE
            reason = ""

        return {
            "capability": cap_id,
            "name": name,
            "category": category,
            "description": description,
            "availability": avail,
            "plan_eligible": plan_ok,
            "permission_granted": perm_ok,
            "credits": {
                "available": available_credits,
                "estimated_required": est_credits,
                "remaining_after": max(0, available_credits - est_credits),
            },
            "integrations": {
                "required": req_int,
                "optional": opt_int,
                "missing": missing_req,
                "missing_optional": missing_opt,
            },
            "execution_ready": avail in (AVAILABLE, AVAILABLE_WITH_LIMITATIONS),
            "reason": reason,
        }

    default_tier_spec = get_tier_spec(plan if plan in _PLAN_RANK else "basic")
    basic_audit_est = _quote_credits(default_tier_spec.id, pages=min(requested_pages, default_tier_spec.features.max_pages))

    capabilities = {
        "website_audit": _cap(
            "website_audit", "Website Audit", "audit",
            "Run a quick or full crawl across SEO, GEO, AEO, and CRO with evidence certification.",
            permission="audit:create", est_credits=basic_audit_est,
        ),
        "seo_analysis": _cap(
            "seo_analysis", "SEO Analysis", "analysis",
            "Investigate technical SEO, indexability, metadata, canonicals, and rankings.",
            optional_integrations=["google_search_console"],
        ),
        "geo_analysis": _cap(
            "geo_analysis", "GEO & AI Visibility", "analysis",
            "Assess brand entity consistency, AI crawler access, and generative citations.",
        ),
        "aeo_analysis": _cap(
            "aeo_analysis", "AEO Answerability", "analysis",
            "Evaluate direct-answer structure, extractability, and factual grounding.",
        ),
        "cro_analysis": _cap(
            "cro_analysis", "CRO & Conversion", "analysis",
            "Analyze conversion friction, CTAs, messaging clarity, and landing pages.",
            optional_integrations=["ga4"],
        ),
        "competitor_analysis": _cap(
            "competitor_analysis", "Competitor Analysis", "analysis",
            "Compare domain performance, keyword gaps, and positioning against rivals.",
        ),
        "keyword_research": _cap(
            "keyword_research", "Keyword Research", "research",
            "Discover high-value search queries and monthly volume data.",
            optional_integrations=["dataforseo"],
        ),
        "report_generation": _cap(
            "report_generation", "Report Generation", "report",
            "Create executive summaries, interactive dashboards, roadmaps, and PDFs.",
        ),
        "audit_comparison": _cap(
            "audit_comparison", "Audit Comparison", "analysis",
            "Compare two completed audits to separate fixed, unresolved, and new findings.",
        ),
        "organic_traffic_investigation": _cap(
            "organic_traffic_investigation", "Organic Traffic Investigation", "investigation",
            "Diagnose traffic changes using audit history and Search Console / GA4 telemetry.",
            optional_integrations=["google_search_console", "ga4"],
        ),
        "remediation_planning": _cap(
            "remediation_planning", "Remediation Planning", "remediation",
            "Prioritize P0–P3 fixes and build a 30/60/90-day implementation roadmap.",
            permission="audit:read",
        ),
    }

    integration_cards = [
        {
            "provider": "google_search_console",
            "name": "Google Search Console",
            "connected": has_gsc,
            "required": False,
            "description": "Unlocks real clicks, impressions, CTR, and query-level ranking history.",
            "permissions": ["Search Analytics (read-only)"],
            "connect_url": "/api/v1/integrations/hub/oauth/google_search_console/start",
            "settings_path": "/integrations",
        },
        {
            "provider": "ga4",
            "name": "Google Analytics 4",
            "connected": has_ga4,
            "required": False,
            "description": "Unlocks organic sessions, landing page conversions, and AI referral traffic.",
            "permissions": ["Analytics Data API (read-only)"],
            "connect_url": "/api/v1/integrations/hub/oauth/ga4/start",
            "settings_path": "/integrations",
        },
        {
            "provider": "dataforseo",
            "name": "DataForSEO (Keywords & SERP)",
            "connected": has_keyword,
            "required": False,
            "description": "Unlocks live keyword search volume, rank tracking, and competitor SERP gaps.",
            "permissions": ["API credentials via Integrations Hub"],
            "connect_url": "/integrations",
            "settings_path": "/integrations",
        },
    ]

    return {
        "org_id": org_id,
        "project_id": project_id,
        "plan": plan,
        "available_credits": available_credits,
        "capabilities": capabilities,
        "audit_options": audit_options,
        "integrations": integration_cards,
    }
