"""GitHub App authentication.

The app signs a short-lived JWT (RS256) with its private key and exchanges it for
an installation access token scoped to the repositories and permissions the
customer granted when installing the app. Tokens expire after about an hour and
are cached until shortly before expiry.
"""
from __future__ import annotations

import base64
import json
import threading
import time
from typing import Any, Dict, Optional, Tuple

import httpx

from app.core.config import settings

_API = "https://api.github.com"
_cache: Dict[str, Tuple[str, float]] = {}
_lock = threading.Lock()


class GitHubAppError(RuntimeError):
    pass


def configured() -> bool:
    return bool((settings.GITHUB_APP_ID or "").strip() and (settings.GITHUB_PRIVATE_KEY or "").strip()
                and (settings.GITHUB_APP_SLUG or "").strip())


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def app_jwt(now: Optional[int] = None) -> str:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    if not configured():
        raise GitHubAppError("GitHub App is not configured (GITHUB_APP_ID, GITHUB_APP_SLUG, GITHUB_PRIVATE_KEY).")
    issued = int(now if now is not None else time.time()) - 60  # allow for clock drift
    header = {"alg": "RS256", "typ": "JWT"}
    payload = {"iat": issued, "exp": issued + 540, "iss": str(settings.GITHUB_APP_ID).strip()}
    signing_input = f"{_b64(json.dumps(header, separators=(',', ':')).encode())}.{_b64(json.dumps(payload, separators=(',', ':')).encode())}"
    pem = (settings.GITHUB_PRIVATE_KEY or "").replace("\\n", "\n").encode()
    try:
        key = serialization.load_pem_private_key(pem, password=None)
    except ValueError as exc:
        raise GitHubAppError("GITHUB_PRIVATE_KEY is not a valid PEM private key.") from exc
    signature = key.sign(signing_input.encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{signing_input}.{_b64(signature)}"


def _headers(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "Dristik-GitHub-App"}


def get_installation(installation_id: str) -> Dict[str, Any]:
    """Confirm an installation belongs to this app and return its account details."""
    with httpx.Client(timeout=15.0) as client:
        res = client.get(f"{_API}/app/installations/{installation_id}", headers=_headers(app_jwt()))
    if res.status_code != 200:
        raise GitHubAppError(f"GitHub did not confirm this installation (HTTP {res.status_code}).")
    return res.json()


def installation_token(installation_id: str) -> str:
    key = str(installation_id)
    with _lock:
        cached = _cache.get(key)
        if cached and cached[1] - 120 > time.time():
            return cached[0]
    with httpx.Client(timeout=15.0) as client:
        res = client.post(f"{_API}/app/installations/{key}/access_tokens", headers=_headers(app_jwt()))
    if res.status_code != 201:
        raise GitHubAppError(f"GitHub refused an installation token (HTTP {res.status_code}).")
    body = res.json()
    token = body.get("token") or ""
    expires = body.get("expires_at") or ""
    try:
        from datetime import datetime
        expiry = datetime.fromisoformat(expires.replace("Z", "+00:00")).timestamp()
    except ValueError:
        expiry = time.time() + 3000
    with _lock:
        _cache[key] = (token, expiry)
    return token
