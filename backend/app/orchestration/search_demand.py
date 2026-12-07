"""Real-demand inputs for the audit, read from what the workspace already stores (no paid calls).

* ``search_console_questions``: the domain's own Search Console queries, used verbatim as buyer
  questions (question-form queries first, then the most-searched multi-word queries). Never rewritten.
* ``ai_search_surfaces``: Google AI Overviews and AI Mode results recorded by the project's
  Position Tracking / AI Mode checks. Bing Copilot has no data source in Dristik yet.

Each returns an explicit status: MEASURED, NOT_CONNECTED, NOT_CONFIGURED or NOT_AVAILABLE, with a
reason and how to enable it. Nothing is estimated when the source is missing.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

QUESTION_RE = re.compile(r"^(who|what|when|where|why|how|which|is|are|can|does|do|should|will|best|top|cost|price)\b|\?$", re.I)
GSC_CONNECT = "Connect Google Search Console in Integrations and select the property for this domain."


def _project(org_id: str, domain: str) -> Optional[Dict[str, Any]]:
    from app.workspace.store import get_registry

    try:
        return get_registry().find_project_for_host(org_id, domain)
    except Exception:
        return None


def search_console_questions(org_id: Optional[str], domain: str, *, limit: int = 12) -> Dict[str, Any]:
    if not org_id:
        return {"status": "NOT_CONNECTED", "reason": GSC_CONNECT, "questions": []}
    project = _project(org_id, domain)
    if not project:
        return {"status": "NOT_CONFIGURED", "questions": [],
                "reason": f"No project exists for {domain}. Create one, then connect Google Search Console."}
    try:
        from app.workspace import search_performance

        data = search_performance.build(org_id, project, period_days=28)
    except Exception as exc:
        logger.info("Search Console questions unavailable for %s: %s", domain, type(exc).__name__)
        return {"status": "FAILED", "reason": "Stored Search Console data could not be read.", "questions": []}
    src = (data.get("sources") or {}).get("google_search_console") or {}
    status = str(src.get("status") or "NOT_CONNECTED").upper()
    rows = (data.get("queries") or {}).get("rows") or []
    if status not in ("MEASURED", "STALE") or not rows:
        reason = src.get("reason") or (GSC_CONNECT if status == "NOT_CONNECTED" else "Search Console returned no queries for this period.")
        return {"status": status if status != "MEASURED" else "NO_QUERIES", "reason": reason, "questions": []}
    words = lambda q: len(str(q).split())  # noqa: E731
    asked = [r for r in rows if QUESTION_RE.search(str(r.get("query") or "").strip())]
    other = sorted((r for r in rows if r not in asked and words(r.get("query")) >= 3),
                   key=lambda r: -(r.get("impressions") or 0))
    picked = (sorted(asked, key=lambda r: -(r.get("impressions") or 0)) + other)[:limit]
    return {
        "status": "MEASURED",
        "reason": None,
        "period_days": 28,
        "questions": [{"question": str(r["query"]).strip(), "impressions": r.get("impressions"), "clicks": r.get("clicks"),
                       "position": r.get("position"), "question_form": r in asked} for r in picked],
        "queries_available": len(rows),
    }


def ai_search_surfaces(org_id: Optional[str], domain: str) -> Dict[str, Any]:
    """Status of buyer-facing AI search surfaces for the audit's GEO chapter."""
    not_connected = {
        "Google AI Overviews": {"status": "NOT_CONNECTED", "reason": "Track keywords in Position Tracking (DataForSEO) to record AI Overviews."},
        "Google AI Mode": {"status": "NOT_CONNECTED", "reason": "Run an AI Mode check on the AI Overviews & AI Mode page (DataForSEO)."},
        "Bing Copilot": {"status": "NOT_AVAILABLE", "reason": "Dristik has no Bing Copilot data source yet."},
    }
    project = _project(org_id, domain) if org_id else None
    if not project:
        return {"surfaces": not_connected, "source": None}
    try:
        from app.research import ai_search

        rep = ai_search.report(org_id, project, days=30)
    except Exception as exc:
        logger.info("AI search surfaces unavailable for %s: %s", domain, type(exc).__name__)
        return {"surfaces": not_connected, "source": None}
    out = dict(not_connected)
    if rep.get("status") == "OBSERVED":
        aio = (rep.get("ai_overviews") or {}).get("summary") or {}
        if aio.get("checked"):
            out["Google AI Overviews"] = {
                "status": "MEASURED", "reason": None, "checked": aio.get("checked"),
                "shown": aio.get("with_ai_overview"), "cited": aio.get("cited"),
                "presence_rate_pct": aio.get("presence_rate"), "citation_rate_pct": aio.get("citation_rate"),
                "top_cited_domains": [d for d in (rep.get("ai_overviews") or {}).get("top_cited_domains") or []][:8],
            }
        mode = (rep.get("ai_mode") or {}).get("summary") or {}
        if mode.get("checked"):
            out["Google AI Mode"] = {
                "status": "MEASURED", "reason": None, "checked": mode.get("checked"), "cited": mode.get("cited"),
                "citation_rate_pct": mode.get("citation_rate"),
            }
    return {"surfaces": out, "source": "Project Position Tracking and AI Mode checks (live Google SERP via DataForSEO)",
            "project_id": project["project_id"]}
