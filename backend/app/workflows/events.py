"""Trigger events: detectors that read what Dristik already stores and record each change once.

A detector only runs for projects with an active workflow listening to its event. The first time a detector
runs for a project it *primes*: everything it finds is recorded as history but does not start workflows, so
publishing a workflow never replays months of old changes. After that, each new item becomes one event
(deduplicated by a stable key) and starts every active workflow that listens for it, once.
"""
from __future__ import annotations

import hashlib
import logging
import sqlite3
from app.db.compat import connect as db_connect
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.workflows import store

log = logging.getLogger(__name__)
Found = List[Tuple[str, Dict[str, Any], Optional[str]]]  # (dedupe key, payload, occurred_at)


def _since(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def _registry_rows(sql: str, args: Tuple) -> List[Dict[str, Any]]:
    from app.workspace.store import get_registry

    c = db_connect(get_registry().db_path, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in c.execute(sql, args).fetchall()]
    except sqlite3.OperationalError:  # the feature's tables do not exist yet
        return []
    finally:
        c.close()


def citation_changes(org: str, project: Dict[str, Any], direction: str) -> Found:
    from app.ai_visibility import metrics

    out: Found = []
    for t in metrics.latest_transitions(org, project["project_id"], lookback_days=30):
        cur, prev = t["current"], t["previous"]
        hit = (prev.get("brand_cited") and not cur.get("brand_cited")) if direction == "lost" else (cur.get("brand_cited") and not prev.get("brand_cited"))
        if hit:
            out.append((f"{cur.get('observation_id')}", {"prompt": cur.get("prompt_text"), "prompt_id": cur.get("prompt_id"),
                                                          "engine": cur.get("engine_key"), "location": cur.get("location_key"),
                                                          "previous_observed_at": prev.get("observed_at")}, cur.get("observed_at")))
    return out


def factcheck(org: str, project: Dict[str, Any]) -> Found:
    from app.ai_visibility import perception_store
    from app.workflows.tools import _answers

    answers = _answers(org, project["project_id"], 14)
    out: Found = []
    for r in perception_store.rules(org, project["project_id"]):
        phrase = (r.get("phrase") or "").lower()
        for a in answers:
            if phrase and phrase in str(a.get("raw_content") or "").lower():
                out.append((f"rule:{r['rule_id']}:{a.get('answer_id')}", {"kind": r["kind"], "phrase": r["phrase"], "correct_fact": r.get("correct_fact"),
                                                                          "engine": a.get("engine_name"), "prompt": a.get("prompt_text")}, a.get("observed_at")))
    from app.workspace.brand_facts import verify_answers_against_facts

    if answers:
        for f in verify_answers_against_facts(org, project["project_id"], answers).get("results") or []:
            if f.get("verdict") == "CONTRADICTED":
                for c in f.get("contradictions") or []:
                    h = hashlib.sha1(f"{c.get('engine')}|{c.get('prompt')}|{c.get('snippet')}".encode()).hexdigest()[:16]
                    out.append((f"fact:{f['fact_id']}:{h}", {"fact": f["subject"], "expected_value": f["expected_value"], "engine": c.get("engine"),
                                                             "prompt": c.get("prompt"), "snippet": c.get("snippet")}, None))
    return out


def rankings_decline(org: str, project: Dict[str, Any]) -> Found:
    rows = _registry_rows("SELECT keyword, country, checked_at, position, url FROM project_rank_checks WHERE org_id=? AND project_id=? AND checked_at>=? "
                          "ORDER BY keyword, country, checked_at DESC", (org, project["project_id"], _since(60)))
    seen: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for r in rows:
        k = (r["keyword"], r["country"])
        if len(seen.setdefault(k, [])) < 2:
            seen[k].append(r)
    out: Found = []
    for (kw, country), pair in seen.items():
        if len(pair) < 2 or pair[1]["position"] is None:
            continue
        cur, prev = pair
        if cur["position"] is None or cur["position"] - prev["position"] >= 3:
            out.append((f"{kw}|{country}|{cur['checked_at']}", {"keyword": kw, "country": country, "previous_position": prev["position"],
                                                                "position": cur["position"], "url": cur.get("url") or prev.get("url")}, cur["checked_at"]))
    return out


def backlink_lost(org: str, project: Dict[str, Any]) -> Found:
    from app.db.enterprise_intelligence_schema import connect_enterprise_db

    domain = (project.get("primary_domain") or "").lower().removeprefix("www.")
    if not domain:
        return []
    c = connect_enterprise_db()
    try:
        c.row_factory = sqlite3.Row
        rows = c.execute("SELECT backlink_id, source_url, target_url, referring_domain, anchor_text, link_status, last_seen_utc FROM backlinks "
                         "WHERE org_id=? AND target_domain IN (?, ?) AND link_status != 'LIVE' LIMIT 500", (org, domain, "www." + domain)).fetchall()
    finally:
        c.close()
    return [(f"{r['backlink_id']}|{r['link_status']}", {"source_url": r["source_url"], "target_url": r["target_url"], "referring_domain": r["referring_domain"],
                                                         "anchor": r["anchor_text"], "status": r["link_status"]}, r["last_seen_utc"]) for r in rows]


def crawl_error(org: str, project: Dict[str, Any]) -> Found:
    from app.crawler_telemetry import store as ct

    with ct.connect() as c:
        rows = c.execute("SELECT alert_id, rule, subject, severity, title, first_seen FROM ct_alerts WHERE org_id=? AND project_id=? "
                         "AND rule IN ('repeated_403','product_404','crawler_5xx') AND status='open'", (org, project["project_id"])).fetchall()
    return [(r["alert_id"], {"rule": r["rule"], "subject": r["subject"], "severity": r["severity"], "title": r["title"]}, r["first_seen"]) for r in rows]


def product_data_error(org: str, project: Dict[str, Any]) -> Found:
    from app.workflows.tools import _product_errors

    return [(f"{r['product_key']}|{r['checked_at']}", {"product": r["product_key"], "url": r["url"], "http_status": r["http_status"],
                                                        "schema_found": r["schema_found"], "error": r["error"]}, r["checked_at"])
            for r in _product_errors(org, project["project_id"])]


def new_competitor(org: str, project: Dict[str, Any]) -> Found:
    rows = _registry_rows("SELECT competitor_id, hostname, name, source, created_at FROM project_competitors WHERE org_id=? AND project_id=?",
                          (org, project["project_id"]))
    return [(r["competitor_id"], {"competitor": {"name": r["name"], "hostname": r["hostname"], "source": r["source"]}}, r["created_at"]) for r in rows]


def content_decay(org: str, project: Dict[str, Any]) -> Found:
    from app.workspace.content_decay import detect_content_decay

    res = detect_content_decay(project, period_days=28)
    week = datetime.now(timezone.utc).strftime("%G-W%V")
    return [(f"{p.get('url')}|{week}", {k: p.get(k) for k in ("url", "clicks", "previous_clicks", "clicks_change_pct", "reason")}, None)
            for p in res.get("decaying_pages") or []]


def report_due(org: str, project: Dict[str, Any]) -> Found:
    from app.core.config import settings

    domain = (project.get("primary_domain") or "").lower().removeprefix("www.")
    c = db_connect(settings.AUTH_DATABASE_PATH, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        rows = c.execute("SELECT schedule_id, website_url, cadence_days, next_run_at FROM recurring_audit_schedules WHERE org_id=? AND status='ACTIVE' "
                         "AND next_run_at <= ?", (org, (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat())).fetchall()
    except sqlite3.OperationalError:
        rows = []
    finally:
        c.close()
    return [(f"{r['schedule_id']}|{r['next_run_at']}", {"schedule_id": r["schedule_id"], "website_url": r["website_url"], "cadence_days": r["cadence_days"],
                                                         "due_at": r["next_run_at"]}, r["next_run_at"])
            for r in rows if domain and domain in (r["website_url"] or "").lower()]


DETECTORS: Dict[str, Tuple[Callable[[str, Dict[str, Any]], Found], int]] = {  # event -> (detector, minimum seconds between runs)
    "citation_lost": (lambda o, p: citation_changes(o, p, "lost"), 600),
    "citation_gained": (lambda o, p: citation_changes(o, p, "gained"), 600),
    "factcheck_contradiction": (factcheck, 900),
    "rankings_decline": (rankings_decline, 3600),
    "backlink_lost": (backlink_lost, 3600),
    "crawl_error": (crawl_error, 300),
    "product_data_error": (product_data_error, 900),
    "new_competitor": (new_competitor, 300),
    "content_decay": (content_decay, 86400),
    "scheduled_report_due": (report_due, 900),
}


def listening() -> Dict[Tuple[str, str], set]:
    """(org, project) -> event types that at least one active workflow listens for."""
    with store.conn() as c:
        rows = c.execute("SELECT org_id, project_id, trigger_event FROM wf_workflows WHERE status='active' AND start_type='event'").fetchall()
    out: Dict[Tuple[str, str], set] = {}
    for r in rows:
        out.setdefault((r["org_id"], r["project_id"]), set()).add(r["trigger_event"])
    return out


def detect(org: str, project: Dict[str, Any], event_types: set, *, force: bool = False) -> Dict[str, Any]:
    state = store.detector_state(org, project["project_id"])
    summary: Dict[str, Any] = {}
    for et in sorted(event_types):
        if et not in DETECTORS:
            continue
        fn, every = DETECTORS[et]
        st = state.get(et)
        if st and not force and datetime.fromisoformat(st["last_run_at"]) > datetime.now(timezone.utc) - timedelta(seconds=every):
            continue
        priming = not (st and st["primed"])
        try:
            found = fn(org, project)
        except Exception as exc:  # noqa: BLE001 - one source being unavailable must not stop the others
            store.set_detector(org, project["project_id"], et, "unavailable", f"{exc.__class__.__name__}: {str(exc)[:300]}", False)
            summary[et] = {"status": "unavailable", "error": str(exc)[:200]}
            continue
        new = 0
        for key, payload, occurred in found:
            eid = store.add_event(org, project["project_id"], et, key, payload, "detector", occurred)
            if eid:
                new += 1
                if priming:
                    store.mark_dispatched(eid)
        store.set_detector(org, project["project_id"], et, "ok", f"{len(found)} found, {new} new" + (" (history recorded, no runs started)" if priming else ""), True)
        summary[et] = {"status": "ok", "found": len(found), "new": new, "primed_now": priming}
    return summary


def detect_all() -> int:
    from app.workspace.store import get_registry

    n = 0
    for (org, pid), types in listening().items():
        try:
            project = get_registry().get_project(org, pid)
        except Exception:  # noqa: BLE001 - deleted project
            continue
        res = detect(org, project, types)
        n += sum(v.get("new", 0) for v in res.values() if not v.get("primed_now"))
    return n


def emit_test(org: str, pid: str, event_type: str, payload: Dict[str, Any], actor: str) -> Optional[str]:
    """A test event, clearly marked, to try an event-triggered workflow without waiting for the real change."""
    key = f"test:{store.new_id('t')}"
    eid = store.add_event(org, pid, event_type, key, {**payload, "test": True}, f"test:{actor}", store.now())
    store.audit(org, pid, actor, "event.test_emitted", detail={"event_type": event_type, "event_id": eid})
    return eid
