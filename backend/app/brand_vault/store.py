"""Brand Knowledge Vault storage. Every table is keyed by (org_id, project_id); every query filters on both.

Approval model:
* Profile: edits create a new *draft* version; a person approves a version, which becomes the one
  every consumer reads. Older versions stay for history.
* Claims: created (by a person, a document or an AI suggestion) as ``proposed``. Only a person can
  approve, and approval requires at least one piece of evidence. Editing an approved claim creates a
  new proposed version; the approved one stays in force until the revision is approved, then it is
  ``superseded`` (kept, with its validity closed, so FactCheck can recognise outdated statements).
* Every state change is written to ``brand_claim_history`` with a snapshot.
"""
from __future__ import annotations

import json
import sqlite3
from app.db.compat import connect as db_connect
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional, Sequence

_SCHEMA = """
CREATE TABLE IF NOT EXISTS brand_profile_versions (
    org_id TEXT NOT NULL, project_id TEXT NOT NULL, version INTEGER NOT NULL,
    data_json TEXT NOT NULL, status TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL, created_at TEXT NOT NULL, approved_by TEXT, approved_at TEXT,
    PRIMARY KEY (org_id, project_id, version)
);
CREATE TABLE IF NOT EXISTS brand_documents (
    doc_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, kind TEXT NOT NULL,
    title TEXT NOT NULL, source_ref TEXT NOT NULL, sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL,
    status TEXT NOT NULL, error TEXT, metadata_json TEXT NOT NULL DEFAULT '{}', sections INTEGER NOT NULL DEFAULT 0,
    chunks INTEGER NOT NULL DEFAULT 0, claims_proposed INTEGER NOT NULL DEFAULT 0, embeddings TEXT NOT NULL DEFAULT 'none',
    created_by TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bv_docs ON brand_documents(org_id, project_id);
CREATE TABLE IF NOT EXISTS brand_chunks (
    chunk_id TEXT PRIMARY KEY, doc_id TEXT NOT NULL, org_id TEXT NOT NULL, project_id TEXT NOT NULL,
    section TEXT NOT NULL, ordinal INTEGER NOT NULL, text TEXT NOT NULL, sha256 TEXT NOT NULL,
    char_start INTEGER NOT NULL, char_end INTEGER NOT NULL, page INTEGER, embedding BLOB, embedding_model TEXT
);
CREATE INDEX IF NOT EXISTS idx_bv_chunks ON brand_chunks(org_id, project_id, doc_id);
CREATE TABLE IF NOT EXISTS brand_claims (
    claim_id TEXT PRIMARY KEY, lineage_id TEXT NOT NULL, version INTEGER NOT NULL,
    org_id TEXT NOT NULL, project_id TEXT NOT NULL, category TEXT NOT NULL, subject TEXT NOT NULL,
    statement TEXT NOT NULL, value TEXT NOT NULL DEFAULT '', disallowed_json TEXT NOT NULL DEFAULT '[]',
    entity TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, source_type TEXT NOT NULL,
    is_exhaustive INTEGER NOT NULL DEFAULT 0, key_fact INTEGER NOT NULL DEFAULT 0,
    valid_from TEXT, valid_until TEXT, review_interval_days INTEGER NOT NULL DEFAULT 180,
    last_verified_at TEXT, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
    approved_by TEXT, approved_at TEXT, superseded_by TEXT, note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_bv_claims ON brand_claims(org_id, project_id, status);
CREATE TABLE IF NOT EXISTS brand_claim_evidence (
    evidence_id TEXT PRIMARY KEY, claim_id TEXT NOT NULL, org_id TEXT NOT NULL, project_id TEXT NOT NULL,
    kind TEXT NOT NULL, doc_id TEXT, chunk_id TEXT, url TEXT, quote TEXT NOT NULL DEFAULT '',
    added_by TEXT NOT NULL, added_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS brand_claim_history (
    event_id TEXT PRIMARY KEY, claim_id TEXT NOT NULL, lineage_id TEXT NOT NULL, org_id TEXT NOT NULL,
    project_id TEXT NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '', snapshot_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bv_hist ON brand_claim_history(org_id, project_id, lineage_id);
CREATE TABLE IF NOT EXISTS brand_factchecks (
    result_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, observation_id TEXT NOT NULL,
    engine_key TEXT NOT NULL, location_key TEXT NOT NULL, observed_at TEXT NOT NULL, prompt_text TEXT NOT NULL,
    statement TEXT, span_start INTEGER, span_end INTEGER, category TEXT, issue_type TEXT, status TEXT NOT NULL,
    claim_ids_json TEXT NOT NULL DEFAULT '[]', ai_values_json TEXT NOT NULL DEFAULT '[]',
    explanation TEXT NOT NULL, confidence REAL NOT NULL, method TEXT NOT NULL, registry_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bv_fc ON brand_factchecks(org_id, project_id, observed_at);
CREATE INDEX IF NOT EXISTS idx_bv_fc_obs ON brand_factchecks(observation_id);
CREATE TABLE IF NOT EXISTS brand_factcheck_done (
    observation_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL,
    method TEXT NOT NULL, registry_hash TEXT NOT NULL, checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS brand_impersonation (
    candidate_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, kind TEXT NOT NULL,
    target TEXT NOT NULL, sources_json TEXT NOT NULL DEFAULT '[]', similarity_json TEXT NOT NULL DEFAULT '{}',
    checked_at TEXT, check_json TEXT, verdict TEXT NOT NULL DEFAULT 'unchecked', risk TEXT NOT NULL DEFAULT 'unknown',
    review_status TEXT NOT NULL DEFAULT 'open', review_note TEXT NOT NULL DEFAULT '', reviewed_by TEXT,
    reviewed_at TEXT, first_seen TEXT NOT NULL, UNIQUE (org_id, project_id, kind, target)
);
CREATE TABLE IF NOT EXISTS brand_alert_status (
    org_id TEXT NOT NULL, project_id TEXT NOT NULL, alert_key TEXT NOT NULL, status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '', actor TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id, alert_key)
);
CREATE TABLE IF NOT EXISTS brand_knowledge_access (
    access_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, consumer TEXT NOT NULL,
    actor TEXT NOT NULL, profile_version INTEGER, claims INTEGER NOT NULL, registry_hash TEXT NOT NULL, at TEXT NOT NULL
);
"""
_ready: set = set()
_lock = threading.Lock()

