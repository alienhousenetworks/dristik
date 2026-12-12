"""SAML 2.0 SSO: a signed assertion signs an org member in; every tampering or replay is refused."""
from __future__ import annotations

import base64
import uuid
import zlib
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from lxml import etree
from signxml import XMLSigner

IDP = "https://idp.example.test/entity"


def _keypair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "idp.example.test")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=30)).sign(key, hashes.SHA256()))
    return (key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption()),
            cert.public_bytes(serialization.Encoding.PEM).decode())


KEY, CERT = _keypair()
OTHER_KEY, OTHER_CERT = _keypair()


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    from app.core.config import settings
    from app.identity import sso

    monkeypatch.setattr(sso, "_SSO_DB_PATH", str(tmp_path / "sso.db"))
    sso._SAML_CONFIGS.clear()
    monkeypatch.setattr(settings, "FRONTEND_URL", "http://testserver")
    monkeypatch.setattr(settings, "PUBLIC_API_URL", None, raising=False)


def _owner(domain: str):
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "SSO Owner", "email": f"owner_{uuid.uuid4().hex[:8]}@{domain}",
                                            "password": "OwnerPass1", "organization_name": f"SSO {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    org_id = r.json()["user"]["org_id"]
    assert c.put("/api/v1/auth/saml/idp", json={"idp_entity_id": IDP, "sso_url": "https://idp.example.test/sso",
                                                "certificate": CERT}).status_code == 200
    assert c.put("/api/v1/auth/saml/settings", json={"email_domains": [domain], "jit_enabled": True,
                                                     "default_role": "viewer"}).status_code == 200
    return c, org_id


def _start_login(org_id: str):
    from app.main import app

    browser = TestClient(app, follow_redirects=False)
    r = browser.get(f"/api/v1/auth/saml/{org_id}/login?next=/dashboard")
    assert r.status_code == 302
    q = parse_qs(urlsplit(r.headers["location"]).query)
    xml = zlib.decompress(base64.b64decode(q["SAMLRequest"][0]), -15)
    request_id = etree.fromstring(xml).get("ID")
    return browser, request_id


def _response(org_id, request_id, email, *, key=KEY, cert=CERT, issuer=IDP, minutes=5, audience=None, tamper=None):
    base = f"http://testserver/api/v1/auth/saml/{org_id}"
    acs, entity = f"{base}/acs", audience or f"{base}/metadata"
    now = datetime.now(timezone.utc)
    fmt = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    aid = "_" + uuid.uuid4().hex
    assertion = etree.fromstring(f"""
<saml:Assertion xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion" ID="{aid}" Version="2.0" IssueInstant="{fmt(now)}">
  <saml:Issuer>{issuer}</saml:Issuer>
  <saml:Subject>
    <saml:NameID Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress">{email}</saml:NameID>
    <saml:SubjectConfirmation Method="urn:oasis:names:tc:SAML:2.0:cm:bearer">
      <saml:SubjectConfirmationData InResponseTo="{request_id}" Recipient="{acs}" NotOnOrAfter="{fmt(now + timedelta(minutes=minutes))}"/>
    </saml:SubjectConfirmation>
  </saml:Subject>
  <saml:Conditions NotBefore="{fmt(now - timedelta(minutes=1))}" NotOnOrAfter="{fmt(now + timedelta(minutes=minutes))}">
    <saml:AudienceRestriction><saml:Audience>{entity}</saml:Audience></saml:AudienceRestriction>
  </saml:Conditions>
  <saml:AttributeStatement>
    <saml:Attribute Name="http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress"><saml:AttributeValue>{email}</saml:AttributeValue></saml:Attribute>
  </saml:AttributeStatement>
</saml:Assertion>""".strip())
    signed = XMLSigner(signature_algorithm="rsa-sha256", digest_algorithm="sha256", c14n_algorithm="http://www.w3.org/2001/10/xml-exc-c14n#").sign(assertion, key=key, cert=cert)
    resp = etree.fromstring(f"""
<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"
  ID="_{uuid.uuid4().hex}" Version="2.0" IssueInstant="{fmt(now)}" Destination="{acs}" InResponseTo="{request_id}">
  <saml:Issuer>{issuer}</saml:Issuer>
  <samlp:Status><samlp:StatusCode Value="urn:oasis:names:tc:SAML:2.0:status:Success"/></samlp:Status>
</samlp:Response>""".strip())
    resp.append(signed)
    raw = etree.tostring(resp)
    if tamper:
        raw = tamper(raw)
    return base64.b64encode(raw).decode()


def _post(browser, org_id, saml):
    return browser.post(f"/api/v1/auth/saml/{org_id}/acs", content=f"SAMLResponse={saml.replace('+', '%2B').replace('/', '%2F').replace('=', '%3D')}",
                        headers={"content-type": "application/x-www-form-urlencoded", "origin": "https://idp.example.test"})


