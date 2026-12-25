"""Saved reports (several charts/tables built from query plans), read-only share links, exports and query history.

A shared report is a snapshot taken when the link is created: viewers see the frozen results, never live data, and
the snapshot contains no organisation or project identifiers. Exports (CSV, JSON, PDF) are logged in the Export
Center and kept for seven days.
"""
from __future__ import annotations

import asyncio
import csv
import html
import io
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from app.bi import engine, store
from app.bi.plan import PlanError, validate

MAX_WIDGETS = 12
EXPORT_TTL_DAYS = 7
MAX_EXPORT_BYTES = 5 * 1024 * 1024
RENDER: Optional[Callable[[str], Any]] = None  # tests inject a PDF renderer


class Invalid(Exception):
    pass


def _actor(user: Any) -> str:
    return getattr(user, "email", None) or getattr(user, "user_id", None) or "system"


# ------------------------------------------------------------------------------ saved queries
def list_queries(org: str, pid: str) -> List[Dict[str, Any]]:
    return store.select("SELECT * FROM bi_saved_queries WHERE org_id=? AND project_id=? ORDER BY updated_at DESC", (org, pid))


def delete_query(org: str, pid: str, qid: str) -> None:
    if not store.delete("bi_saved_queries", "query_id=? AND org_id=? AND project_id=?", (qid, org, pid)):
        raise KeyError(qid)


