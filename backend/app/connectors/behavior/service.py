"""
Visitor behaviour analytics: real heatmap and interaction data from the site's own tools.

Sources (each client connects their own account in the Integrations hub):
- PostHog   : click / rage-click positions and scroll depth per URL (Heatmaps API).
              Requires posthog-js on the site with heatmaps enabled and a *personal* API key.
- Microsoft Clarity : per-URL, per-device behaviour metrics from the Data Export API
              (scroll depth, dead / rage / error clicks, quick-backs, script errors).
              Clarity's API does not export click coordinates, so it never produces a
              heatmap image; the visual heatmap lives in the Clarity dashboard.

Rules:
- Only credentials the organisation connected itself are used (no cross-tenant or
  platform fallback).
- Nothing is estimated. A provider that is connected but has no data for the audited
  URLs is reported as CONNECTED_NO_DATA, not as zero behaviour.
- Clarity allows ~10 export requests per project per day, so responses are cached.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from app.core.config import data_path

logger = logging.getLogger("dristik.connectors.behavior")

HTTP_TIMEOUT = 20.0
CLARITY_URL = "https://www.clarity.ms/export-data/api/v1/project-live-insights"
CLARITY_CACHE_SECONDS = 6 * 3600
POSTHOG_WINDOW = "-30d"
MAX_POINTS_PER_VIEW = 4000

# PostHog viewport buckets. Mobile and desktop layouts differ, so clicks are never mixed.
DEVICES: Dict[str, Tuple[Optional[int], Optional[int]]] = {
    "desktop": (1024, None),
    "mobile": (None, 767),
}

HttpGet = Callable[..., Tuple[int, Any]]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _default_get(url: str, headers: Dict[str, str], params: Optional[Dict[str, Any]] = None) -> Tuple[int, Any]:
    import httpx

    resp = httpx.get(url, headers=headers, params=params, timeout=HTTP_TIMEOUT)
    try:
        body = resp.json()
    except ValueError:
        body = None
    return resp.status_code, body


def norm_url(u: str) -> str:
    """Comparable form of a URL: host + path, no scheme, no query, no trailing slash."""
    s = (u or "").strip()
    if not s:
        return ""
    if "://" not in s:
        s = "https://" + s.lstrip("/")
    p = urlparse(s)
    host = (p.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = (p.path or "/").rstrip("/") or "/"
    return f"{host}{path}"


# --------------------------------------------------------------------------- #
# Credentials (per organisation, BYOK only)
# --------------------------------------------------------------------------- #


def resolve_credentials(org_id: Optional[str]) -> Dict[str, Dict[str, str]]:
    """Return {'posthog': {...}, 'clarity': {...}} for connectors this org connected."""
    out: Dict[str, Dict[str, str]] = {}
    org = (org_id or "").strip()
    if not org:
        return out
    try:
        from app.connectors.store import connector_store
        from app.domain.enums import ConnectorHealthStatus, ConnectorType

        for integ in connector_store.list_integrations(org_id=org):
            if integ.status != ConnectorHealthStatus.CONNECTED:
                continue
            if integ.provider not in (ConnectorType.POSTHOG, ConnectorType.CLARITY):
                continue
            creds = connector_store.get_credentials(integ.integration_id)
            if not creds:
                continue
            extra = dict(creds.extra or {})
            key = (creds.api_key or extra.get("api_key") or "").strip()
            if not key:
                continue
            if integ.provider == ConnectorType.POSTHOG:
                project = (creds.project_id or extra.get("project_id") or "").strip()
                if project:
                    out["posthog"] = {
                        "api_key": key,
                        "project_id": project,
                        "host": (extra.get("host") or "https://us.posthog.com").rstrip("/"),
                        "integration_id": integ.integration_id,
                    }
            else:
                out["clarity"] = {"api_key": key, "integration_id": integ.integration_id}
    except Exception as exc:  # never block an audit on connector lookup
        logger.warning("behavior credential lookup failed: %s", exc)
    return out


# --------------------------------------------------------------------------- #
# Microsoft Clarity
# --------------------------------------------------------------------------- #

_CLARITY_FIELDS = {
    # metricName (lower) -> {source field (lower) -> output key}
    "traffic": {"totalsessioncount": "sessions", "distantusercount": "users", "pagespersessionpercentage": "pages_per_session"},
    "scrolldepth": {"averagescrolldepth": "avg_scroll_depth_pct"},
    "engagementtime": {"totaltime": "engagement_total_s", "activetime": "engagement_active_s"},
    "deadclickcount": {"sessionswithmetricpercentage": "dead_click_sessions_pct"},
    "rageclickcount": {"sessionswithmetricpercentage": "rage_click_sessions_pct"},
    "errorclickcount": {"sessionswithmetricpercentage": "error_click_sessions_pct"},
    "quickbackclick": {"sessionswithmetricpercentage": "quickback_sessions_pct"},
    "excessivescroll": {"sessionswithmetricpercentage": "excessive_scroll_sessions_pct"},
    "scripterrorcount": {"sessionswithmetricpercentage": "script_error_sessions_pct"},
}


def _num(v: Any) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_clarity(body: Any) -> Dict[str, Any]:
    """Flatten Clarity metric groups into {url_norm: {device: {metric: value}}} plus site totals."""
    groups = body if isinstance(body, list) else (body or {}).get("data", []) if isinstance(body, dict) else []
    per_url: Dict[str, Dict[str, Dict[str, float]]] = {}
    totals: Dict[str, float] = {}
    for grp in groups:
        if not isinstance(grp, dict):
            continue
        mapping = _CLARITY_FIELDS.get(str(grp.get("metricName", "")).replace(" ", "").lower())
        if not mapping:
            continue
        for row in grp.get("information") or []:
            if not isinstance(row, dict):
                continue
            lower = {str(k).lower(): v for k, v in row.items()}
            url = lower.get("url") or lower.get("page") or ""
            device = str(lower.get("device") or "all").lower()
            for src, dst in mapping.items():
                val = _num(lower.get(src))
                if val is None:
                    continue
                if url:
                    slot = per_url.setdefault(norm_url(str(url)), {}).setdefault(device, {})
                    if dst == "sessions":
                        slot[dst] = slot.get(dst, 0.0) + val
                    else:
                        slot[dst] = val
                if dst == "sessions":
                    totals["sessions"] = totals.get("sessions", 0.0) + val
    return {"per_url": per_url, "totals": totals}


def _clarity_cache_path(api_key: str) -> Path:
    digest = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:20]
    p = Path(data_path("behavior_cache"))
    p.mkdir(parents=True, exist_ok=True)
    return p / f"clarity_{digest}.json"


def fetch_clarity(creds: Dict[str, str], *, http_get: Optional[HttpGet] = None, use_cache: bool = True) -> Dict[str, Any]:
    cache = _clarity_cache_path(creds["api_key"])
    if use_cache and cache.is_file() and time.time() - cache.stat().st_mtime < CLARITY_CACHE_SECONDS:
        try:
            cached = json.loads(cache.read_text())
            cached["from_cache"] = True
            return cached
        except ValueError:
            pass
    get = http_get or _default_get
    headers = {"Authorization": f"Bearer {creds['api_key']}", "Content-Type": "application/json"}
    params = {"numOfDays": 3, "dimension1": "URL", "dimension2": "Device"}
    try:
        code, body = get(CLARITY_URL, headers=headers, params=params)
    except Exception as exc:
        return {"state": "ERROR", "error": f"Clarity request failed: {exc}"}
    if code == 401 or code == 403:
        return {"state": "ERROR", "error": "Clarity rejected the API token. Reconnect Clarity with a new Data Export token."}
    if code == 429:
        return {"state": "RATE_LIMITED", "error": "Clarity's daily export limit (about 10 requests per project) is used up. Try again tomorrow."}
    if code != 200:
        return {"state": "ERROR", "error": f"Clarity returned HTTP {code}."}
    parsed = parse_clarity(body)
    result = {
        "state": "MEASURED" if parsed["per_url"] else "CONNECTED_NO_DATA",
        "window_days": 3,
        "fetched_at": _now(),
        "per_url": parsed["per_url"],
        "site_sessions": parsed["totals"].get("sessions"),
    }
    try:
        cache.write_text(json.dumps(result))
    except OSError:
        pass
    return result


# --------------------------------------------------------------------------- #
# PostHog heatmaps
# --------------------------------------------------------------------------- #


def _posthog_get(creds: Dict[str, str], params: Dict[str, Any], get: HttpGet) -> Tuple[int, Any]:
    url = f"{creds['host']}/api/projects/{creds['project_id']}/heatmaps/"
    return get(url, headers={"Authorization": f"Bearer {creds['api_key']}"}, params=params)


def _url_variants(url: str) -> List[str]:
    u = url.strip()
    base = u.rstrip("/")
    out = [u, base, base + "/"]
    if "://www." in base:
        out.append(base.replace("://www.", "://", 1))
    else:
        out.append(base.replace("://", "://www.", 1))
    return list(dict.fromkeys(x for x in out if x))


def fetch_posthog_page(creds: Dict[str, str], url: str, device: str, *, http_get: Optional[HttpGet] = None) -> Dict[str, Any]:
    """Click, rage-click and scroll-depth data for one URL and device bucket."""
    get = http_get or _default_get
    vmin, vmax = DEVICES[device]
    base: Dict[str, Any] = {"date_from": POSTHOG_WINDOW, "aggregation": "total_count"}
    if vmin is not None:
        base["viewport_width_min"] = vmin
    if vmax is not None:
        base["viewport_width_max"] = vmax

    matched_url = None
    clicks: List[Dict[str, Any]] = []
    for variant in _url_variants(url):
        code, body = _posthog_get(creds, {**base, "type": "click", "url_exact": variant}, get)
        if code in (401, 403):
            return {"state": "ERROR", "error": "PostHog rejected the personal API key (it needs read access to heatmaps for this project)."}
        if code != 200:
            return {"state": "ERROR", "error": f"PostHog returned HTTP {code}."}
        rows = (body or {}).get("results") or []
        if rows:
            matched_url, clicks = variant, rows
            break
    if not matched_url:
        return {"state": "NO_DATA"}

    def _points(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        pts = []
        for r in rows:
            x, y, n = _num(r.get("pointer_relative_x")), _num(r.get("pointer_y")), _num(r.get("count"))
            if x is None or y is None or not n:
                continue
            pts.append({"x": round(x, 4), "y": round(y, 1), "n": int(n), "fixed": bool(r.get("pointer_target_fixed"))})
        pts.sort(key=lambda p: -p["n"])
        return pts[:MAX_POINTS_PER_VIEW]

    out: Dict[str, Any] = {"state": "MEASURED", "matched_url": matched_url, "clicks": _points(clicks)}
    code, body = _posthog_get(creds, {**base, "type": "rageclick", "url_exact": matched_url}, get)
    if code == 200:
        out["rage_clicks"] = _points((body or {}).get("results") or [])
    code, body = _posthog_get(creds, {**base, "type": "scrolldepth", "url_exact": matched_url}, get)
    if code == 200:
        buckets = []
        for r in (body or {}).get("results") or []:
            depth, cum = _num(r.get("scroll_depth_bucket")), _num(r.get("cumulative_count"))
            if depth is not None and cum is not None:
                buckets.append({"depth_px": int(depth), "visitors": int(cum)})
        buckets.sort(key=lambda b: b["depth_px"])
        out["scroll"] = buckets
    out["total_clicks"] = sum(p["n"] for p in out["clicks"])
    return out


def fetch_posthog(creds: Dict[str, str], urls: List[str], *, http_get: Optional[HttpGet] = None) -> Dict[str, Any]:
    pages: Dict[str, Dict[str, Any]] = {}
    any_data = False
    for url in urls:
        for device in DEVICES:
            res = fetch_posthog_page(creds, url, device, http_get=http_get)
            if res.get("state") == "ERROR":
                return {"state": "ERROR", "error": res.get("error"), "fetched_at": _now()}
            if res.get("state") == "MEASURED":
                any_data = True
                pages.setdefault(norm_url(url), {"url": url, "devices": {}})["devices"][device] = res
    return {
        "state": "MEASURED" if any_data else "CONNECTED_NO_DATA",
        "window": "last 30 days",
        "fetched_at": _now(),
        "pages": pages,
    }


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #

SETUP_GUIDE = {
    "posthog": [
        "Install posthog-js on the website (heatmaps are captured by default).",
        "In PostHog: Settings → Personal API keys → create a key with read access to this project.",
        "In Dristik: Integrations → PostHog → paste the personal key and the project ID.",
    ],
    "clarity": [
        "Install the Microsoft Clarity tracking code on the website.",
        "In Clarity (project admin): Settings → Data Export → Generate new API token.",
        "In Dristik: Integrations → Microsoft Clarity → paste the token.",
    ],
}


def collect_behavior_analytics(
    org_id: Optional[str],
    page_urls: List[str],
    *,
    http_get: Optional[HttpGet] = None,
    use_cache: bool = True,
) -> Dict[str, Any]:
    """Fetch behaviour data for the audited URLs from every connector this org connected."""
    creds = resolve_credentials(org_id)
    urls = [u for u in dict.fromkeys(page_urls) if u]
    providers: Dict[str, Any] = {}

    if "posthog" in creds:
        providers["posthog"] = fetch_posthog(creds["posthog"], urls, http_get=http_get)
    else:
        providers["posthog"] = {"state": "NOT_CONNECTED"}

    if "clarity" in creds:
        clar = fetch_clarity(creds["clarity"], http_get=http_get, use_cache=use_cache)
        if clar.get("per_url"):
            wanted = {norm_url(u): u for u in urls}
            clar["audited_pages"] = {wanted[k]: v for k, v in clar["per_url"].items() if k in wanted}
            if clar.get("state") == "MEASURED" and not clar["audited_pages"]:
                clar["state"] = "CONNECTED_NO_DATA"
                clar["note"] = "Clarity has data for this project, but none for the audited URLs in the last 3 days."
        providers["clarity"] = clar
    else:
        providers["clarity"] = {"state": "NOT_CONNECTED"}

    states = {p.get("state") for p in providers.values()}
    if "MEASURED" in states:
        status = "MEASURED"
    elif states & {"CONNECTED_NO_DATA", "RATE_LIMITED", "ERROR"}:
        status = "CONNECTED_NOT_MEASURED"
    else:
        status = "NOT_CONNECTED"
    return {
        "status": status,
        "collected_at": _now(),
        "audited_urls": urls,
        "providers": providers,
        "heatmap_available": providers.get("posthog", {}).get("state") == "MEASURED",
        "setup_guide": SETUP_GUIDE,
    }
