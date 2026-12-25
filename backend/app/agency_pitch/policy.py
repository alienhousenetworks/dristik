"""What a pitch workspace may do, and how much: capabilities, quotas, usage and the route allow-list.

Quotas are enforced on the server before any work starts and again while it runs. A pitch can never exceed its
agency's caps, and the agency's caps can never exceed the platform maximums below. API cost is an estimate made
from documented per-call prices (``PITCH_COST_*`` settings), because AI engine adapters do not report their own
billing; usage screens label it as such.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from app.agency_pitch import store

MODES = ("STANDARD", "AGENCY", "PITCH")
CAPABILITIES: Dict[str, Dict[str, Any]] = {
    "ai_visibility": {"label": "AI Visibility", "summary": "Run the prospect's buyer prompts on the selected AI engines and record brand mentions and citations.",
                      "routes": ["ai-visibility", "geo"]},
    "competitor_visibility": {"label": "Competitor Visibility", "summary": "Compare how often competitors are mentioned in the same AI answers.",
                              "routes": ["competitive", "competitors"], "requires": ["ai_visibility"]},
    "seo_audit": {"label": "SEO Audit", "summary": "Crawl-based technical and on-page SEO audit within the page budget.", "routes": ["seo"], "audit": True},
    "geo_audit": {"label": "GEO Audit", "summary": "Site-level AI readiness and observed AI visibility from the audit.", "routes": ["geo", "ai-search"], "audit": True},
    "website_intelligence": {"label": "Website Intelligence", "summary": "Overall, human-experience and search scores from the audit crawl.", "routes": [], "audit": True},
    "citation_opportunities": {"label": "Citation Opportunities", "summary": "Third-party sites AI answers cite instead of the prospect (no paid backlink data).",
                               "routes": ["pr"]},
    "ai_readiness": {"label": "AI Readiness", "summary": "Reproducible per-page AI readiness grades within the page budget.", "routes": ["readiness"]},
    "content_opportunities": {"label": "Content Opportunities", "summary": "Prompts where competitors are cited and the prospect is absent, as content to create.",
                              "routes": ["content"], "requires": ["ai_visibility"]},
}
ALWAYS_READABLE = {"", "competitors", "brand", "domains", "markets", "dashboard", "history"}

# platform maximums for any pitch; agencies set their own caps at or below these
PLATFORM_MAX = {"max_prompts": 100, "max_engines": 9, "max_pages": 200, "crawl_budget": 1000, "max_reports": 20, "max_concurrent_jobs": 3,
                "max_ai_answers": 5000, "retention_days": 90, "duration_days": 7}
DEFAULT_CAPS = {"max_prompts": 25, "max_engines": 4, "max_pages": 50, "crawl_budget": 250, "max_reports": 5, "max_concurrent_jobs": 2,
                "max_ai_answers": 750, "retention_days": 30, "max_active_pitches": 10}
QUOTA_KEYS = ("max_prompts", "max_engines", "max_pages", "crawl_budget", "max_reports", "max_concurrent_jobs", "max_ai_answers", "retention_days")
QUOTA_LABELS = {"max_prompts": "Prompts", "max_engines": "AI engines", "max_pages": "Pages per analysis", "crawl_budget": "Crawl budget (pages)",
                "max_reports": "Reports", "max_concurrent_jobs": "Concurrent jobs", "max_ai_answers": "AI answers (all runs)",
                "retention_days": "Data retention after expiry (days)"}
DURATION_DAYS = 7


def cost_per_answer() -> float:
    return float(os.getenv("PITCH_COST_PER_AI_ANSWER_USD", "0.02"))


def cost_per_page() -> float:
    return float(os.getenv("PITCH_COST_PER_AUDIT_PAGE_USD", "0.01"))


class QuotaError(Exception):
    pass


def agency(org: str) -> Dict[str, Any]:
    a = store.one("SELECT * FROM ap_agencies WHERE org_id=?", (org,))
    if not a:
        return {"org_id": org, "mode": "STANDARD", "caps": dict(DEFAULT_CAPS), "branding": {}, "updated_at": None, "updated_by": None}
    a["caps"] = {k: (a.get("caps") or {}).get(k, v) for k, v in DEFAULT_CAPS.items()}  # drops limits that no longer exist
    return a


def validate_caps(caps: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(DEFAULT_CAPS)
    for k, v in (caps or {}).items():
        if k not in DEFAULT_CAPS:
            raise QuotaError(f"Unknown limit: {k}.")
        try:
            num = int(v)
        except (TypeError, ValueError):
            raise QuotaError(f"{k} must be a number.")
        top = PLATFORM_MAX.get(k, 50)
        if num < 1 or num > top:
            raise QuotaError(f"{QUOTA_LABELS.get(k, k)} must be between 1 and {top}.")
        out[k] = num
    return out


def validate_quotas(requested: Dict[str, Any], caps: Dict[str, Any]) -> Dict[str, Any]:
    out = {}
    for k in QUOTA_KEYS:
        v = requested.get(k, caps[k])
        try:
            num = int(v)
        except (TypeError, ValueError):
            raise QuotaError(f"{QUOTA_LABELS[k]} must be a number.")
        if num <= 0:
            raise QuotaError(f"{QUOTA_LABELS[k]} must be greater than zero.")
        if num > caps[k]:
            raise QuotaError(f"{QUOTA_LABELS[k]} cannot exceed your agency limit of {caps[k]}.")
        out[k] = num
    if out["max_pages"] > out["crawl_budget"]:
        raise QuotaError("Pages per analysis cannot exceed the crawl budget.")
    return out


def usage(pitch: Dict[str, Any]) -> Dict[str, Any]:
    pid = pitch["pitch_id"]
    rows = store.select("SELECT kind, SUM(units) u, SUM(cost_usd) c FROM ap_usage WHERE pitch_id=? GROUP BY kind", (pid,))
    by = {r["kind"]: {"units": int(r["u"] or 0), "cost_usd": round(float(r["c"] or 0), 4)} for r in rows}
    running = store.one("SELECT COUNT(*) n FROM ap_jobs WHERE pitch_id=? AND status IN ('queued','running')", (pid,))
    reports = store.one("SELECT COUNT(*) n FROM ap_reports WHERE pitch_id=?", (pid,))
    q = {**DEFAULT_CAPS, **pitch["quotas"]}  # pitches made before a limit existed get its default
    used = {"max_prompts": len(pitch.get("prompts") or []), "max_engines": len(pitch.get("engines") or []),
            "crawl_budget": by.get("pages", {}).get("units", 0), "max_reports": int(reports["n"]), "max_concurrent_jobs": int(running["n"]),
            "max_ai_answers": by.get("ai_answers", {}).get("units", 0), "ai_answers": by.get("ai_answers", {}).get("units", 0),
            "cost_usd": round(sum(v["cost_usd"] for v in by.values()), 4)}
    rows_out = []
    for k in QUOTA_KEYS:
        if k in ("max_pages", "retention_days"):
            rows_out.append({"key": k, "label": QUOTA_LABELS[k], "limit": q[k], "used": None, "kind": "setting"})
            continue
        lim, u = q[k], used[k]
        rows_out.append({"key": k, "label": QUOTA_LABELS[k], "limit": lim, "used": u, "kind": "consumable",
                         "pct": round(u / lim * 100, 1) if lim else None})
    return {"quotas": rows_out, "used": used, "by_kind": by,
            "cost_note": f"Estimated at ${cost_per_answer():.3f} per AI answer and ${cost_per_page():.3f} per audited page "
                         "(PITCH_COST_* settings); AI engine adapters do not report provider billing."}


def check(pitch: Dict[str, Any], *, prompts: int = 0, answers: int = 0, pages: int = 0, report: bool = False, job: bool = True) -> float:
    """Raise QuotaError if this work would exceed a quota; return its estimated cost."""
    if pitch["status"] != "ACTIVE":
        raise QuotaError(f"This pitch workspace is {pitch['status'].lower()}; no further work can run.")
    u = usage(pitch)["used"]
    q = {**DEFAULT_CAPS, **pitch["quotas"]}
    if prompts and prompts > q["max_prompts"]:
        raise QuotaError(f"{prompts} prompts exceed the limit of {q['max_prompts']}.")
    if pages and pages > q["max_pages"]:
        raise QuotaError(f"{pages} pages exceed the per-analysis limit of {q['max_pages']}.")
    if pages and u["crawl_budget"] + pages > q["crawl_budget"]:
        raise QuotaError(f"The crawl budget has {max(0, q['crawl_budget'] - u['crawl_budget'])} pages left; {pages} were requested.")
    if report and u["max_reports"] >= q["max_reports"]:
        raise QuotaError(f"The report limit of {q['max_reports']} is reached.")
    if job and u["max_concurrent_jobs"] >= q["max_concurrent_jobs"]:
        raise QuotaError(f"{q['max_concurrent_jobs']} job(s) are already running; wait for one to finish.")
    if answers and u["max_ai_answers"] + answers > q["max_ai_answers"]:
        raise QuotaError(f"This pitch has {max(0, q['max_ai_answers'] - u['max_ai_answers'])} of {q['max_ai_answers']} AI answers left; {answers} were requested.")
    cost = round(answers * cost_per_answer() + pages * cost_per_page(), 4)
    return cost


def record(pitch: Dict[str, Any], kind: str, units: int, cost: float, job_id: Optional[str], basis: str = "estimate") -> None:
    if units <= 0 and cost <= 0:
        return
    store.insert("ap_usage", {"usage_id": store.new_id("use"), "pitch_id": pitch["pitch_id"], "org_id": pitch["org_id"], "kind": kind,
                              "units": int(units), "cost_usd": float(cost), "cost_basis": basis, "job_id": job_id, "at": store.now()})


def allowed_segments(capabilities: List[str]) -> set:
    segs = set(ALWAYS_READABLE)
    for c in capabilities:
        segs.update(CAPABILITIES.get(c, {}).get("routes", []))
    return segs


def public_catalog() -> Dict[str, Any]:
    return {"capabilities": [{"key": k, "label": v["label"], "summary": v["summary"], "requires": v.get("requires", []), "uses_audit": bool(v.get("audit"))}
                             for k, v in CAPABILITIES.items()],
            "quota_labels": QUOTA_LABELS, "platform_max": PLATFORM_MAX, "default_caps": DEFAULT_CAPS, "duration_days": DURATION_DAYS,
            "cost_per_answer_usd": cost_per_answer(), "cost_per_page_usd": cost_per_page()}
