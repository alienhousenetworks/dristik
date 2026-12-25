"""What each plan may use per month, how much of it an organisation has used, and the pre-flight checks.

One "check" is one prompt asked on one AI engine in one location, by prompt tracking or by a scheduled GEO run.
Limits are counted in units; spend is reported but never stops work.
Usage is read from the AI spend ledger (``dp_ai_calls``), so limits and the cost report count the same rows.

An organisation's plan is its latest paid monitoring order from the last 35 days; without one it falls back to
limits for its account plan. System (platform) organisations are not limited. ``ENFORCE_PLAN_LIMITS=false``
turns the checks into reporting only.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_COST_PER_CHECK_USD = float(os.getenv("PLAN_COST_PER_CHECK_USD", "0.02"))
MIN_SAMPLES_FOR_MEASURED_COST = 20
SUBSCRIPTION_DAYS = 35  # a monthly order stays active this long (a few days' grace for renewal)
# Spend reported as monitoring cost. Audits are paid with credits, so they are not in it.
MONITORING_FEATURES = ("ai_visibility", "source_intelligence", "geo_monitoring")


def _limits(projects, prompts, engines, checks, cadence, audits, pages, run_tokens, month_tokens) -> Dict[str, Any]:
    return {
        "max_projects": projects,
        "max_tracked_prompts": prompts,
        "max_engines_per_prompt": engines,
        "max_checks_per_month": checks,
        "fastest_cadence": cadence,
        "included_audits_per_month": audits,
        "max_pages_per_audit": pages,
        "max_workflow_tokens_per_run": run_tokens,
        "max_workflow_tokens_per_month": month_tokens,
    }


# Workflow tokens count input + output of every AI step. A run without a plan (platform organisations) stops at MAX_RUN_TOKENS.
MAX_RUN_TOKENS = 5_000_000

# Sized so that checks x ~$0.02 plus audits stays near 30% of the price. Re-check against the unit-cost report.
MONITORING_LIMITS: Dict[str, Dict[str, Any]] = {
    "monitoring-starter": _limits(1, 10, 2, 250, "weekly", 2, 25, 300_000, 1_000_000),          # $19
    "monthly_pulse": _limits(1, 40, 2, 640, "weekly", 1, 50, 500_000, 2_000_000),             # $49
    "monitoring-growth": _limits(3, 100, 4, 1600, "daily", 4, 200, 1_000_000, 5_000_000),       # $99
    "monitoring-agency": _limits(10, 250, 4, 3000, "daily", 10, 200, 2_000_000, 10_000_000),     # $189
    "monitoring-enterprise": _limits(25, 500, 6, 6000, "daily", 20, 500, 5_000_000, 20_000_000),  # $329
}

# Organisations without a paid monitoring plan. Projects stay as they are today (registry limit).
ACCOUNT_LIMITS: Dict[str, Dict[str, Any]] = {
    "starter": _limits(None, 10, 2, 200, "weekly", 0, 25, 300_000, 1_000_000),
    "professional": _limits(None, 25, 3, 600, "weekly", 0, 100, 500_000, 2_000_000),
    "business": _limits(None, 100, 4, 2000, "daily", 0, 200, 1_000_000, 8_000_000),
    "enterprise": _limits(None, 500, 6, 6000, "daily", 0, 500, 5_000_000, 20_000_000),
}

PLAN_NAMES = {
    "monitoring-starter": "Sentinel Radar", "monthly_pulse": "AI Citation Monitoring", "monitoring-growth": "Intelligence Radar",
    "monitoring-agency": "Agency Multi-Domain Guard", "monitoring-enterprise": "Enterprise Monitoring",
}


class PlanLimitReached(ValueError):
    """A plan limit stops this action. ``code`` is stable for the UI."""

    code = "PLAN_LIMIT_REACHED"

    def __init__(self, message: str, *, limit: str):
        super().__init__(message)
        self.limit = limit


def enforced() -> bool:
    return os.getenv("ENFORCE_PLAN_LIMITS", "true").strip().lower() not in ("0", "false", "no", "off")


# ------------------------------------------------------------------ which plan
def active_plan(org_id: str) -> Dict[str, Any]:
    """{"plan_id", "name", "source": monitoring_order|account_plan|system, "limits": {...} or None (unlimited)}"""
    from app.identity.store import get_store

    org = None
    try:
        org = get_store().get_organization(org_id)
    except Exception:  # noqa: BLE001
        logger.debug("organisation lookup failed for plan limits", exc_info=True)
    if org is not None and int(org["is_system"] or 0):
        return {"plan_id": "system", "name": "Platform", "source": "system", "limits": None}
    try:
        from app.domain.commercial.payments.store import get_payment_store

        pstore = get_payment_store()
        sub = pstore.active_subscription(org_id)
        if sub is not None and sub.plan_id in MONITORING_LIMITS:
            return {
                "plan_id": sub.plan_id,
                "name": PLAN_NAMES.get(sub.plan_id, sub.plan_name),
                "source": "subscription",
                "subscription_id": sub.subscription_id,
                "subscription_status": sub.status,
                "cancel_at_cycle_end": sub.cancel_at_cycle_end,
                "renews_by": float(sub.current_end) if sub.current_end else None,
                "limits": dict(MONITORING_LIMITS[sub.plan_id]),
            }

        cutoff = time.time() - SUBSCRIPTION_DAYS * 86400
        # Paid orders only: abandoned checkouts must not push the active subscription off the list.
        for o in pstore.list_orders(org_id, limit=50, status="paid"):
            if o.plan_id in MONITORING_LIMITS and float(o.created_at or 0) >= cutoff:
                return {"plan_id": o.plan_id, "name": PLAN_NAMES.get(o.plan_id, o.plan_name), "source": "monitoring_order",
                        "renews_by": float(o.created_at) + SUBSCRIPTION_DAYS * 86400, "limits": dict(MONITORING_LIMITS[o.plan_id])}
    except Exception:  # noqa: BLE001 - a payment-store error falls back to the account plan, never to unlimited
        logger.warning("could not read monitoring orders for %s", org_id, exc_info=True)
    plan = (org["plan"] if org is not None else None) or "professional"
    limits = ACCOUNT_LIMITS.get(plan, ACCOUNT_LIMITS["professional"])
    return {"plan_id": plan, "name": f"{plan.title()} account (no monitoring plan)", "source": "account_plan", "limits": dict(limits)}


# ------------------------------------------------------------------ usage
def _ledger_month(org_id: str) -> Dict[str, float]:
    from app.data_platform import ai_ledger, store

    start = ai_ledger._period_start("month")
    marks = ",".join("?" for _ in MONITORING_FEATURES)
    row = store.one(
        "SELECT COALESCE(SUM(CASE WHEN feature='ai_visibility' OR (feature='geo_monitoring' AND source='ai_engine') "
        "THEN requests ELSE 0 END),0) checks, "
        f"COALESCE(SUM(CASE WHEN feature IN ({marks}) THEN cost_usd ELSE 0 END),0) monitoring_usd, "
        "COALESCE(SUM(CASE WHEN feature='workflows' THEN COALESCE(input_tokens,0)+COALESCE(output_tokens,0) ELSE 0 END),0) workflow_tokens, "
        "COALESCE(SUM(cost_usd),0) total_usd FROM dp_ai_calls WHERE org_id=? AND created_at>=?",
        [*MONITORING_FEATURES, org_id, start]) or {}
    return {"checks": float(row.get("checks") or 0), "monitoring_usd": float(row.get("monitoring_usd") or 0),
            "workflow_tokens": int(row.get("workflow_tokens") or 0), "total_usd": float(row.get("total_usd") or 0), "since": start}


def tracked_prompts(org_id: str) -> int:
    from app.ai_visibility import store as av

    with av.connect() as conn:
        row = conn.execute("SELECT COUNT(*) FROM project_prompts WHERE org_id = ? AND is_active = 1 AND enabled = 1", (org_id,)).fetchone()
    return int(row[0] or 0)


def active_projects(org_id: str) -> int:
    from app.workspace.store import get_registry

    return len(get_registry().list_projects(org_id))


_COST_CACHE: Dict[str, Any] = {"at": 0.0, "value": None}


def cost_per_check() -> Dict[str, Any]:
    """p90 cost of one AI-visibility check over the last 30 days, all organisations; the default until there are enough."""
    now = time.time()
    if _COST_CACHE["value"] is not None and now - _COST_CACHE["at"] < 600:
        return _COST_CACHE["value"]
    value: Dict[str, Any] = {"usd": DEFAULT_COST_PER_CHECK_USD, "basis": "default", "samples": 0}
    try:
        from app.data_platform import unit_costs

        row = unit_costs.percentiles_for_calls("ai_visibility", days=30)
        if row["samples"] >= MIN_SAMPLES_FOR_MEASURED_COST and row["p90_usd"] > 0:
            value = {"usd": row["p90_usd"], "basis": "measured_p90_30d", "samples": row["samples"]}
    except Exception:  # noqa: BLE001
        logger.debug("measured cost per check unavailable", exc_info=True)
    _COST_CACHE.update(at=now, value=value)
    return value


def usage(org_id: str) -> Dict[str, Any]:
    plan = active_plan(org_id)
    led = _ledger_month(org_id)
    used = {"projects": active_projects(org_id), "tracked_prompts": tracked_prompts(org_id), "checks_this_month": int(led["checks"]),
            "workflow_tokens_this_month": led["workflow_tokens"],
            "monitoring_llm_usd_this_month": round(led["monitoring_usd"], 4), "all_llm_usd_this_month": round(led["total_usd"], 4)}
    lim = plan["limits"]
    meters: List[Dict[str, Any]] = []
    if lim:
        for key, label, val, cap in (
            ("projects", "Projects", used["projects"], lim["max_projects"]),
            ("tracked_prompts", "Tracked prompts", used["tracked_prompts"], lim["max_tracked_prompts"]),
            ("checks", "AI checks this month", used["checks_this_month"], lim["max_checks_per_month"]),
            ("workflow_tokens", "Workflow AI tokens this month", used["workflow_tokens_this_month"], lim["max_workflow_tokens_per_month"]),
        ):
            if cap is None:
                continue
            pct = (val / cap * 100) if cap else 100.0
            meters.append({"key": key, "label": label, "used": val, "limit": cap, "remaining": max(0, round(cap - val, 4)),
                           "used_pct": round(min(pct, 999), 1), "state": "exceeded" if pct >= 100 else "warning" if pct >= 80 else "ok"})
    return {"plan": {k: v for k, v in plan.items() if k != "limits"}, "limits": lim, "usage": used, "meters": meters,
            "enforced": enforced(), "month_start": led["since"], "cost_per_check": cost_per_check()}


# ------------------------------------------------------------------ pre-flight checks
def max_engines(org_id: str) -> Optional[int]:
    lim = active_plan(org_id)["limits"]
    return lim["max_engines_per_prompt"] if lim and enforced() else None


def citation_allowance(org_id: str, wanted: int) -> Dict[str, Any]:
    """How many of ``wanted`` checks may run now: the plan's monthly check allowance, applied before any call."""
    plan = active_plan(org_id)
    lim = plan["limits"]
    if not lim or not enforced() or wanted <= 0:
        return {"allowed": max(0, wanted), "reason": None}
    led = _ledger_month(org_id)
    checks_left = max(0, int(lim["max_checks_per_month"] - led["checks"]))
    allowed = max(0, min(wanted, checks_left))
    reason = None
    if allowed < wanted:
        reason = (f"{plan['name']} includes {lim['max_checks_per_month']} AI checks a month; {checks_left} left. "
                  f"{wanted - allowed} check(s) were not run.")
    return {"allowed": allowed, "reason": reason}


