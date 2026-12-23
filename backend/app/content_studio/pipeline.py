"""
Dristik Content & AEO Production Studio Pipeline.

Turns audited SEO/GEO/AEO gaps into a durable monthly production workflow:
  Opportunity Calendar -> Fact-Grounded Brief -> Answer-First Draft + JSON-LD Bundle
  -> Human Approval -> Paid CMS/GitHub Publish (15 credits) -> IndexNow Ping + Attribution.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from app.domain.commercial.execution_addons import execution_billing
from app.domain.enums import Category, PatchApprovalStatus, PatchOperation, PatchRiskLevel
from app.domain.models import RemediationPatch
from app.monitoring.outcome_scheduler import outcome_scheduler

logger = logging.getLogger(__name__)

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
        db = db_connect(self.database_path, timeout=15)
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
                    project_id TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    target_query TEXT NOT NULL,
                    target_url TEXT,
                    content_type TEXT NOT NULL DEFAULT 'article',
                    pillar TEXT NOT NULL DEFAULT 'AEO',
                    status TEXT NOT NULL DEFAULT 'BRIEF',
                    brief_json TEXT NOT NULL DEFAULT '{}',
                    draft_markdown TEXT,
                    schema_jsonld TEXT,
                    lint_json TEXT NOT NULL DEFAULT '{}',
                    scheduled_for TEXT,
                    assignee TEXT,
                    published_url TEXT,
                    published_via TEXT,
                    indexnow_status TEXT,
                    credits_charged INTEGER NOT NULL DEFAULT 0,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            cols = {r["name"] for r in db.execute("PRAGMA table_info(content_studio_items)").fetchall()}
            for col_name, col_ddl in (
                ("project_id", "TEXT NOT NULL DEFAULT ''"),
                ("lint_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("scheduled_for", "TEXT"),
                ("assignee", "TEXT"),
            ):
                if col_name not in cols:
                    db.execute(f"ALTER TABLE content_studio_items ADD COLUMN {col_name} {col_ddl}")
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_content_studio_org_analysis ON content_studio_items(org_id, analysis_id)"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_content_studio_org_project ON content_studio_items(org_id, project_id)"
            )

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["brief"] = json.loads(item.pop("brief_json") or "{}")
        item["lint"] = json.loads(item.pop("lint_json", "{}") or "{}")
        return item

    @staticmethod
    def analyze_draft(markdown: str, target_query: str = "") -> Dict[str, Any]:
        """Deterministic SEO + AI Citability + Fabrication-Risk scoring (reuses geo.draft_linter)."""
        import re
        from app.geo.draft_linter import lint_draft

        text = (markdown or "").strip()
        words = re.findall(r"\b\w+\b", text)
        word_count = len(words)
        sentences = [s.strip() for s in re.split(r"[.!?]+", text) if s.strip()]
        avg_sentence_words = round(word_count / max(len(sentences), 1), 1)
        h1s = re.findall(r"^#\s+(.+)$", text, re.M)
        h2s = re.findall(r"^##\s+(.+)$", text, re.M)
        kw = (target_query or "").strip().lower()
        kw_hits = len(re.findall(re.escape(kw), text.lower())) if kw else 0
        first_100 = " ".join(words[:100]).lower()
        kw_in_intro = bool(kw and kw in first_100)
        has_faq = bool(re.search(r"frequently asked questions|##\s*faq", text, re.I))
        has_bullets = bool(re.search(r"^\s*[-*]\s+", text, re.M))

        lint_report = lint_draft(text)
        lint_issues = lint_report.get("issues", []) if isinstance(lint_report, dict) else getattr(lint_report, "issues", [])
        serialized_issues = [
            i if isinstance(i, dict) else {"rule": getattr(i, "rule", "lint"), "severity": getattr(i, "severity", "MEDIUM"), "message": getattr(i, "message", str(i))}
            for i in (lint_issues or [])
        ]

        checks = [
            ("word_count", word_count >= 300, "Body length ≥ 300 words"),
            ("h1_present", len(h1s) == 1, "Single H1 heading"),
            ("h2_structure", len(h2s) >= 2, "At least 2 H2 sections"),
            ("keyword_intro", kw_in_intro or not kw, "Target query in opening 100 words"),
            ("scannable_lists", has_bullets, "Structured bullet points for passage extraction"),
            ("faq_section", has_faq, "FAQ section for AEO/GEO citability"),
            ("readability", avg_sentence_words <= 24.0, "Average sentence length ≤ 24 words"),
            ("zero_fabrication", len(serialized_issues) == 0, "Zero draft-linter fabrication/placeholder risks"),
        ]
        score = round(sum(1 for _, ok, _ in checks if ok) / len(checks) * 100)
        return {
            "score": score,
            "word_count": word_count,
            "sentence_count": len(sentences),
            "avg_sentence_words": avg_sentence_words,
            "h1_count": len(h1s),
            "h2_count": len(h2s),
            "keyword_occurrences": kw_hits,
            "keyword_in_intro": kw_in_intro,
            "checks": [{"id": cid, "passed": ok, "label": lbl} for cid, ok, lbl in checks],
            "lint_issues": serialized_issues,
            "method": "Deterministic SEO + geo.draft_linter (no LLM opinion presented as ranking prediction)",
        }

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
        lint_str = json.dumps(self.analyze_draft(draft_md, query))

        with self._connect() as db:
            db.execute(
                """UPDATE content_studio_items
                   SET draft_markdown = ?, schema_jsonld = ?, lint_json = ?, status = 'DRAFT_READY', updated_at = ?
                   WHERE item_id = ?""",
                (draft_md, schema_str, lint_str, _now(), item_id),
            )
        return self.get_item(item_id)

    def update_schedule(
        self,
        item_id: str,
        *,
        scheduled_for: Optional[str] = None,
        assignee: Optional[str] = None,
        status: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        allowed_statuses = {"IDEA", "BRIEF", "DRAFT_READY", "REVIEW", "APPROVED", "SCHEDULED", "PUBLISHED", "REFRESH_REQUIRED"}
        item = self.get_item(item_id)
        if not item:
            return None
        next_status = status if status in allowed_statuses else item["status"]
        if next_status in ("APPROVED", "PUBLISHED") and next_status != item["status"]:
            # approval runs the brand-fact check and publishing charges credits; neither can be set by hand
            raise ValueError(f"Use {'approve' if next_status == 'APPROVED' else 'publish'} to set this status.")
        with self._connect() as db:
            db.execute(
                "UPDATE content_studio_items SET scheduled_for = COALESCE(?, scheduled_for), "
                "assignee = COALESCE(?, assignee), status = ?, updated_at = ? WHERE item_id = ?",
                (scheduled_for, assignee, next_status, _now(), item_id),
            )
        return self.get_item(item_id)

    def repurpose_item(self, item_id: str, formats: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
        """Deterministically transform a Content Studio article into multi-channel drafts with source provenance."""
        item = self.get_item(item_id)
        if not item:
            return None
        wanted = set(formats or ["linkedin", "newsletter", "gbp_post", "youtube_script", "faq_jsonld"])
        title = item["title"]
        query = item["target_query"]
        url = item.get("target_url") or ""
        md = item.get("draft_markdown") or ""
        paragraphs = [p.strip() for p in md.split("\n\n") if p.strip() and not p.strip().startswith("#")]
        summary = paragraphs[0][:320] if paragraphs else f"Evidence-backed guide covering {query}."
        bullets = [ln.strip() for ln in md.splitlines() if ln.strip().startswith(("-", "*"))][:5]

        assets: Dict[str, Any] = {}
        if "linkedin" in wanted:
            assets["linkedin"] = {
                "format": "linkedin_post",
                "content": "\n\n".join([
                    f"{title}",
                    summary,
                    "\n".join(bullets) if bullets else f"Key focus: {query}",
                    f"Full breakdown: {url}" if url else "",
                ]).strip(),
            }
        if "newsletter" in wanted:
            assets["newsletter"] = {
                "format": "newsletter_section",
                "subject": f"Playbook: {title}",
                "body": f"{summary}\n\nKey takeaways:\n" + ("\n".join(bullets) if bullets else f"- {query}"),
            }
        if "gbp_post" in wanted:
            assets["gbp_post"] = {
                "format": "google_business_profile_post",
                "content": f"{title}: {summary}"[:1450],
                "cta_url": url,
            }
        if "youtube_script" in wanted:
            assets["youtube_script"] = {
                "format": "youtube_outline",
                "title": title[:100],
                "chapters": [
                    {"timestamp": "00:00", "topic": f"Hook: Why {query} matters"},
                    {"timestamp": "00:30", "topic": "Direct answer & evidence"},
                    {"timestamp": "02:00", "topic": "Step-by-step checklist"},
                    {"timestamp": "04:00", "topic": "FAQ & next steps"},
                ],
            }
        if "faq_jsonld" in wanted:
            assets["faq_jsonld"] = {
                "format": "faq_jsonld",
                "schema": item.get("schema_jsonld") or "{}",
            }
        return {
            "source_item_id": item_id,
            "source_title": title,
            "source_url": url,
            "assets": assets,
        }

    def record_fact_override(self, item_id: str, conflicts: List[Dict[str, Any]], actor: str, note: str) -> None:
        """Keep an explicit, attributed record when a draft is approved despite brand-fact conflicts."""
        item = self.get_item(item_id)
        if not item:
            return
        brief = dict(item.get("brief") or {})
        brief.setdefault("fact_overrides", []).append({
            "at": _now(), "by": actor, "note": note[:500],
            "conflicts": [{k: c.get(k) for k in ("statement", "status", "explanation", "claim_ids")} for c in conflicts][:20]})
        with self._connect() as db:
            db.execute("UPDATE content_studio_items SET brief_json = ?, updated_at = ? WHERE item_id = ?",
                       (json.dumps(brief, default=str), _now(), item_id))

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
        from app.workspace import run_lease

        lease = run_lease.acquire(f"content_publish:{item_id}")  # a second click must not post and charge twice
        if lease is None:
            return {"success": False, "code": "ALREADY_PUBLISHING", "message": "This item is already being published."}
        try:
            return await self._publish_item(item_id, connector, org_id, indexnow_key, billing_guard, scheduler, http_client)
        finally:
            lease.release()

    async def _publish_item(self, item_id: str, connector: Any, org_id: str, indexnow_key: Optional[str], billing_guard: Any,
                            scheduler: Any, http_client: Optional[httpx.AsyncClient]) -> Dict[str, Any]:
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
            target_url=item.get("target_url") or "",
            target_file=f"content/{slug}.md",
            after_snippet=combined_body,
            metadata_payload={"org_id": org_id, "analysis_id": item["analysis_id"], "content_item_id": item_id},
        )

        try:
            res = await connector.apply_patch(patch)
        except Exception as exc:
            logger.warning("Publishing %s failed", item_id, exc_info=True)
            res = SimpleNamespace(success=False, message=f"Publishing failed ({type(exc).__name__}).")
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
