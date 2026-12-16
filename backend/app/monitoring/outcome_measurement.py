"""
Measured outcome of a deployed fix: did the page actually gain search traffic, AI citations and conversions?

Method (per page, per milestone)
--------------------------------
* Pivot: the moment the fix went live (``live_at``; for GitHub that is the merge, not the PR).
* Post window: the full days after the pivot that Google has finalised (Search Console lags ~3 days),
  trimmed to whole weeks so weekday mix matches. Pre window: the same number of days just before.
* Control: the rest of the site over the same two windows. Its change is the trend the page would have
  followed anyway (seasonality, algorithm updates, campaigns). Lift = observed post − (pre × site trend).
  This is a difference-in-differences estimate, not a raw before/after.
* Significance: counts are treated as Poisson; |z| ≥ 1.96 is called a real change, anything else is
  reported as "no significant change" instead of being rounded up into a win.
* Nothing is estimated where a source is not connected: each source reports its own state.

The verdict is what a client is paying for: IMPROVED, NO_SIGNIFICANT_CHANGE, DECLINED or
INSUFFICIENT_DATA, with every number that led to it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse

log = logging.getLogger(__name__)

GSC_LAG_DAYS = 3
MIN_WINDOW_DAYS = 7
MAX_WINDOW_DAYS = 28
AI_PRE_WINDOW_DAYS = 28
MIN_PAGE_IMPRESSIONS = 50     # below this a page's search change is noise
MIN_PAGE_SESSIONS = 30
MIN_AI_OBSERVATIONS = 10
Z_CRITICAL = 1.96

MILESTONE_DAYS = {"T+1d": 1, "T+14d": 14, "T+30d": 30, "T+60d": 60}


class WindowNotReady(Exception):
    """The post-deploy window is too short to measure yet; retry later."""

    def __init__(self, retry_after_days: int, reason: str):
        super().__init__(reason)
        self.retry_after_days = retry_after_days
        self.reason = reason


# --------------------------------------------------------------------------- helpers

def _parse_dt(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def measurement_windows(pivot: datetime, milestone_days: int, today: Optional[date] = None) -> Dict[str, date]:
    """Equal-length, whole-week pre and post windows around ``pivot``. Raises WindowNotReady if too short."""
    today = today or datetime.now(timezone.utc).date()
    pivot_day = pivot.astimezone(timezone.utc).date()
    post_start = pivot_day + timedelta(days=1)
    available_end = today - timedelta(days=GSC_LAG_DAYS)
    post_end = min(available_end, pivot_day + timedelta(days=max(milestone_days, MIN_WINDOW_DAYS)))
    length = (post_end - post_start).days + 1
    length = min(length, MAX_WINDOW_DAYS)
    length -= length % 7
    if length < MIN_WINDOW_DAYS:
        missing = MIN_WINDOW_DAYS - max(0, (available_end - post_start).days + 1)
        raise WindowNotReady(max(1, missing), f"Only {max(0, length)} finalised days after go-live; need {MIN_WINDOW_DAYS}.")
    post_end = post_start + timedelta(days=length - 1)
    pre_end = pivot_day - timedelta(days=1)
    pre_start = pre_end - timedelta(days=length - 1)
    return {"pre_start": pre_start, "pre_end": pre_end, "post_start": post_start, "post_end": post_end, "days": length}


def did_lift(page_pre: float, page_post: float, control_pre: float, control_post: float) -> Dict[str, Any]:
    """Difference-in-differences on a count metric with a Poisson z-score."""
    trend = (control_post / control_pre) if control_pre > 0 else 1.0
    expected = page_pre * trend
    lift = page_post - expected
    z = lift / math.sqrt(max(1.0, page_post + expected))
    return {
        "pre": round(page_pre, 2),
        "post": round(page_post, 2),
        "site_trend": round(trend, 4),
        "expected_without_fix": round(expected, 2),
        "net_lift": round(lift, 2),
        "net_lift_pct": round(100.0 * lift / expected, 1) if expected > 0 else None,
        "z_score": round(z, 2),
        "significant": abs(z) >= Z_CRITICAL,
    }


def verdict_for(lift: Dict[str, Any], volume: float, min_volume: float) -> str:
    if volume < min_volume:
        return "INSUFFICIENT_DATA"
    if not lift.get("significant"):
        return "NO_SIGNIFICANT_CHANGE"
    return "IMPROVED" if lift["net_lift"] > 0 else "DECLINED"


def absolute_url(target: Optional[str], site_url: Optional[str]) -> Optional[str]:
    """The page's absolute URL. A repository name or a bare path without a site is not a page."""
    text = str(target or "").strip()
    if text.startswith(("http://", "https://")):
        return text
    base = str(site_url or "").strip()
    if not base:
        return None
    if not base.startswith(("http://", "https://")):
        base = f"https://{base}"
    parsed = urlparse(base)
    if text and not text.startswith("/"):
        # "owner/repo" or a file path is not a URL on the site.
        return None
    return urlunparse((parsed.scheme, parsed.netloc, text or "/", "", "", ""))


