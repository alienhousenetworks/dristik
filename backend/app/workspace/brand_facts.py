"""Editable, Versioned Canonical Brand Fact Graph & AI Answer Fact Verifier.

Teams curate authoritative ground-truth brand facts (pricing, specs, compliance,
leadership, integrations, positioning) per project. Stored AI answers are verified
against these canonical facts to detect factual contradictions or omissions.
"""
from __future__ import annotations

import re
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.workspace.store import get_registry

FACT_CATEGORIES = ("pricing", "product", "compliance", "leadership", "positioning", "integrations", "other")


def _db() -> sqlite3.Connection:
    conn = db_connect(get_registry().db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS project_brand_facts (
            fact_id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            category TEXT NOT NULL,
            subject TEXT NOT NULL,
            claim TEXT NOT NULL,
            expected_value TEXT NOT NULL,
            disallowed_values TEXT NOT NULL DEFAULT '',
            source_url TEXT NOT NULL DEFAULT '',
            version INTEGER NOT NULL DEFAULT 1,
            updated_by TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_brand_facts ON project_brand_facts(org_id, project_id, category)")
    return conn


def list_facts(org_id: str, project_id: str) -> List[Dict[str, Any]]:
    conn = _db()
    try:
        rows = conn.execute(
            "SELECT * FROM project_brand_facts WHERE org_id = ? AND project_id = ? ORDER BY category, updated_at DESC",
            (org_id, project_id),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def upsert_fact(
    org_id: str,
    project_id: str,
    *,
    category: str,
    subject: str,
    claim: str,
    expected_value: str,
    disallowed_values: str = "",
    source_url: str = "",
    user_id: str = "",
    fact_id: Optional[str] = None,
) -> Dict[str, Any]:
    cat = category if category in FACT_CATEGORIES else "other"
    subj = (subject or "").strip()
    clm = (claim or "").strip()
    exp = (expected_value or "").strip()
    if not subj or not clm or not exp:
        raise ValueError("subject, claim, and expected_value are required.")

    now = datetime.now(timezone.utc).isoformat()
    conn = _db()
    try:
        if fact_id:
            existing = conn.execute(
                "SELECT version FROM project_brand_facts WHERE fact_id = ? AND org_id = ? AND project_id = ?",
                (fact_id, org_id, project_id),
            ).fetchone()
            if existing:
                new_ver = int(existing["version"]) + 1
                conn.execute(
                    "UPDATE project_brand_facts SET category=?, subject=?, claim=?, expected_value=?, "
                    "disallowed_values=?, source_url=?, version=?, updated_by=?, updated_at=? "
                    "WHERE fact_id=? AND org_id=? AND project_id=?",
                    (cat, subj[:120], clm[:500], exp[:240], disallowed_values[:500], source_url[:500],
                     new_ver, user_id, now, fact_id, org_id, project_id),
                )
                conn.commit()
                return {
                    "fact_id": fact_id, "category": cat, "subject": subj[:120], "claim": clm[:500],
                    "expected_value": exp[:240], "disallowed_values": disallowed_values[:500],
                    "source_url": source_url[:500], "version": new_ver, "updated_by": user_id, "updated_at": now,
                }
        fid = fact_id or f"fact_{uuid.uuid4().hex[:12]}"
        conn.execute(
            "INSERT INTO project_brand_facts (fact_id, org_id, project_id, category, subject, claim, expected_value, "
            "disallowed_values, source_url, version, updated_by, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (fid, org_id, project_id, cat, subj[:120], clm[:500], exp[:240], disallowed_values[:500],
             source_url[:500], user_id, now),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "fact_id": fid, "category": cat, "subject": subj[:120], "claim": clm[:500],
        "expected_value": exp[:240], "disallowed_values": disallowed_values[:500],
        "source_url": source_url[:500], "version": 1, "updated_by": user_id, "updated_at": now,
    }


def delete_fact(org_id: str, project_id: str, fact_id: str) -> bool:
    conn = _db()
    try:
        cur = conn.execute(
            "DELETE FROM project_brand_facts WHERE fact_id = ? AND org_id = ? AND project_id = ?",
            (fact_id, org_id, project_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def verify_answers_against_facts(
    org_id: str,
    project_id: str,
    answers: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Deterministically verify stored AI answers against the project's canonical brand facts."""
    facts = list_facts(org_id, project_id)
    if not facts:
        return {
            "status": "NOT_CONFIGURED",
            "reason": "Add canonical brand facts (pricing, specs, compliance, positioning) to verify AI answer accuracy.",
            "facts_count": 0,
            "answers_checked": len(answers),
            "results": [],
        }

    results: List[Dict[str, Any]] = []
    contradictions = 0
    verified = 0

    for fact in facts:
        subj_tokens = [t for t in re.findall(r"[a-z0-9]{3,}", fact["subject"].lower())]
        expected_lower = fact["expected_value"].lower()
        disallowed = [d.strip().lower() for d in (fact["disallowed_values"] or "").split(",") if d.strip()]

        matched_answers = []
        contradicting_answers = []
        for ans in answers:
            text = str(ans.get("raw_content") or ans.get("response") or "")
            lower = text.lower()
            if not lower:
                continue
            relevant = (fact["subject"].lower() in lower) or (
                len(subj_tokens) > 0 and sum(1 for t in subj_tokens if t in lower) >= max(1, len(subj_tokens) // 2)
            )
            if not relevant:
                continue
            if any(bad in lower for bad in disallowed):
                contradicting_answers.append({
                    "engine": ans.get("engine_name") or ans.get("engine_id"),
                    "prompt": ans.get("prompt_text") or ans.get("query"),
                    "snippet": text[:280],
                    "cited_urls": ans.get("cited_urls") or [],
                })
            elif expected_lower in lower:
                matched_answers.append({
                    "engine": ans.get("engine_name") or ans.get("engine_id"),
                    "prompt": ans.get("prompt_text") or ans.get("query"),
                    "snippet": text[:280],
                })

        if contradicting_answers:
            verdict = "CONTRADICTED"
            contradictions += 1
        elif matched_answers:
            verdict = "VERIFIED"
            verified += 1
        else:
            verdict = "UNMENTIONED"

        results.append({
            "fact_id": fact["fact_id"],
            "category": fact["category"],
            "subject": fact["subject"],
            "expected_value": fact["expected_value"],
            "source_url": fact["source_url"],
            "verdict": verdict,
            "verified_in_count": len(matched_answers),
            "contradicted_in_count": len(contradicting_answers),
            "contradictions": contradicting_answers[:5],
            "confirmations": matched_answers[:5],
        })

    return {
        "status": "MEASURED" if answers else "NOT_MEASURED",
        "reason": None if answers else "No AI answers observed yet. Run an audit or Prompt Lab test first.",
        "facts_count": len(facts),
        "answers_checked": len(answers),
        "summary": {"verified": verified, "contradicted": contradictions, "unmentioned": len(facts) - verified - contradictions},
        "results": results,
    }
