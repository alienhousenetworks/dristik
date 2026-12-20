"""BI data feeds for Power BI, Tableau and Looker Studio.

One dataset registry, served three ways: a REST/JSON API (Looker Studio connector, scripts), and an OData v4 service
(Power BI ``OData.Feed`` and Tableau's OData connector). Every row comes from the same tenant-scoped, permission-
checked sources as the BI Explorer: engine datasets run a fixed, versioned query plan through app.bi.engine; record
datasets read individual citations, rank checks, Search Console rows and link events.

Schemas are versioned. ``v1`` is frozen: a change to columns or meaning ships as a new version and the old one keeps
working until it is retired. Dates are UTC days. Ranges are inclusive start / exclusive end, at most 730 days.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.enterprise_integrations import auth, store

SCHEMA_VERSIONS = {"v1": {"status": "current", "released": "2026-12-10"}}
MAX_DAYS = 730
DEFAULT_DAYS = 90
PAGE_MAX = 10000
ODATA_PAGE = 5000
_CACHE: Dict[Tuple, Tuple[float, Dict[str, Any]]] = {}
CACHE_TTL_S = 300


class FeedError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _c(name: str, label: str, typ: str, *, kind: str = "dimension", unit: str = "", desc: str = "") -> Dict[str, Any]:
    return {"name": name, "label": label, "type": typ, "kind": kind, "unit": unit, "description": desc}


# ------------------------------------------------------------------------------ dataset definitions
def _engine_ds(key: str, label: str, desc: str, dims: List[str], metrics: List[str], *, filters: Optional[List[Dict[str, Any]]] = None,
               extra: Optional[List[Dict[str, Any]]] = None, group: str = "") -> Dict[str, Any]:
    return {"key": key, "label": label, "description": desc, "kind": "engine", "dims": dims, "metrics": metrics, "filters": filters or [],
            "extra": extra or [], "group": group}


DATASETS: Dict[str, Dict[str, Any]] = {
    "ai_visibility": _engine_ds("ai_visibility", "AI Visibility", "Daily brand visibility in AI answers per engine: mentions, visibility rate, share "
                                "of voice, recommendation and citation rates. Failed AI answers are excluded from rates.",
                                ["date", "ai_engine"], ["ai_visibility_pct", "share_of_voice", "recommendation_rate", "ai_citation_rate", "valid_answers"],
                                extra=[_c("mentions", "Mentions", "NUMBER", kind="metric", desc="Valid answers that mention the brand.")],
                                group="AI Visibility"),
    "citations": {"key": "citations", "label": "Citations", "kind": "records", "source": "ai_citations", "group": "AI Visibility",
                  "description": "Every source URL an AI answer cited: engine, prompt, position, domain, ownership and competitor (history).",
                  "columns": [_c("date", "Date", "DATE"), _c("observed_at", "Observed at", "DATETIME"), _c("ai_engine", "AI engine", "STRING"),
                              _c("prompt", "Prompt", "STRING"), _c("country", "Country", "STRING"), _c("language", "Language", "STRING"),
                              _c("url", "Cited URL", "STRING"), _c("page", "Page", "STRING"), _c("domain", "Domain", "STRING"),
                              _c("title", "Title", "STRING"), _c("position", "Citation position", "NUMBER", kind="metric"),
                              _c("ownership", "Ownership", "STRING", desc="owned, competitor or third_party"),
                              _c("competitor", "Competitor", "STRING"), _c("source_category", "Source category", "STRING"),
                              _c("competitor_gap", "Cites competitors, not you", "BOOLEAN")]},
    "competitors": _engine_ds("competitors", "Competitors", "Daily visibility, share of voice and recommendation rate for your brand and each "
                              "tracked competitor in the same AI answers.", ["date", "competitor"],
                              ["ai_visibility_pct", "share_of_voice", "recommendation_rate"], group="AI Visibility"),
    "organic_search": {"key": "organic_search", "label": "Organic Search (Search Console)", "kind": "records", "source": "search_console",
                       "group": "SEO", "description": "Search Console clicks, impressions, CTR and average position per query for the stored window "
                       "(7, 28 or 90 days) that best matches the requested range. Search Console data is not daily in Dristik.",
                       "columns": [_c("window_start", "Window start", "DATE"), _c("window_end", "Window end", "DATE"), _c("query", "Query", "STRING"),
                                   _c("clicks", "Clicks", "NUMBER", kind="metric"), _c("impressions", "Impressions", "NUMBER", kind="metric"),
                                   _c("ctr", "CTR", "NUMBER", kind="metric", unit="%"),
                                   _c("position", "Average position", "NUMBER", kind="metric")]},
    "rankings": {"key": "rankings", "label": "Organic Rankings", "kind": "records", "source": "rankings", "group": "SEO",
                 "description": "Every tracked-keyword rank check: position, ranking URL and AI Overview presence.",
                 "columns": [_c("date", "Date", "DATE"), _c("observed_at", "Checked at", "DATETIME"), _c("keyword", "Keyword", "STRING"),
                             _c("country", "Country", "STRING"), _c("device", "Device", "STRING"), _c("page", "Ranking page", "STRING"),
                             _c("position", "Position", "NUMBER", kind="metric", desc="Empty when not in the checked results."),
                             _c("ai_overview", "AI Overview shown", "BOOLEAN"), _c("ai_overview_cited", "Cited in AI Overview", "BOOLEAN")]},
    "backlinks": {"key": "backlinks", "label": "Backlinks (new and lost)", "kind": "records", "source": "link_events", "group": "SEO",
                  "description": "Links to your domain first seen or lost in the period, from the link index (estimates from a third-party index).",
                  "columns": [_c("date", "Date", "DATE"), _c("event", "Event", "STRING", desc="new or lost"), _c("source_url", "Linking URL", "STRING"),
                              _c("source_domain", "Linking domain", "STRING"), _c("target_url", "Target URL", "STRING"), _c("anchor", "Anchor", "STRING"),
                              _c("dofollow", "Followed", "BOOLEAN"), _c("domain_rank", "Linking domain rank", "NUMBER", kind="metric"),
                              _c("source", "Index", "STRING")]},
    "ai_traffic": _engine_ds("ai_traffic", "AI Traffic", "Daily sessions referred by AI assistants, by engine and landing page (first-party snippet).",
                             ["date", "ai_engine", "page"], ["sessions"], filters=[{"dimension": "channel", "op": "in", "values": ["ai"]}],
                             group="CRO and Revenue"),
    "conversions": _engine_ds("conversions", "Conversions", "Daily conversions and leads by channel and conversion event (last-touch session).",
                              ["date", "channel", "conversion_event"], ["conversions", "leads"], group="CRO and Revenue"),
    "revenue": {"key": "revenue", "label": "Revenue", "kind": "union", "group": "CRO and Revenue",
                "description": "Attributed revenue where measured: site conversion value (last touch) and CRM closed-won deals (first touch), by day, "
                               "channel and landing page. Each row names its source; currencies are as reported.",
                "parts": [("site", ["revenue"]), ("crm", ["crm_revenue"])],
                "columns": [_c("date", "Date", "DATE"), _c("source_system", "Source", "STRING", desc="site or crm"), _c("channel", "Channel", "STRING"),
                            _c("page", "Landing page", "STRING"), _c("revenue", "Revenue", "NUMBER", kind="metric", unit="currency")]},
}
SENSITIVE = {"conversions", "revenue"}



def columns(key: str) -> List[Dict[str, Any]]:
    from app.bi.catalog import DIMENSIONS, METRICS

    d = DATASETS[key]
    if d["kind"] != "engine":
        return d["columns"]
    out = [_c(x, DIMENSIONS[x]["label"], "DATE" if x == "date" else "STRING", desc=DIMENSIONS[x].get("description", "")) for x in d["dims"]]
    for m in d["metrics"]:
        mm = METRICS[m]
        out.append(_c(m, mm["label"], "NUMBER", kind="metric", unit=mm["unit"], desc=mm["definition"]))
    return out + d["extra"]


def schema(key: str, version: str = "v1") -> Dict[str, Any]:
    if version not in SCHEMA_VERSIONS:
        raise FeedError(404, "UnknownVersion", f"Schema version {version} does not exist. Available: {', '.join(SCHEMA_VERSIONS)}.")
    if key not in DATASETS:
        raise FeedError(404, "UnknownDataset", f"Unknown dataset {key}.")
    cols = columns(key)
    fp = hashlib.sha256(json.dumps(cols, sort_keys=True).encode()).hexdigest()[:16]
    d = DATASETS[key]
    return {"dataset": key, "label": d["label"], "description": d["description"], "group": d.get("group"), "schema_version": version,
            "version_status": SCHEMA_VERSIONS[version]["status"], "fingerprint": fp, "columns": cols, "date_column": _date_col(key),
            "sensitive": key in SENSITIVE, "key_columns": [c["name"] for c in cols if c["kind"] == "dimension"]}


def _date_col(key: str) -> str:
    return "window_end" if key == "organic_search" else "date"


def catalog(principal: Optional[auth.Principal] = None) -> List[Dict[str, Any]]:
    allowed = None
    if principal is not None:
        from app.bi import engine

        allowed = engine.allowed_datasets(principal.user(), principal.org_id)
    out = []
    for k, d in DATASETS.items():
        ok = True
        if allowed is not None and k in SENSITIVE:
            ok = bool(allowed.get("conversions"))
        out.append({"key": k, "label": d["label"], "description": d["description"], "group": d.get("group"), "schema_version": "v1",
                    "sensitive": k in SENSITIVE, "allowed": ok})
    return out


# ------------------------------------------------------------------------------ rows
def resolve_range(start: Optional[str], end: Optional[str]) -> Tuple[date, date]:
    today = datetime.now(timezone.utc).date()
    try:
        e = date.fromisoformat(end[:10]) if end else today + timedelta(days=1)
        s = date.fromisoformat(start[:10]) if start else e - timedelta(days=DEFAULT_DAYS)
    except ValueError:
        raise FeedError(400, "InvalidDate", "Dates must be YYYY-MM-DD.")
    if s >= e:
        raise FeedError(400, "InvalidDate", "start must be before end (end is exclusive).")
    if (e - s).days > MAX_DAYS:
        raise FeedError(400, "RangeTooLarge", f"A request covers at most {MAX_DAYS} days; page through longer histories with several ranges.")
    return s, e


def _row_id(key: str, row: Dict[str, Any], key_cols: List[str]) -> str:
    raw = "|".join(str(row.get(c)) for c in key_cols) or json.dumps(row, sort_keys=True, default=str)
    return hashlib.sha1(f"{key}|{raw}".encode()).hexdigest()[:20]


def _engine_rows(org: str, project: Dict[str, Any], p: auth.Principal, d: Dict[str, Any], s: date, e: date) -> Dict[str, Any]:
    from app.bi import engine

    plan = {"metrics": d["metrics"], "dimensions": d["dims"], "filters": d["filters"],
            "date_range": {"preset": "custom", "start": s.isoformat(), "end": (e - timedelta(days=1)).isoformat()}, "limit": 200000,
            "granularity": "day", "sort": None}
    res = engine.execute(org, project, plan, user=p.user(), with_references=False, max_limit=200000)
    rows = []
    for r in res["rows"]:
        row = {k: (None if r.get(k) == engine.NOT_SET else r.get(k)) for k in d["dims"] + d["metrics"]}
        if d["key"] == "ai_visibility":
            row["mentions"] = (r.get("ai_visibility_pct__basis") or {}).get("numerator")
        rows.append(row)
    return {"rows": rows, "coverage": res["coverage"], "warnings": res["warnings"]}


def _record_rows(org: str, project: Dict[str, Any], d: Dict[str, Any], s: date, e: date) -> Dict[str, Any]:
    from app.bi import sources

    si, ei = f"{s.isoformat()}T00:00:00+00:00", f"{e.isoformat()}T00:00:00+00:00"
    names = [c["name"] for c in d["columns"]]
    if d["source"] == "link_events":
        return _link_events(org, project, s, e)
    if d["source"] == "search_console":
        res = sources.search_console(org, project, si, ei, dims=["keyword"], days=(e - s).days)
        win = res.get("window") or {}
        rows = [{"window_start": (win.get("start") or "")[:10] or None, "window_end": (win.get("end") or "")[:10] or None, "query": r.get("keyword"),
                 "clicks": r.get("clicks"), "impressions": r.get("impressions"),
                 "ctr": round(r["clicks"] / r["impressions"] * 100, 2) if r.get("impressions") else None, "position": r.get("position")}
                for r in res["rows"]]
    else:
        res = sources.FETCHERS[d["source"]](org, project, si, ei, dims=[])
        rows = [{k: r.get(k) for k in names} for r in res["rows"]]
        for r in rows:
            for c in d["columns"]:
                if c["type"] == "BOOLEAN" and r.get(c["name"]) is not None:
                    r[c["name"]] = bool(r[c["name"]])
    cov = [{"dataset": d["source"], "label": d["label"], "status": res["status"], "reason": res.get("reason"), "rows_scanned": res.get("rows_scanned"),
            "last_data_at": res.get("last_data_at"), "window": res.get("window")}]
    return {"rows": rows, "coverage": cov, "warnings": list(res.get("notes") or []) + ([res["reason"]] if res.get("reason") and not rows else [])}


def _link_events(org: str, project: Dict[str, Any], s: date, e: date) -> Dict[str, Any]:
    from app.research import warehouse as wh

    dom = wh.host(project.get("primary_domain"))
    scopes = wh.readable_scopes(org)
    rows: List[Dict[str, Any]] = []
    last = None
    if dom and scopes:
        with wh.connect() as conn:
            got = conn.all(f"SELECT source_url, target_url, source_domain, anchor, dofollow, source_domain_rank, provider_first_seen, provider_last_seen, "
                           f"is_lost, last_verified, source FROM link_edges WHERE target_domain=? AND scope IN ({wh._in(scopes)}) "
                           f"AND ((provider_first_seen>=? AND provider_first_seen<?) OR (is_lost=1 AND COALESCE(last_verified, provider_last_seen)>=? "
                           f"AND COALESCE(last_verified, provider_last_seen)<?)) LIMIT 200000",
                           (dom, *scopes, s.isoformat(), e.isoformat(), s.isoformat(), e.isoformat()))
        for r in got:
            base = {"source_url": r["source_url"], "source_domain": r["source_domain"], "target_url": r["target_url"], "anchor": r.get("anchor"),
                    "dofollow": None if r.get("dofollow") is None else bool(r["dofollow"]), "domain_rank": r.get("source_domain_rank"), "source": r.get("source")}
            fs = str(r.get("provider_first_seen") or "")[:10]
            if fs and s.isoformat() <= fs < e.isoformat():
                rows.append({"date": fs, "event": "new", **base})
            lost = str(r.get("last_verified") or r.get("provider_last_seen") or "")[:10]
            if r.get("is_lost") and lost and s.isoformat() <= lost < e.isoformat():
                rows.append({"date": lost, "event": "lost", **base})
            last = max(last or "", fs, lost)
    status = "MEASURED" if rows else ("NOT_MEASURED" if dom and scopes else "NOT_CONNECTED")
    reason = None if rows else ("No new or lost links in this period." if scopes else "No link-index data has been collected for this organisation.")
    return {"rows": rows, "coverage": [{"dataset": "backlinks", "label": "Backlinks", "status": status, "reason": reason, "rows_scanned": len(rows),
                                        "last_data_at": last or None}],
            "warnings": ["Backlink data is an estimate from a third-party link index."] + ([reason] if reason else [])}


def _union_rows(org: str, project: Dict[str, Any], p: auth.Principal, s: date, e: date) -> Dict[str, Any]:
    from app.bi import engine

    rows, cov, warns = [], [], []
    rng = {"preset": "custom", "start": s.isoformat(), "end": (e - timedelta(days=1)).isoformat()}
    for src, metrics in (("site", "revenue"), ("crm", "crm_revenue")):
        res = engine.execute(org, project, {"metrics": [metrics], "dimensions": ["date", "channel", "page"], "date_range": rng, "limit": 200000,
                                            "granularity": "day"}, user=p.user(), with_references=False, max_limit=200000)
        for r in res["rows"]:
            if r.get(metrics) is None:
                continue
            rows.append({"date": r["date"], "source_system": src, "channel": None if r["channel"] == engine.NOT_SET else r["channel"],
                         "page": None if r["page"] == engine.NOT_SET else r["page"], "revenue": r[metrics]})
        cov += res["coverage"]
        warns += res["warnings"]
    return {"rows": rows, "coverage": cov, "warnings": list(dict.fromkeys(warns))}


def compute(p: auth.Principal, project: Dict[str, Any], key: str, s: date, e: date) -> Dict[str, Any]:
    from app.bi import engine

    if key not in DATASETS:
        raise FeedError(404, "UnknownDataset", f"Unknown dataset {key}.")
    if key in SENSITIVE:
        try:
            engine.check_access(p.user(), p.org_id, ["conversions"])
        except engine.AccessDenied as exc:
            raise FeedError(403, "Forbidden", str(exc))
    ck = (p.org_id, project["project_id"], key, s.isoformat(), e.isoformat(), p.role)
    hit = _CACHE.get(ck)
    if hit and time.time() - hit[0] < CACHE_TTL_S:
        return hit[1]
    d = DATASETS[key]
    try:
        if d["kind"] == "engine":
            out = _engine_rows(p.org_id, project, p, d, s, e)
        elif d["kind"] == "union":
            out = _union_rows(p.org_id, project, p, s, e)
        else:
            out = _record_rows(p.org_id, project, d, s, e)
    except engine.AccessDenied as exc:
        raise FeedError(403, "Forbidden", str(exc))
    sch = schema(key)
    date_col = sch["date_column"]
    out["rows"].sort(key=lambda r: (str(r.get(date_col) or ""), *[str(r.get(c) or "") for c in sch["key_columns"]]))
    for r in out["rows"]:
        r["row_id"] = _row_id(key, r, sch["key_columns"])
    out["etag"] = hashlib.sha256(json.dumps(out["rows"], sort_keys=True, default=str).encode()).hexdigest()[:32]
    out["freshness"] = max((c.get("last_data_at") or "" for c in out["coverage"]), default="") or None
    out["computed_at"] = store.now()
    if len(_CACHE) > 500:
        _CACHE.clear()
    _CACHE[ck] = (time.time(), out)
    return out


def project_for(p: auth.Principal, project_id: str) -> Dict[str, Any]:
    from app.workspace.store import ProjectNotFound, get_registry

    if not p.allows_project(project_id):
        raise FeedError(403, "Forbidden", "This token is not allowed to read that project.")
    try:
        return get_registry().get_project(p.org_id, project_id)  # org comes from the token, never from the request
    except ProjectNotFound:
        raise FeedError(404, "NotFound", "Project not found.")


def projects(p: auth.Principal) -> List[Dict[str, Any]]:
    from app.workspace.store import get_registry

    out = []
    for pr in get_registry().list_projects(p.org_id):
        if p.allows_project(pr["project_id"]):
            out.append({"project_id": pr["project_id"], "name": pr.get("name") or pr.get("primary_domain"), "domain": pr.get("primary_domain")})
    return out


def log(p: Optional[auth.Principal], org: Optional[str], client: str, protocol: str, status: int, *, project_id: Optional[str] = None,
        dataset: Optional[str] = None, rows: int = 0, error: Optional[str] = None, t0: Optional[float] = None) -> None:
    if not (org or p):
        return
    store.insert("ig_feed_log", {"log_id": store.new_id("igf"), "org_id": org or p.org_id, "token_id": p.token_id if p else None,  # type: ignore[union-attr]
                                 "client": client[:120], "project_id": project_id, "dataset": dataset, "schema_version": "v1", "protocol": protocol,
                                 "status": status, "rows": rows, "error": (error or "")[:300] or None,
                                 "duration_ms": int((time.monotonic() - t0) * 1000) if t0 else None, "created_at": store.now()})


def page(p: auth.Principal, out: Dict[str, Any], offset: int, size: int, fields: Optional[List[str]], key: str) -> List[Dict[str, Any]]:
    cols = {c["name"] for c in columns(key)} | {"row_id"}
    if fields:
        bad = [f for f in fields if f not in cols]
        if bad:
            raise FeedError(400, "UnknownField", f"Unknown field(s): {', '.join(bad)}.")
    left = auth.rows_left(p)
    if left <= 0:
        raise FeedError(429, "QuotaExceeded", f"The daily row quota of {p.daily_rows:,} rows for this credential is used up; it resets at 00:00 UTC.")
    chunk = out["rows"][offset:offset + min(size, left)]
    if fields:
        chunk = [{k: r.get(k) for k in fields} for r in chunk]
    auth.count_rows(p, len(chunk))
    return chunk


# ------------------------------------------------------------------------------ OData v4
EDM = {"STRING": "Edm.String", "NUMBER": "Edm.Double", "DATE": "Edm.Date", "DATETIME": "Edm.DateTimeOffset", "BOOLEAN": "Edm.Boolean"}
NS = "Dristik.Feeds.V1"


def entity_set(key: str) -> str:
    return "".join(x.capitalize() for x in key.split("_"))


SET_TO_KEY = {entity_set(k): k for k in DATASETS}


def metadata_xml(allowed: List[str]) -> str:
    from xml.sax.saxutils import escape, quoteattr

    types, sets = [], []
    for k in allowed:
        props = ['<Property Name="row_id" Type="Edm.String" Nullable="false"/>']
        for c in columns(k):
            props.append(f'<Property Name={quoteattr(c["name"])} Type="{EDM[c["type"]]}"/>')
        types.append(f'<EntityType Name="{entity_set(k)}Row"><Key><PropertyRef Name="row_id"/></Key>{"".join(props)}</EntityType>')
        sets.append(f'<EntitySet Name="{entity_set(k)}" EntityType="{NS}.{entity_set(k)}Row">'
                    f'<Annotation Term="Org.OData.Core.V1.Description" String={quoteattr(escape(DATASETS[k]["description"]))}/></EntitySet>')
    return ('<?xml version="1.0" encoding="utf-8"?><edmx:Edmx Version="4.0" xmlns:edmx="http://docs.oasis-open.org/odata/ns/edmx">'
            f'<edmx:DataServices><Schema Namespace="{NS}" xmlns="http://docs.oasis-open.org/odata/ns/edm">{"".join(types)}'
            f'<EntityContainer Name="Feeds">{"".join(sets)}</EntityContainer></Schema></edmx:DataServices></edmx:Edmx>')


_CMP = re.compile(r"^\s*([a-z_]+)\s+(eq|ne|ge|gt|le|lt)\s+(.+?)\s*$")
_STR_FN = re.compile(r"^\s*(contains|startswith|endswith)\s*\(\s*([a-z_]+)\s*,\s*('(?:''|[^'])*')\s*\)\s*$", re.IGNORECASE)


def _literal(raw: str) -> Any:
    raw = raw.strip()
    if raw.startswith("'") and raw.endswith("'") and len(raw) >= 2:
        return raw[1:-1].replace("''", "'")
    if raw in ("true", "false"):
        return raw == "true"
    if raw == "null":
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}(T[\d:.]+(Z|[+-]\d{2}:\d{2})?)?", raw):
        return raw[:10]
    if re.fullmatch(r"-?\d+(\.\d+)?", raw):
        return float(raw)
    raise FeedError(400, "BadFilter", f"Unsupported literal in $filter: {raw[:40]}")


def _parse_atom(atom: str, names: Dict[str, Any]) -> Tuple[str, str, Any]:
    s = atom.strip()
    while s.startswith("(") and s.endswith(")") and len(s) >= 2:
        s = s[1:-1].strip()
    fm = _STR_FN.match(s)
    if fm and fm.group(2) in names:
        return (fm.group(2), fm.group(1).lower(), _literal(fm.group(3)))
    m = _CMP.match(s)
    if m and m.group(1) in names:
        return (m.group(1), m.group(2), _literal(m.group(3)))
    raise FeedError(
        400,
        "BadFilter",
        f"Supported $filter: <col> eq|ne|ge|gt|le|lt <val> or contains/startswith/endswith(<col>,'<val>') joined with 'and'/'or'. Could not use: {atom[:60]}",
    )


def parse_filter(expr: Optional[str], key: str) -> List[Tuple[str, str, Any]]:
    """Safe OData $filter subset supporting comparisons, contains/startswith/endswith, 'and', and 'or'.
    Never uses eval; rejects unknown columns or syntax with 400 BadFilter."""
    if not expr:
        return []
    if len(expr) > 2000:
        raise FeedError(400, "BadFilter", "$filter is too long.")
    names = {c["name"]: c for c in columns(key)}
    top = expr.strip()
    if top.startswith("(") and top.endswith(")") and top.count("(") == 1 and top.count(")") == 1:
        top = top[1:-1].strip()
    parts = re.split(r"\s+and\s+", top, flags=re.IGNORECASE)
    out: List[Tuple[str, str, Any]] = []
    for part in parts:
        cleaned = part.strip()
        if cleaned.startswith("(") and cleaned.endswith(")"):
            cleaned = cleaned[1:-1].strip()
        or_parts = re.split(r"\s+or\s+", cleaned, flags=re.IGNORECASE)
        if len(or_parts) > 1:
            out.append(("__or__", "or", [_parse_atom(op_part, names) for op_part in or_parts]))
        else:
            out.append(_parse_atom(cleaned, names))
    return out


def range_from_filter(conds: List[Tuple[str, str, Any]], key: str) -> Tuple[Optional[str], Optional[str]]:
    dc = _date_col(key)
    start = end = None
    for col, op, v in conds:
        if col != dc or not isinstance(v, str) or op not in ("eq", "ge", "gt", "le", "lt"):
            continue
        d = date.fromisoformat(v)
        if op in ("ge", "eq"):
            start = max(start or d, d)
        if op == "gt":
            start = max(start or d, d + timedelta(days=1))
        if op == "lt":
            end = min(end or d, d)
        if op in ("le", "eq"):
            end = min(end or d + timedelta(days=1), d + timedelta(days=1))
    return (start.isoformat() if start else None, end.isoformat() if end else None)


def apply_filter(rows: List[Dict[str, Any]], conds: List[Tuple[str, str, Any]]) -> List[Dict[str, Any]]:
    ops: Dict[str, Callable[[Any, Any], bool]] = {
        "eq": lambda a, b: a == b,
        "ne": lambda a, b: a != b,
        "ge": lambda a, b: a is not None and a >= b,
        "gt": lambda a, b: a is not None and a > b,
        "le": lambda a, b: a is not None and a <= b,
        "lt": lambda a, b: a is not None and a < b,
        "contains": lambda a, b: isinstance(a, str) and isinstance(b, str) and b.lower() in a.lower(),
        "startswith": lambda a, b: isinstance(a, str) and isinstance(b, str) and a.lower().startswith(b.lower()),
        "endswith": lambda a, b: isinstance(a, str) and isinstance(b, str) and a.lower().endswith(b.lower()),
    }

    def norm(v: Any) -> Any:
        return v[:10] if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", v) else v

    def match_atom(row: Dict[str, Any], col: str, op: str, v: Any) -> bool:
        try:
            return ops[op](norm(row.get(col)), v)
        except TypeError:
            raise FeedError(400, "BadFilter", f"Cannot compare {col} with that value.")

    out = rows
    for col, op, v in conds:
        if col == "__or__" and op == "or":
            out = [r for r in out if any(match_atom(r, c, o, val) for c, o, val in v)]
        else:
            out = [r for r in out if match_atom(r, col, op, v)]
    return out


def order(rows: List[Dict[str, Any]], spec: Optional[str], key: str) -> List[Dict[str, Any]]:
    if not spec:
        return rows
    names = {c["name"] for c in columns(key)} | {"row_id"}
    for part in reversed([x.strip() for x in spec.split(",") if x.strip()][:3]):
        bits = part.split()
        if bits[0] not in names or (len(bits) > 1 and bits[1].lower() not in ("asc", "desc")):
            raise FeedError(400, "BadOrderBy", f"Unsupported $orderby: {part[:40]}")
        rev = len(bits) > 1 and bits[1].lower() == "desc"
        rows = sorted(rows, key=lambda r: (r.get(bits[0]) is None, r.get(bits[0]) if r.get(bits[0]) is not None else 0), reverse=rev)
    return rows


# ------------------------------------------------------------------------------ Looker Studio community connector source
LOOKER_FILES = ("Code.gs", "appsscript.json", "README.md")


def looker_connector(api_base: str, app_url: str) -> Dict[str, str]:
    from pathlib import Path

    root = Path(__file__).parent / "looker_studio"
    out = {}
    for name in LOOKER_FILES:
        out[name] = ((root / name).read_text(encoding="utf-8").replace("__DRISTIK_API_BASE__", api_base.rstrip("/"))
                     .replace("__DRISTIK_APP_URL__", app_url.rstrip("/")))
    return out
