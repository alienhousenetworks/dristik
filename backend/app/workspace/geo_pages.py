"""Page-level GEO view: which of the project's pages AI engines cite, and how citable their passages are.

* Citations come from the live AI answers stored with the latest audit benchmark (no new calls).
* Passage readiness runs the deterministic ``CitationPassageAnalyzer`` over the page text the
  latest audit crawl persisted. Rewrites are not generated here.
"""
from __future__ import annotations

import logging
import threading
from collections import OrderedDict, defaultdict
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from app.workspace import competitive
from app.workspace.connections import audits_for_hosts
from app.workspace.measurement import MeasurementStatus

logger = logging.getLogger(__name__)
_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_CACHE_LOCK = threading.Lock()
_CACHE_SIZE = 32


def _path(url: str) -> str:
    parts = urlsplit(url if "://" in url else f"https://{url}")
    return (parts.path or "/").rstrip("/") or "/"


def _crawl_pages(analysis_id: str):
    from app.orchestration.orchestrator import orchestrator

    return orchestrator.repository.load_crawl_pages(analysis_id)


def _passages(analysis_id: str, brand: str) -> Dict[str, Any]:
    from app.geo.citation_passages import CitationPassageAnalyzer

    key = f"{analysis_id}|{brand}"
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    pages = [p for p in _crawl_pages(analysis_id) if p.body_text]
    result = CitationPassageAnalyzer(brand_name=brand).analyze(pages, brand_name=brand).model_dump(mode="json")
    result["pages_with_text"] = len(pages)
    with _CACHE_LOCK:
        _CACHE[key] = result
        while len(_CACHE) > _CACHE_SIZE:
            _CACHE.popitem(last=False)
    return result


def page_view(org_id: str, project: Dict[str, Any]) -> Dict[str, Any]:
    hosts = [d["hostname"] for d in project.get("domains") or []] or [project["primary_domain"]]
    brand = (project.get("brand") or {}).get("brand_name") or ""
    completed = [r for r in audits_for_hosts(org_id, hosts, limit=10, project_id=project.get("project_id")) if str(r.get("status") or "").lower() == "completed"]
    if not completed:
        return {"status": MeasurementStatus.NOT_MEASURED.value, "reason": "No completed audit yet.",
                "action": {"type": "start_audit", "url": f"https://{project['primary_domain']}"}, "pages": []}
    crawl_audit = completed[0]

    # ---- AI citations per page (from stored answers)
    bench_audit, bench, bench_reason = competitive.latest_benchmark(org_id, project)
    cited: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"answers": 0, "engines": set(), "queries": set()})
    answers = 0
    if bench:
        for ev in bench.get("evaluations") or []:
            if not competitive._is_live(ev):
                continue
            answers += 1
            seen_paths = set()
            for raw in ev.get("citations") or []:
                url = str(raw.get("url") if isinstance(raw, dict) else raw)
                host = competitive._host(url)
                if not any(competitive._matches(host, h) for h in hosts):
                    continue
                p = _path(url)
                if p in seen_paths:
                    continue
                seen_paths.add(p)
                entry = cited[p]
                entry["answers"] += 1
                entry["engines"].add(str(ev.get("engine_name") or ev.get("engine_id")))
                entry["queries"].add(str(ev.get("query_text")))

    # ---- passage readiness per page (from the crawl's stored text)
    try:
        passages = _passages(crawl_audit["analysis_id"], brand)
        passage_status = MeasurementStatus.DERIVED.value if passages["total_passages_scanned"] else MeasurementStatus.NOT_MEASURED.value
    except Exception as exc:
        logger.warning("Passage analysis failed for %s", crawl_audit["analysis_id"], exc_info=True)
        passages, passage_status = {"passages": [], "total_passages_scanned": 0, "pages_with_text": 0,
                                    "error": type(exc).__name__}, MeasurementStatus.FAILED.value
    by_page: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for item in passages.get("passages") or []:
        by_page[_path(item["source_url"])].append(item)

    paths = set(by_page) | set(cited)
    rows = []
    for p in paths:
        items = by_page.get(p, [])
        scores = [i["total_score"] for i in items if i.get("total_score") is not None]
        c = cited.get(p)
        rows.append({
            "path": p,
            "url": (items[0]["source_url"] if items else f"https://{project['primary_domain']}{p}"),
            "ai_citations": c["answers"] if c else 0,
            "cited_by_engines": sorted(c["engines"]) if c else [],
            "cited_for_queries": sorted(c["queries"])[:10] if c else [],
            "passages": len(items),
            "avg_passage_score": round(sum(scores) / len(scores), 1) if scores else None,
            "highly_citable": sum(1 for i in items if i.get("readiness_tier") == "HIGHLY_CITABLE"),
            "weakest": [{"text": i["raw_text"][:280], "score": i["total_score"], "tier": i.get("readiness_tier"),
                         "issues": [k for k, v in (i.get("checks") or {}).items() if v is False][:5]}
                        for i in sorted(items, key=lambda i: i.get("total_score") or 0)[:3]],
        })
    rows.sort(key=lambda r: (-r["ai_citations"], -(r["avg_passage_score"] or 0)))
    return {
        "status": MeasurementStatus.DERIVED.value,
        "reason": None,
        "crawl_audit": {"analysis_id": crawl_audit["analysis_id"], "completed_at": crawl_audit.get("completed_at")},
        "citations": {"status": MeasurementStatus.DERIVED.value if bench else MeasurementStatus.NOT_MEASURED.value,
                      "reason": None if bench else bench_reason, "answers": answers,
                      "audit": bench_audit["analysis_id"] if bench and bench_audit else None,
                      "pages_cited": sum(1 for r in rows if r["ai_citations"])},
        "passages": {"status": passage_status, "scanned": passages.get("total_passages_scanned", 0),
                     "pages_with_text": passages.get("pages_with_text", 0),
                     "readiness_score": passages.get("citation_readiness_score"),
                     "method": passages.get("scoring_method"),
                     "reason": None if passage_status == "DERIVED" else
                     "The latest crawl stored no page text long enough to form passages."},
        "pages": rows[:300],
    }
