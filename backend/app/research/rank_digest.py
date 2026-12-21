"""Ranking update email: what moved since the previous position check, sent after scheduled checks.

Everything in the email comes from stored observations: the last two checks of each tracked keyword
(``rank_tracking.moves``), the current Position Tracking report, and keyword ideas taken from keywords the
project already saved but does not track, with volumes from Dristik's own research warehouse. Building
the email makes no provider call and spends no credits.

An email is sent at most once per tracking window (about a day for daily tracking, a week for weekly),
and only when a check ran since the last email, so a blocked or paused tracker never sends a stale update.
"""
from __future__ import annotations

import html
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.research import rank_tracking

logger = logging.getLogger(__name__)
SEND_WINDOW = {"daily": timedelta(hours=20), "weekly": timedelta(days=6, hours=20)}
TOP_MOVES = 5
MAX_IDEAS = 5


def _eff(pos: Optional[int]) -> int:
    return rank_tracking.NOT_RANKING if pos is None else pos


def keyword_ideas(org_id: str, project: Dict[str, Any], limit: int = MAX_IDEAS) -> List[Dict[str, Any]]:
    """Saved-but-untracked keywords, highest known search volume first (warehouse lookup, no provider call)."""
    from app.research import client, warehouse
    from app.workspace.store import get_registry

    saved = [k for k in get_registry().list_keywords(org_id, project["project_id"]) if not k["tracked"]]
    if not saved:
        return []
    by_country: Dict[str, List[str]] = {}
    for k in saved:
        by_country.setdefault(k["country"], []).append(k["keyword"])
    ideas: List[Dict[str, Any]] = []
    for country, kws in by_country.items():
        metrics: Dict[str, Dict[str, Any]] = {}
        try:
            market = client.market_params(project, country, None)
            found = warehouse.keyword_lookup(org_id, kws, market["location_code"], market["language_code"])
            metrics = {r["keyword"]: r for r in found.get("rows") or []}
        except Exception as exc:  # the warehouse is optional; ideas still list without volumes
            logger.debug("Keyword idea lookup failed for %s: %s", project["project_id"], type(exc).__name__)
        for kw in kws:
            m = metrics.get(kw.strip().lower()) or metrics.get(kw) or {}
            ideas.append({"keyword": kw, "country": country, "search_volume": m.get("search_volume"),
                          "keyword_difficulty": m.get("keyword_difficulty")})
    ideas.sort(key=lambda i: (-(i["search_volume"] or -1), i["keyword"]))
    return ideas[:limit]


def build(org_id: str, project: Dict[str, Any]) -> Dict[str, Any]:
    pid = project["project_id"]
    mv = rank_tracking.moves(org_id, pid)
    rep = rank_tracking.report(org_id, project, days=30)
    up = [m for m in mv if m["change"] > 0]
    down = [m for m in mv if m["change"] < 0]
    entered = [m for m in mv if _eff(m["previous"]) > 10 >= _eff(m["current"])]
    left = [m for m in mv if _eff(m["previous"]) <= 10 < _eff(m["current"])]
    try:
        ideas = keyword_ideas(org_id, project)
    except Exception as exc:
        logger.warning("Keyword ideas failed for %s: %s", pid, type(exc).__name__)
        ideas = []
    s = rep["summary"]
    return {
        "project_id": pid, "domain": project["primary_domain"], "status": rep["status"], "reason": rep["reason"],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "latest_check_at": max((m["checked_at"] for m in mv), default=None) or rank_tracking.get_store().latest_check_at(org_id, pid),
        "counts": {"compared": len(mv), "up": len(up), "down": len(down), "unchanged": len(mv) - len(up) - len(down),
                   "entered_top10": len(entered), "left_top10": len(left),
                   "new_ranking": sum(1 for m in mv if m["previous"] is None),
                   "lost_ranking": sum(1 for m in mv if m["current"] is None)},
        "gains": sorted(up, key=lambda m: -m["change"])[:TOP_MOVES],
        "losses": sorted(down, key=lambda m: m["change"])[:TOP_MOVES],
        "entered_top10": entered[:10], "left_top10": left[:10],
        "summary": {"tracked": s["tracked"], "checked": s["checked"], "visibility": s["visibility"]["value"],
                    "average_position": s["average_position"], "distribution": s["distribution"]},
        "ideas": ideas,
        "evidence": {"positions": "OBSERVED", "source": rep["evidence"]["source"], "scope": rep["evidence"]["scope"],
                     "ideas": "Saved keywords not yet tracked; volumes from the Dristik research warehouse (no provider call)."},
    }


