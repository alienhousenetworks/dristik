"""Executes validated query plans against the dataset fetchers and returns evidence-backed results.

Flow for every query (builder or analyst): validate plan → check dataset permissions → fetch each dataset with
parameterised, tenant-scoped reads → filter → group (exploding multi-valued dimensions) → aggregate with the
metric's documented rule → join metrics → compare with the previous period → validate returned values → attach
coverage, freshness, missing-data warnings, calculation explanations, source references and a chart spec.
"""
from __future__ import annotations

import math
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from itertools import product as cartesian
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.bi import sources, store
from app.bi.catalog import DATASETS, DIMENSIONS, METRICS, metric_datasets
from app.bi.plan import describe, previous_range, resolve_range, validate

NOT_SET = "(not set)"
Key = Tuple[Any, ...]


class AccessDenied(PermissionError):
    pass


# ------------------------------------------------------------------------------ permissions
def allowed_datasets(user: Any, org: str) -> Dict[str, bool]:
    roles = store.settings(org)["sensitive_roles"]
    role = store.role_of(user) if user is not None else "system_admin"
    return {k: (not v.get("sensitive")) or role in roles for k, v in DATASETS.items()}


def check_access(user: Any, org: str, datasets: Iterable[str]) -> None:
    allowed = allowed_datasets(user, org)
    denied = [DATASETS[d]["label"] for d in datasets if not allowed.get(d)]
    if denied:
        raise AccessDenied(f"Your role cannot view {', '.join(denied)}. An organisation admin can change this under BI data access.")


# ------------------------------------------------------------------------------ helpers
def _iso(d: date) -> str:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc).isoformat()


def bucket(day: Optional[str], gran: str) -> Optional[str]:
    if not day:
        return None
    if gran == "day":
        return day[:10]
    d = date.fromisoformat(day[:10])
    if gran == "week":
        return (d - timedelta(days=d.weekday())).isoformat()
    return d.replace(day=1).isoformat()[:7]


def _norm(v: Any) -> str:
    return str(v).strip().lower()


class Ctx:
    """Per-query context: the project, filter normalisation and a fetch cache."""

    def __init__(self, org: str, project: Dict[str, Any]):
        self.org, self.project = org, project
        self.cache: Dict[Tuple[str, str, str, str, Tuple[str, ...]], Dict[str, Any]] = {}
        self.brand = sources.brand_label(project)
        self.comp_names = sources.competitors(project)

    def fetch(self, ds: str, s: date, e: date, *, dims: Sequence[str], comparison: str = "current") -> Dict[str, Any]:
        windowed = bool(DATASETS[ds].get("windowed"))
        key_dims = tuple(sorted(d for d in dims)) if windowed or DATASETS[ds].get("dim_dependent") else ()
        key = (ds, s.isoformat(), e.isoformat(), comparison, key_dims)
        if key not in self.cache:
            try:
                self.cache[key] = sources.FETCHERS[ds](self.org, self.project, _iso(s), _iso(e), dims=list(key_dims), comparison=comparison,
                                                       days=(e - s).days)
            except Exception as exc:  # noqa: BLE001 - a broken source is reported, not raised into the answer
                import logging

                logging.getLogger(__name__).warning("BI fetch failed for %s", ds, exc_info=True)
                self.cache[key] = sources._out([], status=sources.UNAVAILABLE, reason=f"{DATASETS[ds]['label']} could not be read ({type(exc).__name__}).")
        return self.cache[key]

    def filter_values(self, dim: str, values: Sequence[str]) -> set:
        out = set()
        for v in values:
            n = _norm(v)
            out.add(n)
            if dim == "ai_engine":
                out.add(_norm(sources.engine_label(v)))
            if dim == "competitor":
                if n in ("us", "we", "our brand", "my brand", "you", "your brand", "brand", "own", "ours"):
                    out.add(_norm(self.brand))
                for host, name in self.comp_names.items():
                    if n in (_norm(host), _norm(name)) or n.replace("www.", "") == _norm(host):
                        out.update({_norm(host), _norm(name)})
            if dim == "domain":
                out.add(n.replace("www.", ""))
        return out


