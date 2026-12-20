"""
Off-Page Authority, Digital PR & AI Citation Campaign Engine.

Turns read-only authority, mention, and AI citation-gap discoveries into an actionable
monthly agency campaign board:
  PROSPECT -> PITCH_READY -> OUTREACH_SENT -> LINK_OR_CITATION_EARNED -> VERIFIED
"""
from __future__ import annotations

import csv
import io
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

VALID_CAMPAIGN_TYPES = {"ai_citation_gap", "unlinked_mention", "backlink_gap", "gbp_directory", "entity_drift"}
VALID_CAMPAIGN_STATUSES = {
    "PROSPECT",
    "PITCH_READY",
    "OUTREACH_SENT",
    "FOLLOW_UP_DUE",
    "RESPONSE_RECEIVED",
    "LINK_OR_CITATION_EARNED",
    "VERIFIED",
    "REJECTED",
    "BOUNCED",
    "DO_NOT_CONTACT",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AuthorityCampaignEngine:
    """SQLite-backed off-page authority & AI citation outreach pipeline."""

    def __init__(self, database_path: Optional[str] = None):
        if database_path is None:
            from app.core.config import settings
            database_path = settings.AUTH_DATABASE_PATH
        self.database_path = str(database_path)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        db = db_connect(self.database_path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=15000")
        return db

    def _init_schema(self) -> None:
        with self._connect() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS authority_campaigns (
                    campaign_id TEXT PRIMARY KEY,
                    analysis_id TEXT NOT NULL,
                    org_id TEXT NOT NULL,
                    campaign_type TEXT NOT NULL,
                    target_domain TEXT NOT NULL,
                    target_url TEXT,
                    target_query TEXT,
                    authority_score REAL,
                    status TEXT NOT NULL DEFAULT 'PROSPECT',
                    pitch_subject TEXT,
                    pitch_body TEXT,
                    proof_url TEXT,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_auth_camp_org_analysis ON authority_campaigns(org_id, analysis_id)"
            )

    def create_target(
        self,
        *,
        analysis_id: str,
        org_id: str,
        campaign_type: str,
        target_domain: str,
        target_url: Optional[str] = None,
        target_query: Optional[str] = None,
        authority_score: Optional[float] = None,
        created_by: str = "system",
    ) -> Dict[str, Any]:
        ctype = campaign_type if campaign_type in VALID_CAMPAIGN_TYPES else "ai_citation_gap"
        cid = f"aut_{uuid.uuid4().hex[:10]}"
        now = _now()
        with self._connect() as db:
            db.execute(
                """INSERT INTO authority_campaigns
                   (campaign_id, analysis_id, org_id, campaign_type, target_domain, target_url,
                    target_query, authority_score, status, created_by, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'PROSPECT', ?, ?, ?)""",
                (
                    cid,
                    analysis_id,
                    org_id,
                    ctype,
                    target_domain.strip().lower(),
                    target_url,
                    target_query,
                    authority_score,
                    created_by,
                    now,
                    now,
                ),
            )
            row = db.execute("SELECT * FROM authority_campaigns WHERE campaign_id = ?", (cid,)).fetchone()
        return dict(row)

    def get_target(self, campaign_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as db:
            row = db.execute("SELECT * FROM authority_campaigns WHERE campaign_id = ?", (campaign_id,)).fetchone()
        return dict(row) if row else None

    def list_targets(self, *, analysis_id: str, org_id: str) -> List[Dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM authority_campaigns WHERE analysis_id = ? AND org_id = ? ORDER BY created_at DESC",
                (analysis_id, org_id),
            ).fetchall()
        return [dict(r) for r in rows]

    def seed_from_audit(
        self,
        *,
        analysis_id: str,
        org_id: str,
        website_url: str,
        findings: List[Any],
        cited_competitor_urls: Optional[List[str]] = None,
        created_by: str = "system",
    ) -> List[Dict[str, Any]]:
        """Extract concrete outreach targets from cited third-party domains and authority findings."""
        existing_domains = {t["target_domain"] for t in self.list_targets(analysis_id=analysis_id, org_id=org_id)}
        own_host = (urlparse(website_url).netloc or "").lower()
        created: List[Dict[str, Any]] = []

        for url in cited_competitor_urls or []:
            host = (urlparse(url).netloc or "").lower()
            if not host or host == own_host or host in existing_domains:
                continue
            existing_domains.add(host)
            created.append(
                self.create_target(
                    analysis_id=analysis_id,
                    org_id=org_id,
                    campaign_type="ai_citation_gap",
                    target_domain=host,
                    target_url=url,
                    target_query="Cited by AI search engines in category",
                    authority_score=None,
                    created_by=created_by,
                )
            )

        for f in findings:
            title = str(getattr(f, "title", "") or (f.get("title") if isinstance(f, dict) else "")).strip()
            cat = str(
                getattr(getattr(f, "category", ""), "value", getattr(f, "category", ""))
                or (f.get("category") if isinstance(f, dict) else "")
            ).upper()
            if any(k in cat for k in ("AUTHORITY", "GEO", "TRUST")) or any(
                k in title.lower() for k in ("citation", "backlink", "gbp", "directory", "mention", "entity")
            ):
                domain_key = "google-business-profile" if "gbp" in title.lower() else f"authority-gap-{len(created)+1}"
                if domain_key in existing_domains:
                    continue
                existing_domains.add(domain_key)
                ctype = "gbp_directory" if "gbp" in title.lower() or "directory" in title.lower() else "unlinked_mention"
                created.append(
                    self.create_target(
                        analysis_id=analysis_id,
                        org_id=org_id,
                        campaign_type=ctype,
                        target_domain=domain_key,
                        target_url=website_url,
                        target_query=title,
                        authority_score=None,
                        created_by=created_by,
                    )
                )
            if len(created) >= 10:
                break
        return created

    def seed_from_citation_gaps(
        self,
        *,
        org_id: str,
        project: Dict[str, Any],
        analysis_id: str,
        created_by: str,
    ) -> List[Dict[str, Any]]:
        """Seed authority prospects directly from real competitor-cited third-party AI domains."""
        from app.workspace import competitive

        comp_view = competitive.choice_share(org_id, project)
        cited_elsewhere = comp_view.get("cited_elsewhere") or []
        existing = {t["target_domain"].lower() for t in self.list_targets(analysis_id=analysis_id, org_id=org_id)}
        created: List[Dict[str, Any]] = []
        for entry in cited_elsewhere[:15]:
            dom = str(entry.get("hostname") or entry.get("domain") or "").lower().strip()
            if not dom or dom in existing:
                continue
            existing.add(dom)
            created.append(
                self.create_target(
                    analysis_id=analysis_id,
                    org_id=org_id,
                    campaign_type="ai_citation_gap",
                    target_domain=dom,
                    target_url=(entry.get("sample_urls") or [f"https://{dom}"])[0],
                    target_query=f"Cited in {entry.get('answers', 1)} AI answers where you were not",
                    authority_score=None,
                    created_by=created_by,
                )
            )
        return created

    def seed_from_entity_drift(
        self,
        *,
        org_id: str,
        analysis_id: str,
        discrepancies: List[Dict[str, Any]],
        created_by: str,
    ) -> List[Dict[str, Any]]:
        """Seed third-party entity consistency tasks from observed NAP/entity discrepancies."""
        existing = {t["target_domain"].lower() for t in self.list_targets(analysis_id=analysis_id, org_id=org_id)}
        created: List[Dict[str, Any]] = []
        for disc in discrepancies[:15]:
            dom = str(disc.get("domain") or disc.get("surface") or "").lower().strip()
            if not dom or dom in existing:
                continue
            existing.add(dom)
            created.append(
                self.create_target(
                    analysis_id=analysis_id,
                    org_id=org_id,
                    campaign_type="entity_drift",
                    target_domain=dom,
                    target_url=str(disc.get("url") or f"https://{dom}"),
                    target_query=str(disc.get("issue") or "Resolve third-party entity discrepancy"),
                    authority_score=None,
                    created_by=created_by,
                )
            )
        return created

    def send_pitch_email(self, campaign_id: str, *, recipient_email: str) -> Dict[str, Any]:
        """Approval-gated email dispatch reusing existing SMTP/Resend transport."""
        from app.reports.custom_reports import _send_email_via_configured_transport

        target = self.get_target(campaign_id)
        if not target:
            raise ValueError("Campaign target not found.")
        if target["status"] in ("DO_NOT_CONTACT", "BOUNCED"):
            raise ValueError(f"Cannot send outreach to target in status {target['status']}.")
        if not target.get("pitch_subject") or not target.get("pitch_body"):
            raise ValueError("Generate a pitch before sending outreach.")

        html_body = "<p>" + str(target["pitch_body"]).replace("\n\n", "</p><p>").replace("\n", "<br/>") + "</p>"
        ok, channel = _send_email_via_configured_transport([recipient_email.strip()], str(target["pitch_subject"]), html_body)
        if ok:
            self.advance_status(campaign_id, status="OUTREACH_SENT")
        return {"campaign_id": campaign_id, "sent": ok, "channel": channel, "recipient": recipient_email.strip()}

    def generate_pitch(
        self,
        campaign_id: str,
        *,
        brand_name: str,
        canonical_url: str,
    ) -> Optional[Dict[str, Any]]:
        target = self.get_target(campaign_id)
        if not target:
            return None
        ctype = target["campaign_type"]
        domain = target["target_domain"]
        query = target.get("target_query") or "your resource guide"

        if ctype == "unlinked_mention":
            subject = f"Quick link update for {brand_name} mention on {domain}"
            body = (
                f"Hi editorial team at {domain},\n\n"
                f"Thank you for referencing {brand_name} regarding '{query}'. "
                f"To help readers reach our verified documentation directly, could you link the mention to {canonical_url}?\n\n"
                f"Best regards,\n{brand_name} Team"
            )
        elif ctype == "gbp_directory":
            subject = f"Entity & NAP Consistency Checklist for {brand_name}"
            body = (
                f"Action checklist for {domain}:\n"
                f"1. Align official Name, Address, Phone, and primary website URL ({canonical_url}).\n"
                f"2. Publish updated service descriptions and Q&A addressing: {query}.\n"
                f"3. Record live directory/profile URL as proof_url once updated."
            )
        else:
            subject = f"Updated factual data & resource for {query} ({brand_name})"
            body = (
                f"Hi {domain} editorial team,\n\n"
                f"We noticed your page ({target.get('target_url') or domain}) is a primary reference for '{query}'. "
                f"We published a verified technical reference for {brand_name} at {canonical_url} that your readers may find helpful for comparison.\n\n"
                f"Happy to share concise specs or screenshots if useful.\n\nBest,\n{brand_name} Team"
            )

        with self._connect() as db:
            db.execute(
                """UPDATE authority_campaigns
                   SET pitch_subject = ?, pitch_body = ?, status = 'PITCH_READY', updated_at = ?
                   WHERE campaign_id = ?""",
                (subject, body, _now(), campaign_id),
            )
        return self.get_target(campaign_id)

    def advance_status(
        self,
        campaign_id: str,
        *,
        status: str,
        proof_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        norm = status.strip().upper()
        if norm not in VALID_CAMPAIGN_STATUSES:
            return {"success": False, "message": f"Invalid status '{status}'."}
        target = self.get_target(campaign_id)
        if not target:
            return {"success": False, "message": "Campaign target not found."}
        effective_proof = proof_url or target.get("proof_url")
        if norm == "VERIFIED" and not (effective_proof and str(effective_proof).startswith("http")):
            return {
                "success": False,
                "message": "A live http(s) proof_url is required to mark an off-page link or citation VERIFIED.",
            }
        with self._connect() as db:
            db.execute(
                "UPDATE authority_campaigns SET status = ?, proof_url = ?, updated_at = ? WHERE campaign_id = ?",
                (norm, effective_proof, _now(), campaign_id),
            )
        return {"success": True, "target": self.get_target(campaign_id)}

    def export_csv(self, *, analysis_id: str, org_id: str) -> str:
        items = self.list_targets(analysis_id=analysis_id, org_id=org_id)
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=["campaign_id", "campaign_type", "target_domain", "target_url", "target_query", "status", "proof_url"],
        )
        writer.writeheader()
        for item in items:
            writer.writerow({k: item.get(k, "") for k in writer.fieldnames})
        return buf.getvalue()


authority_campaign_engine = AuthorityCampaignEngine()
