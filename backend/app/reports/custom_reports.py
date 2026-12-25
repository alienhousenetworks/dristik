"""Modular Custom Report Builder & Scheduled Email Delivery.

Composes typed report widgets directly from existing workspace services
(reusing GSC+GA4 Search Performance, AI Traffic, Position Tracking, KPIs,
and Local Hub with zero duplicate queries) and persists report definitions,
schedules, and delivery runs per ``(org_id, project_id)``.
"""
from __future__ import annotations

import html
import json
import os
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx

from app.workspace.store import get_registry

def _catalog() -> List[Dict[str, str]]:
    from app.reports.sections import catalog

    return catalog()


WIDGET_CATALOG: List[Dict[str, str]] = _catalog()


def _db() -> sqlite3.Connection:
    conn = db_connect(get_registry().db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS report_definitions (
            report_id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            name TEXT NOT NULL,
            widgets_json TEXT NOT NULL,
            period_days INTEGER NOT NULL DEFAULT 28,
            schedule_cadence TEXT NOT NULL DEFAULT 'none',
            recipients_json TEXT NOT NULL DEFAULT '[]',
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS report_runs (
            run_id TEXT PRIMARY KEY,
            report_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            status TEXT NOT NULL,
            delivery_channel TEXT NOT NULL,
            recipients_json TEXT NOT NULL DEFAULT '[]',
            rendered_html TEXT,
            error TEXT,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_report_defs ON report_definitions(org_id, project_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_report_runs ON report_runs(org_id, report_id, created_at DESC)")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(report_definitions)").fetchall()}
    if "last_run_at" not in cols:
        conn.execute("ALTER TABLE report_definitions ADD COLUMN last_run_at TEXT")
    return conn


def list_definitions(org_id: str, project_id: str) -> List[Dict[str, Any]]:
    conn = _db()
    try:
        rows = conn.execute(
            "SELECT * FROM report_definitions WHERE org_id = ? AND project_id = ? ORDER BY updated_at DESC",
            (org_id, project_id),
        ).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d["widgets"] = json.loads(d.pop("widgets_json") or "[]")
        d["recipients"] = json.loads(d.pop("recipients_json") or "[]")
        out.append(d)
    return out


def save_definition(
    org_id: str,
    project_id: str,
    *,
    name: str,
    widgets: List[str],
    period_days: int = 28,
    schedule_cadence: str = "none",
    recipients: Optional[List[str]] = None,
    user_id: str = "",
    report_id: Optional[str] = None,
) -> Dict[str, Any]:
    valid_ids = {w["widget_id"] for w in WIDGET_CATALOG}
    clean_widgets = [w for w in widgets if w in valid_ids]
    if not clean_widgets:
        raise ValueError("Select at least one valid report widget.")
    rid = report_id or f"rpt_{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc).isoformat()
    cadence = schedule_cadence if schedule_cadence in ("none", "daily", "weekly", "monthly") else "none"
    recips = [e.strip() for e in (recipients or []) if e and "@" in e]
    conn = _db()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO report_definitions (report_id, org_id, project_id, name, widgets_json, period_days, "
            "schedule_cadence, recipients_json, created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (rid, org_id, project_id, (name or "Executive Report").strip()[:120], json.dumps(clean_widgets),
             int(period_days), cadence, json.dumps(recips), user_id, now, now),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "report_id": rid, "project_id": project_id, "name": (name or "Executive Report").strip()[:120],
        "widgets": clean_widgets, "period_days": int(period_days), "schedule_cadence": cadence,
        "recipients": recips, "updated_at": now,
    }


def _resolve_widget(widget_id: str, org_id: str, project: Dict[str, Any], period_days: int) -> Dict[str, Any]:
    """A structured, evidence-labelled section (see ``app.reports.sections``). Never spends provider credits."""
    from app.reports.sections import build

    return build(widget_id, org_id, project, period_days)


STATUS_LABEL = {
    "MEASURED": "Measured", "OBSERVED": "Observed", "ESTIMATED": "Third-party estimate", "DERIVED": "Derived",
    "NOT_CONNECTED": "Not connected", "NOT_CONFIGURED": "Not set up", "NOT_MEASURED": "No data yet", "FAILED": "Failed",
    "BUDGET_EXCEEDED": "Budget reached", "UNAVAILABLE": "Unavailable", "STALE": "Stale",
}
SEVERITY_COLOR = {"good": "#15803d", "warn": "#b45309", "bad": "#b91c1c", "info": "#475569"}


def _fmt(value: Any) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)


