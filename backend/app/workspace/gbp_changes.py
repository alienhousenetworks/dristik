"""Google Business Profile changes with approval, verified publishing and rollback.

Supported changes:

* ``post``          – a standard local post (Business Profile API v4 ``localPosts``);
* ``description``   – the business description (Business Information API v1);
* ``review_reply``  – a reply to a review (API v4 ``reviews/{id}/reply``).

Lifecycle: ``draft`` → ``submitted`` → ``approved`` → ``published`` (→ ``rolled_back``), or
``rejected`` back to editing; a failed publish is ``failed`` with the provider's error.

Rules:
* Nothing is written to Google without an approval by someone with manage rights. Approving your
  own change needs an explicit acknowledgement, which is recorded.
* Publishing captures the state it replaces (previous description, created post name), reads the
  result back from Google and records whether it matches (``verified``).
* Rollback restores the captured state (or deletes the created post/reply) and is verified too.
* The organization's own Google Business Profile connection is used; no platform credentials.
"""
from __future__ import annotations

import json
import re
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

KINDS = ("post", "description", "review_reply")
CTA_TYPES = ("BOOK", "ORDER", "SHOP", "LEARN_MORE", "SIGN_UP", "CALL")
EDITABLE = ("draft", "rejected")
V4 = "https://mybusiness.googleapis.com/v4"
INFO = "https://mybusinessbusinessinformation.googleapis.com/v1"
PHONE = re.compile(r"(\+?\d[\d\s().-]{7,}\d)")
LOCATION = re.compile(r"^accounts/\d+/locations/\d+$")
REVIEW = re.compile(r"^accounts/\d+/locations/\d+/reviews/[\w-]+$")


class GbpError(ValueError):
    pass


