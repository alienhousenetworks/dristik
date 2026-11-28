"""
Test Suite: Full-Site Crawling & Enterprise Inspection Engine
Covers:
- URL discovery with pagination sequences and faceted navigation trap protection
- Exact duplicate SHA-256 hashing and SimHash near-duplicate clustering (>= 88%)
- Canonical conflict, chain, and loop detection
- Template-level vs URL-level defect rollups
- CrawlScheduler adaptive rate limiting, 429/503 backoff, and state checkpointing
- Multi-dimensional coverage and exclusion reporting
"""
import os
import tempfile
import pytest
from app.crawl.url_discovery import UrlDiscoveryEngine, UrlNormalizer
from app.crawl.url_frontier import UrlFrontier
from app.crawl.analyzers.duplicate_canonical import (
    DuplicateCanonicalAuditor,
    compute_simhash,
    simhash_similarity,
)
from app.crawl.template_discovery import build_page_template_intelligence
from app.crawl.orchestration import CrawlScheduler, CrawlProfile, CrawlBudgetConfig
from app.crawl.coverage_reporter import CrawlCoverageReport, CrawlCoverageReporter
from app.domain.models import PageEvidence


# 1. URL Discovery & Faceted Navigation Trap Protection
def test_facet_trap_detection():
    # Normal pagination
    is_trap, _ = UrlNormalizer.is_facet_trap("https://example.com/shop?page=2")
    assert not is_trap

    is_trap, _ = UrlNormalizer.is_facet_trap("https://example.com/blog/page/3/")
    assert not is_trap

    # Deep pagination trap (> 25)
    is_trap, reason = UrlNormalizer.is_facet_trap("https://example.com/shop?page=26", max_pagination_depth=25)
    assert is_trap
    assert "pagination" in reason.lower()

    # Multi-facet combinations (filter/sort explosion)
    facet_url = "https://example.com/shop?color=red&size=xl&sort=price_asc&brand=nike&material=cotton"
    is_trap, reason = UrlNormalizer.is_facet_trap(facet_url, max_facets=3)
    assert is_trap
    assert "facet" in reason.lower()

    # Clean URL with 2 facets is permitted
    mild_url = "https://example.com/shop?color=red&size=xl"
    is_trap, _ = UrlNormalizer.is_facet_trap(mild_url, max_facets=3)
    assert not is_trap


def test_pagination_link_extraction():
    html = """
    <html>
      <body>
        <div class="pagination">
          <a href="/products?page=2" rel="next">Next</a>
          <a href="/products?page=3">3</a>
          <a href="/products/page/4/">4</a>
        </div>
        <a href="/about">About Us</a>
      </body>
    </html>
    """
    discovered = UrlDiscoveryEngine.extract_pagination_links(
        html_content=html,
        current_page_url="https://example.com/products",
        base_domain="example.com",
        depth=1,
    )
    assert len(discovered) >= 2
    page_numbers = {d.pagination_page_number for d in discovered if d.pagination_page_number}
    assert 2 in page_numbers or 3 in page_numbers or 4 in page_numbers


# 2. Duplicate Content & SimHash Near-Duplicate Clustering
def test_exact_and_near_duplicate_clustering():
    auditor = DuplicateCanonicalAuditor()

    # Exact duplicate pages (>= 150 chars body text)
    long_desc = "This is an extensive and exact duplicate product description for item one on our website catalog. It includes specifications, manufacturing details, shipping terms, and warranty disclaimers."
    p1 = PageEvidence(
        url="https://example.com/item?id=1",
        status_code=200,
        h1=["Product 1"],
        body_text=long_desc,
        canonical_url="https://example.com/item?id=1",
    )
    p2 = PageEvidence(
        url="https://example.com/item-alias",
        status_code=200,
        h1=["Product 1"],
        body_text=long_desc,
        canonical_url="https://example.com/item?id=1",
    )

    # Distinct page
    p3 = PageEvidence(
        url="https://example.com/contact",
        status_code=200,
        h1=["Contact Us"],
        body_text="Reach out to our customer support team via email or phone anytime for assistance with your orders, account settings, or returns. We are here 24 hours a day to answer all your inquiries.",
        canonical_url="https://example.com/contact",
    )

    res = auditor.audit_pages([p1, p2, p3])
    assert len(res.exact_duplicate_clusters) >= 1
    exact_cluster = res.exact_duplicate_clusters[0]
    assert exact_cluster.cluster_type == "EXACT"
    assert exact_cluster.similarity_score == 1.0
    all_cluster_urls = [exact_cluster.leader_url] + exact_cluster.member_urls
    assert "https://example.com/item?id=1" in all_cluster_urls
    assert "https://example.com/item-alias" in all_cluster_urls


def test_simhash_similarity_computation():
    para_a = (
        "Enterprise website architecture demands comprehensive crawling across millions of documents. "
        "Search engine indexation systems evaluate canonical pointers, pagination tags, and DOM tree structures "
        "to ensure accurate page representation in organic search engine result pages."
    )
    para_b = (
        "Enterprise website architecture demands comprehensive crawling across millions of documents. "
        "Search engine indexation systems examine canonical pointers, pagination tags, and DOM tree structures "
        "to ensure accurate page representation in organic search engine result pages."
    )
    para_c = (
        "Quantum entanglement and supersymmetric particle physics describe fundamental cosmological interactions "
        "under high energy density environments near the galactic event horizon."
    )

    hash_a = compute_simhash(para_a)
    hash_b = compute_simhash(para_b)
    hash_c = compute_simhash(para_c)

    sim_ab = simhash_similarity(hash_a, hash_b)
    sim_ac = simhash_similarity(hash_a, hash_c)

    assert sim_ab >= 0.85
    assert sim_ac < 0.70


