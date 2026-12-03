"""Phase 4: SEO accuracy (SEO-02 CSP, SEO-17 sitemap, §3.4 scoring, §3.5 acceptance)."""
from types import SimpleNamespace as N

from bs4 import BeautifulSoup

from app.crawl.analyzers.dom import analyze_dom_structure
from app.crawl.probe_status import sitemap_status
from app.domain.models import CrawlManifest
from app.domain.scoring.canonical_scorecard import CanonicalScorecardEngine
from app.evidence.store import EvidenceStore
from app.remediation.csp_policy import build_report_only_csp
from app.seo.crawl_accounting import account_crawl
from app.verification.claim_inventory import check_finding


def _caps(card, pillar="SEO"):
    return {c.capability_id: c for c in card.pillars[pillar].capabilities}


# --- SEO-17 ------------------------------------------------------------------

def test_sitemap_status_is_tri_state():
    assert sitemap_status(CrawlManifest(sitemap_status="NOT_MEASURED")) == "NOT_MEASURED"
    assert sitemap_status(CrawlManifest(sitemap_status="MISSING")) == "MISSING"
    assert sitemap_status(CrawlManifest(sitemap_found=True)) == "PRESENT"


# --- SEO-02 CSP ---------------------------------------------------------------

def test_csp_is_built_from_observed_origins_and_report_only():
    html = (
        '<html><head><script src="https://www.googletagmanager.com/gtm.js"></script>'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2">'
        '<script>window.x=1</script></head>'
        '<body><img src="/local.png"><iframe src="https://www.youtube.com/embed/1"></iframe></body></html>'
    )
    dom = analyze_dom_structure(BeautifulSoup(html, "html.parser"), "https://x.com/", EvidenceStore("t"))
    page = N(resource_origins=dom["resource_origins"], inline_resource_kinds=dom["inline_resource_kinds"])
    csp = build_report_only_csp([page])
    assert csp["header"] == "Content-Security-Policy-Report-Only"
    assert csp["site_specific"] is True
    assert "script-src 'self' https://www.googletagmanager.com 'unsafe-inline'" in csp["value"]
    assert "frame-src 'self' https://www.youtube.com" in csp["value"]
    assert "https:" not in csp["value"].replace("https://", "")  # never a blanket https: source
    assert "object-src 'none'" in csp["value"]


def test_csp_without_inventory_is_not_claimed_site_specific():
    assert build_report_only_csp([N(resource_origins={}, inline_resource_kinds=[])])["site_specific"] is False


# --- §3.4 scoring -------------------------------------------------------------

def _rep(**kw):
    base = dict(analysis_id="r4", domain="x.com",
                crawl_manifest=N(pages=[N(url="https://x.com/")], total_pages_discovered=1),
                scores=N(category_scores={"TECHNICAL_SEO": {"score": 80.0}}))
    base.update(kw)
    return N(**base)


def test_international_seo_not_applicable_leaves_denominator():
    card = CanonicalScorecardEngine.evaluate_from_report(
        _rep(international_seo=N(total_pages_with_hreflang=0, is_multilingual=False)), force_recompute=True)
    seo = card.pillars["SEO"]
    assert _caps(card)["international_seo"].status == "NOT_APPLICABLE"
    assert seo.total_weight == 95.0
    assert "international_seo" not in seo.unmeasured_capabilities


def test_international_seo_measured_when_hreflang_present():
    intl = N(total_pages_with_hreflang=4, is_multilingual=True, has_x_default=True,
             issues=[N(url="https://x.com/de")])
    cap = _caps(CanonicalScorecardEngine.evaluate_from_report(_rep(international_seo=intl), force_recompute=True))["international_seo"]
    assert cap.status == "MEASURED" and cap.measured_score == 75.0


def test_capabilities_carry_source_and_affected_urls():
    rep = _rep(evidence_ledger={"e": {}}, findings=[
        {"finding_id": "f1", "title": "Duplicate title", "severity": "MEDIUM", "category": "ON_PAGE_SEO",
         "evidence_refs": ["e"], "affected_urls": ["https://x.com/a", "https://x.com/b"]},
        {"finding_id": "f2", "title": "robots.txt is missing", "severity": "MEDIUM", "category": "TECHNICAL_SEO",
         "evidence_refs": ["e"], "affected_urls": ["https://x.com/"]},
    ])
    caps = _caps(CanonicalScorecardEngine.evaluate_from_report(rep, force_recompute=True))
    assert caps["on_page_seo"].affected_urls == 2
    assert caps["crawling_and_indexation"].affected_urls == 0  # site-scope findings are not URL counts
    assert caps["search_analytics"].data_source == "gsc"
    assert caps["backlink_intelligence"].data_source == "provider"
    assert caps["technical_seo"].data_source == "crawler"


# --- §3.5 acceptance ----------------------------------------------------------

def test_crawl_accounting_balances_and_flags_gaps():
    ok = account_crawl({"crawl_inventory": {"discovered_total": 19, "analyzed_total": 5, "excluded_total": 4,
                                            "failed_total": 0, "untested_total": 10},
                        "exclusion_breakdown": {"robots_disallowed": 1, "non_html": 3}})
    assert ok.balanced and ok.unexplained == 0
    bad = account_crawl({"crawl_inventory": {"discovered_total": 19, "analyzed_total": 5, "excluded_total": 4,
                                             "untested_total": 6}, "exclusion_breakdown": {"non_html": 1}})
    assert bad.unexplained == 4
    assert len(bad.problems) == 2


def test_scorecard_discloses_crawl_accounting():
    rep = _rep(crawl_manifest={"pages": [{"url": "https://x.com/"}], "total_pages_discovered": 3,
                               "crawl_inventory": {"discovered_total": 3, "analyzed_total": 1}})
    card = CanonicalScorecardEngine.evaluate_from_report(rep, force_recompute=True)
    assert any("Crawl accounting gap" in d for d in card.disclosures)


def test_noindex_claims_are_checked_against_the_page():
    pages = [N(url="https://x.com/a", robots_meta="index,follow", x_robots_tag=None),
             N(url="https://x.com/b", robots_meta="noindex", x_robots_tag=None)]
    rep = N(crawl_manifest=N(pages=pages))
    wrong = {"finding_id": "i1", "title": "Page is not indexable (noindex)", "affected_urls": ["https://x.com/a"]}
    right = {"finding_id": "i2", "title": "Page is not indexable (noindex)", "affected_urls": ["https://x.com/b"]}
    assert check_finding(wrong, rep).outcome == "CONTRADICTED"
    assert check_finding(right, rep).outcome == "VERIFIED"