def url_variants(url: str) -> List[str]:
    """How the same page may appear in Search Console or citation logs (slash, www, scheme)."""
    p = urlparse(url)
    host = p.netloc.lower()
    bare = host[4:] if host.startswith("www.") else host
    path = p.path or "/"
    paths = {path, path.rstrip("/") or "/", (path if path.endswith("/") else path + "/")}
    out: List[str] = []
    for scheme in ("https", "http"):
        for h in (bare, f"www.{bare}"):
            for pth in paths:
                u = f"{scheme}://{h}{pth}"
                if u not in out:
                    out.append(u)
    return out


# --------------------------------------------------------------------------- context

def _analysis_context(analysis_id: str) -> Dict[str, Any]:
    try:
        from app.orchestration.orchestrator import orchestrator

        run = orchestrator.get_run(analysis_id)
    except Exception:
        run = None
    if not run:
        return {}
    return {"website_url": getattr(run, "website_url", None), "project_id": getattr(run, "project_id", None)}


def _other_deployments_on_page(job: Dict[str, Any], page_url: str, start: date, end: date) -> List[str]:
    """Other fixes that went live on the same page inside the windows: their effects are mixed in."""
    try:
        from app.monitoring.outcome_scheduler import outcome_scheduler

        jobs = outcome_scheduler.list_jobs(org_id=job["org_id"])
    except Exception:
        return []
    variants = set(url_variants(page_url))
    others = set()
    for j in jobs:
        if j.get("milestone") != "T+1d" or j.get("deployment_id") == job.get("deployment_id"):
            continue
        if j.get("target_url") not in variants:
            continue
        when = _parse_dt(j.get("live_at") or j.get("created_at"))
        if when and start <= when.date() <= end:
            others.add(str(j.get("patch_id")))
    return sorted(others)


# --------------------------------------------------------------------------- Search Console

def _gsc_token(org_id: str, domain: str) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    from app.connectors.google.google_api import service_account_access_token
    from app.seo.business.search_console import SearchConsoleEngine

    engine = SearchConsoleEngine()
    creds = engine._get_gsc_credentials(domain, org_id)
    if not creds:
        return None, None
    if creds.get("type") == "service_account":
        return service_account_access_token(creds, ["https://www.googleapis.com/auth/webmasters.readonly"]), creds
    return engine._oauth_access_token(creds), creds


