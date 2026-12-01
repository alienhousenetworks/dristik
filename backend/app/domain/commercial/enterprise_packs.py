"""Enterprise page packs: fixed-price page bundles, per-page fair-use caps, and e-commerce allowances.

Single source of truth for the Enterprise tier's commercial rules:

- Six fixed-price packs (10 / 20 / 50 / 100 / 500 / 1000 deep pages).
- Overage of a flat INR 100 per extra page, never more than the next pack's price
  (if buying the next pack is cheaper, the quote switches to it automatically).
- What one page credit covers (`PageCapPolicy`) and the extra caps for store pages
  (`CommercePageCaps`).
- Per-pack allowances: Sonnet rewrites, GEO live questions, competitors, light checks,
  URL inventory, deep PDFs and template sampling.
- An estimated cost model so the quote can show the expected gross margin.

Prices are in INR and exclude GST. The credit wallet is billed at
`CREDIT_LIST_PRICE_INR` per credit, so a pack's credits = price / credit price.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

CREDIT_PRICE_INR: int = 10  # mirrors tiers.CREDIT_LIST_PRICE_INR (kept local to avoid an import cycle)
OVERAGE_INR_PER_PAGE: int = 100
GST_RATE_DISPLAY: float = 0.18
GATEWAY_FEE_PCT: float = 0.0236
COST_BUFFER_PCT: float = 0.20  # retries, provider fees, FX drift


@dataclass(frozen=True)
class PageCapPolicy:
    """What one deep page credit covers. Anything bigger costs more credits or is trimmed."""

    words_per_credit: int = 8000
    max_credits_per_url: int = 3
    max_images_checked: int = 50
    max_screenshots_per_page: int = 2
    max_embeds_per_page: int = 10
    max_links_extracted: int = 500
    max_links_status_checked: int = 200
    max_jsonld_bytes: int = 100_000
    js_render_timeout_s: int = 30
    max_scrolls: int = 3
    page_time_budget_s: int = 60
    failed_page_retries: int = 2
    failed_pages_charged: bool = False
    pdf_pages_per_credit: int = 20
    max_pdf_pages_analyzed: int = 100
    max_pdf_download_bytes: int = 25 * 1024 * 1024
    catalog_pdf_sample_sections: int = 3

    @property
    def max_words_analyzed(self) -> int:
        return self.words_per_credit * self.max_credits_per_url

    def credits_for_words(self, word_count: int) -> int:
        words = max(0, int(word_count or 0))
        if words <= self.words_per_credit:
            return 1
        return min(self.max_credits_per_url, math.ceil(words / self.words_per_credit))

    def credits_for_pdf_pages(self, pdf_pages: int) -> int:
        pages = max(1, min(int(pdf_pages or 1), self.max_pdf_pages_analyzed))
        return max(1, math.ceil(pages / self.pdf_pages_per_credit))


@dataclass(frozen=True)
class CommercePageCaps:
    """Caps for heavy parts of store pages (the text is short, the HTML is not)."""

    max_reviews: int = 20
    max_qa_items: int = 20
    max_gallery_images: int = 15
    max_variants: int = 10
    max_product_cards: int = 48
    pagination_light_pages: int = 4  # page 2..5 of a category get a light check
    facet_light_samples: int = 20
    variant_light_samples: int = 3
    out_of_stock_samples: int = 10
    light_pages_per_credit: int = 20


@dataclass(frozen=True)
class EnterprisePack:
    pages: int
    price_inr: int
    name: str
    sonnet_full_rewrites: int
    sonnet_section_fixes: int
    template_copy_slots: int
    geo_questions: int
    competitors: int
    competitor_pages_each: int
    light_checks: int
    inventory_cap: int
    deep_pdfs: int
    template_sampling: bool
    samples_per_template: int
    ai_budget_share: float  # share of the pack price the AI budget may use

    @property
    def credits(self) -> int:
        return math.ceil(self.price_inr / CREDIT_PRICE_INR)

    @property
    def per_page_inr(self) -> float:
        return round(self.price_inr / self.pages, 2)

    @property
    def sonnet_copy_pages(self) -> int:
        """Pages that get Sonnet copy (full rewrites + section fixes)."""
        return self.sonnet_full_rewrites + self.sonnet_section_fixes


ENTERPRISE_PACKS: List[EnterprisePack] = [
    EnterprisePack(10, 2500, "Enterprise 10", 2, 5, 0, 10, 1, 5, 100, 5_000, 2, False, 0, 0.45),
    EnterprisePack(20, 4000, "Enterprise 20", 3, 10, 0, 10, 1, 5, 200, 5_000, 2, False, 0, 0.40),
    EnterprisePack(50, 7000, "Enterprise 50", 5, 25, 2, 10, 3, 10, 500, 5_000, 5, False, 0, 0.40),
    EnterprisePack(100, 12000, "Enterprise 100", 10, 50, 3, 20, 3, 10, 1_000, 5_000, 10, False, 0, 0.40),
    EnterprisePack(500, 30000, "Enterprise 500", 20, 150, 10, 30, 3, 10, 10_000, 50_000, 25, True, 20, 0.40),
    EnterprisePack(1000, 55000, "Enterprise 1000", 50, 500, 30, 40, 5, 10, 30_000, 100_000, 100, True, 50, 0.40),
]

PAGE_CAP_POLICY = PageCapPolicy()
COMMERCE_PAGE_CAPS = CommercePageCaps()

# Estimated unit costs in INR (Luna main model, Sonnet copywriting, 6 live GEO engines).
# Replace with telemetry once real audits have been measured.
UNIT_COST_INR: Dict[str, float] = {
    "fixed_site_ai": 450.0,  # site-level specialists, synthesis, reports
    "geo_question": 30.0,  # one question x 3 repeats across the 6 live engines incl. web search
    "deep_page": 2.5,  # Luna per-page analysis + crawl/render + data APIs
    "light_page": 0.15,  # HTTP-only fetch, no AI
    "sonnet_page": 7.0,  # one Sonnet full-page rewrite
    "sonnet_section_fix": 2.0,  # one Sonnet section fix (section excerpts in, <=3 sections out)
    "template_fill_page": 0.1,  # Luna filling a Sonnet template
    "pdf_credit": 1.0,
    "competitor_page": 2.5,
}


# ---------------------------------------------------------------------------
# Light vs Deep (every tier)
# ---------------------------------------------------------------------------
# Light: the pages bought are analysed (with page caps and e-commerce routing) and the URL
#        inventory is counted. Nothing is fetched beyond the bought pages.
# Deep:  +40% of the tier price. Adds HTTP-only light checks, the PDF audit, template
#        sampling with whole-template estimates, and a larger URL inventory.
AUDIT_DEPTHS = ("light", "deep")
DEEP_SURCHARGE_PCT: float = 0.40
LIGHT_INVENTORY_CAP: int = 5_000
DEEP_INVENTORY_CAP: int = 50_000
DEEP_LIGHT_CHECKS_PER_PAGE: int = 20
DEEP_LIGHT_CHECKS_MIN: int = 100
DEEP_LIGHT_CHECKS_MAX: int = 30_000
DEEP_PAGES_PER_PDF: int = 10
DEEP_PDFS_MIN: int = 2
DEEP_PDFS_MAX: int = 100
# Link status checks (200 links per page, deduplicated site-wide), total per audit:
LINK_CHECKS_PER_PAGE_LIGHT: int = 20
LINK_CHECKS_MAX_LIGHT: int = 2_000
LINK_CHECKS_PER_PAGE_DEEP: int = 50
LINK_CHECKS_MAX_DEEP: int = 10_000
# Pages that get screenshots (2 per page: viewport + full page):
SCREENSHOT_PAGES_LIGHT: int = 10
SCREENSHOT_PAGES_DEEP: int = 25
SCREENSHOT_PAGES_ENTERPRISE_DEEP: int = 50


def normalize_depth(value: Optional[str]) -> str:
    v = (value or "").strip().lower()
    return "deep" if v == "deep" else "light"


def deep_surcharge_credits(base_credits: int) -> int:
    return int(math.ceil(max(0, int(base_credits or 0)) * DEEP_SURCHARGE_PCT))


def _formula_deep_layer(pages: int) -> Dict[str, Any]:
    n = max(1, int(pages or 1))
    return {
        "light_checks": min(DEEP_LIGHT_CHECKS_MAX, max(DEEP_LIGHT_CHECKS_MIN, n * DEEP_LIGHT_CHECKS_PER_PAGE)),
        "deep_pdfs": min(DEEP_PDFS_MAX, max(DEEP_PDFS_MIN, math.ceil(n / DEEP_PAGES_PER_PDF))),
        "inventory_cap": DEEP_INVENTORY_CAP,
        "samples_per_template": 20 if n >= 100 else 10,
    }


def resolve_crawl_allowances(
    tier_id: Optional[str], pages: int, audit_depth: Optional[str] = "light"
) -> Dict[str, Any]:
    """Crawl allowances for any tier and depth.

    Page caps, long-page credits and the e-commerce deep/light URL routing apply to every
    tier and both depths. The deep layer (light checks, PDFs, template sampling, big
    inventory) is only switched on for the Deep version. Enterprise Deep uses the pack's
    own (larger) deep allowances.
    """
    depth = normalize_depth(audit_depth)
    enterprise = is_enterprise_tier(tier_id)
    base = resolve_pack_allowances(pages) if enterprise else None
    n = max(1, int(pages or 1))
    if depth == "deep":
        formula = _formula_deep_layer(n)
        if base is not None:
            # Enterprise Deep never gets less than any other tier's Deep: take the larger of each.
            layer = {
                "light_checks": max(int(base["light_checks"]), formula["light_checks"]),
                "deep_pdfs": max(int(base["deep_pdfs"]), formula["deep_pdfs"]),
                "inventory_cap": max(int(base["inventory_cap"]), formula["inventory_cap"]),
                "samples_per_template": max(int(base["samples_per_template"]), formula["samples_per_template"]),
            }
        else:
            layer = formula
        layer["link_checks"] = min(LINK_CHECKS_MAX_DEEP, n * LINK_CHECKS_PER_PAGE_DEEP)
        layer["screenshot_pages"] = min(n, SCREENSHOT_PAGES_ENTERPRISE_DEEP if enterprise else SCREENSHOT_PAGES_DEEP)
    else:
        layer = {
            "light_checks": 0,
            "deep_pdfs": 0,
            "inventory_cap": LIGHT_INVENTORY_CAP,
            "samples_per_template": 0,
            "link_checks": min(LINK_CHECKS_MAX_LIGHT, n * LINK_CHECKS_PER_PAGE_LIGHT),
            "screenshot_pages": min(n, SCREENSHOT_PAGES_LIGHT),
        }
    return {
        "tier_id": (tier_id or "").strip().lower() or None,
        "audit_depth": depth,
        "pack_name": base["pack_name"] if base else None,
        "pack_pages": base["pack_pages"] if base else None,
        **layer,
        "page_caps": asdict(PAGE_CAP_POLICY),
        "commerce_caps": asdict(COMMERCE_PAGE_CAPS),
    }


def estimate_deep_layer_cost_inr(tier_id: Optional[str], pages: int) -> float:
    layer = resolve_crawl_allowances(tier_id, pages, "deep")
    return round(
        layer["light_checks"] * UNIT_COST_INR["light_page"] + layer["deep_pdfs"] * 2 * UNIT_COST_INR["pdf_credit"],
        2,
    )


def depth_catalog() -> Dict[str, Any]:
    return {
        "light": {
            "name": "Light",
            "price": "Tier price",
            "description": (
                "The pages you buy get full analysis. Pages over 8,000 words use extra page credits; pagination, variant "
                f"and search URLs never use a page. Link status check of up to {LINK_CHECKS_PER_PAGE_LIGHT} links per page "
                f"(max {LINK_CHECKS_MAX_LIGHT:,}), screenshots of up to {SCREENSHOT_PAGES_LIGHT} pages, and a URL inventory counted from the sitemap."
            ),
        },
        "deep": {
            "name": "Deep",
            "price": f"+{int(DEEP_SURCHARGE_PCT * 100)}% of the tier price",
            "surcharge_pct": DEEP_SURCHARGE_PCT,
            "description": (
                f"Everything in Light, plus HTTP-only light checks on about {DEEP_LIGHT_CHECKS_PER_PAGE}x the pages "
                f"(max {DEEP_LIGHT_CHECKS_MAX:,}): pagination, filters, variants, search pages and a sample of every "
                f"template with defect rates estimated for the whole template; a PDF audit (about 1 PDF per "
                f"{DEEP_PAGES_PER_PDF} pages, max {DEEP_PDFS_MAX}); link status checks on up to {LINK_CHECKS_PER_PAGE_DEEP} links per page "
                f"(max {LINK_CHECKS_MAX_DEEP:,}); screenshots of up to {SCREENSHOT_PAGES_DEEP} pages ({SCREENSHOT_PAGES_ENTERPRISE_DEEP} on Enterprise); "
                f"and a URL inventory of up to {DEEP_INVENTORY_CAP:,} URLs. "
                "Enterprise Deep uses each pack's larger allowances."
            ),
        },
    }


def list_packs() -> List[EnterprisePack]:
    return list(ENTERPRISE_PACKS)


def pack_for_pages(pages: int) -> EnterprisePack:
    """Smallest pack that covers `pages` (the 1000 pack for anything larger)."""
    n = max(1, int(pages or 1))
    for pack in ENTERPRISE_PACKS:
        if pack.pages >= n:
            return pack
    return ENTERPRISE_PACKS[-1]


def _base_pack(pages: int) -> EnterprisePack:
    """Largest pack whose page count is <= `pages` (the 10 pack for small audits)."""
    n = max(1, int(pages or 1))
    base = ENTERPRISE_PACKS[0]
    for pack in ENTERPRISE_PACKS:
        if pack.pages <= n:
            base = pack
    return base


def resolve_pack_pricing(pages: int) -> Dict[str, Any]:
    """Price a page count: base pack + INR 100/extra page, switching to the next pack when cheaper."""
    n = max(1, int(pages or 1))
    base = _base_pack(n)
    extra = max(0, n - base.pages)
    overage_price = base.price_inr + extra * OVERAGE_INR_PER_PAGE
    next_pack = pack_for_pages(n) if n <= ENTERPRISE_PACKS[-1].pages else None

    if extra == 0:
        chosen, price, overage_pages, auto_upgraded = base, base.price_inr, 0, False
    elif next_pack is not None and next_pack.pages > base.pages and next_pack.price_inr <= overage_price:
        chosen, price, overage_pages, auto_upgraded = next_pack, next_pack.price_inr, 0, True
    else:
        chosen, price, overage_pages, auto_upgraded = base, overage_price, extra, False

    return {
        "pages_requested": n,
        "pack": chosen,
        "price_inr": int(price),
        "overage_pages": overage_pages,
        "overage_inr": overage_pages * OVERAGE_INR_PER_PAGE,
        "auto_upgraded": auto_upgraded,
        "pages_included": max(chosen.pages, n) if auto_upgraded else n,
    }


def resolve_pack_allowances(pages: int) -> Dict[str, Any]:
    """Allowances that apply to an audit of `pages` deep pages."""
    pricing = resolve_pack_pricing(pages)
    pack: EnterprisePack = pricing["pack"]
    return {
        "pack_pages": pack.pages,
        "pack_name": pack.name,
        "sonnet_full_rewrites": pack.sonnet_full_rewrites,
        "sonnet_section_fixes": pack.sonnet_section_fixes,
        "sonnet_copy_pages": pack.sonnet_copy_pages,
        "template_copy_slots": pack.template_copy_slots,
        "geo_questions": pack.geo_questions,
        "competitors": pack.competitors,
        "competitor_pages_each": pack.competitor_pages_each,
        "competitor_pages_use_customer_credits": False,
        "light_checks": pack.light_checks,
        "inventory_cap": pack.inventory_cap,
        "deep_pdfs": pack.deep_pdfs,
        "template_sampling": pack.template_sampling,
        "samples_per_template": pack.samples_per_template,
        "ai_budget_share": pack.ai_budget_share,
        "page_caps": asdict(PAGE_CAP_POLICY),
        "commerce_caps": asdict(COMMERCE_PAGE_CAPS),
    }


def estimate_pack_cogs(pages: int, include_deep_layer: bool = False) -> Dict[str, Any]:
    n = max(1, int(pages or 1))
    pricing = resolve_pack_pricing(n)
    pack: EnterprisePack = pricing["pack"]
    deep_pages = pricing["pages_included"]
    c = UNIT_COST_INR
    lines = {
        "site_ai_inr": c["fixed_site_ai"],
        "geo_live_citations_inr": pack.geo_questions * c["geo_question"],
        "deep_pages_inr": deep_pages * c["deep_page"],
        "light_checks_inr": (pack.light_checks * c["light_page"]) if include_deep_layer else 0.0,
        "sonnet_copy_inr": pack.sonnet_full_rewrites * c["sonnet_page"] + pack.sonnet_section_fixes * c["sonnet_section_fix"],
        "template_copy_inr": pack.template_copy_slots * c["sonnet_page"]
        + (deep_pages if pack.template_copy_slots else 0) * c["template_fill_page"],
        "pdfs_inr": (pack.deep_pdfs * 2 * c["pdf_credit"]) if include_deep_layer else 0.0,
        "competitors_inr": pack.competitors * pack.competitor_pages_each * c["competitor_page"],
    }
    direct = sum(lines.values())
    buffer = direct * COST_BUFFER_PCT
    gateway = pricing["price_inr"] * (1 + GST_RATE_DISPLAY) * GATEWAY_FEE_PCT
    total = direct + buffer + gateway
    price = pricing["price_inr"]
    return {
        **{k: round(v, 2) for k, v in lines.items()},
        "buffer_inr": round(buffer, 2),
        "payment_gateway_fee_inr": round(gateway, 2),
        "total_cogs_inr": round(total, 2),
        "estimated_gross_margin_pct": round((price - total) / price * 100.0, 1) if price else 0.0,
        "basis": "estimate",
    }


def quote_enterprise_pages(pages: int) -> Dict[str, Any]:
    """Full Enterprise quote: pack, price, credits, overage, allowances and estimated margin."""
    pricing = resolve_pack_pricing(pages)
    pack: EnterprisePack = pricing["pack"]
    price = pricing["price_inr"]
    return {
        "pricing_model": "enterprise_page_pack",
        "pack_pages": pack.pages,
        "pack_name": pack.name,
        "pack_price_inr": pack.price_inr,
        "pages_requested": pricing["pages_requested"],
        "pages_included": pricing["pages_included"],
        "overage_pages": pricing["overage_pages"],
        "overage_inr": pricing["overage_inr"],
        "overage_inr_per_page": OVERAGE_INR_PER_PAGE,
        "auto_upgraded": pricing["auto_upgraded"],
        "price_inr": price,
        "price_inr_incl_gst": round(price * (1 + GST_RATE_DISPLAY)),
        "gst_note": "Prices exclude 18% GST.",
        "required_credits": math.ceil(price / CREDIT_PRICE_INR),
        "allowances": resolve_pack_allowances(pages),
        "cogs_estimate_inr": estimate_pack_cogs(pages),
    }


def serialize_packs() -> List[Dict[str, Any]]:
    out = []
    for pack in ENTERPRISE_PACKS:
        out.append({
            "pages": pack.pages,
            "name": pack.name,
            "price_inr": pack.price_inr,
            "price_display": f"₹{pack.price_inr:,}",
            "per_page_inr": pack.per_page_inr,
            "credits": pack.credits,
            "deep_price_inr": pack.price_inr + deep_surcharge_credits(pack.credits) * CREDIT_PRICE_INR,
            "allowances": resolve_pack_allowances(pack.pages),
            "estimated_gross_margin_pct": estimate_pack_cogs(pack.pages)["estimated_gross_margin_pct"],
        })
    return out


def enterprise_max_pages() -> int:
    return ENTERPRISE_PACKS[-1].pages


def is_enterprise_tier(tier_id: Optional[str]) -> bool:
    return (tier_id or "").strip().lower() == "enterprise"