def subject(d: Dict[str, Any]) -> str:
    c = d["counts"]
    if not c["compared"]:
        return f"Rankings for {d['domain']}: first check recorded"
    extra = f", {c['left_top10']} left the top 10" if c["left_top10"] else ""
    return f"Rankings for {d['domain']}: {c['up']} up, {c['down']} down{extra}"


def _pos(p: Optional[int]) -> str:
    return ">100" if p is None else str(p)


def _move_table(title: str, rows: List[Dict[str, Any]], color: str) -> str:
    if not rows:
        return ""
    e = html.escape
    body = "".join(
        f"<tr><td style='padding:4px 8px;border-top:1px solid #e2e8f0'>{e(m['keyword'])} "
        f"<span style='color:#64748b'>· {e(m['country'])}</span></td>"
        f"<td style='padding:4px 8px;border-top:1px solid #e2e8f0;text-align:right'>{_pos(m['previous'])} → <b>{_pos(m['current'])}</b></td>"
        f"<td style='padding:4px 8px;border-top:1px solid #e2e8f0;text-align:right;color:{color}'>"
        f"{'+' if m['change'] > 0 else ''}{m['change'] if abs(m['change']) < 90 else ('new' if m['change'] > 0 else 'lost')}</td></tr>"
        for m in rows)
    return (f"<h3 style='font-size:14px;margin:20px 0 6px'>{e(title)}</h3>"
            f"<table style='width:100%;border-collapse:collapse;font-size:13px'>{body}</table>")


def render_html(d: Dict[str, Any], app_url: str = "") -> str:
    e = html.escape
    c, s = d["counts"], d["summary"]
    vis = "—" if s["visibility"] is None else f"{s['visibility']}%"
    tiles = [("Moved up", c["up"], "#15803d"), ("Moved down", c["down"], "#b91c1c"),
             ("Entered top 10", c["entered_top10"], "#15803d"), ("Left top 10", c["left_top10"], "#b91c1c"),
             ("Visibility", vis, "#0f172a"), ("Avg position", s["average_position"] or "—", "#0f172a")]
    tile_html = "".join(
        f"<td style='padding:8px;border:1px solid #e2e8f0;text-align:center'><div style='font-size:11px;color:#64748b'>{e(t)}</div>"
        f"<div style='font-size:18px;font-weight:600;color:{col}'>{e(str(v))}</div></td>" for t, v, col in tiles)
    intro = (f"Compared the last two checks of {c['compared']} of {s['tracked']} tracked keywords."
             if c["compared"] else "This is the first check for these keywords, so there is no movement to compare yet.")
    ideas = ""
    if d["ideas"]:
        items = "".join(
            f"<li>{e(i['keyword'])} <span style='color:#64748b'>· {e(i['country'])}"
            f"{' · ' + format(i['search_volume'], ',') + ' searches/mo' if i['search_volume'] else ''}</span></li>"
            for i in d["ideas"])
        ideas = (f"<h3 style='font-size:14px;margin:20px 0 6px'>Keyword ideas to track</h3>"
                 f"<p style='font-size:12px;color:#64748b;margin:0 0 4px'>Saved in Keyword Research but not tracked yet.</p>"
                 f"<ul style='font-size:13px;margin:0;padding-left:18px'>{items}</ul>")
    link = (f"<p style='margin-top:20px'><a href='{e(app_url)}' style='color:#4f46e5'>Open Position Tracking</a></p>"
            if app_url else "")
    return (
        "<!doctype html><html><head><meta charset='utf-8'></head>"
        "<body style='font-family:system-ui,sans-serif;max-width:680px;margin:0 auto;padding:20px;color:#0f172a'>"
        f"<h2 style='font-size:18px;margin:0'>Ranking update — {e(d['domain'])}</h2>"
        f"<p style='font-size:13px;color:#475569'>{e(intro)}</p>"
        f"<table style='width:100%;border-collapse:collapse;font-size:13px'><tr>{tile_html}</tr></table>"
        + _move_table("Biggest gains", d["gains"], "#15803d")
        + _move_table("Biggest drops", d["losses"], "#b91c1c")
        + _move_table("Left the top 10", d["left_top10"], "#b91c1c")
        + ideas + link
        + f"<p style='font-size:11px;color:#64748b;margin-top:24px'>Positions observed from {e(d['evidence']['source'])}, "
          f"{e(d['evidence']['scope'])}. Change compares each keyword's last two checks; \"&gt;100\" means not in the top 100.</p>"
        "</body></html>")