def measure_search_console(org_id: str, page_url: str, windows: Dict[str, Any]) -> Dict[str, Any]:
    from app.connectors.google.google_api import (
        query_search_analytics_window,
        refresh_google_access_token,
        resolve_search_console_site,
    )

    host = urlparse(page_url).netloc
    try:
        token, creds = _gsc_token(org_id, host)
    except Exception as exc:
        return {"state": "FETCH_FAILED", "reason": f"Search Console authorisation failed: {type(exc).__name__}"}
    if not token:
        return {"state": "NOT_CONNECTED", "reason": "Connect Google Search Console for this site to measure clicks and rankings."}

    def _run(tok: str) -> Dict[str, Any]:
        site = resolve_search_console_site(tok, host)
        pre = (windows["pre_start"].isoformat(), windows["pre_end"].isoformat())
        post = (windows["post_start"].isoformat(), windows["post_end"].isoformat())
        # Find how Google indexes this page (slash, www, scheme), using whichever variant has data.
        page_key = None
        page_pre = page_post = None
        for candidate in url_variants(page_url):
            a = query_search_analytics_window(tok, site, *pre, page=candidate)
            b = query_search_analytics_window(tok, site, *post, page=candidate)
            if a["impressions"] or b["impressions"]:
                page_key, page_pre, page_post = candidate, a, b
                break
        if page_key is None:
            page_key = page_url
            page_pre = {"clicks": 0.0, "impressions": 0.0, "ctr": None, "position": None}
            page_post = dict(page_pre)
        ctrl_pre = query_search_analytics_window(tok, site, *pre, exclude_page=page_key)
        ctrl_post = query_search_analytics_window(tok, site, *post, exclude_page=page_key)
        return {"site": site, "page_key": page_key, "page_pre": page_pre, "page_post": page_post,
                "ctrl_pre": ctrl_pre, "ctrl_post": ctrl_post}

    try:
        try:
            raw = _run(token)
        except RuntimeError as exc:
            refresh = str((creds or {}).get("refresh_token") or "")
            if "401" in str(exc) and refresh:
                raw = _run(refresh_google_access_token(refresh))
            else:
                raise
    except Exception as exc:
        text = str(exc)
        state = "PROPERTY_MISMATCH" if text.startswith("property_mismatch") else "FETCH_FAILED"
        return {"state": state, "reason": text[:300]}

    pp, po, cp, co = raw["page_pre"], raw["page_post"], raw["ctrl_pre"], raw["ctrl_post"]
    clicks = did_lift(pp["clicks"], po["clicks"], cp["clicks"], co["clicks"])
    impressions = did_lift(pp["impressions"], po["impressions"], cp["impressions"], co["impressions"])
    position_change = (
        round(po["position"] - pp["position"], 2)
        if pp.get("position") is not None and po.get("position") is not None else None
    )
    volume = pp["impressions"] + po["impressions"]
    return {
        "state": "MEASURED",
        "property": raw["site"],
        "page": raw["page_key"],
        "clicks": clicks,
        "impressions": impressions,
        "ctr": {"pre": pp.get("ctr"), "post": po.get("ctr")},
        "average_position": {"pre": pp.get("position"), "post": po.get("position"),
                             "change": position_change, "improved": position_change is not None and position_change < 0},
        "verdict": verdict_for(clicks if clicks["pre"] or clicks["post"] else impressions, volume, MIN_PAGE_IMPRESSIONS),
        "provenance": "google_search_console.searchAnalytics (final data, page-filtered, rest-of-site control)",
    }


