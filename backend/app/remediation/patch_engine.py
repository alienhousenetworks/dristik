"""
Dristik AI Universal Patch Engine (v2)
=======================================
Transforms audit findings and business profiles into typed RemediationPatch
specifications. Classifies all patches into 3 deterministic risk tiers:
  - Level 1: SAFE_AUTO (Non-destructive: JSON-LD Schema, Canonical, robots.txt)
  - Level 2: HUMAN_APPROVAL (Editorial/Brand review: Title, Meta, Hero, FAQ)
  - Level 3: DEVELOPER_REQUIRED (Code/Architecture: layout.tsx, security headers)

Evidence-gating guardrails (v2):
  1. If business_name is "Unknown", "Unknown Business", or empty → every patch
     that embeds the business name is BLOCKED with a clear human explanation.
  2. If value_proposition is absent → copy-heavy patches are BLOCKED.
  3. If niche is absent → category-specific copy patches are BLOCKED.
  4. GUESSING / LOW_CONFIDENCE / UNVERIFIED findings never generate auto-patches.
     They are skipped with is_blocked=True.

A blocked patch is still returned in the list so the frontend can surface
"This patch requires you to complete your Business Profile first" messaging.
"""
from __future__ import annotations

import json
import re
import html as html_lib
from typing import List, Dict, Any, Optional, Tuple
from urllib.parse import urlparse

from app.domain.models import (
    Finding,
    RemediationPatch,
    BusinessProfile,
    CommercialQueryEvaluation,
)
from app.domain.enums import (
    Category,
    Severity,
    PatchRiskLevel,
    PatchOperation,
    PatchApprovalStatus,
    VerificationStatus,
    RubricConfidence,
)

# Placeholder sentinel — if biz_name resolves to one of these, patches are BLOCKED.
_UNKNOWN_SENTINELS = frozenset({
    "", "unknown", "unknown business", "target company",
    "the company", "company", "n/a", "none",
})


def _is_unknown(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in _UNKNOWN_SENTINELS


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())



# ---------------------------------------------------------------------------
# Page-specific copy. Fixes are written from the page's own content, so two
# pages never receive the same title, description or H1.
# ---------------------------------------------------------------------------

_BRAND_SPLIT = re.compile(r"\s+[|\u2013\u2014\-:\u00b7]\s+")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_SCHEMA_TYPES = (
    "FAQPage", "Product", "Offer", "Article", "BlogPosting", "NewsArticle", "LocalBusiness", "BreadcrumbList",
    "HowTo", "Event", "Recipe", "Review", "AggregateRating", "SoftwareApplication", "Service", "Course",
    "JobPosting", "VideoObject", "Person", "Organization", "WebSite",
)


def _attr(page: Any, name: str) -> Any:
    if page is None:
        return None
    return page.get(name) if isinstance(page, dict) else getattr(page, name, None)


def _fit(text: str, limit: int) -> str:
    """Cut at a word boundary without an ellipsis (search engines add their own)."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-\u2013\u2014|")
    return cut


def _topic_from_title(title: str, brand: str) -> str:
    parts = [p.strip() for p in _BRAND_SPLIT.split(title or "") if p.strip()]
    brand_l = (brand or "").strip().lower()
    parts = [p for p in parts if p.lower() != brand_l] or parts
    return parts[0] if parts else ""


def page_h1(page: Any, brand: str) -> str:
    """The page's topic: its title without the brand suffix."""
    topic = _topic_from_title(str(_attr(page, "title") or ""), brand)
    if not topic or topic.lower() == (brand or "").strip().lower():
        return ""
    return _fit(topic, 70)


def page_title(page: Any, brand: str) -> str:
    h1s = _attr(page, "h1") or []
    topic = (h1s[0] if h1s else "") or _topic_from_title(str(_attr(page, "title") or ""), brand)
    topic = re.sub(r"\s+", " ", str(topic)).strip()
    if not topic:
        return ""
    if brand and brand.lower() not in topic.lower() and len(topic) + len(brand) + 3 <= 60:
        return f"{topic} | {brand}"
    return _fit(topic, 60)


def page_meta_description(page: Any) -> str:
    """120–155 characters from the page's first substantive sentences."""
    text = str(_attr(page, "text_content") or _attr(page, "body_text") or "")
    if not text:
        return ""
    sentences = [s.strip() for s in _SENTENCE.split(re.sub(r"\s+", " ", text)) if len(s.strip().split()) >= 6]
    out = ""
    for sentence in sentences:
        if len(sentence) > 155 and not out:
            return _fit(sentence, 155)
        if len(out) + len(sentence) + 1 > 155:
            break
        out = f"{out} {sentence}".strip()
        if len(out) >= 120:
            break
    return out if len(out) >= 70 else ""


def closest_live_url(broken_path: str, live_urls: List[str], website_url: str) -> Tuple[Optional[str], float]:
    """The live page whose path is most like the broken one; None when nothing is close enough."""
    from difflib import SequenceMatcher

    def tokens(path: str) -> str:
        return " ".join(t for t in re.split(r"[/\-_.]+", path.lower()) if t and not t.isdigit() and t not in ("html", "php", "index"))

    target = tokens(broken_path)
    if not target:
        return None, 0.0
    home = (urlparse(website_url).path or "/").rstrip("/") or "/"
    best, best_score = None, 0.0
    for url in live_urls:
        path = urlparse(url).path or "/"
        if (path.rstrip("/") or "/") in (home, (broken_path.rstrip("/") or "/")):
            continue
        score = SequenceMatcher(None, target, tokens(path)).ratio()
        if score > best_score:
            best, best_score = url, score
    return (best, best_score) if best_score >= 0.6 else (None, best_score)


