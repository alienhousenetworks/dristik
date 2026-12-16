"""
Live Google API helpers for Search Console and GA4.

A credentials file is not a measurement. These helpers either return the
API payload or raise. Callers must not label a failure as MEASURED.
"""
from __future__ import annotations

import json
import time
from base64 import urlsafe_b64encode
from typing import Any, Dict, List
from urllib.parse import quote

import httpx


_GSC_SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
_GA4_SCOPE = "https://www.googleapis.com/auth/analytics.readonly"


def load_service_account(credentials_source: str | Dict[str, Any]) -> Dict[str, Any]:
    if isinstance(credentials_source, dict):
        data = credentials_source
    elif isinstance(credentials_source, str):
        trimmed = credentials_source.strip()
        if trimmed.startswith("{"):
            data = json.loads(trimmed)
        else:
            with open(credentials_source, "r", encoding="utf-8") as handle:
                data = json.load(handle)
    else:
        raise ValueError("Invalid credentials source type.")

    if data.get("type") != "service_account" or not data.get("private_key") or not data.get("client_email"):
        raise ValueError("Credentials file is not a Google service account JSON with client_email and private_key.")
    return data


def _b64(raw: bytes) -> str:
    return urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def service_account_access_token(credentials_source: str | Dict[str, Any], scopes: List[str], timeout: float = 15.0) -> str:
    """Exchange a service-account JWT for an OAuth access token. Raises on failure."""
    account = load_service_account(credentials_source)
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
    except ImportError as exc:
        raise RuntimeError(
            "The cryptography package is required to sign Google service-account tokens."
        ) from exc

    now = int(time.time())
    header = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode("utf-8"))
    claims = _b64(json.dumps({
        "iss": account["client_email"],
        "scope": " ".join(scopes),
        "aud": "https://oauth2.googleapis.com/token",
        "iat": now,
        "exp": now + 3600,
    }).encode("utf-8"))
    signing_input = f"{header}.{claims}".encode("ascii")
    key = serialization.load_pem_private_key(account["private_key"].encode("utf-8"), password=None)
    signature = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    assertion = signing_input.decode("ascii") + "." + _b64(signature)

    with httpx.Client(timeout=timeout) as client:
        response = client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            },
        )
    if response.status_code != 200:
        raise RuntimeError(f"Google token exchange failed ({response.status_code}): {response.text[:300]}")
    token = response.json().get("access_token")
    if not token:
        raise RuntimeError("Google token exchange returned no access_token.")
    return str(token)


def query_search_console(credentials_path: str, domain: str, days: int = 90, timeout: float = 20.0) -> Dict[str, Any]:
    """Query Search Analytics. Raises unless Google returns HTTP 200."""
    token = service_account_access_token(credentials_path, [_GSC_SCOPE], timeout=timeout)
    end = time.strftime("%Y-%m-%d", time.gmtime())
    start = time.strftime("%Y-%m-%d", time.gmtime(time.time() - max(1, days) * 86400))
    body = {
        "startDate": start,
        "endDate": end,
        "dimensions": ["query"],
        "rowLimit": 25,
    }
    site_candidates = [f"sc-domain:{domain}", f"https://{domain}/", f"https://{domain}"]
    last_error = "No Search Console property matched this domain."
    with httpx.Client(timeout=timeout) as client:
        for site in site_candidates:
            url = f"https://searchconsole.googleapis.com/webmasters/v3/sites/{quote(site, safe='')}/searchAnalytics/query"
            response = client.post(url, json=body, headers={"Authorization": f"Bearer {token}"})
            if response.status_code == 200:
                return response.json()
            last_error = f"{site} -> HTTP {response.status_code}: {response.text[:240]}"
    raise RuntimeError(last_error)


def refresh_google_access_token(refresh_token: str, timeout: float = 15.0) -> str:
    """Exchange a stored refresh token for a new access token. Raises on failure."""
    from app.core.config import settings

    client_id, client_secret = settings.get_external_google_oauth()
    if not client_id or not client_secret or not refresh_token:
        raise RuntimeError("Google refresh token is not available.")
    with httpx.Client(timeout=timeout) as client:
        response = client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
    if response.status_code != 200:
        raise RuntimeError(f"Google token refresh failed ({response.status_code}): {response.text[:240]}")
    token = response.json().get("access_token")
    if not token:
        raise RuntimeError("Google token refresh returned no access_token.")
    return str(token)


