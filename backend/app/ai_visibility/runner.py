"""Planning and executing AI visibility runs.

A run takes the due (prompt, engine, location) slots of one project, asks each engine, extracts
visibility and records one observation per slot, whatever happened. If a budget or credit block
stops the run, the slots it could not reach are still recorded as UNAVAILABLE, so coverage shows
the gap instead of hiding it.
"""
from __future__ import annotations

import asyncio
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.ai_visibility import engines as eng
from app.ai_visibility import extraction, prompts, sources, store

from app.data_platform.ai_ledger import ai_context  # noqa: E402

logger = logging.getLogger(__name__)

FREQUENCY = {"daily": timedelta(days=1), "weekly": timedelta(days=7), "monthly": timedelta(days=30)}
DUE_SLACK = timedelta(minutes=30)
CONCURRENCY = 4
PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def default_engines(settings: Dict[str, Any]) -> List[str]:
    """Project-selected engines, else every engine that can run right now."""
    if settings.get("engines"):
        return list(settings["engines"])
    return [a["key"] for a in eng.availability() if a["available"]]


def plan(org_id: str, project: Dict[str, Any], *, force: bool = False, prompt_ids: Optional[List[str]] = None,
         engine_keys: Optional[List[str]] = None, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    pid = project["project_id"]
    cfg = store.settings(org_id, pid)
    now = now or datetime.now(timezone.utc)
    prompts = store.list_prompts(org_id, pid, enabled_only=not prompt_ids)
    if prompt_ids:
        wanted = set(prompt_ids)
        prompts = [p for p in prompts if p["prompt_id"] in wanted]
    last = store.last_observed(org_id, pid)
    fallback = default_engines(cfg)
    from app.domain.commercial import plan_limits

    engine_cap = plan_limits.max_engines(org_id)  # the plan's engines per prompt
    slots = []
    for p in prompts:
        every = FREQUENCY.get(p["tracking_frequency"])
        if every is None and not force:  # manual prompts run only on request
            continue
        engines_for = engine_keys or p["engines"] or fallback
        if engine_cap:
            engines_for = list(engines_for)[:engine_cap]
        for ek in engines_for:
            for loc in p["locations"]:
                lk = store.location_key(loc)
                seen = last.get((p["prompt_id"], ek, lk))
                if not force and seen and datetime.fromisoformat(seen) > now - every + DUE_SLACK:
                    continue
                slots.append({"prompt": p, "engine_key": ek, "location": loc, "last": seen or ""})
    slots.sort(key=lambda s: (PRIORITY_ORDER.get(s["prompt"]["priority"], 1), s["last"]))
    return slots[: cfg["max_observations_per_run"]]


def brand_inputs(project: Dict[str, Any], ctx: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Brand and competitor identity for extraction. ``ctx`` (source_intel.service.project_context)
    adds domains marked owned / competitor in the Domain Ownership Manager."""
    brand = project.get("brand") or {}
    hosts = [d["hostname"] for d in project.get("domains") or []] or [project["primary_domain"]]
    comps = [{"name": c.get("name") or "", "hostname": c.get("hostname") or ""}
             for c in project.get("competitors") or [] if c.get("hostname")]
    if ctx:
        hosts = list(dict.fromkeys(hosts + ctx["owned"]))
        known = {c["hostname"] for c in comps}
        comps += [{"name": c.get("name") or "", "hostname": c["hostname"]} for c in ctx["competitors"]
                  if c["hostname"] not in known]
    return {
        "brand": {"name": brand.get("brand_name") or project.get("name") or "", "aliases": brand.get("aliases") or [],
                  "hosts": hosts},
        "competitors": comps,
        "products": brand.get("focus_areas") or [],
    }


def analyze_perception(org_id: str, project: Dict[str, Any], limit: int = 2000) -> int:
    """Analyze stored answers that have no perception claims yet (or older-method ones). No network."""
    from app.ai_visibility import perception, perception_store

    pending = perception_store.unanalyzed(org_id, project["project_id"], perception.METHOD, limit=limit)
    if not pending:
        return 0
    inputs = brand_inputs(project)
    for o in pending:
        res = perception.analyze(o.get("raw_content") or "", brand=inputs["brand"], competitors=inputs["competitors"],
                                 asked_prompt=o.get("sent_prompt") or o["prompt_text"])
        perception_store.save_claims(org_id, project["project_id"], o, res["claims"], res["method"])
        summary = perception.summarize_observation(res["claims"])
        perception_store.set_observation_sentiment(o["observation_id"], summary["sentiment"], summary["score"])
    return len(pending)


def record_result(org_id: str, project: Dict[str, Any], run_id: Optional[str], prompt: Dict[str, Any],
                  location: Dict[str, Any], result: Dict[str, Any], inputs: Dict[str, Any],
                  ctx: Dict[str, Any]) -> str:
    """Normalize sources, extract visibility, store the observation and one row per source."""
    from app.source_intel import service as source_service

    ext, norm = None, None
    if result["status"] == eng.SUCCESS:
        norm = sources.normalize(result.get("raw_content") or "", result.get("citations") or [],
                                 result.get("sources") or [], result.get("provider_metadata") or {},
                                 adapter_id=result.get("method_id") or "")
        ext = extraction.extract(result.get("raw_content") or "", result.get("citations") or [],
                                 brand=inputs["brand"], competitors=inputs["competitors"],
                                 products=inputs["products"], records=norm["records"])
        ext["source_normalization"] = {k: v for k, v in norm.items() if k != "records"}
    if result["status"] in (eng.SUCCESS, eng.EMPTY):
        from app.ai_visibility import geo_verify

        result["geo_verification"] = geo_verify.verify(
            location, answer=result.get("raw_content") or "", asked_prompt=result.get("sent_prompt") or prompt["prompt_text"],
            cited_domains=geo_verify.cited_domains_of(norm["records"]) if norm else [],
            geo_status=result.get("geo_status") or eng.GEO_NOT_CONTROLLED, applied=result.get("geo_applied"),
            provider_meta=result.get("provider_metadata"), verified_geo=result.get("verified_geo"))
    observed = store.now_iso()
    perceived = None
    if ext is not None:
        from app.ai_visibility import perception

        perceived = perception.analyze(result.get("raw_content") or "", brand=inputs["brand"],
                                       competitors=inputs["competitors"],
                                       asked_prompt=result.get("sent_prompt") or prompt["prompt_text"])
        summary = perception.summarize_observation(perceived["claims"])
        ext["brand"]["sentiment"] = summary["sentiment"]
        ext["brand"]["sentiment_score"] = None if summary["score"] is None else round((summary["score"] - 50) / 50, 2)
        ext["brand"]["perception_score"] = summary["score"]
        ext["sentiment_method"] = perception.METHOD
    oid = store.record_observation(org_id, project["project_id"], run_id or "", prompt, location, result, ext, observed)
    if perceived is not None:
        from app.ai_visibility import perception_store

        perception_store.save_claims(org_id, project["project_id"],
                                     {"observation_id": oid, "prompt_id": prompt["prompt_id"],
                                      "engine_key": result["engine_key"], "location_key": store.location_key(location),
                                      "observed_at": observed}, perceived["claims"], perceived["method"])
        try:  # FactCheck after every execution; a failure here never loses the observation
            from app.brand_vault import factcheck

            factcheck.run(org_id, project, observation_ids=[oid])
        except Exception:  # noqa: BLE001
            logger.exception("Brand FactCheck failed for observation %s", oid)
    if norm and norm["records"]:
        classes = source_service.classify_domains(org_id, project, [r["domain"] for r in norm["records"]], ctx=ctx)
        store.record_citations(
            org_id, project["project_id"],
            {"observation_id": oid, "run_id": run_id, "prompt_id": prompt["prompt_id"],
             "prompt_version": prompt["version"], "engine_key": result["engine_key"],
             "location_key": store.location_key(location), "observed_at": observed},
            norm["records"], classes, ext or {}, retrieval_telemetry=norm["retrieval_telemetry"])
    return oid


async def run_project(org_id: str, project_id: str, *, trigger: str = "manual", force: bool = False,
                      prompt_ids: Optional[List[str]] = None, engine_keys: Optional[List[str]] = None) -> Dict[str, Any]:
    from app.domain.commercial import plan_limits
    from app.workspace import run_lease
    from app.workspace.store import get_registry

    gate = plan_limits.citation_allowance(org_id, 1)
    if gate["allowed"] <= 0:
        return {"status": "LIMIT_REACHED", "planned": 0, "detail": gate["reason"]}
    lease = run_lease.acquire(f"ai_visibility:{org_id}:{project_id}")
    if lease is None:
        return {"status": "ALREADY_RUNNING", "planned": 0}
    run_id = None
    counts: Counter = Counter()
    try:
        store.fail_interrupted_runs(org_id, project_id)
        project = get_registry().get_project(org_id, project_id)
        if project.get("status") != "ACTIVE":
            return {"status": "SKIPPED", "planned": 0, "detail": "Project is not active."}
        if engine_keys:
            for ek in engine_keys:
                eng.engine(ek)
        slots = plan(org_id, project, force=force, prompt_ids=prompt_ids, engine_keys=engine_keys)
        if not slots:
            return {"status": "NOTHING_DUE", "planned": 0, "detail": "No prompt is due on any engine."}
        # Pre-flight: reserve prompts x engines against the plan's monthly checks and AI budget before any call.
        gate = plan_limits.citation_allowance(org_id, len(slots))
        if gate["allowed"] <= 0:
            return {"status": "LIMIT_REACHED", "planned": 0, "detail": gate["reason"]}
        limited_note = gate["reason"]
        slots = slots[: gate["allowed"]]
        cfg = store.settings(org_id, project_id)
        from app.source_intel import service as source_service

        ctx = source_service.project_context(org_id, project)
        inputs = brand_inputs(project, ctx)
        run_id = store.start_run(org_id, project_id, trigger, len(slots))
        blocked: Dict[str, str] = {}
        sem = asyncio.Semaphore(CONCURRENCY)
        writing = asyncio.Lock()

        async def one(s: Dict[str, Any]) -> None:
            async with sem:
                if blocked:
                    result = {"engine_key": s["engine_key"], "status": eng.UNAVAILABLE, "geo_status": eng.GEO_NOT_CONTROLLED,
                              "error": f"Run stopped before this slot: {next(iter(blocked.values()))}"}
                else:
                    asked = prompts.render(s["prompt"], s["location"])
                    with ai_context(org_id, feature="ai_visibility", project_id=project_id, execution_id=run_id):
                        result = await eng.execute(org_id, s["engine_key"], asked["text"], s["location"],
                                                   localize_api_prompts=cfg["localize_api_prompts"])
                    result["prompt_variant"] = asked["variant"]
                    result.setdefault("sent_prompt", asked["text"])
                    if result.get("blocked"):
                        blocked[s["engine_key"]] = result["error"]
                async with writing:  # extraction and storage are synchronous: off the event loop, one at a time
                    await asyncio.to_thread(record_result, org_id, project, run_id, s["prompt"], s["location"], result, inputs, ctx)
                    await asyncio.to_thread(lease.renew)
                counts[result["status"]] += 1

        outcomes = await asyncio.gather(*(one(s) for s in slots), return_exceptions=True)
        for exc in (o for o in outcomes if isinstance(o, Exception)):  # one slot must not abandon the others
            counts[eng.FAILED] += 1
            logger.error("AI visibility observation was not recorded for %s", project_id, exc_info=exc)
        touched = {s["prompt"]["prompt_id"] for s in slots}
        with store.connect() as conn:
            conn.executemany("UPDATE project_prompts SET last_run_at = ? WHERE org_id = ? AND project_id = ? AND prompt_id = ?",
                             [(store.now_iso(), org_id, project_id, p) for p in touched])
        ok = counts.get(eng.SUCCESS, 0)
        status = "BLOCKED" if blocked else ("OK" if ok == len(slots) else "PARTIAL" if ok else "FAILED")
        detail = (f"{ok} of {len(slots)} observations succeeded; {counts.get(eng.FAILED, 0)} failed, "
                  f"{counts.get(eng.UNAVAILABLE, 0)} unavailable, {counts.get(eng.EMPTY, 0)} empty.")
        if blocked:
            detail += f" Stopped: {next(iter(blocked.values()))}"
        if limited_note:
            detail += f" {limited_note}"
        store.finish_run(run_id, dict(counts), status, detail)
        finished, run_id = run_id, None
        if cfg.get("enrich_sources", True) and ok:
            try:
                with ai_context(org_id, feature="source_intelligence", project_id=project_id, execution_id=finished):
                    await enrich_sources(org_id, project)
            except Exception:  # enrichment is best-effort; the run itself succeeded
                logger.warning("Source enrichment failed for %s", project_id, exc_info=True)
        return {"status": status, "run_id": finished, "planned": len(slots), "counts": dict(counts), "detail": detail}
    finally:
        if run_id is not None:  # an error or a shutdown stopped the run
            store.finish_run(run_id, dict(counts), "FAILED", "The run was interrupted before it finished.")
        lease.release()


async def run_all_due() -> int:
    """Scheduler entry: run due slots for every project with monitoring enabled. Returns observations made."""
    total = 0
    for org_id, project_id in store.enabled_projects():
        try:
            out = await run_project(org_id, project_id, trigger="scheduled")
            total += int(out.get("planned") or 0)
        except Exception as exc:  # one project must not stop the others
            logger.warning("AI visibility run failed for %s: %s", project_id, type(exc).__name__, exc_info=True)
    return total


async def enrich_sources(org_id: str, project: Dict[str, Any], *, fetch_fn=None, ai_fn=None,
                         limit: int = 15) -> Dict[str, Any]:
    """Post-run, bounded: read undecided source sites, classify them (AI last), resolve opaque
    redirect links to their target URL, and keep stored citations in step with classifications."""
    import os

    from app.source_intel import classifier, service as source_service

    from app.source_intel import store as sstore

    pid = project["project_id"]
    ctx = source_service.project_context(org_id, project)
    source_service.classify_domains(org_id, project, store.all_source_domains(org_id, pid), ctx=ctx)
    redirects = store.unresolved_redirects(org_id, pid, limit=limit)
    pending = [d for d, c in sstore.classes(org_id, pid).items() if c["method"] in ("none", "fallback_other")]
    summary: Dict[str, Any] = {"read": 0, "reclassified": 0, "ai": 0, "errors": []}
    resolved = 0
    if not redirects and not pending:  # nothing to read: no network, no model
        sync_ownership(org_id, pid)
        return {**summary, "redirects_resolved": 0}
    if ai_fn is None and pending and os.getenv("SOURCE_AI_CLASSIFICATION", "1") != "0":
        ai_fn = classifier.model_router_ai_fn()
    close = None
    if fetch_fn is None:
        fetch_fn, close = source_service.default_fetch()
    try:
        for url in redirects:
            try:
                _, final_url, _ = await fetch_fn(url)
            except Exception:  # noqa: BLE001 - stays unresolved and is shown as such
                continue
            if final_url and final_url != url:
                resolved += store.resolve_redirect(org_id, pid, url, final_url)
        if resolved:
            source_service.classify_domains(org_id, project, store.all_source_domains(org_id, pid), ctx=ctx)
        summary = await source_service.enrich(org_id, project, limit=limit, fetch_fn=fetch_fn, ai_fn=ai_fn)
    finally:
        if close:
            await close()
    sync_ownership(org_id, pid)
    return {**summary, "redirects_resolved": resolved}


def sync_ownership(org_id: str, project_id: str) -> None:
    from app.source_intel import store as sstore

    for domain, c in sstore.classes(org_id, project_id).items():
        store.apply_classification(org_id, project_id, domain, c["category"], (c.get("evidence") or {}).get("competitor"))


def backfill_legacy_citations(org_id: str, project: Dict[str, Any]) -> int:
    """Observations recorded before per-source rows existed: one row per stored citation, marked
    ``cited_legacy`` / retrieval ``unknown`` / provenance ``legacy_unverified`` (their style was not
    captured, and older records may include links typed into the answer)."""
    import json

    from app.source_intel import service as source_service

    pid = project["project_id"]
    rows = store.observations_without_citation_rows(org_id, pid)
    if not rows:
        return 0
    ctx = source_service.project_context(org_id, project)
    total = 0
    for o in rows:
        cites = json.loads(o["citations_json"] or "[]")
        recs = []
        for c in cites:
            url = c.get("url") if isinstance(c, dict) else str(c)
            if not url:
                continue
            canonical, status = sources.canonicalize(url)
            host = sources.host_of(url)
            recs.append({"url": url, "canonical_url": canonical, "canonical_status": status, "domain": host,
                         "root_domain": sources.root_domain(host), "title": "", "source_snippet": "",
                         "answer_segments": [], "state": "cited_legacy", "retrieval_state": "unknown",
                         "position": c.get("position") if isinstance(c, dict) else None,
                         "position_basis": "provider_list_order", "retrieval_rank": None, "citation_type": None,
                         "citation_role": None, "passage_count": 0, "origins": ["legacy"]})
        if not recs:
            continue
        ext = json.loads(o["extraction_json"] or "{}")
        classes = source_service.classify_domains(org_id, project, [r["domain"] for r in recs], ctx=ctx)
        total += store.record_citations(
            org_id, pid, {"observation_id": o["observation_id"], "run_id": o["run_id"], "prompt_id": o["prompt_id"],
                          "prompt_version": o["prompt_version"], "engine_key": o["engine_key"],
                          "location_key": o["location_key"], "observed_at": o["observed_at"]},
            recs, classes, ext, retrieval_telemetry="not_exposed", provenance="legacy_unverified")
    return total