def highlights(sections: List[Dict[str, Any]], limit: int = 8) -> List[Dict[str, Any]]:
    """The report's headline: problems first, then wins, each tagged with its section."""
    order = {"bad": 0, "warn": 1, "good": 2}
    items = [{**f, "section": s["title"]} for s in sections for f in s.get("findings") or [] if f.get("severity") in order]
    return sorted(items, key=lambda f: order[f["severity"]])[:limit]


def _highlights_html(sections: List[Dict[str, Any]]) -> str:
    items = highlights(sections)
    missing = [s["title"] for s in sections if s.get("status") not in ("MEASURED", "OBSERVED", "ESTIMATED", "DERIVED", "STALE")]
    if not items and not missing:
        return ""
    e = html.escape
    rows = "".join(f"<li style='margin:3px 0;'><span style='color:{SEVERITY_COLOR[f['severity']]};font-weight:600;'>"
                   f"{'Needs attention' if f['severity'] == 'bad' else 'Watch' if f['severity'] == 'warn' else 'Win'}</span> · "
                   f"{e(f['text'])} <span style='color:#94a3b8;'>({e(f['section'])})</span></li>" for f in items)
    gap = (f"<p style='font-size:11px;color:#64748b;margin:8px 0 0;'>No data yet for: {e(', '.join(missing))}. "
           f"These sections explain what to connect or run.</p>") if missing else ""
    return (f"<section style='margin:18px 0;padding:14px 16px;background:#f8fafc;border-radius:8px;'>"
            f"<h2 style='margin:0 0 6px;font-size:15px;'>Highlights</h2><ul style='margin:0;padding-left:18px;font-size:12px;'>"
            f"{rows}</ul>{gap}</section>")


def _section_html(sec: Dict[str, Any], accent: str) -> str:
    e = html.escape
    status = sec.get("status") or "NOT_MEASURED"
    badge = (f"<span style='font-size:10px;padding:2px 6px;border-radius:9px;background:#f1f5f9;color:#334155;'>"
             f"{e(STATUS_LABEL.get(status, status))}</span>")
    parts = [f"<section style='margin:18px 0;padding:16px;border:1px solid #e2e8f0;border-radius:8px;page-break-inside:avoid;'>"
             f"<h2 style='margin:0 0 10px 0;color:{accent};font-size:16px;'>{e(sec.get('title') or '')} {badge}</h2>"]
    if sec.get("reason"):
        parts.append(f"<p style='margin:0 0 8px;color:#64748b;font-size:12px;'>{e(sec['reason'])}</p>")
    if sec.get("kpis"):
        tiles = []
        for k in sec["kpis"]:
            delta = ""
            if isinstance(k.get("delta"), (int, float)):
                up = k["delta"] > 0
                good = up if k.get("good_when", "up") == "up" else not up
                color = "#15803d" if good else "#b91c1c"
                delta = (f"<div style='font-size:11px;color:{color};'>{'▲' if up else '▼'} {abs(k['delta']):g}"
                         f"{e(' pts' if k.get('delta_unit') == 'pts' else '%')} vs previous</div>")
            unit = f"<span style='font-size:12px;color:#64748b;'> {e(k['unit'])}</span>" if k.get("unit") and k.get("value") is not None else ""
            note = f"<div style='font-size:10px;color:#94a3b8;'>{e(k['note'])}</div>" if k.get("note") else ""
            tiles.append(f"<td style='padding:8px 10px;border:1px solid #e2e8f0;vertical-align:top;'>"
                         f"<div style='font-size:11px;color:#64748b;'>{e(k['label'])}</div>"
                         f"<div style='font-size:18px;font-weight:600;'>{e(_fmt(k.get('value')))}{unit}</div>{delta}{note}</td>")
        rows = [tiles[i:i + 4] for i in range(0, len(tiles), 4)]
        parts.append("<table style='border-collapse:collapse;width:100%;margin-bottom:10px;'>"
                     + "".join(f"<tr>{''.join(r)}</tr>" for r in rows) + "</table>")
    for f in sec.get("findings") or []:
        color = SEVERITY_COLOR.get(f.get("severity"), "#475569")
        parts.append(f"<div style='font-size:12px;margin:3px 0;padding-left:8px;border-left:3px solid {color};'>{e(f['text'])}</div>")
    for t in sec.get("tables") or []:
        if not t.get("rows"):
            continue
        head = "".join(f"<th style='text-align:{c['align']};padding:4px 6px;border-bottom:1px solid #cbd5e1;font-size:11px;"
                       f"color:#475569;'>{e(c['label'])}</th>" for c in t["columns"])
        body = "".join("<tr>" + "".join(f"<td style='text-align:{c['align']};padding:4px 6px;border-bottom:1px solid #f1f5f9;"
                                         f"font-size:11px;'>{e(_fmt(r.get(c['key'])))}</td>" for c in t["columns"]) + "</tr>"
                       for r in t["rows"])
        more = (f"<div style='font-size:10px;color:#94a3b8;'>Showing {len(t['rows'])} of {t['total']}.</div>"
                if t.get("total") and t["total"] > len(t["rows"]) else "")
        parts.append(f"<h3 style='font-size:12px;margin:12px 0 4px;'>{e(t['title'])}</h3>"
                     f"<table style='border-collapse:collapse;width:100%;'><tr>{head}</tr>{body}</table>{more}")
    ev = sec.get("evidence") or {}
    if ev.get("source") or ev.get("method"):
        parts.append(f"<p style='margin:10px 0 0;font-size:10px;color:#94a3b8;'>Evidence: {e(str(ev.get('class') or ''))}"
                     f"{' · ' + e(ev['source']) if ev.get('source') else ''}"
                     f"{' · as of ' + e(str(ev['as_of'])[:16]) if ev.get('as_of') else ''}"
                     f"{'<br/>' + e(str(ev['method'])[:400]) if ev.get('method') else ''}</p>")
    parts.append("</section>")
    return "".join(parts)


