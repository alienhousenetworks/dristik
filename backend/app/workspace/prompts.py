"""Persistent Project-Scoped Prompt Tracking & Interactive Prompt Test Lab.

Stores tracked prompts and immutable prompt execution observations per
``(org_id, project_id)`` so teams can test any buyer question across live
configured AI engines side-by-side and inspect verbatim answers & citations.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.workspace.db_schema import ensure_schema
from app.workspace.store import get_registry


_SCHEMA = """
CREATE TABLE IF NOT EXISTS project_prompts (
    prompt_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    prompt_text TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'commercial',
    intent TEXT NOT NULL DEFAULT 'commercial_investigation',
    market TEXT NOT NULL DEFAULT 'US',
    language TEXT NOT NULL DEFAULT 'en',
    tracking_frequency TEXT NOT NULL DEFAULT 'weekly',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_proj_prompts ON project_prompts(org_id, project_id, created_at DESC);
CREATE TABLE IF NOT EXISTS project_prompt_runs (
    run_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    prompt_id TEXT,
    prompt_text TEXT NOT NULL,
    engine_id TEXT NOT NULL,
    engine_name TEXT NOT NULL,
    testing_mode TEXT NOT NULL,
    is_live INTEGER NOT NULL,
    raw_content TEXT NOT NULL,
    brand_mentioned INTEGER NOT NULL,
    brand_cited INTEGER NOT NULL,
    cited_urls_json TEXT NOT NULL,
    competitors_mentioned_json TEXT NOT NULL,
    latency_ms REAL,
    error TEXT,
    observed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_proj_prompt_runs ON project_prompt_runs(org_id, project_id, observed_at DESC);
"""


def _db() -> sqlite3.Connection:
    path = get_registry().db_path
    conn = db_connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    ensure_schema(conn, path, "prompt_lab", _SCHEMA)
    return conn


def list_prompts(org_id: str, project_id: str) -> List[Dict[str, Any]]:
    conn = _db()
    try:
        rows = conn.execute(
            "SELECT * FROM project_prompts WHERE org_id = ? AND project_id = ? AND is_active = 1 ORDER BY created_at DESC",
            (org_id, project_id),
        ).fetchall()
        out = []
        for r in rows:
            latest = conn.execute(
                "SELECT engine_id, brand_mentioned, brand_cited, observed_at FROM project_prompt_runs "
                "WHERE org_id = ? AND project_id = ? AND prompt_id = ? ORDER BY observed_at DESC LIMIT 10",
                (org_id, project_id, r["prompt_id"]),
            ).fetchall()
            out.append({
                "prompt_id": r["prompt_id"],
                "prompt_text": r["prompt_text"],
                "category": r["category"],
                "intent": r["intent"],
                "market": r["market"],
                "language": r["language"],
                "tracking_frequency": r["tracking_frequency"],
                "created_at": r["created_at"],
                "latest_runs": [dict(x) for x in latest],
            })
        return out
    finally:
        conn.close()


def add_prompt(
    org_id: str,
    project_id: str,
    prompt_text: str,
    *,
    category: str = "commercial",
    intent: str = "commercial_investigation",
    market: str = "US",
    language: str = "en",
    tracking_frequency: str = "weekly",
) -> Dict[str, Any]:
    text = (prompt_text or "").strip()
    if len(text) < 4:
        raise ValueError("Prompt must be at least 4 characters.")
    pid = f"prm_{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc).isoformat()
    conn = _db()
    try:
        conn.execute(
            "INSERT INTO project_prompts (prompt_id, org_id, project_id, prompt_text, category, intent, market, language, tracking_frequency, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (pid, org_id, project_id, text[:500], category, intent, market.upper(), language.lower(), tracking_frequency, now),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "prompt_id": pid, "prompt_text": text[:500], "category": category, "intent": intent,
        "market": market.upper(), "language": language.lower(), "tracking_frequency": tracking_frequency, "created_at": now,
    }


def delete_prompt(org_id: str, project_id: str, prompt_id: str) -> bool:
    conn = _db()
    try:
        cur = conn.execute(
            "UPDATE project_prompts SET is_active = 0 WHERE org_id = ? AND project_id = ? AND prompt_id = ?",
            (org_id, project_id, prompt_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def list_runs(org_id: str, project_id: str, prompt_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
    conn = _db()
    try:
        if prompt_id:
            rows = conn.execute(
                "SELECT * FROM project_prompt_runs WHERE org_id = ? AND project_id = ? AND prompt_id = ? ORDER BY observed_at DESC LIMIT ?",
                (org_id, project_id, prompt_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM project_prompt_runs WHERE org_id = ? AND project_id = ? ORDER BY observed_at DESC LIMIT ?",
                (org_id, project_id, limit),
            ).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        out.append({
            "run_id": r["run_id"],
            "prompt_id": r["prompt_id"],
            "prompt_text": r["prompt_text"],
            "engine_id": r["engine_id"],
            "engine_name": r["engine_name"],
            "testing_mode": r["testing_mode"],
            "is_live": bool(r["is_live"]),
            "raw_content": r["raw_content"],
            "brand_mentioned": bool(r["brand_mentioned"]),
            "brand_cited": bool(r["brand_cited"]),
            "cited_urls": json.loads(r["cited_urls_json"] or "[]"),
            "competitors_mentioned": json.loads(r["competitors_mentioned_json"] or "[]"),
            "latency_ms": r["latency_ms"],
            "error": r["error"],
            "observed_at": r["observed_at"],
        })
    return out


async def run_prompt_test(
    org_id: str,
    project: Dict[str, Any],
    prompt_text: str,
    *,
    prompt_id: Optional[str] = None,
    engine_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Execute a live prompt across configured AI engines side-by-side and store observations."""
    from app.geo.adapters.registry import get_configured_adapters

    text = (prompt_text or "").strip()
    if len(text) < 4:
        raise ValueError("Prompt must be at least 4 characters.")

    adapters = get_configured_adapters(org_id=org_id)
    if engine_ids:
        wanted = {e.lower().strip() for e in engine_ids}
        adapters = [a for a in adapters if a.engine_id.lower() in wanted]

    if not adapters:
        return {
            "status": "NOT_CONFIGURED",
            "reason": "No live AI engine adapters are configured for this organization. Connect OpenAI, Gemini, Perplexity, Anthropic, or DataForSEO in Integrations.",
            "prompt_text": text,
            "results": [],
        }

    from app.domain.commercial import plan_limits

    adapters = adapters[:6]
    gate = await asyncio.to_thread(plan_limits.citation_allowance, org_id, len(adapters))  # same allowance as monitoring runs
    adapters = adapters[:gate["allowed"]]
    if not adapters:
        return {"status": "LIMIT_REACHED", "reason": gate["reason"], "prompt_text": text, "results": []}

    brand_terms = []
    brand = project.get("brand") or {}
    if brand.get("brand_name"):
        brand_terms.append(str(brand["brand_name"]).lower())
    for alias in brand.get("aliases") or []:
        if alias:
            brand_terms.append(str(alias).lower())
    primary_domain = str(project.get("primary_domain") or "").lower().removeprefix("www.")
    if primary_domain:
        brand_terms.append(primary_domain.split(".")[0])

    competitors = [
        (str(c.get("name") or c.get("hostname") or ""), str(c.get("hostname") or "").lower().removeprefix("www."))
        for c in (project.get("competitors") or [])
    ]

    async def _exec(adapter):
        from app.data_platform.ai_ledger import ai_context

        try:
            with ai_context(org_id, feature="ai_visibility", project_id=project.get("project_id")):
                return await asyncio.wait_for(adapter.execute_query(text), timeout=35.0)
        except Exception as exc:
            return {
                "engine_id": adapter.engine_id,
                "engine_name": getattr(adapter, "display_name", adapter.engine_id),
                "testing_mode": getattr(getattr(adapter, "testing_mode", None), "value", "API_MODEL_ONLY"),
                "is_live": False,
                "raw_content": "",
                "citations": [],
                "latency_ms": 0.0,
                "error": f"{type(exc).__name__}: {exc}",
            }

    responses = await asyncio.gather(*(_exec(a) for a in adapters))
    now = datetime.now(timezone.utc).isoformat()
    results: List[Dict[str, Any]] = []

    conn = _db()
    try:
        for resp in responses:
            if isinstance(resp, dict):
                eid, ename, tmode = resp["engine_id"], resp["engine_name"], resp["testing_mode"]
                is_live, content, citations = resp["is_live"], resp["raw_content"], resp["citations"]
                latency_ms, err = resp["latency_ms"], resp["error"]
            else:
                eid = resp.engine_id
                ename = resp.engine_name
                tmode = resp.testing_mode.value if hasattr(resp.testing_mode, "value") else str(resp.testing_mode)
                is_live = bool(resp.is_live)
                content = resp.raw_content or ""
                citations = list(resp.citations or [])
                latency_ms = resp.latency_ms
                err = resp.error

            lower = content.lower()
            mentioned = any(t and t in lower for t in brand_terms)
            cited = bool(primary_domain and any(primary_domain in u.lower() for u in citations))
            comp_hits = [
                name or host for name, host in competitors
                if (name and name.lower() in lower) or (host and host.split(".")[0] in lower)
            ]
            run_id = f"prun_{uuid.uuid4().hex[:12]}"
            conn.execute(
                "INSERT INTO project_prompt_runs (run_id, org_id, project_id, prompt_id, prompt_text, engine_id, engine_name, "
                "testing_mode, is_live, raw_content, brand_mentioned, brand_cited, cited_urls_json, competitors_mentioned_json, "
                "latency_ms, error, observed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id, org_id, project["project_id"], prompt_id, text, eid, ename, tmode,
                    1 if is_live else 0, content, 1 if mentioned else 0, 1 if cited else 0,
                    json.dumps(citations), json.dumps(comp_hits), latency_ms, err, now,
                ),
            )
            results.append({
                "run_id": run_id,
                "engine_id": eid,
                "engine_name": ename,
                "testing_mode": tmode,
                "is_live": is_live,
                "raw_content": content,
                "brand_mentioned": mentioned,
                "brand_cited": cited,
                "cited_urls": citations,
                "competitors_mentioned": comp_hits,
                "latency_ms": latency_ms,
                "error": err,
                "observed_at": now,
            })
        conn.commit()
    finally:
        conn.close()

    return {
        "status": "MEASURED" if any(r["is_live"] for r in results) else "FAILED",
        "prompt_text": text,
        "observed_at": now,
        "results": results,
    }
