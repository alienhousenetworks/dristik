"""
Dristik AI Click-Depth Histogram, Orphan Page Detector & Anchor Equity Analyzer
1. Shortest-path click depth from homepage across internal link graph (Depth 1, 2, 3, 4+)
2. Orphan Page Inventory: cross-references sitemap URLs vs inlink counts (0 inlinks = orphan)
3. Anchor text audit: flags generic, low-equity anchor phrases ("click here", "read more", raw URLs)
"""
from typing import List, Dict, Set, Optional, Tuple
from collections import deque, defaultdict
from urllib.parse import urlparse
from app.domain.models import PageEvidence, ClickDepthReport, OrphanPageReport, AnchorTextAudit, Finding, FindingEvidence
from app.domain.enums import Category, Severity
from app.domain.evidence.rule_catalog import is_non_html_utility_url


_GENERIC_ANCHOR_PATTERNS = [
    "click here", "click this", "here", "read more", "learn more",
    "more info", "see more", "continue reading", "link", "website",
    "page", "this link", "view more", "details"
]


def _normalize_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url)
    clean = f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")
    return clean or url


class LinkDepthAnalyzer:
    @staticmethod
    def analyze_click_depth(
        pages: List[PageEvidence],
        homepage_url: Optional[str] = None
    ) -> ClickDepthReport:
        if not pages:
            return ClickDepthReport(
                homepage_url=homepage_url or "",
                total_pages_analyzed=0
            )

        # Filter out non-HTML utility URLs (sitemap.xml, robots.txt, static assets)
        html_pages = [p for p in pages if p.url and not is_non_html_utility_url(p.url)]
        if not html_pages:
            return ClickDepthReport(
                homepage_url=homepage_url or "",
                total_pages_analyzed=0,
                link_graph_edges=0,
                status="UNMEASURED",
            )

        # Identify homepage
        if not homepage_url:
            homepage_candidate = html_pages[0].url
            for p in html_pages:
                path = urlparse(p.url).path.strip("/")
                if path in ("", "index.html", "index.php"):
                    homepage_candidate = p.url
                    break
            homepage_url = homepage_candidate

        clean_home = _normalize_url(homepage_url)

        # Build internal graph: source_url -> set(target_urls)
        graph: Dict[str, Set[str]] = defaultdict(set)
        inlink_counts: Dict[str, int] = defaultdict(int)
        all_crawled = set()

        for p in html_pages:
            src = _normalize_url(p.url)
            all_crawled.add(src)
            p.outlinks_internal_count = len(p.internal_links or [])
            p.outlinks_external_count = len(p.external_links or [])
            for link in (p.internal_links or []):
                if is_non_html_utility_url(link):
                    continue
                tgt = _normalize_url(link)
                if tgt and tgt != src:
                    graph[src].add(tgt)
                    inlink_counts[tgt] += 1

        # Populate inlinks_count on PageEvidence objects
        for p in html_pages:
            src = _normalize_url(p.url)
            p.inlinks_count = inlink_counts.get(src, 0)

        total_edges = sum(len(targets) for targets in graph.values())
        if total_edges == 0:
            return ClickDepthReport(
                homepage_url=clean_home,
                total_pages_analyzed=len(all_crawled),
                link_graph_edges=0,
                status="UNMEASURED",
            )

        # BFS shortest-path from homepage
        depths: Dict[str, int] = {}
        queue = deque([(clean_home, 0)])
        visited = {clean_home}

        while queue:
            curr, d = queue.popleft()
            depths[curr] = d
            for nxt in graph.get(curr, []):
                if nxt not in visited and nxt in all_crawled:
                    visited.add(nxt)
                    queue.append((nxt, d + 1))

        # Pages with no path from the homepage inside the crawled sample have an unknown depth: the
        # pages linking to them may not have been crawled. Report them apart, never as "depth 4+".
        unreached = sorted(u for u in all_crawled if u not in depths)

        # Group pages by depth bucket
        d1, d2, d3, d4_plus = [], [], [], []
        pages_by_depth: Dict[str, List[str]] = {
            "depth_1": [],
            "depth_2": [],
            "depth_3": [],
            "depth_4_plus": [],
            "unreached_in_sample": unreached,
        }

        for u, d in depths.items():
            if d == 1:
                d1.append(u)
                pages_by_depth["depth_1"].append(u)
            elif d == 2:
                d2.append(u)
                pages_by_depth["depth_2"].append(u)
            elif d == 3:
                d3.append(u)
                pages_by_depth["depth_3"].append(u)
            elif d >= 4:
                d4_plus.append(u)
                pages_by_depth["depth_4_plus"].append(u)
            elif d == 0:
                # Homepage counts at depth 1 as direct entry
                d1.append(u)
                pages_by_depth["depth_1"].append(u)

        total = max(1, len(depths))
        dist_pct = {
            "depth_1": round((len(d1) / total) * 100, 1),
            "depth_2": round((len(d2) / total) * 100, 1),
            "depth_3": round((len(d3) / total) * 100, 1),
            "depth_4_plus": round((len(d4_plus) / total) * 100, 1),
        }
        max_d = max(depths.values()) if depths else 0

        return ClickDepthReport(
            homepage_url=clean_home,
            total_pages_analyzed=len(all_crawled),
            depth_1_count=len(d1),
            depth_2_count=len(d2),
            depth_3_count=len(d3),
            depth_4_plus_count=len(d4_plus),
            max_click_depth=max_d,
            pages_by_depth=pages_by_depth,
            depth_distribution_pct=dist_pct,
            high_depth_warning_count=len(d4_plus),
            unreached_in_sample_count=len(unreached),
            link_graph_edges=total_edges,
            status="MEASURED" if not unreached else "PARTIAL",
        )

    @staticmethod
    def detect_orphans(
        pages: List[PageEvidence],
        sitemap_urls: List[str],
        homepage_url: Optional[str] = None,
        full_crawl: bool = True,
    ) -> OrphanPageReport:
        html_sitemap_urls = [u for u in (sitemap_urls or []) if not is_non_html_utility_url(u)]
        if not html_sitemap_urls:
            return OrphanPageReport(
                total_sitemap_urls=0,
                total_crawled_urls=len(pages),
                orphan_urls=[],
                orphan_count=0,
                orphan_percentage=0.0,
                link_graph_edges=0,
                status="UNMEASURED",
                summary=(
                    f"Orphan page detection unmeasured: No indexable HTML sitemap URLs were provided or discovered "
                    f"to cross-reference against the {len(pages)}-page crawl sample."
                )
            )

        clean_home = _normalize_url(homepage_url or (pages[0].url if pages else ""))

        # Calculate inlink counts across internal pages
        inlinks: Dict[str, int] = defaultdict(int)
        total_edges = 0
        for p in pages:
            if not p.url or is_non_html_utility_url(p.url):
                continue
            src = _normalize_url(p.url)
            for link in (p.internal_links or []):
                if is_non_html_utility_url(link):
                    continue
                tgt = _normalize_url(link)
                if tgt and tgt != src:
                    inlinks[tgt] += 1
                    total_edges += 1

        if total_edges == 0:
            return OrphanPageReport(
                total_sitemap_urls=len(html_sitemap_urls),
                total_crawled_urls=len(pages),
                orphan_urls=[],
                orphan_count=0,
                orphan_percentage=0.0,
                link_graph_edges=0,
                status="UNMEASURED",
                summary=(
                    "Orphan page detection UNMEASURED: internal link graph contains 0 edges across the crawl sample. "
                    "No orphan defect can be asserted without an extracted link graph."
                ),
            )

        orphan_urls = []
        for s_url in html_sitemap_urls:
            clean_s = _normalize_url(s_url)
            if clean_s != clean_home and inlinks.get(clean_s, 0) == 0:
                orphan_urls.append(s_url)

        total_sitemap = len(html_sitemap_urls)
        if not full_crawl:
            # In a sample, "no link from the crawled pages" is not evidence of an orphan: the pages
            # that link to it may simply not have been crawled. Report candidates, assert nothing.
            return OrphanPageReport(
                total_sitemap_urls=total_sitemap,
                total_crawled_urls=len(pages),
                orphan_urls=orphan_urls[:200],
                orphan_count=0,
                orphan_percentage=0.0,
                summary=(
                    f"Orphan pages not assessed: the crawl sampled {len(pages)} of the site's pages, so a sitemap URL "
                    f"with no link from those pages may still be linked elsewhere. {len(orphan_urls)} of {total_sitemap} "
                    "sitemap URLs had no link from the sampled pages; run a full crawl to confirm orphans."
                ),
                link_graph_edges=total_edges,
                status="SAMPLED",
            )
        orphan_count = len(orphan_urls)
        orphan_pct = round((orphan_count / max(1, total_sitemap)) * 100, 1)

        summary = (
            f"Found {orphan_count} orphan URL(s) in sitemap ({orphan_pct}% of {total_sitemap} total sitemap URLs) "
            f"with zero internal inlinks discovered during crawl."
        ) if orphan_count > 0 else (
            f"Zero orphan pages detected within the sample: all {total_sitemap} sitemap URLs receive internal links in the {len(pages)}-page crawl sample."
        )

        return OrphanPageReport(
            total_sitemap_urls=total_sitemap,
            total_crawled_urls=len(pages),
            orphan_urls=orphan_urls,
            orphan_count=orphan_count,
            orphan_percentage=orphan_pct,
            summary=summary,
            link_graph_edges=total_edges,
            status="MEASURED",
        )

    @staticmethod
    def audit_anchor_texts(pages: List[PageEvidence]) -> AnchorTextAudit:
        """Flags low-equity generic anchor text ('click here', 'read more', raw URLs)."""
        generic_hits: List[Dict[str, str]] = []
        term_counts: Dict[str, int] = defaultdict(int)
        total_links = 0

        for p in pages:
            links = (p.internal_links or []) + (p.external_links or [])
            total_links += len(links)

            # Check CTAs and body text for generic anchor patterns
            for cta in (p.ctas or []):
                cta_clean = cta.strip().lower()
                for gen in _GENERIC_ANCHOR_PATTERNS:
                    if gen == cta_clean or cta_clean.startswith(gen):
                        generic_hits.append({
                            "url": p.url,
                            "anchor": cta,
                            "reason": f"Generic low-equity anchor matches '{gen}'"
                        })
                        term_counts[gen] += 1
                        break

            # Check for raw URL anchors in CTAs
            for cta in (p.ctas or []):
                if cta.startswith("http://") or cta.startswith("https://") or cta.startswith("www."):
                    generic_hits.append({
                        "url": p.url,
                        "anchor": cta,
                        "reason": "Raw URL used as anchor text (naked link)"
                    })
                    term_counts["raw_url"] += 1

        terms_summary = [{"term": t, "count": c} for t, c in sorted(term_counts.items(), key=lambda x: -x[1])]
        summary = (
            f"Identified {len(generic_hits)} low-equity generic anchor text instances across {len(pages)} pages. "
            f"Replace phrases like 'click here' and raw URLs with descriptive keyword anchors."
        )

        return AnchorTextAudit(
            total_links_analyzed=total_links,
            generic_anchor_count=len(generic_hits),
            low_equity_terms_found=terms_summary,
            flagged_anchor_instances=generic_hits,
            summary=summary
        )

    @staticmethod
    def generate_findings(
        cd: ClickDepthReport,
        orphans: OrphanPageReport,
        anchors: AnchorTextAudit
    ) -> List[Finding]:
        findings: List[Finding] = []

        if cd.status != "UNMEASURED" and cd.depth_4_plus_count > 0:
            findings.append(Finding(
                finding_id="finding_excessive_click_depth",
                category=Category.TECHNICAL_SEO,
                severity=Severity.HIGH if cd.depth_4_plus_count > 3 else Severity.MEDIUM,
                title=f"{cd.depth_4_plus_count} Page(s) Buried at Click Depth 4+",
                description=(
                    f"Discovered {cd.depth_4_plus_count} page(s) requiring 4 or more clicks from the homepage to reach. "
                    "Googlebot prioritizes shallow pages; deeply nested pages receive minimal PageRank and suffer lower crawl frequency."
                ),
                recommendation="Link high-priority subpages from secondary navigation, category hubs, or internal contextual links to keep click depth <= 3.",
                why_it_matters="Pages deeper than 3 clicks suffer significant crawl budget starvation and indexation delays.",
                validation_criteria="All core commercial pages should be accessible within 3 clicks of the homepage.",
                evidence=[
                    FindingEvidence(
                        url=u,
                        element="link_graph",
                        value="Click depth >= 4 (deep internal chain)",
                        source="crawl"
                    )
                    for u in (cd.pages_by_depth.get("depth_4_plus") or [])[:5]
                ] if isinstance(cd.pages_by_depth.get("depth_4_plus"), list) else [],
                evidence_refs=["link_depth_audit"],
                impact=6,
                effort=3,
                priority=6
            ))

        if orphans.status == "MEASURED" and orphans.orphan_count > 0:
            findings.append(Finding(
                finding_id="finding_orphan_sitemap_pages",
                category=Category.TECHNICAL_SEO,
                severity=Severity.HIGH,
                title=f"{orphans.orphan_count} Orphan Page(s) in Sitemap with Zero Inbound Internal Links",
                description=(
                    f"Found {orphans.orphan_count} URL(s) listed in the sitemap that have zero inbound HTML links from other crawled site pages."
                ),
                recommendation="Integrate orphan pages into site navigation or remove legacy/dead pages from the sitemap.",
                why_it_matters="Search engines may devalue or drop orphan pages that lack internal links.",
                validation_criteria="All indexable sitemap URLs must be linked internally from site navigation or content.",
                evidence=[
                    FindingEvidence(
                        url=item,
                        element="sitemap.xml",
                        value="0 inbound links",
                        source="crawl"
                    )
                    for item in orphans.orphan_urls[:5]
                ],
                evidence_refs=["link_depth_audit"],
                impact=7,
                effort=2,
                priority=7
            ))

        if anchors.generic_anchor_count > 3:
            findings.append(Finding(
                finding_id="finding_generic_anchor_text",
                category=Category.ON_PAGE_SEO,
                severity=Severity.LOW,
                title=f"{anchors.generic_anchor_count} Low-Equity Generic Internal Anchor(s) Detected",
                description=(
                    f"Identified {anchors.generic_anchor_count} link anchors using generic text (e.g. 'click here', 'read more', or naked URLs). "
                    "Descriptive anchor text passes topical keyword relevance to destination pages."
                ),
                recommendation="Replace generic phrases with keyword-specific anchor text describing the target destination page.",
                why_it_matters="Internal anchor text directly influences Google's understanding of target page topical authority.",
                validation_criteria="Internal links must use descriptive anchor text rather than generic placeholders.",
                evidence=[
                    FindingEvidence(
                        url=item.get("url") or "",
                        element="a",
                        value=item.get("anchor") or "",
                        snippet=item.get("reason"),
                        source="crawl"
                    )
                    for item in anchors.flagged_anchor_instances[:5]
                ],
                evidence_refs=["link_depth_audit"],
                impact=4,
                effort=2,
                priority=4
            ))

        return findings


def analyze_link_depth_and_orphans(
    pages: List[PageEvidence],
    sitemap_urls: Optional[List[str]] = None,
    homepage_url: Optional[str] = None,
    full_crawl: bool = True,
) -> Tuple[ClickDepthReport, OrphanPageReport, AnchorTextAudit]:
    cd = LinkDepthAnalyzer.analyze_click_depth(pages, homepage_url)
    orphans = LinkDepthAnalyzer.detect_orphans(pages, sitemap_urls or [], homepage_url, full_crawl=full_crawl)
    anchors = LinkDepthAnalyzer.audit_anchor_texts(pages)
    return cd, orphans, anchors
