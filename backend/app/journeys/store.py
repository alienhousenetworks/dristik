"""Storage for conversation journeys, query fanout, demand and opportunity status.

Every table is keyed by (org_id, project_id) and every query filters on both.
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
CREATE TABLE IF NOT EXISTS jrn_conversations (
    conversation_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '', engines_json TEXT NOT NULL, locations_json TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual', status TEXT NOT NULL DEFAULT 'active',
    created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jrn_conv ON jrn_conversations(org_id, project_id, created_at);
CREATE TABLE IF NOT EXISTS jrn_turns (
    turn_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, org_id TEXT NOT NULL, project_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL, prompt_text TEXT NOT NULL, parent_turn_id TEXT, intent TEXT NOT NULL,
    intent_source TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jrn_turns ON jrn_turns(org_id, project_id, conversation_id, ordinal);
CREATE TABLE IF NOT EXISTS jrn_runs (
    run_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, org_id TEXT NOT NULL, project_id TEXT NOT NULL,
    engine_key TEXT NOT NULL, location_key TEXT NOT NULL, status TEXT NOT NULL, conversation_mode TEXT,
    turns_ok INTEGER NOT NULL DEFAULT 0, turns_failed INTEGER NOT NULL DEFAULT 0, created_by TEXT NOT NULL,
    started_at TEXT NOT NULL, finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_jrn_runs ON jrn_runs(org_id, project_id, conversation_id, started_at);
CREATE TABLE IF NOT EXISTS jrn_turn_results (
    result_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, conversation_id TEXT NOT NULL, turn_id TEXT NOT NULL,
    parent_turn_id TEXT, ordinal INTEGER NOT NULL, prompt_text TEXT NOT NULL, org_id TEXT NOT NULL,
    project_id TEXT NOT NULL, engine_key TEXT NOT NULL, location_key TEXT NOT NULL, status TEXT NOT NULL,
    error TEXT, conversation_mode TEXT, raw_content TEXT NOT NULL DEFAULT '', citations_json TEXT NOT NULL DEFAULT '[]',
    brand_mentioned INTEGER, brand_position INTEGER, brand_recommended INTEGER, brand_cited INTEGER,
    competitors_json TEXT NOT NULL DEFAULT '[]', provider_queries_json TEXT NOT NULL DEFAULT '[]',
    model_version TEXT, observed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jrn_res ON jrn_turn_results(org_id, project_id, conversation_id, run_id, ordinal);
CREATE TABLE IF NOT EXISTS jrn_fanouts (
    fanout_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, parent_key TEXT NOT NULL,
    parent_text TEXT NOT NULL, parent_prompt_id TEXT, parent_turn_id TEXT, query_key TEXT NOT NULL,
    query_text TEXT NOT NULL, source_class TEXT NOT NULL, source_type TEXT NOT NULL, engine_key TEXT NOT NULL DEFAULT '',
    evidence_json TEXT NOT NULL DEFAULT '[]', first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
    times_seen INTEGER NOT NULL DEFAULT 1,
    UNIQUE (org_id, project_id, parent_key, query_key, source_type, engine_key)
);
CREATE INDEX IF NOT EXISTS idx_jrn_fan ON jrn_fanouts(org_id, project_id, parent_key);
CREATE TABLE IF NOT EXISTS jrn_fanout_scanned (
    org_id TEXT NOT NULL, project_id TEXT NOT NULL, ref_id TEXT NOT NULL, scanned_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id, ref_id)
);
CREATE TABLE IF NOT EXISTS jrn_parent_collections (
    org_id TEXT NOT NULL, project_id TEXT NOT NULL, parent_key TEXT NOT NULL, source_type TEXT NOT NULL,
    status TEXT NOT NULL, detail TEXT, collected_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id, parent_key, source_type)
);
CREATE TABLE IF NOT EXISTS jrn_opportunity_status (
    org_id TEXT NOT NULL, project_id TEXT NOT NULL, opp_key TEXT NOT NULL, status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '', content_item_id TEXT, actor TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id, opp_key)
);
"""
_ready: set = set()
_lock = threading.Lock()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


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


def _in(values: Sequence[Any]) -> str:
    return ",".join("?" * len(values))


