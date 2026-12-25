"""SAML 2.0 single sign-on (service provider), per organization.

Flow (SP-initiated, HTTP-Redirect request / HTTP-POST response):

1. ``POST /auth/saml/discover`` maps a work email's domain to the organization that claimed it.
2. ``GET /auth/saml/{org_id}/login`` sends an AuthnRequest to the org's IdP and binds the request id
   to this browser with a short-lived HMAC-signed cookie.
3. ``POST /auth/saml/{org_id}/acs`` accepts the IdP's response only if:
   * its XML signature verifies against the org's configured IdP certificate (signxml), and only the
     signed element is read afterwards (no signature-wrapping);
   * issuer, audience, recipient, destination and the time window match;
   * it answers the request this browser started (InResponseTo), and its assertion id is unseen.
   The asserted user must already belong to this organization, or is created in it (just-in-time)
   when the org enabled that and the email's domain is one it claimed. A user of another
   organization is never signed in, and password accounts elsewhere are untouched.

Encrypted assertions are refused with a clear message (configure the IdP to sign, not encrypt).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import sqlite3
import time
import uuid
import zlib
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.core.config import settings
from app.domain.enums import UserRole
from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission
from app.identity.sso import _get_sso_conn, _persist_saml_config, consume_saml_assertion_id, get_saml_config

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth/saml", tags=["SAML SSO"])

NS = {
    "samlp": "urn:oasis:names:tc:SAML:2.0:protocol",
    "saml": "urn:oasis:names:tc:SAML:2.0:assertion",
    "ds": "http://www.w3.org/2000/09/xmldsig#",
}
REQUEST_COOKIE = "dristik_saml_req"
REQUEST_TTL_SECONDS = 600
CLOCK_SKEW = timedelta(minutes=3)
JIT_ROLES = {UserRole.VIEWER.value, UserRole.ANALYST.value}
PUBLIC_EMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com", "icloud.com",
    "me.com", "aol.com", "proton.me", "protonmail.com", "gmx.com", "yandex.com", "mail.com", "zoho.com",
}


class SAMLError(Exception):
    """A response that must be refused. The message is safe to show the user."""


# ── settings storage ──────────────────────────────────────────────────────────

def _conn() -> sqlite3.Connection:
    conn = _get_sso_conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS saml_org_settings (
            org_id TEXT PRIMARY KEY,
            email_domains TEXT NOT NULL DEFAULT '[]',
            jit_enabled INTEGER NOT NULL DEFAULT 0,
            default_role TEXT NOT NULL DEFAULT 'viewer',
            updated_at TEXT NOT NULL
        )
    """)
    return conn


