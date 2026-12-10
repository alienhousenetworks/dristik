"""Data health: consistency checks over one organisation's data, run on demand and daily.

Each check reports pass / warn / fail / not_applicable with a count, an explanation and sample record ids, so a
problem can be traced (Evidence Explorer) rather than just counted. Checks only read; nothing is repaired silently.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from app.data_platform import store

logger = logging.getLogger(__name__)


def _q(sql: str, args: tuple) -> Optional[List[Dict[str, Any]]]:
    """None when the feature's table does not exist (feature unused)."""
    try:
        return store.select(sql, args)
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc) or "no such column" in str(exc):
            return None
        raise


def _check(key: str, title: str, category: str, rows: Optional[List[Dict[str, Any]]], *, explain: str, severity: str = "fail",
           id_field: str = "id", kind: Optional[str] = None, count: Optional[int] = None) -> Dict[str, Any]:
    if rows is None:
        return {"key": key, "title": title, "category": category, "status": "not_applicable", "count": 0,
                "detail": "This feature holds no data for the organisation yet.", "samples": [], "evidence_kind": kind}
    n = count if count is not None else len(rows)
    return {"key": key, "title": title, "category": category, "status": "pass" if n == 0 else severity, "count": n,
            "detail": "No problems found." if n == 0 else explain, "samples": [r.get(id_field) for r in rows[:10]], "evidence_kind": kind}


def _future_limit() -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(timespec="seconds")


# ------------------------------------------------------------------------------ checks
def check_referential(org: str) -> List[Dict[str, Any]]:
    out = [
        _check("orphan_citations", "Citations without their AI answer", "referential_integrity",
               _q("SELECT c.citation_id id FROM ai_visibility_citations c LEFT JOIN ai_visibility_observations o ON o.observation_id = c.observation_id "
                  "WHERE c.org_id=? AND o.observation_id IS NULL LIMIT 500", (org,)),
               explain="These citations reference an answer that no longer exists, so they cannot be traced to evidence.", kind="ai_citation"),
        _check("orphan_factchecks", "Fact-checks without their AI answer", "referential_integrity",
               _q("SELECT f.result_id id FROM brand_factchecks f LEFT JOIN ai_visibility_observations o ON o.observation_id = f.observation_id "
                  "WHERE f.org_id=? AND o.observation_id IS NULL LIMIT 500", (org,)),
               explain="These verdicts reference an answer that no longer exists.", kind="factcheck"),
        _check("orphan_claim_evidence", "Claim evidence without its claim", "referential_integrity",
               _q("SELECT e.evidence_id id FROM brand_claim_evidence e LEFT JOIN brand_claims c ON c.claim_id = e.claim_id "
                  "WHERE e.org_id=? AND c.claim_id IS NULL LIMIT 500", (org,)), explain="Evidence rows point to a deleted claim.", severity="warn"),
        _check("orphan_sync_runs", "Integration syncs without their connection", "referential_integrity",
               _q("SELECT s.run_id id FROM ig_sync_runs s LEFT JOIN ig_connections c ON c.connection_id = s.connection_id "
                  "WHERE s.org_id=? AND c.connection_id IS NULL LIMIT 500", (org,)), explain="Sync history for a removed connection.", severity="warn"),
        _check("cross_tenant_observations", "Observations whose project belongs to another organisation", "tenant_isolation",
               _q("SELECT o.observation_id id FROM ai_visibility_observations o JOIN projects p ON p.project_id = o.project_id "
                  "WHERE o.org_id=? AND p.org_id <> o.org_id LIMIT 100", (org,)),
               explain="Rows are tagged with this organisation but reference a project owned by another one.", kind="ai_observation"),
    ]
    return out


