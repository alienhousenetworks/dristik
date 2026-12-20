"""Conversion-lab persistence: test authorisations and evidence artifacts.

Authorisations (§6.3 "never submit real payments or send live customer enquiries during an
audit without explicit authorisation and a controlled test process"):

* created only by a user with ``org:manage``, for one domain, with an attestation that the
  listed endpoints are test/sandbox endpoints and that submissions reach no real customer,
  inbox or payment;
* name the exact endpoint prefixes that may receive a request; everything else stays blocked;
* name the journeys allowed: ``lead_forms``, ``booking``, ``login``, ``checkout``;
* expire (30 days at most) and can be revoked; test-account credentials are encrypted at rest
  and never returned by the API.

Artifacts: screenshots and videos go to content-addressed storage; this index records which
organisation and analysis each belongs to, so they are only served to that organisation.
"""
from __future__ import annotations

import json
import os
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from app.core.config import data_path

JOURNEYS = ("lead_forms", "booking", "login", "checkout")
MAX_DAYS = 30


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _host(url: str) -> str:
    h = urlparse(url if "://" in url else f"https://{url}").netloc.lower()
    return h[4:] if h.startswith("www.") else h


def _site(domain: str) -> str:
    return _host(domain).split(":")[0]


class AuthorizationError(ValueError):
    pass


def validate_request(domain: str, req: Dict[str, Any]) -> Dict[str, Any]:
    """Normalise and validate an authorisation request. Raises AuthorizationError."""
    from app.core.security.ssrf import is_safe_url

    if not req.get("attest_test_environment"):
        raise AuthorizationError("Confirm that every listed endpoint is a test or sandbox endpoint and that "
                                 "submissions reach no real customer, inbox or payment.")
    journeys = sorted(set(req.get("journeys") or []))
    if not journeys or any(j not in JOURNEYS for j in journeys):
        raise AuthorizationError(f"journeys must be a non-empty subset of {', '.join(JOURNEYS)}.")
    endpoints = [str(e).strip() for e in req.get("sandbox_endpoints") or [] if str(e).strip()]
    if not endpoints and journeys != ["login"]:
        raise AuthorizationError("List at least one sandbox endpoint (URL prefix) that may receive submissions.")
    site = _site(domain)
    for e in endpoints:
        if not e.startswith("https://"):
            raise AuthorizationError(f"Endpoint must be an https URL prefix: {e}")
        if not is_safe_url(e)[0]:
            raise AuthorizationError(f"Endpoint blocked by the SSRF guard: {e}")
        h = _host(e)
        if not (h == site or h.endswith("." + site)) and not req.get("third_party_endpoints_confirmed"):
            raise AuthorizationError(f"{e} is not on {site}. Set third_party_endpoints_confirmed to allow a third-party "
                                     "sandbox (e.g. a payment provider's test mode).")
    login = req.get("login") or None
    if "login" in journeys:
        need = ("login_url", "username", "password", "username_selector", "password_selector", "submit_selector")
        if not login or any(not login.get(k) for k in need):
            raise AuthorizationError(f"The login journey needs: {', '.join(need)}.")
        if _host(login["login_url"]).split(":")[0] not in (site,) and not _host(login["login_url"]).endswith("." + site):
            raise AuthorizationError("login_url must be on the audited domain.")
    days = int(req.get("valid_days") or 7)
    if not 1 <= days <= MAX_DAYS:
        raise AuthorizationError(f"valid_days must be between 1 and {MAX_DAYS}.")
    post_login = [u for u in req.get("post_login_urls") or [] if u]
    for u in post_login:
        if not (_host(u) == site or _host(u).endswith("." + site)):
            raise AuthorizationError(f"post_login_urls must be on {site}: {u}")
    return {"journeys": journeys, "sandbox_endpoints": endpoints, "login": login, "post_login_urls": post_login[:5],
            "test_values": dict(req.get("test_values") or {}), "valid_days": days, "note": str(req.get("note") or "")[:500]}