def _app_url(project_id: str) -> str:
    from app.core.config import settings

    base = (getattr(settings, "FRONTEND_URL", "") or "").rstrip("/")
    return f"{base}/p/{project_id}/seo/position-tracking" if base else ""


def send(org_id: str, project: Dict[str, Any], *, recipients: Optional[List[str]] = None) -> Dict[str, Any]:
    """Build and email the update now. ``recipients`` overrides the saved list (used by "send test")."""
    from app.reports.custom_reports import _send_email_via_configured_transport

    store = rank_tracking.get_store()
    cfg = store.digest_settings(org_id, project["project_id"])
    to = recipients or cfg["recipients"]
    if not to:
        return {"status": "NOT_CONFIGURED", "detail": "Add at least one recipient."}
    d = build(org_id, project)
    if d["status"] != "OBSERVED":
        return {"status": "NOT_MEASURED", "detail": d["reason"] or "No position checks yet."}
    ok, info = _send_email_via_configured_transport(to, subject(d), render_html(d, _app_url(project["project_id"])))
    status = "SENT" if ok else "FAILED"
    if recipients is None:
        store.mark_digest(org_id, project["project_id"], status if ok else f"FAILED: {info}")
    return {"status": status, "channel": info if ok else None, "detail": None if ok else info,
            "recipients": len(to), "subject": subject(d)}


def is_due(org_id: str, project_id: str, now: Optional[datetime] = None) -> bool:
    store = rank_tracking.get_store()
    cfg = store.digest_settings(org_id, project_id)
    if not cfg["enabled"] or not cfg["recipients"]:
        return False
    latest = store.latest_check_at(org_id, project_id)
    if not latest:
        return False
    last = cfg["last_sent_at"]
    if last and latest <= last:
        return False  # nothing new was checked since the last email
    if not last:
        return True
    window = SEND_WINDOW[store.settings(org_id, project_id)["frequency"]]
    return (now or datetime.now(timezone.utc)) - datetime.fromisoformat(last) >= window


def send_all_due() -> int:
    """Scheduler entry, run after the hourly position checks. Returns emails sent."""
    from app.workspace.store import get_registry

    sent = 0
    for org_id, project_id in rank_tracking.get_store().projects_with_digest():
        try:
            if not is_due(org_id, project_id):
                continue
            project = get_registry().get_project(org_id, project_id)
            if project.get("status") != "ACTIVE":
                continue
            if rank_tracking.run_in_progress(org_id, project_id):
                continue  # wait for the run to finish so the email covers the whole batch
            if send(org_id, project)["status"] == "SENT":
                sent += 1
        except Exception as exc:  # one project must not stop the others
            logger.warning("Ranking update email failed for %s: %s", project_id, type(exc).__name__)
    return sent
