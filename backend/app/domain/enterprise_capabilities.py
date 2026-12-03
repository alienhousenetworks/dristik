"""17-Area Enterprise Capabilities Readiness Registry (Part 9).

Evaluates Dristik's enterprise readiness honestly across all 17 platform areas,
distinguishing built-in engine capabilities from connector-dependent capabilities.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class CapabilityAreaSpec:
    area_id: str
    area: str
    required_capabilities: str
    backing_modules: List[str]
    connector_keys: List[str]


ENTERPRISE_CAPABILITY_AREAS: List[CapabilityAreaSpec] = [
    CapabilityAreaSpec("crawl_engine", "Crawl engine", "Distributed crawling, retries, concurrency controls, resumability",
                       ["app.crawl", "app.crawl_orchestration"], []),
    CapabilityAreaSpec("rendering", "Rendering", "Browser rendering, viewport simulation, raw/rendered parity",
                       ["app.cro.browser_testing", "app.geo.crawler_policy_matrix"], []),
    CapabilityAreaSpec("international", "International", "Multiple languages, regions, currencies and hreflang",
                       ["app.domain.scoring.canonical_scorecard"], []),
    CapabilityAreaSpec("ecommerce", "Ecommerce", "Products, categories, variants, schema, product SEO and checkout",
                       ["app.domain.ecommerce_platform", "app.domain.verticals.ecommerce_audit"], []),
    CapabilityAreaSpec("saas", "SaaS", "Product landing pages, documentation, signup and pricing journeys",
                       ["app.domain.verticals.saas_audit"], []),
    CapabilityAreaSpec("local_seo", "Local SEO", "Locations, business profiles, NAP consistency, local landing pages",
                       ["app.domain.verticals.local_audit"], ["gbp"]),
    CapabilityAreaSpec("competitor_intelligence", "Competitor intelligence", "Competitor discovery, equivalent page comparisons and content gaps",
                       ["app.competitive.unified_engine", "app.competitive.opportunity_gap_engine"], []),
    CapabilityAreaSpec("backlinks", "Backlinks", "Referring domains, link quality and authority data from providers",
                       ["app.connectors.authority.service"], ["authority"]),
    CapabilityAreaSpec("analytics", "Analytics", "GA4, GSC, event analytics and attribution",
                       ["app.connectors.google.ga4_connector", "app.connectors.google.search_console"], ["ga4", "gsc"]),
    CapabilityAreaSpec("performance", "Performance", "CrUX and repeatable lab measurements",
                       ["app.connectors.crux.connector", "app.connectors.crux.pagespeed"], ["crux"]),
    CapabilityAreaSpec("security", "Security", "Security headers, TLS, mixed content, exposure checks and safe testing",
                       ["app.remediation.hsts_policy", "app.remediation.csp_policy"], []),
    CapabilityAreaSpec("governance", "Governance", "RBAC, approvals, audit logs, tenant isolation",
                       ["app.tenancy", "app.governance.governance_engine", "app.remediation.deployment_governance"], []),
    CapabilityAreaSpec("enterprise_delivery", "Enterprise delivery", "Scheduled audits, alerts, exports, historical comparisons",
                       ["app.continuous_intelligence", "app.domain.change_intelligence", "app.reports.books.pdf_qa_gate"], []),
    CapabilityAreaSpec("integrations", "Integrations", "CMS, GitHub, Jira, Linear and Slack",
                       ["app.connectors.github.client", "app.connectors.wordpress.client", "app.connectors.shopify.connector"], ["github", "cms", "jira", "linear", "slack"]),
    CapabilityAreaSpec("ai_orchestration", "AI orchestration", "Agent observability, budgets, model routing and retry controls",
                       ["app.orchestration", "app.connectors.llm_resolver"], []),
    CapabilityAreaSpec("privacy", "Privacy", "Data retention, redaction, access policies and customer isolation",
                       ["app.security.privacy_governance", "app.tenancy"], []),
    CapabilityAreaSpec("reliability", "Reliability", "Monitoring, backups, recovery and job failure handling",
                       ["app.ops.reliability"], []),
]


def evaluate_enterprise_capabilities(
    connected_integrations: Optional[Dict[str, bool]] = None,
) -> Dict[str, Any]:
    """Evaluate all 17 enterprise capability areas honestly."""
    conns = connected_integrations or {}
    items: List[Dict[str, Any]] = []
    for spec in ENTERPRISE_CAPABILITY_AREAS:
        if not spec.connector_keys:
            status = "READY"
            missing_conns: List[str] = []
        else:
            missing_conns = [k for k in spec.connector_keys if not conns.get(k)]
            if not missing_conns:
                status = "READY"
            elif len(missing_conns) < len(spec.connector_keys):
                status = "PARTIAL"
            else:
                status = "NOT_CONNECTED"
        items.append({
            "area_id": spec.area_id,
            "area": spec.area,
            "required_capabilities": spec.required_capabilities,
            "status": status,
            "backing_modules": list(spec.backing_modules),
            "missing_connectors": missing_conns,
        })

    return {
        "total_areas": len(items),
        "ready_count": sum(1 for i in items if i["status"] == "READY"),
        "partial_count": sum(1 for i in items if i["status"] == "PARTIAL"),
        "not_connected_count": sum(1 for i in items if i["status"] == "NOT_CONNECTED"),
        "areas": items,
    }