def check_duplicates(org: str) -> List[Dict[str, Any]]:
    return [
        _check("duplicate_citations", "Duplicate citations within one answer", "duplicates",
               _q("SELECT MIN(citation_id) id, COUNT(*) n FROM ai_visibility_citations WHERE org_id=? GROUP BY observation_id, canonical_url "
                  "HAVING COUNT(*) > 1 LIMIT 500", (org,)),
               explain="The same canonical URL is recorded more than once for one answer; citation counts would be inflated.", kind="ai_citation",
               severity="warn"),
        _check("duplicate_prompts", "Duplicate active prompts", "duplicates",
               _q("SELECT MIN(prompt_id) id FROM project_prompts WHERE org_id=? AND is_active=1 "
                  "GROUP BY project_id, lower(trim(prompt_text)), market, language HAVING COUNT(*) > 1 LIMIT 500", (org,)),
               explain="The same prompt is tracked twice in one market; it is counted twice in visibility rates.", severity="warn"),
        _check("duplicate_projects", "Projects tracking the same primary domain", "duplicates",
               _q("SELECT MIN(project_id) id FROM projects WHERE org_id=? AND status='ACTIVE' GROUP BY lower(primary_domain) HAVING COUNT(*) > 1", (org,)),
               explain="Two active projects track one domain.", severity="warn"),
    ]