# ------------------------------------------------------------------------------ reports
def _widgets(raw: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not raw:
        raise Invalid("Add at least one chart or table.")
    if len(raw) > MAX_WIDGETS:
        raise Invalid(f"A report holds at most {MAX_WIDGETS} charts or tables.")
    out = []
    for i, w in enumerate(raw):
        try:
            plan = validate(w.get("plan") or {})
        except PlanError as exc:
            raise Invalid(f"Widget {i + 1}: {exc}")
        out.append({"widget_id": w.get("widget_id") or store.new_id("w"), "title": str(w.get("title") or f"Chart {i + 1}")[:160],
                    "note": str(w.get("note") or "")[:1000], "plan": plan})
    return out


def save_report(org: str, pid: str, user: Any, data: Dict[str, Any], report_id: Optional[str] = None) -> Dict[str, Any]:
    title = (data.get("title") or "").strip()
    if not title:
        raise Invalid("Give the report a title.")
    widgets = _widgets(data.get("widgets") or [])
    if report_id:
        if not store.update("bi_reports", "report_id", report_id, {"title": title[:200], "description": (data.get("description") or "")[:2000],
                                                                  "widgets_json": store.j(widgets), "updated_at": store.now(), "updated_by": _actor(user)},
                            "org_id=? AND project_id=?", (org, pid)):
            raise KeyError(report_id)
        return get_report(org, pid, report_id)
    rid = store.new_id("bir")
    store.insert("bi_reports", {"report_id": rid, "org_id": org, "project_id": pid, "title": title[:200], "description": (data.get("description") or "")[:2000],
                                "widgets_json": store.j(widgets), "created_by": _actor(user), "created_at": store.now(), "updated_at": store.now()})
    return get_report(org, pid, rid)


def get_report(org: str, pid: str, rid: str) -> Dict[str, Any]:
    r = store.one("SELECT * FROM bi_reports WHERE report_id=? AND org_id=? AND project_id=?", (rid, org, pid))
    if not r:
        raise KeyError(rid)
    r["shares"] = [_share_row(s) for s in store.select("SELECT * FROM bi_shares WHERE report_id=? AND org_id=? ORDER BY created_at DESC", (rid, org))]
    return r


def list_reports(org: str, pid: str) -> List[Dict[str, Any]]:
    return store.select("SELECT report_id, title, description, widgets_json, created_by, created_at, updated_at FROM bi_reports "
                        "WHERE org_id=? AND project_id=? ORDER BY updated_at DESC", (org, pid))


def delete_report(org: str, pid: str, rid: str) -> None:
    get_report(org, pid, rid)
    store.delete("bi_shares", "report_id=? AND org_id=?", (rid, org))
    store.delete("bi_reports", "report_id=? AND org_id=?", (rid, org))


def run_report(org: str, project: Dict[str, Any], user: Any, rid: str) -> Dict[str, Any]:
    r = get_report(org, project["project_id"], rid)
    ctx = engine.Ctx(org, project)
    out = []
    for w in r["widgets"]:
        try:
            res = engine.execute(org, project, w["plan"], user=user, ctx=ctx, with_references=False)
            out.append({**w, "result": res})
        except engine.AccessDenied as exc:
            out.append({**w, "error": str(exc)})
    engine.log(org, project["project_id"], user, "report", question=f"Report: {r['title']}", plan=None, status="ok", rows=len(out))
    return {"report_id": rid, "title": r["title"], "description": r["description"], "generated_at": store.now(), "widgets": out}


def summary(run: Dict[str, Any]) -> List[str]:
    """One sentence per widget, from the same templates the analyst uses."""
    from app.bi.analyst import headline

    return [f"{w['title']}: {headline(w['result'])}" for w in run["widgets"] if w.get("result")]


# ------------------------------------------------------------------------------ sharing (snapshots)
def _share_row(s: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: v for k, v in s.items() if k not in ("snapshot", "token_hash", "token_enc")}
    out["active"] = bool(s.get("token_hash")) and not s.get("revoked_at") and s["expires_at"] > store.now()
    return out


def _public_snapshot(run: Dict[str, Any]) -> Dict[str, Any]:
    keep = ("interpretation", "date_range", "columns", "rows", "totals", "rows_total", "metrics", "coverage", "warnings", "explanations", "sources", "chart")
    return {"title": run["title"], "description": run["description"], "generated_at": run["generated_at"], "summary": summary(run),
            "widgets": [{"title": w["title"], "note": w.get("note"), "error": w.get("error"),
                         "result": {k: w["result"][k] for k in keep} if w.get("result") else None} for w in run["widgets"]]}


def share(org: str, project: Dict[str, Any], user: Any, rid: str, *, expires_days: int = 14) -> Dict[str, Any]:
    if not 1 <= int(expires_days) <= 90:
        raise Invalid("Share links can last 1–90 days.")
    run = run_report(org, project, user, rid)
    token = secrets.token_urlsafe(24)
    try:
        from app.connectors import crypto_keyring

        enc = crypto_keyring.encrypt(token) if crypto_keyring.configured() else None
    except Exception:  # noqa: BLE001
        enc = None
    sid = store.new_id("bish")
    exp = (datetime.now(timezone.utc) + timedelta(days=int(expires_days))).isoformat(timespec="seconds")
    store.insert("bi_shares", {"share_id": sid, "org_id": org, "project_id": project["project_id"], "report_id": rid, "title": run["title"],
                               "snapshot_json": store.j(_public_snapshot(run)), "token_hash": store.token_hash(token), "token_enc": enc,
                               "expires_at": exp, "created_by": _actor(user), "created_at": store.now()})
    row = _share_row(store.one("SELECT * FROM bi_shares WHERE share_id=?", (sid,)) or {})
    return {**row, "token": token}


def share_token(org: str, sid: str) -> Optional[str]:
    s = store.one("SELECT token_enc FROM bi_shares WHERE share_id=? AND org_id=?", (sid, org))
    if not s or not s.get("token_enc"):
        return None
    try:
        from app.connectors import crypto_keyring

        return crypto_keyring.decrypt(s["token_enc"])
    except Exception:  # noqa: BLE001
        return None


def list_shares(org: str, pid: str) -> List[Dict[str, Any]]:
    out = []
    for s in store.select("SELECT * FROM bi_shares WHERE org_id=? AND project_id=? ORDER BY created_at DESC", (org, pid)):
        row = _share_row(s)
        row["token"] = share_token(org, s["share_id"]) if row["active"] else None
        out.append(row)
    return out


def revoke_share(org: str, pid: str, sid: str) -> None:
    if not store.update("bi_shares", "share_id", sid, {"revoked_at": store.now()}, "org_id=? AND project_id=? AND revoked_at IS NULL", (org, pid)):
        raise KeyError(sid)


def public(token: str) -> Dict[str, Any]:
    s = store.one("SELECT * FROM bi_shares WHERE token_hash=?", (store.token_hash(token),)) if token else None
    if not s:
        raise KeyError("share")
    if s.get("revoked_at"):
        raise PermissionError("This report link was revoked.")
    if s["expires_at"] <= store.now():
        raise PermissionError("This report link has expired.")
    with store.conn() as c:
        c.execute("UPDATE bi_shares SET views=views+1, last_viewed_at=? WHERE share_id=?", (store.now(), s["share_id"]))
    return {**s["snapshot"], "expires_at": s["expires_at"]}


# ------------------------------------------------------------------------------ exports
def _cell(v: Any) -> Any:
    """Numbers as numbers; text that a spreadsheet would run as a formula is prefixed with a quote."""
    if v is None:
        return ""
    if isinstance(v, (int, float)):
        return v
    txt = str(v).replace("\n", " ")
    return "'" + txt if txt[:1] in ("=", "+", "-", "@", "\t", "\r") else txt


def to_csv(res: Dict[str, Any]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    cols = list(res["columns"])
    w.writerow([c["label"] + (f" ({c['unit']})" if c.get("unit") and c["kind"] != "dimension" else "") for c in cols])
    for r in res["rows"]:
        w.writerow([_cell(r.get(c["key"])) for c in cols])
    w.writerow([])
    w.writerow(["Interpretation", res["interpretation"]])
    for x in res["explanations"]:
        w.writerow(["Calculation", x])
    for x in res["warnings"]:
        w.writerow(["Warning", x])
    for s in res["sources"]:
        w.writerow(["Source", f"{s['label']}: {s['source']} ({s['evidence'].lower()})"])
    return buf.getvalue().encode("utf-8-sig")


def render_html(title: str, sections: List[Dict[str, Any]], generated_at: str, summary_lines: Optional[List[str]] = None) -> str:
    e = html.escape
    out = [f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{e(title)}</title><style>body{{font-family:Helvetica,Arial,sans-serif;margin:28px;"
           "color:#0f172a}h1{color:#0f766e}h2{color:#0f766e;font-size:16px;margin-top:22px}table{border-collapse:collapse;width:100%;font-size:11px}"
           "td,th{border:1px solid #e2e8f0;padding:3px 6px;text-align:left}.m{color:#64748b;font-size:10px}.w{color:#b45309;font-size:10px}</style></head><body>",
           f"<h1>{e(title)}</h1><p class='m'>Generated {e(generated_at[:16].replace('T', ' '))} UTC</p>"]
    if summary_lines:
        out.append("<ul>" + "".join(f"<li>{e(x).replace('**', '')}</li>" for x in summary_lines) + "</ul>")
    for s in sections:
        out.append(f"<h2>{e(s['title'])}</h2>")
        res = s.get("result")
        if not res:
            out.append(f"<p class='w'>{e(s.get('error') or 'No result.')}</p>")
            continue
        out.append(f"<p class='m'>{e(res['interpretation'])}</p><table><tr>" + "".join(f"<th>{e(c['label'])}</th>" for c in res["columns"]) + "</tr>")
        for r in res["rows"][:200]:
            out.append("<tr>" + "".join(f"<td>{e('—' if r.get(c['key']) is None else str(r[c['key']]))}</td>" for c in res["columns"]) + "</tr>")
        out.append("</table>")
        for x in res["explanations"]:
            out.append(f"<p class='m'>{e(x)}</p>")
        for x in res["warnings"]:
            out.append(f"<p class='w'>⚠ {e(x)}</p>")
        out.append("<p class='m'>Sources: " + "; ".join(e(f"{x['label']} — {x['source']} ({x['evidence'].lower()})") for x in res["sources"]) + "</p>")
    out.append("</body></html>")
    return "".join(out)


async def _pdf(markup: str) -> bytes:
    if RENDER is not None:
        return await RENDER(markup)
    from app.crawl.browser import BrowserRenderService

    data = await BrowserRenderService.render_pdf(markup, timeout_ms=60000)
    if not data:
        raise RuntimeError("PDF rendering is unavailable (headless browser not installed). Export CSV or JSON instead.")
    return data


async def export(org: str, project: Dict[str, Any], user: Any, *, kind: str, fmt: str, plan: Optional[Dict[str, Any]] = None,
                 report_id: Optional[str] = None, title: str = "") -> Dict[str, Any]:
    if fmt not in ("csv", "json", "pdf"):
        raise Invalid("Export as csv, json or pdf.")
    if kind not in ("query", "report"):
        raise Invalid("Export a query or a report.")
    pid = project["project_id"]
    eid = store.new_id("bix")
    base = {"export_id": eid, "org_id": org, "project_id": pid, "kind": kind, "format": fmt, "ref_id": report_id, "created_by": _actor(user),
            "created_at": store.now(), "expires_at": (datetime.now(timezone.utc) + timedelta(days=EXPORT_TTL_DAYS)).isoformat(timespec="seconds")}
    try:
        if kind == "query":
            if not plan:
                raise Invalid("Nothing to export: run a query first.")
            res = await asyncio.to_thread(engine.execute, org, project, plan, user=user, with_references=False)
            name = title or "query"
            if fmt == "csv":
                content, media, rows = to_csv(res), "text/csv", len(res["rows"])
            elif fmt == "json":
                content, media, rows = json.dumps(res, default=str, indent=2).encode(), "application/json", len(res["rows"])
            else:
                content, media, rows = await _pdf(render_html(name, [{"title": name, "result": res}], res["executed_at"])), "application/pdf", len(res["rows"])
        else:
            run = await asyncio.to_thread(run_report, org, project, user, report_id or "")
            name = title or run["title"]
            rows = sum(len((w.get("result") or {}).get("rows") or []) for w in run["widgets"])
            if fmt == "csv":
                parts = []
                for w in run["widgets"]:
                    if w.get("result"):
                        parts.append(f"# {w['title']}\n".encode() + to_csv(w["result"]).lstrip(b"\xef\xbb\xbf"))
                content, media = b"\xef\xbb\xbf" + b"\n".join(parts), "text/csv"
            elif fmt == "json":
                content, media = json.dumps(run, default=str, indent=2).encode(), "application/json"
            else:
                content, media = await _pdf(render_html(name, run["widgets"], run["generated_at"], summary(run))), "application/pdf"
        if len(content) > MAX_EXPORT_BYTES:
            raise Invalid("The export is larger than 5 MB; narrow the date range or filters.")
        safe = "".join(ch for ch in name if ch.isalnum() or ch in " -_").strip()[:60] or "export"
        store.insert("bi_exports", {**base, "title": name[:200], "status": "ready", "filename": f"{safe}.{fmt}", "media_type": media,
                                    "size_bytes": len(content), "content": content, "rows": rows})
    except (Invalid, PlanError, engine.AccessDenied, RuntimeError, KeyError) as exc:
        store.insert("bi_exports", {**base, "title": (title or kind)[:200], "status": "failed", "error": str(exc)[:500]})
        if isinstance(exc, KeyError):
            raise
        raise Invalid(str(exc))
    return get_export_meta(org, pid, eid)


def get_export_meta(org: str, pid: str, eid: str) -> Dict[str, Any]:
    r = store.one("SELECT export_id, kind, format, title, ref_id, status, error, filename, media_type, size_bytes, rows, created_by, created_at, expires_at "
                  "FROM bi_exports WHERE export_id=? AND org_id=? AND project_id=?", (eid, org, pid))
    if not r:
        raise KeyError(eid)
    return r


def list_exports(org: str, pid: str) -> List[Dict[str, Any]]:
    store.delete("bi_exports", "org_id=? AND expires_at<?", (org, store.now()))
    return store.select("SELECT export_id, kind, format, title, ref_id, status, error, filename, media_type, size_bytes, rows, created_by, created_at, expires_at "
                        "FROM bi_exports WHERE org_id=? AND project_id=? ORDER BY created_at DESC LIMIT 200", (org, pid))


def download(org: str, pid: str, eid: str) -> Dict[str, Any]:
    with store.conn() as c:
        r = c.execute("SELECT filename, media_type, content, status, expires_at FROM bi_exports WHERE export_id=? AND org_id=? AND project_id=?",
                      (eid, org, pid)).fetchone()
    if not r or r["status"] != "ready" or r["expires_at"] <= store.now():
        raise KeyError(eid)
    return {"filename": r["filename"], "media_type": r["media_type"], "content": bytes(r["content"])}


# ------------------------------------------------------------------------------ history
def history(org: str, pid: str, *, user_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM bi_query_log WHERE org_id=? AND project_id=?", [org, pid]
    if user_id:
        q += " AND user_id=?"
        a.append(user_id)
    return store.select(q + " ORDER BY created_at DESC LIMIT ?", (*a, min(max(limit, 1), 500)))
