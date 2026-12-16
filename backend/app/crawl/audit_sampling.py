"""
Connects the whole-site deep crawl to the in-depth audit.

The audit reads a limited number of pages (its page budget). Without this module it chose them by
URL pattern from what it discovered in a few seconds, so on a large site the pages that earn the
traffic, the pages that changed, and the pages carrying a site-wide defect were often never read.

``plan_for_audit`` takes the latest deep crawl of the same site and returns:
  * ``urls``: the pages the audit should read first, each with why (traffic / changed / defect / sitemap);
  * ``site_findings``: defects measured over every crawled page, to be added to the audit's findings
    so they reach the report and the fix queue, not only the deep-crawl screen.

When no deep crawl exists the plan is empty and the audit behaves as before.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

# Never more than this share of the budget is fixed in advance: the audit still needs room to sample
# page templates (product, category, article) it would not otherwise see.
PRIORITY_SHARE = 0.6


def _host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def latest_job(db: Any, org_id: str, website_url: str) -> Optional[Dict[str, Any]]:
    host = _host(website_url)
    rows = db.execute(
        "SELECT * FROM deep_crawl_jobs WHERE org_id=? AND status IN ('COMPLETED','PARTIAL') ORDER BY created_at DESC LIMIT 50",
        (org_id,)).fetchall()
    for r in rows:
        if _host(r["origin_url"]) == host:
            return dict(r)
    return None


def plan_for_audit(org_id: Optional[str], website_url: str, budget: int, since: Optional[str] = None,
                   store: Any = None, page_demand: Optional[Dict[str, Dict[str, float]]] = None) -> Dict[str, Any]:
    empty = {"urls": [], "sample": [], "site_findings": [], "job_id": None, "reason": ""}
    if not org_id or budget <= 0:
        return {**empty, "reason": "no organisation or page budget"}
    try:
        from app.crawl import site_index

        if store is None:
            from app.api.routes.audits.deep_crawls import _store

            store = _store()
        with store._connect() as db:
            job = latest_job(db, org_id, website_url)
            if not job:
                return {**empty, "reason": "no completed deep crawl for this site"}
            if page_demand is None:
                try:
                    from app.monitoring.outcome_measurement import page_search_demand

                    page_demand = page_search_demand(org_id, job["origin_url"])
                except Exception:
                    page_demand = {}
            if since is None:
                prior = db.execute(
                    "SELECT created_at FROM deep_crawl_jobs WHERE org_id=? AND origin_url=? AND created_at < ? "
                    "AND status IN ('COMPLETED','PARTIAL') ORDER BY created_at DESC LIMIT 1",
                    (org_id, job["origin_url"], job["created_at"])).fetchone()
                since = prior["created_at"] if prior else None
            limit = max(1, int(budget * PRIORITY_SHARE))
            sample = site_index.audit_sample(db, org_id, job["origin_url"], job["job_id"], limit, page_demand, since)
            findings = site_index.site_findings(db, org_id, job["origin_url"], job["job_id"], page_demand).get("findings", [])
    except Exception as exc:  # the audit must still run when the index cannot be read
        logger.warning("Deep-crawl audit plan unavailable for %s: %s", website_url, exc)
        return {**empty, "reason": f"site index unavailable: {exc}"}
    return {"urls": [s["url"] for s in sample], "sample": sample, "site_findings": findings,
            "job_id": job["job_id"], "crawled_at": job.get("updated_at") or job.get("created_at"),
            "reason": f"{len(sample)} page(s) chosen from deep crawl {job['job_id']}"}


_SEVERITY = {"HIGH": "HIGH", "MEDIUM": "MEDIUM", "LOW": "LOW", "CRITICAL": "CRITICAL"}
_CATEGORY = {
    "duplicate_title": "ON_PAGE_SEO", "duplicate_meta_description": "ON_PAGE_SEO", "missing_title": "ON_PAGE_SEO",
    "missing_meta_description": "ON_PAGE_SEO", "missing_h1": "ON_PAGE_SEO", "multiple_h1": "ON_PAGE_SEO",
    "duplicate_content": "CONTENT", "thin_content": "CONTENT", "js_only_content": "AI_SEARCH",
}


def as_findings(site_findings: List[Dict[str, Any]], job_id: str) -> List[Any]:
    """Site-wide defects as audit ``Finding`` objects, so the report and fix queue carry them."""
    from app.domain.enums import Category, Severity
    from app.domain.models import Finding, FindingEvidence

    out = []
    for f in site_findings or []:
        key = str(f.get("key") or "site")
        sev = getattr(Severity, _SEVERITY.get(str(f.get("severity") or "MEDIUM").upper(), "MEDIUM"), Severity.MEDIUM)
        cat = getattr(Category, _CATEGORY.get(key, "TECHNICAL_SEO"), Category.TECHNICAL_SEO)
        examples = [u for u in (f.get("examples") or []) if u]
        stake = f.get("clicks_at_stake")
        desc = (f"{f.get('affected', len(examples))} page(s) across the whole site"
                + (f", carrying {stake:g} Search Console clicks" if stake else "") + ". Measured by the deep crawl over every reachable page.")
        out.append(Finding(
            finding_id=f"site_{key}", rule_id=f"site_{key}", title=f"Site-wide: {f.get('title') or key}",
            description=desc, category=cat, severity=sev, recommendation=str(f.get("fix") or ""),
            affected_urls=examples[:25],
            evidence=[FindingEvidence(url=u, element=key, value=str(f.get("title") or key)) for u in examples[:5]],
            evidence_refs=[f"deep_crawl:{job_id}"], confidence=0.95,
        ))
    return out