def check_truthfulness(org: str) -> List[Dict[str, Any]]:
    """The evidence rules: no fake statuses, no empty 'successes', no missing data read as a negative, no test data as real."""
    return [
        _check("operational_without_success", "Integrations shown as working that never succeeded", "status_truth",
               _q("SELECT connection_id id FROM ig_connections WHERE org_id=? AND status='OPERATIONAL' AND last_success_at IS NULL", (org,)),
               explain="These connections are marked as verified working without any recorded successful check or sync."),
        _check("success_without_content", "Successful AI answers with no content", "status_truth",
               _q("SELECT observation_id id FROM ai_visibility_observations WHERE org_id=? AND status='SUCCESS' AND trim(raw_content)='' LIMIT 500", (org,)),
               explain="An answer marked successful has no stored text; its brand metrics cannot be supported.", kind="ai_observation"),
        _check("missing_read_as_negative", "Failed answers recorded as 'brand not mentioned'", "status_truth",
               _q("SELECT observation_id id FROM ai_visibility_observations WHERE org_id=? AND status <> 'SUCCESS' "
                  "AND (brand_mentioned = 0 OR brand_cited = 0 OR brand_recommended = 0) LIMIT 500", (org,)),
               explain="An answer that was never obtained carries a 'no' result. Missing data must be empty, not negative.", kind="ai_observation"),
        _check("succeeded_runs_without_observations", "Monitoring runs reporting successes with no stored answers", "status_truth",
               _q("SELECT r.run_id id FROM ai_visibility_runs r WHERE r.org_id=? AND r.succeeded > 0 AND NOT EXISTS "
                  "(SELECT 1 FROM ai_visibility_observations o WHERE o.run_id = r.run_id) LIMIT 200", (org,)),
               explain="The run's success count is not backed by stored observations.", kind="ai_visibility_run"),
        _check("legacy_unverified_citations", "Citations parsed from text rather than provider metadata", "classification",
               _q("SELECT citation_id id FROM ai_visibility_citations WHERE org_id=? AND provenance <> 'provider_structured' LIMIT 500", (org,)),
               explain="Shown as DERIVED, not MEASURED. They come from older observations and are labelled as such.", kind="ai_citation", severity="warn"),
        _check("unattributed_ai_calls", "AI calls not attributed to a feature", "cost_accounting",
               _q("SELECT call_id id FROM dp_ai_calls WHERE org_id=? AND feature='unattributed' AND created_at >= ? LIMIT 500",
                  (org, (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds"))),
               explain="Spend that cannot be assigned to a feature; it is still counted in the organisation's total.", severity="warn"),
        _check("unpriced_ai_calls", "AI calls with no price", "cost_accounting",
               _q("SELECT call_id id FROM dp_ai_calls WHERE org_id=? AND cost_usd IS NULL AND created_at >= ? LIMIT 500",
                  (org, (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds"))),
               explain="The provider returned no cost and the model has no rate card entry; totals exclude these calls (not counted as free).",
               severity="warn"),
    ]


def check_timestamps(org: str) -> List[Dict[str, Any]]:
    fut = _future_limit()
    checks = []
    for key, table, col, idc in (("obs", "ai_visibility_observations", "observed_at", "observation_id"),
                                 ("cit", "ai_visibility_citations", "observed_at", "citation_id"),
                                 ("rank", "project_rank_checks", "checked_at", "check_id"),
                                 ("ai", "dp_ai_calls", "created_at", "call_id")):
        rows = _q(f"SELECT {idc} id, {col} ts FROM {table} WHERE org_id=? AND ({col} > ? OR {col} NOT LIKE '____-__-__T__:__:__%') LIMIT 200", (org, fut))
        checks.append(_check(f"timestamps_{key}", f"Invalid or future timestamps in {table}", "timestamps", rows,
                             explain="Timestamps must be ISO-8601 UTC and not in the future."))
    for key, table, a, b, idc in (("av_runs", "ai_visibility_runs", "started_at", "finished_at", "run_id"),
                                  ("wf_runs", "wf_runs", "started_at", "finished_at", "run_id"),
                                  ("ig_runs", "ig_sync_runs", "started_at", "finished_at", "run_id")):
        checks.append(_check(f"order_{key}", f"Runs that finished before they started ({table})", "timestamps",
                             _q(f"SELECT {idc} id FROM {table} WHERE org_id=? AND {b} IS NOT NULL AND {a} IS NOT NULL AND {b} < {a} LIMIT 200", (org,)),
                             explain="Finish time precedes start time.", severity="warn"))
    return checks


FRESHNESS = (
    ("ai_visibility", "AI visibility answers", "SELECT MAX(observed_at) ts FROM ai_visibility_observations WHERE org_id=?", 24 * 8),
    ("rank_tracking", "Rank checks", "SELECT MAX(checked_at) ts FROM project_rank_checks WHERE org_id=?", 24 * 8),
    ("crawler_logs", "AI crawler logs", "SELECT MAX(ts) ts FROM ct_events WHERE org_id=?", 72),
    ("integrations", "Integration syncs", "SELECT MAX(last_success_at) ts FROM ig_connections WHERE org_id=? AND status <> 'DISCONNECTED'", 48),
    ("brand_vault", "Brand Vault verification", "SELECT MAX(COALESCE(last_verified_at, approved_at)) ts FROM brand_claims WHERE org_id=? AND status='approved'", 24 * 180),
    ("shopping", "AI shopping observations", "SELECT MAX(observed_at) ts FROM shp_obs_products WHERE org_id=?", 24 * 8),
)


def check_freshness(org: str) -> List[Dict[str, Any]]:
    now = datetime.now(timezone.utc)
    out = []
    for key, title, sql, hours in FRESHNESS:
        rows = _q(sql, (org,))
        ts = (rows or [{}])[0].get("ts") if rows else None
        if rows is None or not ts:
            out.append({"key": f"fresh_{key}", "title": f"{title} freshness", "category": "freshness", "status": "not_applicable", "count": 0,
                        "detail": "No data collected yet.", "samples": [], "last_collected_at": None, "expected_within_hours": hours})
            continue
        try:
            d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
            d = d if d.tzinfo else d.replace(tzinfo=timezone.utc)
            age = (now - d).total_seconds() / 3600
        except ValueError:
            age = None
        stale = age is None or age > hours
        out.append({"key": f"fresh_{key}", "title": f"{title} freshness", "category": "freshness", "status": "warn" if stale else "pass",
                    "count": 0 if not stale else 1, "samples": [], "last_collected_at": ts, "expected_within_hours": hours,
                    "detail": f"Last collected {round(age or 0, 1)} hours ago (expected within {hours})." if age is not None else "Unreadable timestamp."})
    return out


EXPECTED_INDEXES = {
    "ai_visibility_observations": "idx_aiv_obs_time", "ai_visibility_citations": "idx_aivc_obs", "brand_factchecks": "idx_bv_fc_obs",
    "ct_events": "idx_ct_events_ts", "project_rank_checks": "idx_rank_checks_kw", "dp_ai_calls": "idx_dp_ai_exec", "ig_records": "idx_ig_rec",
}


def check_indexes(_org: str) -> List[Dict[str, Any]]:
    have = {r["name"]: r["tbl_name"] for r in store.select("SELECT name, tbl_name FROM sqlite_master WHERE type='index'")}
    tables = {r["name"] for r in store.select("SELECT name FROM sqlite_master WHERE type='table'")}
    missing = [{"id": f"{t}.{i}"} for t, i in EXPECTED_INDEXES.items() if t in tables and i not in have]
    return [_check("indexes", "Indexes required for tenant queries", "indexing", missing,
                   explain="Queries on these tables will scan instead of using the tenant/time index.", severity="warn")]


CHECKS: Dict[str, Callable[[str], List[Dict[str, Any]]]] = {
    "referential_integrity": check_referential, "duplicates": check_duplicates, "truthfulness": check_truthfulness,
    "timestamps": check_timestamps, "freshness": check_freshness, "indexing": check_indexes,
}


def run(org: str, trigger: str = "manual") -> Dict[str, Any]:
    rid = store.new_id("dpi")
    started = store.now()
    store.insert("dp_integrity_runs", {"run_id": rid, "org_id": org, "started_at": started, "status": "running", "trigger": trigger})
    results: List[Dict[str, Any]] = []
    for group, fn in CHECKS.items():
        try:
            results.extend(fn(org))
        except Exception as exc:  # noqa: BLE001 - a failing check is reported, never hidden
            logger.warning("Integrity check %s failed", group, exc_info=True)
            results.append({"key": f"{group}_error", "title": f"{group} checks could not run", "category": group, "status": "error",
                            "count": 0, "detail": f"{type(exc).__name__}: {exc}"[:300], "samples": []})
    summary = {s: sum(1 for r in results if r["status"] == s) for s in ("pass", "warn", "fail", "error", "not_applicable")}
    status = "fail" if summary["fail"] or summary["error"] else "warn" if summary["warn"] else "pass"
    with store.conn() as c:
        c.execute("UPDATE dp_integrity_runs SET finished_at=?, status=?, summary_json=?, checks_json=? WHERE run_id=?",
                  (store.now(), status, json.dumps(summary), json.dumps(results, default=str), rid))
    return {"run_id": rid, "started_at": started, "status": status, "summary": summary, "checks": results}


def latest(org: str) -> Optional[Dict[str, Any]]:
    r = store.one("SELECT * FROM dp_integrity_runs WHERE org_id=? AND finished_at IS NOT NULL ORDER BY started_at DESC LIMIT 1", (org,))
    if r:
        r["checks"] = r.pop("checks", [])
    return r


def history(org: str, limit: int = 30) -> List[Dict[str, Any]]:
    return store.select("SELECT run_id, started_at, finished_at, status, summary_json, trigger FROM dp_integrity_runs WHERE org_id=? "
                        "ORDER BY started_at DESC LIMIT ?", (org, limit))


def run_due() -> int:
    """Scheduler: daily re-check for every organisation that has used Data Health."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    n = 0
    for r in store.select("SELECT org_id, MAX(started_at) last FROM dp_integrity_runs GROUP BY org_id"):
        if r["last"] < cutoff:
            from app.data_platform.executions import locked
            from app.workers.queue import task_queue

            with locked(f"data_health:{r['org_id']}", task_queue.worker_id, ttl_s=900) as got:
                if not got:  # another worker is checking this organisation
                    continue
                again = store.one("SELECT MAX(started_at) last FROM dp_integrity_runs WHERE org_id=?", (r["org_id"],)) or {}
                if (again.get("last") or "") >= cutoff:  # another worker finished it meanwhile
                    continue
                try:
                    run(r["org_id"], trigger="scheduled")
                    n += 1
                except Exception:  # noqa: BLE001
                    logger.warning("Scheduled integrity run failed for %s", r["org_id"], exc_info=True)
    return n


def canonical_url(url: str) -> Dict[str, str]:
    """The platform's single URL canonicaliser (the one AI citations use), exposed for every feature."""
    from app.ai_visibility.sources import canonicalize

    value, status = canonicalize(url)
    return {"input": url, "canonical_url": value, "status": status}