class LabStore:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or data_path("cro_lab.db")
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        with self._c() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS test_authorizations (
                id TEXT PRIMARY KEY, org_id TEXT NOT NULL, domain TEXT NOT NULL, created_by TEXT NOT NULL,
                created_at TEXT NOT NULL, expires_at TEXT NOT NULL, revoked_at TEXT, revoked_by TEXT,
                journeys TEXT NOT NULL, sandbox_endpoints TEXT NOT NULL, post_login_urls TEXT NOT NULL,
                test_values TEXT NOT NULL, note TEXT, login_encrypted TEXT, login_meta TEXT)""")
            c.execute("""CREATE TABLE IF NOT EXISTS lab_artifacts (
                content_hash TEXT NOT NULL, org_id TEXT NOT NULL, analysis_id TEXT NOT NULL, kind TEXT NOT NULL,
                storage_uri TEXT NOT NULL, page_url TEXT, created_at TEXT NOT NULL,
                PRIMARY KEY (content_hash, org_id, analysis_id))""")

    def _c(self) -> sqlite3.Connection:
        conn = db_connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    # --- authorisations ------------------------------------------------------------
    def create(self, org_id: str, user_id: str, domain: str, req: Dict[str, Any]) -> Dict[str, Any]:
        v = validate_request(domain, req)
        login_enc, login_meta = None, None
        if v["login"]:
            from app.connectors.authority.crypto import encrypt_json
            login_enc = encrypt_json({"username": v["login"]["username"], "password": v["login"]["password"]})
            login_meta = json.dumps({k: v["login"][k] for k in ("login_url", "username_selector", "password_selector", "submit_selector")})
        aid = f"cta_{uuid.uuid4().hex[:16]}"
        now = _now()
        with self._c() as c:
            c.execute("INSERT INTO test_authorizations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                aid, org_id, _site(domain), user_id, now.isoformat(), (now + timedelta(days=v["valid_days"])).isoformat(),
                None, None, json.dumps(v["journeys"]), json.dumps(v["sandbox_endpoints"]), json.dumps(v["post_login_urls"]),
                json.dumps(v["test_values"]), v["note"], login_enc, login_meta))
        return self.get(org_id, aid)

    def _public(self, row: sqlite3.Row) -> Dict[str, Any]:
        expired = datetime.fromisoformat(row["expires_at"]) <= _now()
        return {
            "authorization_id": row["id"], "domain": row["domain"], "created_by": row["created_by"],
            "created_at": row["created_at"], "expires_at": row["expires_at"],
            "status": "REVOKED" if row["revoked_at"] else "EXPIRED" if expired else "ACTIVE",
            "journeys": json.loads(row["journeys"]), "sandbox_endpoints": json.loads(row["sandbox_endpoints"]),
            "post_login_urls": json.loads(row["post_login_urls"]), "note": row["note"],
            "login": ({**json.loads(row["login_meta"]), "credentials": "stored encrypted"} if row["login_meta"] else None),
        }

    def get(self, org_id: str, aid: str) -> Optional[Dict[str, Any]]:
        with self._c() as c:
            row = c.execute("SELECT * FROM test_authorizations WHERE id=? AND org_id=?", (aid, org_id)).fetchone()
        return self._public(row) if row else None

    def list(self, org_id: str) -> List[Dict[str, Any]]:
        with self._c() as c:
            rows = c.execute("SELECT * FROM test_authorizations WHERE org_id=? ORDER BY created_at DESC", (org_id,)).fetchall()
        return [self._public(r) for r in rows]

    def revoke(self, org_id: str, aid: str, user_id: str) -> bool:
        with self._c() as c:
            cur = c.execute("UPDATE test_authorizations SET revoked_at=?, revoked_by=? WHERE id=? AND org_id=? AND revoked_at IS NULL",
                            (_now().isoformat(), user_id, aid, org_id))
        return cur.rowcount == 1

    def active_for(self, org_id: str, domain: str) -> Optional[Dict[str, Any]]:
        """The newest active authorisation for this domain, with decrypted credentials (lab use only)."""
        with self._c() as c:
            rows = c.execute("SELECT * FROM test_authorizations WHERE org_id=? AND domain=? AND revoked_at IS NULL "
                             "ORDER BY created_at DESC", (org_id, _site(domain))).fetchall()
        for row in rows:
            if datetime.fromisoformat(row["expires_at"]) <= _now():
                continue
            out = self._public(row)
            out["test_values"] = json.loads(row["test_values"])
            if row["login_encrypted"]:
                from app.connectors.authority.crypto import decrypt_json
                out["login"] = {**json.loads(row["login_meta"]), **decrypt_json(row["login_encrypted"])}
            return out
        return None

    # --- artifacts --------------------------------------------------------------------
    def record_artifact(self, org_id: str, analysis_id: str, kind: str, storage_uri: str, content_hash: str, page_url: str = "") -> None:
        with self._c() as c:
            c.execute("INSERT OR IGNORE INTO lab_artifacts VALUES (?,?,?,?,?,?,?)",
                      (content_hash, org_id, analysis_id, kind, storage_uri, page_url, _now().isoformat()))

    def artifact(self, org_id: str, content_hash: str) -> Optional[Dict[str, Any]]:
        with self._c() as c:
            row = c.execute("SELECT * FROM lab_artifacts WHERE content_hash=? AND org_id=?", (content_hash, org_id)).fetchone()
        return dict(row) if row else None


_store: Optional[LabStore] = None


def get_lab_store() -> LabStore:
    global _store
    if _store is None:
        _store = LabStore()
    return _store