def _domain_host(domain: str) -> str:
    return domain.replace("https://", "").replace("http://", "").split("/")[0].strip()


def search_console_site_host(site: str) -> str:
    """Hostname of a domain property, URL-prefix property, or bare host."""
    text = str(site or "").strip().lower()
    if text.startswith("sc-domain:"):
        text = text.split(":", 1)[1]
    text = text.replace("https://", "").replace("http://", "")
    text = text.split("/")[0].split(":")[0]
    if text.startswith("www."):
        text = text[4:]
    return text


def matching_search_console_sites(sites: List[str], domain: str) -> List[str]:
    """Properties whose host is the audited domain. Another site's property is not a match."""
    host = search_console_site_host(domain)
    if not host:
        return []
    return [site for site in sites if site and search_console_site_host(site) == host]


def list_search_console_sites(access_token: str, timeout: float = 20.0) -> List[str]:
    """List Search Console properties for this token. Raises on HTTP 401 so the caller can refresh."""
    with httpx.Client(timeout=timeout) as client:
        response = client.get(
            "https://searchconsole.googleapis.com/webmasters/v3/sites",
            headers={"Authorization": f"Bearer {access_token}"},
        )
    if response.status_code == 401:
        raise RuntimeError(f"401 {response.text[:200]}")
    if response.status_code != 200:
        raise RuntimeError(f"sites.list HTTP {response.status_code}: {response.text[:200]}")
    payload = response.json()
    entries = payload.get("siteEntry") if isinstance(payload, dict) else None
    sites = []
    for entry in entries or []:
        if isinstance(entry, dict) and entry.get("siteUrl"):
            sites.append(str(entry["siteUrl"]))
    return sites


def query_search_analytics_token(
    access_token: str,
    domain: str,
    days: int = 28,
    timeout: float = 20.0,
    dimensions: List[str] | None = None,
) -> Dict[str, Any]:
    """Query Search Analytics with a user OAuth token. Raises unless Google returns HTTP 200."""
    host = _domain_host(domain)
    end = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 2 * 86400))
    start = time.strftime("%Y-%m-%d", time.gmtime(time.time() - (max(1, days) + 2) * 86400))
    body = {
        "startDate": start,
        "endDate": end,
        "dimensions": dimensions or ["query", "page"],
        "rowLimit": 25,
    }
    listed: List[str] | None = None
    try:
        listed = list_search_console_sites(access_token, timeout)
    except RuntimeError as exc:
        if "401" in str(exc):
            raise
        listed = None
    if listed is not None:
        sites = matching_search_console_sites(listed, host)
        if not sites:
            readable = ", ".join(listed[:8]) if listed else "no properties"
            raise RuntimeError(
                "property_mismatch: This Google account has no Search Console property for "
                f"{host}. It can read: {readable}."
            )
    else:
        sites = [f"sc-domain:{host}", f"https://{host}/", f"https://{host}", f"http://{host}/"]
        if host.startswith("www."):
            bare = host[4:]
            sites.extend([f"sc-domain:{bare}", f"https://{bare}/"])
        else:
            sites.append(f"https://www.{host}/")
    last_error = "No Search Console property matched this domain."
    with httpx.Client(timeout=timeout) as client:
        for site in sites:
            url = f"https://searchconsole.googleapis.com/webmasters/v3/sites/{quote(site, safe='')}/searchAnalytics/query"
            response = client.post(url, json=body, headers={"Authorization": f"Bearer {access_token}"})
            if response.status_code == 200:
                payload = response.json()
                if isinstance(payload, dict):
                    payload["_property"] = site
                    return payload
                return {"rows": [], "_property": site}
            if response.status_code == 401:
                raise RuntimeError(f"401 {response.text[:200]}")
            last_error = f"{site} -> HTTP {response.status_code}: {response.text[:240]}"
    raise RuntimeError(last_error)


