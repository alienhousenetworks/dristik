"""Real cost per unit, from the AI spend ledger: what one check, one audit and one project cost us.

Units:
- one AI-visibility check = one ledger call with feature ``ai_visibility`` (a prompt on one engine in one location);
- one audit, workflow or scheduled GEO run = all calls sharing an ``execution_id``;
- one project-month = the cost attributed to a project over the period, scaled to 30 days.
Only priced calls count towards percentiles; unpriced calls are reported separately so the gap is visible.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.data_platform import store

MAX_ROWS = 200_000


def _since(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


def _pct(values: List[float], q: float) -> float:
    if not values:
        return 0.0
    v = sorted(values)
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 6)


def _stats(values: List[float]) -> Dict[str, Any]:
    return {"samples": len(values), "p50_usd": _pct(values, 0.5), "p90_usd": _pct(values, 0.9),
            "mean_usd": round(sum(values) / len(values), 6) if values else 0.0, "max_usd": round(max(values), 6) if values else 0.0,
            "total_usd": round(sum(values), 4)}


def _where(org: Optional[str], days: int, extra: str = "") -> tuple:
    w, a = "created_at>=?", [_since(days)]
    if org:
        w += " AND org_id=?"
        a.append(org)
    return (w + extra, a)


def percentiles_for_calls(feature: str, *, days: int = 30, org: Optional[str] = None) -> Dict[str, Any]:
    w, a = _where(org, days, " AND feature=? AND cost_usd IS NOT NULL AND status!='error'")
    rows = store.select(f"SELECT cost_usd FROM dp_ai_calls WHERE {w} LIMIT {MAX_ROWS}", [*a, feature])
    return _stats([float(r["cost_usd"]) for r in rows])


def report(org: Optional[str] = None, days: int = 30) -> Dict[str, Any]:
    """Per-call, per-execution and per-project cost. ``org=None`` covers every organisation (staff only)."""
    from app.data_platform.ai_ledger import FEATURES

    w, a = _where(org, days)
    calls = store.select(f"SELECT org_id, project_id, feature, execution_id, provider, model, cost_usd, cost_basis, status "
                         f"FROM dp_ai_calls WHERE {w} LIMIT {MAX_ROWS}", a)
    per_call: Dict[str, List[float]] = {}
    per_engine: Dict[str, List[float]] = {}
    per_exec: Dict[tuple, float] = {}
    per_project: Dict[tuple, float] = {}
    unpriced: Dict[str, int] = {}
    for c in calls:
        feat = c["feature"] or "unattributed"
        if c["cost_usd"] is None:
            unpriced[feat] = unpriced.get(feat, 0) + 1
            continue
        cost = float(c["cost_usd"])
        if c["status"] != "error":
            per_call.setdefault(feat, []).append(cost)
            if feat == "ai_visibility":
                per_engine.setdefault(f"{c['provider'] or '?'} / {c['model'] or '?'}", []).append(cost)
        if c["execution_id"]:
            k = (feat, c["execution_id"])
            per_exec[k] = per_exec.get(k, 0.0) + cost
        if c["project_id"]:
            k2 = (c["org_id"], c["project_id"])
            per_project[k2] = per_project.get(k2, 0.0) + cost
    executions: Dict[str, List[float]] = {}
    for (feat, _), cost in per_exec.items():
        executions.setdefault(feat, []).append(cost)
    scale = 30.0 / max(1, days)
    project_month = sorted(({"org_id": o, "project_id": p, "cost_usd": round(v, 4), "monthly_usd": round(v * scale, 4)}
                            for (o, p), v in per_project.items()), key=lambda r: -r["cost_usd"])
    return {
        "days": days, "since": _since(days), "scope": org or "all_organisations", "calls_read": len(calls),
        "truncated": len(calls) >= MAX_ROWS,
        "per_call": [{"feature": f, "label": FEATURES.get(f, f), **_stats(v)} for f, v in sorted(per_call.items(), key=lambda kv: -sum(kv[1]))],
        "per_check_by_engine": [{"engine": e, **_stats(v)} for e, v in sorted(per_engine.items(), key=lambda kv: -len(kv[1]))],
        "per_execution": [{"feature": f, "label": FEATURES.get(f, f), **_stats(v)} for f, v in sorted(executions.items(), key=lambda kv: -sum(kv[1]))],
        "per_project_month": {**_stats([r["monthly_usd"] for r in project_month]), "top": project_month[:25]},
        "unpriced_calls": unpriced,
        "notes": ("p50/p90 count priced, non-error calls only. A project-month is the period's cost scaled to 30 days. "
                  "Audit cost is per execution (one audit run)."),
    }