# ------------------------------------------------------------------------------ conversations
def _conv_row(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    d["engines"] = json.loads(d.pop("engines_json"))
    d["locations"] = json.loads(d.pop("locations_json"))
    return d


def insert_conversation(org_id: str, project_id: str, conv: Dict[str, Any], turns: List[Dict[str, Any]], actor: str) -> str:
    cid = new_id("cnv")
    t = now()
    with connect() as c:
        c.execute("INSERT INTO jrn_conversations (conversation_id, org_id, project_id, name, description, engines_json, "
                  "locations_json, source, status, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (cid, org_id, project_id, conv["name"], conv.get("description") or "", json.dumps(conv["engines"]),
                   json.dumps(conv["locations"]), conv.get("source") or "manual", "active", actor, t, t))
        _write_turns(c, org_id, project_id, cid, turns)
    return cid


def _write_turns(c: sqlite3.Connection, org_id: str, project_id: str, cid: str, turns: List[Dict[str, Any]]) -> None:
    c.execute("DELETE FROM jrn_turns WHERE org_id = ? AND project_id = ? AND conversation_id = ?", (org_id, project_id, cid))
    ids = [t.get("turn_id") or new_id("trn") for t in turns]
    for i, t in enumerate(turns):
        parent = ids[t["parent_index"]] if t.get("parent_index") is not None else None
        c.execute("INSERT INTO jrn_turns (turn_id, conversation_id, org_id, project_id, ordinal, prompt_text, parent_turn_id, "
                  "intent, intent_source, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (ids[i], cid, org_id, project_id, i, t["prompt_text"], parent, t["intent"], t["intent_source"], now()))


def update_conversation(org_id: str, project_id: str, cid: str, fields: Dict[str, Any],
                        turns: Optional[List[Dict[str, Any]]] = None) -> None:
    sets, args = ["updated_at = ?"], [now()]
    for k in ("name", "description", "status"):
        if k in fields:
            sets.append(f"{k} = ?")
            args.append(fields[k])
    for k in ("engines", "locations"):
        if k in fields:
            sets.append(f"{k}_json = ?")
            args.append(json.dumps(fields[k]))
    with connect() as c:
        c.execute(f"UPDATE jrn_conversations SET {', '.join(sets)} WHERE org_id = ? AND project_id = ? AND conversation_id = ?",
                  (*args, org_id, project_id, cid))
        if turns is not None:
            _write_turns(c, org_id, project_id, cid, turns)


def get_conversation(org_id: str, project_id: str, cid: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        r = c.execute("SELECT * FROM jrn_conversations WHERE org_id = ? AND project_id = ? AND conversation_id = ?",
                      (org_id, project_id, cid)).fetchone()
    return _conv_row(r) if r else None


def list_conversations(org_id: str, project_id: str) -> List[Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM jrn_conversations WHERE org_id = ? AND project_id = ? ORDER BY created_at DESC",
                         (org_id, project_id)).fetchall()
    return [_conv_row(r) for r in rows]


def delete_conversation(org_id: str, project_id: str, cid: str) -> bool:
    with connect() as c:
        n = c.execute("DELETE FROM jrn_conversations WHERE org_id = ? AND project_id = ? AND conversation_id = ?",
                      (org_id, project_id, cid)).rowcount
        for t in ("jrn_turns", "jrn_runs", "jrn_turn_results"):
            c.execute(f"DELETE FROM {t} WHERE org_id = ? AND project_id = ? AND conversation_id = ?", (org_id, project_id, cid))
    return bool(n)


def turns(org_id: str, project_id: str, cid: str) -> List[Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM jrn_turns WHERE org_id = ? AND project_id = ? AND conversation_id = ? ORDER BY ordinal",
                         (org_id, project_id, cid)).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------------------ runs & results
def insert_run(org_id: str, project_id: str, cid: str, engine_key: str, location_key: str, actor: str) -> str:
    rid = new_id("crun")
    with connect() as c:
        c.execute("INSERT INTO jrn_runs (run_id, conversation_id, org_id, project_id, engine_key, location_key, status, "
                  "created_by, started_at) VALUES (?,?,?,?,?,?,?,?,?)",
                  (rid, cid, org_id, project_id, engine_key, location_key, "RUNNING", actor, now()))
    return rid


def fail_interrupted_runs(org_id: str, project_id: str, cid: str) -> None:
    """Close runs that never finished. Call only while holding the conversation's run lease."""
    with connect() as c:
        c.execute("UPDATE jrn_runs SET status = 'FAILED', finished_at = ? WHERE org_id = ? AND project_id = ? "
                  "AND conversation_id = ? AND status = 'RUNNING'", (now(), org_id, project_id, cid))


def finish_run(run_id: str, status: str, mode: Optional[str], ok: int, failed: int) -> None:
    with connect() as c:
        c.execute("UPDATE jrn_runs SET status = ?, conversation_mode = ?, turns_ok = ?, turns_failed = ?, finished_at = ? "
                  "WHERE run_id = ?", (status, mode, ok, failed, now(), run_id))


def runs(org_id: str, project_id: str, cid: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM jrn_runs WHERE org_id = ? AND project_id = ?"
    args: List[Any] = [org_id, project_id]
    if cid:
        sql += " AND conversation_id = ?"
        args.append(cid)
    with connect() as c:
        rows = c.execute(sql + " ORDER BY started_at DESC LIMIT ?", (*args, limit)).fetchall()
    return [dict(r) for r in rows]


def insert_result(org_id: str, project_id: str, row: Dict[str, Any]) -> str:
    rid = new_id("tres")
    with connect() as c:
        c.execute("INSERT INTO jrn_turn_results (result_id, run_id, conversation_id, turn_id, parent_turn_id, ordinal, "
                  "prompt_text, org_id, project_id, engine_key, location_key, status, error, conversation_mode, raw_content, "
                  "citations_json, brand_mentioned, brand_position, brand_recommended, brand_cited, competitors_json, "
                  "provider_queries_json, model_version, observed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (rid, row["run_id"], row["conversation_id"], row["turn_id"], row.get("parent_turn_id"), row["ordinal"],
                   row["prompt_text"], org_id, project_id, row["engine_key"], row["location_key"], row["status"],
                   row.get("error"), row.get("conversation_mode"), row.get("raw_content") or "",
                   json.dumps(row.get("citations") or []), _b(row.get("brand_mentioned")), row.get("brand_position"),
                   _b(row.get("brand_recommended")), _b(row.get("brand_cited")), json.dumps(row.get("competitors") or []),
                   json.dumps(row.get("provider_queries") or []), row.get("model_version"), row.get("observed_at") or now()))
    return rid


def _b(v: Any) -> Optional[int]:
    return None if v is None else int(bool(v))


def _result_row(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    d["citations"] = json.loads(d.pop("citations_json") or "[]")
    d["competitors"] = json.loads(d.pop("competitors_json") or "[]")
    d["provider_queries"] = json.loads(d.pop("provider_queries_json") or "[]")
    for k in ("brand_mentioned", "brand_recommended", "brand_cited"):
        d[k] = None if d[k] is None else bool(d[k])
    return d


def results(org_id: str, project_id: str, *, cid: Optional[str] = None, run_ids: Optional[Sequence[str]] = None,
            since: Optional[str] = None) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM jrn_turn_results WHERE org_id = ? AND project_id = ?"
    args: List[Any] = [org_id, project_id]
    if cid:
        sql += " AND conversation_id = ?"
        args.append(cid)
    if run_ids:
        sql += f" AND run_id IN ({_in(run_ids)})"
        args.extend(run_ids)
    if since:
        sql += " AND observed_at >= ?"
        args.append(since)
    with connect() as c:
        rows = c.execute(sql + " ORDER BY observed_at, ordinal", args).fetchall()
    return [_result_row(r) for r in rows]


# ------------------------------------------------------------------------------ fanouts
def _fan_row(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    d["evidence"] = json.loads(d.pop("evidence_json") or "[]")
    return d


def upsert_fanout(org_id: str, project_id: str, *, parent_key: str, parent_text: str, query_key: str, query_text: str,
                  source_class: str, source_type: str, engine_key: str = "", evidence: Optional[Dict[str, Any]] = None,
                  parent_prompt_id: Optional[str] = None, parent_turn_id: Optional[str] = None,
                  seen_at: Optional[str] = None) -> None:
    t = seen_at or now()
    ev = [evidence] if evidence else []
    with connect() as c:
        r = c.execute("SELECT fanout_id, evidence_json, first_seen, last_seen FROM jrn_fanouts WHERE org_id = ? AND "
                      "project_id = ? AND parent_key = ? AND query_key = ? AND source_type = ? AND engine_key = ?",
                      (org_id, project_id, parent_key, query_key, source_type, engine_key)).fetchone()
        if r:
            old = json.loads(r["evidence_json"] or "[]")
            merged = (old + ev)[-20:]
            c.execute("UPDATE jrn_fanouts SET times_seen = times_seen + 1, last_seen = ?, first_seen = ?, evidence_json = ?, "
                      "parent_prompt_id = COALESCE(parent_prompt_id, ?), parent_turn_id = COALESCE(parent_turn_id, ?) "
                      "WHERE fanout_id = ?",
                      (max(r["last_seen"], t), min(r["first_seen"], t), json.dumps(merged), parent_prompt_id,
                       parent_turn_id, r["fanout_id"]))
            return
        c.execute("INSERT INTO jrn_fanouts (fanout_id, org_id, project_id, parent_key, parent_text, parent_prompt_id, "
                  "parent_turn_id, query_key, query_text, source_class, source_type, engine_key, evidence_json, first_seen, "
                  "last_seen) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (new_id("fan"), org_id, project_id, parent_key, parent_text, parent_prompt_id, parent_turn_id, query_key,
                   query_text, source_class, source_type, engine_key, json.dumps(ev), t, t))


def fanouts(org_id: str, project_id: str, *, parent_key: Optional[str] = None,
            classes: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM jrn_fanouts WHERE org_id = ? AND project_id = ?"
    args: List[Any] = [org_id, project_id]
    if parent_key:
        sql += " AND parent_key = ?"
        args.append(parent_key)
    if classes:
        sql += f" AND source_class IN ({_in(classes)})"
        args.extend(classes)
    with connect() as c:
        rows = c.execute(sql + " ORDER BY parent_key, first_seen", args).fetchall()
    return [_fan_row(r) for r in rows]


def scanned(org_id: str, project_id: str, ref_ids: Sequence[str]) -> set:
    if not ref_ids:
        return set()
    out: set = set()
    ids = list(ref_ids)
    with connect() as c:
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            out |= {r[0] for r in c.execute(f"SELECT ref_id FROM jrn_fanout_scanned WHERE org_id = ? AND project_id = ? "
                                             f"AND ref_id IN ({_in(chunk)})", (org_id, project_id, *chunk))}
    return out


def mark_scanned(org_id: str, project_id: str, ref_ids: Sequence[str]) -> None:
    with connect() as c:
        c.executemany("INSERT OR IGNORE INTO jrn_fanout_scanned (org_id, project_id, ref_id, scanned_at) VALUES (?,?,?,?)",
                      [(org_id, project_id, r, now()) for r in ref_ids])


def set_collection(org_id: str, project_id: str, parent_key: str, source_type: str, status: str, detail: str = "") -> None:
    with connect() as c:
        c.execute("INSERT INTO jrn_parent_collections (org_id, project_id, parent_key, source_type, status, detail, collected_at) "
                  "VALUES (?,?,?,?,?,?,?) ON CONFLICT(org_id, project_id, parent_key, source_type) DO UPDATE SET "
                  "status = excluded.status, detail = excluded.detail, collected_at = excluded.collected_at",
                  (org_id, project_id, parent_key, source_type, status, detail, now()))


def collections(org_id: str, project_id: str) -> Dict[str, Dict[str, Dict[str, Any]]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM jrn_parent_collections WHERE org_id = ? AND project_id = ?", (org_id, project_id)).fetchall()
    out: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for r in rows:
        out.setdefault(r["parent_key"], {})[r["source_type"]] = {"status": r["status"], "detail": r["detail"],
                                                                 "collected_at": r["collected_at"]}
    return out


# ------------------------------------------------------------------------------ opportunity status
OPP_STATUSES = ("open", "planned", "done", "dismissed")


def opp_statuses(org_id: str, project_id: str) -> Dict[str, Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM jrn_opportunity_status WHERE org_id = ? AND project_id = ?", (org_id, project_id)).fetchall()
    return {r["opp_key"]: dict(r) for r in rows}


def set_opp_status(org_id: str, project_id: str, key: str, status: str, actor: str, note: str = "",
                   content_item_id: Optional[str] = None) -> Dict[str, Any]:
    if status not in OPP_STATUSES:
        raise ValueError(f"Status must be one of {', '.join(OPP_STATUSES)}.")
    with connect() as c:
        c.execute("INSERT INTO jrn_opportunity_status (org_id, project_id, opp_key, status, note, content_item_id, actor, updated_at) "
                  "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(org_id, project_id, opp_key) DO UPDATE SET status = excluded.status, "
                  "note = excluded.note, content_item_id = COALESCE(excluded.content_item_id, jrn_opportunity_status.content_item_id), "
                  "actor = excluded.actor, updated_at = excluded.updated_at",
                  (org_id, project_id, key[:300], status, note[:500], content_item_id, actor, now()))
    return opp_statuses(org_id, project_id)[key[:300]]
