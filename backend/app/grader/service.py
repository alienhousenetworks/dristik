"""Public grader orchestration: cache, visitor limits, platform budget and the live AI run.

Flow of ``start_grade``:
1. Normalise and SSRF-check the domain (``run_public_grade`` refuses private hosts).
2. Count one grade against the visitor's daily limit.
3. Reuse a fresh stored grade for the same domain and topic, or run the homepage checks.
4. For the live AI part, in order: reuse a measured result younger than the AI cache window; join
   a run already in progress; or, if the visitor's daily AI limit and the platform's daily budget
   both allow it, reserve the probes and queue a background run. Otherwise the AI part carries an
   explicit status (NOT_CONFIGURED, NOT_MEASURED, BUDGET_EXCEEDED) and a reason.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import timedelta
from typing import Any, Dict, Optional, Tuple

from app.grader import live_ai
from app.grader.store import AI_TERMINAL, get_store, parse, utcnow
from app.grader.topic import InvalidTopic, build_prompts, infer_topic, validate_topic

logger = logging.getLogger(__name__)

TECHNICAL_FRESH = timedelta(hours=1)
AI_FRESH = timedelta(days=7)
REFRESH_MIN_AGE = timedelta(hours=24)
RUN_STALE_AFTER = timedelta(minutes=10)


class GraderQuotaExceeded(Exception):
    pass


def client_hash(client_key: str) -> str:
    """HMAC of the network address so raw addresses are never stored."""
    from app.core.config import settings

    secret = str(getattr(settings, "AUTH_SECRET", "") or "grader").encode()
    return hmac.new(secret, (client_key or "unknown").encode(), hashlib.sha256).hexdigest()[:32]


def _settings():
    from app.core.config import settings

    return settings


def public_view(grade: Dict[str, Any]) -> Dict[str, Any]:
    """What the API returns. Internal bookkeeping (reservations, costs) stays private."""
    status = grade["ai_status"]
    if status in ("QUEUED", "RUNNING"):
        started = parse(grade.get("ai_started_at") or grade.get("created_at"))
        if started and utcnow() - started > RUN_STALE_AFTER:
            status = "FAILED"
            grade = {**grade, "ai_reason": "The AI check was interrupted. Run the grader again."}
    ai = grade.get("ai") or {}
    return {
        "grade_id": grade["grade_id"],
        "domain": grade["domain"],
        "created_at": grade["created_at"],
        "expires_at": grade["expires_at"],
        "share_path": f"/grader/r/{grade['grade_id']}",
        "technical": grade["technical"],
        "live_ai": {
            "status": status,
            "reason": grade.get("ai_reason"),
            "topic": grade.get("topic"),
            "topic_source": grade.get("topic_source"),
            "prompts": ai.get("prompts") or [],
            "engines": ai.get("engines") or [],
            "finished_at": grade.get("ai_finished_at"),
            "reused_from": grade.get("ai_reused_from"),
            "result": {k: v for k, v in (ai.get("result") or {}).items() if k not in ("spent_usd",)} or None,
            "poll": status in ("QUEUED", "RUNNING"),
        },
    }


async def _technical(domain: str) -> Dict[str, Any]:
    from app.orchestration.public_grader import run_public_grade

    result = await run_public_grade(domain)
    data = result.model_dump(mode="json")
    data["share_path"] = None  # replaced by the grade's own share link
    return data


def _plan_ai(domain: str, technical: Dict[str, Any], topic_in: Optional[str], visitor: str
             ) -> Tuple[str, Optional[str], Optional[str], Optional[str], Dict[str, Any], int, Optional[str]]:
    """Decide the AI part: (status, reason, topic, topic_source, ai_payload, reserved_probes, reused_from)."""
    s = _settings()
    store = get_store()
    if topic_in:
        topic, source = topic_in, "visitor"
    else:
        topic, source = infer_topic(technical.get("title_text"), technical.get("description_text"), domain)
    if not s.PUBLIC_GRADER_AI_ENABLED:
        return "NOT_CONFIGURED", "The live AI check is switched off on this server.", topic, source, {}, 0, None
    if not topic:
        return ("NOT_MEASURED", "No category could be read from the homepage title or description without the "
                "brand name. Enter a topic to run the AI check.", None, None, {}, 0, None)

    reuse = store.latest_ai_for(domain, topic, AI_FRESH)
    if reuse:
        return "MEASURED", None, topic, source, reuse["ai"] or {}, 0, reuse["grade_id"]
    running = store.running_ai_for(domain, topic, RUN_STALE_AFTER)
    if running:
        return ("QUEUED", f"Joined a check already running for this domain ({running['grade_id']}).", topic, source,
                running.get("ai") or {}, 0, running["grade_id"])

    engines = live_ai.configured_engines(s.PUBLIC_GRADER_AI_MAX_ENGINES)
    if not engines:
        return "NOT_CONFIGURED", "No AI answer engine is configured on this server.", topic, source, {}, 0, None
    prompts = build_prompts(topic, s.PUBLIC_GRADER_AI_PROMPTS)
    payload = {"prompts": prompts, "engines": engines}
    if not store.take_client(visitor, kind="ai_grades", limit=s.PUBLIC_GRADER_AI_PER_CLIENT_DAILY):
        return ("BUDGET_EXCEEDED", f"The free live AI check is limited to {s.PUBLIC_GRADER_AI_PER_CLIENT_DAILY} "
                "domains per day from one network. Sign up to run it without this limit.", topic, source, payload, 0, None)
    probes = len(prompts) * len(engines)
    if not store.reserve_probes(probes, max_probes=s.PUBLIC_GRADER_AI_DAILY_PROBES,
                                max_usd=s.PUBLIC_GRADER_AI_DAILY_BUDGET_USD):
        store.give_back_client(visitor, kind="ai_grades")
        return ("BUDGET_EXCEEDED", "Today's budget for free live AI checks is used up. It resets at 00:00 UTC.",
                topic, source, payload, 0, None)
    return "QUEUED", None, topic, source, payload, probes, None


async def start_grade(raw_domain: str, client_key: str, *, topic: Optional[str] = None,
                      refresh: bool = False) -> Tuple[Dict[str, Any], bool]:
    """Returns ``(public view, needs_background_run)``."""
    from app.orchestration.public_grader import normalize_public_domain

    s = _settings()
    fetch_host = normalize_public_domain(raw_domain)
    domain = fetch_host.removeprefix("www.")  # one cache, one limit and one brand per site
    clean_topic = validate_topic(topic, domain) if topic and topic.strip() else None
    store = get_store()
    visitor = client_hash(client_key)
    if not store.take_client(visitor, kind="grades", limit=s.PUBLIC_GRADER_PER_CLIENT_DAILY):
        raise GraderQuotaExceeded(f"The public grader is limited to {s.PUBLIC_GRADER_PER_CLIENT_DAILY} checks per "
                                  "day from one network. Sign up for unlimited audits.")

    latest = store.latest_for(domain, clean_topic)
    if latest:
        age = utcnow() - (parse(latest["created_at"]) or utcnow())
        ai_ok = latest["ai_status"] not in ("FAILED",) or age < TECHNICAL_FRESH
        if (age < TECHNICAL_FRESH and ai_ok and not refresh) or (refresh and age < REFRESH_MIN_AGE and ai_ok):
            view = public_view(latest)
            view["cached"] = True
            if refresh and age < REFRESH_MIN_AGE:
                view["refresh_note"] = "A domain can be re-checked once every 24 hours; showing the latest result."
            return view, False

    if secrets.randbelow(50) == 0:
        store.purge_expired()  # expired shared results and old visitor counters
    technical = await _technical(fetch_host)
    technical["domain"] = domain
    status, reason, topic_v, source, payload, reserved, reused = _plan_ai(domain, technical, clean_topic, visitor)
    grade = store.create_grade(
        domain=domain, topic=topic_v, topic_source=source, technical=technical, ai_status=status, ai_reason=reason,
        ai=payload or None, reserved_probes=reserved, reused_from=reused, ttl_days=s.PUBLIC_GRADER_RESULT_TTL_DAYS,
    )
    view = public_view(grade)
    view["cached"] = False
    return view, status == "QUEUED" and reserved > 0


def run_ai(grade_id: str, *, evaluate=None) -> None:
    """Background job: run the reserved probes for one grade and settle the budget."""
    s = _settings()
    store = get_store()
    grade = store.get_grade(grade_id)
    if not grade or grade["ai_status"] != "QUEUED":
        return
    payload = grade.get("ai") or {}
    prompts, engines = payload.get("prompts") or [], payload.get("engines") or []
    reserved = int(grade.get("ai_reserved_probes") or 0)
    store.mark_ai(grade_id, "RUNNING")
    used, spent = 0, 0.0
    try:
        run = live_ai.run_probes(grade["domain"], prompts, engines,
                                 budget_usd=s.PUBLIC_GRADER_AI_PER_GRADE_BUDGET_USD, evaluate=evaluate)
        used, spent = run["dispatched"], run["spent_usd"]
        result = live_ai.summarise(grade["domain"], run, engines)
        status = result["status"]
        reason = None if status == "MEASURED" else "No engine returned a live answer for these prompts."
        store.mark_ai(grade_id, status, reason=reason, ai={**payload, "result": result}, cost_usd=spent)
    except Exception:
        logger.exception("Grader AI run failed grade=%s", grade_id)
        store.mark_ai(grade_id, "FAILED", reason="The live AI check failed. Run the grader again later.")
    finally:
        store.settle_probes(reserved=reserved, used=used, cost_usd=spent)


def get_grade(grade_id: str) -> Optional[Dict[str, Any]]:
    grade = get_store().get_grade(grade_id)
    if not grade:
        return None
    if grade["ai_status"] == "QUEUED" and grade.get("ai_reused_from"):
        # Joined another run: report that run's progress and result.
        source = get_store().get_grade(grade["ai_reused_from"])
        if source and source["ai_status"] in AI_TERMINAL:
            get_store().mark_ai(grade_id, source["ai_status"], reason=source.get("ai_reason"), ai=source.get("ai"))
            grade = get_store().get_grade(grade_id) or grade
        elif source:
            grade = {**grade, "ai_status": source["ai_status"], "ai_started_at": source.get("ai_started_at")}
    return public_view(grade)


__all__ = ["GraderQuotaExceeded", "InvalidTopic", "client_hash", "get_grade", "run_ai", "start_grade"]
