"""Executes pitch analyses using the existing Dristik features, within the limits the job was planned with."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Set

from app.agency_pitch import engines, store
from app.agency_pitch.store import j, now

logger = logging.getLogger(__name__)
_BACKGROUND: Set[asyncio.Task] = set()  # the loop keeps only weak references to tasks
AUDIT_TIMEOUT = timedelta(hours=24)
TIERS = [("basic", 25), ("starter", 50), ("growth", 100), ("premium", 200), ("enterprise", 1000)]


def plan(p: Dict[str, Any], kind: str, pages: Optional[int]) -> Dict[str, Any]:
    q = p["quotas"]
    if kind == "ai_visibility":
        configured = engines.configured_ids(p["org_id"])
        live = [e for e in p["engines"] if e in configured]
        if not live:
            raise ValueError("None of the selected AI engines is configured on this platform; connect one in Integrations.")
        return {"prompts": len(p["prompts"]), "engines": live, "skipped_engines": [e for e in p["engines"] if e not in live],
                "answers": len(p["prompts"]) * len(live)}
    if kind in ("audit", "ai_readiness"):
        n = int(pages or q["max_pages"])
        if n < 1:
            raise ValueError("Request at least one page.")
        return {"pages": n}
    return {}


def _project(p: Dict[str, Any]) -> Dict[str, Any]:
    from app.workspace.store import get_registry

    return get_registry().get_project(p["org_id"], p["project_id"])


def _active(pitch_id: str) -> bool:
    r = store.one("SELECT status FROM ap_pitches WHERE pitch_id=?", (pitch_id,))
    return bool(r) and r["status"] in ("ACTIVE",)


def _cancelled(job_id: str) -> bool:
    """Read from the database: the cancel request may have reached another server."""
    r = store.one("SELECT status FROM ap_jobs WHERE job_id=?", (job_id,))
    return not r or r["status"] == "cancelled"


async def run(job_id: str, user: Any) -> None:
    from app.agency_pitch import service

    job = store.one("SELECT * FROM ap_jobs WHERE job_id=?", (job_id,))
    if not job:
        return
    p = store.one("SELECT * FROM ap_pitches WHERE pitch_id=?", (job["pitch_id"],))
    if not store.update("ap_jobs", "job_id", job_id, {"status": "running", "started_at": now()}, "status='queued'"):
        service.settle(job, pages=0, answers=0)  # cancelled before it started
        return
    job["answers_done"] = 0
    try:
        fn = {"ai_visibility": _ai_visibility, "audit": _audit, "ai_readiness": _readiness, "citation_opportunities": _citations}[job["capability"]]
        result, pages, answers, done = await fn(p, job, user)
    except asyncio.CancelledError:
        service.settle(job, pages=0, answers=job["answers_done"])
        raise
    except Exception as exc:  # noqa: BLE001 - a failed analysis is recorded, never raised into the event loop
        detail = getattr(exc, "detail", None) or str(exc)
        if isinstance(detail, dict):
            detail = detail.get("message") or str(detail)
        store.update("ap_jobs", "job_id", job_id, {"status": "failed", "error": str(detail)[:500], "finished_at": now()}, "status='running'")
        service.settle(job, pages=0, answers=job["answers_done"])
        store.event(p["org_id"], p["pitch_id"], "system", "job.failed", {"job_id": job_id, "error": str(detail)[:300]})
        return
    if done:
        service.settle(job, pages=pages, answers=answers)
        store.update("ap_jobs", "job_id", job_id, {"status": "succeeded", "result_json": j(result), "finished_at": now()}, "status='running'")
        store.event(p["org_id"], p["pitch_id"], "system", "job.succeeded", {"job_id": job_id, "kind": job["capability"]})
    else:  # audits finish asynchronously; the reservation stays until settle_audits sees the result
        store.update("ap_jobs", "job_id", job_id, {"result_json": j(result)}, "status='running'")


async def _ai_visibility(p: Dict[str, Any], job: Dict[str, Any], user: Any):
    from app.workspace import prompts as pr

    project = _project(p)
    plan_ = job["params"]
    existing = {x["prompt_text"].strip().lower(): x["prompt_id"] for x in pr.list_prompts(p["org_id"], p["project_id"])}
    answers = mentioned = cited = 0
    per_prompt = []
    for text in p["prompts"]:
        if not _active(p["pitch_id"]) or _cancelled(job["job_id"]):
            break
        pid = existing.get(text.lower())
        if not pid:
            pid = pr.add_prompt(p["org_id"], p["project_id"], text, market=(project.get("markets") or [{}])[0].get("country", "US"))["prompt_id"]
        res = await pr.run_prompt_test(p["org_id"], project, text, prompt_id=pid, engine_ids=plan_["engines"])
        live = [r for r in res.get("results") or [] if r.get("is_live")]
        answers += len(live)
        job["answers_done"] = answers  # paid for, whatever happens to the rest of the job
        mentioned += sum(1 for r in live if r["brand_mentioned"])
        cited += sum(1 for r in live if r["brand_cited"])
        per_prompt.append({"prompt": text, "answers": len(live), "mentioned": sum(1 for r in live if r["brand_mentioned"]),
                           "cited": sum(1 for r in live if r["brand_cited"]), "errors": [r["error"] for r in res.get("results") or [] if r.get("error")][:3]})
    if not answers:
        raise RuntimeError("No AI engine returned a live answer.")
    return ({"answers": answers, "mentioned": mentioned, "cited": cited, "prompts": per_prompt, "skipped_engines": plan_.get("skipped_engines", [])},
            0, answers, True)


async def _audit(p: Dict[str, Any], job: Dict[str, Any], user: Any):
    from fastapi import BackgroundTasks

    from app.api.routes.audits.analyses import start_analysis
    from app.domain.models import AnalysisRequest

    pages = job["params"]["pages"]
    tier = next(t for t, cap in TIERS if cap >= pages)
    req = AnalysisRequest(website_url=f"https://{p['website']}", max_crawl_pages=pages, audit_tier=tier, competitors=p["competitors"],
                          crawl_profile="standard", project_id=p["project_id"])
    bt = BackgroundTasks()
    run_ = await start_analysis(req, bt, user)
    aid = run_.analysis_id
    with store.conn() as c:
        row = c.execute("SELECT analysis_ids_json FROM ap_pitches WHERE pitch_id=?", (p["pitch_id"],)).fetchone()
        ids = json.loads(row["analysis_ids_json"] or "[]") + [aid]
        c.execute("UPDATE ap_pitches SET analysis_ids_json=? WHERE pitch_id=?", (j(ids), p["pitch_id"]))
    store.update("ap_jobs", "job_id", job["job_id"], {"params_json": j({**job["params"], "analysis_id": aid, "tier": tier})})
    if bt.tasks:
        task = asyncio.get_running_loop().create_task(bt())
        _BACKGROUND.add(task)
        task.add_done_callback(_BACKGROUND.discard)
    return {"analysis_id": aid, "tier": tier}, pages, 0, False


def settle_audits() -> int:
    from app.agency_pitch import service
    from app.workspace.connections import audits_for_hosts

    n = 0
    for job in store.select("SELECT * FROM ap_jobs WHERE capability='audit' AND status='running'"):
        aid = (job["params"] or {}).get("analysis_id")
        p = store.one("SELECT * FROM ap_pitches WHERE pitch_id=?", (job["pitch_id"],))
        if not aid or not p:
            continue
        row = next((a for a in audits_for_hosts(p["org_id"], [p["website"]], limit=20) if a["analysis_id"] == aid), None)
        status = str((row or {}).get("status") or "").lower()
        started = datetime.fromisoformat(job["started_at"] or job["created_at"])
        if status == "completed":
            pages = int(row.get("page_count") or job["pages"])
            service.settle(job, pages=min(pages, job["pages"]), answers=0)
            store.update("ap_jobs", "job_id", job["job_id"], {"status": "succeeded", "finished_at": now(), "result_json": j({
                "analysis_id": aid, "scores": {k: row.get(k) for k in ("score_overall", "score_human", "score_google", "score_ai_readiness", "score_ai_visibility")},
                "page_count": row.get("page_count")})})
            n += 1
        elif status in ("failed", "cancelled", "stopped", "error") or datetime.now(timezone.utc) - started > AUDIT_TIMEOUT:
            service.settle(job, pages=0, answers=0)
            store.update("ap_jobs", "job_id", job["job_id"], {"status": "failed", "finished_at": now(),
                                                               "error": f"The audit {status or 'timed out'}."})
            n += 1
    return n


async def _readiness(p: Dict[str, Any], job: Dict[str, Any], user: Any):
    from app.readiness import service as rs
    from app.readiness import store as rd
    from app.workspace.pr_prospects import _latest_analysis

    project = _project(p)
    pages = job["params"]["pages"]
    actor = getattr(user, "email", None) or "pitch"
    if _latest_analysis(p["org_id"], project):
        batch = await rs.start_bulk(p["org_id"], project, actor, source="crawl", limit=pages, trigger="pitch")
    else:
        batch = await rs.start_bulk(p["org_id"], project, actor, source="live", urls=[f"https://{p['website']}/"], limit=1, trigger="pitch")
    bid = batch["batch_id"]
    for _ in range(2400):  # up to two hours
        b = rd.get_batch(p["org_id"], p["project_id"], bid)
        if b["status"] not in ("running", "queued"):
            break
        if not _active(p["pitch_id"]) or _cancelled(job["job_id"]):
            raise RuntimeError("The analysis was cancelled or the pitch workspace is no longer active.")
        await asyncio.sleep(3)
    summary = rs.batch_summary(p["org_id"], p["project_id"], bid)
    return {"batch_id": bid, "summary": {k: summary.get(k) for k in ("pages", "average", "bands", "dimensions")}}, int(summary.get("pages") or 0), 0, True


async def _citations(p: Dict[str, Any], job: Dict[str, Any], user: Any):
    from app.workspace import pr_prospects

    project = _project(p)
    res = await asyncio.to_thread(pr_prospects.discover, p["org_id"], project, include_backlink_gap=False)
    top = [{"domain": x["domain"], "ai_citations": x["ai_citations"], "category": x.get("source_category"), "score": x["score"],
            "evidence": [e["detail"] for e in x.get("evidence") or []][:3]} for x in res.get("prospects") or [] if not x.get("channel")][:25]
    return {"status": res.get("status"), "reason": res.get("reason"), "prospects": top, "sources": res.get("sources")}, 0, 0, True
