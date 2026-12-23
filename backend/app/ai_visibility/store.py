"""Storage for AI visibility monitoring.

* ``project_prompts`` (shared with the Prompt Lab) is extended in place, so existing prompts keep
  their ids. A prompt's id never changes; editing its text bumps ``version`` and is recorded in
  ``project_prompt_changes``. Every observation stores the prompt version it ran, so comparisons
  can tell a changed question from a changed answer.
* ``ai_visibility_observations`` is append-only: one row per (prompt, engine, location) attempt,
  including attempts that failed or could not run, so coverage is always measurable.
* ``ai_visibility_runs`` is the execution history.
"""
from __future__ import annotations

import json
import sqlite3
from app.db.compat import connect as db_connect
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional, Sequence

_OBSERVATION_COLUMNS = {
    "req_region": "TEXT",
    "sent_prompt": "TEXT",
    "prompt_variant": "TEXT",
    "geo_verification_json": "TEXT",
    "sources_json": "TEXT",
    "retrieval_telemetry": "TEXT",
    "text_links_json": "TEXT",
}

_PROMPT_COLUMNS = {
    "variants_json": "TEXT NOT NULL DEFAULT '{}'",
    "enabled": "INTEGER NOT NULL DEFAULT 1",
    "priority": "TEXT NOT NULL DEFAULT 'medium'",
    "tags_json": "TEXT NOT NULL DEFAULT '[]'",
    "campaign": "TEXT NOT NULL DEFAULT ''",
    "engines_json": "TEXT NOT NULL DEFAULT '[]'",
    "locations_json": "TEXT NOT NULL DEFAULT '[]'",
    "source": "TEXT NOT NULL DEFAULT 'manual'",
    "version": "INTEGER NOT NULL DEFAULT 1",
    "updated_at": "TEXT",
    "last_run_at": "TEXT",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS project_prompts (
    prompt_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    prompt_text TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'commercial',
    intent TEXT NOT NULL DEFAULT 'commercial_investigation',
    market TEXT NOT NULL DEFAULT 'US',
    language TEXT NOT NULL DEFAULT 'en',
    tracking_frequency TEXT NOT NULL DEFAULT 'weekly',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_proj_prompts ON project_prompts(org_id, project_id, created_at DESC);
CREATE TABLE IF NOT EXISTS project_prompt_changes (
    change_id TEXT PRIMARY KEY,
    prompt_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    prompt_text TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    changed_fields_json TEXT NOT NULL,
    changed_by TEXT,
    changed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_prompt_changes ON project_prompt_changes(org_id, project_id, prompt_id, changed_at);
CREATE TABLE IF NOT EXISTS ai_visibility_runs (
    run_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    trigger TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    planned INTEGER NOT NULL DEFAULT 0,
    succeeded INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    unavailable INTEGER NOT NULL DEFAULT 0,
    empty INTEGER NOT NULL DEFAULT 0,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_aiv_runs ON ai_visibility_runs(org_id, project_id, started_at);
CREATE TABLE IF NOT EXISTS ai_visibility_observations (
    observation_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    prompt_id TEXT NOT NULL,
    prompt_version INTEGER NOT NULL,
    prompt_text TEXT NOT NULL,
    category TEXT NOT NULL,
    engine_key TEXT NOT NULL,
    method_id TEXT,
    collection TEXT,
    model_version TEXT,
    status TEXT NOT NULL,
    error TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL,
    location_key TEXT NOT NULL,
    req_country TEXT,
    req_city TEXT,
    req_language TEXT,
    geo_status TEXT NOT NULL,
    verified_geo_json TEXT,
    answer_present INTEGER NOT NULL DEFAULT 0,
    raw_content TEXT NOT NULL DEFAULT '',
    citations_json TEXT NOT NULL DEFAULT '[]',
    brand_mentioned INTEGER,
    brand_recommended INTEGER,
    brand_position INTEGER,
    brand_list_rank INTEGER,
    brand_cited INTEGER,
    brand_citation_position INTEGER,
    sentiment TEXT,
    sentiment_score REAL,
    extraction_json TEXT,
    provider_metadata_json TEXT,
    observed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_aiv_obs_time ON ai_visibility_observations(org_id, project_id, observed_at);
CREATE INDEX IF NOT EXISTS idx_aiv_obs_prompt ON ai_visibility_observations(org_id, project_id, prompt_id, engine_key, observed_at);
CREATE TABLE IF NOT EXISTS ai_visibility_citations (
    citation_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    observation_id TEXT NOT NULL,
    run_id TEXT,
    prompt_id TEXT NOT NULL,
    prompt_version INTEGER,
    engine_key TEXT NOT NULL,
    location_key TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    url TEXT NOT NULL,
    canonical_url TEXT NOT NULL,
    canonical_status TEXT NOT NULL,
    domain TEXT NOT NULL,
    root_domain TEXT,
    title TEXT,
    source_snippet TEXT,
    answer_segments_json TEXT NOT NULL DEFAULT '[]',
    state TEXT NOT NULL,
    retrieval_state TEXT NOT NULL,
    position INTEGER,
    position_basis TEXT,
    retrieval_rank INTEGER,
    citation_type TEXT,
    citation_role TEXT,
    passage_count INTEGER NOT NULL DEFAULT 0,
    origins_json TEXT NOT NULL DEFAULT '[]',
    category_at_observation TEXT,
    ownership TEXT NOT NULL,
    competitor_host TEXT,
    brand_mentioned INTEGER,
    brand_cited INTEGER,
    competitors_mentioned_json TEXT NOT NULL DEFAULT '[]',
    competitors_cited_json TEXT NOT NULL DEFAULT '[]',
    retrieval_telemetry TEXT NOT NULL DEFAULT 'not_exposed',
    provenance TEXT NOT NULL DEFAULT 'provider_structured'
);
CREATE INDEX IF NOT EXISTS idx_aivc_time ON ai_visibility_citations(org_id, project_id, observed_at);
CREATE INDEX IF NOT EXISTS idx_aivc_url ON ai_visibility_citations(org_id, project_id, canonical_url, observed_at);
CREATE INDEX IF NOT EXISTS idx_aivc_domain ON ai_visibility_citations(org_id, project_id, domain, observed_at);
CREATE INDEX IF NOT EXISTS idx_aivc_obs ON ai_visibility_citations(observation_id);
CREATE TABLE IF NOT EXISTS ai_visibility_settings (
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 0,
    engines_json TEXT NOT NULL DEFAULT '[]',
    localize_api_prompts INTEGER NOT NULL DEFAULT 0,
    max_observations_per_run INTEGER NOT NULL DEFAULT 150,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id)
);
"""

_migrated: set = set()
_migrate_lock = threading.Lock()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_schema(conn: sqlite3.Connection, db_path: str) -> None:
    with _migrate_lock:
        if db_path in _migrated:
            return
        conn.executescript(_SCHEMA)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(project_prompts)")}
        for name, ddl in _PROMPT_COLUMNS.items():
            if name not in cols:
                conn.execute(f"ALTER TABLE project_prompts ADD COLUMN {name} {ddl}")
        ocols = {r[1] for r in conn.execute("PRAGMA table_info(ai_visibility_observations)")}
        for name, ddl in _OBSERVATION_COLUMNS.items():
            if name not in ocols:
                conn.execute(f"ALTER TABLE ai_visibility_observations ADD COLUMN {name} {ddl}")
        scols = {r[1] for r in conn.execute("PRAGMA table_info(ai_visibility_settings)")}
        if "enrich_sources" not in scols:
            conn.execute("ALTER TABLE ai_visibility_settings ADD COLUMN enrich_sources INTEGER NOT NULL DEFAULT 1")
        conn.commit()
        _migrated.add(db_path)


def db_path() -> str:
    from app.workspace.store import get_registry

    return get_registry().db_path


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = db_path()
    conn = db_connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        ensure_schema(conn, path)
        yield conn
        conn.commit()
    finally:
        conn.close()


# ------------------------------------------------------------------------------ locations
def normalize_location(loc: Optional[Dict[str, Any]], default_country: str = "US", default_language: str = "en") -> Dict[str, Any]:
    """{country, region, city, language}. Registered cities and regions take their canonical
    spelling (and a city its region) from the geographic registry."""
    from app.ai_visibility import geo_registry

    loc = loc or {}
    country = str(loc.get("country") or default_country or "US").strip().upper()[:2]
    if len(country) != 2 or not country.isalpha():
        raise ValueError(f"Country must be a two-letter code, got '{loc.get('country')}'.")
    city = str(loc.get("city") or "").strip()[:80]
    region = str(loc.get("region") or "").strip()[:80]
    language = str(loc.get("language") or default_language or "en").strip().lower()[:5]
    if city:
        hit = geo_registry.find_city(country, city)
        if hit:
            city, region = hit["name"], region or hit["region"]
    if region:
        region = geo_registry.find_region(country, region) or region
    out = {"country": country, "city": city, "language": language}
    if region:
        out["region"] = region
    return out


def location_key(loc: Dict[str, Any]) -> str:
    """country|place|language. The place is the city, or ``@region`` for a region-wide location."""
    city = (loc.get("city") or "").lower()
    place = city or (f"@{(loc.get('region') or '').lower()}" if loc.get("region") else "")
    return f"{loc.get('country', '').upper()}|{place}|{(loc.get('language') or '').lower()}"


def location_label(loc: Dict[str, Any]) -> str:
    if loc.get("city"):
        place = f"{loc['city']}, {loc['region']}, {loc['country']}" if loc.get("region") else f"{loc['city']}, {loc['country']}"
    elif loc.get("region"):
        place = f"{loc['region']}, {loc['country']}"
    else:
        place = loc.get("country") or "—"
    return f"{place} ({loc.get('language') or 'en'})"


# ------------------------------------------------------------------------------ prompts
# Categories written by the Prompt Lab before monitoring existed.
LEGACY_CATEGORIES = {"commercial": "commercial_investigation", "informational_query": "informational",
                     "brand": "brand_awareness", "comparison": "competitor_comparison", "local_query": "local"}


def prompt_row(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    d["category"] = LEGACY_CATEGORIES.get(d.get("category") or "", d.get("category") or "custom")
    locs = json.loads(d.pop("locations_json") or "[]")
    if not locs:
        locs = [normalize_location({"country": d.get("market") or "US", "language": d.get("language") or "en"})]
    return {
        "prompt_id": d["prompt_id"], "project_id": d["project_id"], "prompt_text": d["prompt_text"],
        "category": d["category"], "intent": d.get("intent"), "priority": d.get("priority") or "medium",
        "tags": json.loads(d.pop("tags_json") or "[]"), "campaign": d.get("campaign") or "",
        "engines": json.loads(d.pop("engines_json") or "[]"), "locations": locs,
        "tracking_frequency": d.get("tracking_frequency") or "weekly", "enabled": bool(d.get("enabled", 1)),
        "source": d.get("source") or "manual", "version": int(d.get("version") or 1),
        "created_at": d["created_at"], "updated_at": d.get("updated_at") or d["created_at"],
        "last_run_at": d.get("last_run_at"), "market": d.get("market"), "language": d.get("language"),
        "variants": json.loads(d.get("variants_json") or "{}"),
    }


def get_prompt(org_id: str, project_id: str, prompt_id: str) -> Optional[Dict[str, Any]]:
    with connect() as conn:
        r = conn.execute("SELECT * FROM project_prompts WHERE org_id = ? AND project_id = ? AND prompt_id = ? "
                         "AND is_active = 1", (org_id, project_id, prompt_id)).fetchone()
    return prompt_row(r) if r else None


def list_prompts(org_id: str, project_id: str, *, enabled_only: bool = False) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM project_prompts WHERE org_id = ? AND project_id = ? AND is_active = 1"
    if enabled_only:
        sql += " AND enabled = 1"
    with connect() as conn:
        rows = conn.execute(sql + " ORDER BY created_at", (org_id, project_id)).fetchall()
    return [prompt_row(r) for r in rows]


def prompt_versions(org_id: str, project_id: str, prompt_id: str) -> List[Dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM project_prompt_changes WHERE org_id = ? AND project_id = ? AND prompt_id = ? "
                            "ORDER BY changed_at", (org_id, project_id, prompt_id)).fetchall()
    return [{"version": r["version"], "prompt_text": r["prompt_text"], "changed_fields": json.loads(r["changed_fields_json"]),
             "snapshot": json.loads(r["snapshot_json"]), "changed_by": r["changed_by"], "changed_at": r["changed_at"]}
            for r in rows]


# ------------------------------------------------------------------------------ settings
DEFAULT_SETTINGS = {"enabled": False, "engines": [], "localize_api_prompts": False, "max_observations_per_run": 150,
                    "enrich_sources": True}


def settings(org_id: str, project_id: str) -> Dict[str, Any]:
    with connect() as conn:
        r = conn.execute("SELECT * FROM ai_visibility_settings WHERE org_id = ? AND project_id = ?",
                         (org_id, project_id)).fetchone()
    if not r:
        return dict(DEFAULT_SETTINGS)
    return {"enabled": bool(r["enabled"]), "engines": json.loads(r["engines_json"] or "[]"),
            "localize_api_prompts": bool(r["localize_api_prompts"]),
            "max_observations_per_run": int(r["max_observations_per_run"]),
            "enrich_sources": bool(r["enrich_sources"]) if "enrich_sources" in r.keys() else True}


def save_settings(org_id: str, project_id: str, values: Dict[str, Any]) -> Dict[str, Any]:
    from app.ai_visibility.engines import ENGINES

    cur = settings(org_id, project_id)
    for k, v in values.items():
        if v is None or k not in DEFAULT_SETTINGS:
            continue
        if k == "engines":
            unknown = [e for e in v if e not in ENGINES]
            if unknown:
                raise ValueError(f"Unknown engine(s): {', '.join(unknown)}.")
            cur[k] = list(dict.fromkeys(v))
        elif k == "max_observations_per_run":
            n = int(v)
            if not 1 <= n <= 2000:
                raise ValueError("max_observations_per_run must be between 1 and 2000.")
            cur[k] = n
        else:
            cur[k] = bool(v)
    with connect() as conn:
        conn.execute(
            "INSERT INTO ai_visibility_settings (org_id, project_id, enabled, engines_json, localize_api_prompts, "
            "max_observations_per_run, enrich_sources, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(org_id, project_id) DO UPDATE "
            "SET enabled = excluded.enabled, engines_json = excluded.engines_json, localize_api_prompts = "
            "excluded.localize_api_prompts, max_observations_per_run = excluded.max_observations_per_run, "
            "enrich_sources = excluded.enrich_sources, updated_at = excluded.updated_at",
            (org_id, project_id, int(cur["enabled"]), json.dumps(cur["engines"]), int(cur["localize_api_prompts"]),
             cur["max_observations_per_run"], int(cur["enrich_sources"]), now_iso()))
    return cur


def enabled_projects() -> List[tuple]:
    with connect() as conn:
        return [(r["org_id"], r["project_id"]) for r in
                conn.execute("SELECT org_id, project_id FROM ai_visibility_settings WHERE enabled = 1").fetchall()]


# ------------------------------------------------------------------------------ runs
def start_run(org_id: str, project_id: str, trigger: str, planned: int) -> str:
    run_id = f"aivr_{uuid.uuid4().hex[:14]}"
    with connect() as conn:
        conn.execute("INSERT INTO ai_visibility_runs (run_id, org_id, project_id, trigger, status, started_at, planned) "
                     "VALUES (?, ?, ?, ?, 'RUNNING', ?, ?)", (run_id, org_id, project_id, trigger, now_iso(), planned))
    return run_id


def finish_run(run_id: str, counts: Dict[str, int], status: str, detail: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE ai_visibility_runs SET status = ?, finished_at = ?, succeeded = ?, failed = ?, unavailable = ?, "
                     "empty = ?, detail = ? WHERE run_id = ?",
                     (status, now_iso(), counts.get("SUCCESS", 0), counts.get("FAILED", 0), counts.get("UNAVAILABLE", 0),
                      counts.get("EMPTY", 0), detail[:500], run_id))


def fail_interrupted_runs(org_id: str, project_id: str) -> None:
    """Close runs whose process died. Call only while holding the project's run lease."""
    with connect() as conn:
        stuck = conn.execute("SELECT run_id FROM ai_visibility_runs WHERE org_id = ? AND project_id = ? AND status = 'RUNNING'",
                             (org_id, project_id)).fetchall()
        counts = {r["run_id"]: {c["status"]: c["n"] for c in conn.execute(
            "SELECT status, COUNT(*) AS n FROM ai_visibility_observations WHERE run_id = ? GROUP BY status", (r["run_id"],))} for r in stuck}
    for run_id, by_status in counts.items():
        finish_run(run_id, by_status, "FAILED", "The run was interrupted before it finished.")


def list_runs(org_id: str, project_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM ai_visibility_runs WHERE org_id = ? AND project_id = ? ORDER BY started_at DESC "
                            "LIMIT ?", (org_id, project_id, limit)).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------------------ observations
def record_observation(org_id: str, project_id: str, run_id: str, prompt: Dict[str, Any], location: Dict[str, Any],
                       result: Dict[str, Any], extraction: Optional[Dict[str, Any]], observed_at: str) -> str:
    oid = f"aivo_{uuid.uuid4().hex[:16]}"
    b = (extraction or {}).get("brand") or {}
    valid = result["status"] == "SUCCESS"

    def flag(key: str) -> Optional[int]:
        return int(bool(b.get(key))) if valid else None

    with connect() as conn:
        conn.execute(
            "INSERT INTO ai_visibility_observations (observation_id, org_id, project_id, run_id, prompt_id, prompt_version, "
            "prompt_text, category, engine_key, method_id, collection, model_version, status, error, attempts, latency_ms, "
            "location_key, req_country, req_city, req_language, geo_status, verified_geo_json, answer_present, raw_content, "
            "citations_json, brand_mentioned, brand_recommended, brand_position, brand_list_rank, brand_cited, "
            "brand_citation_position, sentiment, sentiment_score, extraction_json, provider_metadata_json, observed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (oid, org_id, project_id, run_id, prompt["prompt_id"], prompt["version"], prompt["prompt_text"],
             prompt["category"], result["engine_key"], result.get("method_id"), result.get("collection"),
             result.get("model_version"), result["status"], result.get("error"), result.get("attempts", 0),
             result.get("latency_ms"), location_key(location), location["country"], location.get("city") or None,
             location.get("language"), result.get("geo_status") or "NOT_CONTROLLED",
             json.dumps(result.get("verified_geo")) if result.get("verified_geo") else None,
             int(bool(result.get("answer_present"))), result.get("raw_content") or "",
             json.dumps((extraction or {}).get("citations") or []),
             flag("mentioned"), flag("recommended"), b.get("position") if valid else None,
             b.get("list_rank") if valid else None, flag("cited"), b.get("citation_position") if valid else None,
             b.get("sentiment") if valid else None, b.get("sentiment_score") if valid else None,
             json.dumps(extraction) if extraction else None,
             json.dumps(result.get("provider_metadata") or {}, default=str), observed_at))
        conn.execute("UPDATE ai_visibility_observations SET req_region = ?, sent_prompt = ?, prompt_variant = ?, "
                     "geo_verification_json = ? WHERE observation_id = ?",
                     (location.get("region") or None, result.get("sent_prompt"), result.get("prompt_variant"),
                      json.dumps(result.get("geo_verification"), default=str) if result.get("geo_verification") else None,
                      oid))
        if valid:
            conn.execute("UPDATE ai_visibility_observations SET sources_json = ?, retrieval_telemetry = ?, "
                         "text_links_json = ? WHERE observation_id = ?",
                         (json.dumps({"citations": result.get("citations") or [], "sources": result.get("sources") or []},
                                     default=str),
                          ((extraction or {}).get("source_normalization") or {}).get("retrieval_telemetry"),
                          json.dumps((extraction or {}).get("text_links") or []), oid))
    return oid


def observation_row(r: sqlite3.Row, *, full: bool = False) -> Dict[str, Any]:
    d = dict(r)
    ext = json.loads(d.pop("extraction_json") or "null")
    out = {k: d[k] for k in ("observation_id", "run_id", "prompt_id", "prompt_version", "prompt_text", "category",
                             "engine_key", "method_id", "collection", "model_version", "status", "error", "attempts",
                             "latency_ms", "location_key", "req_country", "req_city", "req_language", "geo_status",
                             "brand_position", "brand_list_rank", "brand_citation_position", "sentiment",
                             "sentiment_score", "observed_at")}
    for k in ("brand_mentioned", "brand_recommended", "brand_cited"):
        out[k] = None if d[k] is None else bool(d[k])
    out["answer_present"] = bool(d["answer_present"])
    out["verified_geo"] = json.loads(d["verified_geo_json"]) if d.get("verified_geo_json") else None
    out["citations"] = json.loads(d["citations_json"] or "[]")
    out["competitors"] = [{k: c.get(k) for k in ("name", "hostname", "mentioned", "position", "recommended", "cited",
                                                  "citation_position", "mention_count")}
                          for c in (ext or {}).get("competitors") or []]
    out["brand_mention_count"] = ((ext or {}).get("brand") or {}).get("mention_count")
    out["retrieval_telemetry"] = d.get("retrieval_telemetry")
    out["req_region"] = d.get("req_region")
    out["geo_verification"] = json.loads(d["geo_verification_json"]) if d.get("geo_verification_json") else None
    out["prompt_variant"] = d.get("prompt_variant")
    if full:
        out["raw_content"] = d["raw_content"]
        out["extraction"] = ext
        out["provider_metadata"] = json.loads(d.get("provider_metadata_json") or "{}")
        out["provider_sources"] = json.loads(d.get("sources_json") or "null")
        out["text_links"] = json.loads(d.get("text_links_json") or "[]")
        out["sent_prompt"] = d.get("sent_prompt")
    else:
        out["excerpt"] = (d["raw_content"] or "")[:280]
    return out


# What ``observation_row`` needs without the full answer and provider payloads: dashboards read thousands of rows.
_LIGHT_OBSERVATION = (
    "observation_id", "run_id", "prompt_id", "prompt_version", "prompt_text", "category", "engine_key", "method_id", "collection",
    "model_version", "status", "error", "attempts", "latency_ms", "location_key", "req_country", "req_region", "req_city",
    "req_language", "geo_status", "verified_geo_json", "geo_verification_json", "answer_present", "citations_json", "extraction_json",
    "brand_mentioned", "brand_recommended", "brand_cited", "brand_position", "brand_list_rank", "brand_citation_position",
    "sentiment", "sentiment_score", "retrieval_telemetry", "prompt_variant", "observed_at")


def query_observations(org_id: str, project_id: str, *, since: Optional[str] = None, until: Optional[str] = None,
                       prompt_ids: Optional[Sequence[str]] = None, engines: Optional[Sequence[str]] = None,
                       location_keys: Optional[Sequence[str]] = None, statuses: Optional[Sequence[str]] = None,
                       mentioned: Optional[bool] = None, limit: int = 20000, offset: int = 0,
                       full: bool = False) -> List[Dict[str, Any]]:
    cols = "*" if full else f"{', '.join(_LIGHT_OBSERVATION)}, substr(raw_content, 1, 280) AS raw_content"
    sql = f"SELECT {cols} FROM ai_visibility_observations WHERE org_id = ? AND project_id = ?"
    args: List[Any] = [org_id, project_id]
    if since:
        sql += " AND observed_at >= ?"
        args.append(since)
    if until:
        sql += " AND observed_at < ?"
        args.append(until)
    for col, values in (("prompt_id", prompt_ids), ("engine_key", engines), ("location_key", location_keys),
                        ("status", statuses)):
        if values:
            sql += f" AND {col} IN ({','.join('?' * len(values))})"
            args.extend(values)
    if mentioned is not None:
        sql += " AND brand_mentioned = ?"
        args.append(int(mentioned))
    sql += " ORDER BY observed_at DESC LIMIT ? OFFSET ?"
    args += [limit, offset]
    with connect() as conn:
        rows = conn.execute(sql, args).fetchall()
    return [observation_row(r, full=full) for r in rows]


def get_observation(org_id: str, project_id: str, observation_id: str) -> Optional[Dict[str, Any]]:
    with connect() as conn:
        r = conn.execute("SELECT * FROM ai_visibility_observations WHERE org_id = ? AND project_id = ? AND observation_id = ?",
                         (org_id, project_id, observation_id)).fetchone()
    return observation_row(r, full=True) if r else None


def last_observed(org_id: str, project_id: str) -> Dict[tuple, str]:
    """Latest attempt time per (prompt, engine, location), failed attempts included (they were scheduled)."""
    with connect() as conn:
        rows = conn.execute("SELECT prompt_id, engine_key, location_key, MAX(observed_at) AS at FROM ai_visibility_observations "
                            "WHERE org_id = ? AND project_id = ? GROUP BY prompt_id, engine_key, location_key",
                            (org_id, project_id)).fetchall()
    return {(r["prompt_id"], r["engine_key"], r["location_key"]): r["at"] for r in rows}


# ------------------------------------------------------------------------------ citations (one row per source)
CITED_STATES = ("cited_inline", "cited_footnote", "cited_legacy")


def record_citations(org_id: str, project_id: str, observation: Dict[str, Any], records: Sequence[Dict[str, Any]],
                     classes: Dict[str, Dict[str, Any]], extraction: Dict[str, Any], *,
                     retrieval_telemetry: str, provenance: str = "provider_structured") -> int:
    """Store every source of one answer with its role, position, category and the answer's context."""
    b = (extraction or {}).get("brand") or {}
    comps = (extraction or {}).get("competitors") or []
    mentioned = json.dumps(sorted(c["hostname"] for c in comps if c.get("mentioned") and c.get("hostname")))
    cited = json.dumps(sorted(c["hostname"] for c in comps if c.get("cited") and c.get("hostname")))
    rows = []
    for r in records:
        cls = classes.get(r["domain"]) or {}
        cat = cls.get("category") or "UNKNOWN"
        ownership = "owned" if cat == "OWNED" else "competitor" if cat == "COMPETITOR" else "third_party"
        rows.append((
            f"aivc_{uuid.uuid4().hex[:16]}", org_id, project_id, observation["observation_id"], observation.get("run_id"),
            observation["prompt_id"], observation.get("prompt_version"), observation["engine_key"],
            observation["location_key"], observation["observed_at"], r["url"], r["canonical_url"],
            r["canonical_status"], r["domain"], r.get("root_domain"), r.get("title") or None,
            r.get("source_snippet") or None, json.dumps(r.get("answer_segments") or []), r["state"],
            r["retrieval_state"], r.get("position"), r.get("position_basis"), r.get("retrieval_rank"),
            r.get("citation_type"), r.get("citation_role"), int(r.get("passage_count") or 0),
            json.dumps(r.get("origins") or []), cat, ownership,
            (cls.get("evidence") or {}).get("competitor") if cat == "COMPETITOR" else None,
            int(bool(b.get("mentioned"))), int(bool(b.get("cited"))), mentioned, cited, retrieval_telemetry, provenance))
    if not rows:
        return 0
    with connect() as conn:
        conn.executemany(
            "INSERT INTO ai_visibility_citations (citation_id, org_id, project_id, observation_id, run_id, prompt_id, "
            "prompt_version, engine_key, location_key, observed_at, url, canonical_url, canonical_status, domain, "
            "root_domain, title, source_snippet, answer_segments_json, state, retrieval_state, position, position_basis, "
            "retrieval_rank, citation_type, citation_role, passage_count, origins_json, category_at_observation, "
            "ownership, competitor_host, brand_mentioned, brand_cited, competitors_mentioned_json, "
            "competitors_cited_json, retrieval_telemetry, provenance) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows)
    return len(rows)


def citation_row(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    for k in ("answer_segments", "origins", "competitors_mentioned", "competitors_cited"):
        d[k] = json.loads(d.pop(f"{k}_json") or "[]")
    for k in ("brand_mentioned", "brand_cited"):
        d[k] = None if d[k] is None else bool(d[k])
    return d


def query_citations(org_id: str, project_id: str, *, since: Optional[str] = None, until: Optional[str] = None,
                    engines: Optional[Sequence[str]] = None, prompt_ids: Optional[Sequence[str]] = None,
                    location_keys: Optional[Sequence[str]] = None, states: Optional[Sequence[str]] = None,
                    domains: Optional[Sequence[str]] = None, canonical_urls: Optional[Sequence[str]] = None,
                    competitor: Optional[str] = None, observation_ids: Optional[Sequence[str]] = None,
                    limit: int = 100000, offset: int = 0) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM ai_visibility_citations WHERE org_id = ? AND project_id = ?"
    args: List[Any] = [org_id, project_id]
    if since:
        sql += " AND observed_at >= ?"
        args.append(since)
    if until:
        sql += " AND observed_at < ?"
        args.append(until)
    for col, values in (("engine_key", engines), ("prompt_id", prompt_ids), ("location_key", location_keys),
                        ("state", states), ("domain", domains), ("canonical_url", canonical_urls),
                        ("observation_id", observation_ids)):
        if values:
            sql += f" AND {col} IN ({','.join('?' * len(values))})"
            args.extend(values)
    if competitor:
        # Answers in which this competitor appeared (mentioned or cited).
        sql += " AND (competitors_mentioned_json LIKE ? OR competitors_cited_json LIKE ?)"
        args += [f'%"{competitor}"%', f'%"{competitor}"%']
    sql += " ORDER BY observed_at DESC, position LIMIT ? OFFSET ?"
    args += [limit, offset]
    with connect() as conn:
        rows = conn.execute(sql, args).fetchall()
    return [citation_row(r) for r in rows]


def citation_domains(org_id: str, project_id: str) -> Dict[str, int]:
    """Visible-citation count per domain (all time), for review-queue ordering."""
    with connect() as conn:
        rows = conn.execute("SELECT domain, COUNT(*) AS n FROM ai_visibility_citations WHERE org_id = ? AND project_id = ? "
                            f"AND state IN ({','.join('?' * len(CITED_STATES))}) GROUP BY domain",
                            [org_id, project_id, *CITED_STATES]).fetchall()
    return {r["domain"]: r["n"] for r in rows}


def all_source_domains(org_id: str, project_id: str) -> List[str]:
    with connect() as conn:
        rows = conn.execute("SELECT DISTINCT domain FROM ai_visibility_citations WHERE org_id = ? AND project_id = ?",
                            (org_id, project_id)).fetchall()
    return [r["domain"] for r in rows]


def unresolved_redirects(org_id: str, project_id: str, limit: int = 20) -> List[str]:
    with connect() as conn:
        rows = conn.execute("SELECT DISTINCT url FROM ai_visibility_citations WHERE org_id = ? AND project_id = ? "
                            "AND canonical_status = 'redirect_unresolved' LIMIT ?", (org_id, project_id, limit)).fetchall()
    return [r["url"] for r in rows]


def resolve_redirect(org_id: str, project_id: str, url: str, final_url: str) -> int:
    from app.ai_visibility.sources import canonicalize, host_of, root_domain

    canonical, status = canonicalize(final_url)
    if status == "invalid":
        return 0
    host = host_of(final_url)
    with connect() as conn:
        cur = conn.execute("UPDATE ai_visibility_citations SET canonical_url = ?, canonical_status = 'resolved', "
                           "domain = ?, root_domain = ? WHERE org_id = ? AND project_id = ? AND url = ?",
                           (canonical, host, root_domain(host), org_id, project_id, url))
    return cur.rowcount


def apply_classification(org_id: str, project_id: str, domain: str, category: str, competitor: Optional[str]) -> None:
    """Keep the denormalized ownership of stored citations in step with the domain's current class."""
    ownership = "owned" if category == "OWNED" else "competitor" if category == "COMPETITOR" else "third_party"
    with connect() as conn:
        conn.execute("UPDATE ai_visibility_citations SET ownership = ?, competitor_host = ? "
                     "WHERE org_id = ? AND project_id = ? AND domain = ?",
                     (ownership, competitor if category == "COMPETITOR" else None, org_id, project_id, domain))


def observations_without_citation_rows(org_id: str, project_id: str, limit: int = 5000) -> List[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT o.* FROM ai_visibility_observations o WHERE o.org_id = ? AND o.project_id = ? AND o.status = 'SUCCESS' "
            "AND o.citations_json != '[]' AND NOT EXISTS (SELECT 1 FROM ai_visibility_citations c "
            "WHERE c.observation_id = o.observation_id) LIMIT ?", (org_id, project_id, limit)).fetchall()