def inspect_index(org_id: str, page_url: str, live_at: datetime) -> Dict[str, Any]:
    """Has Google crawled the page since the fix went live, and is it indexed?"""
    from app.connectors.google.google_api import inspect_url, refresh_google_access_token, resolve_search_console_site

    host = urlparse(page_url).netloc
    try:
        token, creds = _gsc_token(org_id, host)
    except Exception as exc:
        return {"state": "FETCH_FAILED", "reason": type(exc).__name__}
    if not token:
        return {"state": "NOT_CONNECTED"}

    def _run(tok: str) -> Dict[str, Any]:
        return inspect_url(tok, resolve_search_console_site(tok, host), page_url)

    try:
        try:
            res = _run(token)
        except RuntimeError as exc:
            refresh = str((creds or {}).get("refresh_token") or "")
            if "401" in str(exc) and refresh:
                res = _run(refresh_google_access_token(refresh))
            else:
                raise
    except Exception as exc:
        return {"state": "FETCH_FAILED", "reason": str(exc)[:200]}
    crawled = _parse_dt(res.get("last_crawl_time"))
    res["state"] = "MEASURED"
    res["crawled_since_fix"] = bool(crawled and crawled > live_at)
    res["indexed"] = res.get("verdict") == "PASS"
    canon_mismatch = (res.get("google_canonical") and res.get("user_canonical")
                      and res["google_canonical"].rstrip("/") != res["user_canonical"].rstrip("/"))
    res["canonical_mismatch"] = bool(canon_mismatch)
    return res


# --------------------------------------------------------------------------- GA4

