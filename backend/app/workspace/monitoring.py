"""Project monitoring: alert rules over stored observations, with signed webhook delivery.

Every rule compares two observations that already exist (two completed audits, two stored AI
benchmarks, two Search Console periods, two first-party traffic periods). No rule triggers a crawl,
an AI call or a provider sync, and no rule fires when either side is missing: an absent observation
is reported as such in ``checks``, never as a drop to zero.

An alert's fingerprint names the observations it compares, so re-evaluating never duplicates it.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

from app.workspace.measurement import MeasurementStatus

logger = logging.getLogger(__name__)

DEFAULT_RULES: Dict[str, Dict[str, Any]] = {
    "site_health_drop": {"enabled": True, "threshold": 5.0},        # score points between audits
    "ai_visibility_drop": {"enabled": True, "threshold": 10.0},     # presence-rate points between benchmarks
    "competitor_overtook": {"enabled": True},
    "lost_ai_citation": {"enabled": True},
    "search_clicks_drop": {"enabled": True, "threshold": 20.0},     # % vs previous 28 days
    "ai_traffic_drop": {"enabled": True, "threshold": 30.0, "min_sessions": 20},  # % vs previous 7 days
    "prompt_visibility_lost": {"enabled": True},                   # tracked prompt stopped mentioning you
    "engine_visibility_decline": {"enabled": True, "threshold": 10.0},  # mention-rate points, this vs last week
    "rank_drop": {"enabled": True, "threshold": 5.0},              # Google positions lost between two checks
    "lost_top10": {"enabled": True},                               # tracked keyword fell out of the top 10
}
RULE_LABELS = {
    "site_health_drop": "Site health score dropped",
    "ai_visibility_drop": "AI answer presence dropped",
    "competitor_overtook": "A competitor overtook you in AI answers",
    "lost_ai_citation": "AI engines stopped citing a page",
    "search_clicks_drop": "Organic clicks dropped",
    "ai_traffic_drop": "AI-referred visits dropped",
    "prompt_visibility_lost": "A tracked AI prompt stopped mentioning you",
    "engine_visibility_decline": "Your visibility on an AI engine declined",
    "rank_drop": "A tracked keyword dropped in Google",
    "lost_top10": "A tracked keyword fell out of the Google top 10",
}
EVAL_MIN_INTERVAL = timedelta(minutes=10)
DELIVERY_TIMEOUT_S = 8.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS project_alerts (
    alert_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    rule TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    acknowledged_at TEXT,
    acknowledged_by TEXT,
    delivery_status TEXT NOT NULL DEFAULT 'NOT_CONFIGURED',
    delivery_error TEXT,
    UNIQUE (org_id, project_id, fingerprint)
);
CREATE INDEX IF NOT EXISTS idx_project_alerts ON project_alerts(org_id, project_id, created_at);
CREATE TABLE IF NOT EXISTS project_monitor_settings (
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    rules_json TEXT NOT NULL,
    webhook_url TEXT,
    webhook_secret_enc TEXT,
    last_evaluated_at TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id)
);
CREATE TABLE IF NOT EXISTS org_alert_states (
    org_id TEXT NOT NULL,
    alert_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    updated_by TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (org_id, alert_id)
);
CREATE TABLE IF NOT EXISTS org_alert_rules (
    rule_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    name TEXT NOT NULL,
    metric TEXT NOT NULL,
    threshold REAL,
    webhook_url TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_by TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_org_alert_rules ON org_alert_rules(org_id, created_at DESC);
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


class MonitorStore:
    def __init__(self, db_path: Optional[str] = None):
        from app.workspace.store import get_registry

        self.db_path = db_path or get_registry().db_path
        with self._conn() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = db_connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ---------------------------------------------------------------- settings
    def settings(self, org: str, pid: str) -> Dict[str, Any]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM project_monitor_settings WHERE org_id = ? AND project_id = ?",
                               (org, pid)).fetchone()
        rules = {k: dict(v) for k, v in DEFAULT_RULES.items()}
        if row:
            for k, v in json.loads(row["rules_json"] or "{}").items():
                if k in rules:
                    rules[k].update(v)
        return {"rules": rules, "webhook_url": row["webhook_url"] if row else None,
                "has_webhook_secret": bool(row and row["webhook_secret_enc"]),
                "last_evaluated_at": row["last_evaluated_at"] if row else None}

    def _secret(self, org: str, pid: str) -> Optional[str]:
        from app.connectors.crypto_keyring import decrypt

        with self._conn() as conn:
            row = conn.execute("SELECT webhook_secret_enc FROM project_monitor_settings WHERE org_id = ? AND project_id = ?",
                               (org, pid)).fetchone()
        if not row or not row["webhook_secret_enc"]:
            return None
        try:
            return decrypt(row["webhook_secret_enc"])
        except Exception:
            logger.warning("Webhook secret for %s/%s cannot be decrypted", org, pid)
            return None

    def save_settings(self, org: str, pid: str, *, rules: Optional[Dict[str, Dict[str, Any]]] = None,
                      webhook_url: Optional[str] = None, clear_webhook: bool = False) -> Dict[str, Any]:
        """Returns settings; ``webhook_secret`` is included once, when a new webhook URL is saved."""
        from app.connectors.crypto_keyring import encrypt
        from app.core.security.ssrf import is_safe_url

        current = self.settings(org, pid)
        merged = current["rules"]
        for key, value in (rules or {}).items():
            if key not in DEFAULT_RULES:
                raise ValueError(f"Unknown alert rule '{key}'.")
            for field, v in value.items():
                if field not in DEFAULT_RULES[key]:
                    raise ValueError(f"Rule '{key}' has no setting '{field}'.")
                if field == "enabled":
                    merged[key][field] = bool(v)
                else:
                    num = float(v)
                    if not (0 < num <= 100000):
                        raise ValueError(f"'{key}.{field}' must be positive.")
                    merged[key][field] = num
        new_secret: Optional[str] = None
        url, secret_enc = current["webhook_url"], None
        with self._conn() as conn:
            row = conn.execute("SELECT webhook_secret_enc FROM project_monitor_settings WHERE org_id = ? AND project_id = ?",
                               (org, pid)).fetchone()
            secret_enc = row["webhook_secret_enc"] if row else None
            if clear_webhook:
                url, secret_enc = None, None
            elif webhook_url is not None and webhook_url.strip() != (url or ""):
                candidate = webhook_url.strip()
                if not candidate.lower().startswith("https://"):
                    raise ValueError("Webhook URL must use https://.")
                safe, reason = is_safe_url(candidate)
                if not safe:
                    raise ValueError(f"Webhook URL is not allowed: {reason}")
                url = candidate
                new_secret = "whsec_" + uuid.uuid4().hex + uuid.uuid4().hex[:16]
                secret_enc = encrypt(new_secret)
            conn.execute(
                "INSERT INTO project_monitor_settings (org_id, project_id, rules_json, webhook_url, webhook_secret_enc, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(org_id, project_id) DO UPDATE SET "
                "rules_json = excluded.rules_json, webhook_url = excluded.webhook_url, "
                "webhook_secret_enc = excluded.webhook_secret_enc, updated_at = excluded.updated_at",
                (org, pid, json.dumps(merged), url, secret_enc, _now().isoformat()))
        out = self.settings(org, pid)
        if new_secret:
            out["webhook_secret"] = new_secret
        return out

    def mark_evaluated(self, org: str, pid: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO project_monitor_settings (org_id, project_id, rules_json, last_evaluated_at, updated_at) "
                "VALUES (?, ?, '{}', ?, ?) ON CONFLICT(org_id, project_id) DO UPDATE SET "
                "last_evaluated_at = excluded.last_evaluated_at", (org, pid, _now().isoformat(), _now().isoformat()))

    # ---------------------------------------------------------------- alerts
    def insert(self, org: str, pid: str, alert: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        alert_id = "alt_" + uuid.uuid4().hex[:16]
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO project_alerts (alert_id, org_id, project_id, rule, fingerprint, severity, title, "
                "detail, evidence_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (alert_id, org, pid, alert["rule"], alert["fingerprint"], alert["severity"], alert["title"],
                 alert["detail"], json.dumps(alert["evidence"], default=str), _now().isoformat()))
            if cur.rowcount == 0:
                return None
        return self.get(org, pid, alert_id)

    def get(self, org: str, pid: str, alert_id: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM project_alerts WHERE org_id = ? AND project_id = ? AND alert_id = ?",
                               (org, pid, alert_id)).fetchone()
        return _public(row) if row else None

    def list(self, org: str, pid: str, *, include_acknowledged: bool = True, limit: int = 100) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM project_alerts WHERE org_id = ? AND project_id = ?"
        if not include_acknowledged:
            sql += " AND acknowledged_at IS NULL"
        with self._conn() as conn:
            rows = conn.execute(sql + " ORDER BY created_at DESC LIMIT ?", (org, pid, limit)).fetchall()
        return [_public(r) for r in rows]

    def acknowledge(self, org: str, pid: str, alert_id: str, actor: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            conn.execute("UPDATE project_alerts SET acknowledged_at = COALESCE(acknowledged_at, ?), "
                         "acknowledged_by = COALESCE(acknowledged_by, ?) WHERE org_id = ? AND project_id = ? "
                         "AND alert_id = ?", (_now().isoformat(), actor, org, pid, alert_id))
        return self.get(org, pid, alert_id)

    def set_delivery(self, alert_id: str, status: str, error: Optional[str] = None) -> None:
        with self._conn() as conn:
            conn.execute("UPDATE project_alerts SET delivery_status = ?, delivery_error = ? WHERE alert_id = ?",
                         (status, (error or "")[:300] or None, alert_id))

    # ---------------------------------------------------------------- org-scoped alerts & rules
    def list_org_alerts(self, org: str, *, status_filter: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            proj_rows = conn.execute(
                "SELECT * FROM project_alerts WHERE org_id = ? ORDER BY created_at DESC LIMIT ?",
                (org, limit),
            ).fetchall()
            state_rows = conn.execute(
                "SELECT alert_id, status, updated_by, updated_at FROM org_alert_states WHERE org_id = ?",
                (org,),
            ).fetchall()
        states = {r["alert_id"]: dict(r) for r in state_rows}
        items: List[Dict[str, Any]] = []

        for r in proj_rows:
            p = _public(r)
            aid = p["alert_id"]
            st = states.get(aid)
            status = st["status"] if st else ("acknowledged" if p.get("acknowledged_at") else "open")
            items.append({
                "alert_id": aid,
                "source": "monitor",
                "severity": p.get("severity") or "medium",
                "title": p.get("title") or p.get("rule") or "Alert",
                "detail": p.get("detail") or "",
                "rule": p.get("rule"),
                "project_id": p.get("project_id"),
                "domain": None,
                "analysis_id": None,
                "status": status,
                "created_at": p.get("created_at"),
                "updated_at": (st["updated_at"] if st else p.get("acknowledged_at")) or p.get("created_at"),
            })

        try:
            from app.orchestration.orchestrator import orchestrator
            from app.workspace.connections import _iso_utc

            runs = orchestrator.repository.list_run_summaries(org, limit=50)
            for run in runs:
                if str(run.get("status") or "").lower() != "failed":
                    continue
                analysis_id = run.get("analysis_id")
                if not analysis_id:
                    continue
                aid = f"audit_fail:{analysis_id}"
                st = states.get(aid)
                status = st["status"] if st else "open"
                domain = run.get("domain") or run.get("website_url") or ""
                created_at = _iso_utc(run.get("completed_at") or run.get("created_at")) or _now().isoformat()
                items.append({
                    "alert_id": aid,
                    "source": "audit_failure",
                    "severity": "critical",
                    "title": f"Execution failed · {domain}" if domain else "Execution failed",
                    "detail": "The audit did not finish. Open it to see the reason or run it again.",
                    "rule": "audit_execution_failed",
                    "project_id": run.get("project_id"),
                    "domain": domain,
                    "analysis_id": analysis_id,
                    "status": status,
                    "created_at": str(created_at),
                    "updated_at": (st["updated_at"] if st else str(created_at)),
                })
        except Exception as exc:
            logger.debug("Could not load failed audits for org alerts: %s", exc)

        if status_filter and status_filter in ("open", "acknowledged", "resolved"):
            items = [i for i in items if i["status"] == status_filter]
        items.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
        return items[:limit]

    def set_org_alert_status(self, org: str, alert_id: str, status: str, actor: str) -> Dict[str, Any]:
        clean_status = status.strip().lower()
        if clean_status not in ("open", "acknowledged", "resolved"):
            raise ValueError("status must be one of: open, acknowledged, resolved")
        now = _now().isoformat()
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO org_alert_states (org_id, alert_id, status, updated_by, updated_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(org_id, alert_id) DO UPDATE SET status=excluded.status, "
                "updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                (org, alert_id, clean_status, actor, now),
            )
            if clean_status in ("acknowledged", "resolved"):
                conn.execute(
                    "UPDATE project_alerts SET acknowledged_at = COALESCE(acknowledged_at, ?), "
                    "acknowledged_by = COALESCE(acknowledged_by, ?) WHERE org_id = ? AND alert_id = ?",
                    (now, actor, org, alert_id),
                )
        return {"alert_id": alert_id, "status": clean_status, "updated_by": actor, "updated_at": now}

    def list_org_rules(self, org: str) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM org_alert_rules WHERE org_id = ? ORDER BY created_at DESC",
                (org,),
            ).fetchall()
        return [{**dict(r), "enabled": bool(r["enabled"])} for r in rows]

    def create_org_rule(
        self,
        org: str,
        *,
        name: str,
        metric: str,
        threshold: Optional[float] = None,
        webhook_url: Optional[str] = None,
        actor: str = "",
    ) -> Dict[str, Any]:
        clean_name = (name or "").strip()[:120]
        clean_metric = (metric or "").strip()[:80]
        if not clean_name or not clean_metric:
            raise ValueError("Rule name and metric are required.")
        clean_webhook: Optional[str] = None
        if webhook_url and webhook_url.strip():
            from app.core.security.ssrf import is_safe_url
            url = webhook_url.strip()[:500]
            safe, reason = is_safe_url(url)
            if not safe:
                raise ValueError(f"Webhook URL is not allowed: {reason}")
            clean_webhook = url
        rule_id = f"arule_{uuid.uuid4().hex[:12]}"
        now = _now().isoformat()
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO org_alert_rules (rule_id, org_id, name, metric, threshold, webhook_url, enabled, created_by, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)",
                (rule_id, org, clean_name, clean_metric, threshold, clean_webhook, actor, now),
            )
        return {
            "rule_id": rule_id,
            "org_id": org,
            "name": clean_name,
            "metric": clean_metric,
            "threshold": threshold,
            "webhook_url": clean_webhook,
            "enabled": True,
            "created_by": actor,
            "created_at": now,
        }

    def delete_org_rule(self, org: str, rule_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute(
                "DELETE FROM org_alert_rules WHERE org_id = ? AND rule_id = ?",
                (org, rule_id),
            )
            return cur.rowcount > 0


def _public(row: sqlite3.Row) -> Dict[str, Any]:
    out = dict(row)
    out["evidence"] = json.loads(out.pop("evidence_json") or "{}")
    return out


_store: Optional[MonitorStore] = None


def get_monitor_store() -> MonitorStore:
    global _store
    from app.workspace.store import get_registry

    path = get_registry().db_path
    if _store is None or _store.db_path != path:
        _store = MonitorStore(path)
    return _store


# ------------------------------------------------------------------------------ rules
def _check(rule: str, status: str, reason: str) -> Dict[str, Any]:
    return {"rule": rule, "status": status, "reason": reason}


def _audit_rules(org: str, project: Dict[str, Any], rules: Dict[str, Any], alerts: List[Dict], checks: List[Dict]) -> None:
    from app.workspace.connections import audits_for_hosts

    if not rules["site_health_drop"]["enabled"]:
        return
    hosts = [d["hostname"] for d in project.get("domains") or []] or [project["primary_domain"]]
    rows = [r for r in audits_for_hosts(org, hosts, limit=10, project_id=project.get("project_id"))
            if str(r.get("status") or "").lower() == "completed" and r.get("score_overall") is not None]
    if len(rows) < 2:
        checks.append(_check("site_health_drop", MeasurementStatus.NOT_MEASURED.value,
                             "Needs two completed audits with a score."))
        return
    cur, prev = rows[0], rows[1]
    delta = round(float(cur["score_overall"]) - float(prev["score_overall"]), 1)
    checks.append(_check("site_health_drop", "EVALUATED", f"Change {delta:+} points between the last two audits."))
    if delta <= -rules["site_health_drop"]["threshold"]:
        alerts.append({
            "rule": "site_health_drop", "severity": "high" if delta <= -2 * rules["site_health_drop"]["threshold"] else "medium",
            "fingerprint": f"site_health_drop:{prev['analysis_id']}:{cur['analysis_id']}",
            "title": f"Site health fell {abs(delta)} points",
            "detail": f"Score went from {prev['score_overall']} to {cur['score_overall']} between audits.",
            "evidence": {"previous": {"analysis_id": prev["analysis_id"], "score": prev["score_overall"],
                                      "completed_at": prev.get("completed_at")},
                         "current": {"analysis_id": cur["analysis_id"], "score": cur["score_overall"],
                                     "completed_at": cur.get("completed_at")}},
        })


def _ai_rules(org: str, project: Dict[str, Any], rules: Dict[str, Any], alerts: List[Dict], checks: List[Dict]) -> None:
    from app.workspace import competitive

    wanted = [r for r in ("ai_visibility_drop", "competitor_overtook", "lost_ai_citation") if rules[r]["enabled"]]
    if not wanted:
        return
    found, _ = competitive.benchmarks(org, project, 2)
    if len(found) < 2:
        for r in wanted:
            checks.append(_check(r, MeasurementStatus.NOT_MEASURED.value, "Needs two audits with live AI answers."))
        return
    (cur_audit, cur_bench), (prev_audit, prev_bench) = found[0], found[1]
    cur = competitive.choice_share(org, project, loaded=found[0])
    prev = competitive.choice_share(org, project, loaded=found[1])
    pair = f"{prev_audit['analysis_id']}:{cur_audit['analysis_id']}"
    own_cur = next(r for r in cur["rows"] if r["is_self"])
    own_prev = next(r for r in prev["rows"] if r["is_self"])
    audits = {"previous": {"analysis_id": prev_audit["analysis_id"], "answers": prev["answers"]},
              "current": {"analysis_id": cur_audit["analysis_id"], "answers": cur["answers"]}}

    if "ai_visibility_drop" in wanted:
        delta = round((own_cur["presence_rate_pct"] or 0) - (own_prev["presence_rate_pct"] or 0), 1)
        checks.append(_check("ai_visibility_drop", "EVALUATED", f"Presence change {delta:+} points."))
        if delta <= -rules["ai_visibility_drop"]["threshold"]:
            alerts.append({
                "rule": "ai_visibility_drop", "severity": "high", "fingerprint": f"ai_visibility_drop:{pair}",
                "title": f"You appear in {abs(delta)} points fewer AI answers",
                "detail": f"Presence went from {own_prev['presence_rate_pct']}% to {own_cur['presence_rate_pct']}% "
                          f"of live AI answers.",
                "evidence": {**audits, "presence_previous": own_prev["presence_rate_pct"],
                             "presence_current": own_cur["presence_rate_pct"]},
            })
    if "competitor_overtook" in wanted:
        checks.append(_check("competitor_overtook", "EVALUATED", "Compared choice share of tracked competitors."))
        prev_map = {r["hostname"]: r for r in prev["rows"]}
        for row in cur["rows"]:
            before = prev_map.get(row["hostname"])
            if row["is_self"] or not before:
                continue
            if (row["answers_present"] > own_cur["answers_present"]
                    and before["answers_present"] <= own_prev["answers_present"]):
                alerts.append({
                    "rule": "competitor_overtook", "severity": "medium",
                    "fingerprint": f"competitor_overtook:{row['hostname']}:{pair}",
                    "title": f"{row['name']} now appears in more AI answers than you",
                    "detail": f"{row['name']}: {row['choice_share_pct']}% choice share vs your "
                              f"{own_cur['choice_share_pct']}% (before: {before['choice_share_pct']}% vs "
                              f"{own_prev['choice_share_pct']}%).",
                    "evidence": {**audits, "competitor": row["hostname"],
                                 "competitor_share": [before["choice_share_pct"], row["choice_share_pct"]],
                                 "own_share": [own_prev["choice_share_pct"], own_cur["choice_share_pct"]]},
                })
    if "lost_ai_citation" in wanted:
        domain = project["primary_domain"]

        def cited(bench):
            out = {}
            for e in bench.get("evaluations") or []:
                if competitive._is_live(e) and any(competitive._matches(h, domain) for h in competitive._sources(e)):
                    out[(str(e.get("query_text")), str(e.get("engine_name") or e.get("engine_id")))] = True
            return out

        def asked(bench):
            return {(str(e.get("query_text")), str(e.get("engine_name") or e.get("engine_id")))
                    for e in bench.get("evaluations") or [] if competitive._is_live(e)}

        before, now_cited, now_asked = cited(prev_bench), cited(cur_bench), asked(cur_bench)
        lost = sorted(k for k in before if k in now_asked and k not in now_cited)
        checks.append(_check("lost_ai_citation", "EVALUATED",
                             f"{len(lost)} question/engine pair(s) lost a citation (only pairs asked both times count)."))
        if lost:
            alerts.append({
                "rule": "lost_ai_citation", "severity": "medium", "fingerprint": f"lost_ai_citation:{pair}",
                "title": f"AI engines stopped citing you for {len(lost)} question(s)",
                "detail": "; ".join(f"“{q}” on {eng}" for q, eng in lost[:5]) + (" …" if len(lost) > 5 else ""),
                "evidence": {**audits, "lost": [{"query": q, "engine": eng} for q, eng in lost]},
            })


def _search_rule(org: str, project: Dict[str, Any], rules: Dict[str, Any], alerts: List[Dict], checks: List[Dict]) -> None:
    from app.workspace import search_performance

    if not rules["search_clicks_drop"]["enabled"]:
        return
    try:
        data = search_performance.build(org, project, 28)
    except Exception as exc:
        checks.append(_check("search_clicks_drop", MeasurementStatus.FAILED.value, str(exc)[:200]))
        return
    kpi = next((k for k in (data.get("kpis") or {}).get("search") or [] if k["envelope"]["metric_id"] == "search.clicks"), None)
    if not kpi or kpi["envelope"]["measurement_status"] not in ("MEASURED", "STALE") or kpi.get("change_pct") is None:
        checks.append(_check("search_clicks_drop", MeasurementStatus.NOT_MEASURED.value,
                             "Needs Search Console data for this and the previous 28 days."))
        return
    checks.append(_check("search_clicks_drop", "EVALUATED", f"Clicks change {kpi['change_pct']:+}%."))
    if kpi["change_pct"] <= -rules["search_clicks_drop"]["threshold"]:
        snap = (data["sources"]["google_search_console"].get("snapshot") or {})
        alerts.append({
            "rule": "search_clicks_drop", "severity": "high" if kpi["change_pct"] <= -40 else "medium",
            "fingerprint": f"search_clicks_drop:{snap.get('snapshot_id') or snap.get('period_end') or _now().date()}",
            "title": f"Organic clicks fell {abs(kpi['change_pct'])}%",
            "detail": f"{kpi['envelope']['value']} clicks in the last 28 days vs {kpi['previous']} before.",
            "evidence": {"current": kpi["envelope"]["value"], "previous": kpi["previous"],
                         "period_end": snap.get("period_end"), "snapshot_id": snap.get("snapshot_id")},
        })


def _traffic_rule(org: str, project: Dict[str, Any], rules: Dict[str, Any], alerts: List[Dict], checks: List[Dict]) -> None:
    from app.workspace import ai_traffic
    from app.workspace.store import get_registry

    rule = rules["ai_traffic_drop"]
    if not rule["enabled"]:
        return
    keys = get_registry().list_site_keys(org, project["project_id"])
    data = ai_traffic.build({**project, "org_id": org}, keys, period_days=7)
    if data["status"] != "MEASURED":
        checks.append(_check("ai_traffic_drop", data["status"], data.get("reason") or ""))
        return
    k = data["kpis"]["ai_sessions"]
    if (k["previous"] or 0) < rule["min_sessions"]:
        checks.append(_check("ai_traffic_drop", "EVALUATED",
                             f"Previous week had {k['previous']} AI sessions; below the {int(rule['min_sessions'])} minimum."))
        return
    checks.append(_check("ai_traffic_drop", "EVALUATED", f"AI sessions change {k['change_pct']:+}%."))
    if k["change_pct"] is not None and k["change_pct"] <= -rule["threshold"]:
        week = data["window"]["start"][:10]
        alerts.append({
            "rule": "ai_traffic_drop", "severity": "medium", "fingerprint": f"ai_traffic_drop:{week}",
            "title": f"AI-referred visits fell {abs(k['change_pct'])}% this week",
            "detail": f"{k['value']} AI sessions in the last 7 days vs {k['previous']} the week before.",
            "evidence": {"current": k["value"], "previous": k["previous"], "window": data["window"]},
        })


def _tracked_prompt_rules(org: str, project: Dict[str, Any], rules: Dict[str, Any], alerts: List[Dict], checks: List[Dict]) -> None:
    """Rules over AI visibility monitoring observations (only valid observations are compared)."""
    from app.ai_visibility import metrics as aiv

    pid = project["project_id"]
    if rules["prompt_visibility_lost"]["enabled"]:
        recent = (_now() - timedelta(days=7)).isoformat()
        pairs = [p for p in aiv.latest_transitions(org, pid) if p["current"]["observed_at"] >= recent]
        if not pairs:
            checks.append(_check("prompt_visibility_lost", MeasurementStatus.NOT_MEASURED.value,
                                 "Needs two valid observations of the same tracked prompt on the same engine."))
        else:
            lost = [p for p in pairs if p["previous"].get("brand_mentioned") and not p["current"].get("brand_mentioned")]
            checks.append(_check("prompt_visibility_lost", "EVALUATED",
                                 f"{len(lost)} of {len(pairs)} recently re-observed prompt/engine slot(s) lost the mention."))
            if lost:
                ids = sorted(p["current"]["observation_id"] for p in lost)
                alerts.append({
                    "rule": "prompt_visibility_lost", "severity": "high" if len(lost) >= 3 else "medium",
                    "fingerprint": "prompt_visibility_lost:" + hashlib.sha256(",".join(ids).encode()).hexdigest()[:20],
                    "title": f"AI answers stopped mentioning you for {len(lost)} tracked prompt(s)",
                    "detail": "; ".join(f"“{p['current']['prompt_text']}” on {p['current']['engine_key']}"
                                        for p in lost[:5]) + (" …" if len(lost) > 5 else ""),
                    "evidence": {"lost": [{"prompt_id": p["current"]["prompt_id"], "engine": p["current"]["engine_key"],
                                           "location": p["current"]["location_key"],
                                           "previous_observation_id": p["previous"]["observation_id"],
                                           "current_observation_id": p["current"]["observation_id"]} for p in lost]},
                })
    if rules["engine_visibility_decline"]["enabled"]:
        cmp = aiv.compare(org, project, "week")
        threshold = rules["engine_visibility_decline"]["threshold"]
        measured = [e for e in cmp["engines"] if e["change_pts"] is not None]
        if not measured:
            checks.append(_check("engine_visibility_decline", MeasurementStatus.NOT_MEASURED.value,
                                 "Needs the same prompts observed on an engine last week and this week."))
        else:
            checks.append(_check("engine_visibility_decline", "EVALUATED", f"Compared {len(measured)} engine(s) week over week."))
            for e in measured:
                if e["change_pts"] <= -threshold and e["current"]["denominator"] >= aiv.MIN_MATCHED_FOR_DECLINE:
                    alerts.append({
                        "rule": "engine_visibility_decline", "severity": "medium",
                        "fingerprint": f"engine_visibility_decline:{cmp['windows']['current']['start'][:10]}:{e['engine_key']}",
                        "title": f"{e['name']} mentions you {abs(e['change_pts'])} points less than last week",
                        "detail": f"Mention rate {e['previous']['value']}% → {e['current']['value']}% on the same "
                                  f"{e['current']['denominator']} prompt/location slot(s).",
                        "evidence": {"engine": e["engine_key"], "previous": e["previous"], "current": e["current"],
                                     "windows": cmp["windows"]},
                    })


def _rank_rules(org: str, project: Dict[str, Any], rules: Dict[str, Any], alerts: List[Dict], checks: List[Dict]) -> None:
    """Compare each tracked keyword's last two position checks. One alert per rule per batch of checks.

    A keyword already reported for its latest check is not reported again, so a tracking run that finishes
    over several hours never repeats a drop in a later alert.
    """
    from app.research import rank_tracking

    wanted = [r for r in ("rank_drop", "lost_top10") if rules[r]["enabled"]]
    if not wanted:
        return
    mv = [m for m in rank_tracking.moves(org, project["project_id"]) if m["previous"] is not None]
    if not mv:
        for r in wanted:
            checks.append(_check(r, MeasurementStatus.NOT_MEASURED.value,
                                 "Needs two position checks of a tracked keyword that ranked in the top 100."))
        return
    reported: set = set()
    for a in get_monitor_store().list(org, project["project_id"], limit=200):
        if a["rule"] in ("rank_drop", "lost_top10"):
            reported.update((a["rule"], c) for c in (a.get("evidence") or {}).get("check_ids") or [])

    def emit(rule: str, hits: List[Dict[str, Any]], title: str, detail_fn) -> None:
        hits = [m for m in hits if (rule, m["check_id"]) not in reported]
        if not hits:
            return
        ids = sorted(m["check_id"] for m in hits)
        worst = min(m["change"] for m in hits)
        alerts.append({
            "rule": rule, "severity": "high" if len(hits) >= 5 or worst <= -20 else "medium",
            "fingerprint": f"{rule}:" + hashlib.sha256(",".join(ids).encode()).hexdigest()[:20],
            "title": title.format(n=len(hits), s="" if len(hits) == 1 else "s"),
            "detail": "; ".join(detail_fn(m) for m in hits[:5]) + (" …" if len(hits) > 5 else ""),
            "evidence": {"check_ids": ids, "source": "Position Tracking (DataForSEO live Google SERP, top 100)",
                         "keywords": [{k: m[k] for k in ("keyword", "country", "previous", "current", "change", "url",
                                                          "previous_checked_at", "checked_at")} for m in hits]},
        })

    def pos(p: Optional[int]) -> str:
        return ">100" if p is None else str(p)

    if "rank_drop" in wanted:
        threshold = rules["rank_drop"]["threshold"]
        drops = sorted((m for m in mv if m["change"] <= -threshold), key=lambda m: m["change"])
        checks.append(_check("rank_drop", "EVALUATED",
                             f"{len(drops)} of {len(mv)} keyword(s) lost {threshold:g}+ positions since the previous check."))
        emit("rank_drop", drops, "{n} tracked keyword{s} dropped in Google",
             lambda m: f"“{m['keyword']}” {pos(m['previous'])} → {pos(m['current'])}")
    if "lost_top10" in wanted:
        lost = [m for m in mv if m["previous"] <= 10 and (m["current"] is None or m["current"] > 10)]
        checks.append(_check("lost_top10", "EVALUATED", f"{len(lost)} keyword(s) left the top 10 since the previous check."))
        emit("lost_top10", lost, "{n} keyword{s} fell out of the Google top 10",
             lambda m: f"“{m['keyword']}” {m['previous']} → {pos(m['current'])}")


def evaluate(org: str, project: Dict[str, Any], *, deliver: bool = True) -> Dict[str, Any]:
    store = get_monitor_store()
    settings = store.settings(org, project["project_id"])
    rules = settings["rules"]
    alerts: List[Dict[str, Any]] = []
    checks: List[Dict[str, Any]] = []
    for fn in (_audit_rules, _ai_rules, _search_rule, _traffic_rule, _tracked_prompt_rules, _rank_rules):
        try:
            fn(org, project, rules, alerts, checks)
        except Exception as exc:  # one broken source must not hide the others
            logger.warning("Monitor rule %s failed for %s", fn.__name__, project["project_id"], exc_info=True)
            checks.append(_check(fn.__name__.strip("_"), MeasurementStatus.FAILED.value, str(exc)[:200]))
    created = [a for a in (store.insert(org, project["project_id"], a) for a in alerts) if a]
    store.mark_evaluated(org, project["project_id"])
    if deliver and created:
        for alert in created:
            deliver_alert(org, project, alert)
    return {"created": created, "checks": checks}


def evaluate_if_due(org: str, project: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    last = get_monitor_store().settings(org, project["project_id"])["last_evaluated_at"]
    if last and _now() - datetime.fromisoformat(last) < EVAL_MIN_INTERVAL:
        return None
    return evaluate(org, project)


# ------------------------------------------------------------------------------ delivery
def sign(body: bytes, secret: str, timestamp: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def _post(url: str, body: bytes, headers: Dict[str, str]) -> int:
    from app.core.security.safe_http import safe_client

    with safe_client(timeout=DELIVERY_TIMEOUT_S, follow_redirects=False) as client:
        return client.post(url, content=body, headers=headers).status_code


def deliver_alert(org: str, project: Dict[str, Any], alert: Dict[str, Any], *, test: bool = False) -> Dict[str, Any]:
    from app.core.security.ssrf import is_safe_url

    store = get_monitor_store()
    settings = store.settings(org, project["project_id"])
    url, secret = settings["webhook_url"], store._secret(org, project["project_id"])
    if not url or not secret:
        return {"status": "NOT_CONFIGURED"}
    safe, reason = is_safe_url(url)  # re-checked at send time: DNS may have changed since saving
    if not safe:
        if not test:
            store.set_delivery(alert["alert_id"], "BLOCKED", reason)
        return {"status": "BLOCKED", "error": reason}
    payload = {"type": "dristik.alert" if not test else "dristik.test", "project": {
        "project_id": project["project_id"], "domain": project["primary_domain"]},
        "alert": {k: alert.get(k) for k in ("alert_id", "rule", "severity", "title", "detail", "evidence", "created_at")}}
    body = json.dumps(payload, default=str).encode()
    ts = str(int(_now().timestamp()))
    headers = {"Content-Type": "application/json", "X-Dristik-Timestamp": ts,
               "X-Dristik-Signature": sign(body, secret, ts),
               "X-Dristik-Idempotency-Key": alert.get("alert_id") or "test"}
    try:
        code = _post(url, body, headers)
        status, error = ("DELIVERED", None) if 200 <= code < 300 else ("FAILED", f"HTTP {code}")
    except Exception as exc:
        status, error = "FAILED", type(exc).__name__
    if not test:
        store.set_delivery(alert["alert_id"], status, error)
    return {"status": status, "error": error}


def run_all_due(limit: int = 50) -> int:
    """Scheduler entry: evaluate every active project that is due. Returns projects evaluated."""
    from app.workspace.store import get_registry

    done = 0
    for project in get_registry().all_active_projects(limit=limit * 4):
        if done >= limit:
            break
        try:
            if evaluate_if_due(project["org_id"], project) is not None:
                done += 1
        except Exception:
            logger.warning("Monitoring failed for %s", project.get("project_id"), exc_info=True)
    return done
