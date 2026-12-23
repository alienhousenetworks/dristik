"""Persistence for workflows, versions, runs and the state of every node in every run.

Each node's status, attempt, inputs, outputs, usage and error are checkpointed in ``wf_node_runs`` the moment
they change, so a run can resume from exactly where it stopped. Side effects (emails, webhooks) are recorded
in ``wf_effects`` under an idempotency key before the node is marked done, so a resumed node never repeats
one. Run leases and ``wf_locks`` are claimed with a single conditional UPDATE, which makes them safe across
worker processes sharing the database.
"""
from __future__ import annotations

import json
import sqlite3
from app.db.compat import connect as db_connect, ensure_schema
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence

from app.workspace.store import get_registry

_SCHEMA = """
CREATE TABLE IF NOT EXISTS wf_workflows (
    workflow_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft', graph_json TEXT NOT NULL, published_version INTEGER, template_key TEXT,
    start_type TEXT, trigger_event TEXT, next_fire_at TEXT, signing_secret_enc TEXT, created_by TEXT, created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wf_proj ON wf_workflows(org_id, project_id, status);
CREATE INDEX IF NOT EXISTS idx_wf_fire ON wf_workflows(status, next_fire_at);
CREATE TABLE IF NOT EXISTS wf_versions (
    workflow_id TEXT NOT NULL, version INTEGER NOT NULL, graph_json TEXT NOT NULL, granted_json TEXT NOT NULL,
    published_by TEXT, published_at TEXT NOT NULL, note TEXT, PRIMARY KEY (workflow_id, version)
);
CREATE TABLE IF NOT EXISTS wf_runs (
    run_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, workflow_id TEXT NOT NULL, version INTEGER NOT NULL,
    status TEXT NOT NULL, trigger_type TEXT NOT NULL, trigger_json TEXT NOT NULL, idempotency_key TEXT NOT NULL,
    created_by TEXT, created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT, error TEXT,
    lease_owner TEXT, lease_expires_at TEXT, cancel_requested INTEGER NOT NULL DEFAULT 0, pause_requested INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0, cost_usd REAL NOT NULL DEFAULT 0,
    unpriced_calls INTEGER NOT NULL DEFAULT 0, model_calls INTEGER NOT NULL DEFAULT 0, api_calls INTEGER NOT NULL DEFAULT 0,
    external_api_calls INTEGER NOT NULL DEFAULT 0, resume_count INTEGER NOT NULL DEFAULT 0, estimated_max_cost_usd REAL,
    graph_json TEXT NOT NULL, granted_json TEXT NOT NULL, is_test INTEGER NOT NULL DEFAULT 0,
    UNIQUE (workflow_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS idx_wf_runs ON wf_runs(org_id, project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_wf_runs_status ON wf_runs(status, lease_expires_at);
CREATE TABLE IF NOT EXISTS wf_node_runs (
    run_id TEXT NOT NULL, node_id TEXT NOT NULL, node_type TEXT NOT NULL, status TEXT NOT NULL, attempt INTEGER NOT NULL DEFAULT 0,
    port TEXT, started_at TEXT, finished_at TEXT, next_attempt_at TEXT, input_json TEXT, output_json TEXT, error TEXT,
    input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0, cost_usd REAL NOT NULL DEFAULT 0,
    unpriced_calls INTEGER NOT NULL DEFAULT 0, model TEXT, model_calls INTEGER NOT NULL DEFAULT 0, api_calls INTEGER NOT NULL DEFAULT 0,
    external_api_calls INTEGER NOT NULL DEFAULT 0, logs_json TEXT NOT NULL DEFAULT '[]', updated_at TEXT NOT NULL,
    PRIMARY KEY (run_id, node_id)
);
CREATE TABLE IF NOT EXISTS wf_approvals (
    approval_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, run_id TEXT NOT NULL, workflow_id TEXT NOT NULL,
    node_id TEXT NOT NULL, status TEXT NOT NULL, message TEXT NOT NULL, approvers_json TEXT NOT NULL, context_json TEXT NOT NULL,
    requested_at TEXT NOT NULL, expires_at TEXT NOT NULL, on_timeout TEXT NOT NULL DEFAULT 'reject',
    decided_by TEXT, decided_at TEXT, note TEXT, UNIQUE (run_id, node_id)
);
CREATE INDEX IF NOT EXISTS idx_wf_appr ON wf_approvals(org_id, project_id, status);
CREATE TABLE IF NOT EXISTS wf_artifacts (
    artifact_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, run_id TEXT NOT NULL, workflow_id TEXT NOT NULL,
    node_id TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, mime TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wf_art ON wf_artifacts(org_id, project_id, run_id);
CREATE TABLE IF NOT EXISTS wf_effects (
    effect_key TEXT PRIMARY KEY, run_id TEXT NOT NULL, node_id TEXT NOT NULL, result_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wf_audit (
    audit_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, workflow_id TEXT, run_id TEXT, actor TEXT NOT NULL,
    action TEXT NOT NULL, detail_json TEXT NOT NULL DEFAULT '{}', at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wf_audit ON wf_audit(org_id, project_id, at DESC);
CREATE TABLE IF NOT EXISTS wf_events (
    event_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, event_type TEXT NOT NULL, dedupe_key TEXT NOT NULL,
    payload_json TEXT NOT NULL, source TEXT NOT NULL, occurred_at TEXT, created_at TEXT NOT NULL, dispatched INTEGER NOT NULL DEFAULT 0,
    UNIQUE (org_id, project_id, event_type, dedupe_key)
);
CREATE INDEX IF NOT EXISTS idx_wf_events ON wf_events(org_id, project_id, created_at DESC);
CREATE TABLE IF NOT EXISTS wf_detectors (
    org_id TEXT NOT NULL, project_id TEXT NOT NULL, event_type TEXT NOT NULL, last_run_at TEXT NOT NULL, status TEXT NOT NULL,
    detail TEXT, primed INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (org_id, project_id, event_type)
);
CREATE TABLE IF NOT EXISTS wf_inbox (
    notification_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, run_id TEXT, workflow_id TEXT,
    subject TEXT NOT NULL, message TEXT NOT NULL, created_at TEXT NOT NULL, read_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_wf_inbox ON wf_inbox(org_id, project_id, created_at DESC);
CREATE TABLE IF NOT EXISTS wf_templates (
    template_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'custom', graph_json TEXT NOT NULL, created_by TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wf_locks (name TEXT PRIMARY KEY, owner TEXT NOT NULL, expires_at TEXT NOT NULL);
"""
RUN_ACTIVE = ("queued", "running", "waiting_approval", "paused", "retry_wait")
RUN_DONE = ("succeeded", "failed", "cancelled")


