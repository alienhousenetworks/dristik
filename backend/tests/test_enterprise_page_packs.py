"""Enterprise page packs: pricing, page caps, e-commerce scale rules, light checks, PDFs, findings."""
from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

from app.core.inference.budget_manager import BudgetManager
from app.crawl.catalog_hygiene_scanner import CatalogHygieneScanner
from app.crawl.commerce_scale import (
    build_url_inventory,
    cap_commerce_dom,
    classify_url_bucket,
    deep_crawl_exclusion_reason,
    pagination_number,
    pagination_root,
    select_light_check_targets,
    url_template_key,
)
from app.crawl.pdf_audit import collect_pdf_links, extract_pdf_text
from app.domain.commercial.enterprise_packs import (
    COMMERCE_PAGE_CAPS,
    PAGE_CAP_POLICY,
    quote_enterprise_pages,
    resolve_crawl_allowances,
    resolve_pack_pricing,
    serialize_packs,
)
from app.domain.commercial.tiers import estimate_audit_quote, list_serialized_tiers

# ---------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "pages,price,pack",
    [(10, 2500, 10), (20, 4000, 20), (50, 7000, 50), (100, 12000, 100), (500, 30000, 500), (1000, 55000, 1000)],
)
def test_pack_prices(pages, price, pack):
    q = quote_enterprise_pages(pages)
    assert q["price_inr"] == price
    assert q["pack_pages"] == pack
    assert q["required_credits"] == price // 10
    assert q["overage_pages"] == 0


def test_small_audit_uses_smallest_pack():
    assert resolve_pack_pricing(3)["price_inr"] == 2500


def test_overage_is_100_per_page():
    q = quote_enterprise_pages(15)
    assert q["pack_pages"] == 10
    assert q["overage_pages"] == 5
    assert q["price_inr"] == 3000


def test_auto_upgrade_when_next_pack_is_cheaper():
    # 10 + 15 extra = 2500 + 1500 = 4000 == 20 pack -> upgrade (same price, more allowances)
    q = quote_enterprise_pages(25 - 5)
    assert q["pack_pages"] == 20 and q["overage_pages"] == 0
    # 100 + 200 extra = 32,000 > 30,000 -> 500 pack
    q = quote_enterprise_pages(300)
    assert q["pack_pages"] == 500 and q["auto_upgraded"] and q["price_inr"] == 30000
    # 500 + 300 extra = 60,000 > 55,000 -> 1000 pack
    q = quote_enterprise_pages(800)
    assert q["pack_pages"] == 1000 and q["price_inr"] == 55000
    # 100 + 150 extra = 27,000 < 30,000 -> stay on overage
    q = quote_enterprise_pages(250)
    assert q["pack_pages"] == 100 and q["overage_pages"] == 150 and q["price_inr"] == 27000


def test_beyond_largest_pack_uses_overage():
    q = quote_enterprise_pages(1200)
    assert q["pack_pages"] == 1000 and q["price_inr"] == 55000 + 200 * 100


def test_price_never_decreases_with_more_pages():
    prices = [resolve_pack_pricing(n)["price_inr"] for n in range(1, 1500)]
    assert all(b >= a for a, b in zip(prices, prices[1:]))


def test_enterprise_tier_quote_uses_packs_and_other_tiers_unchanged():
    ent = estimate_audit_quote("enterprise", 100)
    assert ent["price_inr_est"] == 12000 and ent["required_credits"] == 1200
    assert ent["estimated_gross_margin_pct"] > 50
    prem = estimate_audit_quote("premium", 10)
    assert prem["required_credits"] == 50 + 10 * 6
    ent_tier = next(t for t in list_serialized_tiers() if t["id"] == "enterprise")
    assert [p["pages"] for p in ent_tier["page_packs"]] == [10, 20, 50, 100, 500, 1000]
    assert ent_tier["features"]["max_pages"] == 1000


def test_every_pack_has_positive_estimated_margin():
    for p in serialize_packs():
        assert p["estimated_gross_margin_pct"] > 40, p


