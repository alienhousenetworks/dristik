"""First-party event ingest for the browser SDK, bound to a project by its public site key.

A site key identifies one project. The organization comes from the key, never from the payload,
and the event must come from one of the project's own hostnames. Visitor, session and event ids
from the browser are namespaced by project before storage, so ids chosen by one site can never
collide with, or block, another organization's data.

Each accepted event is stored as a behavioural event. A page view also records the session (with
its AI-referrer classification) the first time that session is seen, and a conversion event
records the conversion and its first-touch / last-touch / assisted attribution.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlsplit

from app.workspace.hostnames import InvalidHostname, normalize_hostname

logger = logging.getLogger(__name__)

SESSION_EVENTS = {"page_view", "session_start", "pageview"}
CONVERSION_EVENTS = {"purchase", "conversion", "lead", "sign_up", "signup", "form_submit_success",
                     "generate_lead", "subscribe", "book_demo"}
MAX_VALUE = 10_000_000
MAX_EVENT_LAG_HOURS = 24


class IngestRejected(Exception):
    def __init__(self, status: int, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


def _host_allowed(project: Dict[str, Any], raw: str) -> bool:
    try:
        host = normalize_hostname(raw)
    except InvalidHostname:
        return False
    for d in project.get("domains") or [{"hostname": project["primary_domain"]}]:
        allowed = d["hostname"]
        if host == allowed or host.endswith("." + allowed):
            return True
    return False


def _ns(project_id: str, value: Any, prefix: str) -> str:
    raw = str(value or "").strip()[:80] or prefix
    return f"{project_id}:{raw}"


def _utm(page_url: str) -> Dict[str, Optional[str]]:
    try:
        q = parse_qs(urlsplit(page_url).query)
    except ValueError:
        return {}
    return {k: (q.get(k) or [None])[0] for k in ("utm_source", "utm_medium", "utm_campaign")}


def _event_time(raw: Any) -> str:
    """The browser's timestamp when plausible (sendBeacon on unload can lag); otherwise server time."""
    now = datetime.now(timezone.utc)
    try:
        text = str(raw or "")
        dt = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
        dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return now.isoformat()
    if dt > now + timedelta(minutes=5) or dt < now - timedelta(hours=MAX_EVENT_LAG_HOURS):
        return now.isoformat()
    return dt.astimezone(timezone.utc).isoformat()


def resolve(site_key: Optional[str]) -> Dict[str, Any]:
    from app.workspace.store import get_registry

    project = get_registry().resolve_site_key((site_key or "").strip())
    if project is None:
        raise IngestRejected(401, "Unknown or revoked site key.")
    return project


def ingest(project: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    from app.analytics.ai_referral_engine import AiReferralEngine
    from app.analytics.conversion_attribution import ConversionAttributionEngine
    from app.db.enterprise_intelligence_schema import connect_enterprise_db

    page_url = str(payload.get("page_url") or "")
    page_host = urlsplit(page_url).hostname if "://" in page_url else None
    claimed = str(payload.get("domain") or page_host or "")
    if not claimed or not _host_allowed(project, claimed) or (page_host and not _host_allowed(project, page_host)):
        raise IngestRejected(403, "This site key does not accept events from that hostname.")

    org_id, pid, domain = project["org_id"], project["project_id"], project["primary_domain"]
    event_name = str(payload.get("event_name") or "page_view").strip().lower()[:60]
    visitor_id = _ns(pid, payload.get("visitor_id"), "anon")
    session_id = _ns(pid, payload.get("session_id"), "sess")
    event_id = _ns(pid, payload.get("event_id"), "")
    ts = _event_time(payload.get("event_ts_utc"))
    clean = {**payload, "event_id": event_id, "visitor_id": visitor_id, "session_id": session_id,
             "org_id": org_id, "domain": domain, "event_ts_utc": ts}
    stored = ConversionAttributionEngine.ingest_event(org_id=org_id, domain=domain, payload=clean)
    if not stored.get("accepted") or stored.get("deduplicated"):
        return stored

    out: Dict[str, Any] = {**stored, "session": None, "conversion": None}
    bot = bool(payload.get("is_bot_or_internal"))
    if event_name in SESSION_EVENTS:
        conn = connect_enterprise_db()
        try:
            known = conn.execute("SELECT 1 FROM visitor_sessions WHERE session_id = ?", (session_id,)).fetchone()
            returning = conn.execute("SELECT 1 FROM visitor_sessions WHERE org_id = ? AND visitor_id = ? LIMIT 1",
                                     (org_id, visitor_id)).fetchone()
        finally:
            conn.close()
        if not known:
            utm = _utm(page_url)
            parts = urlsplit(page_url)
            landing = (parts.path or "/") + (f"#{parts.fragment}" if parts.fragment.startswith(":~:text=") else "")
            out["session"] = AiReferralEngine.record_session(
                org_id=org_id, domain=domain, session_id=session_id, visitor_id=visitor_id,
                landing_page=landing[:500], http_referrer=str(payload.get("http_referrer") or "")[:500] or None,
                utm_source=utm.get("utm_source"), utm_medium=utm.get("utm_medium"),
                utm_campaign=utm.get("utm_campaign"), device_category=str(payload.get("device_category") or "desktop"),
                is_new_visitor=not returning, is_bot_or_internal=bot, consent_analytics=True,
                started_at_utc=ts,
            )
    if event_name in CONVERSION_EVENTS or payload.get("is_conversion") is True:
        value = payload.get("value", payload.get("monetary_value"))
        try:
            value = float(value) if value is not None else None
        except (TypeError, ValueError):
            value = None
        if value is not None and not (0 <= value <= MAX_VALUE):
            value = None
        currency = str(payload.get("currency") or project.get("reporting_currency") or "USD").upper()[:3]
        out["conversion"] = AiReferralEngine.record_conversion_and_attribute(
            org_id=org_id, domain=domain, event_id=f"{event_id}:conv", visitor_id=visitor_id, session_id=session_id,
            event_name=event_name, order_id=(str(payload.get("order_id"))[:80] if payload.get("order_id") else None),
            monetary_value=value, currency=currency, base_currency=project.get("reporting_currency") or "USD",
            event_ts_utc=ts, source_system="sdk",
        )
    return out
