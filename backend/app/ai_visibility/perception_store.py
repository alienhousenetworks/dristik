"""Storage for perception claims, reviewer corrections, narrative rules and alert status.

A claim row is one (passage, entity, attribute) judgement with the passage's exact span in the
observation's ``raw_content``. Reviewer corrections never overwrite the original judgement: they are
kept alongside, and the effective label/score is the reviewer's when present.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Sequence

from app.ai_visibility import store

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_visibility_perception_claims (
    claim_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    observation_id TEXT NOT NULL,
    prompt_id TEXT NOT NULL,
    engine_key TEXT NOT NULL,
    location_key TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_name TEXT NOT NULL,
    attribute TEXT NOT NULL,
    sentiment TEXT NOT NULL,
    score REAL,
    confidence REAL NOT NULL,
    passage TEXT NOT NULL,
    span_start INTEGER NOT NULL,
    span_end INTEGER NOT NULL,
    uncertain_reason TEXT,
    lexical_lean TEXT,
    cues_json TEXT NOT NULL DEFAULT '{}',
    tags_json TEXT NOT NULL DEFAULT '[]',
    reported_by_users INTEGER NOT NULL DEFAULT 0,
    inherited INTEGER NOT NULL DEFAULT 0,
    method TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_aiv_perc_time ON ai_visibility_perception_claims(org_id, project_id, observed_at);
CREATE INDEX IF NOT EXISTS idx_aiv_perc_obs ON ai_visibility_perception_claims(observation_id);
CREATE TABLE IF NOT EXISTS ai_visibility_perception_analyzed (
    observation_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    method TEXT NOT NULL,
    claims INTEGER NOT NULL,
    analyzed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_visibility_perception_reviews (
    claim_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    sentiment TEXT NOT NULL,
    score REAL,
    note TEXT NOT NULL DEFAULT '',
    reviewed_by TEXT NOT NULL,
    reviewed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_visibility_perception_rules (
    rule_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    phrase TEXT NOT NULL,
    correct_fact TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_visibility_narrative_status (
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    alert_key TEXT NOT NULL,
    status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id, alert_key)
);
"""
_ready: set = set()
_lock = threading.Lock()
RULE_KINDS = ("incorrect", "outdated")
ALERT_STATUSES = ("open", "acknowledged", "dismissed")


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    with store.connect() as conn:
        path = store.db_path()
        with _lock:
            if path not in _ready:
                conn.executescript(_SCHEMA)
                _ready.add(path)
        yield conn


# ------------------------------------------------------------------------------ claims
def save_claims(org_id: str, project_id: str, obs: Dict[str, Any], claims: Sequence[Dict[str, Any]], method: str) -> int:
    """Replace the claims of one observation. ``obs``: observation_id, prompt_id, engine_key,
    location_key, observed_at."""
    with connect() as conn:
        old = [r[0] for r in conn.execute("SELECT claim_id FROM ai_visibility_perception_claims WHERE observation_id = ?",
                                          (obs["observation_id"],))]
        conn.execute("DELETE FROM ai_visibility_perception_claims WHERE observation_id = ?", (obs["observation_id"],))
        if old:  # a re-analysis invalidates corrections to passages that no longer exist as such
            conn.execute(f"DELETE FROM ai_visibility_perception_reviews WHERE claim_id IN ({','.join('?' * len(old))})", old)
        for i, c in enumerate(claims):
            conn.execute(
                "INSERT INTO ai_visibility_perception_claims (claim_id, org_id, project_id, observation_id, prompt_id, "
                "engine_key, location_key, observed_at, entity, entity_name, attribute, sentiment, score, confidence, "
                "passage, span_start, span_end, uncertain_reason, lexical_lean, cues_json, tags_json, reported_by_users, "
                "inherited, method) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (f"{obs['observation_id']}:{i}", org_id, project_id, obs["observation_id"], obs["prompt_id"],
                 obs["engine_key"], obs["location_key"], obs["observed_at"], c["entity"], c["entity_name"],
                 c["attribute"], c["sentiment"], c["score"], c["confidence"], c["passage"], c["start"], c["end"],
                 c.get("uncertain_reason"), c.get("lexical_lean"), json.dumps(c.get("cues") or {}),
                 json.dumps(c.get("tags") or []), int(bool(c.get("reported_by_users"))), int(bool(c.get("inherited"))),
                 method))
        conn.execute(
            "INSERT INTO ai_visibility_perception_analyzed (observation_id, org_id, project_id, method, claims, analyzed_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(observation_id) DO UPDATE SET method = excluded.method, "
            "claims = excluded.claims, analyzed_at = excluded.analyzed_at",
            (obs["observation_id"], org_id, project_id, method, len(claims), store.now_iso()))
    return len(claims)


