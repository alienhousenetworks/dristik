"""Per-agent output schemas, enums and required dimensions for the Business Intelligence Layer.

The model is told these contracts (``output_contract``); the validator checks them
(``validate_result``). Results stay plain dicts so one bad record never discards a whole agent:
violations are reported, and a structure-only repair retry is attempted by the layer.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional

from app.orchestration.business_intelligence.contracts import NOT_APPLICABLE, UNKNOWN

AGENT_0 = "business.master_router.v3"
AGENT_1 = "business.discovery.v3"
AGENT_2 = "business.offering.v3"
AGENT_3 = "business.icp.v3"
AGENT_4 = "business.commercial.v3"
AGENT_5 = "business.semantic_strategist.v3"
SPECIALISTS = (AGENT_1, AGENT_2, AGENT_3, AGENT_4)

PROMPT_VERSION = "bi-v3.1"
SCHEMA_VERSION = "1.1"


def norm_enum(value: Any) -> str:
    return re.sub(r"[\s\-/]+", "_", str(value or "").strip().lower())


# ------------------------------------------------------------------ Enums (normalized form)
CUSTOMER_MODELS = {"b2b", "b2c", "b2b2c", "d2c", "c2c", "b2g", "marketplace", "hybrid"}
OPERATING_MODES = {"online", "offline", "hybrid"}
DOMAIN_TAGS = {"identity", "offering", "customer", "commercial", "legal_terms", "trust_proof",
               "market_context", "support_docs", "irrelevant"}
OFFERING_TYPES = {
    "digital", "physical", "saas", "software_platform", "app_tool", "app", "tool", "api", "subscription",
    "one_time", "professional_service", "professional", "consulting", "managed_service", "managed",
    "maintenance_and_support", "maintenance_support", "training_education", "training", "education",
    "marketplace", "content", "access", "hardware", "service", "product",
}
PRIORITY_TIERS = {"flagship", "core", "secondary", "complementary", "add_on", "addon", "bespoke", "custom"}
AVAILABILITY = {"ga", "generally_available", "available", "beta", "waitlist", "announced", "coming_soon",
                "discontinued", "unknown"}
ACCESS_MODELS = {"paid", "free", "freemium", "free_trial", "trial", "enterprise_only", "enterprise",
                 "by_quote", "custom_quote", "unknown"}
SEGMENT_TYPES = {"b2b", "b2c", "b2b2c", "d2c", "c2c", "b2g"}
CUSTOMER_STATUS = {"confirmed", "targeted", "inferred"}
PERSONA_ROLES = {"economic_buyer", "decision_maker", "technical_evaluator", "procurement_stakeholder",
                 "end_user", "influencer", "champion", "user", "buyer"}
PRICE_VISIBILITY = {"public_exact", "starting_at", "range", "custom_quote_only", "undisclosed"}
BILLING_UNITS = {
    "per_user", "per_seat", "per_vehicle", "per_location", "per_transaction", "per_unit", "per_item",
    "per_request", "per_hour", "per_day", "per_project", "per_company", "per_account", "per_month",
    "per_gb", "per_device", "per_employee", "per_contact", "per_order", "flat", "usage", "other", "unknown",
}
BILLING_FREQUENCIES = {"monthly", "annual", "annually", "yearly", "monthly_billed_annually", "quarterly",
                       "weekly", "daily", "one_time", "usage", "hourly", "per_project", "unknown"}
FEE_TYPES = {"setup", "onboarding", "implementation", "maintenance", "support", "add_on", "overage",
             "tax", "surcharge", "payment_fee", "other"}

# ------------------------------------------------------------------ Required dimensions per agent
REQUIRED_DIMENSIONS: Dict[str, List[str]] = {
    AGENT_1: [
        # identity and structure
        "brand_name", "legal_name", "parent_company", "subsidiaries", "brand_architecture", "founding_history",
        "headquarters", "organizational_scale", "maturity",
        # classification
        "primary_industry", "secondary_industries", "subcategories", "business_type", "customer_classification",
        "primary_business_model", "secondary_business_models", "operating_mode",
        # footprint and channels
        "geographic_markets", "countries", "languages", "sales_channels", "distribution_channels",
        # positioning and purpose
        "core_purpose", "mission", "vision", "brand_positioning", "value_proposition", "differentiators",
        "problems_solved", "core_competencies", "specializations",
        # ecosystem and context
        "business_ecosystem", "technology_ecosystem", "partnerships", "integrations", "industry_dependencies",
        "regulatory_context", "seasonal_patterns", "business_terminology", "exclusions_and_limitations",
    ],
    AGENT_2: [
        "product_catalogue", "service_catalogue", "categories", "subcategories", "individual_identification",
        "descriptions",
        "core_offerings", "secondary_offerings", "flagship_offerings", "complementary_offerings", "add_ons",
        "bespoke_offerings",
        "features", "functionalities", "technical_specs", "service_deliverables",
        "variants", "versions", "bundles", "packages", "tiers",
        "digital_offerings", "physical_offerings", "saas_offerings", "software_platforms", "apps_and_tools", "apis",
        "subscription_offerings", "one_time_offerings", "professional_services", "consulting_services",
        "managed_services", "maintenance_and_support", "training_and_education",
        "free_offerings", "freemium", "trials", "enterprise_offerings", "industry_specific_offerings",
        "use_cases", "target_industries", "target_customers", "dependencies", "integrations", "compatibility",
        "availability", "lifecycle", "differentiation_claims", "limitations", "exclusions", "warranties",
        "guarantees", "slas", "delivery_and_fulfilment", "onboarding_and_implementation", "after_sales_support",
        "innovation_claims",
        "cross_sell_paths", "upsell_paths", "pricing_references", "offering_gaps",
    ],
    AGENT_3: [
        "primary_segments", "secondary_segments", "b2b_segments", "b2c_segments", "b2b2c_segments", "d2c_segments",
        "c2c_segments", "b2g_segments", "individuals", "small_businesses", "medium_businesses",
        "large_enterprises", "startups", "government", "non_profit", "industry_segments", "geographic_segments",
        "demographic_segments", "psychographic_segments",
        "customer_company_size", "revenue_bands", "customer_maturity",
        "primary_icp", "secondary_icp",
        "economic_buyer", "decision_maker", "technical_evaluator", "procurement_stakeholder", "end_user",
        "influencer", "champion", "customer_vs_user",
        "pain_points", "needs", "goals", "motivations", "expectations", "triggers", "objections", "barriers",
        "selection_criteria",
        "buying_behaviour", "decision_process", "customer_journey", "customer_lifecycle", "acquisition_channels",
        "retention_factors", "loyalty_drivers", "churn_reasons", "satisfaction_indicators",
        "support_expectations", "relationship_model", "community",
        "testimonials", "case_study_profiles", "existing_vs_potential",
        "high_value_segments", "unsuitable_segments", "underserved_segments", "offering_to_customer_mapping",
    ],
    AGENT_4: [
        "overall_revenue_model", "primary_monetization", "secondary_monetization", "b2b_pricing", "b2c_pricing",
        "b2b2c_pricing", "d2c_pricing", "c2c_pricing", "b2g_pricing",
        "subscription", "recurring", "one_time", "usage_based", "consumption_based", "transaction_fees",
        "commission", "licensing", "marketplace_fees", "advertising", "freemium", "pay_per_use", "hourly",
        "project_based", "retainer", "custom_enterprise", "tiered", "per_seat", "per_user", "per_location",
        "volume_based",
        "minimum_contract_value", "setup_fees", "onboarding_fees", "implementation_fees", "maintenance_fees",
        "support_fees", "add_on_charges",
        "product_pricing", "service_pricing", "package_pricing", "entry_price_range", "mid_market_price_range",
        "premium_price_range", "enterprise_price_range", "minimum_published_price", "maximum_published_price",
        "currency", "regional_price_differences",
        "discounts", "promotions", "free_plans", "free_trials", "refund_policy", "cancellation_policy",
        "renewal_terms", "contract_duration", "payment_methods", "billing_frequency", "taxes_and_surcharges",
        "revenue_streams_by_offering", "revenue_streams_by_segment", "revenue_diversification",
        "sales_funnel", "lead_generation", "sales_assisted_vs_self_service", "demo_and_consultation_flows",
        "checkout_process", "conversion_ctas", "upsell_cross_sell_mechanisms",
        "trust_signals", "pricing_transparency", "commercial_friction", "ltv_indicators", "commercial_gaps",
    ],
    AGENT_5: [
        "market_category", "primary_markets", "secondary_markets", "industry_positioning", "segments_served",
        "geographic_coverage", "market_size", "market_maturity", "market_trends", "emerging_opportunities",
        "industry_challenges", "regulations",
        "direct_competitors", "indirect_competitors", "alternatives", "substitutes", "competitor_products",
        "competitor_services", "competitor_pricing", "competitor_business_models", "competitor_audiences",
        "competitor_positioning", "competitor_value_propositions", "competitive_advantages",
        "competitive_disadvantages", "competitive_gaps", "differentiation_opportunities", "competitive_threats",
        "barriers_to_entry", "switching_costs",
        "industry_partnerships", "distribution_ecosystem", "supplier_ecosystem", "technology_ecosystem",
        "new_segment_opportunities", "product_opportunities", "service_opportunities",
        "geographic_opportunities", "cross_market_opportunities", "cross_sell_opportunities",
        "upsell_opportunities",
        "strategic_positioning", "brand_consistency", "product_market_consistency",
        "customer_market_consistency", "pricing_market_consistency", "business_model_consistency",
        "commercial_model_consistency",
        "strengths", "weaknesses", "risks",
        "unresolved_contradictions", "missing_information", "confirmed_facts", "inferred_characteristics",
        "external_verification",
    ],
}

# Dimensions with one true value: two grounded, different values are a conflict.
SINGLE_VALUED_DIMENSIONS = {
    "brand_name", "legal_name", "parent_company", "founding_history", "founding_year", "headquarters",
    "customer_classification", "primary_business_model", "operating_mode", "primary_industry",
    "brand_architecture", "maturity", "currency", "contract_duration", "refund_policy", "billing_frequency",
}

# ------------------------------------------------------------------ Result structure per agent
RESULT_KEYS: Dict[str, List[str]] = {
    AGENT_0: ["holistic_business_thesis", "page_classification_table", "semantic_routing_table", "entity_registry",
              "excluded_pages", "crawl_blind_spots", "conflicts_noted"],
    AGENT_1: ["dimensions", "identity", "classification", "footprint_and_channels", "positioning",
              "ecosystem_and_context", "business_activities", "thesis_comparison", "conflicting_descriptions",
              "pointers_for_other_agents"],
    AGENT_2: ["dimensions", "catalogue_summary", "candidate_resolution", "offerings", "offering_relationships",
              "cross_sell_paths", "upsell_paths", "duplicates_detected", "stale_or_discontinued", "offering_gaps",
              "thesis_comparison"],
    AGENT_3: ["dimensions", "customer_model_summary", "customer_segments", "icps", "buyer_personas",
              "journey_and_lifecycle", "case_study_proof", "testimonial_log", "unsuitable_segments",
              "underserved_segments", "existing_vs_potential", "thesis_comparison"],
    AGENT_4: ["dimensions", "revenue_architecture", "pricing_records", "price_range_summaries", "ancillary_fees",
              "discounts_and_promotions", "free_offerings", "commercial_terms", "sales_and_conversion_funnel",
              "revenue_streams_by_offering", "revenue_streams_by_segment", "commercial_friction",
              "financial_indicators", "thesis_comparison", "unresolved_price_links"],
    AGENT_5: ["canonical_business_profile", "arbitration_log", "epistemic_ledger", "completeness_scores",
              "downstream_context_summary"],
}

# Fields checked against an enum: (list key in result, field, allowed set)
_ENUM_CHECKS: Dict[str, List[tuple]] = {
    AGENT_2: [("offerings", "offering_type", OFFERING_TYPES), ("offerings", "priority_tier", PRIORITY_TIERS),
              ("offerings", "availability_status", AVAILABILITY), ("offerings", "access_model", ACCESS_MODELS)],
    AGENT_3: [("customer_segments", "segment_type", SEGMENT_TYPES),
              ("customer_segments", "customer_status", CUSTOMER_STATUS), ("buyer_personas", "role", PERSONA_ROLES)],
    AGENT_4: [("pricing_records", "price_visibility", PRICE_VISIBILITY),
              ("pricing_records", "billing_unit", BILLING_UNITS),
              ("pricing_records", "billing_frequency", BILLING_FREQUENCIES),
              ("ancillary_fees", "fee_type", FEE_TYPES)],
}


def _missing(value: Any) -> bool:
    return value is None


def validate_result(agent_id: str, result: Dict[str, Any]) -> List[str]:
    """Structure/enum violations of one agent result (empty list = valid)."""
    errors: List[str] = []
    if not isinstance(result, dict):
        return ["result is not an object"]
    for key in RESULT_KEYS.get(agent_id, []):
        if key not in result:
            errors.append(f"missing result.{key}")
        elif _missing(result[key]):
            errors.append(f"result.{key} is null (use UNKNOWN or NOT_APPLICABLE)")
    for list_key, field, allowed in _ENUM_CHECKS.get(agent_id, []):
        for idx, row in enumerate(result.get(list_key) or [], start=1):
            if not isinstance(row, dict):
                errors.append(f"{list_key}[{idx}] is not an object")
                continue
            val = row.get(field)
            if val in (None, "", UNKNOWN, NOT_APPLICABLE):
                continue
            vals = val if isinstance(val, list) else [val]
            bad = [v for v in vals if norm_enum(v) not in allowed]
            if bad:
                errors.append(f"{list_key}[{idx}].{field} '{bad[0]}' not in enum")
    if agent_id == AGENT_1:
        cls = (result.get("classification") or {}) if isinstance(result.get("classification"), dict) else {}
        for field in ("customer_classification", "primary_customer_model"):
            val = cls.get(field)
            if val not in (None, "", UNKNOWN, NOT_APPLICABLE):
                vals = val if isinstance(val, list) else [val]
                if any(norm_enum(v) not in CUSTOMER_MODELS for v in vals):
                    errors.append(f"classification.{field} '{val}' not in enum")
    if agent_id == AGENT_0:
        table = result.get("page_classification_table") or []
        for idx, row in enumerate(table if isinstance(table, list) else [], start=1):
            tags = row.get("domain_tags") if isinstance(row, dict) else None
            if isinstance(tags, list) and any(norm_enum(t) not in DOMAIN_TAGS for t in tags):
                errors.append(f"page_classification_table[{idx}].domain_tags not in enum")
    dims = result.get("dimensions")
    if agent_id in REQUIRED_DIMENSIONS and agent_id != AGENT_5:
        if not isinstance(dims, dict):
            errors.append("result.dimensions must map every required dimension to a value, UNKNOWN or NOT_APPLICABLE")
        else:
            nulls = [d for d in REQUIRED_DIMENSIONS[agent_id] if d in dims and _dimension_value(dims[d]) is None]
            if nulls:
                errors.append(f"dimensions left null: {', '.join(nulls[:8])}")
    return errors


def _dimension_value(entry: Any) -> Any:
    return entry.get("value") if isinstance(entry, dict) else entry


def dimension_values(result: Dict[str, Any]) -> Dict[str, Any]:
    dims = result.get("dimensions") if isinstance(result, dict) else None
    if not isinstance(dims, dict):
        return {}
    return {str(k): _dimension_value(v) for k, v in dims.items()}


# ------------------------------------------------------------------ Contract text for the model
_SKELETONS: Dict[str, Dict[str, Any]] = {
    AGENT_0: {
        "holistic_business_thesis": {
            "company_name": "", "executive_summary": "", "business_classification": {"primary": "", "secondary": []},
            "primary_business_model": "", "operating_model": "", "offerings_summary": "", "customers_summary": {
                "buyers": "", "users": ""}, "monetization_summary": "", "geographic_summary": "",
            "industries_summary": "", "thesis_confidence": 0.0, "supporting_page_ids": [], "open_questions": [],
            "hypothesis_note": "This thesis is a hypothesis for the specialists to test."},
        "page_classification_table": [{"page_id": "", "domain_tags": [], "tag_confidence": {}, "reason": "",
                                       "is_noise": False}],
        "semantic_routing_table": {k: {"page_ids": [], "evidence_ids": [], "routing_notes": "",
                                       "routing_confidence": 0.0, "low_confidence_pages": []}
                                   for k in ("agent_1_discovery", "agent_2_offering", "agent_3_customer",
                                             "agent_4_commercial")},
        "entity_registry": {"company_id": "", "offering_candidates": [{"candidate_id": "off_c01", "name": "",
                                                                       "page_ids": []}],
                            "segment_candidates": [{"candidate_id": "seg_c01", "name": "", "page_ids": []}]},
        "excluded_pages": [{"page_id": "", "reason": ""}],
        "crawl_blind_spots": [{"description": "", "severity": "critical|moderate|minor", "affected_agents": []}],
        "conflicts_noted": [{"description": "", "page_ids": []}],
    },
    AGENT_1: {
        "dimensions": {"<dimension>": {"value": "... | UNKNOWN | NOT_APPLICABLE", "claim_ids": []}},
        "identity": {}, "classification": {"customer_classification": "B2B|B2C|B2B2C|D2C|C2C|B2G|marketplace|hybrid",
                                           "primary_customer_model": "", "secondary_customer_models": [],
                                           "operating_mode": "online|offline|hybrid"},
        "footprint_and_channels": {"countries": [], "languages": [], "currencies_seen": []}, "positioning": {},
        "ecosystem_and_context": {}, "business_activities": [],
        "thesis_comparison": {"agrees": [], "disagrees": [{"point": "", "evidence_ids": []}]},
        "conflicting_descriptions": [], "pointers_for_other_agents": [],
    },
    AGENT_2: {
        "dimensions": {"<dimension>": {"value": "...", "claim_ids": []}},
        "catalogue_summary": {"counts_by_type": {}, "categories": [], "catalogue_scope": "full|sampled|category_level"},
        "candidate_resolution": [{"candidate_id": "off_c01", "final_id": "", "decision":
                                  "CONFIRM|SPLIT|MERGE|RENAME|REJECT", "reason": ""}],
        "offerings": [{"offering_id": "", "mapped_candidate_ids": [], "newly_discovered": False, "name": "",
                       "aliases": [], "offering_type": "", "priority_tier": "", "category": "", "description": "",
                       "availability_status": "", "access_model": "", "features": [], "variants_and_tiers": [],
                       "use_cases": [], "target_customers": [], "dependencies": [], "integrations": [],
                       "pricing_hints": [], "source_page_ids": [], "evidence_ids": []}],
        "offering_relationships": [], "cross_sell_paths": [], "upsell_paths": [], "duplicates_detected": [],
        "stale_or_discontinued": [], "offering_gaps": [], "thesis_comparison": {"agrees": [], "disagrees": []},
    },
    AGENT_3: {
        "dimensions": {"<dimension>": {"value": "...", "claim_ids": []}},
        "customer_model_summary": {"primary": "", "secondary": [], "hybrid": False, "multi_sided": False,
                                   "buyer_user_separation": False},
        "customer_segments": [{"segment_id": "", "mapped_candidate_ids": [], "name": "", "segment_type": "B2B|B2C|...",
                               "customer_status": "confirmed|targeted|inferred", "evidence_count": 0,
                               "served_offering_candidate_ids": [], "pain_points": [], "evidence_ids": []}],
        "icps": [{"icp_id": "", "priority": "primary|secondary", "description": "", "segment_ids": [],
                  "buying_committee": [{"role": "economic_buyer|decision_maker|...", "title": "",
                                        "status": "evidenced|inferred|UNKNOWN", "evidence_ids": []}],
                  "served_offerings": [], "relevance_reason": "", "evidence_ids": []}],
        "buyer_personas": [{"role": "", "title": "", "evidence_ids": []}], "journey_and_lifecycle": {},
        "case_study_proof": [], "testimonial_log": [], "unsuitable_segments": [], "underserved_segments": [],
        "existing_vs_potential": {}, "thesis_comparison": {"agrees": [], "disagrees": []},
    },
    AGENT_4: {
        "dimensions": {"<dimension>": {"value": "...", "claim_ids": []}},
        "revenue_architecture": {"primary": "", "secondary": [], "mechanisms": [], "transparency_level": ""},
        "pricing_records": [{"pricing_id": "", "offering_link": "off_c01 | final id | company-level | unresolved",
                             "unresolved_reason": "", "package_name": "", "amount": None, "currency": "",
                             "price_type": "", "billing_unit": "", "billing_frequency": "", "original_text": "",
                             "minimum": None, "maximum": None, "conditions": "",
                             "price_visibility": "public_exact|starting_at|range|custom_quote_only|undisclosed",
                             "validity_date": "", "region": "", "toggle_state_known": True,
                             "supporting_quote": "", "evidence_ids": []}],
        "price_range_summaries": [{"currency": "", "billing_unit": "", "billing_frequency": "", "pricing_ids": [],
                                   "entry": None, "premium": None}],
        "ancillary_fees": [{"fee_type": "", "amount": None, "currency": "", "original_text": "", "evidence_ids": []}],
        "discounts_and_promotions": [], "free_offerings": {"free_plan": "", "free_trial": {"duration": "",
                                                                                         "card_required": ""}},
        "commercial_terms": {}, "sales_and_conversion_funnel": {}, "revenue_streams_by_offering": [],
        "revenue_streams_by_segment": [], "commercial_friction": [],
        "financial_indicators": {"reported_revenue": "UNKNOWN", "arr": "UNKNOWN", "ltv": "UNKNOWN"},
        "regional_pricing_unknown": True, "thesis_comparison": {"agrees": [], "disagrees": []},
        "unresolved_price_links": [],
    },
    AGENT_5: {
        "canonical_business_profile": {
            "company_identity": {}, "business_classification": {"customer_models": [], "primary": "", "secondary": [],
                                                                "hybrid": False, "hybrid_justification": ""},
            "operating_model": {}, "industries": [], "geographic_markets": [],
            "canonical_offerings": [{"offering_id": "", "name": "", "linked_icp_ids": [], "linked_segment_ids": [],
                                     "linked_pricing_ids": [], "no_public_price": False, "key_differentiators": [],
                                     "availability": ""}],
            "canonical_customer_segments": [{"segment_id": "", "name": "", "segment_type": "",
                                             "served_by_offering_ids": []}],
            "canonical_icps": [], "buyer_personas": [], "pricing_structure": {"records": [], "range_summaries": []},
            "revenue_models": [], "sales_model": {}, "market_profile": {},
            "competitors": [{"name": "", "type": "direct|indirect|substitute", "evidence_ids": ["ext_ev_..."],
                             "relative_comparison": "", "comparability_notes": "",
                             "price_comparison": {"currency": "", "billing_unit": "", "billing_frequency": "",
                                                  "scope": ""}}],
            "competitive_positioning": {},
            "strengths": [{"statement": "", "label": "FACT|SUPPORTED INFERENCE|HYPOTHESIS", "evidence_ids": []}],
            "weaknesses": [], "opportunities": [], "risks": [], "terminology_and_vocabulary": [],
            "regulatory_context": [], "market_dimensions": {"<dimension>": "... | UNKNOWN"}},
        "arbitration_log": {"thesis_deltas_applied": [], "resolved_conflicts": [{"conflict_id": "", "decision": "",
                                                                                 "rationale": "", "evidence_ids": []}],
                            "unresolved_conflicts": [{"conflict_id": "", "sides": [], "what_would_resolve": ""}],
                            "rejected_claims": [], "accepted_claims": []},
        "epistemic_ledger": {"confirmed_facts": [], "supported_inferences": [], "strategic_hypotheses": [],
                             "unknowns": []},
        "completeness_scores": {"identity": 0.0, "offerings": 0.0, "customers": 0.0, "commercial": 0.0,
                                "market": 0.0, "overall": 0.0},
        "downstream_context_summary": {"seo": {}, "geo_aeo": {"entities": [], "vocabulary": [], "definitions": [],
                                                              "citable_claims": []},
                                       "cro": {"offers": [], "friction": [], "buyer_roles": [], "ctas": []},
                                       "search_intent": {"offerings_x_personas_x_journeys": []}},
    },
}

_CLAIM_SHAPE = {
    "claim_id": "", "entity_type": "company|offering|segment|icp|persona|price|term|competitor|market",
    "entity_id": "", "dimension": "<one of the required dimensions>", "value": "",
    "claim_type": "observed|inferred", "confidence": 0.0, "evidence_ids": [], "source_urls": [],
    "supporting_quote": "<short EXACT text copied from the evidence>", "reasoning_summary": "", "limitations": "",
}


def output_contract(agent_id: str, *, max_evidence_requests: int = 5) -> str:
    """The JSON contract given to the model for one agent."""
    skeleton = {
        "status": "completed",
        "result": _SKELETONS.get(agent_id, {}),
        "claims": [dict(_CLAIM_SHAPE, **({"claim_type": "observed|inferred|hypothesis"} if agent_id == AGENT_5 else {}))],
        "unknowns": [{"dimension": "", "reason": "not_found|not_in_routed_evidence|ambiguous|not_applicable",
                      "detail": ""}],
        "contradictions": [{"description": "", "claim_ids": []}],
        "evidence_requests": [{"requested_page_ids": [], "requested_evidence_ids": [], "semantic_query": "",
                               "reason": ""}],
        "routing_feedback": [{"useless_page_ids": [], "missing_page_ids": [], "notes": ""}],
    }
    lines = [
        "OUTPUT CONTRACT (strict JSON, one object, no prose):",
        json.dumps(skeleton, ensure_ascii=False),
        "RULES FOR THE CONTRACT:",
        "- Never output null for a required field. Use \"UNKNOWN\" (looked for, not in evidence) or "
        "\"NOT_APPLICABLE\" (does not apply to this business type).",
        "- There is no cap on the number of claims: emit one claim per material fact you state.",
        "- Every claim with claim_type observed must carry an exact supporting_quote copied from the cited evidence.",
        "- verification_status is set by the validator; do not set it.",
        "- Coverage and quality numbers are computed by the system; do not report them.",
        "- Prices: amount, currency, billing_unit and billing_frequency exactly as displayed; keep original_text.",
    ]
    dims = REQUIRED_DIMENSIONS.get(agent_id)
    if dims and agent_id != AGENT_5:
        lines.append("- result.dimensions must contain EVERY one of these dimensions, each with a value, UNKNOWN or "
                     "NOT_APPLICABLE and the claim_ids that support it: " + ", ".join(dims))
    elif dims:
        lines.append("- canonical_business_profile.market_dimensions must cover: " + ", ".join(dims))
    if agent_id in SPECIALISTS or agent_id == AGENT_5:
        lines.append(
            f"- EVIDENCE REQUEST TOOL: if you need pages or evidence you were not given, return ONLY "
            f"{{\"status\": \"needs_evidence\", \"evidence_requests\": [...]}} with page_ids from page_index, "
            f"evidence_ids, or a semantic_query, and a reason. You will be called again with the granted evidence. "
            f"At most {max_evidence_requests} requests in total."
        )
    return "\n".join(lines)


def iter_list(result: Dict[str, Any], key: str) -> Iterable[Dict[str, Any]]:
    for row in (result.get(key) if isinstance(result, dict) else None) or []:
        if isinstance(row, dict):
            yield row


def as_list(value: Any) -> List[Any]:
    if value is None or value in (UNKNOWN, NOT_APPLICABLE, ""):
        return []
    return value if isinstance(value, list) else [value]


def first_str(*values: Optional[Any]) -> str:
    for v in values:
        if v not in (None, "", UNKNOWN, NOT_APPLICABLE) and not isinstance(v, (list, dict)):
            return str(v)
    return ""
