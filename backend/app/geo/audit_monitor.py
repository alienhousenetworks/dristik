"""
Bounded live AI visibility run for an audit.

Skips when no engine key is configured. Skips under pytest unless
DRISTIK_AI_MONITOR_IN_TESTS=1, so the existing pipeline tests do not
spend provider credits. A missing engine stays unmeasured.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from app.domain.models import AiVisibilityScorecard
from app.geo.adapters.registry import get_available_adapters
from app.geo.benchmark_runner import (
    benchmark_runner,
    build_visibility_scorecard,
    GeoBenchmarkReport,
)
from app.geo.pipeline_store import GeoQueryRecord, geo_pipeline_store

logger = logging.getLogger(__name__)


def tier_budget(max_pages: Optional[int]) -> tuple[int, int, Optional[int]]:
    """Return (max_queries, repeats, engine_cap) for the crawl budget."""
    pages = max_pages or 5
    if pages <= 3:
        return 6, 1, 2
    if pages <= 15:
        return 18, 3, None
    return 24, 3, None


def previous_query_log(domain: str) -> List[Dict[str, Any]]:
    """The last stored run for this domain, shaped for citation persistence.

    Stored query ids carry a ``-r<run>`` suffix; it is removed so the same query
    on the same engine compares across runs.
    """
    try:
        latest = geo_pipeline_store.get_latest_snapshot(domain)
        detail = geo_pipeline_store.get_snapshot_detail(latest.snapshot_id) if latest else None
    except Exception as exc:  # history is optional; persistence stays unmeasured
        logger.debug("No previous GEO snapshot for %s: %s", domain, exc)
        return []
    rows: List[Dict[str, Any]] = []
    for rec in (detail.query_results if detail else []) or []:
        rows.append({
            "query_id": re.sub(r"-r\d+$", "", rec.query_id or ""),
            "query": rec.buyer_query,
            "engine_id": rec.engine_id,
            "brand_mentioned": bool(rec.was_mentioned),
        })
    return rows


def _suite_with_aeo_questions(domain, brand_name, industry, services, competitors, locations,
                              aeo_questions, max_queries):
    """Put the priority AEO buyer questions into the live suite verbatim (§5.5).

    Up to a third of the query budget goes to them, so each selected question is
    actually asked; the GEO benchmark keeps the rest. None means the default suite.
    """
    if not aeo_questions:
        return None
    from app.geo.benchmark_generator import BenchmarkQuery, balanced_queries, benchmark_generator

    clean = domain.lower().replace("https://", "").replace("http://", "").split("/")[0]
    suite = benchmark_generator.generate_suite(
        domain=clean, brand_name=brand_name or clean.split(".")[0].capitalize(), industry=industry,
        services=services, competitors=competitors, locations=locations, mode="comprehensive",
    )
    budget = max_queries or len(suite.queries) + len(aeo_questions)
    share = max(1, min(len(aeo_questions), budget // 3))
    extra = [
        BenchmarkQuery(
            query_id=q["question_id"], category=q.get("category", "services"),
            category_label=f"AEO buyer question ({q.get('intent', 'informational')})",
            query_text=q["question"], intent_description="Priority buyer question asked verbatim for AEO evaluation.",
        )
        for q in aeo_questions[:share]
    ]
    suite.queries = extra + balanced_queries(suite.queries, max(0, budget - len(extra)))
    suite.total_queries = len(suite.queries)
    return suite


async def run_audit_visibility(
    domain: str,
    brand_name: Optional[str] = None,
    industry: Optional[str] = None,
    services: Optional[List[str]] = None,
    competitors: Optional[List[str]] = None,
    locations: Optional[List[str]] = None,
    audience: Optional[str] = None,
    max_pages: Optional[int] = None,
    max_queries_override: Optional[int] = None,
    page_text_by_url: Optional[Dict[str, str]] = None,
    aeo_questions: Optional[List[Dict[str, str]]] = None,
) -> Tuple[Optional[AiVisibilityScorecard], Optional[GeoBenchmarkReport]]:
    if os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("DRISTIK_AI_MONITOR_IN_TESTS") != "1":
        return None, None

    adapters = get_available_adapters()
    if not adapters:
        return (
            AiVisibilityScorecard(
                status="NOT_MEASURED",
                not_measured_reason="No AI engine API key is configured.",
            ),
            None,
        )

    max_queries, repeats, _engine_cap = tier_budget(max_pages)
    if max_queries_override and int(max_queries_override) > 0:
        # Enterprise page packs buy a fixed number of live GEO questions.
        max_queries = int(max_queries_override)
    repeat_override = os.environ.get("DRISTIK_AI_MONITOR_REPEATS")
    if repeat_override and repeat_override.isdigit():
        repeats = max(1, min(int(repeat_override), 5))
    # The configured model list is the measurement. A page budget does not drop engines.
    engine_ids = [ad.engine_id for ad in adapters]

    try:
        suite = _suite_with_aeo_questions(
            domain, brand_name, industry, services, competitors, locations, aeo_questions, max_queries,
        )
        report = await benchmark_runner.execute_benchmark(
            domain=domain,
            brand_name=brand_name,
            industry=industry,
            services=services,
            competitors=competitors,
            locations=locations,
            mode="comprehensive",
            engines=engine_ids,
            repeats=repeats,
            max_queries=max_queries,
            suite_override=suite,
        )
    except Exception as exc:
        logger.warning("Live AI visibility monitor failed open: %s", exc)
        return (
            AiVisibilityScorecard(
                status="NOT_MEASURED",
                not_measured_reason=f"Live monitor failed: {exc}",
            ),
            None,
        )

    scorecard = build_visibility_scorecard(
        report,
        services=services,
        competitors=competitors,
        locations=locations,
        industry=industry,
        audience=audience,
        matrix_grounding=getattr(report, "matrix_grounding", None),
        page_text_by_url=page_text_by_url,
        previous_query_log=previous_query_log(domain),
    )
    if scorecard.status != "MEASURED":
        return scorecard, report

    try:
        records = []
        for ev in report.evaluations:
            if ev.status != "SUCCESS":
                continue
            records.append(GeoQueryRecord(
                query_id=f"{ev.query_id}-r{ev.run_index}",
                buyer_query=ev.query_text,
                commercial_intent=ev.category,
                engine_id=ev.engine_id,
                engine_name=ev.engine_name,
                raw_response_text=ev.raw_response or "",
                was_mentioned=ev.was_mentioned,
                mention_position=ev.mention_position,
                was_cited=ev.was_first_party_cited,
                cited_urls=list(ev.citations or []),
                competitor_cited_instead=None,
                extractability_health="MEASURED",
            ))
        geo_pipeline_store.save_snapshot(
            snapshot_id=report.benchmark_id,
            domain=domain,
            brand_name=brand_name or domain,
            industry=industry or "",
            overall_score=int(round(scorecard.citation_rate_pct or 0)),
            engine_scores={
                eid: (agg.mention_rate_pct if agg.mention_rate_pct is not None else 0.0)
                for eid, agg in report.engine_aggregates.items()
                if agg.queries_succeeded > 0
            },
            critical_blindspots=report.critical_blindspots,
            query_results=records,
            engines_measured_count=scorecard.engines_measured,
        )
    except Exception as exc:
        logger.warning("Could not persist AI visibility snapshot: %s", exc)

    return scorecard, report