def unanalyzed(org_id: str, project_id: str, method: str, limit: int = 2000) -> List[Dict[str, Any]]:
    """Successful observations never analyzed, or analyzed by an older method."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT o.* FROM ai_visibility_observations o LEFT JOIN ai_visibility_perception_analyzed a "
            "ON a.observation_id = o.observation_id WHERE o.org_id = ? AND o.project_id = ? AND o.status = 'SUCCESS' "
            "AND (a.observation_id IS NULL OR a.method != ?) ORDER BY o.observed_at LIMIT ?",
            (org_id, project_id, method, limit)).fetchall()
    return [store.observation_row(r, full=True) for r in rows]


def set_observation_sentiment(observation_id: str, sentiment: Optional[str], score_100: Optional[float]) -> None:
    with store.connect() as conn:
        conn.execute("UPDATE ai_visibility_observations SET sentiment = ?, sentiment_score = ? WHERE observation_id = ?",
                     (sentiment, None if score_100 is None else round((score_100 - 50) / 50, 2), observation_id))


def _row(r: Any) -> Dict[str, Any]:
    d = dict(r)
    out = {k: d[k] for k in ("claim_id", "observation_id", "prompt_id", "engine_key", "location_key", "observed_at",
                             "entity", "entity_name", "attribute", "confidence", "passage", "uncertain_reason",
                             "lexical_lean", "method")}
    out["span"] = [d["span_start"], d["span_end"]]
    out["cues"] = json.loads(d["cues_json"] or "{}")
    out["tags"] = json.loads(d["tags_json"] or "[]")
    out["reported_by_users"] = bool(d["reported_by_users"])
    out["inherited"] = bool(d["inherited"])
    out["original"] = {"sentiment": d["sentiment"], "score": d["score"]}
    if d.get("r_sentiment"):
        out["review"] = {"sentiment": d["r_sentiment"], "score": d["r_score"], "note": d["r_note"],
                         "reviewed_by": d["r_by"], "reviewed_at": d["r_at"]}
        out["sentiment"], out["score"] = d["r_sentiment"], d["r_score"]
    else:
        out["review"] = None
        out["sentiment"], out["score"] = d["sentiment"], d["score"]
    return out


_SELECT = ("SELECT c.*, r.sentiment AS r_sentiment, r.score AS r_score, r.note AS r_note, r.reviewed_by AS r_by, "
           "r.reviewed_at AS r_at FROM ai_visibility_perception_claims c LEFT JOIN ai_visibility_perception_reviews r "
           "ON r.claim_id = c.claim_id WHERE c.org_id = ? AND c.project_id = ?")


def query_claims(org_id: str, project_id: str, *, since: Optional[str] = None, until: Optional[str] = None,
                 engines: Optional[Sequence[str]] = None, location_keys: Optional[Sequence[str]] = None,
                 prompt_ids: Optional[Sequence[str]] = None, entities: Optional[Sequence[str]] = None,
                 attributes: Optional[Sequence[str]] = None, observation_ids: Optional[Sequence[str]] = None,
                 claim_ids: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    sql, args = _SELECT, [org_id, project_id]
    if since:
        sql += " AND c.observed_at >= ?"
        args.append(since)
    if until:
        sql += " AND c.observed_at < ?"
        args.append(until)
    for col, values in (("engine_key", engines), ("location_key", location_keys), ("prompt_id", prompt_ids),
                        ("entity", entities), ("attribute", attributes), ("observation_id", observation_ids),
                        ("claim_id", claim_ids)):
        if values:
            sql += f" AND c.{col} IN ({','.join('?' * len(values))})"
            args.extend(values)
    sql += " ORDER BY c.observed_at, c.claim_id"
    with connect() as conn:
        return [_row(r) for r in conn.execute(sql, args).fetchall()]


def review(org_id: str, project_id: str, claim_id: str, sentiment: str, score: Optional[float], note: str,
           actor: str) -> Dict[str, Any]:
    from app.ai_visibility.perception import LABELS

    if sentiment not in LABELS:
        raise ValueError(f"sentiment must be one of {', '.join(LABELS)}.")
    if sentiment == "uncertain":
        score = None
    elif score is None:
        score = {"positive": 70.0, "negative": 30.0}.get(sentiment, 50.0)
    elif not 0 <= score <= 100:
        raise ValueError("score must be between 0 and 100.")
    elif sentiment == "positive" and score < 60 or sentiment == "negative" and score >= 40:
        raise ValueError("The score is outside the band for that label (positive 60-100, negative 0-39).")
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM ai_visibility_perception_claims WHERE claim_id = ? AND org_id = ? AND project_id = ?",
                            (claim_id, org_id, project_id)).fetchone():
            raise KeyError(claim_id)
        conn.execute(
            "INSERT INTO ai_visibility_perception_reviews (claim_id, org_id, project_id, sentiment, score, note, reviewed_by, "
            "reviewed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(claim_id) DO UPDATE SET sentiment = excluded.sentiment, "
            "score = excluded.score, note = excluded.note, reviewed_by = excluded.reviewed_by, reviewed_at = excluded.reviewed_at",
            (claim_id, org_id, project_id, sentiment, score, note[:500], actor, store.now_iso()))
    return query_claims(org_id, project_id, claim_ids=[claim_id])[0]


def clear_review(org_id: str, project_id: str, claim_id: str) -> Dict[str, Any]:
    with connect() as conn:
        conn.execute("DELETE FROM ai_visibility_perception_reviews WHERE claim_id = ? AND org_id = ? AND project_id = ?",
                     (claim_id, org_id, project_id))
    found = query_claims(org_id, project_id, claim_ids=[claim_id])
    if not found:
        raise KeyError(claim_id)
    return found[0]


# ------------------------------------------------------------------------------ rules & alert status
def rules(org_id: str, project_id: str) -> List[Dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM ai_visibility_perception_rules WHERE org_id = ? AND project_id = ? "
                            "ORDER BY created_at", (org_id, project_id)).fetchall()
    return [{k: r[k] for k in ("rule_id", "kind", "phrase", "correct_fact", "created_by", "created_at")} for r in rows]


def add_rule(org_id: str, project_id: str, kind: str, phrase: str, correct_fact: str, actor: str) -> Dict[str, Any]:
    phrase = " ".join((phrase or "").split())
    if kind not in RULE_KINDS:
        raise ValueError("kind must be incorrect or outdated.")
    if len(phrase) < 3:
        raise ValueError("The phrase must be at least 3 characters.")
    if len(rules(org_id, project_id)) >= 200:
        raise ValueError("At most 200 narrative rules per project.")
    rid = "nrl_" + uuid.uuid4().hex[:12]
    with connect() as conn:
        conn.execute("INSERT INTO ai_visibility_perception_rules (rule_id, org_id, project_id, kind, phrase, correct_fact, "
                     "created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (rid, org_id, project_id, kind, phrase[:200], (correct_fact or "")[:500], actor, store.now_iso()))
    return next(r for r in rules(org_id, project_id) if r["rule_id"] == rid)


def delete_rule(org_id: str, project_id: str, rule_id: str) -> bool:
    with connect() as conn:
        return conn.execute("DELETE FROM ai_visibility_perception_rules WHERE org_id = ? AND project_id = ? AND rule_id = ?",
                            (org_id, project_id, rule_id)).rowcount > 0


def alert_statuses(org_id: str, project_id: str) -> Dict[str, Dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM ai_visibility_narrative_status WHERE org_id = ? AND project_id = ?",
                            (org_id, project_id)).fetchall()
    return {r["alert_key"]: {"status": r["status"], "note": r["note"], "actor": r["actor"], "updated_at": r["updated_at"]}
            for r in rows}


def set_alert_status(org_id: str, project_id: str, key: str, status: str, note: str, actor: str) -> Dict[str, Any]:
    if status not in ALERT_STATUSES:
        raise ValueError("status must be open, acknowledged or dismissed.")
    with connect() as conn:
        conn.execute("INSERT INTO ai_visibility_narrative_status (org_id, project_id, alert_key, status, note, actor, updated_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(org_id, project_id, alert_key) DO UPDATE SET "
                     "status = excluded.status, note = excluded.note, actor = excluded.actor, updated_at = excluded.updated_at",
                     (org_id, project_id, key[:300], status, note[:500], actor, store.now_iso()))
    return alert_statuses(org_id, project_id)[key[:300]]
