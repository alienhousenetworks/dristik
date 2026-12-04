"""
Dristik Content & AEO Production Studio Pipeline.

Turns audited SEO/GEO/AEO gaps into a durable monthly production workflow:
  Opportunity Calendar -> Fact-Grounded Brief -> Answer-First Draft + JSON-LD Bundle
  -> Human Approval -> Paid CMS/GitHub Publish (15 credits) -> IndexNow Ping + Attribution.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from app.domain.commercial.execution_addons import execution_billing
from app.domain.enums import Category, PatchApprovalStatus, PatchOperation, PatchRiskLevel
from app.domain.models import RemediationPatch
from app.monitoring.outcome_scheduler import outcome_scheduler

CONTENT_PUBLISH_CREDITS = 15


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slugify(text: str) -> str:
    cleaned = "".join(ch.lower() if ch.isalnum() else "-" for ch in (text or "article"))
    parts = [p for p in cleaned.split("-") if p]
    return "-".join(parts)[:64] or "dristik-article"


class ContentStudioPipeline:
    """SQLite-backed Content & AEO Studio connecting briefs, drafts, JSON-LD, publishing, and IndexNow."""

    def __init__(self, database_path: Optional[str] = None):
        if database_path is None:
            from app.core.config import settings
            database_path = settings.AUTH_DATABASE_PATH
        self.database_path = str(database_path)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database_path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=15000")
        return db

    def _init_schema(self) -> None:
        with self._connect() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS content_studio_items (
                    item_id TEXT PRIMARY KEY,
                    analysis_id TEXT NOT NULL,
                    org_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    target_query TEXT NOT NULL,
                    target_url TEXT,
                    content_type TEXT NOT NULL DEFAULT 'article',
                    pillar TEXT NOT NULL DEFAULT 'AEO',
                    status TEXT NOT NULL DEFAULT 'BRIEF',
                    brief_json TEXT NOT NULL DEFAULT '{}',
                    draft_markdown TEXT,
                    schema_jsonld TEXT,
                    published_url TEXT,
                    published_via TEXT,
                    indexnow_status TEXT,
                    credits_charged INTEGER NOT NULL DEFAULT 0,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_content_studio_org_analysis ON content_studio_items(org_id, analysis_id)"
            )

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["brief"] = json.loads(item.pop("brief_json") or "{}")
        return item

    def create_item(
        self,
        *,
        analysis_id: str,
        org_id: str,
        title: str,
        target_query: str,
        target_url: Optional[str] = None,
        content_type: str = "article",
        pillar: str = "AEO",
        brief: Optional[Dict[str, Any]] = None,
        created_by: str = "system",
    ) -> Dict[str, Any]:
        item_id = f"cnt_{uuid.uuid4().hex[:10]}"
        now = _now()
        with self._connect() as db:
            db.execute(
                """INSERT INTO content_studio_items
                   (item_id, analysis_id, org_id, title, target_query, target_url, content_type,
                    pillar, status, brief_json, created_by, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'BRIEF', ?, ?, ?, ?)""",
                (
                    item_id,
                    analysis_id,
                    org_id,
                    title.strip(),
                    target_query.strip(),
                    target_url,
                    content_type,
                    pillar,
                    json.dumps(brief or {}, default=str),
                    created_by,
                    now,
                    now,
                ),
            )
            row = db.execute("SELECT * FROM content_studio_items WHERE item_id = ?", (item_id,)).fetchone()
        return self._row_to_dict(row)

    def get_item(self, item_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as db:
            row = db.execute("SELECT * FROM content_studio_items WHERE item_id = ?", (item_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def list_items(self, *, analysis_id: str, org_id: str) -> List[Dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM content_studio_items WHERE analysis_id = ? AND org_id = ? ORDER BY created_at DESC",
                (analysis_id, org_id),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def generate_calendar_from_findings(
        self,
        *,
        analysis_id: str,
        org_id: str,
        website_url: str,
        findings: List[Any],
        created_by: str,
        max_items: int = 6,
    ) -> List[Dict[str, Any]]:
        """Derive prioritized content briefs strictly from real audited SEO/GEO/AEO findings."""
        existing = self.list_items(analysis_id=analysis_id, org_id=org_id)
        existing_titles = {i["title"].lower() for i in existing}
        created: List[Dict[str, Any]] = []

        for f in findings:
            if len(created) >= max_items:
                break
            title = str(getattr(f, "title", "") or (f.get("title") if isinstance(f, dict) else "")).strip()
            rec = str(getattr(f, "recommendation", "") or (f.get("recommendation") if isinstance(f, dict) else "")).strip()
            cat = str(getattr(getattr(f, "category", ""), "value", getattr(f, "category", "")) or (f.get("category") if isinstance(f, dict) else "AEO"))
            if not title:
                continue
            brief_title = f"Answer Guide: {title}"
            if brief_title.lower() in existing_titles:
                continue
            existing_titles.add(brief_title.lower())
            slug = _slugify(title)
            base = (website_url or "https://example.com").rstrip("/")
            item = self.create_item(
                analysis_id=analysis_id,
                org_id=org_id,
                title=brief_title,
                target_query=title,
                target_url=f"{base}/{slug}/",
                content_type="faq_hub" if "faq" in title.lower() or "question" in title.lower() else "article",
                pillar="AEO" if "aeo" in cat.lower() or "answer" in title.lower() else "SEO",
                brief={
                    "source_finding_id": getattr(f, "finding_id", None) or (f.get("finding_id") if isinstance(f, dict) else None),
                    "recommendation": rec,
                    "required_schema": ["Article", "FAQPage"],
                    "zero_fabrication_rule": "Include only verified product/entity facts; do not invent statistics or reviews.",
                },
                created_by=created_by,
            )
            created.append(item)
        return created

    def build_draft_and_schema(
        self,
        item_id: str,
        *,
        custom_markdown: Optional[str] = None,
        faq_pairs: Optional[List[Dict[str, str]]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Generate an answer-first Markdown draft + valid Article/FAQPage JSON-LD bundle."""
        item = self.get_item(item_id)
        if not item:
            return None

        title = item["title"]
        query = item["target_query"]
        rec = (item.get("brief") or {}).get("recommendation") or "Provide a direct, factual, citation-ready explanation."
        faqs = faq_pairs or [
            {
                "question": f"What should buyers know about {query}?",
                "answer": rec,
            }
        ]

        draft_md = custom_markdown or "\n".join(
            [
                f"# {title}",
                "",
                "## Direct Answer",
                rec,
                "",
                "## Key Verification Checklist",
                f"- Address `{query}` with clear, structured entity definitions.",
                "- Link directly to supporting documentation, pricing, and technical specs.",
                "",
                "## Frequently Asked Questions",
                *[f"### {qa['question']}\n{qa['answer']}\n" for qa in faqs],
            ]
        )

        schema_bundle = {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "Article",
                    "headline": title,
                    "url": item.get("target_url") or "",
                    "dateModified": _now(),
                },
                {
                    "@type": "FAQPage",
                    "mainEntity": [
                        {
                            "@type": "Question",
                            "name": qa["question"],
                            "acceptedAnswer": {"@type": "Answer", "text": qa["answer"]},
                        }
                        for qa in faqs
                    ],
                },
            ],
        }
        schema_str = json.dumps(schema_bundle, indent=2)

        with self._connect() as db:
            db.execute(
                """UPDATE content_studio_items
                   SET draft_markdown = ?, schema_jsonld = ?, status = 'DRAFT_READY', updated_at = ?
                   WHERE item_id = ?""",
                (draft_md, schema_str, _now(), item_id),
            )
        return self.get_item(item_id)

    def approve_item(self, item_id: str) -> Optional[Dict[str, Any]]:
        item = self.get_item(item_id)
        if not item:
            return None
        with self._connect() as db:
            db.execute(
                "UPDATE content_studio_items SET status = 'APPROVED', updated_at = ? WHERE item_id = ?",
                (_now(), item_id),
            )
        return self.get_item(item_id)

    async def ping_indexnow(
        self,
        *,
        published_url: str,
        indexnow_key: Optional[str],
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> str:
        if not indexnow_key or not published_url or not published_url.startswith("http"):
            return "SKIPPED_NO_KEY"
        host = urlparse(published_url).netloc
        payload = {"host": host, "key": indexnow_key, "urlList": [published_url]}
        try:
            if http_client is not None:
                resp = await http_client.post("https://api.indexnow.org/indexnow", json=payload, timeout=10.0)
            else:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.post("https://api.indexnow.org/indexnow", json=payload)
            return "PINGED" if resp.status_code in (200, 202) else f"HTTP_{resp.status_code}"
        except Exception:
            return "PING_FAILED"

    async def publish_item(
        self,
        *,
        item_id: str,
        connector: Any,
        org_id: str,
        indexnow_key: Optional[str] = None,
        billing_guard: Any = None,
        scheduler: Any = None,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> Dict[str, Any]:
        """Charge 15 execution credits, publish draft+JSON-LD via connected CMS/GitHub, ping IndexNow, and schedule attribution."""
        item = self.get_item(item_id)
        if not item:
            return {"success": False, "code": "NOT_FOUND", "message": "Content item not found."}
        if item["status"] != "APPROVED":
            return {"success": False, "code": "NOT_APPROVED", "message": "Approve the draft before publishing."}

        billing = billing_guard or execution_billing
        sched = scheduler or outcome_scheduler
        debited, balance_after = billing.authorize_and_debit(
            org_id=org_id,
            credits=CONTENT_PUBLISH_CREDITS,
            reference_id=f"content:{item_id}",
            note=f"Publish Content Studio item {item['title'][:60]}",
            patch_count=1,
        )
        if not debited:
            return {
                "success": False,
                "code": "INSUFFICIENT_EXECUTION_CREDITS",
                "required_credits": CONTENT_PUBLISH_CREDITS,
                "credit_balance": balance_after,
                "message": f"Publishing requires {CONTENT_PUBLISH_CREDITS} credits (available: {balance_after}).",
            }

        combined_body = (item.get("draft_markdown") or "")
        if item.get("schema_jsonld"):
            combined_body += f'\n\n<script type="application/ld+json">\n{item["schema_jsonld"]}\n</script>'

        slug = _slugify(item["title"])
        patch = RemediationPatch(
            patch_id=f"pat_{item_id}",
            finding_id=str((item.get("brief") or {}).get("source_finding_id") or item_id),
            category=Category.CONTENT,
            title=item["title"],
            explanation=f"Content Studio publication for query: {item['target_query']}",
            operation=PatchOperation.INSERT_BODY,
            risk_level=PatchRiskLevel.HUMAN_APPROVAL,
            approval_status=PatchApprovalStatus.APPROVED,
            target_url=item.get("target_url"),
            target_file=f"content/{slug}.md",
            after_snippet=combined_body,
            metadata_payload={"org_id": org_id, "analysis_id": item["analysis_id"], "content_item_id": item_id},
        )

        res = await connector.apply_patch(patch)
        if not res.success:
            balance_after = billing.refund(
                org_id=org_id,
                credits=CONTENT_PUBLISH_CREDITS,
                reference_id=f"content:{item_id}",
                reason=res.message or "Publish failed",
            )
            return {
                "success": False,
                "code": "PUBLISH_FAILED",
                "credit_balance": balance_after,
                "credits_charged": 0,
                "message": res.message,
            }

        published_url = res.pr_url or res.target_resource or item.get("target_url") or ""
        provider_name = str(getattr(res.provider, "value", res.provider))
        indexnow_status = await self.ping_indexnow(
            published_url=published_url,
            indexnow_key=indexnow_key,
            http_client=http_client,
        )

        with self._connect() as db:
            db.execute(
                """UPDATE content_studio_items
                   SET status = 'PUBLISHED', published_url = ?, published_via = ?,
                       indexnow_status = ?, credits_charged = ?, updated_at = ?
                   WHERE item_id = ?""",
                (published_url, provider_name, indexnow_status, CONTENT_PUBLISH_CREDITS, _now(), item_id),
            )

        sched.schedule_for_deployment(
            deployment_id=f"dep_{item_id}",
            patch_id=patch.patch_id,
            analysis_id=item["analysis_id"],
            org_id=org_id,
            target_url=published_url,
        )
        return {
            "success": True,
            "item": self.get_item(item_id),
            "published_url": published_url,
            "indexnow_status": indexnow_status,
            "credits_charged": CONTENT_PUBLISH_CREDITS,
            "credit_balance": balance_after,
            "message": res.message,
        }


content_studio = ContentStudioPipeline()
