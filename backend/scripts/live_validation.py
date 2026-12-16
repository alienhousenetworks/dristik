"""
Live, read-only validation of the value loop on a real site.

Runs every step that can be checked without changing the site, against the real services connected to an
organisation, and prints PASS / FAIL / SKIP per step with the reason. Nothing is written to the site,
Search Console, GA4 or the CMS. Use it before claiming the loop works for a client:

    venv/bin/python scripts/live_validation.py --org <org_id> --site https://example.com [--page /pricing]

Steps
  1. Deep crawl (sitemap + links, up to --max-pages) and site-wide findings
  2. Search Console: property resolves, page-level clicks for the last 28 days, URL Inspection of the page
  3. Search Console write scope (needed to resubmit sitemaps after a fix) — reported, never exercised
  4. GA4: landing-page sessions / conversions / revenue for the page
  5. Search demand per page (the input to fix prioritisation)
  6. Each connected CMS / edge / repository connector: credentials work (read-only test_connection)
  7. Verifier: fetches the live page and checks a known element is detected (its <title>)
  8. Outcome measurement dry run: would a fix deployed 35 days ago on this page be measurable today?

Exit code is the number of FAILs, so it can gate a pilot.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List
from urllib.parse import urljoin, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

RESULTS: List[Dict[str, Any]] = []


def record(step: str, status: str, detail: str, data: Any = None) -> None:
    RESULTS.append({"step": step, "status": status, "detail": detail, "data": data})
    mark = {"PASS": "✔", "FAIL": "✘", "SKIP": "–", "WARN": "!"}[status]
    print(f"{mark} {status:<4} {step}: {detail}")


def run(step: str, fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - every failure is reported, never hidden
        record(step, "FAIL", f"{type(exc).__name__}: {str(exc)[:300]}")
        return None


async def step_crawl(org: str, site: str, max_pages: int) -> None:
    from app.api.routes.audits import deep_crawls as dc
    from app.crawl import site_index

    store = dc._store()
    job_id = "crawl_live_" + uuid.uuid4().hex[:10]
    store.create_job(job_id, org, site, max_pages, 6)
    t0 = time.monotonic()
    await dc._worker(job_id, org)
    job = store.get_job(job_id, org)
    with store._connect() as db:
        out = site_index.site_findings(db, org, job["origin_url"], job_id)
    secs = round(time.monotonic() - t0, 1)
    status = "PASS" if job["crawled"] > 0 else "FAIL"
    record("1. Deep crawl", status, f"{job['crawled']} crawled, {job['failed']} failed, {job['excluded']} excluded, "
           f"{out['sitemap_urls']} sitemap URLs in {secs}s; {len(out['findings'])} site-wide finding types",
           {"job": job, "findings": [{k: f[k] for k in ("key", "affected", "severity")} for f in out["findings"]]})


def step_search_console(org: str, page_url: str) -> None:
    from app.connectors.google.google_api import inspect_url, query_search_analytics_window, resolve_search_console_site
    from app.monitoring.outcome_measurement import _gsc_token

    host = urlparse(page_url).netloc
    token, creds = _gsc_token(org, host)
    if not token:
        record("2. Search Console", "FAIL", "No Search Console connection for this site: outcomes and prioritisation cannot be measured.")
        return
    site = resolve_search_console_site(token, host)
    end = date.today() - timedelta(days=3)
    totals = query_search_analytics_window(token, site, (end - timedelta(days=27)).isoformat(), end.isoformat(), page=page_url)
    record("2a. Search Console page data", "PASS" if totals["impressions"] else "WARN",
           f"property {site}; {int(totals['clicks'])} clicks / {int(totals['impressions'])} impressions in 28 days for {page_url}"
           + ("" if totals["impressions"] else " (no impressions: pick a page with traffic for the pilot)"), totals)
    insp = inspect_url(token, site, page_url)
    record("2b. URL Inspection", "PASS" if insp.get("verdict") else "WARN",
           f"verdict {insp.get('verdict')}, coverage '{insp.get('coverage_state')}', last crawl {insp.get('last_crawl_time')}", insp)
    if (creds or {}).get("type") == "service_account":
        record("3. Write scope", "WARN", "Service account: give it Owner on the property to allow sitemap resubmission.")
    else:
        scope = str((creds or {}).get("scope") or "")
        ok = "auth/webmasters " in scope + " " and "webmasters.readonly" not in scope.split()
        record("3. Write scope", "PASS" if ok else "WARN",
               "Full webmasters scope granted." if ok else "Read-only connection: sitemaps will not be resubmitted after fixes.")


def step_ga4(org: str, page_url: str) -> None:
    from app.monitoring.outcome_measurement import measure_ga4, measurement_windows

    pivot = datetime.now(timezone.utc) - timedelta(days=35)
    windows = measurement_windows(pivot, 30)
    res = measure_ga4(org, page_url, windows)
    status = {"MEASURED": "PASS", "NOT_CONNECTED": "FAIL"}.get(res.get("state"), "WARN")
    record("4. GA4 landing page", status, f"state {res.get('state')}: {res.get('reason') or json.dumps(res.get('post') or {})[:200]}", res)


def step_demand(org: str, site: str) -> None:
    from app.monitoring.outcome_measurement import page_search_demand

    demand = page_search_demand(org, site)
    top = sorted(demand.items(), key=lambda kv: -float(kv[1].get("clicks") or 0))[:5]
    record("5. Search demand", "PASS" if demand else "FAIL",
           f"{len(demand)} pages with demand; top: " + ", ".join(f"{urlparse(u).path} ({int(m.get('clicks') or 0)})" for u, m in top), top)


async def step_connectors(org: str) -> None:
    from app.connectors.store import connector_store

    integrations = list(connector_store.list_integrations(org))
    if not integrations:
        record("6. Connectors", "WARN", "No CMS / edge / repository connector: fixes cannot be applied automatically.")
        return
    for integ in integrations:
        name = f"6. Connector {getattr(integ.provider, 'value', integ.provider)} ({integ.name})"
        try:
            conn = connector_store.get_connector_for_org(integ.integration_id, org)
            if conn is None or not hasattr(conn, "test_connection"):
                record(name, "SKIP", "No connection test for this provider.")
                continue
            health = await conn.test_connection()
            state = str(getattr(getattr(health, "status", None), "value", getattr(health, "status", ""))).lower()
            ok = state == "connected" and bool(getattr(health, "authenticated", False))
            missing = getattr(health, "permissions_missing", None) or []
            record(name, "PASS" if ok and not missing else "WARN" if ok else "FAIL",
                   f"{state}; authenticated={getattr(health, 'authenticated', None)}"
                   + (f"; missing permissions: {', '.join(missing)}" if missing else "")
                   + (f"; {getattr(health, 'error', '')}" if getattr(health, "error", None) else ""))
        except Exception as exc:  # noqa: BLE001
            record(name, "FAIL", f"{type(exc).__name__}: {str(exc)[:200]}")


async def step_verifier(page_url: str) -> None:
    import httpx

    from app.domain.enums import Category, PatchOperation, PatchRiskLevel
    from app.domain.models import RemediationPatch
    from app.remediation.verifier import fix_present

    async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers={"User-Agent": "DristikBot/1.0"}) as c:
        html = (await c.get(page_url)).text
    from bs4 import BeautifulSoup

    title = (BeautifulSoup(html, "html.parser").title or None)
    title_text = title.get_text(strip=True) if title else ""
    if not title_text:
        record("7. Verifier", "WARN", "The page has no <title> to use as a known element.")
        return
    patch = RemediationPatch(patch_id="live", finding_id="live", title="title tag", category=Category.TECHNICAL_SEO,
                             risk_level=PatchRiskLevel.HUMAN_APPROVAL, target_file="html", operation=PatchOperation.REPLACE,
                             after_snippet=f"<title>{title_text}</title>", explanation="live check", target_url=page_url)
    ok = fix_present(html, patch)
    record("7. Verifier", "PASS" if ok else "FAIL", f"live <title> {'detected' if ok else 'NOT detected'} by the verifier ({title_text[:60]!r})")


def step_outcome_dry_run(org: str, page_url: str) -> None:
    from app.monitoring import outcome_measurement as om

    job = {"org_id": org, "analysis_id": "", "target_url": page_url, "milestone": "T+30d", "tier": "COMMERCIAL_OUTCOME",
           "live_at": (datetime.now(timezone.utc) - timedelta(days=35)).isoformat(), "deployment_id": "live", "patch_id": "live"}
    om._analysis_context = lambda _aid: {"website_url": page_url, "project_id": None}  # type: ignore[assignment]
    res = om.measure_job(job)
    if res is None:
        record("8. Outcome dry run", "FAIL", "No measurement source could be read for this page.")
        return
    record("8. Outcome dry run", "PASS" if res.get("overall_verdict") not in ("NOT_MEASURED",) else "WARN",
           f"verdict {res.get('overall_verdict')} (a pretend fix 35 days ago; shows the measurement runs end to end)",
           {k: res.get(k) for k in ("overall_verdict", "search_console", "ga4", "google_index")})


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--org", required=True)
    ap.add_argument("--site", required=True, help="https://example.com")
    ap.add_argument("--page", default="/", help="a page with search traffic, e.g. /pricing")
    ap.add_argument("--max-pages", type=int, default=300)
    ap.add_argument("--skip-crawl", action="store_true")
    ap.add_argument("--json", help="write the full results to this file")
    args = ap.parse_args()
    site = args.site.rstrip("/")
    page_url = urljoin(site + "/", args.page.lstrip("/"))

    print(f"Live validation for {site} (page {page_url}); read-only.\n")
    if not args.skip_crawl:
        run("1. Deep crawl", lambda: asyncio.run(step_crawl(args.org, site, args.max_pages)))
    run("2. Search Console", lambda: step_search_console(args.org, page_url))
    run("4. GA4 landing page", lambda: step_ga4(args.org, page_url))
    run("5. Search demand", lambda: step_demand(args.org, site))
    run("6. Connectors", lambda: asyncio.run(step_connectors(args.org)))
    run("7. Verifier", lambda: asyncio.run(step_verifier(page_url)))
    run("8. Outcome dry run", lambda: step_outcome_dry_run(args.org, page_url))

    fails = sum(1 for r in RESULTS if r["status"] == "FAIL")
    warns = sum(1 for r in RESULTS if r["status"] == "WARN")
    print(f"\n{fails} fail(s), {warns} warning(s), {sum(1 for r in RESULTS if r['status'] == 'PASS')} pass(es).")
    if args.json:
        Path(args.json).write_text(json.dumps(RESULTS, indent=2, default=str))
    return fails


if __name__ == "__main__":
    sys.exit(main())