def now(dt: Optional[datetime] = None) -> str:
    return (dt or datetime.now(timezone.utc)).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def db() -> sqlite3.Connection:
    path = get_registry().db_path
    conn = db_connect(path, timeout=20, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=20000")
    ensure_schema(conn, path, _SCHEMA)
    return conn


class _Conn:
    def __enter__(self) -> sqlite3.Connection:
        self.c = db()
        return self.c

    def __exit__(self, *exc: Any) -> None:
        self.c.close()


def conn() -> _Conn:
    return _Conn()


def _j(v: Any) -> str:
    return json.dumps(v, default=str)


def _l(s: Optional[str], default: Any = None) -> Any:
    return default if s in (None, "") else json.loads(s)


# ------------------------------------------------------------------------------ audit
def audit(org: str, pid: str, actor: str, action: str, *, workflow_id: Optional[str] = None, run_id: Optional[str] = None,
          detail: Optional[Dict[str, Any]] = None) -> None:
    with conn() as c:
        c.execute("INSERT INTO wf_audit VALUES (?,?,?,?,?,?,?,?,?)",
                  (new_id("aud"), org, pid, workflow_id, run_id, actor or "system", action, _j(detail or {}), now()))


def audit_log(org: str, pid: str, *, workflow_id: Optional[str] = None, run_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM wf_audit WHERE org_id=? AND project_id=?", [org, pid]
    if workflow_id:
        q += " AND workflow_id=?"
        a.append(workflow_id)
    if run_id:
        q += " AND run_id=?"
        a.append(run_id)
    with conn() as c:
        rows = c.execute(q + " ORDER BY at DESC, rowid DESC LIMIT ?", (*a, limit)).fetchall()
    return [{**{k: r[k] for k in ("audit_id", "workflow_id", "run_id", "actor", "action", "at")}, "detail": _l(r["detail_json"], {})} for r in rows]


# ------------------------------------------------------------------------------ workflows
def _wf(r: sqlite3.Row) -> Dict[str, Any]:
    out = {k: r[k] for k in r.keys() if k not in ("graph_json", "signing_secret_enc")}
    out["graph"] = _l(r["graph_json"], {})
    return out


def create_workflow(org: str, pid: str, name: str, description: str, graph: Dict[str, Any], actor: str,
                    template_key: Optional[str] = None) -> Dict[str, Any]:
    wid = new_id("wf")
    ts = now()
    with conn() as c:
        c.execute("INSERT INTO wf_workflows (workflow_id, org_id, project_id, name, description, status, graph_json, template_key, "
                  "created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (wid, org, pid, name[:120], description[:1000], "draft", _j(graph), template_key, actor, ts, ts))
    return get_workflow(org, pid, wid)


def get_workflow(org: str, pid: str, wid: str) -> Dict[str, Any]:
    with conn() as c:
        r = c.execute("SELECT * FROM wf_workflows WHERE org_id=? AND project_id=? AND workflow_id=?", (org, pid, wid)).fetchone()
    if not r:
        raise KeyError(wid)
    return _wf(r)


def list_workflows(org: str, pid: str, include_archived: bool = False) -> List[Dict[str, Any]]:
    q = "SELECT * FROM wf_workflows WHERE org_id=? AND project_id=?" + ("" if include_archived else " AND status != 'archived'")
    with conn() as c:
        return [_wf(r) for r in c.execute(q + " ORDER BY updated_at DESC", (org, pid)).fetchall()]


def signing_secret(org: str, pid: str, wid: str) -> str:
    """The workflow's webhook signing secret, created on first use and stored encrypted."""
    import secrets

    from app.connectors.crypto_keyring import decrypt, encrypt

    with conn() as c:
        r = c.execute("SELECT signing_secret_enc FROM wf_workflows WHERE org_id=? AND project_id=? AND workflow_id=?", (org, pid, wid)).fetchone()
        if not r:
            raise KeyError(wid)
        if r["signing_secret_enc"]:
            return decrypt(r["signing_secret_enc"])
        sec = "whsec_" + secrets.token_urlsafe(32)
        c.execute("UPDATE wf_workflows SET signing_secret_enc=? WHERE workflow_id=? AND signing_secret_enc IS NULL", (encrypt(sec), wid))
        r = c.execute("SELECT signing_secret_enc FROM wf_workflows WHERE workflow_id=?", (wid,)).fetchone()
    return decrypt(r["signing_secret_enc"])


def update_workflow(org: str, pid: str, wid: str, **kw: Any) -> Dict[str, Any]:
    sets, a = [], []
    for k, v in kw.items():
        col = "graph_json" if k == "graph" else k
        sets.append(f"{col}=?")
        a.append(_j(v) if k == "graph" else v)
    sets.append("updated_at=?")
    a.append(now())
    with conn() as c:
        cur = c.execute(f"UPDATE wf_workflows SET {', '.join(sets)} WHERE org_id=? AND project_id=? AND workflow_id=?", (*a, org, pid, wid))
        if not cur.rowcount:
            raise KeyError(wid)
    return get_workflow(org, pid, wid)


def add_version(wid: str, graph: Dict[str, Any], granted: Sequence[str], actor: str, note: str = "") -> int:
    with conn() as c:
        c.execute("BEGIN IMMEDIATE")
        v = (c.execute("SELECT MAX(version) m FROM wf_versions WHERE workflow_id=?", (wid,)).fetchone()["m"] or 0) + 1
        c.execute("INSERT INTO wf_versions VALUES (?,?,?,?,?,?,?)", (wid, v, _j(graph), _j(list(granted)), actor, now(), note[:500]))
        c.execute("COMMIT")
    return v


def get_version(wid: str, version: int) -> Dict[str, Any]:
    with conn() as c:
        r = c.execute("SELECT * FROM wf_versions WHERE workflow_id=? AND version=?", (wid, version)).fetchone()
    if not r:
        raise KeyError(f"{wid}@{version}")
    return {"version": r["version"], "graph": _l(r["graph_json"]), "granted": _l(r["granted_json"], []), "published_by": r["published_by"],
            "published_at": r["published_at"], "note": r["note"]}


def versions(wid: str) -> List[Dict[str, Any]]:
    with conn() as c:
        rows = c.execute("SELECT version, published_by, published_at, note FROM wf_versions WHERE workflow_id=? ORDER BY version DESC", (wid,)).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------------------ runs
def create_run(org: str, pid: str, wid: str, version: int, trigger_type: str, trigger: Dict[str, Any], idem: str, actor: str,
               graph: Dict[str, Any], granted: Sequence[str], estimated: Optional[float], is_test: bool = False) -> tuple:
    """(run, created). An existing run with the same idempotency key is returned instead of a new one."""
    rid = new_id("run")
    ts = now()
    with conn() as c:
        c.execute("BEGIN IMMEDIATE")
        ex = c.execute("SELECT run_id FROM wf_runs WHERE workflow_id=? AND idempotency_key=?", (wid, idem)).fetchone()
        if ex:
            c.execute("ROLLBACK")
            return get_run(org, pid, ex["run_id"]), False
        c.execute("INSERT INTO wf_runs (run_id, org_id, project_id, workflow_id, version, status, trigger_type, trigger_json, idempotency_key, "
                  "created_by, created_at, estimated_max_cost_usd, graph_json, granted_json, is_test) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (rid, org, pid, wid, version, "queued", trigger_type, _j(trigger), idem, actor, ts, estimated, _j(graph), _j(list(granted)),
                   1 if is_test else 0))
        for n in graph.get("nodes") or []:
            c.execute("INSERT INTO wf_node_runs (run_id, node_id, node_type, status, updated_at) VALUES (?,?,?,?,?)", (rid, n["id"], n["type"], "pending", ts))
        c.execute("COMMIT")
    return get_run(org, pid, rid), True


def _run(r: sqlite3.Row) -> Dict[str, Any]:
    out = {k: r[k] for k in r.keys() if k not in ("trigger_json", "graph_json", "granted_json")}
    out["trigger"] = _l(r["trigger_json"], {})
    out["graph"] = _l(r["graph_json"], {})
    out["granted"] = _l(r["granted_json"], [])
    return out


def get_run(org: Optional[str], pid: Optional[str], rid: str) -> Dict[str, Any]:
    with conn() as c:
        if org is None:
            r = c.execute("SELECT * FROM wf_runs WHERE run_id=?", (rid,)).fetchone()
        else:
            r = c.execute("SELECT * FROM wf_runs WHERE org_id=? AND project_id=? AND run_id=?", (org, pid, rid)).fetchone()
    if not r:
        raise KeyError(rid)
    return _run(r)


def list_runs(org: str, pid: str, *, workflow_id: Optional[str] = None, status: Optional[str] = None, limit: int = 100,
              since: Optional[str] = None) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM wf_runs WHERE org_id=? AND project_id=?", [org, pid]
    for col, val in (("workflow_id", workflow_id), ("status", status)):
        if val:
            q += f" AND {col}=?"
            a.append(val)
    if since:
        q += " AND created_at>=?"
        a.append(since)
    with conn() as c:
        return [_run(r) for r in c.execute(q + " ORDER BY created_at DESC, rowid DESC LIMIT ?", (*a, limit)).fetchall()]


def set_run(rid: str, **kw: Any) -> None:
    sets = ", ".join(f"{k}=?" for k in kw)
    with conn() as c:
        c.execute(f"UPDATE wf_runs SET {sets} WHERE run_id=?", (*kw.values(), rid))


def add_usage(rid: str, *, input_tokens: int = 0, output_tokens: int = 0, cost_usd: Optional[float] = None, model_calls: int = 0,
              api_calls: int = 0, external_api_calls: int = 0) -> None:
    with conn() as c:
        c.execute("UPDATE wf_runs SET input_tokens=input_tokens+?, output_tokens=output_tokens+?, cost_usd=cost_usd+?, "
                  "unpriced_calls=unpriced_calls+?, model_calls=model_calls+?, api_calls=api_calls+?, external_api_calls=external_api_calls+? "
                  "WHERE run_id=?", (input_tokens, output_tokens, cost_usd or 0.0, 1 if (model_calls and cost_usd is None) else 0,
                                     model_calls, api_calls, external_api_calls, rid))


def claim_run(rid: str, owner: str, lease_s: int = 90) -> bool:
    """Take the run's lease if nobody holds a live one. The single UPDATE is the distributed lock."""
    t = datetime.now(timezone.utc)
    with conn() as c:
        cur = c.execute("UPDATE wf_runs SET lease_owner=?, lease_expires_at=? WHERE run_id=? AND status IN ('queued','running','retry_wait') "
                        "AND (lease_owner IS NULL OR lease_owner=? OR lease_expires_at < ?)",
                        (owner, now(t + timedelta(seconds=lease_s)), rid, owner, now(t)))
        return cur.rowcount == 1


def renew_lease(rid: str, owner: str, lease_s: int = 90) -> bool:
    with conn() as c:
        cur = c.execute("UPDATE wf_runs SET lease_expires_at=? WHERE run_id=? AND lease_owner=?",
                        (now(datetime.now(timezone.utc) + timedelta(seconds=lease_s)), rid, owner))
        return cur.rowcount == 1


def release_run(rid: str, owner: str) -> None:
    with conn() as c:
        c.execute("UPDATE wf_runs SET lease_owner=NULL, lease_expires_at=NULL WHERE run_id=? AND lease_owner=?", (rid, owner))


def runnable_runs(limit: int = 50) -> List[Dict[str, Any]]:
    """Runs that should be advanced: queued, due retries, and running runs whose worker died (lease expired)."""
    t = now()
    with conn() as c:
        rows = c.execute("SELECT run_id, org_id, project_id FROM wf_runs WHERE (status='queued' AND (lease_expires_at IS NULL OR lease_expires_at < ?)) "
                         "OR (status IN ('running','retry_wait') AND (lease_expires_at IS NULL OR lease_expires_at < ?)) ORDER BY created_at LIMIT ?",
                         (t, t, limit)).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------------------ node states (checkpoints)
def _node(r: sqlite3.Row) -> Dict[str, Any]:
    out = {k: r[k] for k in r.keys() if k not in ("input_json", "output_json", "logs_json")}
    out["input"] = _l(r["input_json"])
    out["output"] = _l(r["output_json"])
    out["logs"] = _l(r["logs_json"], [])
    return out


def nodes(rid: str) -> Dict[str, Dict[str, Any]]:
    with conn() as c:
        return {r["node_id"]: _node(r) for r in c.execute("SELECT * FROM wf_node_runs WHERE run_id=?", (rid,)).fetchall()}


def node_progress(rids: Sequence[str]) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """Status and attempt of every step of many runs, without their (large) inputs and outputs."""
    out: Dict[str, Dict[str, Dict[str, Any]]] = {r: {} for r in rids}
    with conn() as c:
        for chunk in (list(rids)[i:i + 400] for i in range(0, len(rids), 400)):
            for r in c.execute(f"SELECT run_id, node_id, status, attempt FROM wf_node_runs WHERE run_id IN ({','.join('?' * len(chunk))})", chunk).fetchall():
                out[r["run_id"]][r["node_id"]] = {"status": r["status"], "attempt": r["attempt"]}
    return out


def set_node(rid: str, nid: str, **kw: Any) -> None:
    for k in ("input", "output", "logs"):
        if k in kw:
            kw[f"{k}_json"] = _j(kw.pop(k))
    kw["updated_at"] = now()
    sets = ", ".join(f"{k}=?" for k in kw)
    with conn() as c:
        c.execute(f"UPDATE wf_node_runs SET {sets} WHERE run_id=? AND node_id=?", (*kw.values(), rid, nid))


def node_usage(rid: str, nid: str, *, input_tokens: int = 0, output_tokens: int = 0, cost_usd: Optional[float] = None, model: Optional[str] = None,
               model_calls: int = 0, api_calls: int = 0, external_api_calls: int = 0) -> None:
    with conn() as c:
        c.execute("UPDATE wf_node_runs SET input_tokens=input_tokens+?, output_tokens=output_tokens+?, cost_usd=cost_usd+?, "
                  "unpriced_calls=unpriced_calls+?, model=COALESCE(?, model), model_calls=model_calls+?, api_calls=api_calls+?, "
                  "external_api_calls=external_api_calls+? WHERE run_id=? AND node_id=?",
                  (input_tokens, output_tokens, cost_usd or 0.0, 1 if (model_calls and cost_usd is None) else 0, model, model_calls,
                   api_calls, external_api_calls, rid, nid))
    add_usage(rid, input_tokens=input_tokens, output_tokens=output_tokens, cost_usd=cost_usd, model_calls=model_calls,
              api_calls=api_calls, external_api_calls=external_api_calls)


# ------------------------------------------------------------------------------ effects (idempotent side effects)
def effect_done(key: str) -> Optional[Dict[str, Any]]:
    with conn() as c:
        r = c.execute("SELECT result_json FROM wf_effects WHERE effect_key=?", (key,)).fetchone()
    return _l(r["result_json"]) if r else None


def record_effect(key: str, rid: str, nid: str, result: Dict[str, Any]) -> None:
    with conn() as c:
        c.execute("INSERT OR IGNORE INTO wf_effects VALUES (?,?,?,?,?)", (key, rid, nid, _j(result), now()))


# ------------------------------------------------------------------------------ approvals
def add_approval(org: str, pid: str, rid: str, wid: str, nid: str, message: str, approvers: List[str], context: Dict[str, Any],
                 timeout_h: float, on_timeout: str) -> Dict[str, Any]:
    aid = new_id("apr")
    t = datetime.now(timezone.utc)
    with conn() as c:
        c.execute("INSERT OR IGNORE INTO wf_approvals (approval_id, org_id, project_id, run_id, workflow_id, node_id, status, message, approvers_json, "
                  "context_json, requested_at, expires_at, on_timeout) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (aid, org, pid, rid, wid, nid, "pending", message[:4000], _j(approvers), _j(context), now(t), now(t + timedelta(hours=timeout_h)), on_timeout))
        r = c.execute("SELECT * FROM wf_approvals WHERE run_id=? AND node_id=?", (rid, nid)).fetchone()
    return _appr(r)


def _appr(r: sqlite3.Row) -> Dict[str, Any]:
    out = {k: r[k] for k in r.keys() if k not in ("approvers_json", "context_json")}
    out["approvers"] = _l(r["approvers_json"], [])
    out["context"] = _l(r["context_json"], {})
    return out


def approval_for(rid: str, nid: str) -> Optional[Dict[str, Any]]:
    with conn() as c:
        r = c.execute("SELECT * FROM wf_approvals WHERE run_id=? AND node_id=?", (rid, nid)).fetchone()
    return _appr(r) if r else None


def get_approval(org: str, pid: str, aid: str) -> Dict[str, Any]:
    with conn() as c:
        r = c.execute("SELECT * FROM wf_approvals WHERE org_id=? AND project_id=? AND approval_id=?", (org, pid, aid)).fetchone()
    if not r:
        raise KeyError(aid)
    return _appr(r)


def list_approvals(org: str, pid: str, *, status: Optional[str] = None, run_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM wf_approvals WHERE org_id=? AND project_id=?", [org, pid]
    if status:
        q += " AND status=?"
        a.append(status)
    if run_id:
        q += " AND run_id=?"
        a.append(run_id)
    with conn() as c:
        return [_appr(r) for r in c.execute(q + " ORDER BY requested_at DESC LIMIT ?", (*a, limit)).fetchall()]


def decide_approval(aid: str, status: str, actor: str, note: str) -> bool:
    with conn() as c:
        cur = c.execute("UPDATE wf_approvals SET status=?, decided_by=?, decided_at=?, note=? WHERE approval_id=? AND status='pending'",
                        (status, actor, now(), note[:2000], aid))
        return cur.rowcount == 1


def expired_approvals() -> List[Dict[str, Any]]:
    with conn() as c:
        return [_appr(r) for r in c.execute("SELECT * FROM wf_approvals WHERE status='pending' AND expires_at < ?", (now(),)).fetchall()]


# ------------------------------------------------------------------------------ artifacts and inbox
def add_artifact(org: str, pid: str, rid: str, wid: str, nid: str, kind: str, title: str, mime: str, content: str) -> Dict[str, Any]:
    aid = new_id("art")
    with conn() as c:
        c.execute("INSERT INTO wf_artifacts VALUES (?,?,?,?,?,?,?,?,?,?,?)", (aid, org, pid, rid, wid, nid, kind, title[:300], mime, content[:2_000_000], now()))
    return {"artifact_id": aid, "kind": kind, "title": title, "mime": mime, "node_id": nid}


def artifacts(org: str, pid: str, rid: str) -> List[Dict[str, Any]]:
    with conn() as c:
        rows = c.execute("SELECT artifact_id, node_id, kind, title, mime, created_at, length(content) AS size FROM wf_artifacts "
                         "WHERE org_id=? AND project_id=? AND run_id=? ORDER BY created_at", (org, pid, rid)).fetchall()
    return [dict(r) for r in rows]


def get_artifact(org: str, pid: str, aid: str) -> Dict[str, Any]:
    with conn() as c:
        r = c.execute("SELECT * FROM wf_artifacts WHERE org_id=? AND project_id=? AND artifact_id=?", (org, pid, aid)).fetchone()
    if not r:
        raise KeyError(aid)
    return dict(r)


def add_inbox(org: str, pid: str, rid: str, wid: str, subject: str, message: str) -> str:
    nid = new_id("ntf")
    with conn() as c:
        c.execute("INSERT INTO wf_inbox VALUES (?,?,?,?,?,?,?,?,?)", (nid, org, pid, rid, wid, subject[:300], message[:20000], now(), None))
    return nid


def inbox(org: str, pid: str, limit: int = 100) -> List[Dict[str, Any]]:
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM wf_inbox WHERE org_id=? AND project_id=? ORDER BY created_at DESC LIMIT ?",
                                           (org, pid, limit)).fetchall()]


# ------------------------------------------------------------------------------ events
def add_event(org: str, pid: str, event_type: str, dedupe_key: str, payload: Dict[str, Any], source: str,
              occurred_at: Optional[str] = None) -> Optional[str]:
    """Insert an event once; returns its id, or None when it was already recorded."""
    eid = new_id("evt")
    with conn() as c:
        cur = c.execute("INSERT OR IGNORE INTO wf_events VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (eid, org, pid, event_type, dedupe_key[:300], _j(payload), source, occurred_at, now(), 0))
    return eid if cur.rowcount else None


def undispatched_events(limit: int = 200) -> List[Dict[str, Any]]:
    with conn() as c:
        rows = c.execute("SELECT * FROM wf_events WHERE dispatched=0 ORDER BY created_at LIMIT ?", (limit,)).fetchall()
    return [{**dict(r), "payload": _l(r["payload_json"], {})} for r in rows]


def mark_dispatched(eid: str) -> None:
    with conn() as c:
        c.execute("UPDATE wf_events SET dispatched=1 WHERE event_id=?", (eid,))


def events(org: str, pid: str, limit: int = 100) -> List[Dict[str, Any]]:
    with conn() as c:
        rows = c.execute("SELECT * FROM wf_events WHERE org_id=? AND project_id=? ORDER BY created_at DESC LIMIT ?", (org, pid, limit)).fetchall()
    return [{k: r[k] for k in ("event_id", "event_type", "dedupe_key", "source", "occurred_at", "created_at", "dispatched")}
            | {"payload": _l(r["payload_json"], {})} for r in rows]


def detector_state(org: str, pid: str) -> Dict[str, Dict[str, Any]]:
    with conn() as c:
        rows = c.execute("SELECT * FROM wf_detectors WHERE org_id=? AND project_id=?", (org, pid)).fetchall()
    return {r["event_type"]: dict(r) for r in rows}


def set_detector(org: str, pid: str, event_type: str, status: str, detail: str, primed: bool) -> None:
    with conn() as c:
        c.execute("INSERT INTO wf_detectors VALUES (?,?,?,?,?,?,?) ON CONFLICT(org_id, project_id, event_type) DO UPDATE SET "
                  "last_run_at=excluded.last_run_at, status=excluded.status, detail=excluded.detail, primed=MAX(primed, excluded.primed)",
                  (org, pid, event_type, now(), status, detail[:500], 1 if primed else 0))


# ------------------------------------------------------------------------------ templates
def org_templates(org: str) -> List[Dict[str, Any]]:
    with conn() as c:
        rows = c.execute("SELECT * FROM wf_templates WHERE org_id=? ORDER BY created_at DESC", (org,)).fetchall()
    return [{**{k: r[k] for k in r.keys() if k != "graph_json"}, "graph": _l(r["graph_json"])} for r in rows]


def add_template(org: str, name: str, description: str, category: str, graph: Dict[str, Any], actor: str) -> Dict[str, Any]:
    tid = new_id("tpl")
    with conn() as c:
        c.execute("INSERT INTO wf_templates VALUES (?,?,?,?,?,?,?,?)", (tid, org, name[:120], description[:1000], category[:40], _j(graph), actor, now()))
    return next(t for t in org_templates(org) if t["template_id"] == tid)


def delete_template(org: str, tid: str) -> bool:
    with conn() as c:
        return c.execute("DELETE FROM wf_templates WHERE org_id=? AND template_id=?", (org, tid)).rowcount == 1


# ------------------------------------------------------------------------------ named locks
def lock(name: str, owner: str, ttl_s: int = 120) -> bool:
    t = datetime.now(timezone.utc)
    with conn() as c:
        c.execute("INSERT OR IGNORE INTO wf_locks VALUES (?,?,?)", (name, owner, now(t + timedelta(seconds=ttl_s))))
        cur = c.execute("UPDATE wf_locks SET owner=?, expires_at=? WHERE name=? AND (owner=? OR expires_at < ?)",
                        (owner, now(t + timedelta(seconds=ttl_s)), name, owner, now(t)))
        return cur.rowcount == 1


def unlock(name: str, owner: str) -> None:
    with conn() as c:
        c.execute("DELETE FROM wf_locks WHERE name=? AND owner=?", (name, owner))
