"""9.2 SaaS-Specific Audit Vertical (15 dedicated checks)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

from app.domain.verticals.models import (
    VerticalAuditReport,
    VerticalCheckResult,
    VerticalProfile,
    VerticalSelection,
)


def _g(o: Any, k: str, d: Any = None) -> Any:
    return o.get(k, d) if isinstance(o, dict) else getattr(o, k, d)


def _text(p: Any) -> str:
    return " ".join(str(_g(p, k, "") or "") for k in ("title", "h1", "meta_description", "text", "html")).lower()


def run_saas_audit(
    pages: Sequence[Any],
    *,
    selection: Optional[VerticalSelection] = None,
) -> VerticalAuditReport:
    """Execute all 15 SaaS-specific checks against crawled pages."""
    sel = selection or VerticalSelection(VerticalProfile.SAAS, VerticalProfile.SAAS)
    urls = [str(_g(p, "url", "") or "").lower() for p in pages]
    all_text = " ".join(_text(p) for p in pages)
    home = pages[0] if pages else None
    home_h1 = str(_g(home, "h1", "") or "") if home else ""

    checks: List[VerticalCheckResult] = []

    def _add(cid: str, name: str, ok: bool, sev: str, ev_ok: str, ev_fail: str, rec: str):
        checks.append(VerticalCheckResult(cid, name, "PASS" if ok else "FAIL", sev, ev_ok if ok else ev_fail, [], rec))

    _add("saas_product_positioning", "Product positioning", len(home_h1.split()) >= 4, "HIGH",
         f"Homepage H1 establishes positioning: '{home_h1[:80]}'.", "Homepage H1 is missing or too vague.",
         "State product category, core outcome, and differentiation in the homepage H1 and subhead.")
    _add("saas_icp_buyer_clarity", "ICP and buyer clarity",
         any(k in all_text for k in ("for teams", "for enterprise", "for developers", "for marketers", "for agencies", "built for")),
         "HIGH", "Explicit ICP / buyer role language detected.", "No explicit ICP or buyer persona language detected.",
         "Name target buyer roles, company sizes, and workflows above the fold.")
    _add("saas_feature_use_case_pages", "Feature and use-case pages",
         any(re.search(r"/(?:features|solutions|use-cases|platform|product)\b", u) for u in urls), "HIGH",
         "Dedicated feature/use-case routes discovered.", "No dedicated feature or use-case pages found.",
         "Publish dedicated pages for each core capability and buyer use case.")
    _add("saas_pricing_completeness", "Pricing page completeness",
         any("/pricing" in u or "/plans" in u for u in urls) and any(k in all_text for k in ("/mo", "per month", "annual", "enterprise", "free")),
         "CRITICAL", "Pricing page with plan structure detected.", "Pricing page missing or lacks transparent tier details.",
         "Publish clear tiers, billing cadence, feature comparison, and plan CTAs.")
    _add("saas_demo_trial_pathways", "Demo and trial pathways",
         any(k in all_text for k in ("book a demo", "request a demo", "start free trial", "try for free", "get started")),
         "CRITICAL", "Demo/trial CTA pathways present.", "No clear demo or free-trial CTA detected.",
         "Provide prominent Demo and Free Trial CTAs in the header and hero.")
    _add("saas_docs_discoverability", "Documentation discoverability",
         any(re.search(r"/(?:docs|documentation|developers|api|guides)\b", u) for u in urls) or "documentation" in all_text,
         "HIGH", "Documentation routes/links discovered.", "Documentation is not easily discoverable.",
         "Link developer/product documentation from primary navigation and footer.")
    _add("saas_integration_pages", "Integration pages",
         any("/integration" in u for u in urls) or "integrations" in all_text, "MEDIUM",
         "Integration ecosystem content detected.", "No dedicated integration pages found.",
         "Publish integration landing pages for key ecosystem tools buyers rely on.")
    _add("saas_trust_compliance_claims", "Trust and compliance claims",
         any(k in all_text for k in ("soc 2", "soc2", "iso 27001", "gdpr", "hipaa", "trust center", "security")),
         "HIGH", "Security/compliance trust signals present.", "No security or compliance disclosures found.",
         "Surface verifiable security/compliance posture (SOC 2, GDPR, Trust Center) with evidence.")
    _add("saas_customer_proof", "Customer proof",
         any(k in all_text for k in ("case study", "case studies", "testimonial", "trusted by", "customers")),
         "HIGH", "Customer proof / case studies detected.", "No customer proof or case studies found.",
         "Add named customer logos, quantified case studies, and role-attributed quotes.")
    _add("saas_plg_conversion", "Product-led conversion",
         any(k in all_text for k in ("sign up free", "free trial", "interactive demo", "sandbox", "self-serve")),
         "MEDIUM", "Self-serve / PLG conversion pathway detected.", "No self-serve or interactive product entry detected.",
         "Offer a low-friction free trial, sandbox, or interactive product tour.")
    _add("saas_signup_onboarding_flows", "Signup and onboarding flows",
         any(re.search(r"/(?:signup|sign-up|register|start|trial)\b", u) for u in urls) or "sign up" in all_text,
         "HIGH", "Signup/onboarding route detected.", "No signup/onboarding flow discovered.",
         "Keep signup minimal (work email + SSO) with guided first-value onboarding.")
    _add("saas_lead_qualification", "Lead qualification",
         any(k in all_text for k in ("work email", "company size", "contact sales", "talk to sales")),
         "MEDIUM", "Enterprise lead-qualification signals present.", "No enterprise sales qualification path detected.",
         "Include lightweight lead qualification (company size / use case) on enterprise demo forms.")
    _add("saas_comparison_pages", "Comparison pages",
         any(re.search(r"/(?:compare|vs-|alternatives)\b", u) for u in urls), "MEDIUM",
         "Comparison / alternative pages discovered.", "No 'vs.' or alternative comparison pages found.",
         "Create factual comparison pages answering high-intent buyer evaluation queries.")
    _add("saas_competitive_positioning", "Competitive positioning",
         any(k in all_text for k in ("unlike", "compared to", "alternative to", "why choose")),
         "MEDIUM", "Explicit competitive positioning language found.", "No differentiated competitive positioning detected.",
         "Articulate concrete architectural or workflow advantages over legacy alternatives.")
    _add("saas_support_discoverability", "Customer support discoverability",
         any(re.search(r"/(?:support|help|status|contact)\b", u) for u in urls) or "help center" in all_text,
         "MEDIUM", "Support/help pathways discoverable.", "Customer support/help center not clearly linked.",
         "Expose Help Center, system status, and support contact links in navigation/footer.")

    return VerticalAuditReport(profile=VerticalProfile.SAAS, selection=sel, checks=checks)
