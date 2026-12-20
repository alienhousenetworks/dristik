"""Programmatic Tenant API Key Management (Enterprise API Access).

Keys are stored exclusively as SHA-256 hashes (the plaintext secret is returned
exactly once at creation), scoped by organization and explicit permissions, and
support expiration, last-used tracking, and immediate revocation.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission

router = APIRouter(prefix="/auth/api-keys", tags=["Enterprise API Keys"])


def _db_path() -> str:
    from app.core.config import settings
    return str(settings.AUTH_DATABASE_PATH)


def _connect() -> sqlite3.Connection:
    path = _db_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = db_connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS org_api_keys (
            key_id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            name TEXT NOT NULL,
            key_prefix TEXT NOT NULL,
            key_hash TEXT UNIQUE NOT NULL,
            scopes_json TEXT NOT NULL,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT,
            last_used_at TEXT,
            revoked_at TEXT
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_org_api_keys_org ON org_api_keys(org_id, created_at DESC)")
    return conn


def _hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def create_api_key(
    org_id: str,
    *,
    name: str,
    scopes: List[str],
    created_by: str,
    expires_in_days: Optional[int] = 90,
) -> Dict[str, Any]:
    kid = f"key_{uuid.uuid4().hex[:12]}"
    raw_secret = f"drk_live_{secrets.token_urlsafe(32)}"
    prefix = raw_secret[:16]
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(days=expires_in_days)).isoformat() if expires_in_days else None
    clean_scopes = sorted({s.strip() for s in scopes if s and s.strip()}) or ["read:projects"]

    with _connect() as conn:
        conn.execute(
            "INSERT INTO org_api_keys (key_id, org_id, name, key_prefix, key_hash, scopes_json, created_by, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (kid, org_id, name.strip()[:120], prefix, _hash_secret(raw_secret), json.dumps(clean_scopes),
             created_by, now.isoformat(), expires_at),
        )
        conn.commit()
    return {
        "key_id": kid,
        "org_id": org_id,
        "name": name.strip()[:120],
        "key_prefix": prefix,
        "api_key": raw_secret,  # Returned once only
        "scopes": clean_scopes,
        "created_at": now.isoformat(),
        "expires_at": expires_at,
    }


def list_api_keys(org_id: str) -> List[Dict[str, Any]]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT key_id, org_id, name, key_prefix, scopes_json, created_by, created_at, expires_at, last_used_at, revoked_at "
            "FROM org_api_keys WHERE org_id = ? ORDER BY created_at DESC",
            (org_id,),
        ).fetchall()
    return [
        {**{k: r[k] for k in r.keys() if k != "scopes_json"}, "scopes": json.loads(r["scopes_json"] or "[]")}
        for r in rows
    ]


def revoke_api_key(org_id: str, key_id: str) -> bool:
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE org_api_keys SET revoked_at = ? WHERE org_id = ? AND key_id = ? AND revoked_at IS NULL",
            (now, org_id, key_id),
        )
        conn.commit()
        return cur.rowcount > 0


def verify_api_key(raw_secret: str) -> Optional[Dict[str, Any]]:
    """Verify a presented programmatic API key, enforcing revocation and expiration."""
    if not raw_secret or not raw_secret.startswith("drk_live_"):
        return None
    h = _hash_secret(raw_secret)
    now = datetime.now(timezone.utc)
    with _connect() as conn:
        row = conn.execute("SELECT * FROM org_api_keys WHERE key_hash = ?", (h,)).fetchone()
        if not row or row["revoked_at"]:
            return None
        if row["expires_at"] and row["expires_at"] < now.isoformat():
            return None
        conn.execute("UPDATE org_api_keys SET last_used_at = ? WHERE key_id = ?", (now.isoformat(), row["key_id"]))
        conn.commit()
    return {
        "key_id": row["key_id"],
        "org_id": row["org_id"],
        "name": row["name"],
        "scopes": json.loads(row["scopes_json"] or "[]"),
    }


class CreateApiKeyBody(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    scopes: List[str] = Field(default_factory=lambda: ["read:projects", "read:audits"])
    expires_in_days: Optional[int] = Field(90, ge=1, le=365)


@router.get("")
def api_list_keys(user: UserIdentity = Depends(require_permission("org:manage"))):
    return {"keys": list_api_keys(user.org_id)}


@router.post("")
def api_create_key(body: CreateApiKeyBody, user: UserIdentity = Depends(require_permission("org:manage"))):
    return create_api_key(
        user.org_id,
        name=body.name,
        scopes=body.scopes,
        created_by=user.email or user.user_id,
        expires_in_days=body.expires_in_days,
    )


@router.delete("/{key_id}")
def api_revoke_key(key_id: str, user: UserIdentity = Depends(require_permission("org:manage"))):
    if not revoke_api_key(user.org_id, key_id):
        raise HTTPException(status_code=404, detail="API key not found or already revoked.")
    return {"revoked": True, "key_id": key_id}
