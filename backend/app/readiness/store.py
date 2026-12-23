"""Persistence for grades, bulk runs, citation assessments, comparisons, models and the improvement queue.

Every row is scoped to (org_id, project_id). Grades are immutable and keep their inputs (HTML capped at
``MAX_STORED_HTML``, the extraction and the context) compressed, so any grade can be reproduced and every
recommendation's evidence can be shown later exactly as it was.
"""
from __future__ import annotations

import json
import sqlite3
from app.db.compat import connect as db_connect
import uuid
import zlib
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence

from app.workspace.db_schema import ensure_schema
from app.workspace.store import get_registry

MAX_STORED_HTML = 1_500_000
QUEUE_STATUSES = ("open", "in_progress", "done", "verified", "dismissed")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS rd_grades (
    grade_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL,
    url TEXT NOT NULL, url_key TEXT NOT NULL, owner TEXT NOT NULL DEFAULT 'own', source TEXT NOT NULL,
    batch_id TEXT, scoring_version TEXT NOT NULL, content_sha256 TEXT, html_sha256 TEXT, status_code INTEGER,
    overall REAL, band TEXT, page_type TEXT, dims_json TEXT NOT NULL, title TEXT,
    result_blob BLOB NOT NULL, doc_blob BLOB NOT NULL, inputs_blob BLOB,
    created_at TEXT NOT NULL, created_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_rd_grades_url ON rd_grades(org_id, project_id, url_key, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_rd_grades_batch ON rd_grades(org_id, project_id, batch_id);
CREATE TABLE IF NOT EXISTS rd_batches (
    batch_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, source TEXT NOT NULL,
    status TEXT NOT NULL, total INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0, failed INTEGER NOT NULL DEFAULT 0,
    urls_json TEXT NOT NULL, errors_json TEXT NOT NULL DEFAULT '[]', summary_json TEXT,
    created_at TEXT NOT NULL, finished_at TEXT, created_by TEXT, trigger TEXT
);
CREATE INDEX IF NOT EXISTS idx_rd_batches ON rd_batches(org_id, project_id, created_at DESC);
CREATE TABLE IF NOT EXISTS rd_assessments (
    assessment_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, grade_id TEXT NOT NULL,
    url TEXT NOT NULL, url_key TEXT NOT NULL, prompt_id TEXT, prompt_text TEXT NOT NULL, score REAL,
    competitor_grade_ids TEXT NOT NULL DEFAULT '[]', result_blob BLOB NOT NULL, created_at TEXT NOT NULL, created_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_rd_assess ON rd_assessments(org_id, project_id, created_at DESC);
CREATE TABLE IF NOT EXISTS rd_comparisons (
    comparison_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, prompt_id TEXT, prompt_text TEXT NOT NULL,
    result_blob BLOB NOT NULL, created_at TEXT NOT NULL, created_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_rd_comp ON rd_comparisons(org_id, project_id, created_at DESC);
CREATE TABLE IF NOT EXISTS rd_models (
    model_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, status TEXT NOT NULL,
    record_blob BLOB NOT NULL, created_at TEXT NOT NULL, created_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_rd_models ON rd_models(org_id, project_id, created_at DESC);
CREATE TABLE IF NOT EXISTS rd_recs (
    rec_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, rec_key TEXT NOT NULL,
    kind TEXT NOT NULL, check_id TEXT NOT NULL, dimension TEXT, url TEXT NOT NULL, url_key TEXT NOT NULL,
    prompt_id TEXT, prompt_text TEXT, priority TEXT NOT NULL, priority_score REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'open', assignee TEXT, note TEXT, body_json TEXT NOT NULL,
    verified_grade_id TEXT, history_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    UNIQUE(org_id, project_id, rec_key)
);
CREATE INDEX IF NOT EXISTS idx_rd_recs ON rd_recs(org_id, project_id, status, priority_score DESC);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _db() -> sqlite3.Connection:
    path = get_registry().db_path
    conn = db_connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    ensure_schema(conn, path, "readiness", _SCHEMA)
    return conn


def pack(obj: Any) -> bytes:
    return zlib.compress(json.dumps(obj, separators=(",", ":"), default=str).encode(), 6)


def unpack(blob: Optional[bytes]) -> Any:
    return None if blob is None else json.loads(zlib.decompress(blob).decode())


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


# ------------------------------------------------------------------------------ grades
def add_grade(org: str, pid: str, *, url: str, url_key: str, owner: str, source: str, batch_id: Optional[str],
              result: Dict[str, Any], doc: Dict[str, Any], inputs: Optional[Dict[str, Any]], status_code: Optional[int],
              html_sha256: Optional[str], actor: Optional[str]) -> Dict[str, Any]:
    gid = _id("grd")
    ts = now()
    dims = {k: d["score"] for k, d in result["dimensions"].items()}
    if inputs and inputs.get("html") and len(inputs["html"]) > MAX_STORED_HTML:
        inputs = {**inputs, "html": inputs["html"][:MAX_STORED_HTML], "html_truncated": True}
    with _db() as c:
        c.execute("INSERT INTO rd_grades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (gid, org, pid, url, url_key, owner, source, batch_id, result["scoring_version"], doc.get("content_sha256"),
                   html_sha256, status_code, result.get("overall"), result.get("band"), result.get("page_type"),
                   json.dumps(dims), (doc.get("title") or "")[:300], pack(result), pack(doc),
                   pack(inputs) if inputs is not None else None, ts, actor))
    return get_grade(org, pid, gid)


_LIGHT = ("grade_id", "url", "url_key", "owner", "source", "batch_id", "scoring_version", "content_sha256",
          "html_sha256", "status_code", "overall", "band", "page_type", "title", "created_at", "created_by")


def _cols(full: bool) -> str:
    """Lists do not read the stored page HTML (``inputs_blob``), nor the result and document unless asked."""
    return ", ".join((*_LIGHT, "dims_json", *(("result_blob", "doc_blob") if full else ())))


def _grade_row(r: sqlite3.Row, full: bool) -> Dict[str, Any]:
    out = {k: r[k] for k in _LIGHT}
    out["dimensions"] = json.loads(r["dims_json"])
    if full:
        out["result"] = unpack(r["result_blob"])
        out["doc"] = unpack(r["doc_blob"])
    return out


def get_grade(org: str, pid: str, gid: str, *, with_inputs: bool = False) -> Dict[str, Any]:
    with _db() as c:
        r = c.execute("SELECT * FROM rd_grades WHERE org_id=? AND project_id=? AND grade_id=?", (org, pid, gid)).fetchone()
    if not r:
        raise KeyError(gid)
    out = _grade_row(r, True)
    if with_inputs:
        out["inputs"] = unpack(r["inputs_blob"])
    return out


def grades(org: str, pid: str, *, url_key: Optional[str] = None, batch_id: Optional[str] = None, owner: Optional[str] = "own",
           source: Optional[str] = None, limit: int = 200, full: bool = False) -> List[Dict[str, Any]]:
    q, a = f"SELECT {_cols(full)} FROM rd_grades WHERE org_id=? AND project_id=?", [org, pid]
    for col, val in (("url_key", url_key), ("batch_id", batch_id), ("owner", owner), ("source", source)):
        if val is not None:
            q += f" AND {col}=?"
            a.append(val)
    q += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
    a.append(limit)
    with _db() as c:
        return [_grade_row(r, full) for r in c.execute(q, a).fetchall()]


def latest_per_url(org: str, pid: str, *, owner: str = "own", exclude_drafts: bool = True, full: bool = False,
                   limit: int = 2000) -> List[Dict[str, Any]]:
    """The newest grade of each URL (insertion order decides ties within a second), lowest score first."""
    d = "AND source != 'draft'" if exclude_drafts else ""
    q = (f"SELECT {_cols(full)} FROM rd_grades WHERE rowid IN (SELECT MAX(rowid) FROM rd_grades WHERE org_id=? AND project_id=? "
         f"AND owner=? {d} GROUP BY url_key) ORDER BY overall IS NULL, overall ASC, url LIMIT ?")
    with _db() as c:
        return [_grade_row(r, full) for r in c.execute(q, (org, pid, owner, limit)).fetchall()]


# ------------------------------------------------------------------------------ batches
def add_batch(org: str, pid: str, source: str, urls: Sequence[str], actor: Optional[str],
              trigger: str = "manual") -> Optional[Dict[str, Any]]:
    """Start a run, or None when one is already in progress (checked and inserted as one step)."""
    bid = _id("bat")
    with _db() as c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT 1 FROM rd_batches WHERE org_id=? AND project_id=? AND status='running'", (org, pid)).fetchone():
            c.rollback()
            return None
        c.execute("INSERT INTO rd_batches (batch_id, org_id, project_id, source, status, total, urls_json, created_at, created_by, trigger) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?)", (bid, org, pid, source, "running", len(urls), json.dumps(list(urls)), now(), actor, trigger))
    return get_batch(org, pid, bid)


def update_batch(org: str, pid: str, bid: str, **kw: Any) -> None:
    sets, a = [], []
    for k, v in kw.items():
        sets.append(f"{k}=?")
        a.append(json.dumps(v) if k in ("errors_json", "summary_json") else v)
    with _db() as c:
        c.execute(f"UPDATE rd_batches SET {', '.join(sets)} WHERE org_id=? AND project_id=? AND batch_id=?", (*a, org, pid, bid))


def bump_batch(org: str, pid: str, bid: str, ok: bool, error: Optional[Dict[str, Any]] = None) -> None:
    with _db() as c:
        if ok:
            c.execute("UPDATE rd_batches SET done = done + 1 WHERE org_id=? AND project_id=? AND batch_id=?", (org, pid, bid))
        else:
            r = c.execute("SELECT errors_json FROM rd_batches WHERE org_id=? AND project_id=? AND batch_id=?", (org, pid, bid)).fetchone()
            errs = (json.loads(r["errors_json"]) if r else [])[:199] + ([error] if error else [])
            c.execute("UPDATE rd_batches SET failed = failed + 1, errors_json=? WHERE org_id=? AND project_id=? AND batch_id=?",
                      (json.dumps(errs), org, pid, bid))


def get_batch(org: str, pid: str, bid: str) -> Dict[str, Any]:
    with _db() as c:
        r = c.execute("SELECT * FROM rd_batches WHERE org_id=? AND project_id=? AND batch_id=?", (org, pid, bid)).fetchone()
    if not r:
        raise KeyError(bid)
    return _batch(r)


def _batch(r: sqlite3.Row) -> Dict[str, Any]:
    out = dict(r)
    out["urls"] = json.loads(out.pop("urls_json"))
    out["errors"] = json.loads(out.pop("errors_json") or "[]")
    out["summary"] = json.loads(out.pop("summary_json") or "null")
    out.pop("org_id", None)
    out.pop("project_id", None)
    return out


def batches(org: str, pid: str, limit: int = 30) -> List[Dict[str, Any]]:
    with _db() as c:
        rows = c.execute("SELECT * FROM rd_batches WHERE org_id=? AND project_id=? ORDER BY created_at DESC LIMIT ?", (org, pid, limit)).fetchall()
    out = []
    for r in rows:
        b = _batch(r)
        b["urls"] = len(b["urls"])
        out.append(b)
    return out


STALE_AFTER = timedelta(hours=2)


def running_batch(org: str, pid: str) -> Optional[Dict[str, Any]]:
    """The run in progress, if any. A run still 'running' after ``STALE_AFTER`` was interrupted (for example by a
    restart): it is closed as failed so it cannot block new runs."""
    cutoff = (datetime.now(timezone.utc) - STALE_AFTER).isoformat(timespec="seconds")
    with _db() as c:
        c.execute("UPDATE rd_batches SET status='failed', finished_at=?, summary_json=? WHERE org_id=? AND project_id=? "
                  "AND status='running' AND created_at < ?",
                  (now(), json.dumps({"error": "Interrupted before it finished (the server restarted or the run timed out)."}),
                   org, pid, cutoff))
        r = c.execute("SELECT * FROM rd_batches WHERE org_id=? AND project_id=? AND status='running' ORDER BY created_at DESC LIMIT 1",
                      (org, pid)).fetchone()
    return _batch(r) if r else None


# ------------------------------------------------------------------------------ assessments, comparisons, models
def add_assessment(org: str, pid: str, *, grade_id: str, url: str, url_key: str, prompt_id: Optional[str], prompt_text: str,
                   result: Dict[str, Any], competitor_grade_ids: Sequence[str], actor: Optional[str]) -> Dict[str, Any]:
    aid = _id("cra")
    with _db() as c:
        c.execute("INSERT INTO rd_assessments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (aid, org, pid, grade_id, url, url_key, prompt_id, prompt_text, result.get("score"),
                   json.dumps(list(competitor_grade_ids)), pack(result), now(), actor))
    return get_assessment(org, pid, aid)


def _assess(r: sqlite3.Row, full: bool) -> Dict[str, Any]:
    out = {k: r[k] for k in ("assessment_id", "grade_id", "url", "url_key", "prompt_id", "prompt_text", "score", "created_at", "created_by")}
    out["competitor_grade_ids"] = json.loads(r["competitor_grade_ids"])
    if full:
        out["result"] = unpack(r["result_blob"])
    return out


def get_assessment(org: str, pid: str, aid: str) -> Dict[str, Any]:
    with _db() as c:
        r = c.execute("SELECT * FROM rd_assessments WHERE org_id=? AND project_id=? AND assessment_id=?", (org, pid, aid)).fetchone()
    if not r:
        raise KeyError(aid)
    return _assess(r, True)


def assessments(org: str, pid: str, *, prompt_id: Optional[str] = None, url_key: Optional[str] = None, limit: int = 200,
                full: bool = False) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM rd_assessments WHERE org_id=? AND project_id=?", [org, pid]
    if prompt_id:
        q += " AND prompt_id=?"
        a.append(prompt_id)
    if url_key:
        q += " AND url_key=?"
        a.append(url_key)
    q += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
    a.append(limit)
    with _db() as c:
        return [_assess(r, full) for r in c.execute(q, a).fetchall()]


def add_comparison(org: str, pid: str, prompt_id: Optional[str], prompt_text: str, result: Dict[str, Any], actor: Optional[str]) -> Dict[str, Any]:
    cid = _id("cmp")
    with _db() as c:
        c.execute("INSERT INTO rd_comparisons VALUES (?,?,?,?,?,?,?,?)", (cid, org, pid, prompt_id, prompt_text, pack(result), now(), actor))
    return get_comparison(org, pid, cid)


def get_comparison(org: str, pid: str, cid: str) -> Dict[str, Any]:
    with _db() as c:
        r = c.execute("SELECT * FROM rd_comparisons WHERE org_id=? AND project_id=? AND comparison_id=?", (org, pid, cid)).fetchone()
    if not r:
        raise KeyError(cid)
    return {"comparison_id": r["comparison_id"], "prompt_id": r["prompt_id"], "prompt_text": r["prompt_text"],
            "created_at": r["created_at"], "created_by": r["created_by"], "result": unpack(r["result_blob"])}


def comparisons(org: str, pid: str, limit: int = 50) -> List[Dict[str, Any]]:
    with _db() as c:
        rows = c.execute("SELECT comparison_id, prompt_id, prompt_text, created_at, created_by FROM rd_comparisons "
                         "WHERE org_id=? AND project_id=? ORDER BY created_at DESC LIMIT ?", (org, pid, limit)).fetchall()
    return [dict(r) for r in rows]


def add_model(org: str, pid: str, record: Dict[str, Any], actor: Optional[str]) -> Dict[str, Any]:
    mid = _id("mdl")
    record = {**record, "model_id": mid, "trained_at": now()}
    with _db() as c:
        c.execute("INSERT INTO rd_models VALUES (?,?,?,?,?,?,?)", (mid, org, pid, record["status"], pack(record), record["trained_at"], actor))
    return record


def latest_model(org: str, pid: str, *, validated_only: bool = False) -> Optional[Dict[str, Any]]:
    q = "SELECT record_blob FROM rd_models WHERE org_id=? AND project_id=?" + (" AND status='validated'" if validated_only else "") \
        + " ORDER BY created_at DESC, rowid DESC LIMIT 1"
    with _db() as c:
        r = c.execute(q, (org, pid)).fetchone()
    return unpack(r["record_blob"]) if r else None


def models(org: str, pid: str, limit: int = 20) -> List[Dict[str, Any]]:
    with _db() as c:
        rows = c.execute("SELECT record_blob FROM rd_models WHERE org_id=? AND project_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                         (org, pid, limit)).fetchall()
    out = []
    for r in rows:
        m = unpack(r["record_blob"])
        out.append({k: m.get(k) for k in ("model_id", "status", "reason", "trained_at", "rows", "metrics", "model_version")})
    return out


# ------------------------------------------------------------------------------ improvement queue
def upsert_recs(org: str, pid: str, recs: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    """Insert new recommendations; refresh open ones with the latest evidence; reopen verified ones that regressed."""
    added = updated = reopened = 0
    ts = now()
    with _db() as c:
        for rec in recs:
            r = c.execute("SELECT rec_id, status, history_json FROM rd_recs WHERE org_id=? AND project_id=? AND rec_key=?",
                          (org, pid, rec["rec_key"])).fetchone()
            body = json.dumps(rec, default=str)
            if not r:
                c.execute("INSERT INTO rd_recs (rec_id, org_id, project_id, rec_key, kind, check_id, dimension, url, url_key, prompt_id, "
                          "prompt_text, priority, priority_score, status, body_json, history_json, created_at, updated_at) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (_id("rec"), org, pid, rec["rec_key"], rec["kind"], rec["check_id"], rec.get("dimension"), rec["url"],
                           rec["url_key"], rec.get("prompt_id"), rec.get("prompt_text"), rec["priority"], rec["priority_score"],
                           "open", body, json.dumps([{"at": ts, "event": "found", "by": "grader"}]), ts, ts))
                added += 1
            elif r["status"] in ("open", "in_progress", "done"):
                c.execute("UPDATE rd_recs SET body_json=?, priority=?, priority_score=?, updated_at=? WHERE rec_id=?",
                          (body, rec["priority"], rec["priority_score"], ts, r["rec_id"]))
                updated += 1
            elif r["status"] == "verified":
                hist = json.loads(r["history_json"]) + [{"at": ts, "event": "regressed", "by": "grader"}]
                c.execute("UPDATE rd_recs SET body_json=?, status='open', verified_grade_id=NULL, history_json=?, updated_at=? WHERE rec_id=?",
                          (body, json.dumps(hist), ts, r["rec_id"]))
                reopened += 1
    return {"added": added, "updated": updated, "reopened": reopened}


def verify_recs(org: str, pid: str, url_key: str, passing_checks: Sequence[str], grade_id: str, kind: str = "readiness",
                prompt_id: Optional[str] = None) -> int:
    """Mark open recommendations whose check now passes as verified, citing the grade that showed it."""
    if not passing_checks:
        return 0
    ts = now()
    n = 0
    with _db() as c:
        q = ("SELECT rec_id, history_json, check_id FROM rd_recs WHERE org_id=? AND project_id=? AND url_key=? AND kind=? "
             "AND status IN ('open','in_progress','done')")
        a: List[Any] = [org, pid, url_key, kind]
        if prompt_id is not None:
            q += " AND prompt_id=?"
            a.append(prompt_id)
        for r in c.execute(q, a).fetchall():
            if r["check_id"] in passing_checks:
                hist = json.loads(r["history_json"]) + [{"at": ts, "event": "verified", "by": "grader", "evidence": grade_id}]
                c.execute("UPDATE rd_recs SET status='verified', verified_grade_id=?, history_json=?, updated_at=? WHERE rec_id=?",
                          (grade_id, json.dumps(hist), ts, r["rec_id"]))
                n += 1
    return n


def _rec(r: sqlite3.Row) -> Dict[str, Any]:
    body = json.loads(r["body_json"])
    return {**body, "rec_id": r["rec_id"], "status": r["status"], "assignee": r["assignee"], "note": r["note"],
            "priority": r["priority"], "priority_score": r["priority_score"], "verified_grade_id": r["verified_grade_id"],
            "history": json.loads(r["history_json"]), "created_at": r["created_at"], "updated_at": r["updated_at"]}


def recs(org: str, pid: str, *, status: Optional[str] = None, url_key: Optional[str] = None, prompt_id: Optional[str] = None,
         priority: Optional[str] = None, limit: int = 500) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM rd_recs WHERE org_id=? AND project_id=?", [org, pid]
    for col, val in (("status", status), ("url_key", url_key), ("prompt_id", prompt_id), ("priority", priority)):
        if val:
            q += f" AND {col}=?"
            a.append(val)
    q += " ORDER BY CASE status WHEN 'open' THEN 0 WHEN 'in_progress' THEN 1 WHEN 'done' THEN 2 WHEN 'verified' THEN 3 ELSE 4 END, priority_score DESC, created_at LIMIT ?"
    a.append(limit)
    with _db() as c:
        return [_rec(r) for r in c.execute(q, a).fetchall()]


def get_rec(org: str, pid: str, rec_id: str) -> Dict[str, Any]:
    with _db() as c:
        r = c.execute("SELECT * FROM rd_recs WHERE org_id=? AND project_id=? AND rec_id=?", (org, pid, rec_id)).fetchone()
    if not r:
        raise KeyError(rec_id)
    return _rec(r)


def update_rec(org: str, pid: str, rec_id: str, actor: str, *, status: Optional[str] = None, assignee: Optional[str] = None,
               note: Optional[str] = None) -> Dict[str, Any]:
    cur = get_rec(org, pid, rec_id)
    if status is not None and status not in QUEUE_STATUSES:
        raise ValueError(f"Status must be one of {', '.join(QUEUE_STATUSES)}.")
    if status == "verified":
        raise ValueError("Only a re-grade that passes the check can mark a recommendation verified.")
    hist = cur["history"] + [{"at": now(), "by": actor, "event": f"status → {status}" if status else "edited",
                              **({"note": note[:500]} if note else {})}]
    with _db() as c:
        c.execute("UPDATE rd_recs SET status=COALESCE(?, status), assignee=COALESCE(?, assignee), note=COALESCE(?, note), "
                  "history_json=?, updated_at=? WHERE org_id=? AND project_id=? AND rec_id=?",
                  (status, assignee, note[:2000] if note else None, json.dumps(hist), now(), org, pid, rec_id))
    return get_rec(org, pid, rec_id)


def rec_counts(org: str, pid: str) -> Dict[str, Any]:
    with _db() as c:
        rows = c.execute("SELECT status, priority, COUNT(*) n FROM rd_recs WHERE org_id=? AND project_id=? GROUP BY status, priority",
                         (org, pid)).fetchall()
    by_status: Dict[str, int] = {}
    open_by_priority: Dict[str, int] = {}
    for r in rows:
        by_status[r["status"]] = by_status.get(r["status"], 0) + r["n"]
        if r["status"] in ("open", "in_progress"):
            open_by_priority[r["priority"]] = open_by_priority.get(r["priority"], 0) + r["n"]
    return {"by_status": by_status, "open_by_priority": open_by_priority}