CLAIM_STATUSES = ("proposed", "approved", "rejected", "superseded", "retired")
CLAIM_SOURCES = ("manual", "document", "ai_suggested", "legacy_fact")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _id(prefix: str) -> str:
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


# ------------------------------------------------------------------------------ profile
def _profile_row(r: sqlite3.Row) -> Dict[str, Any]:
    return {"version": r["version"], "status": r["status"], "data": json.loads(r["data_json"]), "note": r["note"],
            "created_by": r["created_by"], "created_at": r["created_at"], "approved_by": r["approved_by"],
            "approved_at": r["approved_at"]}


def profile_versions(org_id: str, project_id: str) -> List[Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM brand_profile_versions WHERE org_id = ? AND project_id = ? ORDER BY version DESC",
                         (org_id, project_id)).fetchall()
    return [_profile_row(r) for r in rows]


def save_profile_draft(org_id: str, project_id: str, data: Dict[str, Any], actor: str, note: str = "") -> Dict[str, Any]:
    with connect() as c:
        cur = c.execute("SELECT MAX(version) FROM brand_profile_versions WHERE org_id = ? AND project_id = ?",
                        (org_id, project_id)).fetchone()[0] or 0
        # An unapproved draft is replaced in place rather than piling up versions.
        last = c.execute("SELECT status FROM brand_profile_versions WHERE org_id = ? AND project_id = ? AND version = ?",
                         (org_id, project_id, cur)).fetchone()
        version = cur if last and last["status"] == "draft" else cur + 1
        c.execute("INSERT OR REPLACE INTO brand_profile_versions (org_id, project_id, version, data_json, status, note, "
                  "created_by, created_at) VALUES (?, ?, ?, ?, 'draft', ?, ?, ?)",
                  (org_id, project_id, version, json.dumps(data), note[:500], actor, now()))
    return next(v for v in profile_versions(org_id, project_id) if v["version"] == version)