def _ga4_access(org_id: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """(access_token, refresh_token, property_id) for the org's GA4 connection."""
    from app.connectors.store import connector_store
    from app.domain.enums import ConnectorType

    for integ in connector_store.list_integrations(org_id=org_id):
        if getattr(integ, "provider", None) not in (ConnectorType.GOOGLE_ANALYTICS_4, ConnectorType.GOOGLE_ANALYTICS):
            continue
        connector = connector_store.get_connector(getattr(integ, "integration_id", ""))
        creds = getattr(connector, "credentials", None)
        raw = (getattr(creds, "api_key", None) or getattr(creds, "app_password", None) or "") if creds else ""
        try:
            parsed = json.loads(raw) if raw else {}
        except (TypeError, ValueError):
            parsed = {}
        parsed = parsed if isinstance(parsed, dict) else {}
        settings_blob = getattr(integ, "settings", None) or {}
        prop = str(parsed.get("property_id") or (settings_blob.get("property_id") if isinstance(settings_blob, dict) else "") or "")
        token, refresh = str(parsed.get("access_token") or ""), str(parsed.get("refresh_token") or "")
        if prop and (token or refresh):
            return token or None, refresh or None, prop
    return None, None, None


def measure_ga4(org_id: str, page_url: str, windows: Dict[str, Any]) -> Dict[str, Any]:
    from app.connectors.google.google_api import query_ga4_page_windows, refresh_google_access_token

    try:
        token, refresh, prop = _ga4_access(org_id)
    except Exception as exc:
        return {"state": "FETCH_FAILED", "reason": f"GA4 lookup failed: {type(exc).__name__}"}
    if not prop:
        return {"state": "NOT_CONNECTED", "reason": "Connect Google Analytics 4 to measure conversions and revenue."}
    path = urlparse(page_url).path or "/"
    ranges = [
        {"name": "pre", "startDate": windows["pre_start"].isoformat(), "endDate": windows["pre_end"].isoformat()},
        {"name": "post", "startDate": windows["post_start"].isoformat(), "endDate": windows["post_end"].isoformat()},
    ]
    try:
        try:
            if not token:
                raise RuntimeError("401 no access token")
            raw = query_ga4_page_windows(token, prop, path, ranges)
        except RuntimeError as exc:
            if "401" in str(exc) and refresh:
                raw = query_ga4_page_windows(refresh_google_access_token(refresh), prop, path, ranges)
            else:
                raise
    except Exception as exc:
        return {"state": "FETCH_FAILED", "reason": str(exc)[:300]}

    page, site = raw["page"], raw["site"]
    out: Dict[str, Any] = {"state": "MEASURED", "landing_page": path, "key_metric": raw["key_metric"]}
    for metric in ("sessions", "key_events", "revenue"):
        ctrl_pre = max(0.0, site["pre"][metric] - page["pre"][metric])
        ctrl_post = max(0.0, site["post"][metric] - page["post"][metric])
        out[metric] = did_lift(page["pre"][metric], page["post"][metric], ctrl_pre, ctrl_post)
    # Conversion rate change on the page itself (more visitors converting, not just more visitors).
    pre_cr = page["pre"]["key_events"] / page["pre"]["sessions"] if page["pre"]["sessions"] else None
    post_cr = page["post"]["key_events"] / page["post"]["sessions"] if page["post"]["sessions"] else None
    out["conversion_rate"] = {
        "pre": round(pre_cr, 4) if pre_cr is not None else None,
        "post": round(post_cr, 4) if post_cr is not None else None,
        "change_pct_points": round(100 * (post_cr - pre_cr), 2) if pre_cr is not None and post_cr is not None else None,
    }
    site_sessions = site["post"]["sessions"]
    out["site_revenue_per_session"] = round(site["post"]["revenue"] / site_sessions, 4) if site_sessions and site["post"]["revenue"] else None
    volume = page["pre"]["sessions"] + page["post"]["sessions"]
    primary = out["key_events"] if (page["pre"]["key_events"] or page["post"]["key_events"]) else out["sessions"]
    out["verdict"] = verdict_for(primary, volume, MIN_PAGE_SESSIONS)
    out["provenance"] = "google_analytics_4 Data API (landingPage filter, rest-of-site control)"
    return out


# --------------------------------------------------------------------------- AI citations

def measure_ai_citations(org_id: str, project_id: Optional[str], page_url: str, pivot: datetime,
                         now: Optional[datetime] = None) -> Dict[str, Any]:
    """Share of tracked AI answers that cite this page, before vs after go-live, on the same prompts."""
    try:
        from app.ai_visibility.store import connect
    except Exception:
        return {"state": "NOT_CONNECTED", "reason": "AI visibility tracking is not available."}
    now = now or datetime.now(timezone.utc)
    post_start = pivot + timedelta(days=1)
    if (now - post_start).days < 3:
        return {"state": "WINDOW_TOO_SHORT", "reason": "Fewer than 3 days of AI answers since go-live."}
    pre_start = pivot - timedelta(days=AI_PRE_WINDOW_DAYS)
    variants = url_variants(page_url)
    marks = ",".join("?" * len(variants))
    try:
        with connect() as conn:
            if project_id:
                ids = [project_id]
            else:
                host = urlparse(page_url).netloc.lower().removeprefix("www.")
                rows = conn.execute(
                    "SELECT project_id FROM projects WHERE org_id = ? AND (primary_domain LIKE ? OR primary_domain LIKE ?)",
                    (org_id, f"%{host}%", f"%www.{host}%"),
                ).fetchall()
                ids = [r["project_id"] for r in rows]
                if not ids:
                    return {"state": "NOT_CONNECTED", "reason": "No project tracks AI answers for this site."}

            def scope(prefix: str = "") -> str:
                return f"{prefix}org_id = ? AND {prefix}project_id IN ({','.join('?' * len(ids))})"

            scope_sql, scope_args = scope(), [org_id, *ids]

            def window(start: datetime, end: datetime) -> Dict[str, Any]:
                # Only prompts asked in both windows count, so adding prompts later cannot fake a gain.
                total = conn.execute(
                    f"SELECT COUNT(*) FROM ai_visibility_observations WHERE {scope_sql} "
                    "AND observed_at >= ? AND observed_at < ? AND status = 'SUCCESS' AND prompt_id IN ("
                    f"  SELECT prompt_id FROM ai_visibility_observations WHERE {scope_sql} AND observed_at >= ? AND observed_at < ?"
                    ") AND prompt_id IN ("
                    f"  SELECT prompt_id FROM ai_visibility_observations WHERE {scope_sql} AND observed_at >= ? AND observed_at < ?)",
                    [*scope_args, start.isoformat(), end.isoformat(),
                     *scope_args, pre_start.isoformat(), pivot.isoformat(),
                     *scope_args, post_start.isoformat(), now.isoformat()],
                ).fetchone()[0]
                cited = conn.execute(
                    f"SELECT COUNT(DISTINCT c.observation_id) FROM ai_visibility_citations c "
                    f"JOIN ai_visibility_observations o ON o.observation_id = c.observation_id "
                    f"WHERE {scope('c.')} "
                    f"AND c.observed_at >= ? AND c.observed_at < ? AND (c.canonical_url IN ({marks}) OR c.url IN ({marks})) "
                    "AND o.status = 'SUCCESS' AND o.prompt_id IN ("
                    f"  SELECT prompt_id FROM ai_visibility_observations WHERE {scope_sql} AND observed_at >= ? AND observed_at < ?"
                    ") AND o.prompt_id IN ("
                    f"  SELECT prompt_id FROM ai_visibility_observations WHERE {scope_sql} AND observed_at >= ? AND observed_at < ?)",
                    [*scope_args, start.isoformat(), end.isoformat(), *variants, *variants,
                     *scope_args, pre_start.isoformat(), pivot.isoformat(),
                     *scope_args, post_start.isoformat(), now.isoformat()],
                ).fetchone()[0]
                return {"answers": int(total), "answers_citing_page": int(cited),
                        "citation_rate": round(cited / total, 4) if total else None}

            pre = window(pre_start, pivot)
            post = window(post_start, now)
    except Exception as exc:
        log.info("AI citation outcome query failed: %s", exc)
        return {"state": "FETCH_FAILED", "reason": f"AI citation query failed: {type(exc).__name__}"}

    if pre["answers"] < MIN_AI_OBSERVATIONS or post["answers"] < MIN_AI_OBSERVATIONS:
        return {"state": "MEASURED", "pre": pre, "post": post, "verdict": "INSUFFICIENT_DATA",
                "reason": f"Need at least {MIN_AI_OBSERVATIONS} tracked AI answers on the same prompts in each window."}
    p1, p2 = pre["citation_rate"] or 0.0, post["citation_rate"] or 0.0
    pooled = (pre["answers_citing_page"] + post["answers_citing_page"]) / (pre["answers"] + post["answers"])
    se = math.sqrt(max(1e-9, pooled * (1 - pooled) * (1 / pre["answers"] + 1 / post["answers"])))
    z = (p2 - p1) / se if pooled not in (0.0, 1.0) else 0.0
    verdict = "NO_SIGNIFICANT_CHANGE" if abs(z) < Z_CRITICAL else ("IMPROVED" if p2 > p1 else "DECLINED")
    return {
        "state": "MEASURED",
        "pre": pre,
        "post": post,
        "citation_rate_change_pct_points": round(100 * (p2 - p1), 2),
        "z_score": round(z, 2),
        "verdict": verdict,
        "provenance": "ai_visibility observations on prompts tracked in both windows (two-proportion z-test)",
    }


# --------------------------------------------------------------------------- the reader

def _value(search: Dict[str, Any], ga4: Dict[str, Any]) -> Dict[str, Any]:
    """Money attributable to the fix, only from measured numbers. Never a guessed value per click."""
    out: Dict[str, Any] = {"state": "UNAVAILABLE"}
    if ga4.get("state") == "MEASURED" and ga4.get("revenue", {}).get("significant"):
        out = {"state": "MEASURED", "basis": "ga4_revenue_lift", "incremental_revenue": ga4["revenue"]["net_lift"]}
    elif (
        search.get("state") == "MEASURED" and search.get("clicks", {}).get("significant")
        and ga4.get("state") == "MEASURED" and ga4.get("site_revenue_per_session")
    ):
        rps = ga4["site_revenue_per_session"]
        out = {
            "state": "DERIVED",
            "basis": "search_click_lift × site revenue per session (GA4)",
            "incremental_revenue": round(search["clicks"]["net_lift"] * rps, 2),
            "formula": f"{search['clicks']['net_lift']} extra clicks × {rps} revenue/session",
        }
    else:
        out["reason"] = "Revenue lift needs GA4 revenue tracking and a statistically significant traffic change."
    return out


def _overall(*sections: Dict[str, Any]) -> str:
    verdicts = [s.get("verdict") for s in sections if s.get("state") == "MEASURED" and s.get("verdict")]
    if not verdicts:
        return "NOT_MEASURED"
    if "DECLINED" in verdicts and "IMPROVED" not in verdicts:
        return "DECLINED"
    if "IMPROVED" in verdicts and "DECLINED" not in verdicts:
        return "IMPROVED"
    if "IMPROVED" in verdicts and "DECLINED" in verdicts:
        return "MIXED"
    if all(v == "INSUFFICIENT_DATA" for v in verdicts):
        return "INSUFFICIENT_DATA"
    return "NO_SIGNIFICANT_CHANGE"


def measure_job(job: Dict[str, Any], *, today: Optional[date] = None) -> Optional[Dict[str, Any]]:
    """Telemetry reader for the outcome scheduler. Returns None when no source could be read at all.

    Raises WindowNotReady when it is too early to measure (the scheduler moves the job later).
    """
    ctx = _analysis_context(str(job.get("analysis_id") or ""))
    page_url = absolute_url(job.get("target_url"), ctx.get("website_url"))
    if not page_url:
        return {"observed": False, "overall_verdict": "NOT_MEASURABLE",
                "reason": "This fix has no public page URL (for example a repository-wide change); page outcomes cannot be isolated."}
    pivot = _parse_dt(job.get("live_at")) or _parse_dt(job.get("created_at")) or datetime.now(timezone.utc)
    milestone_days = MILESTONE_DAYS.get(str(job.get("milestone")), 14)
    windows = measurement_windows(pivot, milestone_days, today=today)

    tier = str(job.get("tier") or "")
    search = measure_search_console(job["org_id"], page_url, windows)
    ga4 = measure_ga4(job["org_id"], page_url, windows) if tier == "COMMERCIAL_OUTCOME" else {"state": "NOT_REQUESTED"}
    ai = measure_ai_citations(job["org_id"], ctx.get("project_id"), page_url, pivot)

    if all(s.get("state") not in ("MEASURED",) for s in (search, ga4, ai)):
        if all(s.get("state") in ("NOT_CONNECTED", "NOT_REQUESTED", "WINDOW_TOO_SHORT") for s in (search, ga4, ai)):
            return None
    confounders = _other_deployments_on_page(job, page_url, windows["pre_start"], windows["post_end"])
    index = inspect_index(job["org_id"], page_url, pivot) if search.get("state") == "MEASURED" else {"state": "NOT_REQUESTED"}
    overall = _overall(search, ga4, ai)
    if index.get("state") == "MEASURED" and not index.get("crawled_since_fix") and overall in (
        "NO_SIGNIFICANT_CHANGE", "INSUFFICIENT_DATA", "NOT_MEASURED"
    ):
        # Google has not seen the fix yet: "no change" says nothing about the fix.
        overall = "AWAITING_RECRAWL"
    return {
        "observed": any(s.get("state") == "MEASURED" for s in (search, ga4, ai)),
        "page_url": page_url,
        "live_at": pivot.isoformat(),
        "windows": {k: (v.isoformat() if isinstance(v, date) else v) for k, v in windows.items()},
        "search": search,
        "conversions": ga4,
        "ai_citations": ai,
        "value": _value(search, ga4),
        "google_index": index,
        "overall_verdict": overall,
        "confounders": {
            "other_fixes_on_page": confounders,
            "note": "Other fixes went live on this page in the same windows; the lift is shared." if confounders else None,
        },
        "method": "difference-in-differences vs rest of site; Poisson / two-proportion z-tests at 95%",
    }


async def measure_job_async(job: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    return await asyncio.to_thread(measure_job, job)


# --------------------------------------------------------------------------- page demand (prioritisation)

_DEMAND_CACHE: Dict[Tuple[str, str], Tuple[float, Dict[str, Dict[str, float]]]] = {}
_DEMAND_TTL_SECONDS = 6 * 3600


def page_search_demand(org_id: str, site_url: str, days: int = 28, row_limit: int = 1000) -> Dict[str, Dict[str, float]]:
    """{page_url: {"clicks", "impressions"}} from Search Console for the last finalised ``days``.

    Empty when Search Console is not connected or fails: callers then rank without demand, never with
    made-up traffic.
    """
    import time as _time

    from app.connectors.google.google_api import refresh_google_access_token, resolve_search_console_site

    host = urlparse(site_url if "://" in str(site_url) else f"https://{site_url}").netloc
    if not org_id or not host:
        return {}
    key = (org_id, host.lower())
    cached = _DEMAND_CACHE.get(key)
    if cached and _time.monotonic() - cached[0] < _DEMAND_TTL_SECONDS:
        return cached[1]
    try:
        token, creds = _gsc_token(org_id, host)
    except Exception:
        return {}
    if not token:
        return {}
    end = datetime.now(timezone.utc).date() - timedelta(days=GSC_LAG_DAYS)
    start = end - timedelta(days=days - 1)

    def _run(tok: str) -> Dict[str, Dict[str, float]]:
        import httpx
        from urllib.parse import quote

        site = resolve_search_console_site(tok, host)
        url = f"https://searchconsole.googleapis.com/webmasters/v3/sites/{quote(site, safe='')}/searchAnalytics/query"
        body = {"startDate": start.isoformat(), "endDate": end.isoformat(), "dimensions": ["page"], "rowLimit": row_limit}
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(url, json=body, headers={"Authorization": f"Bearer {tok}"})
        if resp.status_code == 401:
            raise RuntimeError("401")
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}")
        out: Dict[str, Dict[str, float]] = {}
        for row in (resp.json() or {}).get("rows") or []:
            keys = row.get("keys") or []
            if keys:
                out[str(keys[0])] = {"clicks": float(row.get("clicks") or 0), "impressions": float(row.get("impressions") or 0)}
        return out

    try:
        try:
            demand = _run(token)
        except RuntimeError as exc:
            refresh = str((creds or {}).get("refresh_token") or "")
            if "401" in str(exc) and refresh:
                demand = _run(refresh_google_access_token(refresh))
            else:
                raise
    except Exception as exc:
        log.info("Page demand lookup failed for %s: %s", host, exc)
        return {}
    _DEMAND_CACHE[key] = (_time.monotonic(), demand)
    return demand


def request_recrawl(org_id: str, page_url: str) -> Dict[str, Any]:
    """After a fix is live, ask Google to re-read the site's sitemaps (best effort, never blocks the loop).

    The Google Indexing API is restricted to job-posting and livestream pages, so it is deliberately not used.
    """
    from app.connectors.google.google_api import resolve_search_console_site, resubmit_sitemaps, service_account_access_token
    from app.seo.business.search_console import SearchConsoleEngine

    host = urlparse(page_url).netloc
    try:
        engine = SearchConsoleEngine()
        creds = engine._get_gsc_credentials(host, org_id)
        if not creds:
            return {"state": "NOT_CONNECTED"}
        if creds.get("type") == "service_account":
            token = service_account_access_token(creds, ["https://www.googleapis.com/auth/webmasters"])
        else:
            token = engine._oauth_access_token(creds)
        site = resolve_search_console_site(token, host)
        if not site:
            return {"state": "NOT_CONNECTED", "reason": "No Search Console property matches this site."}
        return resubmit_sitemaps(token, site)
    except Exception as exc:
        return {"state": "FAILED", "reason": f"{type(exc).__name__}: {str(exc)[:160]}"}