def render_report(org_id: str, project: Dict[str, Any], report_id: str) -> Dict[str, Any]:
    """Compose all configured widgets into a white-labeled HTML report and store a run record."""
    from app.identity.tenancy.white_label import get_persisted_white_label

    conn = _db()
    try:
        row = conn.execute(
            "SELECT * FROM report_definitions WHERE report_id = ? AND org_id = ? AND project_id = ?",
            (report_id, org_id, project["project_id"]),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        raise ValueError("Report definition not found.")

    widgets = json.loads(row["widgets_json"] or "[]")
    period_days = int(row["period_days"] or 28)
    sections = [_resolve_widget(wid, org_id, project, period_days) for wid in widgets]
    wl = get_persisted_white_label(org_id)
    brand = html.escape(str(wl.get("brand_name") or "Dristik AI"))
    accent = html.escape(str(wl.get("primary_color") or "#38bdf8"))
    footer = html.escape(str(wl.get("footer_text") or "Powered by Dristik Intelligence Engine"))
    title = html.escape(str(row["name"]))
    domain = html.escape(str(project["primary_domain"]))

    sec_html = [_highlights_html(sections)] + [_section_html(sec, accent) for sec in sections]

    full_html = (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{title} — {domain}</title></head>"
        f"<body style='font-family:system-ui,sans-serif;max-width:900px;margin:0 auto;padding:24px;color:#0f172a;'>"
        f"<header style='border-bottom:2px solid {accent};padding-bottom:12px;'>"
        f"<div style='font-size:12px;color:#64748b;'>{brand}</div>"
        f"<h1 style='margin:4px 0 0 0;font-size:22px;'>{title} — {domain}</h1>"
        f"<div style='font-size:12px;color:#64748b;'>Period: last {period_days} days · Generated {datetime.now(timezone.utc).isoformat()}</div>"
        f"</header>{''.join(sec_html)}"
        f"<footer style='margin-top:32px;font-size:11px;color:#64748b;border-top:1px solid #e2e8f0;padding-top:12px;'>{footer}</footer>"
        f"</body></html>"
    )
    return {
        "report_id": report_id,
        "name": row["name"],
        "domain": project["primary_domain"],
        "period_days": period_days,
        "sections": sections,
        "highlights": highlights(sections),
        "html": full_html,
    }


def _send_email_via_configured_transport(recipients: List[str], subject: str, html_body: str) -> tuple[bool, str]:
    resend_key = (os.getenv("RESEND_API_KEY") or "").strip()
    if resend_key:
        sender = (os.getenv("RESEND_FROM_EMAIL") or "reports@dristik.ai").strip()
        try:
            with httpx.Client(timeout=15.0) as http:
                resp = http.post(
                    "https://api.resend.com/emails",
                    headers={"Authorization": f"Bearer {resend_key}", "Content-Type": "application/json"},
                    json={"from": sender, "to": recipients, "subject": subject, "html": html_body},
                )
            if 200 <= resp.status_code < 300:
                return True, "resend"
            return False, f"Resend HTTP {resp.status_code}"
        except Exception as exc:
            return False, f"Resend error: {type(exc).__name__}"

    from app.core.notifications import notify

    # One message each, so recipients do not see each other's addresses.
    failed = {}
    for recipient in recipients:
        result = notify(subject=subject, body="This message is best viewed as HTML.", html=html_body,
                        to_email=recipient, event="report_email")
        if result["delivery_status"] == "not_configured":
            return False, "smtp_not_configured"
        if result["delivery_status"] != "sent":
            failed[recipient] = result["detail"]
    if failed:
        return False, f"SMTP failed for {len(failed)} of {len(recipients)} recipient(s): {next(iter(failed.values()))}"
    return True, "smtp"


def run_and_deliver(org_id: str, project: Dict[str, Any], report_id: str, recipients: Optional[List[str]] = None) -> Dict[str, Any]:
    """Generate a custom report, optionally email it via SMTP/Resend, and log the run."""
    rendered = render_report(org_id, project, report_id)
    run_id = f"rrun_{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc).isoformat()
    recips = recipients or []
    status = "GENERATED"
    channel = "in_app"
    error: Optional[str] = None

    if recips:
        ok, info = _send_email_via_configured_transport(
            recips,
            f"{rendered['name']} — {project['primary_domain']}",
            rendered["html"],
        )
        channel = info
        if ok:
            status = "DELIVERED"
        else:
            status = "DELIVERY_FAILED"
            error = info

    conn = _db()
    try:
        conn.execute(
            "INSERT INTO report_runs (run_id, report_id, org_id, project_id, status, delivery_channel, "
            "recipients_json, rendered_html, error, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, report_id, org_id, project["project_id"], status, channel, json.dumps(recips),
             rendered["html"], error, now),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "run_id": run_id,
        "report_id": report_id,
        "status": status,
        "delivery_channel": channel,
        "recipients": recips,
        "error": error,
        "created_at": now,
        "name": rendered["name"],
        "period_days": rendered["period_days"],
        "sections": rendered["sections"],
        "highlights": rendered["highlights"],
        "html": rendered["html"],
    }