def workflow_run_tokens(org_id: Optional[str]) -> int:
    """Most tokens one workflow run may use on this organisation's plan."""
    lim = active_plan(org_id)["limits"] if org_id and enforced() else None
    return lim["max_workflow_tokens_per_run"] if lim else MAX_RUN_TOKENS


def check_workflow_tokens(org_id: str, needed: int) -> None:
    """Raise PlanLimitReached when the next AI call does not fit in this month's workflow tokens."""
    plan = active_plan(org_id)
    lim = plan["limits"]
    if not lim or not enforced():
        return
    cap, used = lim["max_workflow_tokens_per_month"], _ledger_month(org_id)["workflow_tokens"]
    if used + needed > cap:
        raise PlanLimitReached(f"{plan['name']} includes {cap:,} workflow AI tokens a month and {used:,} are used. "
                               "Upgrade, or run this again next month.", limit="max_workflow_tokens_per_month")


def check_new_prompts(org_id: str, adding: int = 1) -> None:
    plan = active_plan(org_id)
    lim = plan["limits"]
    if not lim or not enforced():
        return
    have = tracked_prompts(org_id)
    if have + adding > lim["max_tracked_prompts"]:
        raise PlanLimitReached(f"{plan['name']} tracks up to {lim['max_tracked_prompts']} prompts across all projects "
                               f"({have} tracked now). Pause or delete a prompt, or upgrade.", limit="max_tracked_prompts")


def check_new_project(org_id: str) -> None:
    plan = active_plan(org_id)
    lim = plan["limits"]
    if not lim or not enforced() or lim["max_projects"] is None:
        return
    have = active_projects(org_id)
    if have >= lim["max_projects"]:
        raise PlanLimitReached(f"{plan['name']} includes {lim['max_projects']} project(s) and you have {have}. "
                               "Archive one or upgrade.", limit="max_projects")