def approve_profile(org_id: str, project_id: str, version: int, actor: str) -> Dict[str, Any]:
    with connect() as c:
        r = c.execute("SELECT status FROM brand_profile_versions WHERE org_id = ? AND project_id = ? AND version = ?",
                      (org_id, project_id, version)).fetchone()
        if not r:
            raise KeyError(version)
        if r["status"] != "draft":
            raise ValueError("Only a draft version can be approved.")
        c.execute("UPDATE brand_profile_versions SET status = 'superseded' WHERE org_id = ? AND project_id = ? "
                  "AND status = 'approved'", (org_id, project_id))
        c.execute("UPDATE brand_profile_versions SET status = 'approved', approved_by = ?, approved_at = ? "
                  "WHERE org_id = ? AND project_id = ? AND version = ?", (actor, now(), org_id, project_id, version))
    return next(v for v in profile_versions(org_id, project_id) if v["version"] == version)


def approved_profile(org_id: str, project_id: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        r = c.execute("SELECT * FROM brand_profile_versions WHERE org_id = ? AND project_id = ? AND status = 'approved'",
                      (org_id, project_id)).fetchone()
    return _profile_row(r) if r else None


# ------------------------------------------------------------------------------ documents & chunks
def find_document_by_hash(org_id: str, project_id: str, sha: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        r = c.execute("SELECT * FROM brand_documents WHERE org_id = ? AND project_id = ? AND sha256 = ?",
                      (org_id, project_id, sha)).fetchone()
    return _doc_row(r) if r else None


def _doc_row(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    d["metadata"] = json.loads(d.pop("metadata_json") or "{}")
    return d


def save_document(org_id: str, project_id: str, doc: Dict[str, Any], chunks: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    doc_id = doc.get("doc_id") or _id("doc")
    with connect() as c:
        c.execute("INSERT INTO brand_documents (doc_id, org_id, project_id, kind, title, source_ref, sha256, size_bytes, "
                  "status, error, metadata_json, sections, chunks, claims_proposed, embeddings, created_by, created_at) "
                  "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (doc_id, org_id, project_id, doc["kind"], doc["title"][:300], doc["source_ref"][:1000], doc["sha256"],
                   doc["size_bytes"], doc["status"], doc.get("error"), json.dumps(doc.get("metadata") or {}),
                   doc.get("sections", 0), len(chunks), 0, doc.get("embeddings", "none"), doc["created_by"], now()))
        for i, ch in enumerate(chunks):
            c.execute("INSERT INTO brand_chunks (chunk_id, doc_id, org_id, project_id, section, ordinal, text, sha256, "
                      "char_start, char_end, page, embedding, embedding_model) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (f"{doc_id}:{i}", doc_id, org_id, project_id, ch["section"][:300], i, ch["text"], ch["sha256"],
                       ch["start"], ch["end"], ch.get("page"), ch.get("embedding"), ch.get("embedding_model")))
    return get_document(org_id, project_id, doc_id)  # type: ignore[return-value]


def set_document_claims(doc_id: str, n: int) -> None:
    with connect() as c:
        c.execute("UPDATE brand_documents SET claims_proposed = ? WHERE doc_id = ?", (n, doc_id))


def get_document(org_id: str, project_id: str, doc_id: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        r = c.execute("SELECT * FROM brand_documents WHERE org_id = ? AND project_id = ? AND doc_id = ?",
                      (org_id, project_id, doc_id)).fetchone()
    return _doc_row(r) if r else None


def list_documents(org_id: str, project_id: str) -> List[Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM brand_documents WHERE org_id = ? AND project_id = ? ORDER BY created_at DESC",
                         (org_id, project_id)).fetchall()
    return [_doc_row(r) for r in rows]


def delete_document(org_id: str, project_id: str, doc_id: str) -> bool:
    """Removes the document and its chunks. Claims keep their evidence quote; the link is marked removed."""
    with connect() as c:
        n = c.execute("DELETE FROM brand_documents WHERE org_id = ? AND project_id = ? AND doc_id = ?",
                      (org_id, project_id, doc_id)).rowcount
        c.execute("DELETE FROM brand_chunks WHERE org_id = ? AND project_id = ? AND doc_id = ?", (org_id, project_id, doc_id))
        c.execute("UPDATE brand_claim_evidence SET kind = 'document_removed', chunk_id = NULL WHERE org_id = ? AND "
                  "project_id = ? AND doc_id = ?", (org_id, project_id, doc_id))
    return n > 0


def chunks(org_id: str, project_id: str, doc_id: Optional[str] = None, *, with_vectors: bool = False) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM brand_chunks WHERE org_id = ? AND project_id = ?"
    args: List[Any] = [org_id, project_id]
    if doc_id:
        sql += " AND doc_id = ?"
        args.append(doc_id)
    with connect() as c:
        rows = c.execute(sql + " ORDER BY doc_id, ordinal", args).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        if not with_vectors:
            d["has_embedding"] = d.pop("embedding") is not None
        out.append(d)
    return out


# ------------------------------------------------------------------------------ claims
def _claim_row(r: sqlite3.Row, evidence: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    d = dict(r)
    d["disallowed_values"] = json.loads(d.pop("disallowed_json") or "[]")
    d["is_exhaustive"], d["key_fact"] = bool(d["is_exhaustive"]), bool(d["key_fact"])
    d["evidence"] = evidence if evidence is not None else []
    d["review_due_at"] = None
    if d["status"] == "approved":
        base = d["last_verified_at"] or d["approved_at"]
        if base:
            d["review_due_at"] = (datetime.fromisoformat(base) + timedelta(days=d["review_interval_days"])).isoformat()
    d["validity"] = validity(d)
    return d


def validity(claim: Dict[str, Any], at: Optional[str] = None) -> str:
    """current | not_yet_valid | expired | review_overdue | inactive (not approved)."""
    if claim["status"] != "approved":
        return "inactive"
    t = at or now()
    if claim.get("valid_from") and t < claim["valid_from"]:
        return "not_yet_valid"
    if claim.get("valid_until") and t >= claim["valid_until"]:
        return "expired"
    if claim.get("review_due_at") and t >= claim["review_due_at"]:
        return "review_overdue"
    return "current"


def _evidence_for(c: sqlite3.Connection, ids: Sequence[str]) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {i: [] for i in ids}
    if not ids:
        return out
    for i in range(0, len(ids), 500):
        part = list(ids[i:i + 500])
        for r in c.execute(f"SELECT * FROM brand_claim_evidence WHERE claim_id IN ({','.join('?' * len(part))}) "
                           "ORDER BY added_at", part):
            out[r["claim_id"]].append(dict(r))
    return out


def query_claims(org_id: str, project_id: str, *, statuses: Optional[Sequence[str]] = None,
                 categories: Optional[Sequence[str]] = None, claim_ids: Optional[Sequence[str]] = None,
                 lineage_id: Optional[str] = None) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM brand_claims WHERE org_id = ? AND project_id = ?"
    args: List[Any] = [org_id, project_id]
    for col, vals in (("status", statuses), ("category", categories), ("claim_id", claim_ids)):
        if vals:
            sql += f" AND {col} IN ({','.join('?' * len(vals))})"
            args.extend(vals)
    if lineage_id:
        sql += " AND lineage_id = ?"
        args.append(lineage_id)
    with connect() as c:
        rows = c.execute(sql + " ORDER BY category, subject, version DESC", args).fetchall()
        ev = _evidence_for(c, [r["claim_id"] for r in rows])
    return [_claim_row(r, ev[r["claim_id"]]) for r in rows]


def get_claim(org_id: str, project_id: str, claim_id: str) -> Optional[Dict[str, Any]]:
    found = query_claims(org_id, project_id, claim_ids=[claim_id])
    return found[0] if found else None


def _history(c: sqlite3.Connection, claim: Dict[str, Any], action: str, actor: str, note: str = "") -> None:
    snap = {k: claim.get(k) for k in ("category", "subject", "statement", "value", "disallowed_values", "status",
                                       "valid_from", "valid_until", "is_exhaustive", "key_fact", "version")}
    c.execute("INSERT INTO brand_claim_history (event_id, claim_id, lineage_id, org_id, project_id, action, actor, at, "
              "note, snapshot_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
              (_id("evt"), claim["claim_id"], claim["lineage_id"], claim["org_id"], claim["project_id"], action, actor,
               now(), note[:500], json.dumps(snap)))


def insert_claim(org_id: str, project_id: str, data: Dict[str, Any], *, actor: str, source_type: str,
                 lineage_id: Optional[str] = None, version: int = 1, note: str = "") -> Dict[str, Any]:
    cid = _id("clm")
    row = {"claim_id": cid, "lineage_id": lineage_id or cid, "version": version, "org_id": org_id,
           "project_id": project_id, "status": "proposed", "source_type": source_type, **data}
    with connect() as c:
        c.execute("INSERT INTO brand_claims (claim_id, lineage_id, version, org_id, project_id, category, subject, statement, "
                  "value, disallowed_json, entity, status, source_type, is_exhaustive, key_fact, valid_from, valid_until, "
                  "review_interval_days, created_by, created_at, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed', ?, "
                  "?, ?, ?, ?, ?, ?, ?, ?)",
                  (cid, row["lineage_id"], version, org_id, project_id, data["category"], data["subject"], data["statement"],
                   data.get("value", ""), json.dumps(data.get("disallowed_values") or []), data.get("entity", ""),
                   source_type, int(bool(data.get("is_exhaustive"))), int(bool(data.get("key_fact"))),
                   data.get("valid_from"), data.get("valid_until"), int(data.get("review_interval_days") or 180), actor,
                   now(), note[:500]))
        _history(c, row, "proposed" if version == 1 else "revision_proposed", actor, note)
    return get_claim(org_id, project_id, cid)  # type: ignore[return-value]


def update_proposed(org_id: str, project_id: str, claim_id: str, data: Dict[str, Any], actor: str) -> Dict[str, Any]:
    cols = {"category": "category", "subject": "subject", "statement": "statement", "value": "value",
            "entity": "entity", "valid_from": "valid_from", "valid_until": "valid_until",
            "review_interval_days": "review_interval_days"}
    sets, args = [], []
    for k, col in cols.items():
        if k in data:
            sets.append(f"{col} = ?")
            args.append(data[k])
    for k in ("is_exhaustive", "key_fact"):
        if k in data:
            sets.append(f"{k} = ?")
            args.append(int(bool(data[k])))
    if "disallowed_values" in data:
        sets.append("disallowed_json = ?")
        args.append(json.dumps(data["disallowed_values"] or []))
    if not sets:
        return get_claim(org_id, project_id, claim_id)  # type: ignore[return-value]
    with connect() as c:
        c.execute(f"UPDATE brand_claims SET {', '.join(sets)} WHERE org_id = ? AND project_id = ? AND claim_id = ? "
                  "AND status = 'proposed'", args + [org_id, project_id, claim_id])
    claim = get_claim(org_id, project_id, claim_id)
    with connect() as c:
        _history(c, claim, "edited", actor)  # type: ignore[arg-type]
    return claim  # type: ignore[return-value]


def set_claim_status(org_id: str, project_id: str, claim_id: str, status: str, actor: str, note: str = "") -> Dict[str, Any]:
    claim = get_claim(org_id, project_id, claim_id)
    if claim is None:
        raise KeyError(claim_id)
    t = now()
    with connect() as c:
        if status == "approved":
            prior = c.execute("SELECT claim_id FROM brand_claims WHERE org_id = ? AND project_id = ? AND lineage_id = ? "
                              "AND status = 'approved' AND claim_id != ?",
                              (org_id, project_id, claim["lineage_id"], claim_id)).fetchall()
            for p in prior:
                c.execute("UPDATE brand_claims SET status = 'superseded', superseded_by = ?, "
                          "valid_until = COALESCE(valid_until, ?) WHERE claim_id = ?", (claim_id, t, p["claim_id"]))
            c.execute("UPDATE brand_claims SET status = 'approved', approved_by = ?, approved_at = ?, last_verified_at = ? "
                      "WHERE claim_id = ?", (actor, t, t, claim_id))
            for p in prior:
                old = dict(c.execute("SELECT * FROM brand_claims WHERE claim_id = ?", (p["claim_id"],)).fetchone())
                old["disallowed_values"] = json.loads(old["disallowed_json"])
                _history(c, old, "superseded", actor, f"Replaced by version {claim['version']}.")
        elif status == "retired":
            c.execute("UPDATE brand_claims SET status = 'retired', valid_until = COALESCE(valid_until, ?) WHERE claim_id = ?",
                      (t, claim_id))
        else:
            c.execute("UPDATE brand_claims SET status = ? WHERE claim_id = ?", (status, claim_id))
    claim = get_claim(org_id, project_id, claim_id)
    with connect() as c:
        _history(c, claim, status, actor, note)  # type: ignore[arg-type]
    return claim  # type: ignore[return-value]


def mark_verified(org_id: str, project_id: str, claim_id: str, actor: str, note: str = "") -> Dict[str, Any]:
    with connect() as c:
        c.execute("UPDATE brand_claims SET last_verified_at = ? WHERE org_id = ? AND project_id = ? AND claim_id = ?",
                  (now(), org_id, project_id, claim_id))
    claim = get_claim(org_id, project_id, claim_id)
    if claim is None:
        raise KeyError(claim_id)
    with connect() as c:
        _history(c, claim, "reverified", actor, note)
    return claim


def add_evidence(org_id: str, project_id: str, claim_id: str, ev: Dict[str, Any], actor: str) -> Dict[str, Any]:
    claim = get_claim(org_id, project_id, claim_id)
    if claim is None:
        raise KeyError(claim_id)
    with connect() as c:
        c.execute("INSERT INTO brand_claim_evidence (evidence_id, claim_id, org_id, project_id, kind, doc_id, chunk_id, url, "
                  "quote, added_by, added_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (_id("evd"), claim_id, org_id, project_id, ev["kind"], ev.get("doc_id"), ev.get("chunk_id"), ev.get("url"),
                   (ev.get("quote") or "")[:2000], actor, now()))
        _history(c, claim, "evidence_added", actor, ev.get("url") or ev.get("doc_id") or ev["kind"])
    return get_claim(org_id, project_id, claim_id)  # type: ignore[return-value]


def claim_history(org_id: str, project_id: str, lineage_id: str) -> List[Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM brand_claim_history WHERE org_id = ? AND project_id = ? AND lineage_id = ? "
                         "ORDER BY at, rowid", (org_id, project_id, lineage_id)).fetchall()
    return [{**{k: r[k] for k in ("event_id", "claim_id", "action", "actor", "at", "note")},
             "snapshot": json.loads(r["snapshot_json"])} for r in rows]


def registry_hash(org_id: str, project_id: str) -> str:
    """Changes whenever an approved claim or its validity changes; FactCheck re-runs on change."""
    import hashlib

    with connect() as c:
        rows = c.execute("SELECT claim_id, status, value, disallowed_json, valid_from, valid_until, statement FROM brand_claims "
                         "WHERE org_id = ? AND project_id = ? AND status IN ('approved', 'superseded') ORDER BY claim_id",
                         (org_id, project_id)).fetchall()
        prof = c.execute("SELECT version FROM brand_profile_versions WHERE org_id = ? AND project_id = ? AND status = "
                         "'approved'", (org_id, project_id)).fetchone()
        imp = c.execute("SELECT COUNT(*) FROM brand_impersonation WHERE org_id = ? AND project_id = ? AND risk IN "
                        "('high', 'medium')", (org_id, project_id)).fetchone()[0]
    h = hashlib.sha256(json.dumps([[tuple(r) for r in rows], prof[0] if prof else None, imp]).encode()).hexdigest()
    return h[:16]


# ------------------------------------------------------------------------------ factcheck
def save_factchecks(org_id: str, project_id: str, obs: Dict[str, Any], results: Sequence[Dict[str, Any]],
                    method: str, rhash: str) -> None:
    with connect() as c:
        c.execute("DELETE FROM brand_factchecks WHERE observation_id = ? AND org_id = ? AND project_id = ?",
                  (obs["observation_id"], org_id, project_id))
        for i, r in enumerate(results):
            c.execute("INSERT INTO brand_factchecks (result_id, org_id, project_id, observation_id, engine_key, location_key, "
                      "observed_at, prompt_text, statement, span_start, span_end, category, issue_type, status, "
                      "claim_ids_json, ai_values_json, explanation, confidence, method, registry_hash, created_at) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (f"{obs['observation_id']}:fc{i}", org_id, project_id, obs["observation_id"], obs["engine_key"],
                       obs["location_key"], obs["observed_at"], obs.get("prompt_text") or "", r.get("statement"),
                       r.get("start"), r.get("end"), r.get("category"), r.get("issue_type"), r["status"],
                       json.dumps(r.get("claim_ids") or []), json.dumps(r.get("ai_values") or []), r["explanation"],
                       r["confidence"], method, rhash, now()))
        c.execute("INSERT INTO brand_factcheck_done (observation_id, org_id, project_id, method, registry_hash, checked_at) "
                  "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(observation_id) DO UPDATE SET method = excluded.method, "
                  "registry_hash = excluded.registry_hash, checked_at = excluded.checked_at",
                  (obs["observation_id"], org_id, project_id, method, rhash, now()))


def observations_to_check(org_id: str, project_id: str, method: str, rhash: str, limit: int = 2000) -> List[str]:
    with connect() as c:
        rows = c.execute(
            "SELECT o.observation_id FROM ai_visibility_observations o LEFT JOIN brand_factcheck_done d "
            "ON d.observation_id = o.observation_id WHERE o.org_id = ? AND o.project_id = ? AND o.status = 'SUCCESS' "
            "AND (d.observation_id IS NULL OR d.method != ? OR d.registry_hash != ?) ORDER BY o.observed_at LIMIT ?",
            (org_id, project_id, method, rhash, limit)).fetchall()
    return [r[0] for r in rows]


def query_factchecks(org_id: str, project_id: str, *, since: Optional[str] = None,
                     statuses: Optional[Sequence[str]] = None, observation_id: Optional[str] = None,
                     engines: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM brand_factchecks WHERE org_id = ? AND project_id = ?"
    args: List[Any] = [org_id, project_id]
    if since:
        sql += " AND observed_at >= ?"
        args.append(since)
    if observation_id:
        sql += " AND observation_id = ?"
        args.append(observation_id)
    for col, vals in (("status", statuses), ("engine_key", engines)):
        if vals:
            sql += f" AND {col} IN ({','.join('?' * len(vals))})"
            args.extend(vals)
    with connect() as c:
        rows = c.execute(sql + " ORDER BY observed_at DESC, result_id", args).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["claim_ids"] = json.loads(d.pop("claim_ids_json"))
        d["ai_values"] = json.loads(d.pop("ai_values_json"))
        out.append(d)
    return out


# ------------------------------------------------------------------------------ impersonation
def _imp_row(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    d["sources"] = json.loads(d.pop("sources_json") or "[]")
    d["similarity"] = json.loads(d.pop("similarity_json") or "{}")
    d["check"] = json.loads(d.pop("check_json") or "null")
    return d


def upsert_candidate(org_id: str, project_id: str, kind: str, target: str, source: Dict[str, Any],
                     similarity: Dict[str, Any]) -> None:
    with connect() as c:
        r = c.execute("SELECT sources_json FROM brand_impersonation WHERE org_id = ? AND project_id = ? AND kind = ? "
                      "AND target = ?", (org_id, project_id, kind, target)).fetchone()
        if r:
            srcs = json.loads(r[0])
            if source not in srcs:
                srcs = (srcs + [source])[-20:]
            c.execute("UPDATE brand_impersonation SET sources_json = ?, similarity_json = ? WHERE org_id = ? AND "
                      "project_id = ? AND kind = ? AND target = ?",
                      (json.dumps(srcs), json.dumps(similarity), org_id, project_id, kind, target))
        else:
            c.execute("INSERT INTO brand_impersonation (candidate_id, org_id, project_id, kind, target, sources_json, "
                      "similarity_json, first_seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                      (_id("imp"), org_id, project_id, kind, target, json.dumps([source]), json.dumps(similarity), now()))


def save_check(candidate_id: str, check: Dict[str, Any]) -> None:
    with connect() as c:
        c.execute("UPDATE brand_impersonation SET checked_at = ?, check_json = ?, verdict = ?, risk = ? WHERE candidate_id = ?",
                  (now(), json.dumps(check), check["verdict"], check["risk"], candidate_id))


def candidates(org_id: str, project_id: str, *, kind: Optional[str] = None) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM brand_impersonation WHERE org_id = ? AND project_id = ?"
    args: List[Any] = [org_id, project_id]
    if kind:
        sql += " AND kind = ?"
        args.append(kind)
    with connect() as c:
        return [_imp_row(r) for r in c.execute(sql + " ORDER BY first_seen DESC", args).fetchall()]


def review_candidate(org_id: str, project_id: str, candidate_id: str, status: str, note: str, actor: str) -> Dict[str, Any]:
    if status not in ("open", "confirmed", "dismissed", "official", "competitor"):
        raise ValueError("status must be open, confirmed, dismissed, official or competitor.")
    with connect() as c:
        n = c.execute("UPDATE brand_impersonation SET review_status = ?, review_note = ?, reviewed_by = ?, reviewed_at = ? "
                      "WHERE org_id = ? AND project_id = ? AND candidate_id = ?",
                      (status, note[:500], actor, now(), org_id, project_id, candidate_id)).rowcount
        if not n:
            raise KeyError(candidate_id)
        r = c.execute("SELECT * FROM brand_impersonation WHERE candidate_id = ?", (candidate_id,)).fetchone()
    return _imp_row(r)


# ------------------------------------------------------------------------------ alert status & access log
def alert_statuses(org_id: str, project_id: str) -> Dict[str, Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM brand_alert_status WHERE org_id = ? AND project_id = ?", (org_id, project_id)).fetchall()
    return {r["alert_key"]: {"status": r["status"], "note": r["note"], "actor": r["actor"], "updated_at": r["updated_at"]}
            for r in rows}


def set_alert_status(org_id: str, project_id: str, key: str, status: str, note: str, actor: str) -> Dict[str, Any]:
    if status not in ("open", "acknowledged", "resolved", "dismissed"):
        raise ValueError("status must be open, acknowledged, resolved or dismissed.")
    with connect() as c:
        c.execute("INSERT INTO brand_alert_status (org_id, project_id, alert_key, status, note, actor, updated_at) VALUES "
                  "(?, ?, ?, ?, ?, ?, ?) ON CONFLICT(org_id, project_id, alert_key) DO UPDATE SET status = excluded.status, "
                  "note = excluded.note, actor = excluded.actor, updated_at = excluded.updated_at",
                  (org_id, project_id, key[:300], status, note[:500], actor, now()))
    return alert_statuses(org_id, project_id)[key[:300]]


def log_access(org_id: str, project_id: str, consumer: str, actor: str, profile_version: Optional[int], claims: int,
               rhash: str) -> None:
    with connect() as c:
        c.execute("INSERT INTO brand_knowledge_access (access_id, org_id, project_id, consumer, actor, profile_version, "
                  "claims, registry_hash, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (_id("acc"), org_id, project_id, consumer, actor, profile_version, claims, rhash, now()))


def access_log(org_id: str, project_id: str, limit: int = 100) -> List[Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM brand_knowledge_access WHERE org_id = ? AND project_id = ? ORDER BY at DESC LIMIT ?",
                         (org_id, project_id, limit)).fetchall()
    return [dict(r) for r in rows]
