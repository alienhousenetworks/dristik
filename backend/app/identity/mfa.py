"""Two-factor sign-in with an authenticator app (TOTP, RFC 6238) and single-use recovery codes.

- The TOTP secret is stored encrypted (app.connectors.crypto_keyring, AES-256-GCM).
- A code is accepted once: the last accepted time step is stored, so a code seen over a shoulder or
  in a log cannot be replayed inside its 30-second window.
- Recovery codes are stored as hashes and each works once.
- A password sign-in for an account with two-factor on returns a short-lived challenge instead of a
  session; the session is issued only after the code is checked. Challenges live in the shared
  identity database, so any API server can finish the sign-in.
- An organisation can require two-factor. Members who signed in with a password and have not set
  it up can then reach only the sign-in and two-factor endpoints until they do.
Google and SAML sign-ins are not challenged: the identity provider enforces its own MFA.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from app.identity.security import new_token, token_hash
from app.identity.store import get_store

ISSUER = "Dristik"
STEP, DIGITS, WINDOW = 30, 6, 1
CHALLENGE_TTL_S, CHALLENGE_MAX_ATTEMPTS = 300, 5
RECOVERY_CODES = 10
# Wrong codes allowed per account across every challenge, session and API server.
FAILURE_LIMIT, FAILURE_WINDOW_S = 10, 15 * 60
_POLICY_TTL_S = 30.0

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS user_mfa (user_id TEXT PRIMARY KEY, secret_enc TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0, "
    "recovery_hashes TEXT NOT NULL DEFAULT '[]', last_step INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, enabled_at REAL)",
    "CREATE TABLE IF NOT EXISTS mfa_challenges (challenge_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires_at REAL NOT NULL, "
    "attempts INTEGER NOT NULL DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS org_security (org_id TEXT PRIMARY KEY, require_mfa INTEGER NOT NULL DEFAULT 0, "
    "updated_by TEXT, updated_at REAL)",
)
_ready_for: Optional[str] = None
_policy_cache: Dict[str, Tuple[float, bool]] = {}


class MfaError(ValueError):
    """A two-factor step failed; the message is safe to show."""


def _store():
    global _ready_for
    st = get_store()
    if _ready_for != st.path:
        for sql in _SCHEMA:
            st._execute(sql)
        _ready_for = st.path
    return st


# ------------------------------------------------------------------ TOTP
def new_secret() -> str:
    return base64.b32encode(os.urandom(20)).decode("ascii").rstrip("=")


def _hotp(secret: str, counter: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** DIGITS)
    return str(code).zfill(DIGITS)


def totp(secret: str, at: Optional[float] = None) -> str:
    return _hotp(secret, int((at if at is not None else time.time()) // STEP))


def _match_step(secret: str, code: str, at: Optional[float] = None) -> Optional[int]:
    code = (code or "").replace(" ", "").strip()
    if not (code.isdigit() and len(code) == DIGITS):
        return None
    now = int((at if at is not None else time.time()) // STEP)
    for step in range(now - WINDOW, now + WINDOW + 1):
        if hmac.compare_digest(_hotp(secret, step), code):
            return step
    return None


def otpauth_uri(secret: str, account: str) -> str:
    label = quote(f"{ISSUER}:{account}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}&algorithm=SHA1&digits={DIGITS}&period={STEP}"


# ------------------------------------------------------------------ per-user state
def _enc(secret: str) -> str:
    from app.connectors import crypto_keyring

    return crypto_keyring.encrypt(secret)


def _dec(blob: str) -> str:
    from app.connectors import crypto_keyring

    return crypto_keyring.decrypt(blob)


def _row(user_id: str):
    return _store()._one("SELECT * FROM user_mfa WHERE user_id = ?", (user_id,))


def is_enabled(user_id: str) -> bool:
    row = _row(user_id)
    return bool(row and row["enabled"])


def status(user_id: str, org_id: Optional[str]) -> Dict[str, Any]:
    row = _row(user_id)
    enabled = bool(row and row["enabled"])
    return {
        "enabled": enabled,
        "enabled_at": row["enabled_at"] if row and enabled else None,
        "recovery_codes_left": len(json.loads(row["recovery_hashes"] or "[]")) if row and enabled else 0,
        "org_requires": org_requires(org_id),
    }


def begin_setup(user_id: str, email: str) -> Dict[str, str]:
    if is_enabled(user_id):
        raise MfaError("Two-factor sign-in is already on. Turn it off first to set up a new authenticator.")
    secret = new_secret()
    _store()._execute(
        "INSERT INTO user_mfa (user_id, secret_enc, enabled, created_at) VALUES (?, ?, 0, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET secret_enc = excluded.secret_enc, enabled = 0, recovery_hashes = '[]', "
        "last_step = 0, created_at = excluded.created_at, enabled_at = NULL",
        (user_id, _enc(secret), time.time()),
    )
    return {"secret": secret, "otpauth_uri": otpauth_uri(secret, email)}


def _hash_recovery(code: str) -> str:
    return token_hash("mfa-recovery:" + code.replace("-", "").replace(" ", "").lower())


def _new_recovery_codes() -> Tuple[List[str], List[str]]:
    codes = [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}" for _ in range(RECOVERY_CODES)]
    return codes, [_hash_recovery(c) for c in codes]


def _accept_code(user_id: str, code: str) -> bool:
    """TOTP check with replay protection. Returns True and stores the step when the code is new and valid."""
    row = _row(user_id)
    if not row:
        return False
    step = _match_step(_dec(row["secret_enc"]), code)
    if step is None or step <= int(row["last_step"] or 0):
        return False
    cur = _store()._execute("UPDATE user_mfa SET last_step = ? WHERE user_id = ? AND last_step < ?", (step, user_id, step))
    return cur.rowcount == 1


def _guarded(user_id: str, check) -> bool:
    """Run a code check unless the account has too many recent wrong codes; count a wrong one."""
    st, subject = _store(), f"mfa:{user_id}"
    if st.auth_failures(subject, FAILURE_WINDOW_S) >= FAILURE_LIMIT:
        raise MfaError("Too many wrong codes for this account. Try again in 15 minutes.")
    if not check():
        st.record_auth_failure(subject, FAILURE_WINDOW_S)
        return False
    st.clear_auth_failures(subject)
    return True


def confirm_setup(user_id: str, code: str) -> List[str]:
    row = _row(user_id)
    if not row:
        raise MfaError("Start the setup first.")
    if row["enabled"]:
        raise MfaError("Two-factor sign-in is already on.")
    if not _accept_code(user_id, code):
        raise MfaError("That code is not right. Check the time on your phone and try the newest code.")
    codes, hashes = _new_recovery_codes()
    _store()._execute("UPDATE user_mfa SET enabled = 1, enabled_at = ?, recovery_hashes = ? WHERE user_id = ?",
                      (time.time(), json.dumps(hashes), user_id))
    return codes


def _use_recovery(user_id: str, code: str) -> bool:
    row = _row(user_id)
    if not row or not row["enabled"]:
        return False
    hashes: List[str] = json.loads(row["recovery_hashes"] or "[]")
    h = _hash_recovery(code)
    if h not in hashes:
        return False
    hashes.remove(h)
    cur = _store()._execute("UPDATE user_mfa SET recovery_hashes = ? WHERE user_id = ? AND recovery_hashes = ?",
                            (json.dumps(hashes), user_id, row["recovery_hashes"]))
    return cur.rowcount == 1


def verify(user_id: str, code: Optional[str] = None, recovery_code: Optional[str] = None) -> bool:
    if not is_enabled(user_id):
        return False
    return _guarded(user_id, lambda: bool(
        (code and _accept_code(user_id, code)) or (recovery_code and _use_recovery(user_id, recovery_code))))


def regenerate_recovery_codes(user_id: str, code: str) -> List[str]:
    if not is_enabled(user_id) or not _guarded(user_id, lambda: _accept_code(user_id, code)):
        raise MfaError("Enter a current code from your authenticator app.")
    codes, hashes = _new_recovery_codes()
    _store()._execute("UPDATE user_mfa SET recovery_hashes = ? WHERE user_id = ?", (json.dumps(hashes), user_id))
    return codes


def disable(user_id: str, org_id: Optional[str], code: Optional[str], recovery_code: Optional[str]) -> None:
    if org_requires(org_id):
        raise MfaError("Your organisation requires two-factor sign-in, so it cannot be turned off.")
    if not verify(user_id, code, recovery_code):
        raise MfaError("Enter a current code from your authenticator app, or a recovery code.")
    _store()._execute("DELETE FROM user_mfa WHERE user_id = ?", (user_id,))


def admin_reset(user_id: str) -> None:
    """For an owner or staff when a member lost their phone and recovery codes."""
    _store()._execute("DELETE FROM user_mfa WHERE user_id = ?", (user_id,))


# ------------------------------------------------------------------ sign-in challenge
def start_challenge(user_id: str) -> str:
    st = _store()
    st._execute("DELETE FROM mfa_challenges WHERE expires_at < ?", (time.time(),))
    token = new_token()
    st._execute("INSERT INTO mfa_challenges (challenge_hash, user_id, expires_at) VALUES (?, ?, ?)",
                (token_hash("mfa-challenge:" + token), user_id, time.time() + CHALLENGE_TTL_S))
    return token


def complete_challenge(challenge: str, code: Optional[str], recovery_code: Optional[str]) -> str:
    """Returns the user id when the code is right. The challenge dies after success, expiry or 5 wrong tries."""
    st = _store()
    h = token_hash("mfa-challenge:" + (challenge or ""))
    # Use up an attempt before checking the code, so parallel requests cannot get extra guesses.
    claimed = st._execute(
        "UPDATE mfa_challenges SET attempts = attempts + 1 WHERE challenge_hash = ? AND expires_at >= ? AND attempts < ?",
        (h, time.time(), CHALLENGE_MAX_ATTEMPTS))
    row = st._one("SELECT user_id, expires_at FROM mfa_challenges WHERE challenge_hash = ?", (h,))
    if not row or row["expires_at"] < time.time():
        raise MfaError("This sign-in expired. Enter your email and password again.")
    if claimed.rowcount != 1:
        st._execute("DELETE FROM mfa_challenges WHERE challenge_hash = ?", (h,))
        raise MfaError("Too many wrong codes. Enter your email and password again.")
    if not verify(row["user_id"], code, recovery_code):
        raise MfaError("That code is not right.")
    st._execute("DELETE FROM mfa_challenges WHERE challenge_hash = ?", (h,))
    return row["user_id"]


# ------------------------------------------------------------------ organisation policy
def org_requires(org_id: Optional[str]) -> bool:
    if not org_id:
        return False
    hit = _policy_cache.get(org_id)
    if hit and time.monotonic() - hit[0] < _POLICY_TTL_S:
        return hit[1]
    row = _store()._one("SELECT require_mfa FROM org_security WHERE org_id = ?", (org_id,))
    value = bool(row and row["require_mfa"])
    _policy_cache[org_id] = (time.monotonic(), value)
    return value


def set_org_requires(org_id: str, require: bool, actor_id: str) -> None:
    _store()._execute(
        "INSERT INTO org_security (org_id, require_mfa, updated_by, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(org_id) DO UPDATE SET require_mfa = excluded.require_mfa, updated_by = excluded.updated_by, "
        "updated_at = excluded.updated_at",
        (org_id, int(bool(require)), actor_id, time.time()),
    )
    _policy_cache.pop(org_id, None)


def setup_required(user) -> bool:
    """True when the organisation requires two-factor and this password user has not turned it on."""
    if (getattr(user, "auth_provider", "local") or "local") != "local":
        return False
    return org_requires(getattr(user, "org_id", None)) and not is_enabled(user.user_id)