def test_signed_assertion_signs_in_and_jit_creates_member():
    _, org_id = _owner("acme-sso.test")
    browser, rid = _start_login(org_id)
    r = _post(browser, org_id, _response(org_id, rid, "new.person@acme-sso.test"))
    assert r.status_code == 303, r.text
    assert r.headers["location"] == "http://testserver/dashboard"
    me = browser.get("/api/v1/auth/me").json()
    user = me.get("user", me)
    assert user["email"] == "new.person@acme-sso.test" and user["org_id"] == org_id and user["role"] == "viewer"


def test_metadata_and_discovery():
    _, org_id = _owner("meta-sso.test")
    from app.main import app

    c = TestClient(app)
    md = c.get(f"/api/v1/auth/saml/{org_id}/metadata")
    assert md.status_code == 200 and f"/api/v1/auth/saml/{org_id}/acs" in md.text
    assert c.post("/api/v1/auth/saml/discover", json={"email": "x@meta-sso.test"}).json()["login_url"].endswith(f"{org_id}/login")
    assert c.post("/api/v1/auth/saml/discover", json={"email": "x@nobody.test"}).status_code == 404


@pytest.mark.parametrize("case", ["tampered_email", "wrong_cert", "wrong_issuer", "expired", "wrong_audience"])
def test_bad_responses_refused(case):
    _, org_id = _owner(f"{case.replace('_', '')}.test")
    browser, rid = _start_login(org_id)
    email = f"user@{case.replace('_', '')}.test"
    kwargs = {
        "tampered_email": dict(tamper=lambda raw: raw.replace(email.encode(), b"ceo@" + email.split("@")[1].encode(), 2)),
        "wrong_cert": dict(key=OTHER_KEY, cert=OTHER_CERT),
        "wrong_issuer": dict(issuer="https://evil.test/entity"),
        "expired": dict(minutes=-10),
        "wrong_audience": dict(audience="https://other-app.test/sp"),
    }[case]
    r = _post(browser, org_id, _response(org_id, rid, email, **kwargs))
    assert r.status_code == 403, (case, r.text)


def test_replay_and_unsolicited_refused():
    _, org_id = _owner("replay-sso.test")
    browser, rid = _start_login(org_id)
    saml = _response(org_id, rid, "a@replay-sso.test")
    assert _post(browser, org_id, saml).status_code == 303
    browser2, _ = _start_login(org_id)
    assert _post(browser2, org_id, saml).status_code == 403  # replayed / not this browser's request

    from app.main import app

    stranger = TestClient(app, follow_redirects=False)  # no request cookie: IdP-initiated is refused
    assert _post(stranger, org_id, _response(org_id, rid, "b@replay-sso.test")).status_code == 403


def test_user_of_another_org_is_never_signed_in():
    owner_b, _ = _owner("org-b-sso.test")
    victim = owner_b.get("/api/v1/auth/me").json()
    victim_email = victim.get("user", victim)["email"]
    _, org_a = _owner("org-a-sso.test")
    browser, rid = _start_login(org_a)
    r = _post(browser, org_a, _response(org_a, rid, victim_email))
    assert r.status_code == 403 and "another organization" in r.json()["detail"]


def test_public_domains_and_taken_domains_refused():
    c, _ = _owner("taken-sso.test")
    assert c.put("/api/v1/auth/saml/settings", json={"email_domains": ["gmail.com"]}).status_code == 400
    c2, _ = _owner("second-sso.test")
    assert c2.put("/api/v1/auth/saml/settings", json={"email_domains": ["taken-sso.test"]}).status_code == 400


def test_signature_wrapping_cannot_change_who_signs_in():
    """An unsigned assertion injected next to a valid signed one is never read."""
    _, org_id = _owner("xsw-sso.test")
    browser, rid = _start_login(org_id)

    def inject(raw: bytes) -> bytes:
        root = etree.fromstring(raw)
        ns = {"saml": "urn:oasis:names:tc:SAML:2.0:assertion"}
        signed = root.find("saml:Assertion", ns)
        evil = etree.fromstring(etree.tostring(signed))
        for sig in evil.findall("{http://www.w3.org/2000/09/xmldsig#}Signature"):
            evil.remove(sig)
        evil.set("ID", "_evil")
        for el in evil.iter():
            if el.text and "real.user@" in el.text:
                el.text = "admin@xsw-sso.test"
        root.insert(list(root).index(signed), evil)
        return etree.tostring(root)

    r = _post(browser, org_id, _response(org_id, rid, "real.user@xsw-sso.test", tamper=inject))
    if r.status_code == 303:
        me = browser.get("/api/v1/auth/me").json()
        assert me.get("user", me)["email"] == "real.user@xsw-sso.test"
    else:
        assert r.status_code == 403
