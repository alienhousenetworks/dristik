"""
Agency White-Labeling & Custom Domain Branding Engine.
Persists per-organization white-label configuration in SQLite (replacing the legacy
in-memory dict) and supports DNS TXT ownership verification for custom CNAME domains.
"""
from __future__ import annotations

import re
import secrets
import sqlite3
from app.db.compat import connect as db_connect
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user, require_permission

router = APIRouter(prefix="/tenancy/white-label", tags=["Agency White-Labeling"])


def _db_path() -> str:
    from app.core.config import settings
    return str(settings.AUTH_DATABASE_PATH)


def _connect() -> sqlite3.Connection:
    path = _db_path()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = db_connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS org_white_label_configs (
            org_id TEXT PRIMARY KEY,
            brand_name TEXT NOT NULL,
            custom_domain TEXT,
            logo_url TEXT,
            primary_color TEXT NOT NULL DEFAULT '#38bdf8',
            footer_text TEXT,
            custom_css TEXT,
            is_enabled INTEGER NOT NULL DEFAULT 1,
            dns_verification_token TEXT,
            dns_verified_at TEXT,
            updated_at TEXT NOT NULL
        )
    """)
    return conn


def get_persisted_white_label(org_id: str) -> Dict[str, Any]:
    """Read persisted white-label branding for an organization (safe default if unset)."""
    with _connect() as conn:
        row = conn.execute("SELECT * FROM org_white_label_configs WHERE org_id = ?", (org_id,)).fetchone()
    if not row:
        return {
            "org_id": org_id,
            "brand_name": "Dristik AI",
            "custom_domain": None,
            "logo_url": None,
            "primary_color": "#38bdf8",
            "footer_text": "Powered by Dristik Intelligence Engine",
            "custom_css": None,
            "is_enabled": False,
            "dns_verification_token": None,
            "dns_verified_at": None,
        }
    d = dict(row)
    d["is_enabled"] = bool(d["is_enabled"])
    return d


class WhiteLabelConfigRequest(BaseModel):
    custom_domain: Optional[str] = Field(None, max_length=253)
    brand_name: str = Field(..., min_length=1, max_length=120)
    logo_url: Optional[str] = Field(None, max_length=500)
    primary_color: str = Field("#38bdf8", max_length=32)
    footer_text: Optional[str] = Field("Powered by Dristik Intelligence Engine", max_length=240)
    custom_css: Optional[str] = Field(None, max_length=8000)
    is_enabled: bool = True

    @field_validator("primary_color")
    @classmethod
    def _hex_color(cls, v: str) -> str:
        v = (v or "").strip()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", v):
            raise ValueError("primary_color must be a hex colour like #0A66C2.")
        return v

    @field_validator("logo_url")
    @classmethod
    def _https_logo(cls, v: Optional[str]) -> Optional[str]:
        v = (v or "").strip() or None
        if v and not re.fullmatch(r"https://[^\s\"'<>]+", v):
            raise ValueError("logo_url must be an https:// URL.")
        return v

    @field_validator("custom_domain")
    @classmethod
    def _hostname(cls, v: Optional[str]) -> Optional[str]:
        v = (v or "").strip().lower() or None
        if v:
            from app.workspace.hostnames import normalize_hostname

            v = normalize_hostname(v)  # raises InvalidHostname (a ValueError) for IPs, ports, paths
        return v


@router.get("")
def get_white_label_config(user: UserIdentity = Depends(get_current_user)):
    return get_persisted_white_label(user.org_id)


@router.put("")
def update_white_label_config(
    req: WhiteLabelConfigRequest,
    user: UserIdentity = Depends(require_permission("org:manage")),
):
    org_id = user.org_id
    existing = get_persisted_white_label(org_id)
    domain = (req.custom_domain or "").strip().lower() or None
    domain_changed = domain != existing.get("custom_domain")
    token = (
        f"dristik-verify={secrets.token_hex(16)}"
        if (domain and (domain_changed or not existing.get("dns_verification_token")))
        else existing.get("dns_verification_token")
    )
    verified_at = None if domain_changed else existing.get("dns_verified_at")
    now = datetime.now(timezone.utc).isoformat()

    with _connect() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO org_white_label_configs (
                org_id, brand_name, custom_domain, logo_url, primary_color,
                footer_text, custom_css, is_enabled, dns_verification_token,
                dns_verified_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                org_id, req.brand_name.strip(), domain, req.logo_url, req.primary_color,
                req.footer_text, req.custom_css, 1 if req.is_enabled else 0,
                token, verified_at, now,
            ),
        )
        conn.commit()
    cfg = get_persisted_white_label(org_id)
    return {
        "status": "UPDATED",
        "config": cfg,
        "dns_instructions": (
            f"Add TXT record on _dristik-verify.{domain} with value: {token}" if domain and token else None
        ),
    }


@router.post("/verify-dns")
def verify_white_label_dns(user: UserIdentity = Depends(require_permission("org:manage"))):
    """Verify custom domain ownership via DNS TXT lookup for _dristik-verify.<domain>."""
    cfg = get_persisted_white_label(user.org_id)
    domain = cfg.get("custom_domain")
    expected = cfg.get("dns_verification_token")
    if not domain or not expected:
        raise HTTPException(status_code=400, detail="Configure a custom_domain first.")

    matched = False
    observed: list[str] = []
    try:
        import dns.resolver  # type: ignore

        answers = dns.resolver.resolve(f"_dristik-verify.{domain}", "TXT", lifetime=5.0)
        for rdata in answers:
            txt = "".join(s.decode("utf-8", errors="ignore") for s in getattr(rdata, "strings", []))
            observed.append(txt)
            if expected in txt:
                matched = True
    except Exception as exc:
        return {
            "verified": False,
            "domain": domain,
            "expected_record": f"_dristik-verify.{domain}",
            "reason": f"DNS TXT lookup failed ({type(exc).__name__}). Ensure the TXT record has propagated.",
        }

    if matched:
        now = datetime.now(timezone.utc).isoformat()
        with _connect() as conn:
            conn.execute(
                "UPDATE org_white_label_configs SET dns_verified_at = ?, updated_at = ? WHERE org_id = ?",
                (now, now, user.org_id),
            )
            conn.commit()
        return {"verified": True, "domain": domain, "verified_at": now}

    return {
        "verified": False,
        "domain": domain,
        "expected_record": f"_dristik-verify.{domain}",
        "observed_records": observed,
        "reason": "Expected verification token was not found in TXT records.",
    }