def get_org_settings(org_id: str) -> Dict[str, Any]:
    conn = _conn()
    try:
        row = conn.execute("SELECT email_domains, jit_enabled, default_role FROM saml_org_settings WHERE org_id = ?",
                           (org_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        return {"email_domains": [], "jit_enabled": False, "default_role": UserRole.VIEWER.value}
    return {"email_domains": json.loads(row["email_domains"] or "[]"), "jit_enabled": bool(row["jit_enabled"]),
            "default_role": row["default_role"]}


def _normalize_domain(value: str) -> str:
    d = (value or "").strip().lower().lstrip("@")
    if not d or "." not in d or any(c in d for c in " /:@"):
        raise ValueError(f"'{value}' is not an email domain.")
    return d


def save_org_settings(org_id: str, email_domains: List[str], jit_enabled: bool, default_role: str) -> Dict[str, Any]:
    domains = sorted({_normalize_domain(d) for d in email_domains})
    public = [d for d in domains if d in PUBLIC_EMAIL_DOMAINS]
    if public:
        raise ValueError(f"Public email domains cannot be claimed for SSO: {', '.join(public)}.")
    if default_role not in JIT_ROLES:
        raise ValueError("New SSO users can be created as viewer or analyst only.")
    conn = _conn()
    try:
        for d in domains:
            for other_org, other_domains in conn.execute(
                    "SELECT org_id, email_domains FROM saml_org_settings WHERE org_id != ?", (org_id,)).fetchall():
                if d in json.loads(other_domains or "[]"):
                    raise ValueError(f"The domain {d} is already used for SSO by another organization.")
        with conn:
            conn.execute(
                """INSERT INTO saml_org_settings (org_id, email_domains, jit_enabled, default_role, updated_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(org_id) DO UPDATE SET email_domains = excluded.email_domains,
                     jit_enabled = excluded.jit_enabled, default_role = excluded.default_role,
                     updated_at = excluded.updated_at""",
                (org_id, json.dumps(domains), int(bool(jit_enabled)), default_role,
                 datetime.now(timezone.utc).isoformat()),
            )
    finally:
        conn.close()
    return {"email_domains": domains, "jit_enabled": bool(jit_enabled), "default_role": default_role}


def org_for_email(email: str) -> Optional[str]:
    domain = (email or "").rsplit("@", 1)[-1].strip().lower()
    if not domain:
        return None
    conn = _conn()
    try:
        rows = conn.execute("SELECT org_id, email_domains FROM saml_org_settings").fetchall()
    finally:
        conn.close()
    for row in rows:
        if domain in json.loads(row["email_domains"] or "[]"):
            return row["org_id"]
    return None


# ── service provider identity ─────────────────────────────────────────────────

def public_base_url(request: Request) -> str:
    """The origin browsers and the IdP use to reach the API (the frontend proxies /api)."""
    configured = (getattr(settings, "PUBLIC_API_URL", None) or "").strip() or (settings.FRONTEND_URL or "").strip()
    if configured:
        parts = urlsplit(configured)
        if parts.scheme and parts.netloc:
            return f"{parts.scheme}://{parts.netloc}"
    return str(request.base_url).rstrip("/")


def sp_urls(request: Request, org_id: str) -> Dict[str, str]:
    base = public_base_url(request)
    root = f"{base}/api/v1/auth/saml/{org_id}"
    return {"entity_id": f"{root}/metadata", "acs_url": f"{root}/acs", "metadata_url": f"{root}/metadata",
            "login_url": f"{root}/login"}


def sp_metadata_xml(entity_id: str, acs_url: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata" entityID="{_xml_attr(entity_id)}">'
        '<md:SPSSODescriptor AuthnRequestsSigned="false" WantAssertionsSigned="true" '
        'protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">'
        '<md:NameIDFormat>urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress</md:NameIDFormat>'
        '<md:AssertionConsumerService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST" '
        f'Location="{_xml_attr(acs_url)}" index="0" isDefault="true"/>'
        '</md:SPSSODescriptor></md:EntityDescriptor>'
    )


def _xml_attr(value: str) -> str:
    return (value.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;"))


# ── request binding cookie ────────────────────────────────────────────────────

def _cookie_key() -> bytes:
    return hashlib.sha256(("saml-request:" + (settings.AUTH_SECRET or "")).encode()).digest()


def _sign_request_cookie(org_id: str, request_id: str, relay: str) -> str:
    body = base64.urlsafe_b64encode(json.dumps(
        {"o": org_id, "r": request_id, "p": relay, "e": int(time.time()) + REQUEST_TTL_SECONDS}).encode()).decode()
    mac = hmac.new(_cookie_key(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{mac}"


def _read_request_cookie(value: Optional[str]) -> Optional[Dict[str, Any]]:
    if not value or "." not in value:
        return None
    body, mac = value.rsplit(".", 1)
    if not hmac.compare_digest(mac, hmac.new(_cookie_key(), body.encode(), hashlib.sha256).hexdigest()):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(body.encode()))
    except ValueError:
        return None
    return data if int(data.get("e", 0)) >= time.time() else None


def _safe_relay(value: Optional[str]) -> str:
    """Only same-site relative paths, so RelayState can never become an open redirect."""
    v = (value or "").strip()
    if (v.startswith("/") and not v.startswith("//") and "\\" not in v and len(v) <= 500
            and not any(ord(ch) < 32 for ch in v)):
        return v
    return "/"


# ── response validation ───────────────────────────────────────────────────────

def _parse_time(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    if "." in text:  # trim fractional seconds beyond microseconds
        head, _, tail = text.partition(".")
        digits = "".join(ch for ch in tail if ch.isdigit())
        rest = tail[len(digits):]
        text = f"{head}.{digits[:6]}{rest}"
    dt = datetime.fromisoformat(text)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _text(el) -> str:
    return (el.text or "").strip() if el is not None else ""


def validate_response(
    saml_response_b64: str,
    *,
    idp_entity_id: str,
    idp_certificate: str,
    sp_entity_id: str,
    acs_url: str,
    expected_request_id: Optional[str],
    email_attribute: str,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Verify a SAMLResponse and return ``{"email", "name", "name_id", "assertion_id"}``."""
    from lxml import etree
    from signxml import XMLVerifier
    from signxml.exceptions import InvalidInput, InvalidSignature

    now = now or datetime.now(timezone.utc)
    try:
        raw = base64.b64decode(saml_response_b64, validate=False)
    except (ValueError, TypeError) as exc:
        raise SAMLError("The sign-in response could not be read.") from exc
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, remove_comments=True)
    try:
        root = etree.fromstring(raw, parser=parser)
    except etree.XMLSyntaxError as exc:
        raise SAMLError("The sign-in response is not valid XML.") from exc
    if root.tag != f"{{{NS['samlp']}}}Response":
        raise SAMLError("The sign-in response is not a SAML Response.")
    if root.find("saml:EncryptedAssertion", NS) is not None:
        raise SAMLError("Encrypted assertions are not supported. Configure the identity provider to sign assertions.")

    status = root.find("samlp:Status/samlp:StatusCode", NS)
    if status is None or status.get("Value") != "urn:oasis:names:tc:SAML:2.0:status:Success":
        raise SAMLError("The identity provider did not approve the sign-in.")
    destination = root.get("Destination")
    if destination and destination != acs_url:
        raise SAMLError("The sign-in response was sent to a different address.")

    try:
        verified = XMLVerifier().verify(raw, x509_cert=idp_certificate)
    except (InvalidSignature, InvalidInput) as exc:
        raise SAMLError("The sign-in response signature is not valid for this organization's identity provider.") from exc
    results = verified if isinstance(verified, list) else [verified]
    signed = results[0].signed_xml
    # Read only what the signature covers.
    if signed.tag == f"{{{NS['saml']}}}Assertion":
        assertion = signed
    elif signed.tag == f"{{{NS['samlp']}}}Response":
        found = signed.findall("saml:Assertion", NS)
        if len(found) != 1:
            raise SAMLError("The sign-in response must contain exactly one assertion.")
        assertion = found[0]
    else:
        raise SAMLError("The signature does not cover the assertion.")

    if _text(assertion.find("saml:Issuer", NS)) != idp_entity_id:
        raise SAMLError("The assertion was issued by a different identity provider.")

    conditions = assertion.find("saml:Conditions", NS)
    if conditions is None:
        raise SAMLError("The assertion has no validity window.")
    nb, noa = _parse_time(conditions.get("NotBefore")), _parse_time(conditions.get("NotOnOrAfter"))
    if (nb and now + CLOCK_SKEW < nb) or (noa is None) or (now - CLOCK_SKEW >= noa):
        raise SAMLError("The sign-in response has expired or is not valid yet. Try signing in again.")
    audiences = [_text(a) for a in conditions.findall("saml:AudienceRestriction/saml:Audience", NS)]
    if sp_entity_id not in audiences:
        raise SAMLError("The assertion is meant for a different application.")

    subject = assertion.find("saml:Subject", NS)
    name_id = _text(subject.find("saml:NameID", NS)) if subject is not None else ""
    bearer_ok = False
    for sc in (subject.findall("saml:SubjectConfirmation", NS) if subject is not None else []):
        if sc.get("Method") != "urn:oasis:names:tc:SAML:2.0:cm:bearer":
            continue
        data = sc.find("saml:SubjectConfirmationData", NS)
        if data is None or data.get("Recipient") != acs_url:
            continue
        sc_noa = _parse_time(data.get("NotOnOrAfter"))
        if sc_noa is None or now - CLOCK_SKEW >= sc_noa:
            continue
        in_resp = data.get("InResponseTo")
        if expected_request_id is None or in_resp != expected_request_id:
            continue
        bearer_ok = True
        break
    if not bearer_ok:
        raise SAMLError("The sign-in response does not answer a sign-in started in this browser. Start again from the sign-in page.")

    attrs: Dict[str, str] = {}
    for attr in assertion.findall("saml:AttributeStatement/saml:Attribute", NS):
        value = attr.find("saml:AttributeValue", NS)
        if value is not None and attr.get("Name"):
            attrs[attr.get("Name")] = _text(value)
    email = (attrs.get(email_attribute) or attrs.get("email") or (name_id if "@" in name_id else "")).strip().lower()
    if "@" not in email:
        raise SAMLError("The identity provider did not send an email address.")
    name = attrs.get("http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name") or attrs.get("name") or ""
    assertion_id = assertion.get("ID") or ""
    if not assertion_id:
        raise SAMLError("The assertion has no ID.")
    return {"email": email, "name": name, "name_id": name_id or email, "assertion_id": assertion_id}


def resolve_user(org_id: str, email: str, name: str, name_id: str):
    """The org member to sign in, creating one when the org allows it. Never crosses organizations."""
    from app.identity.store import get_store

    store = get_store()
    existing = store.get_user_by_email(email)
    if existing is not None:
        if existing.org_id != org_id:
            raise SAMLError("This email belongs to an account in another organization. Contact your administrator.")
        if not existing.is_active:
            raise SAMLError("This account has been deactivated.")
        return existing
    cfg = get_org_settings(org_id)
    domain = email.rsplit("@", 1)[-1]
    if not cfg["jit_enabled"]:
        raise SAMLError("No Dristik account exists for this email. Ask your administrator to invite you.")
    if domain not in cfg["email_domains"]:
        raise SAMLError("This email's domain is not enabled for single sign-on in this organization.")
    return store.create_oauth_user(
        org_id=org_id, email=email, full_name=(name or email.split("@")[0]).strip()[:120],
        provider="saml", oauth_id=f"{org_id}:{name_id}"[:255], role=UserRole(cfg["default_role"]),
    )


# ── HTTP endpoints ────────────────────────────────────────────────────────────

class DiscoverBody(BaseModel):
    email: str


class SettingsBody(BaseModel):
    email_domains: List[str] = Field(default_factory=list)
    jit_enabled: bool = False
    default_role: str = UserRole.VIEWER.value


def _require_config(org_id: str) -> Dict[str, Any]:
    cfg = get_saml_config(org_id)
    if not cfg or not cfg.get("certificate") or not cfg.get("sso_url"):
        raise HTTPException(status_code=404, detail="Single sign-on is not set up for this organization.")
    return cfg


class IdPBody(BaseModel):
    idp_entity_id: str = Field(..., min_length=3, max_length=500)
    sso_url: str = Field(..., max_length=2000)
    certificate: str = Field(..., max_length=20000)
    email_attribute: str = "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress"


def _clean_certificate(pem: str) -> str:
    from cryptography import x509

    text = (pem or "").strip()
    if "BEGIN CERTIFICATE" not in text:
        body = "".join(text.split())
        text = "-----BEGIN CERTIFICATE-----\n" + "\n".join(body[i:i + 64] for i in range(0, len(body), 64)) + "\n-----END CERTIFICATE-----"
    try:
        cert = x509.load_pem_x509_certificate(text.encode())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="The IdP certificate is not a valid X.509 certificate.") from exc
    if cert.not_valid_after_utc < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="The IdP certificate has expired.")
    return text


@router.put("/idp")
def put_idp(body: IdPBody, request: Request, user: UserIdentity = Depends(require_permission("org:manage"))):
    """Save the organization's identity provider (entity id, SSO URL, signing certificate)."""
    if not body.sso_url.startswith("https://"):
        raise HTTPException(status_code=400, detail="The IdP sign-in URL must use HTTPS.")
    urls = sp_urls(request, user.org_id)
    cfg = {
        "status": "CONFIGURED",
        "idp_entity_id": body.idp_entity_id.strip(),
        "sso_url": body.sso_url.strip(),
        "certificate": _clean_certificate(body.certificate),
        "attribute_mapping": {"email": body.email_attribute.strip()},
        "acs_url": urls["acs_url"],
        "entity_id": urls["entity_id"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    _persist_saml_config(user.org_id, cfg)
    return {k: cfg[k] for k in ("status", "idp_entity_id", "sso_url", "acs_url", "entity_id", "updated_at")}


@router.get("/idp")
def get_idp(user: UserIdentity = Depends(require_permission("org:manage"))):
    cfg = get_saml_config(user.org_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="Single sign-on is not set up for this organization.")
    return {k: cfg.get(k) for k in ("status", "idp_entity_id", "sso_url", "acs_url", "entity_id", "updated_at")}


@router.post("/discover")
def discover(body: DiscoverBody):
    org_id = org_for_email(body.email)
    if not org_id or not get_saml_config(org_id):
        raise HTTPException(status_code=404, detail="Single sign-on is not set up for this email domain.")
    return {"login_url": f"/api/v1/auth/saml/{org_id}/login"}


@router.get("/sp-info")
def sp_info(request: Request, user: UserIdentity = Depends(require_permission("org:manage"))):
    """What the organization's IdP administrator needs, plus the current SSO settings."""
    return {**sp_urls(request, user.org_id), **get_org_settings(user.org_id),
            "configured": bool(get_saml_config(user.org_id))}


@router.put("/settings")
def put_settings(body: SettingsBody, user: UserIdentity = Depends(require_permission("org:manage"))):
    try:
        return save_org_settings(user.org_id, body.email_domains, body.jit_enabled, body.default_role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{org_id}/metadata")
def metadata(org_id: str, request: Request):
    _require_config(org_id)
    urls = sp_urls(request, org_id)
    return Response(content=sp_metadata_xml(urls["entity_id"], urls["acs_url"]), media_type="application/samlmetadata+xml")


@router.get("/{org_id}/login")
def login(org_id: str, request: Request, next: str = "/"):
    cfg = _require_config(org_id)
    urls = sp_urls(request, org_id)
    request_id = "_" + uuid.uuid4().hex
    issue = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    authn = (
        '<samlp:AuthnRequest xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" '
        'xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion" '
        f'ID="{request_id}" Version="2.0" IssueInstant="{issue}" Destination="{_xml_attr(cfg["sso_url"])}" '
        f'AssertionConsumerServiceURL="{_xml_attr(urls["acs_url"])}" '
        'ProtocolBinding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST">'
        f'<saml:Issuer>{_xml_attr(urls["entity_id"])}</saml:Issuer>'
        '<samlp:NameIDPolicy Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress" AllowCreate="true"/>'
        '</samlp:AuthnRequest>'
    )
    compressor = zlib.compressobj(9, zlib.DEFLATED, -15)
    deflated = compressor.compress(authn.encode()) + compressor.flush()
    relay = secrets.token_urlsafe(16)
    sep = "&" if "?" in cfg["sso_url"] else "?"
    target = cfg["sso_url"] + sep + urlencode({"SAMLRequest": base64.b64encode(deflated).decode(), "RelayState": relay})
    resp = RedirectResponse(target, status_code=302)
    secure = not settings.DEBUG
    # The IdP posts back cross-site, so the binding cookie must be SameSite=None (which requires Secure).
    resp.set_cookie(REQUEST_COOKIE, _sign_request_cookie(org_id, request_id, _safe_relay(next)), httponly=True,
                    secure=secure, samesite="none" if secure else "lax", max_age=REQUEST_TTL_SECONDS,
                    path=f"/api/v1/auth/saml/{org_id}")
    return resp


@router.post("/{org_id}/acs")
async def acs(org_id: str, request: Request):
    from urllib.parse import parse_qs

    from app.api.routes.identity.auth import _set_session_cookie
    from app.identity.security import new_token
    from app.identity.store import get_store

    body = await request.body()
    if len(body) > 512_000:
        raise HTTPException(status_code=413, detail="The sign-in response is too large.")
    form = parse_qs(body.decode("utf-8", errors="replace"), max_num_fields=10)
    SAMLResponse = (form.get("SAMLResponse") or [""])[0]
    if not SAMLResponse:
        raise HTTPException(status_code=400, detail="Missing SAMLResponse.")
    cfg = _require_config(org_id)
    urls = sp_urls(request, org_id)
    bound = _read_request_cookie(request.cookies.get(REQUEST_COOKIE))
    expected = bound["r"] if bound and bound.get("o") == org_id else None
    email_attr = (cfg.get("attribute_mapping") or {}).get(
        "email", "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress")
    try:
        identity = validate_response(
            SAMLResponse, idp_entity_id=cfg["idp_entity_id"], idp_certificate=cfg["certificate"],
            sp_entity_id=urls["entity_id"], acs_url=urls["acs_url"], expected_request_id=expected,
            email_attribute=email_attr,
        )
        if not consume_saml_assertion_id(org_id, identity["assertion_id"]):
            raise SAMLError("This sign-in response was already used. Start again from the sign-in page.")
        user = resolve_user(org_id, identity["email"], identity["name"], identity["name_id"])
    except SAMLError as exc:
        logger.warning("SAML sign-in refused for org %s: %s", org_id, exc)
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    store = get_store()
    store.touch_login(user.user_id)
    token = new_token()
    store.create_session(user.user_id, token, settings.SESSION_DAYS)
    front = (settings.FRONTEND_URL or "").rstrip("/")
    resp = RedirectResponse(f"{front}{_safe_relay(bound.get('p') if bound else '/')}", status_code=303)
    _set_session_cookie(resp, token)
    resp.delete_cookie(REQUEST_COOKIE, path=f"/api/v1/auth/saml/{org_id}")
    return resp