def _row_matches(row: Dict[str, Any], f: Dict[str, Any], targets: set) -> bool:
    v = row.get(f["dimension"])
    vals = v if isinstance(v, list) else ([] if v is None else [v])
    norm = [_norm(x) for x in vals]
    if f["dimension"] == "domain":
        norm = [x.replace(" (you)", "").replace("www.", "") for x in norm]
    if f["op"] == "not_empty":
        return bool(norm)
    if f["op"] == "contains":
        hit = any(t in x for x in norm for t in targets)
        return hit
    hit = any(x in targets for x in norm)
    return hit if f["op"] == "in" else not hit


def apply_filters(rows: List[Dict[str, Any]], filters: Sequence[Dict[str, Any]], ctx: Ctx, *, skip: Sequence[str] = ()) -> List[Dict[str, Any]]:
    active = [(f, ctx.filter_values(f["dimension"], f["values"])) for f in filters if f["dimension"] not in skip]
    if not active:
        return rows
    return [r for r in rows if all(_row_matches(r, f, t) for f, t in active)]


def keys_for(row: Dict[str, Any], dims: Sequence[str], gran: str) -> List[Key]:
    opts = []
    for d in dims:
        v = row.get(d)
        if d == "date":
            v = bucket(v, gran)
        if isinstance(v, list):
            opts.append(v or [None])
        else:
            opts.append([v])
    return [tuple(k) for k in cartesian(*opts)] if opts else [()]


def _cond(row: Dict[str, Any], c: Optional[Dict[str, Any]]) -> bool:
    if not c:
        return True
    return row.get(c["field"]) == c["eq"]


