"""Audit background task handler registered on the durable job queue."""
from __future__ import annotations

import asyncio
from typing import Any, Dict

from app.core.inference.llm_client import use_tenant_context
from app.core.inference.model_router import use_provider_override
from app.workers.queue import task_queue


async def run_audit_task(payload: Dict[str, Any]) -> Any:
    """Execute a queued website intelligence audit pipeline with tenant & provider isolation."""
    from app.orchestration.orchestrator import orchestrator

    analysis_id = str(payload["analysis_id"])
    url = str(payload["website_url"])
    max_pages = payload.get("max_pages")
    site_type = payload.get("site_type")
    declared_notes = payload.get("declared_site_type_notes")
    country = payload.get("country")
    language = payload.get("language")
    target_pillars = payload.get("target_pillars")
    org_id = str(payload.get("org_id") or "")
    model_provider_id = payload.get("model_provider_id")
    audit_tier = str(payload.get("audit_tier") or "premium")
    credits_charged = int(payload.get("credits_charged") or 0)
    crawl_profile = payload.get("crawl_profile")
    js_render_mode = payload.get("js_render_mode")
    excluded_paths = payload.get("excluded_paths")
    max_pagination_depth = payload.get("max_pagination_depth")
    crawl_depth = payload.get("crawl_depth")
    credit_reference_id = payload.get("credit_reference_id") or None
    competitors = list(payload.get("competitors") or [])
    audit_depth = str(payload.get("audit_depth") or "light")

    from app.workers.audit_status import persist_pipeline_result

    interrupted = False
    try:
        if model_provider_id and org_id:
            with use_provider_override(str(model_provider_id), org_id):
                return await orchestrator.execute_analysis_pipeline(
                    analysis_id,
                    url,
                    max_pages,
                    site_type,
                    declared_notes,
                    country,
                    language,
                    target_pillars,
                    audit_tier=audit_tier,
                    credits_charged=credits_charged,
                    crawl_profile=crawl_profile,
                    js_render_mode=js_render_mode,
                    excluded_paths=excluded_paths,
                    max_pagination_depth=max_pagination_depth,
                    crawl_depth=crawl_depth,
                    credit_reference_id=credit_reference_id,
                    competitors=competitors,
                    audit_depth=audit_depth,
                )

        with use_tenant_context(org_id or "__global__"):
            return await orchestrator.execute_analysis_pipeline(
                analysis_id,
                url,
                max_pages,
                site_type,
                declared_notes,
                country,
                language,
                target_pillars,
                audit_tier=audit_tier,
                credits_charged=credits_charged,
                crawl_profile=crawl_profile,
                js_render_mode=js_render_mode,
                excluded_paths=excluded_paths,
                max_pagination_depth=max_pagination_depth,
                crawl_depth=crawl_depth,
                credit_reference_id=credit_reference_id,
                competitors=competitors,
                audit_depth=audit_depth,
            )
    except asyncio.CancelledError:
        # Worker shutdown, user cancellation or timeout. The queue decides whether the job runs again, and
        # reconcile_finished_audits() closes the audit when it does not: do not report it as failed here.
        interrupted = True
        raise
    finally:
        if not interrupted:
            persist_pipeline_result(analysis_id)


task_queue.register_handler("audit.execute", run_audit_task)

__all__ = ["run_audit_task"]