# 3. Canonical Conflict, Chain, and Loop Detection
def test_canonical_chain_and_loop_detection():
    auditor = DuplicateCanonicalAuditor()

    # Chain: A -> B -> C
    p_a = PageEvidence(
        url="https://example.com/page-a",
        status_code=200,
        canonical_url="https://example.com/page-b",
    )
    p_b = PageEvidence(
        url="https://example.com/page-b",
        status_code=200,
        canonical_url="https://example.com/page-c",
    )
    p_c = PageEvidence(
        url="https://example.com/page-c",
        status_code=200,
        canonical_url="https://example.com/page-c",
    )

    # Loop: L1 -> L2 -> L1
    p_l1 = PageEvidence(
        url="https://example.com/loop-1",
        status_code=200,
        canonical_url="https://example.com/loop-2",
    )
    p_l2 = PageEvidence(
        url="https://example.com/loop-2",
        status_code=200,
        canonical_url="https://example.com/loop-1",
    )

    # Relative canonical
    p_rel = PageEvidence(
        url="https://example.com/rel",
        status_code=200,
        canonical_url="/rel-target",
    )

    res = auditor.audit_pages([p_a, p_b, p_c, p_l1, p_l2, p_rel])
    issue_types = {c.issue_type for c in res.canonical_conflicts}

    assert "CHAIN" in issue_types
    assert "LOOP" in issue_types
    assert "RELATIVE" in issue_types


# 4. Template-Level vs URL-Level Diagnostics
def test_template_level_defect_classification():
    # 5 product pages all missing H1 (Systemic Defect)
    pages = [
        PageEvidence(
            url=f"https://example.com/products/item-{i}",
            status_code=200,
            h1=[],
            title="Product",
            canonical_url=f"https://example.com/products/item-{i}",
            raw_html=f"<html><head><title>Product</title></head><body><div class='product-view'><p>Item {i}</p></div></body></html>",
        )
        for i in range(5)
    ]
    # 1 blog page with H1
    pages.append(
        PageEvidence(
            url="https://example.com/blog/hello",
            status_code=200,
            h1=["Hello World"],
            title="Blog",
            canonical_url="https://example.com/blog/hello",
            raw_html="<html><head><title>Blog</title></head><body><article><h1>Hello World</h1><p>Post</p></article></body></html>",
        )
    )

    result = build_page_template_intelligence(pages)
    diagnostics = result.get("template_diagnostics", [])
    assert len(diagnostics) >= 1

    prod_template = next((t for t in diagnostics if "product" in t.get("template_id", "").lower() or t.get("associated_urls_count", 0) >= 5), None)
    assert prod_template is not None
    assert prod_template["missing_h1_pct"] == 100.0
    assert any("h1" in d.lower() for d in prod_template.get("systemic_defects", []))


# 5. CrawlScheduler Rate Limiting, Backoff, and Checkpoint Resumability
def test_crawlscheduler_backoff_and_checkpoint():
    budget = CrawlBudgetConfig.from_profile(CrawlProfile.FULL_SITE, max_pages=100)
    scheduler = CrawlScheduler(run_id="test_run_resumability", config=budget)
    orig_delay = scheduler.config.crawl_delay_seconds

    # 429 Too Many Requests triggers exponential backoff
    scheduler.apply_backoff(429)
    assert scheduler.config.crawl_delay_seconds > orig_delay

    # 200 OK triggers gradual recovery
    scheduler.recover_rate()

    # Checkpoint save & restore
    with tempfile.TemporaryDirectory() as tmpdir:
        from pathlib import Path
        scheduler.checkpoint_dir = Path(tmpdir)
        scheduler.crawled_urls.add("https://example.com/1")
        scheduler.crawled_urls.add("https://example.com/2")
        state = scheduler.checkpoint_state(discovered_urls=["https://example.com/1", "https://example.com/2", "https://example.com/3"])
        assert state["crawled_count"] == 2

        ok = scheduler.restore_from_checkpoint()
        assert ok is True
        assert len(scheduler.crawled_urls) == 2


# 6. Multi-Dimensional Coverage and Exclusion Reporting
def test_coverage_report_generation():
    frontier = UrlFrontier(base_domain="example.com", base_origin="https://example.com")
    frontier.record_exclusion("https://example.com/trap?a=1&b=2&c=3&d=4", "facet_trap")
    frontier.record_exclusion("https://example.com/cart", "pattern_excluded")

    crawled = [
        {"url": "https://example.com/", "status_code": 200, "inlinks_count": 5},
        {"url": "https://example.com/about", "status_code": 200, "inlinks_count": 2},
    ]

    report, inventory = CrawlCoverageReporter.generate_coverage_report(
        audit_run_id="test_run",
        domain="example.com",
        profile_used=CrawlProfile.FULL_SITE,
        discovered_urls=["https://example.com/", "https://example.com/about", "https://example.com/trap?a=1&b=2&c=3&d=4", "https://example.com/cart"],
        crawled_urls=crawled,
        excluded_urls=list(frontier.excluded_urls),
        exclusion_reasons=frontier.exclusion_reasons,
    )

    assert report.crawled_urls == 2
    assert report.excluded_urls == 2
    assert "FACET_TRAP_PRUNED" in report.exclusion_breakdown
    assert "USER_REGEX_EXCLUDED" in report.exclusion_breakdown