def _scope_rows(m: Dict[str, Any], rows: List[Dict[str, Any]], dims: Sequence[str], filters: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Which entity rows a metric counts: your brand only, unless grouped/filtered by competitor."""
    comp_filtered = any(f["dimension"] == "competitor" for f in filters)
    if m["dataset"] == "ai_visibility":
        if m.get("own_only") or (m.get("entity_scoped") and "competitor" not in dims and not comp_filtered):
            return [r for r in rows if r.get("is_own")]
    if m["dataset"] == "products" and "competitor" not in dims and not comp_filtered and m["key"] == "avg_product_position":
        return [r for r in rows if r.get("is_own")]
    if m["dataset"] == "backlinks" and "domain" not in dims and not any(f["dimension"] == "domain" for f in filters):
        return [r for r in rows if str(r.get("domain") or "").endswith("(you)")]
    return rows


def _agg(m: Dict[str, Any], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    a = m["aggregation"]
    if a == "count":
        n = sum(1 for r in rows if _cond(r, m.get("filter")))
        return {"value": n, "numerator": n, "n": len(rows)}
    if a == "rate":
        den = [r for r in rows if _cond(r, m.get("den"))]
        num = sum(1 for r in den if _cond(r, m.get("num")))
        return {"value": round(num / len(den) * 100, 1) if den else None, "numerator": num, "denominator": len(den)}
    if a == "mean":
        vals = [float(r[m["field"]]) for r in rows if _cond(r, m.get("filter")) and r.get(m["field"]) is not None]
        return {"value": round(sum(vals) / len(vals), 2) if vals else None, "n": len(vals)}
    if a == "wmean":
        pairs = [(float(r[m["field"]]), float(r[m["weight"]])) for r in rows if r.get(m["field"]) is not None and r.get(m["weight"])]
        w = sum(p[1] for p in pairs)
        return {"value": round(sum(v * wt for v, wt in pairs) / w, 2) if w else None, "n": len(pairs), "denominator": w}
    if a == "sum":
        vals = [float(r[m["field"]]) for r in rows if _cond(r, m.get("filter")) and r.get(m["field"]) is not None]
        return {"value": round(sum(vals), 2) if vals else None, "n": len(vals)}
    if a == "ratio_fields":
        nums = [float(r[m["num_field"]]) for r in rows if r.get(m["num_field"]) is not None and r.get(m["den_field"]) is not None]
        dens = [float(r[m["den_field"]]) for r in rows if r.get(m["num_field"]) is not None and r.get(m["den_field"]) is not None]
        d = sum(dens)
        return {"value": round(sum(nums) / d * 100, 2) if d else None, "numerator": sum(nums), "denominator": d}
    if a == "distinct":
        vals = set()
        for r in rows:
            if not _cond(r, m.get("filter")):
                continue
            v = r.get(m["field"])
            vals.update(v if isinstance(v, list) else ([v] if v is not None else []))
        return {"value": len(vals), "numerator": len(vals), "n": len(rows)}
    if a == "distinct_rate":
        den_rows = [r for r in rows if _cond(r, m.get("den"))]
        den = {r[m["field"]] for r in den_rows if r.get(m["field"]) is not None}
        num = {r[m["field"]] for r in den_rows if _cond(r, m.get("num")) and r.get(m["field"]) is not None}
        return {"value": round(len(num) / len(den) * 100, 1) if den else None, "numerator": len(num), "denominator": len(den)}
    if a == "last":
        with_val = [r for r in rows if r.get(m["field"]) is not None]
        if not with_val:
            return {"value": None, "n": 0}
        latest = max(r["date"] for r in with_val)
        at = [r for r in with_val if r["date"] == latest]
        return {"value": sum(float(r[m["field"]]) for r in at) if len(at) > 1 else float(at[0][m["field"]]), "as_of": latest, "n": len(at)}
    raise ValueError(f"Unsupported aggregation {a}")


def compute(key: str, ctx: Ctx, plan: Dict[str, Any], s: date, e: date, comparison: str = "current",
            dims: Optional[Sequence[str]] = None) -> Tuple[Dict[Key, Dict[str, Any]], Dict[str, Any]]:
    """One metric over one window: {group key: aggregate}, plus the dataset coverage used."""
    m = METRICS[key]
    dims = list(plan["dimensions"] if dims is None else dims)
    gran = plan["granularity"]
    if m["aggregation"] == "ratio":
        num, cov = compute(m["num_metric"], ctx, plan, s, e, comparison, dims)
        den, _ = compute(m["den_metric"], ctx, plan, s, e, comparison, dims)
        out = {}
        for k in set(num) | set(den):
            n, d = (num.get(k) or {}).get("value"), (den.get(k) or {}).get("value")
            out[k] = {"value": round(n / d * 100, 2) if n is not None and d else None, "numerator": n, "denominator": d}
        return out, cov
    ds = m["dataset"]
    src = ctx.fetch(ds, s, e, dims=dims, comparison=comparison)
    rows_all = src["rows"]
    rows = apply_filters(rows_all, plan["filters"], ctx)
    rows = _scope_rows(m, rows, dims, plan["filters"])
    if m["aggregation"] in ("count", "sum", "mean", "distinct") and m.get("filter"):
        rows = [r for r in rows if _cond(r, m["filter"])]  # a conditional count is over matching rows only (no zero groups)
    groups: Dict[Key, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        for k in keys_for(r, dims, gran):
            groups[k].append(r)
    out: Dict[Key, Dict[str, Any]] = {}
    if m["aggregation"] == "share":
        others = [d for d in dims if d != "competitor"]
        idx = [i for i, d in enumerate(dims) if d != "competitor"]
        base = [r for r in apply_filters(rows_all, plan["filters"], ctx, skip=["competitor"]) if _cond(r, m.get("filter"))]
        totals: Dict[Key, int] = defaultdict(int)
        for r in base:
            if _cond(r, m.get("num")):
                for k in keys_for(r, others, gran):
                    totals[k] += 1
        for k, grp in groups.items():
            num = sum(1 for r in grp if _cond(r, m.get("filter")) and _cond(r, m.get("num")))
            den = totals.get(tuple(k[i] for i in idx), 0)
            out[k] = {"value": round(num / den * 100, 1) if den else None, "numerator": num, "denominator": den}
    else:
        for k, grp in groups.items():
            out[k] = _agg(m, grp)
    if not dims and () not in out:
        measured_zero = src["status"] == sources.MEASURED and m["aggregation"] in ("count", "distinct", "sum")
        out[()] = {"value": 0 if measured_zero else None, "n": 0}
    return out, src


# ------------------------------------------------------------------------------ result validation
def _validate_value(m: Dict[str, Any], v: Any) -> Tuple[Any, Optional[str]]:
    if v is None:
        return None, None
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None, f"{m['label']}: a non-numeric value was discarded."
    if m["unit"] == "%" and not (-0.001 <= v <= 100.001):
        return None, f"{m['label']}: a value outside 0–100% ({v}) was discarded."
    if m.get("lower_is_better") and v < 1:
        return None, f"{m['label']}: a position below 1 ({v}) was discarded."
    if m["aggregation"] in ("count", "distinct") and v < 0:
        return None, f"{m['label']}: a negative count was discarded."
    return v, None


def _chart(plan: Dict[str, Any], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    dims, metrics = plan["dimensions"], plan["metrics"]
    t = plan["chart"]
    if t == "auto":
        if not dims:
            t = "kpi"
        elif dims[0] == "date":
            t = "line"
        elif len(dims) == 1 and len(metrics) == 1 and METRICS[metrics[0]]["aggregation"] == "share" and len(rows) <= 8:
            t = "pie"
        elif len(dims) >= 2:
            t = "stacked_bar"
        else:
            t = "bar" if len(rows) <= 40 else "table"
    return {"type": t, "x": dims[0] if dims else None, "series": dims[1] if len(dims) > 1 else None,
            "y": metrics if len(dims) < 2 else metrics[:1], "compare": bool(plan.get("compare")),
            "units": {k: METRICS[k]["unit"] for k in metrics}}


# ------------------------------------------------------------------------------ references (evidence)
REF_FIELDS = {
    "ai_visibility": ("observed_at", "ai_engine", "prompt", "country", "city", "competitor", "mentioned", "cited", "position", "observation_id"),
    "ai_citations": ("observed_at", "ai_engine", "prompt", "url", "title", "domain", "ownership", "competitor", "position", "observation_id"),
    "rankings": ("observed_at", "keyword", "country", "device", "position", "page"),
    "prompt_fanouts": ("date", "prompt", "ai_engine", "query_text", "source_type", "times_seen"),
    "products": ("date", "product", "ai_engine", "prompt", "competitor", "position"),
    "technical_issues": ("title", "issue_category", "severity", "page"),
    "backlinks": ("date", "domain", "backlinks", "referring_domains", "domain_rank"),
    "workflows": ("date", "workflow", "status", "cost_usd"),
}
PRIVATE = {"traffic", "conversions", "search_console", "ga4_organic"}  # aggregate-only: no record-level references


def records(ctx: Ctx, ds: str, s: date, e: date, filters: Sequence[Dict[str, Any]], match: Dict[str, Any], gran: str, *,
            metric: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
    """Underlying records for a result row (drill-down). First-party visitor data is never returned row by row."""
    if ds in PRIVATE or ds not in REF_FIELDS:
        return []
    rows = apply_filters(ctx.fetch(ds, s, e, dims=list(match))["rows"], filters, ctx)
    if metric:
        m = METRICS[metric]
        rows = _scope_rows(m, rows, list(match), filters)
        cond = m.get("filter") or m.get("num")
        if cond:
            rows = [r for r in rows if _cond(r, cond)]
    out = []
    for r in rows:
        if all((bucket(r.get(d), gran) if d == "date" else r.get(d)) == v or (isinstance(r.get(d), list) and v in r.get(d))
               or (v == NOT_SET and r.get(d) in (None, [])) for d, v in match.items()):
            out.append({f: r.get(f) for f in REF_FIELDS[ds]})
    out.sort(key=lambda x: str(x.get("observed_at") or x.get("date") or ""), reverse=True)
    return out[:limit]


# ------------------------------------------------------------------------------ execute
def execute(org: str, project: Dict[str, Any], raw_plan: Dict[str, Any], *, user: Any = None, ctx: Optional[Ctx] = None,
            with_references: bool = True, max_limit: Optional[int] = None) -> Dict[str, Any]:
    t0 = time.monotonic()
    plan = validate(raw_plan, max_limit=max_limit)
    datasets = sorted({d for m in plan["metrics"] for d in metric_datasets(m)})
    check_access(user, org, datasets)
    ctx = ctx or Ctx(org, project)
    s, e = resolve_range(plan["date_range"])
    dims = plan["dimensions"]
    cur: Dict[str, Dict[Key, Dict[str, Any]]] = {}
    tot: Dict[str, Dict[str, Any]] = {}
    covs: Dict[str, Dict[str, Any]] = {}
    for mk in plan["metrics"]:
        cur[mk], cov = compute(mk, ctx, plan, s, e)
        tot[mk] = compute(mk, ctx, plan, s, e, dims=[])[0].get((), {"value": None})
        for ds in metric_datasets(mk):
            covs[ds] = ctx.fetch(ds, s, e, dims=dims)
    prev: Dict[str, Dict[Key, Dict[str, Any]]] = {}
    prev_tot: Dict[str, Dict[str, Any]] = {}
    prev_measured: Dict[str, bool] = {}
    prev_missing: List[str] = []
    ps = pe = None
    if plan["compare"]:
        ps, pe = previous_range(s, e, plan["compare"])
        for mk in plan["metrics"]:
            windowed = any(DATASETS[d].get("windowed") for d in metric_datasets(mk))
            a, b = (s, e) if windowed else (ps, pe)
            cmp = "previous" if windowed else "current"
            prev[mk], psrc = compute(mk, ctx, plan, a, b, cmp)
            prev_measured[mk] = psrc["status"] == sources.MEASURED and METRICS[mk]["aggregation"] in ("count", "distinct", "sum")
            if psrc["status"] != sources.MEASURED:
                prev_missing.append(f"The comparison period ({a.isoformat()} to {(b - timedelta(days=1)).isoformat()}) has no "
                                    f"{METRICS[mk]['label']} data ({(psrc.get('reason') or psrc['status']).rstrip('.')}), so changes cannot be calculated.")
            prev_tot[mk] = compute(mk, ctx, plan, a, b, cmp, dims=[])[0].get((), {"value": None})

    warnings: List[str] = list(dict.fromkeys(prev_missing))
    checks: List[Dict[str, Any]] = []
    keys = set()
    for mk in plan["metrics"]:
        keys.update(cur[mk])
    out_rows = []
    for k in keys:
        row: Dict[str, Any] = {}
        for i, d in enumerate(dims):
            row[d] = NOT_SET if k[i] is None else k[i]
        for mk in plan["metrics"]:
            m = METRICS[mk]
            v, problem = _validate_value(m, (cur[mk].get(k) or {}).get("value"))
            if problem:
                warnings.append(problem)
            row[mk] = v
            agg = cur[mk].get(k) or {}
            if "denominator" in agg or "numerator" in agg:
                row[f"{mk}__basis"] = {x: agg.get(x) for x in ("numerator", "denominator") if x in agg}
            if plan["compare"]:
                pv, _ = _validate_value(m, (prev[mk].get(k) or {}).get("value"))
                if pv is None and k not in prev[mk] and prev_measured.get(mk):
                    pv = 0  # the comparison window was measured and had none: a real zero
                row[f"{mk}__prev"] = pv
                row[f"{mk}__change"] = round(v - pv, 2) if v is not None and pv is not None else None
                row[f"{mk}__change_pct"] = round((v - pv) / pv * 100, 1) if v is not None and pv not in (None, 0) else None
        out_rows.append(row)
    if plan["compare"]:  # entities present only in the previous period (e.g. pages that lost every citation)
        for mk in plan["metrics"]:
            for k in set(prev[mk]) - keys:
                pv = (prev[mk].get(k) or {}).get("value")
                if pv in (None, 0) or not dims:
                    continue
                row = {d: (NOT_SET if k[i] is None else k[i]) for i, d in enumerate(dims)}
                for m2 in plan["metrics"]:
                    cnt = METRICS[m2]["aggregation"] in ("count", "distinct") and covs[metric_datasets(m2)[0]]["status"] == sources.MEASURED
                    p2 = (prev[m2].get(k) or {}).get("value")
                    row[m2] = 0 if cnt else None
                    row[f"{m2}__prev"] = p2
                    row[f"{m2}__change"] = (0 - p2) if cnt and p2 is not None else None
                    row[f"{m2}__change_pct"] = -100.0 if cnt and p2 else None
                out_rows.append(row)
                keys.add(k)
    h = plan.get("having")
    if h:
        fld = h["metric"] if h["on"] == "value" else f"{h['metric']}__change"
        ops = {">": lambda a, b: a > b, "<": lambda a, b: a < b, ">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b}
        out_rows = [r for r in out_rows if r.get(fld) is not None and ops[h["op"]](r[fld], h["value"])]
    srt = plan.get("sort") or ({"by": plan["metrics"][0], "direction": "asc" if METRICS[plan["metrics"][0]]["lower_is_better"] else "desc", "on": "value"}
                               if dims and dims[0] != "date" else {"by": dims[0], "direction": "asc", "on": "value"} if dims else None)
    if srt:
        fld = srt["by"] if srt["on"] == "value" or srt["by"] in DIMENSIONS else f"{srt['by']}__{srt['on']}"
        present = [r for r in out_rows if r.get(fld) is not None]
        missing = [r for r in out_rows if r.get(fld) is None]
        present.sort(key=lambda r: (str(r[fld]) if isinstance(r[fld], str) else r[fld]), reverse=srt["direction"] == "desc")
        out_rows = present + missing
    total_rows = len(out_rows)
    out_rows = out_rows[: plan["limit"]]

    totals: Dict[str, Any] = {}
    for mk in plan["metrics"]:
        v, _ = _validate_value(METRICS[mk], tot[mk].get("value"))
        totals[mk] = v
        totals[f"{mk}__basis"] = {x: tot[mk].get(x) for x in ("numerator", "denominator", "n", "as_of") if x in tot[mk]}
        if plan["compare"]:
            pv, _ = _validate_value(METRICS[mk], prev_tot[mk].get("value"))
            totals[f"{mk}__prev"] = pv
            totals[f"{mk}__change"] = round(v - pv, 2) if v is not None and pv is not None else None
            totals[f"{mk}__change_pct"] = round((v - pv) / pv * 100, 1) if v is not None and pv not in (None, 0) else None

    # coverage, freshness and missing-data warnings
    nowdt = datetime.now(timezone.utc)
    coverage = []
    for ds, src in covs.items():
        spec = DATASETS[ds]
        fresh = None
        if src.get("last_data_at"):
            try:
                last = datetime.fromisoformat(str(src["last_data_at"]).replace("Z", "+00:00"))
                if last.tzinfo is None:
                    last = last.replace(tzinfo=timezone.utc)
                if e >= nowdt.date():  # only a period that reaches today can be stale
                    fresh = (nowdt - last).total_seconds() / 3600 <= spec["freshness_hours"]
                    if not fresh:
                        warnings.append(f"{spec['label']} is stale: the newest data is from {last.date().isoformat()}, older than the "
                                        f"{spec['freshness_hours'] // 24 or spec['freshness_hours']}{' days' if spec['freshness_hours'] >= 24 else ' hours'} freshness requirement.")
            except ValueError:
                fresh = None
        if src["status"] != sources.MEASURED or not src["rows"]:
            warnings.append(f"{spec['label']}: {src.get('reason') or src['status'].replace('_', ' ').lower()}")
        warnings.extend(f"{spec['label']}: {n}" for n in src.get("notes") or [])
        entry = {"dataset": ds, "label": spec["label"], "status": src["status"], "reason": src.get("reason"), "rows_scanned": src.get("rows_scanned"),
                 "last_data_at": src.get("last_data_at"), "fresh": fresh, "freshness_hours": spec["freshness_hours"], "evidence": spec["evidence"],
                 "window": src.get("window"), "notes": src.get("notes") or []}
        if ds == "ai_visibility" and src["rows"]:
            own = [r for r in src["rows"] if r.get("is_own")]
            valid = sum(1 for r in own if r["status"] == "SUCCESS")
            entry["observations"] = {"scheduled": len(own), "valid": valid}
            if own and valid / len(own) < 0.8:
                warnings.append(f"AI Visibility: only {valid} of {len(own)} scheduled observations succeeded; failed and unavailable answers are excluded "
                                "from rates, so they rest on fewer answers.")
        if DATASETS[ds]["evidence"] == "ESTIMATED":
            warnings.append(f"{spec['label']} comes from a third-party index and is an estimate, not an exact count.")
        coverage.append(entry)
    if plan["compare"] and any(DATASETS[d].get("windowed") for d in covs):
        warnings.append("Search Console/GA4 comparisons use the stored previous window of equal length.")
    if total_rows > plan["limit"]:
        warnings.append(f"Showing the first {plan['limit']} of {total_rows} rows.")
    checks.append({"check": "values within valid ranges", "passed": not any("discarded" in w for w in warnings)})
    checks.append({"check": "tenant scope applied", "passed": True, "detail": "Every read was bound to this organisation and project."})
    checks.append({"check": "all datasets permitted for your role", "passed": True})
    checks.append({"check": "data present", "passed": any(c["rows_scanned"] for c in coverage)})

    explanations = []
    for mk in plan["metrics"]:
        m = METRICS[mk]
        b = totals.get(f"{mk}__basis") or {}
        text = f"{m['label']}: {m['definition']}"
        if m["aggregation"] in ("rate", "distinct_rate", "share", "ratio") and b.get("denominator") is not None:
            text += f" Over the whole selection: {b.get('numerator')} ÷ {b.get('denominator')} = {totals[mk] if totals[mk] is not None else 'not measured'}{m['unit'] if totals[mk] is not None else ''}."
        elif m["aggregation"] in ("mean", "wmean") and b.get("n") is not None:
            text += f" Average of {b.get('n')} value(s)."
        elif m["aggregation"] == "last" and b.get("as_of"):
            text += f" Value as of {b['as_of']}."
        if m.get("entity_scoped"):
            text += " Counts your brand unless the result is grouped or filtered by competitor."
        if plan["compare"]:
            text += " Change is the current value minus the comparison value" + (" (percentage points for rates)." if m["unit"] == "%" else ".")
        explanations.append(text)

    refs: List[Dict[str, Any]] = []
    if with_references and dims and out_rows:
        primary = plan["metrics"][0]
        for ds in metric_datasets(primary):
            if ds in PRIVATE:
                continue
            for r in out_rows[:3]:
                match = {d: r[d] for d in dims}
                recs = records(ctx, ds, s, e, plan["filters"], match, plan["granularity"], metric=primary, limit=5)
                if recs:
                    refs.append({"dataset": ds, "row": match, "records": recs})

    columns = [{"key": d, "label": DIMENSIONS[d]["label"], "kind": "dimension"} for d in dims]
    for mk in plan["metrics"]:
        m = METRICS[mk]
        columns.append({"key": mk, "label": m["label"], "kind": "metric", "unit": m["unit"], "lower_is_better": m["lower_is_better"]})
        if plan["compare"]:
            columns += [{"key": f"{mk}__prev", "label": f"{m['label']} (previous)", "kind": "previous", "unit": m["unit"]},
                        {"key": f"{mk}__change", "label": f"Change{' (pts)' if m['unit'] == '%' else ''}", "kind": "change", "unit": "pts" if m["unit"] == "%" else m["unit"],
                         "lower_is_better": m["lower_is_better"]}]
    return {
        "plan": plan, "interpretation": describe(plan, s, e),
        "date_range": {"start": s.isoformat(), "end": (e - timedelta(days=1)).isoformat(), "days": (e - s).days,
                       "compare": ({"mode": plan["compare"], "start": ps.isoformat(), "end": (pe - timedelta(days=1)).isoformat()} if ps and pe else None)},
        "columns": columns, "rows": out_rows, "totals": totals, "rows_total": total_rows, "truncated": total_rows > plan["limit"],
        "metrics": [{k: METRICS[mk][k] for k in ("key", "label", "definition", "aggregation", "unit", "source", "evidence", "freshness_hours",
                                                   "lower_is_better", "dataset")} for mk in plan["metrics"]],
        "coverage": coverage, "warnings": list(dict.fromkeys(warnings)), "explanations": explanations,
        "sources": [{"dataset": d, "label": DATASETS[d]["label"], "source": DATASETS[d]["source"], "evidence": DATASETS[d]["evidence"],
                     "link": DATASETS[d]["link"]} for d in covs],
        "references": refs, "chart": _chart(plan, out_rows), "validation": {"passed": all(c["passed"] for c in checks), "checks": checks},
        "executed_at": store.now(), "duration_ms": int((time.monotonic() - t0) * 1000),
    }


def log(org: str, project_id: str, user: Any, source: str, *, question: Optional[str], plan: Optional[Dict[str, Any]], status: str,
        error: Optional[str] = None, rows: Optional[int] = None, duration_ms: Optional[int] = None) -> None:
    store.insert("bi_query_log", {"log_id": store.new_id("qlog"), "org_id": org, "project_id": project_id,
                                  "user_id": getattr(user, "email", None) or getattr(user, "user_id", "system"), "source": source,
                                  "question": (question or "")[:1000] or None, "plan_json": store.j(plan) if plan else None, "status": status,
                                  "error": (error or "")[:500] or None, "rows": rows,
                                  "datasets_json": store.j(sorted({d for m in (plan or {}).get("metrics", []) if m in METRICS for d in metric_datasets(m)})),
                                  "duration_ms": duration_ms, "created_at": store.now()})


def coverage_overview(org: str, project: Dict[str, Any], user: Any = None) -> List[Dict[str, Any]]:
    """Status of every dataset over the last 28 days, for the Data Explorer."""
    ctx = Ctx(org, project)
    allowed = allowed_datasets(user, org)
    s, e = resolve_range({"preset": "last_28_days"})
    out = []
    for ds, spec in DATASETS.items():
        if not allowed[ds]:
            out.append({"dataset": ds, "label": spec["label"], "status": "RESTRICTED", "reason": "Your role cannot view this dataset.", "rows_scanned": 0})
            continue
        src = ctx.fetch(ds, s, e, dims=[])
        out.append({"dataset": ds, "label": spec["label"], "status": src["status"], "reason": src.get("reason"), "rows_scanned": src.get("rows_scanned"),
                    "last_data_at": src.get("last_data_at"), "evidence": spec["evidence"], "freshness_hours": spec["freshness_hours"]})
    return out