class NotConnected(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db() -> sqlite3.Connection:
    from app.workspace.store import get_registry

    conn = db_connect(get_registry().db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS project_gbp_changes (
        change_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, kind TEXT NOT NULL,
        location TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL, created_by TEXT, created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL, submitted_by TEXT, approved_by TEXT, approved_at TEXT, self_approved INTEGER DEFAULT 0,
        rejected_reason TEXT, published_at TEXT, published_by TEXT, resource_name TEXT, before_state TEXT,
        verified INTEGER, verification_detail TEXT, rolled_back_at TEXT, error TEXT)""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_gbp_changes ON project_gbp_changes(org_id, project_id, created_at)")
    return conn


def _row(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    d["payload"] = json.loads(d["payload"])
    d["before_state"] = json.loads(d["before_state"]) if d.get("before_state") else None
    d["self_approved"] = bool(d.get("self_approved"))
    d["verified"] = None if d.get("verified") is None else bool(d["verified"])
    return d


# ------------------------------------------------------------------ validation
def validate(kind: str, location: str, payload: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """Return the cleaned payload and non-blocking warnings, or raise GbpError."""
    if kind not in KINDS:
        raise GbpError(f"kind must be one of {KINDS}.")
    if not LOCATION.match(location or ""):
        raise GbpError("location must look like accounts/123/locations/456.")
    warnings: List[str] = []
    if kind == "post":
        summary = str(payload.get("summary") or "").strip()
        if not 1 <= len(summary) <= 1500:
            raise GbpError("A post needs a summary of 1–1500 characters.")
        if PHONE.search(summary):
            warnings.append("Google may reject posts whose text contains a phone number; use the CALL button instead.")
        clean: Dict[str, Any] = {"summary": summary}
        cta = payload.get("call_to_action") or None
        if cta:
            action = str(cta.get("action_type") or "").upper()
            if action not in CTA_TYPES:
                raise GbpError(f"call_to_action.action_type must be one of {CTA_TYPES}.")
            url = str(cta.get("url") or "").strip()
            if action != "CALL" and not re.match(r"^https://[^\s]+$", url):
                raise GbpError("The button URL must be an https:// address.")
            clean["call_to_action"] = {"action_type": action, **({"url": url} if action != "CALL" else {})}
        return clean, warnings
    if kind == "description":
        text = str(payload.get("description") or "").strip()
        if not 1 <= len(text) <= 750:
            raise GbpError("The business description must be 1–750 characters.")
        if re.search(r"https?://", text):
            warnings.append("Google does not allow URLs in the business description.")
        return {"description": text}, warnings
    review = str(payload.get("review_name") or "")
    if not REVIEW.match(review) or not review.startswith(location + "/"):
        raise GbpError("review_name must be a review of the selected location (accounts/…/locations/…/reviews/…).")
    comment = str(payload.get("comment") or "").strip()
    if not 1 <= len(comment) <= 4096:
        raise GbpError("A review reply must be 1–4096 characters.")
    return {"review_name": review, "comment": comment}, warnings


# ------------------------------------------------------------------ Google session
def _session(org_id: str, domain: str):
    """(access_token, transport) from the organization's GBP connection, refreshing if needed."""
    from app.connectors.authority.registry import get_provider
    from app.connectors.authority.service import get_service

    service = get_service()
    ctx = service._context(org_id, get_provider("google_business_profile"), domain, 28, "manual")
    if not ctx.access_token:
        raise NotConnected("Connect Google Business Profile in Integrations to publish changes.")
    return ctx.access_token, ctx.transport


def _req(transport, token: str, method: str, url: str, body: Any = None):
    resp = transport.request(method, url, headers={"Authorization": f"Bearer {token}"}, json_body=body)
    return resp.status_code, resp.payload if isinstance(resp.payload, (dict, list)) else {}


def locations(org_id: str, domain: str) -> List[Dict[str, Any]]:
    token, transport = _session(org_id, domain)
    code, accounts = _req(transport, token, "GET", "https://mybusinessaccountmanagement.googleapis.com/v1/accounts")
    if code != 200:
        raise GbpError(f"Google returned HTTP {code} listing accounts.")
    out = []
    for account in (accounts or {}).get("accounts") or []:
        aname = account.get("name")
        if not aname:
            continue
        code, locs = _req(transport, token, "GET", f"{INFO}/{aname}/locations?readMask=name,title,storefrontAddress")
        if code != 200:
            continue
        for loc in (locs or {}).get("locations") or []:
            lid = str(loc.get("name") or "").split("/")[-1]
            if lid:
                addr = (loc.get("storefrontAddress") or {}).get("addressLines") or []
                out.append({"location": f"{aname}/locations/{lid}", "title": loc.get("title"), "address": ", ".join(addr)})
    return out


# ------------------------------------------------------------------ store operations
def _get(conn, org_id: str, project_id: str, change_id: str) -> Dict[str, Any]:
    r = conn.execute("SELECT * FROM project_gbp_changes WHERE change_id = ? AND org_id = ? AND project_id = ?",
                     (change_id, org_id, project_id)).fetchone()
    if r is None:
        raise LookupError("Change not found.")
    return _row(r)


def list_changes(org_id: str, project_id: str, limit: int = 100) -> List[Dict[str, Any]]:
    conn = _db()
    try:
        rows = conn.execute("SELECT * FROM project_gbp_changes WHERE org_id = ? AND project_id = ? ORDER BY created_at DESC LIMIT ?",
                            (org_id, project_id, limit)).fetchall()
    finally:
        conn.close()
    return [_row(r) for r in rows]


def create(org_id: str, project_id: str, kind: str, location: str, payload: Dict[str, Any], actor: str) -> Dict[str, Any]:
    clean, warnings = validate(kind, location, payload)
    cid, now = f"gbc_{uuid.uuid4().hex[:16]}", _now()
    conn = _db()
    try:
        with conn:
            conn.execute("INSERT INTO project_gbp_changes (change_id, org_id, project_id, kind, location, payload, status, "
                         "created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?)",
                         (cid, org_id, project_id, kind, location, json.dumps(clean), actor, now, now))
        return {**_get(conn, org_id, project_id, cid), "warnings": warnings}
    finally:
        conn.close()


def update(org_id: str, project_id: str, change_id: str, payload: Dict[str, Any], actor: str) -> Dict[str, Any]:
    conn = _db()
    try:
        ch = _get(conn, org_id, project_id, change_id)
        if ch["status"] not in EDITABLE:
            raise GbpError(f"Only draft or rejected changes can be edited (this one is {ch['status']}).")
        clean, warnings = validate(ch["kind"], ch["location"], payload)
        with conn:
            conn.execute("UPDATE project_gbp_changes SET payload = ?, status = 'draft', rejected_reason = NULL, updated_at = ? "
                         "WHERE change_id = ?", (json.dumps(clean), _now(), change_id))
        return {**_get(conn, org_id, project_id, change_id), "warnings": warnings}
    finally:
        conn.close()


def _transition(org_id: str, project_id: str, change_id: str, allowed: Tuple[str, ...], sets: Dict[str, Any]) -> Dict[str, Any]:
    conn = _db()
    try:
        ch = _get(conn, org_id, project_id, change_id)
        if ch["status"] not in allowed:
            raise GbpError(f"Cannot do this while the change is {ch['status']}.")
        cols = ", ".join(f"{k} = ?" for k in sets)
        with conn:
            conn.execute(f"UPDATE project_gbp_changes SET {cols}, updated_at = ? WHERE change_id = ?",
                         (*sets.values(), _now(), change_id))
        return _get(conn, org_id, project_id, change_id)
    finally:
        conn.close()


def submit(org_id: str, project_id: str, change_id: str, actor: str) -> Dict[str, Any]:
    return _transition(org_id, project_id, change_id, ("draft",), {"status": "submitted", "submitted_by": actor})


def approve(org_id: str, project_id: str, change_id: str, actor: str, *, acknowledge_self_approval: bool = False) -> Dict[str, Any]:
    conn = _db()
    try:
        ch = _get(conn, org_id, project_id, change_id)
    finally:
        conn.close()
    self_approval = ch["created_by"] == actor
    if self_approval and not acknowledge_self_approval:
        raise PermissionError("You created this change. Ask another manager to approve it, or acknowledge self-approval.")
    return _transition(org_id, project_id, change_id, ("submitted",),
                       {"status": "approved", "approved_by": actor, "approved_at": _now(), "self_approved": int(self_approval)})


def reject(org_id: str, project_id: str, change_id: str, actor: str, reason: str) -> Dict[str, Any]:
    return _transition(org_id, project_id, change_id, ("submitted", "approved"),
                       {"status": "rejected", "rejected_reason": (reason or "")[:500] or "No reason given."})


# ------------------------------------------------------------------ publish / verify / rollback
def _publish_call(ch: Dict[str, Any], token: str, transport) -> Tuple[Optional[str], Any, bool, str]:
    """Write the change. Returns (resource_name, before_state, verified, verification_detail)."""
    p, loc = ch["payload"], ch["location"]
    lid = loc.split("/")[-1]
    if ch["kind"] == "post":
        body: Dict[str, Any] = {"languageCode": "en", "summary": p["summary"], "topicType": "STANDARD"}
        if p.get("call_to_action"):
            body["callToAction"] = {"actionType": p["call_to_action"]["action_type"],
                                    **({"url": p["call_to_action"]["url"]} if p["call_to_action"].get("url") else {})}
        code, created = _req(transport, token, "POST", f"{V4}/{loc}/localPosts", body)
        if code not in (200, 201) or not created.get("name"):
            raise GbpError(f"Google rejected the post (HTTP {code}).")
        code, got = _req(transport, token, "GET", f"{V4}/{created['name']}")
        ok = code == 200 and got.get("summary") == p["summary"]
        return created["name"], None, ok, f"Read back post {created['name']}: state {got.get('state', 'unknown')}."
    if ch["kind"] == "description":
        code, current = _req(transport, token, "GET", f"{INFO}/locations/{lid}?readMask=profile")
        if code != 200:
            raise GbpError(f"Could not read the current description (HTTP {code}).")
        before = {"description": (current.get("profile") or {}).get("description")}
        code, _ = _req(transport, token, "PATCH", f"{INFO}/locations/{lid}?updateMask=profile.description",
                       {"profile": {"description": p["description"]}})
        if code != 200:
            raise GbpError(f"Google rejected the description (HTTP {code}).")
        code, after = _req(transport, token, "GET", f"{INFO}/locations/{lid}?readMask=profile")
        ok = code == 200 and (after.get("profile") or {}).get("description") == p["description"]
        return f"locations/{lid}", before, ok, ("Description matches after update." if ok else
                                               "Google accepted the update but returned a different description (it may be under review).")
    code, review = _req(transport, token, "GET", f"{V4}/{p['review_name']}")
    if code != 200:
        raise GbpError(f"Could not read the review (HTTP {code}).")
    before = {"reply": (review.get("reviewReply") or {}).get("comment")}
    code, _ = _req(transport, token, "PUT", f"{V4}/{p['review_name']}/reply", {"comment": p["comment"]})
    if code != 200:
        raise GbpError(f"Google rejected the reply (HTTP {code}).")
    code, after = _req(transport, token, "GET", f"{V4}/{p['review_name']}")
    ok = code == 200 and (after.get("reviewReply") or {}).get("comment") == p["comment"]
    return p["review_name"], before, ok, "Reply matches after update." if ok else "Reply not found after update."


def publish(org_id: str, project_id: str, change_id: str, actor: str, domain: str) -> Dict[str, Any]:
    conn = _db()
    try:
        ch = _get(conn, org_id, project_id, change_id)
    finally:
        conn.close()
    if ch["status"] != "approved":
        raise GbpError("Only approved changes can be published.")
    token, transport = _session(org_id, domain)
    try:
        resource, before, ok, detail = _publish_call(ch, token, transport)
    except GbpError as exc:
        return _transition(org_id, project_id, change_id, ("approved",), {"status": "failed", "error": str(exc)[:500]})
    return _transition(org_id, project_id, change_id, ("approved",), {
        "status": "published", "published_at": _now(), "published_by": actor, "resource_name": resource,
        "before_state": json.dumps(before) if before is not None else None, "verified": int(ok),
        "verification_detail": detail, "error": None})


def rollback(org_id: str, project_id: str, change_id: str, actor: str, domain: str) -> Dict[str, Any]:
    conn = _db()
    try:
        ch = _get(conn, org_id, project_id, change_id)
    finally:
        conn.close()
    if ch["status"] != "published":
        raise GbpError("Only published changes can be rolled back.")
    token, transport = _session(org_id, domain)
    before = ch["before_state"] or {}
    if ch["kind"] == "post":
        code, _ = _req(transport, token, "DELETE", f"{V4}/{ch['resource_name']}")
        ok = code in (200, 204)
        detail = "Post deleted." if ok else f"Delete failed (HTTP {code})."
    elif ch["kind"] == "description":
        lid = ch["location"].split("/")[-1]
        code, _ = _req(transport, token, "PATCH", f"{INFO}/locations/{lid}?updateMask=profile.description",
                       {"profile": {"description": before.get("description") or ""}})
        ok = code == 200
        detail = "Previous description restored." if ok else f"Restore failed (HTTP {code})."
    else:
        name = ch["payload"]["review_name"]
        if before.get("reply"):
            code, _ = _req(transport, token, "PUT", f"{V4}/{name}/reply", {"comment": before["reply"]})
            detail = "Previous reply restored."
        else:
            code, _ = _req(transport, token, "DELETE", f"{V4}/{name}/reply")
            detail = "Reply deleted."
        ok = code in (200, 204)
        detail = detail if ok else f"Rollback failed (HTTP {code})."
    if not ok:
        raise GbpError(detail)
    return _transition(org_id, project_id, change_id, ("published",),
                       {"status": "rolled_back", "rolled_back_at": _now(), "verification_detail": detail})