def query_ga4_with_token(
    access_token: str,
    property_id: str,
    include_pages: bool = True,
    timeout: float = 20.0,
) -> Dict[str, Any]:
    """Run a 30-day GA4 report with a user OAuth token. Raises unless the Data API returns HTTP 200."""
    clean = (property_id or "").strip()
    if clean.startswith("properties/"):
        clean = clean.split("/", 1)[1]
    if not clean or not clean.isdigit():
        raise RuntimeError("GA4 property id is missing.")
    url = f"https://analyticsdata.googleapis.com/v1beta/properties/{clean}:runReport"
    metrics = [
        {"name": "sessions"},
        {"name": "bounceRate"},
        {"name": "averageSessionDuration"},
        {"name": "conversions"},
        {"name": "engagementRate"},
    ]
    body: Dict[str, Any] = {
        "dateRanges": [{"startDate": "30daysAgo", "endDate": "today"}],
        "metrics": metrics,
    }
    if include_pages:
        body["dimensions"] = [{"name": "pagePath"}]
        body["metricAggregations"] = ["TOTAL"]
        body["limit"] = 50
    else:
        body["limit"] = 1

    with httpx.Client(timeout=timeout) as client:
        response = client.post(url, json=body, headers={"Authorization": f"Bearer {access_token}"})
    if response.status_code == 401:
        raise RuntimeError(f"401 {response.text[:200]}")
    if response.status_code != 200 and include_pages:
        # Fallback to sitewide totals if dimensions query is restricted
        return query_ga4_with_token(access_token, property_id, include_pages=False, timeout=timeout)
    if response.status_code != 200:
        raise RuntimeError(f"GA4 Data API failed ({response.status_code}): {response.text[:300]}")
    payload = response.json()
    return payload if isinstance(payload, dict) else {}


def query_ga4(
    credentials_source: str | Dict[str, Any],
    property_id: str,
    include_pages: bool = True,
    timeout: float = 20.0,
) -> Dict[str, Any]:
    """Run a 30-day GA4 report. Raises unless the Data API returns HTTP 200."""
    token = service_account_access_token(credentials_source, [_GA4_SCOPE], timeout=timeout)
    return query_ga4_with_token(token, property_id, include_pages=include_pages, timeout=timeout)


# --------------------------------------------------------------------------- #
# Conversion reports (CRO §6.6): events, device and source segments, revenue.
# --------------------------------------------------------------------------- #

def _conversion_report_bodies(key_metric: str) -> List[Dict[str, Any]]:
    rng = [{"startDate": "30daysAgo", "endDate": "today"}]
    return [
        # Every event with its count: the funnel uses form_start, generate_lead, form_submit, click events, purchase.
        {"dateRanges": rng, "dimensions": [{"name": "eventName"}], "metrics": [{"name": "eventCount"}], "limit": 100},
        {"dateRanges": rng, "dimensions": [{"name": "deviceCategory"}],
         "metrics": [{"name": "sessions"}, {"name": key_metric}, {"name": "totalRevenue"}], "limit": 10},
        {"dateRanges": rng, "dimensions": [{"name": "sessionDefaultChannelGroup"}],
         "metrics": [{"name": "sessions"}, {"name": key_metric}, {"name": "totalRevenue"}], "limit": 20},
        {"dateRanges": rng, "dimensions": [{"name": "landingPagePlusQueryString"}],
         "metrics": [{"name": "sessions"}, {"name": key_metric}, {"name": "totalRevenue"}, {"name": "bounceRate"}], "limit": 50},
        {"dateRanges": rng, "metrics": [{"name": "totalRevenue"}, {"name": "purchaseRevenue"}, {"name": "transactions"},
                                        {"name": key_metric}], "limit": 1},
    ]


def query_ga4_conversion_reports(access_token: str, property_id: str, timeout: float = 20.0) -> Dict[str, Any]:
    """Five GA4 reports in one batch. ``keyEvents`` is tried first; older properties fall back to
    ``conversions``. Raises on 401 so the caller can refresh the token."""
    clean = (property_id or "").strip()
    if clean.startswith("properties/"):
        clean = clean.split("/", 1)[1]
    if not clean.isdigit():
        raise RuntimeError("GA4 property id is missing.")
    url = f"https://analyticsdata.googleapis.com/v1beta/properties/{clean}:batchRunReports"
    last = ""
    with httpx.Client(timeout=timeout) as client:
        for key_metric in ("keyEvents", "conversions"):
            response = client.post(url, json={"requests": _conversion_report_bodies(key_metric)},
                                   headers={"Authorization": f"Bearer {access_token}"})
            if response.status_code == 401:
                raise RuntimeError(f"401 {response.text[:200]}")
            if response.status_code == 200:
                payload = response.json() if isinstance(response.json(), dict) else {}
                payload["_key_metric"] = key_metric
                return payload
            last = f"GA4 batch report failed ({response.status_code}): {response.text[:240]}"
    raise RuntimeError(last)


