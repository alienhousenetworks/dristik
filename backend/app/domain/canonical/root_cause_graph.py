"""Cross-pillar Root-Cause Graph (Part 7.1 / Phase 8).

Collapses overlapping SEO, GEO, AEO, and CRO findings into canonical root-cause
nodes with directed dependencies, primary evidence, affected pillars/URLs,
remediation, verification procedure, business impact hypothesis, and optional
confirmed (empirically measured) impact.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import urlsplit

from app.domain.canonical.ownership import PILLARS, owner_pillar
from app.domain.canonical.publishable import finding_scope
from app.domain.canonical.states import evidence_ids_of


def _g(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _norm_path(url: str) -> str:
    if not url:
        return "/"
    p = urlsplit(str(url).strip().lower()).path or "/"
    return p.rstrip("/") or "/"


# Canonical root-cause taxonomy: (key, title, regex, remediation, verification, hypothesis)
_ROOT_CAUSE_PATTERNS: List[Tuple[str, str, re.Pattern, str, str, str]] = [
    (
        "crawl_indexation_block",
        "Crawlability and indexation access restrictions",
        re.compile(r"robots\.txt|noindex|x-robots|sitemap|canonical|redirect|404|5xx|ai crawler|gptbot|claudebot", re.I),
        "Unblock valid search and AI crawlers, align canonical tags, and publish an accurate XML sitemap.",
        "Re-crawl affected URLs and verify HTTP 200, indexable directives, and valid robots.txt/sitemap responses.",
        "Restoring crawl and index access is a prerequisite for search rankings, AI retrieval, and organic conversion.",
    ),
    (
        "content_architecture_headings",
        "Unclear website content architecture and heading hierarchy",
        re.compile(r"\bh1\b|heading|title tag|meta description|value prop|service description|unclear messaging|question.?answer|extractab", re.I),
        "Rewrite primary H1s, service descriptions, and question-answer sections with clear entity, offer, and buyer-intent hierarchy.",
        "Inspect rendered DOM headings (single clear H1, logical H2-H3 outline), verify answer-first passages, and re-run SEO/GEO/AEO/CRO checks.",
        "Clarifying page messaging and heading structure improves search intent match, AI answer extraction, accessibility, and visitor conversion.",
    ),
    (
        "schema_entity_grounding",
        "Incomplete structured data and entity grounding",
        re.compile(r"schema|json-ld|structured data|entity|sameas|organization|faqpage|llms(?:-full)?\.txt|knowledge graph", re.I),
        "Publish valid Organization, Service/Product, and FAQPage JSON-LD aligned with visible page copy and verified external profiles.",
        "Validate JSON-LD syntax and verify every schema claim matches visible page content and canonical entity facts.",
        "Consistent machine-readable entities improve rich-result eligibility and AI citation accuracy.",
    ),
    (
        "conversion_form_ux",
        "Conversion friction across forms, CTAs, and accessibility",
        re.compile(r"form|cta|call to action|checkout|cart|wcag|accessibility|contrast|mobile|viewport|trust|testimonial", re.I),
        "Ensure primary CTAs and lead forms are visible above the fold, keyboard-operable, WCAG 2.2 AA compliant, and supported by trust proof.",
        "Run headless browser form/CTA visibility and keyboard-operability tests plus automated axe-core checks across desktop and mobile.",
        "Reducing interaction and accessibility friction directly lowers visitor drop-off on commercial pages.",
    ),
    (
        "performance_rendering",
        "Page performance and client-side rendering latency",
        re.compile(r"ttfb|lcp|inp|cls|core web vitals|page speed|render|javascript|hydration|image|lazy", re.I),
        "Optimize server response time, eliminate render-blocking assets, and ensure critical content is present in initial HTML.",
        "Measure TTFB, LCP, INP, and CLS in lab/field telemetry and verify raw-vs-rendered HTML parity.",
        "Faster, server-rendered pages improve crawl efficiency, AI bot retrieval, and user engagement.",
    ),
    (
        "security_trust_headers",
        "Missing transport security and browser protection headers",
        re.compile(r"\bhsts\b|strict-transport|\bcsp\b|content-security-policy|security header|tls|ssl|https", re.I),
        "Deploy staged HSTS (max-age=31536000) and a site-specific Content-Security-Policy-Report-Only header.",
        "Inspect HTTP response headers on primary routes to confirm valid HSTS and CSP headers without broken resources.",
        "Hardened transport and browser policies protect visitor trust and prevent security-driven abandonment.",
    ),
]

# Directed dependency rules: upstream_category -> downstream categories that depend on it.
_DEPENDENCY_RULES: Dict[str, List[str]] = {
    "crawl_indexation_block": ["content_architecture_headings", "schema_entity_grounding", "performance_rendering"],
    "performance_rendering": ["conversion_form_ux"],
    "content_architecture_headings": ["schema_entity_grounding", "conversion_form_ux"],
}

_SEV_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}


@dataclass
class RootCauseNode:
    root_cause_id: str
    category: str
    title: str
    primary_evidence: List[str] = field(default_factory=list)
    related_findings: List[str] = field(default_factory=list)
    affected_pillars: List[str] = field(default_factory=list)
    affected_urls: List[str] = field(default_factory=list)
    dependency_graph: Dict[str, List[str]] = field(default_factory=lambda: {"blocks": [], "blocked_by": []})
    recommended_remediation: str = ""
    verification_procedure: str = ""
    business_impact_hypothesis: str = ""
    confirmed_impact: Optional[Dict[str, Any]] = None
    highest_severity: str = "MEDIUM"
    scope: str = "url"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "root_cause_id": self.root_cause_id,
            "category": self.category,
            "title": self.title,
            "primary_evidence": list(self.primary_evidence),
            "related_findings": list(self.related_findings),
            "affected_pillars": list(self.affected_pillars),
            "affected_urls": list(self.affected_urls),
            "dependency_graph": {
                "blocks": list(self.dependency_graph.get("blocks", [])),
                "blocked_by": list(self.dependency_graph.get("blocked_by", [])),
            },
            "recommended_remediation": self.recommended_remediation,
            "verification_procedure": self.verification_procedure,
            "business_impact_hypothesis": self.business_impact_hypothesis,
            "confirmed_impact": self.confirmed_impact,
            "highest_severity": self.highest_severity,
            "scope": self.scope,
        }


@dataclass
class RootCauseGraph:
    nodes: List[RootCauseNode] = field(default_factory=list)
    finding_to_root_cause: Dict[str, str] = field(default_factory=dict)

    def get(self, root_cause_id: str) -> Optional[RootCauseNode]:
        for n in self.nodes:
            if n.root_cause_id == root_cause_id:
                return n
        return None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "root_causes": [n.to_dict() for n in self.nodes],
            "finding_to_root_cause": dict(self.finding_to_root_cause),
            "total_root_causes": len(self.nodes),
            "cross_pillar_count": sum(1 for n in self.nodes if len(n.affected_pillars) >= 2),
        }


def _classify_root_cause(finding: Any) -> Tuple[str, str, str, str, str]:
    text = " ".join(
        str(_g(finding, k, "") or "")
        for k in ("title", "category", "subcategory", "rule_id", "description", "recommendation")
    )
    for cat, title, rx, rem, ver, hyp in _ROOT_CAUSE_PATTERNS:
        if rx.search(text):
            return cat, title, rem, ver, hyp
    pillar = str(_g(finding, "owner") or _g(finding, "pillar") or owner_pillar(finding) or "SEO").upper()
    return (
        f"general_{pillar.lower()}",
        f"General {pillar} quality defects",
        str(_g(finding, "recommendation") or f"Resolve the underlying {pillar} defects identified in the audit."),
        f"Re-run the {pillar} diagnostic checks and confirm all related findings pass.",
        f"Resolving these {pillar} defects removes friction in {pillar} performance.",
    )


def _extract_urls(finding: Any) -> List[str]:
    scope = str(_g(finding, "scope") or finding_scope(finding) or "url").lower()
    if scope == "site":
        return []
    urls: List[str] = []
    raw_urls = _g(finding, "affected_urls") or []
    if isinstance(raw_urls, str):
        raw_urls = [raw_urls]
    for u in raw_urls:
        if u and str(u).strip():
            urls.append(_norm_path(str(u)))
    single = _g(finding, "url")
    if single and str(single).strip():
        p = _norm_path(str(single))
        if p not in urls:
            urls.append(p)
    return urls


def _extract_pillars(finding: Any) -> Set[str]:
    pillars: Set[str] = set()
    owner = str(_g(finding, "owner") or _g(finding, "pillar") or "").upper()
    if owner in PILLARS:
        pillars.add(owner)
    else:
        inferred = owner_pillar(finding)
        if inferred in PILLARS:
            pillars.add(inferred)
    linked = _g(finding, "linked") or _g(finding, "linked_pillars") or ()
    for lp in linked:
        s = str(lp).upper()
        if s in PILLARS:
            pillars.add(s)
    return pillars or {"SEO"}


def build_root_cause_graph(findings: Sequence[Any]) -> RootCauseGraph:
    """Build a deterministic, acyclic cross-pillar RootCauseGraph from publishable findings."""
    buckets: Dict[str, List[Tuple[Any, Tuple[str, str, str, str, str]]]] = {}
    for f in findings:
        meta = _classify_root_cause(f)
        buckets.setdefault(meta[0], []).append((f, meta))

    # Sort deterministically: cross-pillar & highest severity first, then category name.
    def _bucket_sort_key(item: Tuple[str, List[Tuple[Any, Tuple[str, str, str, str, str]]]]) -> Tuple[int, int, int, str]:
        cat, rows = item
        pillars: Set[str] = set()
        best_sev = 4
        for f, _ in rows:
            pillars.update(_extract_pillars(f))
            sev = str(getattr(_g(f, "severity", "MEDIUM"), "value", _g(f, "severity", "MEDIUM")) or "MEDIUM").upper()
            best_sev = min(best_sev, _SEV_ORDER.get(sev, 2))
        return (-len(pillars), best_sev, -len(rows), cat)

    nodes: List[RootCauseNode] = []
    cat_to_rcid: Dict[str, str] = {}
    finding_to_rc: Dict[str, str] = {}

    for idx, (cat, rows) in enumerate(sorted(buckets.items(), key=_bucket_sort_key), start=1):
        rc_id = f"RC-{idx:03d}"
        cat_to_rcid[cat] = rc_id
        _, title, rem, ver, hyp = rows[0][1]

        ev_ids: List[str] = []
        ev_seen: Set[str] = set()
        fids: List[str] = []
        pillars: Set[str] = set()
        urls: List[str] = []
        url_seen: Set[str] = set()
        best_sev_rank = 4
        best_sev = "MEDIUM"
        scopes: Set[str] = set()

        for f, _ in rows:
            fid = str(_g(f, "finding_id") or _g(f, "display_id") or _g(f, "id") or f"F-{len(fids)+1}")
            if fid not in fids:
                fids.append(fid)
            finding_to_rc[fid] = rc_id
            pillars.update(_extract_pillars(f))
            sc = str(_g(f, "scope") or finding_scope(f) or "url").lower()
            scopes.add(sc)
            for u in _extract_urls(f):
                if u not in url_seen:
                    url_seen.add(u)
                    urls.append(u)
            for eid in sorted(evidence_ids_of(f)):
                if eid not in ev_seen:
                    ev_seen.add(eid)
                    ev_ids.append(eid)
            sev = str(getattr(_g(f, "severity", "MEDIUM"), "value", _g(f, "severity", "MEDIUM")) or "MEDIUM").upper()
            rank = _SEV_ORDER.get(sev, 2)
            if rank < best_sev_rank:
                best_sev_rank = rank
                best_sev = sev

        ordered_pillars = [p for p in PILLARS if p in pillars]
        node_scope = "site" if scopes == {"site"} else ("template" if "template" in scopes else "url")
        nodes.append(
            RootCauseNode(
                root_cause_id=rc_id,
                category=cat,
                title=title,
                primary_evidence=ev_ids[:10],
                related_findings=fids,
                affected_pillars=ordered_pillars,
                affected_urls=urls,
                dependency_graph={"blocks": [], "blocked_by": []},
                recommended_remediation=rem,
                verification_procedure=ver,
                business_impact_hypothesis=hyp,
                confirmed_impact=None,
                highest_severity=best_sev,
                scope=node_scope,
            )
        )

    # Wire directed acyclic dependencies
    node_by_id = {n.root_cause_id: n for n in nodes}
    for upstream_cat, downstream_cats in _DEPENDENCY_RULES.items():
        up_id = cat_to_rcid.get(upstream_cat)
        if not up_id:
            continue
        for down_cat in downstream_cats:
            down_id = cat_to_rcid.get(down_cat)
            if down_id and down_id != up_id:
                if down_id not in node_by_id[up_id].dependency_graph["blocks"]:
                    node_by_id[up_id].dependency_graph["blocks"].append(down_id)
                if up_id not in node_by_id[down_id].dependency_graph["blocked_by"]:
                    node_by_id[down_id].dependency_graph["blocked_by"].append(up_id)

    return RootCauseGraph(nodes=nodes, finding_to_root_cause=finding_to_rc)