def list_runs(org_id: str, report_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    conn = _db()
    try:
        rows = conn.execute(
            "SELECT run_id, report_id, status, delivery_channel, recipients_json, error, created_at "
            "FROM report_runs WHERE org_id = ? AND report_id = ? ORDER BY created_at DESC LIMIT ?",
            (org_id, report_id, limit),
        ).fetchall()
    finally:
        conn.close()
    return [
        {**dict(r), "recipients": json.loads(r["recipients_json"] or "[]")}
        for r in rows
    ]


def delete_definition(org_id: str, project_id: str, report_id: str) -> bool:
    conn = _db()
    try:
        cur = conn.execute(
            "DELETE FROM report_definitions WHERE org_id = ? AND project_id = ? AND report_id = ?",
            (org_id, project_id, report_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


_CADENCE_DAYS = {"daily": 1, "weekly": 7, "monthly": 30}


def dispatch_due_schedules() -> Dict[str, int]:
    """Execute scheduled custom reports whose cadence window has elapsed and update last_run_at."""
    now = datetime.now(timezone.utc)
    conn = _db()
    try:
        rows = conn.execute(
            "SELECT * FROM report_definitions WHERE schedule_cadence IN ('daily', 'weekly', 'monthly')"
        ).fetchall()
    finally:
        conn.close()

    dispatched = 0
    failed = 0
    registry = get_registry()
    for r in rows:
        cadence_days = _CADENCE_DAYS.get(r["schedule_cadence"], 0)
        if not cadence_days:
            continue
        last_raw = r["last_run_at"]
        if last_raw:
            try:
                last_dt = datetime.fromisoformat(last_raw)
                if last_dt.tzinfo is None:
                    last_dt = last_dt.replace(tzinfo=timezone.utc)
                if now - last_dt < timedelta(days=cadence_days):
                    continue
            except ValueError:
                pass
        try:
            project = registry.get_project(r["org_id"], r["project_id"])
            recips = json.loads(r["recipients_json"] or "[]")
            run_and_deliver(r["org_id"], project, r["report_id"], recipients=recips)
            conn = _db()
            try:
                conn.execute(
                    "UPDATE report_definitions SET last_run_at = ? WHERE report_id = ?",
                    (now.isoformat(), r["report_id"]),
                )
                conn.commit()
            finally:
                conn.close()
            dispatched += 1
        except Exception:
            failed += 1
    return {"checked": len(rows), "dispatched": dispatched, "failed": failed}
