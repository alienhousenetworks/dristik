"""
Dristik AI 4-Layer GEO: Causal Citation Gap Engine & Actionable Remediation (Layers 3 & 4).

Layer 3: Causal Citation Intelligence
Analyzes observed citations across live AI search engine benchmark responses:
Competitor Citation -> Source URL -> Root Authority Domain Type -> Missing Target Evidence.

Layer 4: Evidence-Bound Citation Gap Engine
Generates copy, JSON-LD, and /llms.txt suggestions ONLY from grounded BusinessProfile
and crawled PageEvidence facts with attached evidence IDs. Any unsupported commercial,
pricing, trial, SLA, certification, or technical claim remains in structured internal
NOT_IN_EVIDENCE state and is never published as a suggestion about the business.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Literal, Optional, Sequence
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from app.domain.models import BusinessProfile, PageEvidence
from app.evidence.models import EvidenceRef

logger = logging.getLogger(__name__)


class AuthorityCategory(str, Enum):
    PEER_REVIEW = "peer_review"
    TECH_MEDIA = "tech_media"
    COMMUNITY_DISCUSSION = "community_discussion"
    OFFICIAL_STANDARD = "official_standard"
    VENDOR_SELF_HOSTED = "vendor_self_hosted"
    GENERAL_WEB = "general_web"


ClaimEvidenceState = Literal["SUPPORTED", "NOT_IN_EVIDENCE"]


PEER_REVIEW_DOMAINS = {
    "g2.com", "capterra.com", "trustradius.com", "gartner.com",
    "softwareadvice.com", "getapp.com", "trustpilot.com", "peerspot.com",
    "sourceforge.net", "slashdot.org", "producthunt.com",
}

TECH_MEDIA_DOMAINS = {
    "techcrunch.com", "venturebeat.com", "forbes.com", "wired.com",
    "arstechnica.com", "bloomberg.com", "zdnet.com", "theverge.com",
    "reuters.com", "wsj.com", "infoworld.com", "thenewstack.io",
}

COMMUNITY_DISCUSSION_DOMAINS = {
    "reddit.com", "news.ycombinator.com", "github.com", "stackoverflow.com",
    "quora.com", "discord.com", "medium.com", "dev.to", "substack.com",
}

OFFICIAL_STANDARD_DOMAINS = {
    "wikipedia.org", "nist.gov", "iso.org", "w3.org", "rfc-editor.org",
    "python.org", "apache.org", "linuxfoundation.org", "schema.org",
}

# Patterns for commercial/security/technical claims that MUST be explicitly backed by evidence
_PRICE_CLAIM_RE = re.compile(
    r"(?:[\$€£¥₹]\s*\d+(?:[.,]\d+)?(?:\s*/\s*(?:month|mo|year|yr))?|\b\d+\s*/\s*(?:month|mo|year|yr)\b)",
    re.IGNORECASE,
)
_TRIAL_OR_GUARANTEE_RE = re.compile(
    r"\b(?:\d+[- ]?day\s+(?:free\s+)?(?:trial|guarantee|money[- ]back)|99\.\d+%\s*(?:uptime|sla|availability)|measurable\s+roi\s+within\s+\d+\s+days)\b",
    re.IGNORECASE,
)
_CERT_OR_CRYPTO_RE = re.compile(
    r"\b(?:soc\s*2(?:\s*type\s*ii?)?|iso\s*27001|gdpr|hipaa|pci\s*dss|tls\s*1\.[23]|aes[- ]?256)\b",
    re.IGNORECASE,
)
_TECH_CAPABILITY_RE = re.compile(
    r"\b(?:rest\s+api|graphql\s+api|rest\s+and\s+graphql\s+api|webhooks?|python\s+sdk|typescript\s+sdk|openapi|swagger)\b",
    re.IGNORECASE,
)


def clean_domain(domain_or_url: str) -> str:
    """Extracts a clean lowercase domain from a URL or raw string."""
    if not domain_or_url:
        return ""
    val = domain_or_url.strip().lower()
    if "://" in val:
        parsed = urlparse(val)
        val = parsed.netloc or parsed.path
    val = val.split("/")[0].split(":")[0]
    if val.startswith("www."):
        val = val[4:]
    return val


def classify_authority_domain(
    domain_or_url: str,
    target_domain: str = "",
    competitor_domains: Optional[List[str]] = None,
) -> AuthorityCategory:
    """Classifies a domain or citation URL into an authority category. Fails closed to GENERAL_WEB."""
    dom = clean_domain(domain_or_url)
    if not dom:
        return AuthorityCategory.GENERAL_WEB

    target_clean = clean_domain(target_domain)
    comps_clean = {clean_domain(c) for c in (competitor_domains or []) if c}

    if dom == target_clean or (target_clean and target_clean in dom):
        return AuthorityCategory.VENDOR_SELF_HOSTED
    for comp in comps_clean:
        if dom == comp or (comp and comp in dom):
            return AuthorityCategory.VENDOR_SELF_HOSTED

    for p in PEER_REVIEW_DOMAINS:
        if dom == p or dom.endswith("." + p):
            return AuthorityCategory.PEER_REVIEW

    for tm in TECH_MEDIA_DOMAINS:
        if dom == tm or dom.endswith("." + tm):
            return AuthorityCategory.TECH_MEDIA

    for cd in COMMUNITY_DISCUSSION_DOMAINS:
        if dom == cd or dom.endswith("." + cd):
            return AuthorityCategory.COMMUNITY_DISCUSSION

    for osd in OFFICIAL_STANDARD_DOMAINS:
        if dom == osd or dom.endswith("." + osd):
            return AuthorityCategory.OFFICIAL_STANDARD

    if dom.endswith(".gov") or dom.endswith(".edu"):
        return AuthorityCategory.OFFICIAL_STANDARD

    # Shared source lists (AI-visibility source intelligence) for domains not listed above.
    from app.source_intel.domains import known_category

    known = known_category(dom)
    if known and known[1] == "known_domain_list":
        return {"EDITORIAL": AuthorityCategory.TECH_MEDIA, "UGC": AuthorityCategory.COMMUNITY_DISCUSSION,
                "REFERENCE": AuthorityCategory.OFFICIAL_STANDARD}.get(known[0], AuthorityCategory.GENERAL_WEB)
    return AuthorityCategory.GENERAL_WEB


class CitationSourceProfile(BaseModel):
    domain: str
    category: AuthorityCategory
    citation_count: int = 1
    is_third_party_independent: bool = True
    sample_urls: List[str] = Field(default_factory=list)


class GroundedStatement(BaseModel):
    """Factual statement bound to concrete evidence IDs or explicitly marked NOT_IN_EVIDENCE."""

    claim_type: str
    statement: Optional[str] = None
    evidence_ids: List[str] = Field(default_factory=list)
    status: ClaimEvidenceState = "NOT_IN_EVIDENCE"
    source_urls: List[str] = Field(default_factory=list)


class CompetitorCitationGap(BaseModel):
    gap_id: str
    query: str
    category: str  # e.g., "identity", "pricing", "comparative", "features", "enterprise_trust"
    competitor_cited: str
    competitor_sources: List[str] = Field(default_factory=list)
    competitor_authority_categories: List[str] = Field(default_factory=list)
    target_status: str  # "OMITTED", "SELF_HOSTED_ONLY", "OUTRANKED"
    root_cause_explanation: str
    evidence_ids: List[str] = Field(default_factory=list)
    grounded_statements: List[GroundedStatement] = Field(default_factory=list)
    unsupported_claim_categories: List[str] = Field(default_factory=list)
    actionable_copy_snippet: Optional[str] = None
    actionable_schema_patch: Optional[Dict[str, Any]] = None
    actionable_llms_txt_entry: Optional[str] = None
    third_party_acquisition_actions: List[str] = Field(default_factory=list)
    evidence_ref: Optional[EvidenceRef] = None


class CausalCitationGapReport(BaseModel):
    target_domain: str
    brand_name: str
    status: str = "AVAILABLE"
    competitors_analyzed: List[str] = Field(default_factory=list)
    total_queries_evaluated: int = 0
    citation_gap_count: int = 0
    target_citation_rate_pct: float = 0.0
    competitor_citation_rate_pct: float = 0.0
    authority_distribution: Dict[str, int] = Field(default_factory=dict)
    primary_bottleneck: str
    gaps: List[CompetitorCitationGap] = Field(default_factory=list)
    summary_remediations: List[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    evidence_hash: str


def _page_evidence_id(page: PageEvidence, suffix: str) -> str:
    base = f"{page.url or ''}|{suffix}"
    digest = hashlib.sha256(base.encode("utf-8")).hexdigest()[:10]
    return f"ev_geo_{suffix}_{digest}"


class GeoCitationGapEngine:
    """
    Engine for causal citation gap discovery and strictly evidence-bound remediation.
    Never fabricates commercial, pricing, trial, certification, SLA, or API claims.
    """

    def _extract_grounded_business_facts(
        self,
        *,
        brand_name: str,
        target_domain: str,
        business_profile: Optional[BusinessProfile],
        pages: Sequence[PageEvidence],
        evidence_records: Optional[Sequence[Any]] = None,
    ) -> Dict[str, GroundedStatement]:
        """Extract verified business facts with explicit evidence IDs; missing facts stay NOT_IN_EVIDENCE."""
        facts: Dict[str, GroundedStatement] = {}

        # Collect any caller-supplied evidence IDs mapped by URL for attribution
        supplied_ev_by_url: Dict[str, List[str]] = {}
        for rec in (evidence_records or []):
            eid = (
                rec.get("evidence_id") or rec.get("id")
                if isinstance(rec, dict)
                else getattr(rec, "evidence_id", None) or getattr(rec, "id", None)
            )
            url = (
                rec.get("url")
                if isinstance(rec, dict)
                else getattr(rec, "url", None)
            )
            if eid:
                supplied_ev_by_url.setdefault(str(url or ""), []).append(str(eid))

        def _ev_id_for_page(page: PageEvidence, suffix: str) -> str:
            if page.url and supplied_ev_by_url.get(page.url):
                return supplied_ev_by_url[page.url][0]
            return _page_evidence_id(page, suffix)

        # 1. Identity & Products/Services from BusinessProfile (only if evidence-backed) + crawled pages
        profile_backed = (
            business_profile is not None
            and str(getattr(business_profile, "evidence_status", "") or "").lower() not in ("", "insufficient_evidence")
        )
        identity_parts: List[str] = []
        identity_ev_ids: List[str] = []
        identity_urls: List[str] = []

        if profile_backed and business_profile is not None:
            bp_ev_id = f"ev_profile_{hashlib.sha256(f'{target_domain}|profile'.encode()).hexdigest()[:10]}"
            industry = (business_profile.industry or business_profile.niche or "").strip()
            offerings = [
                str(x).strip()
                for x in (list(business_profile.products or []) + list(business_profile.services or []))
                if str(x).strip()
            ][:5]
            if industry:
                identity_parts.append(f"{brand_name} operates in {industry}")
            if offerings:
                identity_parts.append(f"documented offerings include {', '.join(offerings)}")
            if business_profile.value_proposition:
                vp = business_profile.value_proposition.strip()
                if not self._contains_unsupported_claims(vp, allowed_corpus=" ".join((p.body_text or "") for p in pages)):
                    identity_parts.append(vp)
            if identity_parts:
                identity_ev_ids.append(bp_ev_id)

        # Also harvest directly observed page titles/H1s as page-level identity evidence
        for p in pages[:3]:
            h1_text = " ".join(p.h1 or []).strip()
            title_text = (p.title or "").strip()
            if not identity_parts and (h1_text or title_text):
                observed_desc = h1_text or title_text
                identity_parts.append(f"{brand_name} ({target_domain}): {observed_desc}")
            if p.url and (h1_text or title_text):
                identity_ev_ids.append(_ev_id_for_page(p, "identity"))
                identity_urls.append(p.url)

        if identity_parts and identity_ev_ids:
            facts["identity"] = GroundedStatement(
                claim_type="identity",
                statement=". ".join(p.rstrip(".") for p in identity_parts) + ".",
                evidence_ids=list(dict.fromkeys(identity_ev_ids)),
                status="SUPPORTED",
                source_urls=list(dict.fromkeys(identity_urls)),
            )
        else:
            facts["identity"] = GroundedStatement(claim_type="identity", status="NOT_IN_EVIDENCE")

        # 2. Pricing — ONLY exact observed pricing statements from crawled pages
        pricing_matches: List[str] = []
        pricing_ev_ids: List[str] = []
        pricing_urls: List[str] = []
        for p in pages:
            blob = " ".join([p.title or "", " ".join(p.h1 or []), " ".join(p.h2 or []), p.body_text or ""])
            found = _PRICE_CLAIM_RE.findall(blob)
            if found:
                pricing_matches.extend(dict.fromkeys(m.strip() for m in found))
                pricing_ev_ids.append(_ev_id_for_page(p, "pricing"))
                if p.url:
                    pricing_urls.append(p.url)
        if pricing_matches and pricing_ev_ids:
            unique_prices = list(dict.fromkeys(pricing_matches))[:4]
            facts["pricing"] = GroundedStatement(
                claim_type="pricing",
                statement=f"Observed public pricing references on {target_domain}: {', '.join(unique_prices)}.",
                evidence_ids=list(dict.fromkeys(pricing_ev_ids)),
                status="SUPPORTED",
                source_urls=list(dict.fromkeys(pricing_urls)),
            )
        else:
            facts["pricing"] = GroundedStatement(claim_type="pricing", status="NOT_IN_EVIDENCE")

        # 3. Compliance / Security — ONLY exact standards found in crawled pages
        cert_matches: List[str] = []
        cert_ev_ids: List[str] = []
        cert_urls: List[str] = []
        for p in pages:
            blob = p.body_text or ""
            found = _CERT_OR_CRYPTO_RE.findall(blob)
            if found:
                cert_matches.extend(m.strip() for m in found)
                cert_ev_ids.append(_ev_id_for_page(p, "compliance"))
                if p.url:
                    cert_urls.append(p.url)
        if cert_matches and cert_ev_ids:
            unique_certs = list(dict.fromkeys(c.upper() for c in cert_matches))[:5]
            facts["enterprise_trust"] = GroundedStatement(
                claim_type="enterprise_trust",
                statement=f"Observed security/compliance references on {target_domain}: {', '.join(unique_certs)}.",
                evidence_ids=list(dict.fromkeys(cert_ev_ids)),
                status="SUPPORTED",
                source_urls=list(dict.fromkeys(cert_urls)),
            )
        else:
            facts["enterprise_trust"] = GroundedStatement(claim_type="enterprise_trust", status="NOT_IN_EVIDENCE")

        # 4. Technical / API Capabilities — ONLY explicitly observed API/SDK/webhook references
        tech_matches: List[str] = []
        tech_ev_ids: List[str] = []
        tech_urls: List[str] = []
        for p in pages:
            blob = p.body_text or ""
            found = _TECH_CAPABILITY_RE.findall(blob)
            if found:
                tech_matches.extend(m.strip() for m in found)
                tech_ev_ids.append(_ev_id_for_page(p, "features"))
                if p.url:
                    tech_urls.append(p.url)
        if tech_matches and tech_ev_ids:
            unique_tech = list(dict.fromkeys(tech_matches))[:5]
            facts["features"] = GroundedStatement(
                claim_type="features",
                statement=f"Observed technical capabilities documented on {target_domain}: {', '.join(unique_tech)}.",
                evidence_ids=list(dict.fromkeys(tech_ev_ids)),
                status="SUPPORTED",
                source_urls=list(dict.fromkeys(tech_urls)),
            )
        else:
            facts["features"] = GroundedStatement(claim_type="features", status="NOT_IN_EVIDENCE")

        return facts

    def _contains_unsupported_claims(self, text: str, *, allowed_corpus: str) -> bool:
        """Deterministically reject prices, trials, guarantees, certifications, or APIs absent from evidence."""
        if not text:
            return False
        corpus_low = (allowed_corpus or "").lower()
        for pat in (_PRICE_CLAIM_RE, _TRIAL_OR_GUARANTEE_RE, _CERT_OR_CRYPTO_RE, _TECH_CAPABILITY_RE):
            for match in pat.findall(text):
                token = str(match).strip().lower()
                if token and token not in corpus_low:
                    return True
        return False

    def analyze_citation_gaps(
        self,
        target_domain: str,
        brand_name: Optional[str] = None,
        competitor_domains: Optional[List[str]] = None,
        pages: Optional[List[PageEvidence]] = None,
        benchmark_results: Optional[List[Any]] = None,
        business_profile: Optional[BusinessProfile] = None,
        evidence_records: Optional[List[Any]] = None,
    ) -> CausalCitationGapReport:
        clean_target = clean_domain(target_domain)
        profile_name = getattr(business_profile, "business_name", None) if business_profile else None
        brand = brand_name or profile_name or clean_target.split(".")[0].capitalize()
        comps = [clean_domain(c) for c in (competitor_domains or []) if clean_domain(c)]
        pages_list = pages or []

        authority_counts: Dict[str, int] = {cat.value: 0 for cat in AuthorityCategory}

        has_pricing = any(self._page_has_pricing(p) for p in pages_list)
        has_schema_org = any(self._page_has_org_schema(p) for p in pages_list)
        has_compliance = any(self._page_has_compliance_proof(p) for p in pages_list)
        grounded_facts = self._extract_grounded_business_facts(
            brand_name=brand,
            target_domain=clean_target,
            business_profile=business_profile,
            pages=pages_list,
            evidence_records=evidence_records,
        )
        allowed_corpus = " ".join(
            [
                (p.title or "") + " " + (p.body_text or "")
                for p in pages_list
            ]
        )

        gaps: List[CompetitorCitationGap] = []
        target_citations = 0
        comp_citations = 0
        total_queries = 0

        if benchmark_results:
            for item in benchmark_results:
                total_queries += 1
                q_text = getattr(item, "query_text", "") or getattr(item, "buyer_query", "") or str(item)
                was_target_cited = getattr(item, "was_first_party_cited", False) or getattr(item, "was_cited", False)
                explicit_comp = getattr(item, "competitor_cited_instead", None)
                sources = getattr(item, "source_domains", []) or getattr(item, "source_domains_used", [])
                category = getattr(item, "category", None) or "commercial"

                if was_target_cited:
                    target_citations += 1

                is_gap = (not was_target_cited) or bool(explicit_comp)
                if is_gap:
                    comp_citations += 1
                    comp_name = explicit_comp or (comps[0] if comps else "Unverified Competitor")
                    cats = []
                    for s in sources:
                        c_cat = classify_authority_domain(s, clean_target, comps)
                        cats.append(c_cat.value)
                        authority_counts[c_cat.value] += 1

                    gap = self._build_gap(
                        query=q_text,
                        category=str(category),
                        target_domain=clean_target,
                        brand_name=brand,
                        competitor_name=comp_name,
                        sources=list(sources or []),
                        authority_cats=cats or ([AuthorityCategory.GENERAL_WEB.value] if sources else []),
                        has_pricing=has_pricing,
                        has_schema=has_schema_org,
                        has_compliance=has_compliance,
                        grounded_facts=grounded_facts,
                        allowed_corpus=allowed_corpus,
                    )
                    gaps.append(gap)
        else:
            report_status = "NOT_EVALUATED"
            primary_bn = "Live AI citation benchmark not run for this domain. Citations require live engine evaluation."
            summary_remedies = [
                "Execute a live GEO benchmark to measure empirical AI answer engine citations and discover real gaps."
            ]

        if benchmark_results:
            has_real_sources = any(bool(g.competitor_sources) for g in gaps) or target_citations > 0 or bool(comps)
            report_status = "AVAILABLE" if has_real_sources else "NOT_EVALUATED"
            t_rate = round((target_citations / max(1, total_queries)) * 100, 1)
            c_rate = round((comp_citations / max(1, total_queries)) * 100, 1)
            primary_bn = "Absence of third-party verified directory profiles and missing structured JSON-LD entity graph."
            if not has_pricing:
                primary_bn = "Public pricing evidence not detected on crawled pages; verify whether pricing should be published."
            elif not has_schema_org:
                primary_bn = "Missing semantic Organization schema: AI engines cannot verify official brand identity or link external profiles."
            summary_remedies = (
                [f"Address {len(gaps)} empirical citation gap(s) using strictly verified business facts and third-party corroboration."]
                if gaps
                else ["No empirical citation gaps detected in evaluated benchmark queries."]
            )
        else:
            t_rate = 0.0
            c_rate = 0.0

        hash_payload = {
            "target_domain": clean_target,
            "total_queries": total_queries,
            "gaps_count": len(gaps),
            "primary_bottleneck": primary_bn,
            "gap_ids": [g.gap_id for g in gaps],
        }
        ev_hash = hashlib.sha256(json.dumps(hash_payload, sort_keys=True).encode("utf-8")).hexdigest()

        return CausalCitationGapReport(
            target_domain=clean_target,
            brand_name=brand,
            status=report_status,
            competitors_analyzed=comps,
            total_queries_evaluated=total_queries,
            citation_gap_count=len(gaps),
            target_citation_rate_pct=t_rate,
            competitor_citation_rate_pct=c_rate,
            authority_distribution=authority_counts,
            primary_bottleneck=primary_bn,
            gaps=gaps,
            summary_remediations=summary_remedies,
            evidence_hash=ev_hash,
        )

    def _build_gap(
        self,
        query: str,
        category: str,
        target_domain: str,
        brand_name: str,
        competitor_name: str,
        sources: List[str],
        authority_cats: List[str],
        has_pricing: bool,
        has_schema: bool,
        has_compliance: bool,
        grounded_facts: Optional[Dict[str, GroundedStatement]] = None,
        allowed_corpus: str = "",
        custom_reason: Optional[str] = None,
    ) -> CompetitorCitationGap:
        gap_id = f"gap_{category}_{hashlib.md5(query.encode()).hexdigest()[:8]}"
        facts = grounded_facts or {}

        if custom_reason:
            explanation = custom_reason
        elif AuthorityCategory.PEER_REVIEW.value in authority_cats:
            explanation = (
                f"AI Answer Engines cited {competitor_name} via independent peer review directories "
                f"({', '.join(sources)}). {brand_name} was not cited from those directories in the evaluated query."
            )
        else:
            src_disp = ", ".join(sources) if sources else "external web sources"
            explanation = (
                f"{competitor_name} was cited via external sources ({src_disp}) for this query while "
                f"{brand_name} was omitted."
            )

        # Select ONLY evidence-supported statements relevant to this gap category
        relevant_keys = [category] if category in ("pricing", "enterprise_trust", "features") else ["identity"]
        if "identity" not in relevant_keys:
            relevant_keys.append("identity")

        grounded_statements: List[GroundedStatement] = []
        unsupported_categories: List[str] = []
        supported_sentences: List[str] = []
        collected_ev_ids: List[str] = []

        for key in relevant_keys:
            stmt = facts.get(key) or GroundedStatement(claim_type=key, status="NOT_IN_EVIDENCE")
            if (
                stmt.status == "SUPPORTED"
                and stmt.statement
                and stmt.evidence_ids
                and not self._contains_unsupported_claims(stmt.statement, allowed_corpus=allowed_corpus)
            ):
                grounded_statements.append(stmt)
                supported_sentences.append(stmt.statement)
                collected_ev_ids.extend(stmt.evidence_ids)
            else:
                grounded_statements.append(GroundedStatement(claim_type=key, status="NOT_IN_EVIDENCE"))
                unsupported_categories.append(key)

        collected_ev_ids = list(dict.fromkeys(collected_ev_ids))

        # Only emit copy/schema/llms.txt suggestions when backed by SUPPORTED facts for the gap
        primary_stmt = facts.get(category) if category in ("pricing", "enterprise_trust", "features") else facts.get("identity")
        primary_supported = (
            primary_stmt is not None
            and primary_stmt.status == "SUPPORTED"
            and bool(primary_stmt.statement)
            and bool(primary_stmt.evidence_ids)
            and not self._contains_unsupported_claims(primary_stmt.statement or "", allowed_corpus=allowed_corpus)
        )

        copy_snippet: Optional[str] = None
        schema_patch: Optional[Dict[str, Any]] = None
        llms_txt_entry: Optional[str] = None

        if primary_supported and supported_sentences:
            candidate_copy = " ".join(supported_sentences)
            if not self._contains_unsupported_claims(candidate_copy, allowed_corpus=allowed_corpus):
                copy_snippet = candidate_copy
                schema_patch = {
                    "@context": "https://schema.org",
                    "@type": "Organization",
                    "name": brand_name,
                    "url": f"https://{target_domain}",
                    "description": copy_snippet[:150],
                }
                llms_txt_entry = (
                    f"# {brand_name} ({target_domain})\n"
                    f"> {copy_snippet}\n\n"
                    f"- Website: https://{target_domain}\n"
                    f"- Evidence IDs: {', '.join(collected_ev_ids)}\n"
                )

        # Third-party actions reference ONLY observed competitor source categories, never inventing products/SDKs
        acquisition_actions: List[str] = []
        if AuthorityCategory.PEER_REVIEW.value in authority_cats:
            acquisition_actions.append(
                f"Verify whether an official {brand_name} listing exists on cited review directories ({', '.join(sources[:3])})."
            )
        if AuthorityCategory.COMMUNITY_DISCUSSION.value in authority_cats:
            acquisition_actions.append(
                f"Publish factual, source-backed documentation addressing the buyer query on {target_domain} and relevant community channels."
            )
        if AuthorityCategory.TECH_MEDIA.value in authority_cats:
            acquisition_actions.append(
                f"Build verifiable third-party editorial coverage aligned with {brand_name}'s documented offerings."
            )

        gap_hash = hashlib.sha256(
            json.dumps(
                {
                    "gap_id": gap_id,
                    "query": query,
                    "competitor": competitor_name,
                    "sources": sources,
                    "evidence_ids": collected_ev_ids,
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()

        ev_ref = EvidenceRef(
            source_type="derived",
            source_id=gap_id,
            evidence_hash=gap_hash,
            methodology_version="dristik_v2.1",
            url=f"https://{target_domain}",
            selector="content",
            snippet=(copy_snippet[:180] if copy_snippet else explanation[:180]),
            parent_evidence_refs=collected_ev_ids,
            metadata={
                "category": category,
                "sources": sources,
                "competitor": competitor_name,
                "unsupported_claim_categories": unsupported_categories,
            },
        )

        return CompetitorCitationGap(
            gap_id=gap_id,
            query=query,
            category=category,
            competitor_cited=competitor_name,
            competitor_sources=sources,
            competitor_authority_categories=authority_cats,
            target_status="OMITTED",
            root_cause_explanation=explanation,
            evidence_ids=collected_ev_ids,
            grounded_statements=grounded_statements,
            unsupported_claim_categories=unsupported_categories,
            actionable_copy_snippet=copy_snippet,
            actionable_schema_patch=schema_patch,
            actionable_llms_txt_entry=llms_txt_entry,
            third_party_acquisition_actions=acquisition_actions,
            evidence_ref=ev_ref,
        )

    def _page_has_pricing(self, page: PageEvidence) -> bool:
        blob = " ".join([page.title or "", " ".join(page.h1 or []), " ".join(page.h2 or []), page.body_text or ""]).lower()
        return bool(re.search(r"(?:\$|€|£|₹)\s*\d+|\b\d+\s*/\s*(?:mo|month|year|yr)\b|\bpricing tiers\b", blob))

    def _page_has_org_schema(self, page: PageEvidence) -> bool:
        stypes = page.schema_types or []
        if any("organization" in s.lower() for s in stypes):
            return True
        for raw in (page.raw_schema or []):
            if isinstance(raw, dict) and "organization" in str(raw.get("@type", "")).lower():
                return True
        return False

    def _page_has_compliance_proof(self, page: PageEvidence) -> bool:
        blob = (page.body_text or "").lower()
        return any(term in blob for term in ("soc 2", "iso 27001", "gdpr", "hipaa", "pci dss"))

    def _page_has_api_docs(self, page: PageEvidence) -> bool:
        blob = (page.body_text or "").lower()
        return any(term in blob for term in ("api documentation", "rest api", "graphql api", "openapi", "swagger", "sdk"))


geo_citation_gap_engine = GeoCitationGapEngine()
