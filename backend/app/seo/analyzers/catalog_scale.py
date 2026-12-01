"""Findings from Enterprise e-commerce scale checks.

Turns the crawl manifest's light-check summary, PDF audit and URL inventory, plus deep
product pages, into findings. Every number is labelled by how it was obtained:

- OBSERVED: counted on pages Dristik fetched.
- SAMPLED: a rate over the light-checked sample of a template.
- EXTRAPOLATED: that rate applied to the template's URL count in the inventory (estimate).
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

from app.domain.enums import Category, EvidenceClass, FindingStatus, Severity
from app.domain.models import Finding, PageEvidence

_INR_RE = re.compile(r"(₹|\bINR\b|\bRs\.?\s?\d)", re.I)
_COD_RE = re.compile(r"\b(cash on delivery|\bCOD\b|pay on delivery)", re.I)
_EMI_RE = re.compile(r"\b(no[- ]cost emi|\bEMI\b|easy instal+ments?|pay in \d+ instal+ments?)", re.I)
_DELIVERY_DATE_RE = re.compile(
    r"(deliver(?:y|ed)? by|get it by|arrives? by|estimated delivery|delivery in \d+|dispatch(?:ed)? (?:in|within)|check delivery|pincode)",
    re.I,
)


def _finding(
    fid: str,
    *,
    category: Category,
    subcategory: str,
    title: str,
    description: str,
    recommendation: str,
    affected: Sequence[str],
    severity: Severity = Severity.MEDIUM,
    impact: int = 6,
    effort: int = 4,
    confidence: float = 0.9,
    basis: str = "",
    why: str = "",
    validation: str = "",
    evidence_class: EvidenceClass = EvidenceClass.OBSERVED,
) -> Finding:
    return Finding(
        finding_id=fid,
        category=category,
        subcategory=subcategory,
        affected_urls=list(dict.fromkeys(affected))[:20],
        status=FindingStatus.OPEN,
        owner="Engineering",
        severity=severity,
        title=title,
        description=description,
        recommendation=recommendation,
        impact=impact,
        effort=effort,
        priority=max(1, min(10, impact)),
        confidence=confidence,
        confidence_basis=basis,
        why_it_matters=why,
        validation_criteria=validation,
        evidence_class=evidence_class,
    )


def _extrapolation_note(summary: Dict[str, Any], metric: str) -> str:
    """'~N of M URLs in template T (EXTRAPOLATED)' lines for the biggest templates."""
    notes: List[str] = []
    for row in summary.get("template_defect_rates") or []:
        d = (row.get("defects") or {}).get(metric)
        if not d:
            continue
        if d.get("estimated_in_template") is not None:
            notes.append(
                f"{row['template']}: {d['observed_pct']}% of {row['checked']} checked "
                f"→ est. ~{d['estimated_in_template']:,} of {row['template_urls']:,} URLs (EXTRAPOLATED)"
            )
        else:
            notes.append(f"{row['template']}: {d['observed']} of {row['checked']} checked ({d['observed_pct']}%, SAMPLED)")
        if len(notes) >= 3:
            break
    return (" Template estimates: " + "; ".join(notes) + ".") if notes else ""


def analyze_catalog_scale(
    manifest: Any,
    pages: Sequence[PageEvidence],
    *,
    country: Optional[str] = None,
) -> List[Finding]:
    findings: List[Finding] = []
    if manifest is None:
        return findings
    light: Dict[str, Any] = getattr(manifest, "light_check_summary", None) or {}
    pdf: Dict[str, Any] = getattr(manifest, "pdf_audit", None) or {}
    inventory: Dict[str, Any] = getattr(manifest, "url_inventory", None) or {}
    samples: Dict[str, List[str]] = light.get("sample_defective_urls") or {}
    scanned = int(light.get("urls_scanned") or 0)

    if scanned:
        n = int(light.get("missing_gtin_or_mpn_count") or 0)
        if n:
            findings.append(_finding(
                "FINDING-ECOM-SCALE-GTIN",
                category=Category.SCHEMA,
                subcategory="E-Commerce Product Identifiers",
                title="Product schema missing GTIN / MPN identifiers",
                description=(
                    f"{n} light-checked product page(s) have Product schema without gtin/mpn (OBSERVED)."
                    + _extrapolation_note(light, "missing_gtin_or_mpn")
                ),
                recommendation="Add gtin13/gtin (or mpn + brand when no GTIN exists) to the Product JSON-LD template.",
                affected=samples.get("missing_gtin_or_mpn", []),
                severity=Severity.MEDIUM,
                impact=6,
                basis="HTTP-only light check of Product JSON-LD on sampled product URLs.",
                why="Google merchant listings and AI shopping answers match products by GTIN; without it products are harder to identify and compare.",
                validation="Rich Results Test shows gtin or mpn on every Product entity.",
            ))
        n = int(light.get("duplicate_description_count") or 0)
        if n:
            findings.append(_finding(
                "FINDING-ECOM-SCALE-DUPDESC",
                category=Category.CONTENT,
                subcategory="Duplicate Product Copy",
                title="Product/category pages share identical main copy",
                description=(
                    f"{n} light-checked URL(s) in {light.get('duplicate_description_groups', 0)} group(s) have the same "
                    "main-content text (typically copied manufacturer descriptions or empty templates) (OBSERVED)."
                ),
                recommendation="Write unique descriptions for top sellers first; for the long tail, generate copy from each product's own attributes.",
                affected=samples.get("duplicate_description", []),
                severity=Severity.MEDIUM,
                impact=6,
                effort=6,
                basis="Fingerprint of the first 200 words of main content (header/nav/footer removed).",
                why="Duplicate copy gives search and AI engines no reason to rank or cite one page over another.",
                validation="No two indexable product pages share the same main-content fingerprint.",
            ))
        n = int(light.get("thin_content_count") or 0)
        if n:
            findings.append(_finding(
                "FINDING-ECOM-SCALE-THIN",
                category=Category.CONTENT,
                subcategory="Thin Catalog Pages",
                title="Indexable catalog pages with under 250 words of main content",
                description=f"{n} indexable light-checked URL(s) have under 250 words of main content (OBSERVED)." + _extrapolation_note(light, "thin_content"),
                recommendation="Add specs, sizing, care, FAQs and comparisons to product templates; add intro copy to top categories.",
                affected=samples.get("thin_content", []),
                severity=Severity.MEDIUM,
                basis="Word count of main content from HTTP-only light checks.",
                why="Thin pages rarely rank and give AI engines nothing to quote.",
                validation="Priority templates average 250+ words of unique main content.",
            ))
        n = int(light.get("indexable_search_pages") or 0)
        if n:
            findings.append(_finding(
                "FINDING-ECOM-SCALE-SEARCH",
                category=Category.TECHNICAL_SEO,
                subcategory="Internal Search Indexation",
                title="Internal search result pages are indexable",
                description=f"{n} internal search URL(s) return 200 without noindex (OBSERVED).",
                recommendation="Add <meta name=\"robots\" content=\"noindex, follow\"> to search results and disallow search parameters in robots.txt.",
                affected=samples.get("indexable_internal_search", []),
                severity=Severity.HIGH,
                impact=7,
                effort=2,
                basis="Light check of discovered internal search URLs.",
                why="Indexable search pages create unlimited thin URLs and waste crawl budget.",
                validation="All /search and ?q= URLs carry noindex.",
            ))
        n = int(light.get("pagination_canonical_to_page_one") or 0)
        if n:
            findings.append(_finding(
                "FINDING-ECOM-SCALE-PAGCANON",
                category=Category.TECHNICAL_SEO,
                subcategory="Pagination Canonicals",
                title="Paginated category pages canonicalise to page 1",
                description=(
                    f"{n} of {light.get('pagination_pages_checked', 0)} checked pagination pages (page 2+) point their "
                    "canonical at page 1, so products listed only on deeper pages lose a crawl path (OBSERVED)."
                ),
                recommendation="Make each paginated page self-canonical and keep plain <a href> links between pages.",
                affected=samples.get("pagination_canonical_to_page_one", []),
                severity=Severity.MEDIUM,
                basis="Light check of category pages 2-5.",
                why="Google ignores pages canonicalised away; products deeper in the list can drop out of the index.",
                validation="Page N of each category declares itself as canonical.",
            ))
        n = int(light.get("soft_404_count") or 0)
        if n:
            findings.append(_finding(
                "FINDING-ECOM-SCALE-SOFT404",
                category=Category.TECHNICAL_SEO,
                subcategory="Out-of-Stock / Soft 404",
                title="Unavailable products return 200 with an empty page (soft 404)",
                description=f"{n} light-checked URL(s) look like soft 404s: status 200 with 'not found' or out-of-stock text and almost no content (OBSERVED).",
                recommendation="Keep temporarily out-of-stock products live with full content and availability=OutOfStock; 301 discontinued products to the closest alternative or category.",
                affected=samples.get("soft_404", []),
                severity=Severity.MEDIUM,
                basis="Status code + visible text heuristics on light-checked URLs.",
                why="Soft 404s waste crawl budget and can drop real product pages from the index.",
                validation="Discontinued URLs return 301/404/410; out-of-stock pages keep content and schema.",
            ))

    if pdf:
        if pdf.get("specs_locked_in_pdf"):
            findings.append(_finding(
                "FINDING-PDF-SPECS-LOCKED",
                category=Category.AI_SEARCH,
                subcategory="Content Locked in PDFs",
                title="Product specs live in PDFs linked from thin pages",
                description=(
                    f"{len(pdf['specs_locked_in_pdf'])} PDF(s) are linked from pages with under 250 words, so the detail "
                    "buyers and AI engines need sits in a document instead of the page (OBSERVED)."
                ),
                recommendation="Move key specs, dimensions and compatibility into HTML on the product page; keep the PDF as a download.",
                affected=pdf["specs_locked_in_pdf"],
                severity=Severity.MEDIUM,
                impact=6,
                basis="PDF text extraction + word count of the linking page.",
                why="AI answer engines and shopping results rarely quote PDFs; HTML specs get cited and rank.",
                validation="Each product page shows its key specs in HTML text.",
            ))
        if pdf.get("scanned_no_text"):
            findings.append(_finding(
                "FINDING-PDF-NO-TEXT",
                category=Category.AI_SEARCH,
                subcategory="Scanned PDFs",
                title="Scanned PDFs without a text layer",
                description=(
                    f"{len(pdf['scanned_no_text'])} audited PDF(s) have no extractable text, so search engines and AI cannot read them (OBSERVED)."
                    + (f" Dristik read {len(pdf.get('ocr_read') or [])} of them with OCR for this audit, but search engines will not." if pdf.get("ocr_read") else "")
                    + (" OCR was not available on this server, so their content was not analysed." if pdf.get("ocr_unavailable") else "")
                ),
                recommendation="Re-export from the source document or run OCR before publishing.",
                affected=pdf["scanned_no_text"],
                severity=Severity.MEDIUM,
                basis="pypdf text-layer extraction on audited PDFs.",
                why="Image-only PDFs are invisible to search and AI.",
                validation="Every published PDF has selectable text.",
            ))
        if pdf.get("large_pdfs"):
            findings.append(_finding(
                "FINDING-PDF-LARGE",
                category=Category.TECHNICAL_SEO,
                subcategory="Large PDFs",
                title="PDFs over 10 MB",
                description=f"{len(pdf['large_pdfs'])} linked PDF(s) are larger than 10 MB (OBSERVED from Content-Length).",
                recommendation="Compress images in the PDFs or split large catalogs by category.",
                affected=pdf["large_pdfs"],
                severity=Severity.LOW,
                impact=3,
                effort=3,
                basis="HEAD request Content-Length.",
                why="Large downloads fail on mobile data and are often skipped by crawlers.",
                validation="All linked PDFs under 10 MB.",
            ))
        if pdf.get("missing_title_metadata"):
            findings.append(_finding(
                "FINDING-PDF-TITLE",
                category=Category.ON_PAGE_SEO,
                subcategory="PDF Metadata",
                title="PDFs without title metadata",
                description=f"{len(pdf['missing_title_metadata'])} audited PDF(s) have no Title in document properties, so search results show the file name (OBSERVED).",
                recommendation="Set a descriptive Title (and Subject) in each PDF's document properties.",
                affected=pdf["missing_title_metadata"],
                severity=Severity.LOW,
                impact=3,
                effort=2,
                basis="PDF document information dictionary.",
                why="The PDF Title becomes the search result title.",
                validation="Every audited PDF has a Title property.",
            ))
        if pdf.get("broken"):
            findings.append(_finding(
                "FINDING-PDF-BROKEN",
                category=Category.TECHNICAL_SEO,
                subcategory="Broken PDF Links",
                title="Linked PDFs that fail to load",
                description=f"{len(pdf['broken'])} linked PDF(s) returned an error or 4xx/5xx (OBSERVED).",
                recommendation="Fix or remove the links, or 301 old PDFs to their replacements.",
                affected=pdf["broken"],
                severity=Severity.MEDIUM,
                basis="HEAD request status.",
                why="Broken downloads lose buyers at the spec-check stage.",
                validation="All linked PDFs return 200.",
            ))

    links: Dict[str, Any] = getattr(manifest, "link_check_summary", None) or {}
    if int(links.get("broken_internal_count") or 0):
        rows = links.get("broken_internal") or []
        findings.append(_finding(
            "FINDING-LINKS-BROKEN-INTERNAL",
            category=Category.TECHNICAL_SEO,
            subcategory="Broken Internal Links",
            title="Internal links pointing to 4xx/5xx pages",
            description=(
                f"{links['broken_internal_count']} linked internal URL(s) returned an error status out of "
                f"{links.get('checked', 0)} links checked (OBSERVED). Linked from e.g. "
                + ", ".join(sorted({src for r in rows[:5] for src in r.get('linked_from', [])[:1]})[:3])
                + "."
            ),
            recommendation="Update or remove the links, or 301-redirect the dead URLs to their closest live page.",
            affected=[r["url"] for r in rows],
            severity=Severity.HIGH if links["broken_internal_count"] >= 10 else Severity.MEDIUM,
            impact=6,
            effort=3,
            basis="HEAD request status of up to 200 links per page, deduplicated across the site.",
            why="Broken links waste crawl budget, leak link equity and send buyers to dead ends.",
            validation="All internal links return 200 (or a single 301 hop).",
        ))
    if int(links.get("broken_external_count") or 0):
        rows = links.get("broken_external") or []
        findings.append(_finding(
            "FINDING-LINKS-BROKEN-EXTERNAL",
            category=Category.TRUST_AUTHORITY,
            subcategory="Broken Outbound Links",
            title="Outbound links pointing to dead pages",
            description=f"{links['broken_external_count']} external URL(s) linked from the site returned 4xx/5xx (OBSERVED).",
            recommendation="Replace dead references with live sources or remove them.",
            affected=[r["url"] for r in rows],
            severity=Severity.LOW,
            impact=3,
            effort=2,
            basis="HEAD request status of linked external URLs.",
            why="Dead citations weaken trust signals for readers and AI engines.",
            validation="All outbound links return 2xx/3xx.",
        ))
    if int(links.get("internal_redirect_count") or 0) >= 5:
        rows = links.get("internal_redirects") or []
        findings.append(_finding(
            "FINDING-LINKS-INTERNAL-REDIRECTS",
            category=Category.TECHNICAL_SEO,
            subcategory="Internal Links Through Redirects",
            title="Internal links that go through a redirect",
            description=f"{links['internal_redirect_count']} internal link target(s) answer with a 3xx redirect instead of the final URL (OBSERVED).",
            recommendation="Point internal links directly at the final URL.",
            affected=[r["url"] for r in rows],
            severity=Severity.LOW,
            impact=3,
            effort=2,
            basis="HEAD request status (redirects recorded, not followed).",
            why="Each redirect hop slows users and crawlers and dilutes link signals.",
            validation="Internal links resolve with a 200 on the first request.",
        ))

    by_bucket = inventory.get("by_bucket") or {}
    facet_count = int(by_bucket.get("facet") or 0)
    if facet_count >= 200:
        findings.append(_finding(
            "FINDING-ECOM-SCALE-FACETS",
            category=Category.TECHNICAL_SEO,
            subcategory="Filter URL Explosion",
            title="Large number of crawlable filter/sort URLs",
            description=(
                f"The URL inventory contains {facet_count:,} filter/sort parameter URLs out of "
                f"{int(inventory.get('urls_inventoried') or 0):,} known URLs (OBSERVED"
                + (", inventory partial" if inventory.get("inventory_truncated") else "")
                + ")."
            ),
            recommendation="Canonicalise filter URLs to the base category, noindex combinations, and keep only high-demand facets (e.g. brand) as indexable landing pages.",
            affected=[],
            severity=Severity.HIGH if facet_count >= 2000 else Severity.MEDIUM,
            impact=7,
            basis="URL inventory from sitemaps and crawled links.",
            why="Filter combinations multiply URLs, spreading crawl budget and ranking signals thin.",
            validation="Filter URLs are canonicalised or noindexed; sitemap lists only canonical URLs.",
        ))

    # India: COD / EMI / delivery-date visibility on deep product pages
    product_pages = [p for p in pages if (p.page_type or "") == "product" and int(p.status_code or 0) < 400]
    india = (country or "").strip().upper() in ("IN", "INDIA") or any(_INR_RE.search(p.body_text or "") for p in product_pages[:20])
    if india and len(product_pages) >= 3:
        missing: Dict[str, List[str]] = {"cod": [], "emi": [], "delivery": []}
        for p in product_pages:
            text = p.body_text or ""
            if not _COD_RE.search(text):
                missing["cod"].append(p.url)
            if not _EMI_RE.search(text):
                missing["emi"].append(p.url)
            if not _DELIVERY_DATE_RE.search(text):
                missing["delivery"].append(p.url)
        labels = {"cod": "Cash on Delivery", "emi": "EMI / instalments", "delivery": "delivery date / pincode check"}
        gaps = {k: v for k, v in missing.items() if len(v) >= max(2, int(0.6 * len(product_pages)))}
        if gaps:
            parts = [f"{labels[k]} not mentioned on {len(v)} of {len(product_pages)} product pages" for k, v in gaps.items()]
            findings.append(_finding(
                "FINDING-CRO-INDIA-PAYMENT",
                category=Category.UX_CONVERSION,
                subcategory="India Purchase Reassurance",
                title="COD, EMI or delivery-date reassurance missing on product pages",
                description="; ".join(parts) + " (OBSERVED in page text; widgets rendered only after interaction may not be visible to the crawler).",
                recommendation="Show COD availability, EMI options and a pincode-based delivery date near the price and Add to Cart button.",
                affected=[u for v in gaps.values() for u in v][:20],
                severity=Severity.MEDIUM,
                impact=7,
                effort=4,
                confidence=0.75,
                basis="Regex scan of visible product-page text.",
                why="For Indian shoppers COD, EMI and a delivery date are top purchase triggers; hiding them lowers add-to-cart rates.",
                validation="Every product page shows COD/EMI/delivery-date information above the fold.",
            ))
    return findings
