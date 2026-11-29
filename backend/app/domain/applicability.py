"""Central Rule Applicability Resolver & Canonical Page-Type Classifier.

Every business-specific rule declares:
- Applicable business models (default Yes)
- Conditional business models (applicable only when supporting page evidence exists)
- Excluded business models (default No)
- Applicable page types
- Required evidence signals
- Exclusion conditions
- Explicit reason for applicability and reason for exclusion
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Literal, Optional, Sequence, Set, Tuple
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

from app.domain.business_model import BusinessModelClassification, CanonicalBusinessModel


class RuleApplicabilitySpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    rule_key: str
    applicable_business_models: Tuple[CanonicalBusinessModel, ...]
    conditional_business_models: Tuple[CanonicalBusinessModel, ...] = ()
    excluded_business_models: Tuple[CanonicalBusinessModel, ...] = ()
    applicable_page_types: Tuple[str, ...] = ()
    required_evidence: Tuple[str, ...] = ()
    exclusion_conditions: Tuple[str, ...] = ()
    applicability_reason: str
    exclusion_reason: str


class ApplicabilityDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    rule_key: str
    applicable: bool
    mode: Literal["applicable", "conditional_matched", "excluded"]
    reason: str
    matched_evidence: List[str] = Field(default_factory=list)


RULE_APPLICABILITY_REGISTRY: Dict[str, RuleApplicabilitySpec] = {
    "product_schema": RuleApplicabilitySpec(
        rule_key="product_schema",
        applicable_business_models=(
            CanonicalBusinessModel.ECOMMERCE_D2C,
            CanonicalBusinessModel.MARKETPLACE,
        ),
        conditional_business_models=(
            CanonicalBusinessModel.B2B_SAAS,
            CanonicalBusinessModel.LOCAL_BUSINESS,
            CanonicalBusinessModel.EDUCATION,
            CanonicalBusinessModel.SUBSCRIPTION,
            CanonicalBusinessModel.UNKNOWN_MIXED,
        ),
        excluded_business_models=(
            CanonicalBusinessModel.PUBLISHER_MEDIA,
        ),
        applicable_page_types=("product", "catalog"),
        required_evidence=("product_page_url", "product_schema", "cart_checkout_ui"),
        exclusion_conditions=("no_product_pages_or_offers_observed",),
        applicability_reason="Product and Offer structured data applies to purchasable product pages.",
        exclusion_reason="Product schema does not apply when no purchasable product pages or offers are observed.",
    ),
    "pricing_plans": RuleApplicabilitySpec(
        rule_key="pricing_plans",
        applicable_business_models=(
            CanonicalBusinessModel.B2B_SAAS,
            CanonicalBusinessModel.SUBSCRIPTION,
            CanonicalBusinessModel.EDUCATION,
        ),
        conditional_business_models=(
            CanonicalBusinessModel.ECOMMERCE_D2C,
            CanonicalBusinessModel.LOCAL_BUSINESS,
            CanonicalBusinessModel.PROFESSIONAL_SERVICES,
            CanonicalBusinessModel.LEAD_GENERATION,
            CanonicalBusinessModel.BOOKING_APPOINTMENT,
            CanonicalBusinessModel.FINANCIAL_SERVICES,
            CanonicalBusinessModel.UNKNOWN_MIXED,
        ),
        excluded_business_models=(),
        applicable_page_types=("pricing", "product", "course"),
        required_evidence=("saas_pricing_plans", "recurring_billing", "pricing_page"),
        exclusion_conditions=("no_plan_or_pricing_structure_observed",),
        applicability_reason="Pricing and plan clarity rules apply to plan/tier-based businesses or observed pricing pages.",
        exclusion_reason="Subscription/plan pricing rules do not apply without observed plan or pricing evidence.",
    ),
    "appointment_booking": RuleApplicabilitySpec(
        rule_key="appointment_booking",
        applicable_business_models=(
            CanonicalBusinessModel.LOCAL_BUSINESS,
            CanonicalBusinessModel.BOOKING_APPOINTMENT,
        ),
        conditional_business_models=(
            CanonicalBusinessModel.ECOMMERCE_D2C,
            CanonicalBusinessModel.B2B_SAAS,
            CanonicalBusinessModel.EDUCATION,
            CanonicalBusinessModel.PROFESSIONAL_SERVICES,
            CanonicalBusinessModel.FINANCIAL_SERVICES,
            CanonicalBusinessModel.UNKNOWN_MIXED,
        ),
        excluded_business_models=(
            CanonicalBusinessModel.PUBLISHER_MEDIA,
        ),
        applicable_page_types=("booking", "local_location", "contact"),
        required_evidence=("booking_ui", "booking_schema"),
        exclusion_conditions=("no_booking_or_appointment_workflow_observed",),
        applicability_reason="Appointment/reservation checks apply to local/booking businesses or pages with booking flows.",
        exclusion_reason="Appointment booking checks are excluded when the business does not offer scheduled bookings.",
    ),
    "cart_checkout": RuleApplicabilitySpec(
        rule_key="cart_checkout",
        applicable_business_models=(
            CanonicalBusinessModel.ECOMMERCE_D2C,
            CanonicalBusinessModel.MARKETPLACE,
        ),
        conditional_business_models=(
            CanonicalBusinessModel.SUBSCRIPTION,
            CanonicalBusinessModel.EDUCATION,
            CanonicalBusinessModel.BOOKING_APPOINTMENT,
            CanonicalBusinessModel.UNKNOWN_MIXED,
        ),
        excluded_business_models=(
            CanonicalBusinessModel.B2B_SAAS,
            CanonicalBusinessModel.LOCAL_BUSINESS,
            CanonicalBusinessModel.PROFESSIONAL_SERVICES,
            CanonicalBusinessModel.LEAD_GENERATION,
            CanonicalBusinessModel.PUBLISHER_MEDIA,
            CanonicalBusinessModel.FINANCIAL_SERVICES,
        ),
        applicable_page_types=("cart", "checkout", "product"),
        required_evidence=("cart_or_checkout_path", "cart_checkout_ui"),
        exclusion_conditions=("no_cart_or_checkout_observed",),
        applicability_reason="Cart and checkout checks apply to transactional e-commerce/marketplace flows.",
        exclusion_reason="Cart and checkout checks do not apply to non-transactional business models without cart/checkout flows.",
    ),
    "ecommerce_catalog_facets": RuleApplicabilitySpec(
        rule_key="ecommerce_catalog_facets",
        applicable_business_models=(
            CanonicalBusinessModel.ECOMMERCE_D2C,
            CanonicalBusinessModel.MARKETPLACE,
        ),
        conditional_business_models=(
            CanonicalBusinessModel.SUBSCRIPTION,
            CanonicalBusinessModel.UNKNOWN_MIXED,
        ),
        excluded_business_models=(
            CanonicalBusinessModel.B2B_SAAS,
            CanonicalBusinessModel.LOCAL_BUSINESS,
            CanonicalBusinessModel.PROFESSIONAL_SERVICES,
            CanonicalBusinessModel.LEAD_GENERATION,
            CanonicalBusinessModel.PUBLISHER_MEDIA,
            CanonicalBusinessModel.EDUCATION,
            CanonicalBusinessModel.FINANCIAL_SERVICES,
        ),
        applicable_page_types=("product", "catalog"),
        required_evidence=("product_page_url", "product_schema", "cart_checkout_ui"),
        exclusion_conditions=("non_catalog_business_model",),
        applicability_reason="Faceted navigation, product variant, out-of-stock, and ItemAvailability findings apply to e-commerce catalogs.",
        exclusion_reason="Catalog/variant/ItemAvailability checks are excluded on non-e-commerce sites without product catalog evidence.",
    ),
    "course_enrollment": RuleApplicabilitySpec(
        rule_key="course_enrollment",
        applicable_business_models=(CanonicalBusinessModel.EDUCATION,),
        conditional_business_models=(CanonicalBusinessModel.UNKNOWN_MIXED,),
        excluded_business_models=(
            CanonicalBusinessModel.ECOMMERCE_D2C,
            CanonicalBusinessModel.B2B_SAAS,
            CanonicalBusinessModel.LOCAL_BUSINESS,
            CanonicalBusinessModel.PROFESSIONAL_SERVICES,
            CanonicalBusinessModel.LEAD_GENERATION,
            CanonicalBusinessModel.MARKETPLACE,
            CanonicalBusinessModel.PUBLISHER_MEDIA,
            CanonicalBusinessModel.BOOKING_APPOINTMENT,
            CanonicalBusinessModel.FINANCIAL_SERVICES,
        ),
        applicable_page_types=("course",),
        required_evidence=("course_schema", "course_enrollment"),
        exclusion_conditions=("non_education_business_model",),
        applicability_reason="Course enrollment and curriculum checks apply to education providers.",
        exclusion_reason="Course enrollment rules do not apply to non-education businesses.",
    ),
    "api_documentation": RuleApplicabilitySpec(
        rule_key="api_documentation",
        applicable_business_models=(CanonicalBusinessModel.B2B_SAAS,),
        conditional_business_models=(
            CanonicalBusinessModel.ECOMMERCE_D2C,
            CanonicalBusinessModel.MARKETPLACE,
            CanonicalBusinessModel.EDUCATION,
            CanonicalBusinessModel.FINANCIAL_SERVICES,
            CanonicalBusinessModel.UNKNOWN_MIXED,
        ),
        excluded_business_models=(
            CanonicalBusinessModel.LOCAL_BUSINESS,
            CanonicalBusinessModel.BOOKING_APPOINTMENT,
        ),
        applicable_page_types=("docs", "general"),
        required_evidence=("app_or_api_docs", "software_schema"),
        exclusion_conditions=("no_api_or_developer_docs_observed",),
        applicability_reason="API documentation checks apply to SaaS platforms or sites exposing developer APIs.",
        exclusion_reason="API documentation checks do not apply to businesses without developer API offerings.",
    ),
    "service_schema": RuleApplicabilitySpec(
        rule_key="service_schema",
        applicable_business_models=(
            CanonicalBusinessModel.PROFESSIONAL_SERVICES,
            CanonicalBusinessModel.LEAD_GENERATION,
            CanonicalBusinessModel.LOCAL_BUSINESS,
        ),
        conditional_business_models=(
            CanonicalBusinessModel.FINANCIAL_SERVICES,
            CanonicalBusinessModel.UNKNOWN_MIXED,
        ),
        excluded_business_models=(
            CanonicalBusinessModel.ECOMMERCE_D2C,
            CanonicalBusinessModel.PUBLISHER_MEDIA,
        ),
        applicable_page_types=("service",),
        required_evidence=("professional_service_schema", "service_page"),
        exclusion_conditions=("product_page_not_service_page",),
        applicability_reason="schema.org/Service applies to dedicated service offering pages.",
        exclusion_reason="schema.org/Service must not be recommended for product pages or pure e-commerce catalogs.",
    ),
    "author_byline_editorial": RuleApplicabilitySpec(
        rule_key="author_byline_editorial",
        applicable_business_models=(CanonicalBusinessModel.PUBLISHER_MEDIA,),
        conditional_business_models=(
            CanonicalBusinessModel.ECOMMERCE_D2C,
            CanonicalBusinessModel.B2B_SAAS,
            CanonicalBusinessModel.PROFESSIONAL_SERVICES,
            CanonicalBusinessModel.EDUCATION,
            CanonicalBusinessModel.FINANCIAL_SERVICES,
            CanonicalBusinessModel.UNKNOWN_MIXED,
        ),
        excluded_business_models=(),
        applicable_page_types=("article",),
        required_evidence=("multi_article_schema", "editorial_publisher_signals"),
        exclusion_conditions=("non_editorial_landing_page",),
        applicability_reason="Editorial author byline checks apply to publisher sites and article/blog pages.",
        exclusion_reason="Author bylines are excluded on non-editorial homepage, product, or service landing pages.",
    ),
}


def classify_page_type(
    url: str,
    *,
    schema_types: Optional[Sequence[str]] = None,
    body_text: Optional[str] = None,
) -> str:
    """Canonical page-type classifier based on URL path, structured data, and observed DOM cues."""
    path = urlparse(url or "").path.lower().rstrip("/")
    schemas = {str(s).strip().lower() for s in (schema_types or []) if s}
    text = (body_text or "")[:2000].lower()

    if any(t in path for t in ("/checkout", "/payment")):
        return "checkout"
    if any(t in path for t in ("/cart", "/bag", "/basket")):
        return "cart"
    if "product" in schemas or re.search(r"/(?:product|products|item|sku)(?:/|$)", path):
        return "product"
    if re.search(r"/(?:shop|store|collections|catalog|category)(?:/|$)", path):
        return "catalog"
    if any(s in ("course", "learningresource") for s in schemas) or re.search(r"/(?:course|courses|curriculum|enroll)(?:/|$)", path):
        return "course"
    if any(s in ("article", "newsarticle", "blogposting") for s in schemas) or re.search(r"/(?:blog|article|articles|news|insights|guides)(?:/|$)", path):
        return "article"
    if any(s in ("localbusiness", "medicalclinic", "dentist", "restaurant") for s in schemas) or re.search(r"/(?:locations|stores|clinics|branches)(?:/|$)", path):
        return "local_location"
    if re.search(r"/(?:book|booking|appointment|reserve|reservations)(?:/|$)", path):
        return "booking"
    if re.search(r"/(?:pricing|plans)(?:/|$)", path):
        return "pricing"
    if re.search(r"/(?:docs|documentation|api|developers)(?:/|$)", path):
        return "docs"
    if "service" in schemas or "professionalservice" in schemas or re.search(r"/(?:service|services)(?:/|$)", path):
        return "service"
    if re.search(r"/(?:about|company|team)(?:/|$)", path):
        return "organization_about"
    if re.search(r"/(?:contact|support)(?:/|$)", path):
        return "contact"
    if path == "":
        return "homepage"
    if "add to cart" in text and ("$" in text or "€" in text or "£" in text or "₹" in text):
        return "product"
    return "general"


def resolve_rule_applicability(
    rule_key: str,
    *,
    classification: BusinessModelClassification,
    page_type: Optional[str] = None,
    page_evidence_signals: Optional[Iterable[str]] = None,
) -> ApplicabilityDecision:
    """Resolve whether *rule_key* applies given canonical business model, page type, and evidence."""
    spec = RULE_APPLICABILITY_REGISTRY.get(rule_key)
    if spec is None:
        return ApplicabilityDecision(
            rule_key=rule_key,
            applicable=True,
            mode="applicable",
            reason="No specific business-model exclusion registered for this rule.",
        )

    active_models: Set[CanonicalBusinessModel] = {classification.primary_model, *classification.secondary_models}
    observed_signals: Set[str] = {s.signal_kind for s in classification.signals}
    if page_evidence_signals:
        observed_signals.update(str(x) for x in page_evidence_signals if x)

    # Explicit page-type guard for rules scoped strictly to specific page types
    if page_type and spec.applicable_page_types:
        if rule_key == "service_schema" and page_type in ("product", "catalog", "cart", "checkout"):
            return ApplicabilityDecision(
                rule_key=rule_key,
                applicable=False,
                mode="excluded",
                reason=spec.exclusion_reason,
            )
        if rule_key == "author_byline_editorial" and page_type in ("homepage", "product", "catalog", "service", "cart", "checkout"):
            return ApplicabilityDecision(
                rule_key=rule_key,
                applicable=False,
                mode="excluded",
                reason=spec.exclusion_reason,
            )

    matched_req = sorted(observed_signals & set(spec.required_evidence))

    # 1. Directly applicable business model (primary or secondary)
    if active_models & set(spec.applicable_business_models):
        return ApplicabilityDecision(
            rule_key=rule_key,
            applicable=True,
            mode="applicable",
            reason=spec.applicability_reason,
            matched_evidence=matched_req,
        )

    # 2. Conditional business model: applicable ONLY when supporting evidence or matching page_type exists
    if active_models & set(spec.conditional_business_models):
        page_type_matches = bool(page_type and spec.applicable_page_types and page_type in spec.applicable_page_types)
        if matched_req or page_type_matches:
            return ApplicabilityDecision(
                rule_key=rule_key,
                applicable=True,
                mode="conditional_matched",
                reason=f"Conditionally applicable based on observed evidence ({', '.join(matched_req or [page_type or '']) }).",
                matched_evidence=matched_req,
            )
        return ApplicabilityDecision(
            rule_key=rule_key,
            applicable=False,
            mode="excluded",
            reason=spec.exclusion_reason,
        )

    # 3. Explicitly excluded business model
    return ApplicabilityDecision(
        rule_key=rule_key,
        applicable=False,
        mode="excluded",
        reason=spec.exclusion_reason,
    )