def requested_schema_type(text: str) -> Optional[str]:
    low = (text or "").lower()
    for t in _SCHEMA_TYPES:
        if t.lower() in low:
            return t
    if "faq" in low:
        return "FAQPage"
    if "breadcrumb" in low:
        return "BreadcrumbList"
    if "local business" in low:
        return "LocalBusiness"
    return None


_SITE_BRIEF_RULES = frozenset({
    "site_sitemap_non_200", "site_sitemap_noindex", "site_sitemap_canonicalised", "site_orphan_pages",
    "site_duplicate_content", "site_thin_content", "site_multiple_h1", "site_js_only_content", "site_render_failed",
})
_SITE_DEVELOPER_RULES = frozenset({
    "site_sitemap_non_200", "site_sitemap_noindex", "site_sitemap_canonicalised", "site_js_only_content", "site_render_failed",
})


class UniversalPatchEngine:
    """
    Universal Patch Engine that normalizes fixes across CMSs and repositories.
    """

    def generate_patches(
        self,
        findings: List[Finding],
        business_profile: Optional[BusinessProfile] = None,
        website_url: str = "https://example.com",
        commercial_evals: Optional[List[CommercialQueryEvaluation]] = None,
        pages: Optional[List[Any]] = None,
        resolved_entity: Optional[Any] = None,
        competitor_context: Optional[Dict[str, Any]] = None,
    ) -> List[RemediationPatch]:
        patches: List[RemediationPatch] = []
        pages_list = list(pages or [])
        # Per-run memory: a generated title / description / H1 must never repeat across pages, and
        # 404 redirects need the list of real pages to choose a destination from.
        self._seen_values: Dict[str, set] = {"title": set(), "description": set(), "h1": set()}
        self._pages = pages_list
        self._extra_patches: List[RemediationPatch] = []
        self._val_prop = "" if _is_unknown(getattr(business_profile, "value_proposition", "") if business_profile else "") \
            else str(business_profile.value_proposition)
        self._live_urls: List[str] = [
            str(getattr(p, "url", None) if not isinstance(p, dict) else p.get("url") or "")
            for p in pages_list
            if int((getattr(p, "status_code", None) if not isinstance(p, dict) else p.get("status_code")) or 200) < 400
        ]
        pages_by_url: Dict[str, Any] = {}
        for p in pages_list:
            u = getattr(p, "url", None) if not isinstance(p, dict) else p.get("url")
            if u:
                pages_by_url[str(u).rstrip("/")] = p
                pages_by_url[str(u)] = p

        # Collect verified sameAs social/authority links strictly from observed pages or resolved_entity
        observed_same_as: List[str] = []
        if resolved_entity and getattr(resolved_entity, "same_as", None):
            for s_url in resolved_entity.same_as:
                if s_url and str(s_url).strip() and str(s_url).strip() not in observed_same_as:
                    observed_same_as.append(str(s_url).strip())
        social_domains = ("linkedin.com", "twitter.com", "x.com", "instagram.com", "facebook.com", "youtube.com", "github.com", "wikidata.org", "wikipedia.org", "crunchbase.com")
        for p in pages_list:
            ext_links = (getattr(p, "external_links", None) if not isinstance(p, dict) else p.get("external_links")) or []
            for link in ext_links:
                l_str = str(link.get("url") if isinstance(link, dict) else link).strip()
                if l_str and any(sd in l_str.lower() for sd in social_domains) and l_str not in observed_same_as:
                    observed_same_as.append(l_str)

        self._same_as = list(observed_same_as)

        # --- Evidence-gate: resolve business profile fields ------------------
        raw_name = business_profile.business_name if business_profile else ""
        biz_name_unknown = _is_unknown(raw_name)
        biz_name = raw_name if not biz_name_unknown else ""

        raw_niche = business_profile.niche if business_profile else ""
        niche_unknown = _is_unknown(raw_niche)
        niche = raw_niche if not niche_unknown else ""

        raw_vp = business_profile.value_proposition if business_profile else ""
        vp_unknown = _is_unknown(raw_vp)
        val_prop = raw_vp if not vp_unknown else ""

        # Build a clear human-readable reason for blocked patches
        missing_fields: List[str] = []
        if biz_name_unknown:
            missing_fields.append("business_name")
        if niche_unknown:
            missing_fields.append("niche")
        if vp_unknown:
            missing_fields.append("value_proposition")
        profile_blocked = bool(missing_fields)
        profile_block_reason = (
            f"Patch blocked: business profile is incomplete. "
            f"Missing required fields: {', '.join(missing_fields)}. "
            "Complete the Business Profile in Settings before applying this patch."
            if profile_blocked else ""
        )

        # Safe display names for use in snippets even when partially unknown
        display_name = biz_name or "this company"
        display_niche = niche or "their industry"
        display_vp = val_prop or "their core services"

        addressed_finding_ids: set = set()

        # 1. Finding-derived patches ------------------------------------------
        for idx, finding in enumerate(findings):
            # Skip hypothesis / low-confidence findings — no auto-patch
            rubric = getattr(finding, "confidence_rubric", None)
            if rubric and getattr(rubric, "is_hypothesis", False):
                patches.append(
                    RemediationPatch(
                        patch_id=f"PATCH-SKIP-{idx+1:03d}",
                        finding_id=finding.finding_id,
                        title=f"[Hypothesis] {finding.title[:60]}",
                        category=finding.category,
                        risk_level=PatchRiskLevel.HUMAN_APPROVAL,
                        target_url=website_url,
                        target_file="—",
                        operation=PatchOperation.REPLACE,
                        before_snippet=None,
                        after_snippet="",
                        explanation=finding.recommendation or "",
                        confidence=float(getattr(finding, "confidence", 0.5)),
                        approval_status=PatchApprovalStatus.PENDING,
                        is_blocked=True,
                        blocked_reason=(
                            f"Patch blocked: finding '{finding.title}' has "
                            f"confidence level '{rubric.customer_label}' and "
                            "requires verification before a patch can be generated."
                        ),
                        required_evidence="Confirm this issue is present via a manual inspection or re-crawl.",
                    )
                )
                continue

            patch = self._patch_from_finding(
                finding=finding,
                biz_name=display_name,
                niche=display_niche,
                val_prop=display_vp,
                website_url=website_url,
                idx=idx + 1,
                profile_blocked=profile_blocked,
                profile_block_reason=profile_block_reason,
                pages_by_url=pages_by_url,
                default_page=pages_list[0] if pages_list else None,
            )
            if patch:
                patches.append(patch)
                addressed_finding_ids.add(finding.finding_id)
            if self._extra_patches:
                patches.extend(self._extra_patches)
                self._extra_patches = []

        # 2. Universal patches — gated by profile completeness ----------------

        # A. Organization JSON-LD (Level 1 - Safe Auto)
        if not any("organization" in p.title.lower() or ("schema" in p.title.lower() and "inject" in p.title.lower()) for p in patches):
            if profile_blocked:
                org_patch = RemediationPatch(
                    patch_id=f"PATCH-{len(patches)+1:03d}",
                    finding_id="F-SCHEMA-ORG",
                    title="Inject Schema.org Organization Graph",
                    category=Category.SCHEMA,
                    risk_level=PatchRiskLevel.SAFE_AUTO,
                    target_url=website_url,
                    target_file="index.html (<head>) or app/layout.tsx",
                    operation=PatchOperation.UPDATE_JSONLD,
                    before_snippet="<!-- No structured Organization JSON-LD found in DOM -->",
                    after_snippet="",
                    explanation="Directly declares entity authority to search crawlers and AI search answer engines.",
                    confidence=0.98,
                    approval_status=PatchApprovalStatus.PENDING,
                    is_blocked=True,
                    blocked_reason=profile_block_reason,
                    required_evidence="Complete Business Profile: business_name, niche, value_proposition.",
                    metadata_payload={"schema_type": "Organization"},
                )
            else:
                org_schema: Dict[str, Any] = {
                    "@context": "https://schema.org",
                    "@type": "Organization",
                    "@id": f"{website_url.rstrip('/')}/#organization",
                    "name": biz_name,
                    "url": website_url,
                    "description": val_prop[:200] if val_prop else "",
                }
                if observed_same_as:
                    org_schema["sameAs"] = observed_same_as
                org_patch = RemediationPatch(
                    patch_id=f"PATCH-{len(patches)+1:03d}",
                    finding_id="F-SCHEMA-ORG",
                    title="Inject Schema.org Organization Graph",
                    category=Category.SCHEMA,
                    risk_level=PatchRiskLevel.SAFE_AUTO,
                    target_url=website_url,
                    target_file="index.html (<head>) or app/layout.tsx",
                    operation=PatchOperation.UPDATE_JSONLD,
                    before_snippet="<!-- No structured Organization JSON-LD found in DOM -->",
                    after_snippet=f'<script type="application/ld+json">\n{json.dumps(org_schema, indent=2)}\n</script>',
                    explanation="Directly declares entity authority to search crawlers and AI search answer engines.",
                    confidence=0.98,
                    approval_status=PatchApprovalStatus.APPROVED,
                    metadata_payload={"schema_type": "Organization", "jsonld": org_schema},
                )
            patches.append(org_patch)

        # B. Meta & Canonical (Level 1 - Safe Auto)
        if not any("canonical" in p.title.lower() or "opengraph" in p.title.lower() for p in patches):
            if profile_blocked:
                meta_patch = RemediationPatch(
                    patch_id=f"PATCH-{len(patches)+1:03d}",
                    finding_id="F-META-CANONICAL",
                    title="Inject Canonical URL & OpenGraph Social Meta Tags",
                    category=Category.TECHNICAL_SEO,
                    risk_level=PatchRiskLevel.SAFE_AUTO,
                    target_url=website_url,
                    target_file="index.html (<head>)",
                    operation=PatchOperation.INSERT_HEAD,
                    before_snippet=None,
                    after_snippet="",
                    explanation="Enforces single canonical URL authority and standardizes link snippets across social & search.",
                    confidence=0.96,
                    approval_status=PatchApprovalStatus.PENDING,
                    is_blocked=True,
                    blocked_reason=profile_block_reason,
                    required_evidence="Complete Business Profile to generate accurate meta description.",
                )
            else:
                clean_desc = (
                    val_prop[:155]
                    if len(val_prop) >= 140
                    else f"{val_prop.strip('.')} — Discover solutions."
                ).strip()[:158]
                og_block = (
                    f'<link rel="canonical" href="{website_url}" />\n'
                    f'<meta name="description" content="{clean_desc}" />\n'
                    f'<meta property="og:title" content="{biz_name} — {niche}" />\n'
                    f'<meta property="og:description" content="{clean_desc}" />\n'
                    f'<meta property="og:url" content="{website_url}" />\n'
                    f'<meta name="twitter:card" content="summary_large_image" />'
                )
                meta_patch = RemediationPatch(
                    patch_id=f"PATCH-{len(patches)+1:03d}",
                    finding_id="F-META-CANONICAL",
                    title="Inject Canonical URL & OpenGraph Social Meta Tags",
                    category=Category.TECHNICAL_SEO,
                    risk_level=PatchRiskLevel.SAFE_AUTO,
                    target_url=website_url,
                    target_file="index.html (<head>)",
                    operation=PatchOperation.INSERT_HEAD,
                    before_snippet="<!-- Incomplete or unverified canonical & OpenGraph headers -->",
                    after_snippet=og_block,
                    explanation="Enforces single canonical URL authority and standardizes link snippets across social & search.",
                    confidence=0.96,
                    approval_status=PatchApprovalStatus.APPROVED,
                    metadata_payload={"canonical": website_url, "meta_desc": clean_desc},
                )
            patches.append(meta_patch)

        # C. AI Search Directives robots.txt (Level 1 - Safe Auto)
        if not any("robots" in p.title.lower() for p in patches):
            robots_txt = (
                "User-agent: *\n"
                "Allow: /\n\n"
                "# Explicit permissions for AI Research & Search Crawlers\n"
                "User-agent: GPTBot\n"
                "Allow: /\n\n"
                "User-agent: PerplexityBot\n"
                "Allow: /\n\n"
                "User-agent: ClaudeBot\n"
                "Allow: /\n\n"
                "User-agent: Google-Extended\n"
                "Allow: /\n\n"
                f"Sitemap: {website_url.rstrip('/')}/sitemap.xml\n"
            )
            patches.append(
                RemediationPatch(
                    patch_id=f"PATCH-{len(patches)+1:03d}",
                    finding_id="F-ROBOTS-AI",
                    title="Allow AI Search Engine Crawlers in robots.txt",
                    category=Category.AI_SEARCH,
                    risk_level=PatchRiskLevel.SAFE_AUTO,
                    target_url=f"{website_url.rstrip('/')}/robots.txt",
                    target_file="public/robots.txt",
                    operation=PatchOperation.APPEND_ROBOTS,
                    before_snippet="# Default or restrictive robots.txt",
                    after_snippet=robots_txt,
                    explanation="Ensures Perplexity, ChatGPT, and Claude crawlers are explicitly welcomed for real-time citation.",
                    confidence=0.99,
                    approval_status=PatchApprovalStatus.APPROVED,
                    metadata_payload={"file": "robots.txt", "content": robots_txt},
                )
            )

        # D. Editorial Hero Headline (Level 2 - Human Approval)
        # Blocked unless we have biz_name AND val_prop
        hero_blocked = biz_name_unknown or vp_unknown
        hero_block_reason = (
            f"Patch blocked: cannot write a specific hero headline without a verified "
            f"business_name and value_proposition. Missing: {', '.join(f for f in missing_fields if f in ('business_name', 'value_proposition'))}."
            if hero_blocked else ""
        )
        hero_fix = None
        if not hero_blocked:
            from types import SimpleNamespace
            from app.remediation import cro_copy

            hero_fix = cro_copy.build(
                SimpleNamespace(title="hero value proposition", description="", recommendation="", rule_id="", evidence=[]),
                pages_by_url.get(website_url.rstrip("/")) or (pages_list[0] if pages_list else None), pages_list,
                brand=biz_name, value_prop=val_prop, is_home=True,
            )
            if hero_fix["block"]:
                hero_blocked, hero_block_reason = True, hero_fix["block"]
        patches.append(
            RemediationPatch(
                patch_id=f"PATCH-{len(patches)+1:03d}",
                finding_id="F-COPY-HERO",
                title=f"Editorial Hero Headline & Value Proposition{f' for {biz_name}' if not biz_name_unknown else ''}",
                category=Category.UX_CONVERSION,
                risk_level=PatchRiskLevel.HUMAN_APPROVAL,
                target_url=website_url,
                target_file="src/components/Hero.tsx or index.html (hero section)",
                operation=PatchOperation.REPLACE,
                # Placed under the homepage's real H1, found in its source, so a connector can apply it.
                before_snippet=hero_fix["before"] if hero_fix and not hero_blocked else None,
                after_snippet=hero_fix["after"] if hero_fix and not hero_blocked else "",
                explanation="States the verified value proposition directly under the homepage H1, above the fold.",
                confidence=0.85 if not hero_blocked else 0.0,
                approval_status=PatchApprovalStatus.PENDING,
                is_blocked=hero_blocked,
                blocked_reason=hero_block_reason or None,
                required_evidence=(
                    "Complete Business Profile (business_name, value_proposition) before applying."
                    if hero_blocked and not hero_fix else (hero_block_reason or None)
                ),
                metadata_payload={"profile_complete": not profile_blocked, "cro_fix": "value_prop"},
            )
        )

        # E. Next.js Metadata (Level 3 - Developer Required)
        # Only when the crawl shows a Next.js site; other stacks must not get this patch.
        _is_next = any(
            "/_next/" in str(getattr(p, "raw_html", None) or "") or "__NEXT_DATA__" in str(getattr(p, "raw_html", None) or "")
            for p in pages_list
        )
        if _is_next:
            patches.append(
                RemediationPatch(
                    patch_id=f"PATCH-{len(patches)+1:03d}",
                    finding_id="F-DEV-NEXTJS",
                    title="Next.js App Router Root Metadata & Dynamic OpenGraph",
                    category=Category.TECHNICAL_SEO,
                    risk_level=PatchRiskLevel.DEVELOPER_REQUIRED,
                    target_url=website_url,
                    target_file="src/app/layout.tsx",
                    operation=PatchOperation.UPDATE_FILE,
                    before_snippet="// export const metadata: Metadata = { title: 'Create Next App' }",
                    after_snippet=self._generate_nextjs_metadata_code(
                        display_name, display_niche, display_vp, website_url
                    ),
                    explanation="Implements type-safe Next.js metadata API to handle SSR meta tags and prevent client-side hydration drops.",
                    confidence=0.94,
                    approval_status=PatchApprovalStatus.PENDING,
                    metadata_payload={"framework": "Next.js", "target_path": "src/app/layout.tsx"},
                )
            )

        # F. Security Headers (Level 3 - Developer Required)
        patches.append(
            RemediationPatch(
                patch_id=f"PATCH-{len(patches)+1:03d}",
                finding_id="F-DEV-SECURITY-HEADERS",
                title="Strict Enterprise Security & Cache-Control Headers",
                category=Category.TECHNICAL_SEO,
                risk_level=PatchRiskLevel.DEVELOPER_REQUIRED,
                target_url=website_url,
                target_file="next.config.js or nginx.conf",
                operation=PatchOperation.UPDATE_FILE,
                before_snippet="// missing security headers in server response",
                after_snippet=(
                    "// Security Headers Configuration\n"
                    "const securityHeaders = [\n"
                    "  { key: 'X-Content-Type-Options', value: 'nosniff' },\n"
                    "  { key: 'X-Frame-Options', value: 'DENY' },\n"
                    "  { key: 'X-XSS-Protection', value: '1; mode=block' },\n"
                    "  { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },\n"
                    "  { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=()' }\n"
                    "];"
                ),
                explanation="Hardens website against clickjacking, MIME-sniffing, and satisfies Enterprise security audit requirements.",
                confidence=0.95,
                approval_status=PatchApprovalStatus.PENDING,
                metadata_payload={"headers_count": 5},
            )
        )

        return patches

    # -------------------------------------------------------------------------
    # Per-finding patch generator
    # -------------------------------------------------------------------------

    def _claim(self, kind: str, value: str) -> bool:
        """Reserve a generated value for one page; False when another page already got it."""
        seen = getattr(self, "_seen_values", None)
        if seen is None:
            self._seen_values = seen = {"title": set(), "description": set(), "h1": set()}
        key = re.sub(r"\s+", " ", value or "").strip().lower()
        if not key or key in seen[kind]:
            return False
        seen[kind].add(key)
        return True

    def _patch_from_finding(
        self,
        finding: Finding,
        biz_name: str,
        niche: str,
        val_prop: str,
        website_url: str,
        idx: int,
        profile_blocked: bool = False,
        profile_block_reason: str = "",
        pages_by_url: Optional[Dict[str, Any]] = None,
        default_page: Optional[Any] = None,
    ) -> Optional[RemediationPatch]:
        cat = finding.category
        title_lower = finding.title.lower()
        desc_lower = (finding.description or getattr(finding, "finding", "") or "").lower()
        rule_id = getattr(finding, "rule_id", "") or ""

        # Extract target URL from finding evidence or affected_urls if available
        ev_url = website_url
        ev_snippet = None
        if getattr(finding, "affected_urls", None):
            for u in finding.affected_urls:
                if u and "://" in str(u):
                    ev_url = str(u)
                    break
        if finding.evidence and len(finding.evidence) > 0:
            for ev in finding.evidence:
                if ev.url and "://" in ev.url:
                    ev_url = ev.url
                    break
            ev_snippet = finding.evidence[0].snippet or finding.evidence[0].value

        matched_page = None
        if pages_by_url:
            matched_page = pages_by_url.get(ev_url) or pages_by_url.get(ev_url.rstrip("/"))
        if matched_page is None and ev_url.rstrip("/") == str(website_url).rstrip("/"):
            # Only the homepage may use the default page; another page must not borrow its title or H1.
            matched_page = default_page

        observed_title = getattr(matched_page, "title", None) if matched_page else None
        observed_meta = getattr(matched_page, "meta_description", None) if matched_page else None
        observed_h1s = (getattr(matched_page, "h1", None) or []) if matched_page else []
        observed_h1 = observed_h1s[0] if observed_h1s else None

        from urllib.parse import urlparse
        p_path = urlparse(ev_url).path if "://" in ev_url else ev_url
        if not p_path.startswith("/"):
            p_path = "/" + p_path
        page_target_file = f"{p_path} (<head> section)" if p_path and p_path != "/" else "index.html (<head> section)"

        is_home = (p_path.rstrip("/") or "/") == ((urlparse(website_url).path or "/").rstrip("/") or "/")
        common_kw = dict(
            patch_id=f"PATCH-{idx:03d}",
            finding_id=finding.finding_id,
            target_url=ev_url,
        )

        # 0. Site-wide defects whose fix is a site setting, not page markup (sitemap entries, internal
        # links, merging duplicate pages): a brief for the owner, never a canonical or meta patch guessed
        # from words in the finding title.
        if rule_id in _SITE_BRIEF_RULES:
            examples = list(getattr(finding, "affected_urls", None) or [])[:10]
            return RemediationPatch(
                **common_kw,
                title=f"Site-wide: {finding.title.replace('Site-wide: ', '')[:60]}",
                category=finding.category,
                risk_level=PatchRiskLevel.DEVELOPER_REQUIRED if rule_id in _SITE_DEVELOPER_RULES else PatchRiskLevel.HUMAN_APPROVAL,
                target_file=("sitemap.xml" if "sitemap" in rule_id else "rendering (SSR / pre-render)"
                             if rule_id in ("site_js_only_content", "site_render_failed") else "site content / navigation"),
                operation=PatchOperation.UPDATE_FILE,
                before_snippet=None,
                after_snippet="",
                explanation=f"{finding.recommendation or ''} Affected pages include: {', '.join(examples)}".strip(),
                confidence=0.0,
                approval_status=PatchApprovalStatus.PENDING,
                is_blocked=True,
                blocked_reason="This is fixed in the site's sitemap, rendering setup, navigation or content plan, not by a markup "
                               "change on one page.",
                metadata_payload={"finding_ref": finding.finding_id, "brief": True, "affected_urls": examples, "source": "deep_crawl"},
            )

        # 1. Canonical tag finding
        if "canonical" in title_lower or "canonical" in rule_id.lower():
            clean_origin = f"{urlparse(website_url).scheme or 'https'}://{urlparse(website_url).netloc.lower() or 'example.com'}"
            canonical_target = f"{clean_origin}{p_path if p_path != '/' else ''}"
            return RemediationPatch(
                **common_kw,
                title=f"Canonical Directive: {finding.title[:50]}",
                category=Category.TECHNICAL_SEO,
                risk_level=PatchRiskLevel.SAFE_AUTO,
                target_file=page_target_file,
                operation=PatchOperation.INSERT_HEAD,
                before_snippet=str(ev_snippet) if ev_snippet else f"<!-- Missing or non-canonical tag on {p_path} -->",
                after_snippet=f'<link rel="canonical" href="{canonical_target}" />',
                explanation=finding.recommendation or f"Declares authoritative self-referencing canonical URL for '{canonical_target}'.",
                confidence=0.98,
                approval_status=PatchApprovalStatus.APPROVED,
                metadata_payload={"finding_ref": finding.finding_id, "canonical_url": canonical_target, "url_path": p_path},
            )

        # 2. Meta description finding: written from this page's own copy, never a site-wide template.
        if "meta_desc" in rule_id.lower() or "meta description" in title_lower:
            meta_copy = page_meta_description(matched_page)
            if not meta_copy and is_home and biz_name and val_prop:
                meta_copy = _fit(f"{biz_name}: {val_prop.rstrip('.')}.", 155)
            block = None
            if not meta_copy:
                block = "No usable copy on this page to summarise. Write a 120–155 character description of what this page offers."
            elif not self._claim("description", meta_copy):
                block = "The generated description would duplicate another page's. Write one specific to this page."
            before_meta = (
                f'<meta name="description" content="{observed_meta}">'
                if observed_meta
                else (str(ev_snippet) if ev_snippet else f"<!-- Missing meta description tag on {p_path} -->")
            )
            return RemediationPatch(
                **common_kw,
                title=f"Meta Description: {finding.title[:50]}",
                category=Category.ON_PAGE_SEO,
                risk_level=PatchRiskLevel.HUMAN_APPROVAL,
                target_file=page_target_file,
                operation=PatchOperation.REPLACE if observed_meta else PatchOperation.INSERT_HEAD,
                before_snippet=before_meta if observed_meta else None,
                after_snippet=f'<meta name="description" content="{html_lib.escape(meta_copy or "", quote=True)}">' if not block else "",
                explanation=finding.recommendation or f"A {len(meta_copy or '')}-character description drawn from the copy on {p_path}.",
                confidence=0.85 if not block else 0.0,
                approval_status=PatchApprovalStatus.PENDING,
                is_blocked=bool(block),
                blocked_reason=block,
                metadata_payload={"finding_ref": finding.finding_id, "meta_length": len(meta_copy or ""), "url_path": p_path,
                                  "seo_field": "description", "source": "page_copy"},
            )

        # 3. Document Title tag finding: the page's own topic (its H1) plus the brand, cut at a word.
        if "title" in rule_id.lower() or ("title" in title_lower and "pixel" not in title_lower and "h1" not in title_lower):
            opt_title = page_title(matched_page, biz_name)
            if not opt_title and is_home and biz_name:
                opt_title = _fit(f"{biz_name} — {niche}" if niche else biz_name, 60)
            block = None
            if not opt_title:
                block = "This page has no clear topic (no H1 or usable title) to build a title from. Write a title naming what this page offers."
            elif not self._claim("title", opt_title):
                block = "The generated title would duplicate another page's title. Write one specific to this page."
            before_title = (
                f"<title>{observed_title}</title>"
                if observed_title
                else (str(ev_snippet) if ev_snippet else None)
            )
            return RemediationPatch(
                **common_kw,
                title=f"Title Tag Fix: {finding.title[:50]}",
                category=Category.ON_PAGE_SEO,
                risk_level=PatchRiskLevel.HUMAN_APPROVAL,
                target_file=page_target_file,
                operation=PatchOperation.REPLACE if before_title else PatchOperation.INSERT_HEAD,
                before_snippet=before_title,
                after_snippet=f"<title>{html_lib.escape(opt_title or '')}</title>" if not block else "",
                explanation=finding.recommendation or f"Title built from this page's own topic ({len(opt_title or '')} characters).",
                confidence=0.85 if not block else 0.0,
                approval_status=PatchApprovalStatus.PENDING,
                is_blocked=bool(block),
                blocked_reason=block,
                metadata_payload={"finding_ref": finding.finding_id, "title_length": len(opt_title or ""), "url_path": p_path,
                                  "seo_field": "title", "source": "page_h1"},
            )

        # 4. Heading / H1 finding: name this page's topic. The same H1 on every page is a new defect.
        if "h1" in rule_id.lower() or "h1" in title_lower or "heading" in title_lower:
            headline = page_h1(matched_page, biz_name)
            if not headline and is_home and biz_name and niche:
                headline = f"{biz_name} — {niche}"
            block = None
            if not headline:
                block = "No page-specific topic found to use as the H1. Write one heading that names what this page is about."
            elif not self._claim("h1", headline):
                block = "The generated H1 would duplicate another page's. Write one specific to this page."
            before_h1 = f"<h1>{observed_h1}</h1>" if observed_h1 else (str(ev_snippet) if ev_snippet else None)
            return RemediationPatch(
                **common_kw,
                title=f"Heading Fix: {finding.title[:50]}",
                category=Category.ON_PAGE_SEO,
                risk_level=PatchRiskLevel.HUMAN_APPROVAL,
                target_file=f"{p_path} (main > h1)" if p_path != "/" else "src/components/Hero.tsx or index.html",
                operation=PatchOperation.REPLACE if before_h1 else PatchOperation.INSERT_BODY,
                before_snippet=before_h1,
                after_snippet=f"<h1>{html_lib.escape(headline or '')}</h1>" if not block else "",
                explanation=finding.recommendation or f"A single top-level heading naming the topic of {p_path}.",
                confidence=0.8 if not block else 0.0,
                approval_status=PatchApprovalStatus.PENDING,
                is_blocked=bool(block),
                blocked_reason=block,
                metadata_payload={"finding_ref": finding.finding_id, "url_path": p_path, "source": "page_title"},
            )

        # 5. Broken URL: redirect to the closest real page. Sending every 404 to the homepage is treated
        # by Google as a soft 404 and wastes the link equity the redirect was meant to keep.
        if "status" in rule_id.lower() or "4xx" in title_lower or "broken link" in title_lower or "5xx" in title_lower:
            is_server_error = "5xx" in title_lower or "500" in desc_lower
            destination, score = closest_live_url(p_path, self._live_urls, website_url)
            block = None
            if is_server_error:
                block = "This URL returns a server error: fix the error on the server; a redirect would hide it."
            elif not destination:
                block = ("No equivalent live page was found. Redirect it to the page that replaced it, "
                         "or return 410 Gone if the content was removed on purpose.")
            dest_path = urlparse(destination).path or "/" if destination else ""
            redirect_snippet = (
                f"// next.config.js\n"
                f"module.exports = {{\n"
                f"  async redirects() {{\n"
                f"    return [\n"
                f"      {{ source: '{p_path}', destination: '{dest_path}', permanent: true }}\n"
                f"    ];\n"
                f"  }}\n"
                f"}};\n\n"
                f"# Nginx (nginx.conf)\n"
                f"location = {p_path} {{ return 301 {dest_path}; }}"
            ) if not block else ""
            return RemediationPatch(
                **common_kw,
                title=f"301 Redirect: {finding.title[:50]}",
                category=Category.TECHNICAL_SEO,
                risk_level=PatchRiskLevel.DEVELOPER_REQUIRED,
                target_file="next.config.js or nginx.conf",
                operation=PatchOperation.UPDATE_FILE,
                before_snippet="// Server returns HTTP 404 / 500 error",
                after_snippet=redirect_snippet,
                explanation=finding.recommendation or (
                    f"Permanently redirect '{p_path}' to its closest live equivalent '{dest_path}' (path similarity {score:.2f})."
                    if destination else "Choose a redirect destination or return 410."
                ),
                confidence=round(min(0.9, 0.5 + score / 2), 2) if not block else 0.0,
                approval_status=PatchApprovalStatus.PENDING,
                is_blocked=bool(block),
                blocked_reason=block,
                metadata_payload={"finding_ref": finding.finding_id, "broken_path": p_path,
                                  "redirect_destination": dest_path or None, "path_similarity": round(score, 2)},
            )

        # 6. Schema finding: a generic WebSite block does not fix a missing Product, FAQ or Article schema.
        if cat == Category.SCHEMA or "schema" in title_lower or "json-ld" in desc_lower:
            wanted = requested_schema_type(f"{finding.title} {finding.description or ''} {finding.recommendation or ''}")
            schema_sample: Optional[Dict[str, Any]] = None
            block = None
            if wanted in (None, "WebSite"):
                schema_sample = {"@context": "https://schema.org", "@type": "WebSite", "name": biz_name, "url": website_url}
            elif wanted == "Organization":
                schema_sample = {"@context": "https://schema.org", "@type": "Organization", "name": biz_name, "url": website_url}
                if getattr(self, "_same_as", None):
                    schema_sample["sameAs"] = list(self._same_as)
            else:
                from app.remediation import schema_builder

                schema_sample, why = schema_builder.build(
                    wanted, matched_page, brand=biz_name, website_url=website_url,
                    live_urls=getattr(self, "_live_urls", []),
                )
                if schema_sample is None:
                    block = f"{wanted}: {why}" if why else (f"This page needs {wanted} structured data built from facts the page does not "
                                    f"show in a machine-readable way; add them, then regenerate.")
            if not block and _is_unknown(biz_name):
                block = "Complete business_name in Business Profile."
            return RemediationPatch(
                **common_kw,
                title=f"Resolve Schema Issue: {finding.title[:50]}",
                category=Category.SCHEMA,
                # Organization / WebSite facts come from the verified business profile: safe to apply.
                # Page-derived markup restates page facts, so a person confirms it first.
                risk_level=(PatchRiskLevel.SAFE_AUTO if not block and wanted in (None, "WebSite", "Organization")
                            else PatchRiskLevel.HUMAN_APPROVAL),
                target_file="index.html (<head> section)",
                operation=PatchOperation.UPDATE_JSONLD,
                before_snippet=None,
                after_snippet=(
                    f'<script type="application/ld+json">\n{json.dumps(schema_sample, indent=2)}\n</script>'
                    if not block and schema_sample else ""
                ),
                explanation=finding.recommendation or f"Adds {wanted or 'WebSite'} structured data.",
                confidence=0.9 if not block else 0.0,
                approval_status=(PatchApprovalStatus.APPROVED if not block and wanted in (None, "WebSite", "Organization")
                                 else PatchApprovalStatus.PENDING),
                is_blocked=bool(block),
                blocked_reason=block,
                required_evidence=block,
                metadata_payload={"finding_ref": finding.finding_id, "schema_type": wanted or "WebSite"},
            )

        # 7. UX / Copywriting / conversion: one concrete change built from this page's own markup and copy
        # (a renamed button, a labelled field, the site's own guarantee next to the CTA), or a blocked brief
        # naming the missing fact. Never the same value-proposition paragraph on every page.
        if cat in (Category.CONTENT, Category.UX_CONVERSION):
            from app.remediation import cro_copy

            fix = cro_copy.build(
                finding, matched_page, getattr(self, "_pages", []) or [], brand=biz_name,
                value_prop=getattr(self, "_val_prop", ""), is_home=is_home, live_urls=getattr(self, "_live_urls", []),
            )
            block = fix["block"]
            risk = PatchRiskLevel(fix["risk"]) if not block else (
                PatchRiskLevel.DEVELOPER_REQUIRED if fix["risk"] == "DEVELOPER_REQUIRED" else PatchRiskLevel.HUMAN_APPROVAL)
            meta = {"finding_ref": finding.finding_id, "url_path": p_path, **fix["metadata"]}
            patch = RemediationPatch(
                **common_kw,
                title=fix["title"][:120],
                category=cat,
                risk_level=risk,
                target_file=f"{p_path} (page markup)" if p_path != "/" else "index.html (page markup)",
                operation=PatchOperation(fix["operation"]),
                before_snippet=fix["before"],
                after_snippet=fix["after"] if not block else "",
                explanation=(fix["explanation"] or finding.recommendation or "").strip(),
                confidence=fix["confidence"] if not block else 0.0,
                approval_status=(PatchApprovalStatus.APPROVED if risk == PatchRiskLevel.SAFE_AUTO and not block
                                 else PatchApprovalStatus.PENDING),
                is_blocked=bool(block),
                blocked_reason=block,
                required_evidence=block,
                metadata_payload=meta,
            )
            # The same kind of defect on other elements of the page: one patch each, so every change is
            # applied and read back on its own (a connector replaces one exact snippet at a time).
            for n, extra in enumerate((fix["metadata"].get("changes") or [])[1:], start=2):
                if extra.get("before") and extra.get("after") and not block:
                    x_risk = PatchRiskLevel(extra.get("risk") or risk.value)
                    self._extra_patches.append(patch.model_copy(update={
                        "risk_level": x_risk,
                        "approval_status": (PatchApprovalStatus.APPROVED if x_risk == PatchRiskLevel.SAFE_AUTO
                                            else PatchApprovalStatus.PENDING),
                        "patch_id": f"{patch.patch_id}-{n}",
                        "title": f"{fix['title'].split(':')[0]}: {extra.get('field', '')} {extra.get('changes', '')}".strip()[:120],
                        "before_snippet": extra["before"], "after_snippet": extra["after"],
                        "metadata_payload": {**meta, "changes": None, "change_of": patch.patch_id},
                    }))
            return patch

        return None

    # -------------------------------------------------------------------------
    # Next.js code generator
    # -------------------------------------------------------------------------

    def _generate_nextjs_metadata_code(
        self, biz_name: str, niche: str, val_prop: str, url: str
    ) -> str:
        clean_desc = val_prop[:155].replace('"', '\\"')
        return f"""import type {{ Metadata }} from 'next';

export const metadata: Metadata = {{
  title: '{biz_name} — {niche}',
  description: '{clean_desc}',
  metadataBase: new URL('{url}'),
  alternates: {{
    canonical: '/',
  }},
  openGraph: {{
    title: '{biz_name} — {niche}',
    description: '{clean_desc}',
    url: '{url}',
    siteName: '{biz_name}',
    locale: 'en_US',
    type: 'website',
  }},
  robots: {{
    index: true,
    follow: true,
    googleBot: {{
      index: true,
      follow: true,
      'max-video-preview': -1,
      'max-image-preview': 'large',
      'max-snippet': -1,
    }},
  }},
}};
"""


patch_engine = UniversalPatchEngine()
