"""Constrained query plans.

A plan is the only thing a person (query builder) or the analyst (natural language) can produce. It may name
only catalogue metrics, dimensions, filter operators, date presets, comparison modes and chart types. It cannot
name an organisation, project, table, column or SQL fragment: unknown keys are rejected, and scope is added by
the server from the authenticated request.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

from app.bi.catalog import DATASETS, DIMENSIONS, METRICS, metric_datasets

MAX_METRICS, MAX_DIMS, MAX_FILTERS, MAX_VALUES, MAX_LIMIT, MAX_DAYS = 6, 3, 10, 50, 500, 730
PRESETS = ("last_7_days", "last_28_days", "last_30_days", "last_90_days", "this_week", "last_week", "this_month", "last_month",
           "this_quarter", "last_quarter", "year_to_date", "last_365_days", "custom")
COMPARE = (None, "previous_period", "previous_year")
CHARTS = ("auto", "table", "kpi", "bar", "line", "area", "pie", "stacked_bar")
GRANULARITY = ("day", "week", "month")
OPS = ("in", "not_in", "contains", "not_empty")
PLAN_KEYS = {"metrics", "dimensions", "filters", "date_range", "compare", "sort", "limit", "chart", "granularity", "having"}


class PlanError(ValueError):
    pass


def _today() -> date:
    return datetime.now(timezone.utc).date()


def resolve_range(dr: Dict[str, Any], today: Optional[date] = None) -> Tuple[date, date]:
    """Inclusive start, exclusive end (both dates, UTC)."""
    t = today or _today()
    p = dr.get("preset") or "last_28_days"
    tomorrow = t + timedelta(days=1)
    if p == "custom":
        try:
            s, e = date.fromisoformat(str(dr["start"])[:10]), date.fromisoformat(str(dr["end"])[:10]) + timedelta(days=1)
        except (KeyError, ValueError):
            raise PlanError("A custom date range needs start and end dates (YYYY-MM-DD).")
        if e <= s:
            raise PlanError("The end date must be on or after the start date.")
        return s, min(e, tomorrow)
    if p.startswith("last_") and p.endswith("_days"):
        n = int(p.split("_")[1])
        return tomorrow - timedelta(days=n), tomorrow
    if p == "this_week":
        return t - timedelta(days=t.weekday()), tomorrow
    if p == "last_week":
        s = t - timedelta(days=t.weekday() + 7)
        return s, s + timedelta(days=7)
    if p == "this_month":
        return t.replace(day=1), tomorrow
    if p == "last_month":
        e = t.replace(day=1)
        return (e - timedelta(days=1)).replace(day=1), e
    q0 = date(t.year, 3 * ((t.month - 1) // 3) + 1, 1)
    if p == "this_quarter":
        return q0, tomorrow
    if p == "last_quarter":
        pe = q0
        ps = date(pe.year - (1 if pe.month == 1 else 0), (pe.month - 4) % 12 + 1, 1)
        return ps, pe
    if p == "year_to_date":
        return date(t.year, 1, 1), tomorrow
    if p == "last_365_days":
        return tomorrow - timedelta(days=365), tomorrow
    raise PlanError(f"Unknown date range: {p}.")


def previous_range(s: date, e: date, mode: str) -> Tuple[date, date]:
    if mode == "previous_year":
        try:
            return s.replace(year=s.year - 1), e.replace(year=e.year - 1)
        except ValueError:  # 29 February
            return s - timedelta(days=365), e - timedelta(days=365)
    n = (e - s).days
    return s - timedelta(days=n), s


def _clean_value(v: Any) -> str:
    s = str(v if v is not None else "").strip()
    if len(s) > 200:
        raise PlanError("Filter values must be at most 200 characters.")
    return s


def validate(raw: Dict[str, Any], *, max_limit: Optional[int] = None) -> Dict[str, Any]:
    """Return a normalised plan or raise PlanError with a message a person can act on."""
    if not isinstance(raw, dict):
        raise PlanError("A query plan must be an object.")
    extra = set(raw) - PLAN_KEYS
    if extra:
        raise PlanError(f"Unsupported plan field(s): {', '.join(sorted(extra))}.")
    metrics = [str(m) for m in raw.get("metrics") or []]
    if not metrics:
        raise PlanError("Choose at least one metric.")
    if len(metrics) > MAX_METRICS:
        raise PlanError(f"Choose at most {MAX_METRICS} metrics.")
    unknown = [m for m in metrics if m not in METRICS]
    if unknown:
        raise PlanError(f"Unknown metric(s): {', '.join(unknown)}.")
    metrics = list(dict.fromkeys(metrics))
    dims = list(dict.fromkeys(str(d) for d in raw.get("dimensions") or []))
    if len(dims) > MAX_DIMS:
        raise PlanError(f"Group by at most {MAX_DIMS} dimensions.")
    bad = [d for d in dims if d not in DIMENSIONS]
    if bad:
        raise PlanError(f"Unknown dimension(s): {', '.join(bad)}.")
    for m in metrics:
        nope = [d for d in dims if d not in METRICS[m]["dimensions"]]
        if nope:
            raise PlanError(f"{METRICS[m]['label']} cannot be grouped by {', '.join(DIMENSIONS[d]['label'] for d in nope)}. "
                            f"Allowed: {', '.join(DIMENSIONS[d]['label'] for d in METRICS[m]['dimensions']) or 'none'}.")
    filters = []
    for f in raw.get("filters") or []:
        if not isinstance(f, dict) or set(f) - {"dimension", "op", "values"}:
            raise PlanError("Each filter needs dimension, op and values only.")
        d, op = str(f.get("dimension")), str(f.get("op") or "in")
        if d not in DIMENSIONS or d == "date":
            raise PlanError(f"Cannot filter on {d}; use the date range for dates." if d == "date" else f"Unknown filter dimension: {d}.")
        if op not in OPS:
            raise PlanError(f"Unknown filter operator: {op}.")
        for m in metrics:
            if d not in METRICS[m]["dimensions"]:
                raise PlanError(f"{METRICS[m]['label']} cannot be filtered by {DIMENSIONS[d]['label']}.")
        vals = [_clean_value(v) for v in (f.get("values") or [])][:MAX_VALUES]
        if op != "not_empty" and not vals:
            raise PlanError(f"The {DIMENSIONS[d]['label']} filter needs at least one value.")
        filters.append({"dimension": d, "op": op, "values": vals})
    if len(filters) > MAX_FILTERS:
        raise PlanError(f"Use at most {MAX_FILTERS} filters.")
    dr = raw.get("date_range") or {"preset": "last_28_days"}
    if not isinstance(dr, dict) or set(dr) - {"preset", "start", "end"}:
        raise PlanError("date_range takes preset, start and end.")
    preset = dr.get("preset") or ("custom" if dr.get("start") else "last_28_days")
    if preset not in PRESETS:
        raise PlanError(f"Unknown date range preset: {preset}.")
    dr = {"preset": preset, **({"start": str(dr["start"])[:10], "end": str(dr.get("end") or _today().isoformat())[:10]} if preset == "custom" else {})}
    s, e = resolve_range(dr)
    if (e - s).days > MAX_DAYS:
        raise PlanError(f"Date ranges are limited to {MAX_DAYS} days.")
    compare = raw.get("compare") or None
    if compare not in COMPARE:
        raise PlanError(f"Unknown comparison: {compare}.")
    if compare and any(DATASETS[ds].get("windowed") for m in metrics for ds in metric_datasets(m)) and compare == "previous_year":
        raise PlanError("Search Console and GA4 windows can only be compared with the previous period.")
    gran = raw.get("granularity") or "day"
    if gran not in GRANULARITY:
        raise PlanError(f"Unknown granularity: {gran}.")
    sort = raw.get("sort") or {}
    if sort:
        if not isinstance(sort, dict) or set(sort) - {"by", "direction", "on"}:
            raise PlanError("sort takes by, direction and on.")
        if sort.get("by") not in metrics + dims:
            raise PlanError("Sort by one of the selected metrics or dimensions.")
        if sort.get("direction", "desc") not in ("asc", "desc"):
            raise PlanError("Sort direction is asc or desc.")
        if sort.get("on", "value") not in ("value", "change", "change_pct"):
            raise PlanError("Sort on value, change or change_pct.")
        if sort.get("on", "value") != "value" and not compare:
            raise PlanError("Sorting by change needs a comparison period.")
        sort = {"by": sort["by"], "direction": sort.get("direction", "desc"), "on": sort.get("on", "value")}
    having = raw.get("having") or None
    if having:
        if not isinstance(having, dict) or set(having) - {"metric", "on", "op", "value"} or having.get("metric") not in metrics:
            raise PlanError("having takes metric (one of the selected), on, op and value.")
        if having.get("op") not in (">", "<", ">=", "<=") or not isinstance(having.get("value"), (int, float)):
            raise PlanError("having needs op (>, <, >=, <=) and a numeric value.")
        if having.get("on", "value") not in ("value", "change") or (having.get("on") == "change" and not compare):
            raise PlanError("having on change needs a comparison period.")
        having = {"metric": having["metric"], "on": having.get("on", "value"), "op": having["op"], "value": float(having["value"])}
    try:
        limit = int(raw.get("limit") or 50)
    except (TypeError, ValueError):
        raise PlanError("limit must be a number.")
    ceiling = max_limit or MAX_LIMIT  # a higher ceiling is only passed by server-side callers (data feeds), never from a request
    if not 1 <= limit <= ceiling:
        raise PlanError(f"limit must be between 1 and {ceiling}.")
    chart = raw.get("chart") or "auto"
    if chart not in CHARTS:
        raise PlanError(f"Unknown chart type: {chart}.")
    return {"metrics": metrics, "dimensions": dims, "filters": filters, "date_range": dr, "compare": compare, "sort": sort or None,
            "having": having, "limit": limit, "chart": chart, "granularity": gran}


def describe(plan: Dict[str, Any], s: date, e: date) -> str:
    """A plain-English reading of a plan (the 'question interpretation')."""
    ms = " and ".join(METRICS[m]["label"] for m in plan["metrics"])
    out = ms
    if plan["dimensions"]:
        dd = [DIMENSIONS[d]["label"].lower() + (f" ({plan['granularity']})" if d == "date" else "") for d in plan["dimensions"]]
        out += " by " + ", ".join(dd)
    for f in plan["filters"]:
        lbl = DIMENSIONS[f["dimension"]]["label"].lower()
        if f["op"] == "in":
            out += f", where {lbl} is {' or '.join(f['values'])}"
        elif f["op"] == "not_in":
            out += f", excluding {lbl} {', '.join(f['values'])}"
        elif f["op"] == "contains":
            out += f", where {lbl} contains '{' or '.join(f['values'])}'"
        else:
            out += f", where {lbl} is set"
    out += f", {s.isoformat()} to {(e - timedelta(days=1)).isoformat()}"
    if plan["compare"]:
        ps, pe = previous_range(s, e, plan["compare"])
        out += f", compared with {ps.isoformat()} to {(pe - timedelta(days=1)).isoformat()}"
    if plan.get("sort"):
        srt = plan["sort"]
        what = METRICS[srt["by"]]["label"] if srt["by"] in METRICS else DIMENSIONS[srt["by"]]["label"]
        on = {"value": "", "change": " change", "change_pct": " % change"}[srt["on"]]
        out += f", sorted by {what}{on} ({'highest' if srt['direction'] == 'desc' else 'lowest'} first)"
    if plan.get("having"):
        h = plan["having"]
        out += f", only where {METRICS[h['metric']]['label']}{' change' if h['on'] == 'change' else ''} {h['op']} {h['value']:g}"
    return out + "."
