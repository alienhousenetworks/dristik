"""AI Shopping storage. Every table is keyed by (org_id, project_id); every query filters on both.

* Catalogue: ``shp_products`` holds one row per sellable item (a variant is its own row, grouped by
  ``group_id``). Each sync writes ``shp_syncs`` and one ``shp_changes`` row per changed field, so the
  catalogue has a full change history.
* Observations: ``shp_observations`` keeps the raw response of each shopping query (the evidence);
  ``shp_obs_products`` holds one row per product displayed, matched or not. Unmatched rows are kept.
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

_SCHEMA = """
CREATE TABLE IF NOT EXISTS shp_sources (
    source_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, kind TEXT NOT NULL,
    name TEXT NOT NULL, config_json TEXT NOT NULL DEFAULT '{}', auto_sync INTEGER NOT NULL DEFAULT 0,
    interval_hours INTEGER NOT NULL DEFAULT 24, last_sync_at TEXT, last_status TEXT,
    created_by TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_shp_src ON shp_sources(org_id, project_id);
CREATE TABLE IF NOT EXISTS shp_products (
    product_key TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, source_id TEXT NOT NULL,
    source_kind TEXT NOT NULL, external_id TEXT NOT NULL, group_id TEXT NOT NULL, sku TEXT, gtin TEXT, mpn TEXT,
    title TEXT NOT NULL, brand TEXT, description TEXT, price REAL, currency TEXT, availability TEXT,
    url TEXT, image_url TEXT, category TEXT, variant_attrs_json TEXT NOT NULL DEFAULT '{}',
    attributes_json TEXT NOT NULL DEFAULT '{}', rating REAL, review_count INTEGER, merchant TEXT,
    status TEXT NOT NULL DEFAULT 'active', content_hash TEXT NOT NULL, first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL, updated_at TEXT NOT NULL, removed_at TEXT,
    UNIQUE (org_id, project_id, source_id, external_id)
);
CREATE INDEX IF NOT EXISTS idx_shp_prod ON shp_products(org_id, project_id, status);
CREATE TABLE IF NOT EXISTS shp_syncs (
    sync_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, source_id TEXT NOT NULL,
    trigger TEXT NOT NULL, status TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
    counts_json TEXT NOT NULL DEFAULT '{}', errors_json TEXT NOT NULL DEFAULT '[]', reason TEXT
);
CREATE INDEX IF NOT EXISTS idx_shp_sync ON shp_syncs(org_id, project_id, started_at);
CREATE TABLE IF NOT EXISTS shp_changes (
    change_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, product_key TEXT NOT NULL,
    sync_id TEXT NOT NULL, change_type TEXT NOT NULL, field TEXT, old_value TEXT, new_value TEXT, changed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_shp_chg ON shp_changes(org_id, project_id, changed_at);
CREATE TABLE IF NOT EXISTS shp_page_checks (
    org_id TEXT NOT NULL, project_id TEXT NOT NULL, product_key TEXT NOT NULL, url TEXT NOT NULL,
    checked_at TEXT NOT NULL, http_status INTEGER, final_url TEXT, schema_found INTEGER, schema_json TEXT,
    schema_price REAL, schema_currency TEXT, schema_availability TEXT, schema_gtin TEXT, error TEXT,
    PRIMARY KEY (org_id, project_id, product_key)
);
CREATE TABLE IF NOT EXISTS shp_settings (
    org_id TEXT NOT NULL, project_id TEXT NOT NULL, data_json TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id)
);
CREATE TABLE IF NOT EXISTS shp_prompts (
    prompt_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, prompt_text TEXT NOT NULL,
    surfaces_json TEXT NOT NULL, country TEXT NOT NULL, category TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1, created_by TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_shp_prompts ON shp_prompts(org_id, project_id);
CREATE TABLE IF NOT EXISTS shp_runs (
    run_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, trigger TEXT NOT NULL,
    status TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT, counts_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS shp_observations (
    obs_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, run_id TEXT, prompt_id TEXT NOT NULL,
    prompt_text TEXT NOT NULL, surface TEXT NOT NULL, method TEXT, country TEXT NOT NULL, status TEXT NOT NULL,
    reason TEXT, observed_at TEXT NOT NULL, field_status_json TEXT NOT NULL DEFAULT '{}', answer_text TEXT,
    raw_json TEXT, raw_truncated INTEGER NOT NULL DEFAULT 0, products INTEGER NOT NULL DEFAULT 0, cost_usd REAL
);
CREATE INDEX IF NOT EXISTS idx_shp_obs ON shp_observations(org_id, project_id, observed_at);
CREATE TABLE IF NOT EXISTS shp_obs_products (
    row_id TEXT PRIMARY KEY, obs_id TEXT NOT NULL, org_id TEXT NOT NULL, project_id TEXT NOT NULL,
    surface TEXT NOT NULL, prompt_id TEXT NOT NULL, observed_at TEXT NOT NULL, display TEXT NOT NULL,
    position INTEGER, title TEXT NOT NULL, brand TEXT, price REAL, currency TEXT, price_text TEXT, merchant TEXT,
    merchant_domain TEXT, url TEXT, image_url TEXT, rating REAL, review_count INTEGER, availability TEXT,
    purchase_action TEXT, evidence_json TEXT NOT NULL, matched_product_key TEXT, match_method TEXT,
    match_score REAL, match_status TEXT NOT NULL, competitor TEXT, is_own_brand INTEGER NOT NULL DEFAULT 0,
    merchant_class TEXT, checks_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_shp_op ON shp_obs_products(org_id, project_id, observed_at);
CREATE INDEX IF NOT EXISTS idx_shp_op_prod ON shp_obs_products(org_id, project_id, matched_product_key);
CREATE TABLE IF NOT EXISTS shp_listings (
    listing_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, asin TEXT NOT NULL,
    marketplace TEXT NOT NULL, product_key TEXT, data_json TEXT NOT NULL, source TEXT NOT NULL,
    created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    UNIQUE (org_id, project_id, marketplace, asin)
);
"""

_ready: set = set()
_lock = threading.Lock()
RAW_LIMIT = 250_000  # characters of raw response kept as evidence per observation


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def db_path() -> str:
    from app.workspace.store import get_registry

    return get_registry().db_path


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = db_path()
    conn = db_connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        with _lock:
            if path not in _ready:
                conn.executescript(_SCHEMA)
                _ready.add(path)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _row(r: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    if r is None:
        return None
    d = dict(r)
    for k in list(d):
        if k.endswith("_json"):
            try:
                d[k[:-5]] = json.loads(d.pop(k) or "null")
            except ValueError:
                d[k[:-5]] = None
    return d


def _rows(rs: Sequence[sqlite3.Row]) -> List[Dict[str, Any]]:
    return [_row(r) for r in rs]  # type: ignore[misc]


# ------------------------------------------------------------------------------ sources
def add_source(org: str, pid: str, kind: str, name: str, config: Dict[str, Any], auto_sync: bool,
               interval_hours: int, actor: str) -> Dict[str, Any]:
    sid = new_id("src")
    with connect() as c:
        c.execute("INSERT INTO shp_sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (sid, org, pid, kind, name, json.dumps(config), int(auto_sync), interval_hours, None, None, actor, now()))
    return get_source(org, pid, sid)  # type: ignore[return-value]


def get_source(org: str, pid: str, sid: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return _row(c.execute("SELECT * FROM shp_sources WHERE org_id=? AND project_id=? AND source_id=?", (org, pid, sid)).fetchone())


def sources(org: str, pid: str) -> List[Dict[str, Any]]:
    with connect() as c:
        return _rows(c.execute("SELECT * FROM shp_sources WHERE org_id=? AND project_id=? ORDER BY created_at", (org, pid)).fetchall())


def update_source(org: str, pid: str, sid: str, **fields: Any) -> None:
    allowed = {"name", "auto_sync", "interval_hours", "last_sync_at", "last_status", "config_json"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return
    with connect() as c:
        c.execute(f"UPDATE shp_sources SET {', '.join(f'{k}=?' for k in sets)} WHERE org_id=? AND project_id=? AND source_id=?",
                  (*sets.values(), org, pid, sid))


def delete_source(org: str, pid: str, sid: str) -> bool:
    with connect() as c:
        n = c.execute("DELETE FROM shp_sources WHERE org_id=? AND project_id=? AND source_id=?", (org, pid, sid)).rowcount
        if n:
            c.execute("UPDATE shp_products SET status='removed', removed_at=? WHERE org_id=? AND project_id=? AND source_id=? AND status='active'",
                      (now(), org, pid, sid))
    return bool(n)


def due_sources() -> List[Dict[str, Any]]:
    with connect() as c:
        rows = _rows(c.execute("SELECT * FROM shp_sources WHERE auto_sync=1").fetchall())
    out = []
    t = datetime.now(timezone.utc)
    for r in rows:
        last = r.get("last_sync_at")
        if not last or (t - datetime.fromisoformat(last)).total_seconds() >= r["interval_hours"] * 3600:
            out.append(r)
    return out


# ------------------------------------------------------------------------------ products
def products(org: str, pid: str, *, status: Optional[str] = "active", source_id: Optional[str] = None) -> List[Dict[str, Any]]:
    q, args = "SELECT * FROM shp_products WHERE org_id=? AND project_id=?", [org, pid]
    if status:
        q += " AND status=?"
        args.append(status)
    if source_id:
        q += " AND source_id=?"
        args.append(source_id)
    with connect() as c:
        return _rows(c.execute(q + " ORDER BY title", args).fetchall())


def get_product(org: str, pid: str, key: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return _row(c.execute("SELECT * FROM shp_products WHERE org_id=? AND project_id=? AND product_key=?", (org, pid, key)).fetchone())


def source_products(c: sqlite3.Connection, org: str, pid: str, sid: str) -> Dict[str, Dict[str, Any]]:
    return {r["external_id"]: r for r in _rows(c.execute(
        "SELECT * FROM shp_products WHERE org_id=? AND project_id=? AND source_id=?", (org, pid, sid)).fetchall())}


def insert_sync(org: str, pid: str, sid: str, trigger: str) -> str:
    sync_id = new_id("syn")
    with connect() as c:
        c.execute("INSERT INTO shp_syncs (sync_id, org_id, project_id, source_id, trigger, status, started_at) VALUES (?,?,?,?,?,?,?)",
                  (sync_id, org, pid, sid, trigger, "RUNNING", now()))
    return sync_id


def finish_sync(org: str, pid: str, sync_id: str, status: str, counts: Dict[str, Any], errors: List[Dict[str, Any]],
                reason: Optional[str] = None) -> None:
    with connect() as c:
        c.execute("UPDATE shp_syncs SET status=?, finished_at=?, counts_json=?, errors_json=?, reason=? WHERE org_id=? AND project_id=? AND sync_id=?",
                  (status, now(), json.dumps(counts), json.dumps(errors[:500]), reason, org, pid, sync_id))


def syncs(org: str, pid: str, *, source_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    q, args = "SELECT * FROM shp_syncs WHERE org_id=? AND project_id=?", [org, pid]
    if source_id:
        q += " AND source_id=?"
        args.append(source_id)
    with connect() as c:
        return _rows(c.execute(q + " ORDER BY started_at DESC LIMIT ?", (*args, limit)).fetchall())


def changes(org: str, pid: str, *, product_key: Optional[str] = None, limit: int = 300) -> List[Dict[str, Any]]:
    q, args = "SELECT * FROM shp_changes WHERE org_id=? AND project_id=?", [org, pid]
    if product_key:
        q += " AND product_key=?"
        args.append(product_key)
    with connect() as c:
        return _rows(c.execute(q + " ORDER BY changed_at DESC LIMIT ?", (*args, limit)).fetchall())


# ------------------------------------------------------------------------------ page checks / settings
def save_page_check(org: str, pid: str, row: Dict[str, Any]) -> None:
    cols = ["org_id", "project_id", "product_key", "url", "checked_at", "http_status", "final_url", "schema_found",
            "schema_json", "schema_price", "schema_currency", "schema_availability", "schema_gtin", "error"]
    vals = {**row, "org_id": org, "project_id": pid, "checked_at": row.get("checked_at") or now()}
    if isinstance(vals.get("schema_json"), (dict, list)):
        vals["schema_json"] = json.dumps(vals["schema_json"])[:20000]
    with connect() as c:
        c.execute(f"INSERT OR REPLACE INTO shp_page_checks ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                  [vals.get(k) for k in cols])


def page_checks(org: str, pid: str) -> Dict[str, Dict[str, Any]]:
    with connect() as c:
        return {r["product_key"]: r for r in _rows(c.execute(
            "SELECT * FROM shp_page_checks WHERE org_id=? AND project_id=?", (org, pid)).fetchall())}


DEFAULT_SETTINGS = {"own_merchant_names": [], "approved_merchants": [], "price_tolerance_pct": 1.0}


def settings(org: str, pid: str) -> Dict[str, Any]:
    with connect() as c:
        r = c.execute("SELECT data_json FROM shp_settings WHERE org_id=? AND project_id=?", (org, pid)).fetchone()
    return {**DEFAULT_SETTINGS, **(json.loads(r["data_json"]) if r else {})}


def save_settings(org: str, pid: str, data: Dict[str, Any]) -> Dict[str, Any]:
    merged = {**settings(org, pid), **data}
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO shp_settings VALUES (?,?,?,?)", (org, pid, json.dumps(merged), now()))
    return merged


# ------------------------------------------------------------------------------ prompts
def add_prompt(org: str, pid: str, text: str, surfaces: List[str], country: str, category: str, actor: str) -> Dict[str, Any]:
    prid = new_id("shq")
    with connect() as c:
        c.execute("INSERT INTO shp_prompts VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (prid, org, pid, text, json.dumps(surfaces), country, category, 1, actor, now()))
    return get_prompt(org, pid, prid)  # type: ignore[return-value]


def get_prompt(org: str, pid: str, prid: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return _row(c.execute("SELECT * FROM shp_prompts WHERE org_id=? AND project_id=? AND prompt_id=?", (org, pid, prid)).fetchone())


def prompts(org: str, pid: str, *, enabled_only: bool = False) -> List[Dict[str, Any]]:
    q = "SELECT * FROM shp_prompts WHERE org_id=? AND project_id=?" + (" AND enabled=1" if enabled_only else "")
    with connect() as c:
        return _rows(c.execute(q + " ORDER BY created_at", (org, pid)).fetchall())


def update_prompt(org: str, pid: str, prid: str, **fields: Any) -> None:
    allowed = {"prompt_text", "surfaces_json", "country", "category", "enabled"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if sets:
        with connect() as c:
            c.execute(f"UPDATE shp_prompts SET {', '.join(f'{k}=?' for k in sets)} WHERE org_id=? AND project_id=? AND prompt_id=?",
                      (*sets.values(), org, pid, prid))


def delete_prompt(org: str, pid: str, prid: str) -> bool:
    with connect() as c:
        return bool(c.execute("DELETE FROM shp_prompts WHERE org_id=? AND project_id=? AND prompt_id=?", (org, pid, prid)).rowcount)


# ------------------------------------------------------------------------------ runs & observations
def insert_run(org: str, pid: str, trigger: str) -> str:
    rid = new_id("shr")
    with connect() as c:
        c.execute("INSERT INTO shp_runs (run_id, org_id, project_id, trigger, status, started_at) VALUES (?,?,?,?,?,?)",
                  (rid, org, pid, trigger, "RUNNING", now()))
    return rid


def finish_run(org: str, pid: str, rid: str, status: str, counts: Dict[str, Any]) -> None:
    with connect() as c:
        c.execute("UPDATE shp_runs SET status=?, finished_at=?, counts_json=? WHERE org_id=? AND project_id=? AND run_id=?",
                  (status, now(), json.dumps(counts), org, pid, rid))


def fail_interrupted_runs(org: str, pid: str) -> None:
    """Close runs that never finished. Call only while holding the project's run lease."""
    with connect() as c:
        c.execute("UPDATE shp_runs SET status='FAILED', finished_at=? WHERE org_id=? AND project_id=? AND status='RUNNING'", (now(), org, pid))


def runs(org: str, pid: str, limit: int = 30) -> List[Dict[str, Any]]:
    with connect() as c:
        return _rows(c.execute("SELECT * FROM shp_runs WHERE org_id=? AND project_id=? ORDER BY started_at DESC LIMIT ?", (org, pid, limit)).fetchall())


def insert_observation(org: str, pid: str, obs: Dict[str, Any], product_rows: List[Dict[str, Any]]) -> str:
    oid = new_id("sho")
    raw = obs.get("raw")
    raw_text = json.dumps(raw, default=str) if raw is not None else None
    truncated = bool(raw_text and len(raw_text) > RAW_LIMIT)
    with connect() as c:
        c.execute("""INSERT INTO shp_observations (obs_id, org_id, project_id, run_id, prompt_id, prompt_text, surface, method,
                     country, status, reason, observed_at, field_status_json, answer_text, raw_json, raw_truncated, products, cost_usd)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (oid, org, pid, obs.get("run_id"), obs["prompt_id"], obs["prompt_text"], obs["surface"], obs.get("method"),
                   obs["country"], obs["status"], obs.get("reason"), obs.get("observed_at") or now(),
                   json.dumps(obs.get("field_status") or {}), (obs.get("answer_text") or "")[:20000] or None,
                   raw_text[:RAW_LIMIT] if raw_text else None, int(truncated), len(product_rows), obs.get("cost_usd")))
        for p in product_rows:
            c.execute("""INSERT INTO shp_obs_products (row_id, obs_id, org_id, project_id, surface, prompt_id, observed_at, display,
                         position, title, brand, price, currency, price_text, merchant, merchant_domain, url, image_url, rating,
                         review_count, availability, purchase_action, evidence_json, matched_product_key, match_method, match_score,
                         match_status, competitor, is_own_brand, merchant_class, checks_json)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (new_id("shp"), oid, org, pid, obs["surface"], obs["prompt_id"], obs.get("observed_at") or now(),
                       p["display"], p.get("position"), p["title"], p.get("brand"), p.get("price"), p.get("currency"),
                       p.get("price_text"), p.get("merchant"), p.get("merchant_domain"), p.get("url"), p.get("image_url"),
                       p.get("rating"), p.get("review_count"), p.get("availability"), p.get("purchase_action"),
                       json.dumps(p.get("evidence") or {}, default=str)[:8000], p.get("matched_product_key"),
                       p.get("match_method"), p.get("match_score"), p.get("match_status") or "unmatched", p.get("competitor"),
                       int(bool(p.get("is_own_brand"))), p.get("merchant_class"), json.dumps(p.get("checks") or {})))
    return oid


def observations(org: str, pid: str, *, since: Optional[str] = None, surface: Optional[str] = None,
                 prompt_id: Optional[str] = None, limit: int = 500, with_raw: bool = False) -> List[Dict[str, Any]]:
    cols = "*" if with_raw else ", ".join(
        ["obs_id", "run_id", "prompt_id", "prompt_text", "surface", "method", "country", "status", "reason", "observed_at",
         "field_status_json", "answer_text", "raw_truncated", "products", "cost_usd"])
    q, args = f"SELECT {cols} FROM shp_observations WHERE org_id=? AND project_id=?", [org, pid]
    for k, v in (("observed_at >=", since), ("surface =", surface), ("prompt_id =", prompt_id)):
        if v:
            q += f" AND {k} ?"
            args.append(v)
    with connect() as c:
        return _rows(c.execute(q + " ORDER BY observed_at DESC LIMIT ?", (*args, limit)).fetchall())


def get_observation(org: str, pid: str, oid: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        r = _row(c.execute("SELECT * FROM shp_observations WHERE org_id=? AND project_id=? AND obs_id=?", (org, pid, oid)).fetchone())
    if r:
        r["product_rows"] = obs_products(org, pid, obs_id=oid)
    return r


def obs_products(org: str, pid: str, *, obs_id: Optional[str] = None, since: Optional[str] = None,
                 product_key: Optional[str] = None, limit: int = 20000) -> List[Dict[str, Any]]:
    q, args = "SELECT * FROM shp_obs_products WHERE org_id=? AND project_id=?", [org, pid]
    for k, v in (("obs_id =", obs_id), ("observed_at >=", since), ("matched_product_key =", product_key)):
        if v:
            q += f" AND {k} ?"
            args.append(v)
    with connect() as c:
        return _rows(c.execute(q + " ORDER BY observed_at DESC, position LIMIT ?", (*args, limit)).fetchall())


def get_obs_product(org: str, pid: str, row_id: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return _row(c.execute("SELECT * FROM shp_obs_products WHERE org_id=? AND project_id=? AND row_id=?", (org, pid, row_id)).fetchone())


def set_match(org: str, pid: str, row_id: str, product_key: Optional[str], status: str, method: str,
              score: Optional[float], checks: Dict[str, Any], is_own: bool) -> None:
    with connect() as c:
        c.execute("""UPDATE shp_obs_products SET matched_product_key=?, match_status=?, match_method=?, match_score=?,
                     checks_json=?, is_own_brand=? WHERE org_id=? AND project_id=? AND row_id=?""",
                  (product_key, status, method, score, json.dumps(checks), int(is_own), org, pid, row_id))


# ------------------------------------------------------------------------------ listings
def upsert_listing(org: str, pid: str, asin: str, marketplace: str, product_key: Optional[str], data: Dict[str, Any],
                   source: str, actor: str) -> Dict[str, Any]:
    t = now()
    with connect() as c:
        ex = c.execute("SELECT listing_id FROM shp_listings WHERE org_id=? AND project_id=? AND marketplace=? AND asin=?",
                       (org, pid, marketplace, asin)).fetchone()
        if ex:
            lid = ex["listing_id"]
            c.execute("UPDATE shp_listings SET product_key=?, data_json=?, source=?, updated_at=? WHERE listing_id=? AND org_id=?",
                      (product_key, json.dumps(data), source, t, lid, org))
        else:
            lid = new_id("lst")
            c.execute("INSERT INTO shp_listings VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (lid, org, pid, asin, marketplace, product_key, json.dumps(data), source, actor, t, t))
    return get_listing(org, pid, lid)  # type: ignore[return-value]


def get_listing(org: str, pid: str, lid: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return _row(c.execute("SELECT * FROM shp_listings WHERE org_id=? AND project_id=? AND listing_id=?", (org, pid, lid)).fetchone())


def listings(org: str, pid: str) -> List[Dict[str, Any]]:
    with connect() as c:
        return _rows(c.execute("SELECT * FROM shp_listings WHERE org_id=? AND project_id=? ORDER BY updated_at DESC", (org, pid)).fetchall())


def delete_listing(org: str, pid: str, lid: str) -> bool:
    with connect() as c:
        return bool(c.execute("DELETE FROM shp_listings WHERE org_id=? AND project_id=? AND listing_id=?", (org, pid, lid)).rowcount)