def parse_ga4_conversion_reports(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Turn the batch into {events, devices, sources, landing_pages, revenue}. Absent data stays absent."""
    reports = list(payload.get("reports") or [])
    key = payload.get("_key_metric") or "keyEvents"

    def rows(report: Dict[str, Any]) -> List[Dict[str, Any]]:
        mh = [m.get("name") for m in report.get("metricHeaders") or []]
        dh = [d.get("name") for d in report.get("dimensionHeaders") or []]
        out = []
        for row in report.get("rows") or []:
            dims = {dh[i]: (c or {}).get("value") for i, c in enumerate(row.get("dimensionValues") or []) if i < len(dh)}
            mets = {}
            for i, c in enumerate(row.get("metricValues") or []):
                try:
                    mets[mh[i]] = float((c or {}).get("value"))
                except (TypeError, ValueError, IndexError):
                    continue
            out.append({**dims, **mets})
        return out

    def seg(report: Dict[str, Any], dim: str) -> List[Dict[str, Any]]:
        return [{"segment": r.get(dim), "sessions": int(r.get("sessions") or 0),
                 "key_events": int(r[key]) if r.get(key) is not None else None,
                 "revenue": round(r["totalRevenue"], 2) if r.get("totalRevenue") is not None else None} for r in rows(report)]

    result: Dict[str, Any] = {"key_metric": key}
    if len(reports) > 0:
        result["events"] = {r["eventName"]: int(r.get("eventCount") or 0) for r in rows(reports[0]) if r.get("eventName")}
    if len(reports) > 1:
        result["devices"] = seg(reports[1], "deviceCategory")
    if len(reports) > 2:
        result["sources"] = seg(reports[2], "sessionDefaultChannelGroup")
    if len(reports) > 3:
        result["landing_page_revenue"] = [
            {"page": r.get("landingPagePlusQueryString"), "sessions": int(r.get("sessions") or 0),
             "key_events": int(r[key]) if r.get(key) is not None else None,
             "revenue": round(r["totalRevenue"], 2) if r.get("totalRevenue") is not None else None,
             "bounce_rate_pct": round(r["bounceRate"] * 100.0, 1) if r.get("bounceRate") is not None else None}
            for r in rows(reports[3])]
    if len(reports) > 4:
        tot = (rows(reports[4]) or [{}])[0]
        result["revenue"] = {"total_revenue": tot.get("totalRevenue"), "purchase_revenue": tot.get("purchaseRevenue"),
                             "transactions": int(tot["transactions"]) if tot.get("transactions") is not None else None}
    return result


# --------------------------------------------------------------------------- #
# Date-ranged, page-filtered queries for post-deployment outcome measurement.
# A fix is judged by comparing the same page before and after it went live,
# so these take explicit date windows instead of "the last N days".
# --------------------------------------------------------------------------- #

def resolve_search_console_site(access_token: str, domain: str, timeout: float = 20.0) -> str:
    """The Search Console property this token can read for ``domain``. Raises when there is none."""
    sites = matching_search_console_sites(list_search_console_sites(access_token, timeout), domain)
    if not sites:
        raise RuntimeError(f"property_mismatch: no Search Console property for {_domain_host(domain)}.")
    # Prefer a domain property: it covers http/https and www/non-www variants of the page.
    sites.sort(key=lambda s: 0 if s.startswith("sc-domain:") else 1)
    return sites[0]


def query_search_analytics_window(
    access_token: str,
    site: str,
    start_date: str,
    end_date: str,
    *,
    page: str | None = None,
    exclude_page: str | None = None,
    timeout: float = 20.0,
) -> Dict[str, Any]:
    """Totals (clicks, impressions, ctr, position) for one date window.

    ``page`` restricts to one URL; ``exclude_page`` gives the rest of the site (the control group).
    Returns zeros only when Google answered with no rows: that is a measured zero, not a missing one.
    Raises on any non-200 so the caller never reports an unanswered query as a measurement.
    """
    body: Dict[str, Any] = {"startDate": start_date, "endDate": end_date, "dataState": "final"}
    filters = []
    if page:
        filters.append({"dimension": "page", "operator": "equals", "expression": page})
    if exclude_page:
        filters.append({"dimension": "page", "operator": "notEquals", "expression": exclude_page})
    if filters:
        body["dimensionFilterGroups"] = [{"groupType": "and", "filters": filters}]
    url = f"https://searchconsole.googleapis.com/webmasters/v3/sites/{quote(site, safe='')}/searchAnalytics/query"
    with httpx.Client(timeout=timeout) as client:
        response = client.post(url, json=body, headers={"Authorization": f"Bearer {access_token}"})
    if response.status_code == 401:
        raise RuntimeError(f"401 {response.text[:200]}")
    if response.status_code != 200:
        raise RuntimeError(f"searchAnalytics HTTP {response.status_code}: {response.text[:240]}")
    rows = (response.json() or {}).get("rows") or []
    row = rows[0] if rows else {}
    return {
        "clicks": float(row.get("clicks") or 0.0),
        "impressions": float(row.get("impressions") or 0.0),
        "ctr": float(row["ctr"]) if row.get("ctr") is not None else None,
        "position": float(row["position"]) if row.get("position") is not None else None,
    }


def query_ga4_page_windows(
    access_token: str,
    property_id: str,
    page_path: str,
    windows: List[Dict[str, str]],
    timeout: float = 20.0,
) -> Dict[str, Any]:
    """Sessions, key events and revenue for one landing page and for the whole site, per date window.

    ``windows`` is a list of {"startDate", "endDate", "name"} (GA4 allows up to 4 ranges per request).
    Returns {"page": {name: metrics}, "site": {name: metrics}, "key_metric": ...}. Raises on failure.
    """
    clean = (property_id or "").strip()
    if clean.startswith("properties/"):
        clean = clean.split("/", 1)[1]
    if not clean.isdigit():
        raise RuntimeError("GA4 property id is missing.")
    url = f"https://analyticsdata.googleapis.com/v1beta/properties/{clean}:batchRunReports"
    ranges = [{"startDate": w["startDate"], "endDate": w["endDate"], "name": w["name"]} for w in windows[:4]]

    def _body(key_metric: str, with_page: bool) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "dateRanges": ranges,
            "metrics": [{"name": "sessions"}, {"name": key_metric}, {"name": "totalRevenue"}],
        }
        if with_page:
            body["dimensionFilter"] = {"filter": {"fieldName": "landingPage",
                                                   "stringFilter": {"matchType": "EXACT", "value": page_path}}}
        return body

    def _parse(report: Dict[str, Any], key_metric: str) -> Dict[str, Dict[str, float]]:
        names = [m.get("name") for m in report.get("metricHeaders") or []]
        dim_names = [d.get("name") for d in report.get("dimensionHeaders") or []]
        out: Dict[str, Dict[str, float]] = {w["name"]: {"sessions": 0.0, "key_events": 0.0, "revenue": 0.0} for w in ranges}
        for row in report.get("rows") or []:
            dims = row.get("dimensionValues") or []
            label = None
            for i, d in enumerate(dims):
                if i < len(dim_names) and dim_names[i] == "dateRange":
                    label = (d or {}).get("value")
            if label is None and len(ranges) == 1:
                label = ranges[0]["name"]
            if label not in out:
                continue
            for i, cell in enumerate(row.get("metricValues") or []):
                try:
                    value = float((cell or {}).get("value"))
                except (TypeError, ValueError):
                    continue
                name = names[i] if i < len(names) else ""
                if name == "sessions":
                    out[label]["sessions"] += value
                elif name == key_metric:
                    out[label]["key_events"] += value
                elif name == "totalRevenue":
                    out[label]["revenue"] += value
        return out

    last = ""
    with httpx.Client(timeout=timeout) as client:
        for key_metric in ("keyEvents", "conversions"):
            response = client.post(
                url,
                json={"requests": [_body(key_metric, True), _body(key_metric, False)]},
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if response.status_code == 401:
                raise RuntimeError(f"401 {response.text[:200]}")
            if response.status_code == 200:
                reports = (response.json() or {}).get("reports") or [{}, {}]
                return {
                    "key_metric": key_metric,
                    "page": _parse(reports[0] if reports else {}, key_metric),
                    "site": _parse(reports[1] if len(reports) > 1 else {}, key_metric),
                }
            last = f"GA4 window report failed ({response.status_code}): {response.text[:240]}"
    raise RuntimeError(last)


def inspect_url(access_token: str, site: str, page_url: str, timeout: float = 20.0) -> Dict[str, Any]:
    """Search Console URL Inspection: Google's own view of one page (indexed?, last crawl, canonical)."""
    with httpx.Client(timeout=timeout) as client:
        response = client.post(
            "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect",
            json={"inspectionUrl": page_url, "siteUrl": site},
            headers={"Authorization": f"Bearer {access_token}"},
        )
    if response.status_code == 401:
        raise RuntimeError(f"401 {response.text[:200]}")
    if response.status_code != 200:
        raise RuntimeError(f"urlInspection HTTP {response.status_code}: {response.text[:240]}")
    idx = ((response.json() or {}).get("inspectionResult") or {}).get("indexStatusResult") or {}
    return {
        "verdict": idx.get("verdict"),
        "coverage_state": idx.get("coverageState"),
        "indexing_state": idx.get("indexingState"),
        "robots_txt_state": idx.get("robotsTxtState"),
        "page_fetch_state": idx.get("pageFetchState"),
        "last_crawl_time": idx.get("lastCrawlTime"),
        "google_canonical": idx.get("googleCanonical"),
        "user_canonical": idx.get("userCanonical"),
    }


def resubmit_sitemaps(access_token: str, site: str, timeout: float = 20.0) -> Dict[str, Any]:
    """Resubmit the site's registered sitemaps so Google re-reads them after a fix goes live.

    Needs the full ``webmasters`` scope; with read-only access Google answers 403 and the state says so.
    Only sitemaps already registered in Search Console are resubmitted; none are invented.
    """
    from urllib.parse import quote

    base = f"https://www.googleapis.com/webmasters/v3/sites/{quote(site, safe='')}/sitemaps"
    headers = {"Authorization": f"Bearer {access_token}"}
    with httpx.Client(timeout=timeout) as client:
        listed = client.get(base, headers=headers)
        if listed.status_code != 200:
            raise RuntimeError(f"sitemaps.list HTTP {listed.status_code}: {listed.text[:200]}")
        paths = [s.get("path") for s in (listed.json() or {}).get("sitemap") or [] if s.get("path")]
        if not paths:
            return {"state": "NO_SITEMAP", "reason": "No sitemap is registered in Search Console for this property."}
        done, refused = [], []
        for path in paths[:10]:
            r = client.put(f"{base}/{quote(path, safe='')}", headers=headers)
            if r.status_code in (200, 204):
                done.append(path)
            elif r.status_code == 403:
                return {"state": "NEEDS_WRITE_SCOPE",
                        "reason": "Search Console is connected read-only; reconnect with the 'webmasters' scope (or give the "
                                  "service account Owner access) to let Dristik resubmit sitemaps after a fix goes live."}
            else:
                refused.append({"path": path, "status": r.status_code})
    return {"state": "SUBMITTED" if done else "FAILED", "sitemaps": done, "failed": refused}


def query_pages_for_query(access_token: str, site: str, query: str, start_date: str, end_date: str,
                          timeout: float = 20.0, row_limit: int = 50) -> List[Dict[str, Any]]:
    """Pages that already earn impressions for searches containing ``query`` (Search Console)."""
    body = {"startDate": start_date, "endDate": end_date, "dimensions": ["page"], "rowLimit": row_limit,
            "dimensionFilterGroups": [{"filters": [{"dimension": "query", "operator": "contains", "expression": query.lower()}]}]}
    url = f"https://searchconsole.googleapis.com/webmasters/v3/sites/{quote(site, safe='')}/searchAnalytics/query"
    with httpx.Client(timeout=timeout) as client:
        response = client.post(url, json=body, headers={"Authorization": f"Bearer {access_token}"})
    if response.status_code != 200:
        raise RuntimeError(f"searchAnalytics HTTP {response.status_code}: {response.text[:240]}")
    return [{"page": r["keys"][0], "clicks": float(r.get("clicks") or 0), "impressions": float(r.get("impressions") or 0),
             "position": float(r["position"]) if r.get("position") is not None else None}
            for r in (response.json() or {}).get("rows") or [] if r.get("keys")]
