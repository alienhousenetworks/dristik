"""Pydantic v2 contracts for the Business Intelligence & Understanding Layer (Agents 0-5)."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

UNKNOWN = "UNKNOWN"
NOT_APPLICABLE = "NOT_APPLICABLE"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def mint_stable_id(prefix: str, *parts: str) -> str:
    """Deterministic, idempotent entity ID from normalized name/key parts."""
    norm = "|".join(re.sub(r"\s+", " ", (p or "").strip().lower()) for p in parts)
    digest = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:10]
    return f"{prefix}_{digest}"


class ClaimType(str, Enum):
    OBSERVED = "observed"
    INFERRED = "inferred"
    HYPOTHESIS = "hypothesis"


class VerificationStatus(str, Enum):
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    VERIFIED = "VERIFIED"
    CONFLICTED = "CONFLICTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class EntityType(str, Enum):
    COMPANY = "company"
    OFFERING = "offering"
    SEGMENT = "segment"
    ICP = "icp"
    PERSONA = "persona"
    PRICE = "price"
    TERM = "term"
    COMPETITOR = "competitor"
    MARKET = "market"


class CustomerModelEnum(str, Enum):
    B2B = "B2B"
    B2C = "B2C"
    B2B2C = "B2B2C"
    D2C = "D2C"
    C2C = "C2C"
    B2G = "B2G"
    MARKETPLACE = "marketplace"
    HYBRID = "hybrid"
    UNKNOWN = "UNKNOWN"


class PriceVisibility(str, Enum):
    PUBLIC_EXACT = "public_exact"
    STARTING_AT = "starting_at"
    RANGE = "range"
    CUSTOM_QUOTE_ONLY = "custom_quote_only"
    UNDISCLOSED = "undisclosed"


class DomainTag(str, Enum):
    IDENTITY = "identity"
    OFFERING = "offering"
    CUSTOMER = "customer"
    COMMERCIAL = "commercial"
    LEGAL_TERMS = "legal_terms"
    TRUST_PROOF = "trust_proof"
    MARKET_CONTEXT = "market_context"
    SUPPORT_DOCS = "support_docs"
    IRRELEVANT = "irrelevant"


# ------------------------------------------------------------------ Evidence & Context
class AuditContext(BaseModel):
    audit_id: str
    tenant_id: str
    domain: str
    website_url: str
    audit_timestamp: str = Field(default_factory=utc_now_iso)
    crawl_id: str = ""
    crawl_completeness: float = Field(default=1.0, ge=0.0, le=1.0)
    pages_crawled: int = 0
    pages_discovered: int = 0
    languages_detected: List[str] = Field(default_factory=list)
    available_integrations: List[str] = Field(default_factory=list)


class EvidenceItem(BaseModel):
    evidence_id: str
    page_id: str
    url: str
    evidence_type: str = "text_block"
    selector: Optional[str] = None
    content: str
    collected_at: str = Field(default_factory=utc_now_iso)
    content_hash: str = ""
    block_index: int = 0
    heading_path: List[str] = Field(default_factory=list)


class ExternalEvidenceItem(BaseModel):
    ext_ev_id: str
    source_url: str
    source_type: Literal["competitor_site", "directory", "review_site", "registry", "news", "report", "forum", "search_result"]
    retrieved_at: str = Field(default_factory=utc_now_iso)
    content: str
    content_hash: str = ""
    publisher: Optional[str] = None
    publication_date: Optional[str] = None
    source_quality_score: float = Field(default=0.7, ge=0.0, le=1.0)
    query: str = ""


class PageIndexEntry(BaseModel):
    page_id: str
    url: str
    title: str = ""
    h1: str = ""
    meta_description: str = ""
    h1_list: List[str] = Field(default_factory=list)
    h2_list: List[str] = Field(default_factory=list)
    nav_location: str = "body"  # header | footer | header+footer | body | orphan
    depth: Optional[int] = None
    inbound_internal_links: int = 0
    outbound_internal_links: int = 0
    word_count: int = 0
    language: str = "en"
    detected_signals: Dict[str, List[str]] = Field(default_factory=dict)
    signal_strength: Dict[str, float] = Field(default_factory=dict)
    json_ld_types: List[str] = Field(default_factory=list)
    evidence_ids: List[str] = Field(default_factory=list)
    hidden_content_flags: List[str] = Field(default_factory=list)
    content_hash: str = ""
    render_failed: bool = False
    copyright_year: Optional[int] = None
    dropped_for_budget: List[str] = Field(default_factory=list)  # agent keys whose budget dropped this page


class OfferingCandidate(BaseModel):
    candidate_id: str
    name: str
    page_ids: List[str] = Field(default_factory=list)


class SegmentCandidate(BaseModel):
    candidate_id: str
    name: str
    page_ids: List[str] = Field(default_factory=list)


class EntityRegistry(BaseModel):
    company_id: str
    offering_candidates: List[OfferingCandidate] = Field(default_factory=list)
    segment_candidates: List[SegmentCandidate] = Field(default_factory=list)


class ExecutionConstraints(BaseModel):
    max_evidence_age_days: int = 365
    allow_external_research: bool = True
    require_evidence_for_factual_claims: bool = True
    allow_unsupported_assumptions: bool = False
    max_evidence_requests: int = 5


class SharedInputEnvelope(BaseModel):
    audit_context: AuditContext
    master_business_context: Optional[Dict[str, Any]] = None
    routing_notes: str = ""
    routed_evidence: List[EvidenceItem] = Field(default_factory=list)
    page_index: List[PageIndexEntry] = Field(default_factory=list)
    entity_registry: Optional[EntityRegistry] = None
    upstream_outputs: Dict[str, Any] = Field(default_factory=dict)
    external_evidence: List[ExternalEvidenceItem] = Field(default_factory=list)
    execution_constraints: ExecutionConstraints = Field(default_factory=ExecutionConstraints)
    # Runtime-only fields (not part of the agent contract the model reads as facts).
    task_mode: Literal["main", "classify_batch", "repair", "domain_reconcile", "final_assembly"] = "main"
    task_payload: Dict[str, Any] = Field(default_factory=dict)
    agent0_inputs: Dict[str, Any] = Field(default_factory=dict)
    helper_hints: Dict[str, Any] = Field(default_factory=dict)
    evidence_requests_log: List[Dict[str, Any]] = Field(default_factory=list)
    evidence_requests_remaining: int = 0
    model_tier_override: Optional[str] = None
    evidence_token_budget: Optional[int] = None


# ------------------------------------------------------------------ Claims & Shared Output Envelope
class ClaimContract(BaseModel):
    claim_id: str
    agent_id: str
    entity_type: EntityType
    entity_id: str
    dimension: str
    value: Any
    claim_type: ClaimType = ClaimType.OBSERVED
    verification_status: VerificationStatus = VerificationStatus.PENDING_VERIFICATION
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    evidence_ids: List[str] = Field(default_factory=list)
    source_urls: List[str] = Field(default_factory=list)
    supporting_quote: str = ""
    reasoning_summary: str = ""
    limitations: str = ""
    created_at: str = Field(default_factory=utc_now_iso)


class UnknownRecord(BaseModel):
    dimension: str
    reason: Literal["not_found", "not_in_routed_evidence", "ambiguous", "not_applicable"]
    detail: str = ""


class EvidenceRequest(BaseModel):
    requested_page_ids: List[str] = Field(default_factory=list)
    requested_evidence_ids: List[str] = Field(default_factory=list)
    semantic_query: str = ""
    reason: str = ""
    granted: bool = False
    granted_page_ids: List[str] = Field(default_factory=list)
    granted_evidence_ids: List[str] = Field(default_factory=list)
    denied_reason: str = ""
    round: int = 0


class RoutingFeedback(BaseModel):
    useless_page_ids: List[str] = Field(default_factory=list)
    missing_page_ids: List[str] = Field(default_factory=list)
    notes: str = ""


class CoverageMetrics(BaseModel):
    required_dimensions: int = 0
    evaluated_dimensions: int = 0
    supported_dimensions: int = 0
    insufficient_evidence_dimensions: int = 0
    coverage_ratio: float = 0.0


class QualityMetrics(BaseModel):
    schema_valid: bool = True
    evidence_completeness: float = 0.0
    source_quality: float = 0.0
    consistency: float = 1.0


class RunProvenance(BaseModel):
    input_evidence_ids: List[str] = Field(default_factory=list)
    model_id: str = ""
    model_tier: str = ""
    attempts: int = 0
    repair_attempts: int = 0
    prompt_version: str = "v3.0"
    schema_version: str = "1.0"
    run_id: str = ""
    started_at: str = Field(default_factory=utc_now_iso)
    finished_at: str = Field(default_factory=utc_now_iso)
    token_usage: Dict[str, int] = Field(default_factory=dict)


class SharedOutputEnvelope(BaseModel):
    agent_id: str
    agent_version: str = "3.0.0"
    audit_id: str
    # needs_evidence: the agent used the evidence-request tool and expects to be called again.
    status: Literal["completed", "partial", "failed", "needs_evidence"] = "completed"
    result: Dict[str, Any] = Field(default_factory=dict)
    claims: List[ClaimContract] = Field(default_factory=list)
    unknowns: List[UnknownRecord] = Field(default_factory=list)
    contradictions: List[Dict[str, Any]] = Field(default_factory=list)
    evidence_requests: List[EvidenceRequest] = Field(default_factory=list)
    routing_feedback: List[RoutingFeedback] = Field(default_factory=list)
    coverage: CoverageMetrics = Field(default_factory=CoverageMetrics)
    quality: QualityMetrics = Field(default_factory=QualityMetrics)
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    provenance: RunProvenance = Field(default_factory=RunProvenance)


# ------------------------------------------------------------------ Validator & Canonical Schemas
class ConflictRecord(BaseModel):
    conflict_id: str
    conflict_type: str
    parties: List[str]
    evidence_ids: List[str] = Field(default_factory=list)
    description: str
    resolution_hint: str = ""
    status: Literal["open", "compatible_needs_confirmation", "resolved", "unresolved"] = "open"
    resolution_rationale: str = ""
    severity: Literal["critical", "major", "minor"] = "major"
    claim_ids: List[str] = Field(default_factory=list)


class IdMapping(BaseModel):
    candidate_id: str
    final_id: str
    decision: Literal["CONFIRM", "SPLIT", "MERGE", "RENAME", "REJECT"]
    reason: str = ""


class ValidatorReport(BaseModel):
    verified_claims: List[ClaimContract] = Field(default_factory=list)
    pending_claims: List[ClaimContract] = Field(default_factory=list)
    rejected_claims: List[Dict[str, Any]] = Field(default_factory=list)
    conflicts: List[ConflictRecord] = Field(default_factory=list)
    id_mappings: List[IdMapping] = Field(default_factory=list)
    thesis_deltas: List[Dict[str, Any]] = Field(default_factory=list)
    coverage_summary: Dict[str, CoverageMetrics] = Field(default_factory=dict)
    freshness_report: Dict[str, Any] = Field(default_factory=dict)
    routing_quality_report: Dict[str, Any] = Field(default_factory=dict)
    crawl_completeness_capped: bool = False
    schema_report: Dict[str, List[str]] = Field(default_factory=dict)
    rule_violations: List[Dict[str, Any]] = Field(default_factory=list)
    entity_duplicates: List[Dict[str, Any]] = Field(default_factory=list)
    unresolved_price_links: List[Dict[str, Any]] = Field(default_factory=list)
    agent_quality: Dict[str, QualityMetrics] = Field(default_factory=dict)
    agent_status: Dict[str, str] = Field(default_factory=dict)
    dimension_status: Dict[str, Dict[str, str]] = Field(default_factory=dict)
    corrected_outputs: Dict[str, Dict[str, Any]] = Field(default_factory=dict)


class CanonicalBusinessProfile(BaseModel):
    profile_version: int = 1
    audit_id: str
    crawl_id: str = ""
    mode: Literal["full", "internal_only", "partial"] = "full"
    crawl_completeness: float = 1.0
    company_identity: Dict[str, Any] = Field(default_factory=dict)
    business_classification: Dict[str, Any] = Field(default_factory=dict)
    operating_model: Dict[str, Any] = Field(default_factory=dict)
    industries: List[str] = Field(default_factory=list)
    geographic_markets: List[str] = Field(default_factory=list)
    canonical_offerings: List[Dict[str, Any]] = Field(default_factory=list)
    canonical_customer_segments: List[Dict[str, Any]] = Field(default_factory=list)
    canonical_icps: List[Dict[str, Any]] = Field(default_factory=list)
    buyer_personas: List[Dict[str, Any]] = Field(default_factory=list)
    pricing_structure: Dict[str, Any] = Field(default_factory=dict)
    revenue_models: List[str] = Field(default_factory=list)
    sales_model: Dict[str, Any] = Field(default_factory=dict)
    market_profile: Dict[str, Any] = Field(default_factory=dict)
    competitors: List[Dict[str, Any]] = Field(default_factory=list)
    competitive_positioning: Dict[str, Any] = Field(default_factory=dict)
    strengths: List[Dict[str, Any]] = Field(default_factory=list)
    weaknesses: List[Dict[str, Any]] = Field(default_factory=list)
    opportunities: List[Dict[str, Any]] = Field(default_factory=list)
    risks: List[Dict[str, Any]] = Field(default_factory=list)
    terminology_and_vocabulary: List[str] = Field(default_factory=list)
    regulatory_context: List[str] = Field(default_factory=list)
    arbitration_log: Dict[str, Any] = Field(default_factory=dict)
    epistemic_ledger: Dict[str, Any] = Field(default_factory=dict)
    completeness_scores: Dict[str, float] = Field(default_factory=dict)
    downstream_context_summary: Dict[str, Any] = Field(default_factory=dict)
    domain_status: Dict[str, str] = Field(default_factory=dict)  # domain -> available | unavailable | partial
    reduced_confidence: bool = False
    integrity_report: Dict[str, Any] = Field(default_factory=dict)
    profile_metadata: Dict[str, Any] = Field(default_factory=dict)
    generated_at: str = Field(default_factory=utc_now_iso)


# ------------------------------------------------------------------ Lenient parsing of model output
_CLAIM_FIELDS = set(ClaimContract.model_fields)


def parse_claims(agent_id: str, raw_claims: Any) -> tuple[List[ClaimContract], List[str]]:
    """Parse claims one by one. A malformed claim is dropped and reported, never fatal for the agent.

    Agents may not set verification_status (only the validator and Agent 5 may), and only Agent 5
    may emit hypotheses; both are enforced by the validator, so status is reset here.
    """
    claims: List[ClaimContract] = []
    errors: List[str] = []
    if not isinstance(raw_claims, list):
        return claims, (["claims is not a list"] if raw_claims not in (None, "") else [])
    for idx, raw in enumerate(raw_claims, start=1):
        if isinstance(raw, ClaimContract):
            raw = raw.model_dump()
        if not isinstance(raw, dict):
            errors.append(f"claims[{idx}] is not an object")
            continue
        data = {k: v for k, v in raw.items() if k in _CLAIM_FIELDS}
        data["agent_id"] = agent_id
        data.setdefault("claim_id", f"{agent_id.split('.')[1] if '.' in agent_id else agent_id}_cl_{idx:03d}")
        if agent_id != "business.semantic_strategist.v3":
            data["verification_status"] = VerificationStatus.PENDING_VERIFICATION.value
        et = str(data.get("entity_type") or "").strip().lower()
        if et not in {e.value for e in EntityType}:
            errors.append(f"claims[{idx}] entity_type '{et}' not in enum")
            continue
        data["entity_type"] = et
        ct = str(data.get("claim_type") or "observed").strip().lower()
        data["claim_type"] = ct if ct in {c.value for c in ClaimType} else "inferred"
        try:
            conf = float(data.get("confidence", 0.5))
        except (TypeError, ValueError):
            conf = 0.5
        data["confidence"] = min(1.0, max(0.0, conf))
        for key in ("evidence_ids", "source_urls"):
            val = data.get(key)
            data[key] = [str(v) for v in val] if isinstance(val, list) else ([str(val)] if val else [])
        for key in ("entity_id", "dimension", "supporting_quote", "reasoning_summary", "limitations"):
            data[key] = "" if data.get(key) is None else str(data.get(key))
        if not data["dimension"]:
            errors.append(f"claims[{idx}] has no dimension")
            continue
        try:
            claims.append(ClaimContract(**data))
        except Exception as exc:  # noqa: BLE001 - report and continue
            errors.append(f"claims[{idx}] invalid: {type(exc).__name__}")
    return claims, errors


def _coerce_models(model_cls: Any, raw: Any, errors: List[str], label: str) -> List[Any]:
    out: List[Any] = []
    for idx, item in enumerate(raw if isinstance(raw, list) else [], start=1):
        try:
            out.append(item if isinstance(item, model_cls) else model_cls(**item))
        except Exception:  # noqa: BLE001
            errors.append(f"{label}[{idx}] invalid")
    return out


def parse_envelope(agent_id: str, audit_id: str, raw: Dict[str, Any]) -> tuple["SharedOutputEnvelope", List[str]]:
    """Build an envelope from a model's JSON without letting one bad record fail the whole agent."""
    errors: List[str] = []
    result = raw.get("result") if isinstance(raw.get("result"), dict) else {
        k: v for k, v in raw.items()
        if k not in {"claims", "unknowns", "contradictions", "evidence_requests", "routing_feedback", "status"}
    }
    claims, claim_errors = parse_claims(agent_id, raw.get("claims"))
    errors.extend(claim_errors)
    unknowns: List[UnknownRecord] = []
    for idx, u in enumerate(raw.get("unknowns") or [], start=1):
        if isinstance(u, str):
            u = {"dimension": u, "reason": "not_found"}
        if not isinstance(u, dict) or not u.get("dimension"):
            errors.append(f"unknowns[{idx}] invalid")
            continue
        reason = str(u.get("reason") or "not_found").strip().lower()
        if reason not in ("not_found", "not_in_routed_evidence", "ambiguous", "not_applicable"):
            reason = "not_found"
        unknowns.append(UnknownRecord(dimension=str(u["dimension"]), reason=reason, detail=str(u.get("detail") or "")))  # type: ignore[arg-type]
    requests = _coerce_models(EvidenceRequest, raw.get("evidence_requests"), errors, "evidence_requests")
    feedback = _coerce_models(RoutingFeedback, raw.get("routing_feedback"), errors, "routing_feedback")
    contradictions = [c for c in (raw.get("contradictions") or []) if isinstance(c, dict)]
    status = str(raw.get("status") or "completed").strip().lower()
    env = SharedOutputEnvelope(
        agent_id=agent_id,
        audit_id=audit_id,
        status=status if status in ("completed", "partial", "needs_evidence") else "completed",  # type: ignore[arg-type]
        result=result or {},
        claims=claims,
        unknowns=unknowns,
        contradictions=contradictions,
        evidence_requests=requests,
        routing_feedback=feedback,
        warnings=[f"schema: {e}" for e in errors],
    )
    return env, errors
