"""One enterprise SEO assessment per sealed report.

The assessment calls live AI specialists. Rebuilding it on every read charged the customer again for each page view and
returned different findings each time, so a finding shown in a list could be missing from the next request.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.data_platform.ai_ledger import ai_context
from app.db.compat import connect as db_connect
from app.db.seo_orchestrator_schema import default_seo_db_path
from app.seo.enterprise.ai_runtime import default_ai_runner, resolve_live_ai_runner
from app.seo.enterprise.assess import build_enterprise_seo

logger = logging.getLogger(__name__)

_DDL = """
CREATE TABLE IF NOT EXISTS seo_enterprise_assessments (
    analysis_id TEXT NOT NULL,
    org_id TEXT NOT NULL,
    report_version TEXT NOT NULL,
    assessment_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (analysis_id, org_id)
)
"""

# After a run in which no model answered (budget used up, provider down), serve the deterministic assessment for a while
# instead of waiting on the provider for every request.
_AI_RETRY_SECONDS = 600
_MAX_RETRY_ENTRIES = 512
_ai_retry_after: Dict[str, float] = {}
_LOCKS = tuple(threading.Lock() for _ in range(32))


def _report_version(report: Any) -> str:
    raw = "|".join(str(v) for v in (
        getattr(report, "report_id", ""),
        getattr(report, "generated_at", ""),
        len(getattr(report, "findings", None) or []),
    ))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _connect() -> Any:
    conn = db_connect(default_seo_db_path())
    conn.execute(_DDL)
    return conn


def _load(analysis_id: str, org_id: str, version: str) -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT assessment_json FROM seo_enterprise_assessments WHERE analysis_id = ? AND org_id = ? AND report_version = ?",
            (analysis_id, org_id, version),
        ).fetchone()
        conn.commit()
    finally:
        conn.close()
    return json.loads(row[0]) if row else None


def _save(analysis_id: str, org_id: str, version: str, assessment: Dict[str, Any]) -> None:
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO seo_enterprise_assessments (analysis_id, org_id, report_version, assessment_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (analysis_id, org_id) DO UPDATE SET
                report_version = excluded.report_version,
                assessment_json = excluded.assessment_json,
                created_at = excluded.created_at
            """,
            (analysis_id, org_id, version, json.dumps(assessment), datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
    finally:
        conn.close()


def get_enterprise_assessment(report: Any, *, analysis_id: str, org_id: str) -> Dict[str, Any]:
    """Return the stored assessment for this report version, building and storing it on first use."""
    version = _report_version(report)
    key = f"{org_id}:{analysis_id}:{version}"
    with _LOCKS[int(hashlib.sha256(key.encode("utf-8")).hexdigest(), 16) % len(_LOCKS)]:
        stored = _load(analysis_id, org_id, version)
        if stored is not None:
            return stored

        live = default_ai_runner if time.monotonic() < _ai_retry_after.get(key, 0.0) else resolve_live_ai_runner()
        answered = 0

        def runner(system_prompt: str, user_payload: str, timeout_seconds: int) -> Dict[str, Any]:
            nonlocal answered
            # Set here, not around the build: specialists may run in worker threads that do not inherit the context.
            with ai_context(org_id, feature="site_audit", execution_id=analysis_id):
                result = live(system_prompt, user_payload, timeout_seconds)
            answered += 1
            return result

        assessment = build_enterprise_seo(report, ai_runner=runner).model_dump(mode="json")
        if answered:
            _save(analysis_id, org_id, version, assessment)
            _ai_retry_after.pop(key, None)
        elif live is not default_ai_runner:
            if len(_ai_retry_after) >= _MAX_RETRY_ENTRIES:
                _ai_retry_after.clear()
            _ai_retry_after[key] = time.monotonic() + _AI_RETRY_SECONDS
        return assessment