def test_1000_pack_has_deepest_allowances():
    packs = {p["pages"]: p["allowances"] for p in serialize_packs()}
    big, prev = packs[1000], packs[500]
    for key in ("sonnet_full_rewrites", "sonnet_section_fixes", "geo_questions", "light_checks", "deep_pdfs"):
        assert big[key] > prev[key], key


# ---------------------------------------------------------------------------
# Light vs Deep (every tier)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tier", ["basic", "starter", "growth", "premium", "enterprise"])
def test_deep_costs_40_percent_more_on_every_tier(tier):
    light = estimate_audit_quote(tier, 10)
    deep = estimate_audit_quote(tier, 10, audit_depth="deep")
    assert light["audit_depth"] == "light" and deep["audit_depth"] == "deep"
    surcharge = -(-light["required_credits"] * 40 // 100)  # ceil(40%)
    assert deep["required_credits"] == light["required_credits"] + surcharge
    assert deep["price_inr_est"] == light["deep_price_inr"] == light["price_inr_est"] + surcharge * 10
    assert light["crawl_allowances"]["light_checks"] == 0
    assert deep["crawl_allowances"]["light_checks"] > 0


def test_enterprise_pack_prices_are_light():
    assert estimate_audit_quote("enterprise", 1000)["price_inr_est"] == 55000
    assert estimate_audit_quote("enterprise", 1000, audit_depth="deep")["price_inr_est"] == 77000


def test_crawl_allowances_per_tier_and_depth():
    light = resolve_crawl_allowances("premium", 50, "light")
    assert light["light_checks"] == 0 and light["deep_pdfs"] == 0 and light["samples_per_template"] == 0
    deep = resolve_crawl_allowances("premium", 50, "deep")
    assert deep["light_checks"] == 1000 and deep["deep_pdfs"] == 5 and deep["inventory_cap"] == 50000
    # Enterprise Deep never gets less than other tiers' Deep (10 pack: 200 light checks, not 100)
    assert resolve_crawl_allowances("enterprise", 10, "deep")["light_checks"] == 200
    assert resolve_crawl_allowances("premium", 10, "light")["link_checks"] == 200
    assert resolve_crawl_allowances("premium", 1000, "light")["link_checks"] == 2000
    assert resolve_crawl_allowances("premium", 100, "deep")["link_checks"] == 5000
    assert resolve_crawl_allowances("premium", 100, "light")["screenshot_pages"] == 10
    assert resolve_crawl_allowances("premium", 100, "deep")["screenshot_pages"] == 25
    assert resolve_crawl_allowances("enterprise", 100, "deep")["screenshot_pages"] == 50
    ent = resolve_crawl_allowances("enterprise", 1000, "deep")
    assert ent["light_checks"] == 30000 and ent["deep_pdfs"] == 100 and ent["pack_name"] == "Enterprise 1000"
    assert resolve_crawl_allowances("enterprise", 1000, "light")["light_checks"] == 0
    assert resolve_crawl_allowances("premium", 50, "bogus")["audit_depth"] == "light"


# ---------------------------------------------------------------------------
# Budget routing
# ---------------------------------------------------------------------------


def test_enterprise_budget_uses_tiered_routing_and_copy_quota():
    plan = BudgetManager.compute_audit_budget(1000, depth_mode="tiered_frontier", tier_id="enterprise")
    assert plan.depth_mode == "tiered_frontier"
    assert plan.frontier_copy_page_cap == 50 + 500  # full rewrites + section fixes
    assert plan.template_copy_slots == 30
    assert plan.max_budget_inr <= 55000 * 0.40 + 1
    assert plan.max_model_calls >= 1600


def test_enterprise_default_mode_is_tiered_not_frontier_all():
    plan = BudgetManager.compute_audit_budget(10, tier_id="enterprise")
    assert plan.depth_mode == "tiered_frontier"
    assert plan.frontier_copy_page_cap == 7


# ---------------------------------------------------------------------------
# Page caps
# ---------------------------------------------------------------------------


def test_page_credits_for_words():
    assert PAGE_CAP_POLICY.credits_for_words(500) == 1
    assert PAGE_CAP_POLICY.credits_for_words(8000) == 1
    assert PAGE_CAP_POLICY.credits_for_words(8001) == 2
    assert PAGE_CAP_POLICY.credits_for_words(20000) == 3
    assert PAGE_CAP_POLICY.credits_for_words(90000) == 3


def test_pdf_credits():
    assert PAGE_CAP_POLICY.credits_for_pdf_pages(1) == 1
    assert PAGE_CAP_POLICY.credits_for_pdf_pages(20) == 1
    assert PAGE_CAP_POLICY.credits_for_pdf_pages(21) == 2
    assert PAGE_CAP_POLICY.credits_for_pdf_pages(500) == 5  # max 100 pages analysed


def test_cap_commerce_dom_trims_reviews_and_cards():
    reviews = "".join(f'<div class="review"><p>Great {i}</p></div>' for i in range(60))
    cards = "".join(f'<li class="product-card"><a href="/products/p{i}">P{i}</a></li>' for i in range(100))
    soup = BeautifulSoup(f"<main><section class='reviews'>{reviews}</section><ul>{cards}</ul></main>", "lxml")
    removed = cap_commerce_dom(soup, COMMERCE_PAGE_CAPS)
    assert removed["reviews"] == 40
    assert removed["product_cards"] == 52
    assert len(soup.select("div.review")) == 20
    assert len(soup.select("li.product-card")) == 48


# ---------------------------------------------------------------------------
# E-commerce URL rules
# ---------------------------------------------------------------------------


def test_url_buckets():
    assert pagination_number("https://s.in/collections/shoes?page=3") == 3
    assert pagination_number("https://s.in/category/shoes/page/2/") == 2
    assert pagination_root("https://s.in/collections/shoes?page=3&sort=x") == "https://s.in/collections/shoes?sort=x"
    assert classify_url_bucket("https://s.in/collections/shoes?page=2") == "pagination"
    assert classify_url_bucket("https://s.in/collections/shoes?page=1") == "regular"
    assert classify_url_bucket("https://s.in/products/runner?variant=123") == "variant"
    assert classify_url_bucket("https://s.in/collections/shoes?color=red") == "facet"
    assert classify_url_bucket("https://s.in/search?q=shoe") == "search"
    assert classify_url_bucket("https://s.in/account/login") == "account"
    assert deep_crawl_exclusion_reason("https://s.in/products/runner") is None
    assert deep_crawl_exclusion_reason("https://s.in/collections/shoes?page=2") == "ECOM_PAGINATION_LIGHT_ONLY"
    assert url_template_key("https://s.in/products/blue-running-shoe") == "/products/*"


def _store_urls():
    urls = ["https://s.in/"]
    urls += [f"https://s.in/products/shoe-model-{i}" for i in range(300)]
    urls += [f"https://s.in/collections/cat-{i}-x" for i in range(20)]
    urls += [f"https://s.in/collections/cat-1-x?page={i}" for i in range(2, 12)]
    urls += [f"https://s.in/collections/cat-1-x?color=c{i}" for i in range(40)]
    urls += [f"https://s.in/products/shoe-model-1?variant={i}" for i in range(8)]
    urls += ["https://s.in/search?q=shoes"]
    return urls


def test_inventory_counts_buckets_and_templates():
    inv = build_url_inventory(_store_urls(), deep_urls=["https://s.in/"], pdf_urls=["https://s.in/a.pdf"], inventory_cap=5000)
    assert inv["by_bucket"]["pagination"] == 10
    assert inv["by_bucket"]["facet"] == 40
    assert inv["by_bucket"]["variant"] == 8
    assert inv["variant_parents"] == 1
    assert inv["pdf_documents"] == 1
    top = inv["templates"][0]
    assert top["template"] == "/products/*" and top["url_count"] == 300


def test_light_check_selection_rules():
    urls = _store_urls()
    picked = select_light_check_targets(
        discovered_urls=urls, excluded_urls=[], deep_urls=["https://s.in/"], budget=60,
        samples_per_template=0, pagination_light_pages=4, facet_samples=20, variant_samples_per_parent=3,
    )
    reasons = [r for _, r in picked]
    assert len(picked) == 60
    assert reasons.count("pagination") == 4  # pages 2..5 only
    assert reasons.count("facet_sample") == 20
    assert reasons.count("variant_sample") == 3
    assert reasons.count("search_noindex") == 1
    assert "https://s.in/" not in [u for u, _ in picked]  # deep pages are never light-checked


# ---------------------------------------------------------------------------
# Light-check scanner
# ---------------------------------------------------------------------------


def _pdp_html(i: int, gtin: bool, desc: str) -> str:
    gtin_field = '"gtin13": "8901234567890",' if gtin else ""
    return (
        f"<html><head><title>Shoe {i}</title><link rel='canonical' href='https://s.in/products/shoe-model-{i}'>"
        f"<meta name='description' content='Shoe {i}'>"
        '<script type="application/ld+json">{"@type": "Product", "name": "Shoe", ' + gtin_field +
        '"offers": {"price": "999", "availability": "InStock"}}</script></head>'
        f"<body><header>{'menu ' * 80}</header><main><h1>Shoe {i}</h1><p>{desc}</p></main></body></html>"
    )


@pytest.mark.asyncio
async def test_scanner_reports_gtin_duplicates_and_extrapolation():
    same = " ".join(["identical manufacturer copy"] * 30)
    pages = {f"https://s.in/products/shoe-model-{i}": _pdp_html(i, gtin=i % 2 == 0, desc=same) for i in range(10)}

    async def fetcher(url):
        return 200, pages[url], False

    scanner = CatalogHygieneScanner(max_urls=50)
    summary = await scanner.scan(
        "s.in", [], fetcher=fetcher,
        targets_with_reasons=[(u, "template_sample") for u in pages],
        template_url_counts={"/products/*": 1000},
    )
    assert summary.urls_scanned == 10
    assert summary.missing_gtin_or_mpn_count == 5
    assert summary.duplicate_description_groups == 1 and summary.duplicate_description_count == 10
    row = summary.template_defect_rates[0]
    assert row["template"] == "/products/*"
    gtin = row["defects"]["missing_gtin_or_mpn"]
    assert gtin["observed_pct"] == 50.0 and gtin["estimated_in_template"] == 500 and gtin["label"] == "EXTRAPOLATED"


# ---------------------------------------------------------------------------
# PDFs
# ---------------------------------------------------------------------------


def test_collect_pdf_links_and_scanned_pdf_detection():
    from pypdf import PdfWriter

    pages = [SimpleNamespace(url="https://s.in/products/a", internal_links=["/docs/spec.pdf", "/x"], external_links=[])]
    links = collect_pdf_links(pages)
    assert links == {"https://s.in/docs/spec.pdf": ["https://s.in/products/a"]}

    w = PdfWriter()
    for _ in range(3):
        w.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    w.write(buf)
    info = extract_pdf_text(buf.getvalue(), max_pages=100)
    assert info["page_count"] == 3
    assert info["has_text_layer"] is False


# ---------------------------------------------------------------------------
# Link checks and scrolling
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_link_checker_per_page_cap_dedupe_and_budget():
    from app.crawl.link_checker import check_links, collect_link_candidates

    pages = [
        SimpleNamespace(
            url=f"https://s.in/p{i}",
            internal_links=[f"https://s.in/l{j}" for j in range(300)],
            external_links=["https://other.com/x", "mailto:a@b.c"],
        )
        for i in range(3)
    ]
    cands = collect_link_candidates(pages, per_page=200, already_known=["https://s.in/l0"])
    assert len(cands) == 199  # first 200 links per page, deduplicated, l0 already fetched
    assert cands["https://s.in/l5"] == ["https://s.in/p0", "https://s.in/p1", "https://s.in/p2"]

    statuses = {"https://s.in/l1": 404, "https://s.in/l2": 301}
    res = await check_links(cands, max_checks=50, base_domain="s.in", fetcher=lambda u: statuses.get(u, 200))
    assert res["checked"] == 50 and res["not_checked_over_budget"] == 149
    assert res["broken_internal_count"] == 1 and res["internal_redirect_count"] == 1


@pytest.mark.asyncio
async def test_bounded_scroll_stops_at_max_scrolls_and_when_page_stops_growing():
    from app.crawl.browser import BrowserRenderService

    class FakePage:
        def __init__(self, heights):
            self.heights, self.i, self.scrolls = heights, 0, 0

        async def evaluate(self, script, arg=None):
            if "scrollTo" in script:
                if arg is not None:
                    self.scrolls += 1
                    self.i = min(self.i + 1, len(self.heights) - 1)
                return None
            return self.heights[self.i]

        async def wait_for_timeout(self, ms):
            return None

    growing = FakePage([1000, 2000, 3000, 4000, 5000, 6000])
    assert await BrowserRenderService._bounded_scroll(growing) == 3
    static = FakePage([1000, 1000])
    assert await BrowserRenderService._bounded_scroll(static) == 1


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------


def test_catalog_scale_findings_from_manifest():
    from app.domain.models import CrawlManifest, PageEvidence
    from app.seo.analyzers.catalog_scale import analyze_catalog_scale

    manifest = CrawlManifest(
        domain="s.in",
        light_check_summary={
            "urls_scanned": 100,
            "missing_gtin_or_mpn_count": 40,
            "indexable_search_pages": 2,
            "template_defect_rates": [],
            "sample_defective_urls": {"indexable_internal_search": ["https://s.in/search?q=a"]},
        },
        pdf_audit={"scanned_no_text": ["https://s.in/a.pdf"], "specs_locked_in_pdf": ["https://s.in/b.pdf"]},
        url_inventory={"by_bucket": {"facet": 2500}, "urls_inventoried": 3000},
    )
    pages = [
        PageEvidence(url=f"https://s.in/products/p{i}", page_type="product", body_text="Price ₹999. Add to cart.")
        for i in range(4)
    ]
    ids = {f.finding_id for f in analyze_catalog_scale(manifest, pages, country="IN")}
    assert {
        "FINDING-ECOM-SCALE-GTIN",
        "FINDING-ECOM-SCALE-SEARCH",
        "FINDING-PDF-NO-TEXT",
        "FINDING-PDF-SPECS-LOCKED",
        "FINDING-ECOM-SCALE-FACETS",
        "FINDING-CRO-INDIA-PAYMENT",
    } <= ids


# ---------------------------------------------------------------------------
# Crawler end to end (network stubbed)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tier,depth,expect_light,expect_pdf_limit",
    [
        ("enterprise", "deep", True, 2),
        ("enterprise", "light", False, None),
        ("premium", "light", False, None),
        ("premium", "deep", True, 2),
    ],
)
async def test_crawler_deep_light_rules_all_tiers(monkeypatch, tmp_path, tier, depth, expect_light, expect_pdf_limit):
    import app.crawl.catalog_hygiene_scanner as scanner_mod
    import app.crawl.pdf_audit as pdf_mod
    from app.core.config import settings
    from app.crawl.crawler import CrawlerService
    from app.domain.evidence.store import EvidenceStore

    monkeypatch.setattr(settings, "SSRF_PROTECTION_ENABLED", False)
    monkeypatch.setattr(settings, "VISUAL_CAPTURE_ENABLED", False)
    monkeypatch.setattr(settings, "JS_RENDER_THIN_PAGES", False)
    monkeypatch.chdir(tmp_path)

    base = "https://shop.example.in"
    sitemap = [f"{base}/"]
    sitemap += [f"{base}/products/shoe-model-{i}" for i in range(40)]
    sitemap += [f"{base}/collections/shoes?page={i}" for i in range(2, 6)]
    sitemap += [f"{base}/products/shoe-model-1?variant=9", f"{base}/search?q=shoe", f"{base}/account/login"]

    def html_for(url: str) -> str:
        words = 20000 if url.endswith("shoe-model-0") else 400
        body = " ".join(["comfortable running shoe with cushioned sole"] * (words // 6))
        return (
            f"<html><head><title>{url}</title><link rel='canonical' href='{url}'></head>"
            f"<body><main><h1>Item</h1><p>{body}</p><a href='/docs/spec.pdf'>Spec</a>"
            + "".join(f'<div class="review">Nice {i}</div>' for i in range(40))
            + "</main></body></html>"
        )

    crawler = CrawlerService()

    async def robots(*a, **k):
        return False, None, []

    async def sitemap_fetch(*a, **k):
        return True, f"{base}/sitemap.xml", list(sitemap), False

    async def fetch_page(url, client, force_js=False):
        html = html_for(url)
        return html, 200, 50.0, {"content-type": "text/html"}, len(html), None, None, [], url, {"ttfb_ms": 50.0}

    async def bounded(self, client, url):
        return 200, "<html><head><title>x</title></head><body><main>light</main></body></html>", False

    async def fake_pdfs(pdf_links, **kwargs):
        return {"pdfs_found": len(pdf_links), "deep_limit": kwargs["deep_limit"], "deep": [], "inventory": []}

    monkeypatch.setattr(crawler, "_fetch_robots_txt", robots)
    monkeypatch.setattr(crawler, "_fetch_sitemap_urls", sitemap_fetch)
    monkeypatch.setattr(crawler, "_fetch_page_with_fallbacks", fetch_page)
    monkeypatch.setattr(crawler, "_chunk_page_sections", lambda page, **k: [])
    monkeypatch.setattr(scanner_mod.CatalogHygieneScanner, "_fetch_bounded", bounded)
    monkeypatch.setattr(scanner_mod, "is_safe_url", lambda u: (True, ""))
    monkeypatch.setattr(pdf_mod, "audit_pdfs", fake_pdfs)
    import app.crawl.link_checker as link_mod

    async def fake_links(sources, **kwargs):
        return {"candidates": len(sources), "checked": min(len(sources), kwargs["max_checks"]), "max_checks": kwargs["max_checks"]}

    monkeypatch.setattr(link_mod, "check_links", fake_links)

    manifest = await crawler.crawl_site_and_analyze(
        base, EvidenceStore("run_pack"), max_pages=10, resume=False, run_id="run_pack",
        site_type="ecommerce", audit_tier=tier, audit_depth=depth,
    )
    usage = manifest.commercial_usage
    paid_pages = [p for p in manifest.pages if p.page_credits]
    assert usage["page_credits_purchased"] == 10
    assert usage["page_credits_used"] == sum(p.page_credits for p in paid_pages) <= 10
    long_page = next((p for p in manifest.pages if p.url.endswith("shoe-model-0")), None)
    if long_page is not None:
        # 3 credits, or fewer when it lands with less than 3 credits left (never over-charged).
        assert 1 <= long_page.page_credits <= 3
        # The full 3-credit text (up to 24,000 words) is kept, not cut at ~16,000 words.
        assert len((long_page.body_text or "").split()) > 16000
        if long_page.page_credits > 1:
            assert any(e["url"] == long_page.url for e in usage["extra_credit_pages"])
        assert len((long_page.body_text or "").split()) <= PAGE_CAP_POLICY.max_words_analyzed
    deep_urls = {p.url for p in manifest.pages}
    assert not any("page=" in u or "variant=" in u or "/search" in u or "/account" in u for u in deep_urls)
    assert any(p.capped_fields.get("reviews") for p in manifest.pages if "/products/" in p.url)
    assert manifest.url_inventory["by_bucket"]["pagination"] == 4
    if expect_light:
        assert manifest.light_check_summary["urls_scanned"] > 0
    else:
        assert manifest.light_check_summary is None
    assert manifest.link_check_summary["max_checks"] == resolve_crawl_allowances(tier, 10, depth)["link_checks"]
    if expect_pdf_limit:
        assert manifest.pdf_audit["pdfs_found"] == 1 and manifest.pdf_audit["deep_limit"] == expect_pdf_limit
    else:
        assert manifest.pdf_audit is None
