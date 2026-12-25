"""
Dristik AI Domain Models & Pydantic Schemas
Strict typed models for Evidence, Claims, Findings, Scores, Reports, and Telemetry.
"""
from __future__ import annotations
from datetime import datetime, timezone
import uuid
from typing import List, Dict, Any, Literal, Optional, Union, Tuple
from pydantic import BaseModel, Field, field_validator, model_validator, ConfigDict
from app.domain.enums import (
    Severity,
    Category,
    VerificationStatus,
    BusinessIntent,
    EvidenceConfidence,
    AnalysisStage,
    ClaimType,
    PublicationStatus,
    ReleaseStatus,
    DataResidency,
    PatchRiskLevel,
    PatchOperation,
    PatchApprovalStatus,
    ConnectorType,
    ConnectorHealthStatus,
    EvidenceState,
    EvidenceLevel,
    ClaimState,
    ObservationType,
    SourceIntegrityLabel,
    GroundTruthRelation,
    ClaimFamily,
    ConfidenceBand,
    RubricConfidence,
    Materiality,
    EvidenceClass,
    FindingLifecycle,
    AiVisibilityStatus,
    FindingClassification,
    ImpactLevel,
    ClaimSourceType,
    FindingStatus,
)
from app.domain.evidence.models import EvidenceRef

FORBIDDEN_TENANT_IDENTIFIERS = frozenset({"org_default", "ws_default", "default"})


def validate_tenant_org_id(v: Optional[str], required: bool = True) -> Optional[str]:
    """Validates organization tenant identifier against forbidden fallback defaults."""
    if v is None:
        if required:
            raise ValueError("Tenant org_id is required and cannot be empty.")
        return None
    if not isinstance(v, str) or not v.strip():
        if required:
            raise ValueError("Tenant org_id is required and cannot be empty.")
        raise ValueError(f"Insecure fallback tenant '{v}' is forbidden.")
    cleaned = v.strip()
    if cleaned.lower() in FORBIDDEN_TENANT_IDENTIFIERS:
        raise ValueError(f"Insecure fallback tenant '{cleaned}' is forbidden.")
    return cleaned


def validate_tenant_workspace_id(v: Optional[str], required: bool = False) -> Optional[str]:
    """Validates workspace identifier against whitespace and forbidden fallback defaults."""
    if v is None:
        if required:
            raise ValueError("Tenant workspace_id is required and cannot be empty.")
        return None
    if not isinstance(v, str) or not v.strip():
        raise ValueError("Insecure fallback workspace cannot be empty or whitespace-only.")
    cleaned = v.strip()
    if cleaned.lower() in FORBIDDEN_TENANT_IDENTIFIERS:
        raise ValueError(f"Insecure fallback workspace '{cleaned}' is forbidden.")
    return cleaned


class VisualBoundingBox(BaseModel):
    """Explicit coordinate-space bounding box for screenshot-to-DOM alignment."""
    x: float = 0.0
    y: float = 0.0
    width: float = 0.0
    height: float = 0.0
    coordinate_space: str = "document_css_px"
    viewport_width: int = 1440
    viewport_height: int = 900
    document_width: int = 1440
    document_height: int = 900
    screenshot_width: Optional[int] = None
    screenshot_height: Optional[int] = None
    above_the_fold: bool = False


class VisualElement(BaseModel):
    """Key interactive or semantic DOM element captured with its bounding box."""
    element_id: str
    section_id: Optional[str] = None
    tag_name: str
    selector: Optional[str] = None
    text_excerpt: Optional[str] = None
    bbox: VisualBoundingBox
    attributes: Dict[str, Any] = Field(default_factory=dict)


class VerificationRecord(BaseModel):
    """Immutable fix-verification record — 'fixed' is never 'verified' without reinspection."""
    verification_id: str
    finding_id: str
    previous_status: str = "open"
    verification_status: str = "not_attempted"  # not_attempted | pending_verification | verified_fixed | partially_fixed | not_fixed | regression_detected | unable_to_verify
    verified_at: Optional[str] = None
    verification_evidence_ids: List[str] = Field(default_factory=list)
    verification_method: str = "recrawl_dom_check"
    notes: Optional[str] = None


class FindingEvidence(BaseModel):
    evidence_id: Optional[str] = None
    url: Optional[str] = None
    element: str = "dom"
    value: str = ""
    observed_value: Optional[Any] = None
    expected_condition: Optional[str] = None
    test_method: Optional[str] = None
    response_status: Optional[int] = None
    collection_timestamp: Optional[str] = None
    selector: Optional[str] = None
    line_number: Optional[int] = None
    snippet: Optional[str] = None
    description: Optional[str] = None
    source: Optional[str] = None
    excerpt: Optional[str] = None
    type: str = "content"
    state: EvidenceState = EvidenceState.OBSERVED
    evidence_class: EvidenceClass = EvidenceClass.OBSERVED
    evidence_subtype: Optional[str] = None
    evidence_ref: Optional[EvidenceRef] = None
    is_decorative: Optional[bool] = None
    image_role: Optional[str] = None
    # Visual Website Intelligence anchor metadata (backward-compatible optional fields)
    section_id: Optional[str] = None
    section_role: Optional[str] = None
    capture_id: Optional[str] = None
    page_hash: Optional[str] = None
    dom_snapshot_id: Optional[str] = None
    element_id: Optional[str] = None
    visual_snapshot_url: Optional[str] = None
    visual_snapshot_path: Optional[str] = None
    full_page_screenshot_url: Optional[str] = None
    bbox: Optional[VisualBoundingBox] = None
    visual_anchor_confidence: Optional[str] = None  # exact | high | medium | low | unresolved
    visual_anchor_method: Optional[str] = None
    evidence_status: Optional[str] = None


    @field_validator("excerpt", "value", "snippet", mode="before")
    @classmethod
    def coerce_to_str(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        if isinstance(v, list):
            return " · ".join(str(x) for x in v if x is not None)
        return str(v)

class CodePatch(BaseModel):
    patch_id: str
    title: str = ""
    category: Category = Category.TECHNICAL_SEO
    target_file: str  # e.g., "index.html", "schema.json", "robots.txt"
    before_snippet: Optional[str] = None
    after_snippet: str
    explanation: str
    release_status: ReleaseStatus = ReleaseStatus.PENDING_APPROVAL
    approver: Optional[str] = None
    approved_at: Optional[str] = None

class RemediationPatch(BaseModel):
    patch_id: str
    finding_id: str
    title: str
    category: Category
    risk_level: PatchRiskLevel = PatchRiskLevel.SAFE_AUTO
    target_url: str = "/"
    target_file: str = "index.html"
    operation: PatchOperation = PatchOperation.REPLACE
    before_snippet: Optional[str] = None
    after_snippet: str
    explanation: str
    confidence: float = 0.95
    approval_status: PatchApprovalStatus = PatchApprovalStatus.PENDING
    approver: Optional[str] = None
    approved_at: Optional[str] = None
    applied_via: Optional[str] = None       # e.g., "wordpress", "github", "manual"
    applied_at: Optional[str] = None
    pr_url: Optional[str] = None            # for GitHub PRs
    pr_number: Optional[int] = None
    verification_status: VerificationStatus = VerificationStatus.PROVISIONAL
    verification_notes: Optional[str] = None
    citation_score_delta: Optional[int] = None
    metadata_payload: Dict[str, Any] = Field(default_factory=dict)
    is_blocked: bool = False
    blocked_reason: Optional[str] = None
    required_evidence: Optional[str] = None
    assignee_id: Optional[str] = None
    assigned_by: Optional[str] = None
    assigned_at: Optional[str] = None
    due_date: Optional[str] = None
    retest_history: List[Dict[str, Any]] = Field(default_factory=list)
    version: int = 1
    version_history: List[Dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _evidence_derived_confidence(self) -> "RemediationPatch":
        # Confidence follows applicability and evidence; a typed-in value is only an upper bound.
        from app.domain.evidence.confidence_policy import patch_confidence
        derived = patch_confidence(
            requested=self.confidence,
            is_blocked=self.is_blocked,
            after_snippet=self.after_snippet,
            before_snippet=self.before_snippet,
            verified=self.verification_status == VerificationStatus.VERIFIED,
        )
        if derived != self.confidence:
            object.__setattr__(self, "confidence", derived)
        return self

    @property
    def assigned_to(self) -> Optional[str]:
        return self.assignee_id

class Integration(BaseModel):
    integration_id: str
    org_id: str
    workspace_id: Optional[str] = None
    provider: ConnectorType = ConnectorType.GENERIC
    name: str
    target_url: str
    status: ConnectorHealthStatus = ConnectorHealthStatus.CONNECTED
    scopes: List[str] = Field(default_factory=list)
    repository: Optional[str] = None       # e.g. "acme/website" for GitHub
    branch: Optional[str] = "main"
    created_at: str
    last_synced_at: Optional[str] = None
    error_message: Optional[str] = None
    settings: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("org_id")
    @classmethod
    def check_org_id(cls, v: str) -> str:
        return validate_tenant_org_id(v, required=True)

    @field_validator("workspace_id")
    @classmethod
    def check_workspace_id(cls, v: Optional[str]) -> Optional[str]:
        return validate_tenant_workspace_id(v, required=False)


class RoiInput(BaseModel):
    avg_deal_size_inr: Optional[float] = None
    monthly_visitors: Optional[int] = None
    current_conversion_rate: Optional[float] = None
    expected_traffic_lift_pct: Optional[float] = None
    expected_cro_lift_pct: Optional[float] = None

class RoiEstimate(BaseModel):
    is_available: bool = True
    status: str = "AVAILABLE"
    message: Optional[str] = None
    monthly_visitors: Optional[int] = None
    avg_deal_size_inr: Optional[float] = None
    current_monthly_leads: Optional[int] = None
    current_annual_revenue_inr: Optional[float] = None
    projected_annual_revenue_inr: Optional[float] = None
    annual_upside_inr: Optional[float] = None
    roi_multiple: Optional[float] = None
    high_impact_opportunities: List[str] = Field(default_factory=list)
    methodology: str = "Dristik AI Intent & Value-Lift Attribution Matrix"
    missing_inputs: List[str] = Field(default_factory=list)

class VerificationResult(BaseModel):
    patch_id: str
    target_url: str
    is_resolved: bool = False
    verified_at: str
    details: str
    status: str = "PENDING_VERIFICATION"
    before_score: Optional[int] = None
    after_score: Optional[int] = None
    score_delta: Optional[int] = None
    live_at: Optional[str] = None  # when the fix went live (GitHub: merge time), the outcome pivot

class VerificationCheckItem(BaseModel):
    name: str
    passed: bool
    detail: str

class RemediationVerificationReport(BaseModel):
    verification_id: str
    finding_id: str
    analysis_id: Optional[str] = None
    target_url: str
    stage: str = "PENDING"  # "PENDING" -> "RECRAWL" -> "RECHECK" -> "COMPARE" -> "CERTIFIED"
    status: str = "PENDING"  # "RESOLVED", "PARTIALLY_RESOLVED", "FAILED_RECHECK", "FAILED_RECRAWL", "INCONCLUSIVE", "PENDING"
    before_state: str
    after_state: str
    checks: List[VerificationCheckItem] = Field(default_factory=list)
    passed_checks_count: int = 0
    total_checks_count: int = 0
    score_delta: Optional[float] = None
    score_delta_is_measured: bool = False
    technical_verification: str = "not_measured"
    visibility_verification: str = "not_measured"
    business_verification: str = "not_measured"
    verification_scope_note: str = (
        "A resolved technical check is not a change in AI citations, search traffic, or revenue. "
        "The evidence seal is a content hash of this verification record, not proof that the analysis is correct."
    )
    verified_at: str
    evidence_seal: str
    certified_by: Optional[str] = None
    recrawl_status_code: Optional[int] = None
    recrawl_ttfb_ms: Optional[float] = None
    recrawl_content_type: Optional[str] = None

class CroEvidenceDissection(BaseModel):
    observed_facts: List[str] = Field(default_factory=list) # e.g. ["No pricing information found.", "CTA text = 'REQUEST CUSTOM BUILD'"]
    inferred_impact: str = "" # e.g. "This may increase qualification friction for self-serve visitors."
    requires_analytics: Dict[str, str] = Field(default_factory=lambda: {
        "actual_abandonment_rate": "UNKNOWN (Requires GA4 connector)",
        "cta_conversion_rate": "UNKNOWN (Requires GA4 events / PostHog)",
        "form_completion_rate": "UNKNOWN (Requires CRM / Analytics connector)",
    })
    analytics_connected: bool = False
    grounded_metrics: Optional[Dict[str, Any]] = None # If connected, holds measured numbers


class OutcomeImpact(BaseModel):
    outcome: str
    level: ImpactLevel = ImpactLevel.MEDIUM


class FindingCalibratedImpact(BaseModel):
    """Technical severity, business impact, confidence, and blocking are independent."""
    technical_severity: Severity = Severity.MEDIUM
    business_impact: ImpactLevel = ImpactLevel.MEDIUM
    business_impact_label: str = "Medium"
    confidence: float = 0.85
    confidence_band: ConfidenceBand = ConfidenceBand.MEDIUM
    is_blocking: bool = False
    blocks: List[str] = Field(default_factory=list)
    blocking_reason: Optional[str] = None
    affected_outcomes: List[OutcomeImpact] = Field(default_factory=list)


class SubObservation(BaseModel):
    observation_id: str
    title: str
    description: Optional[str] = None
    selector: Optional[str] = None
    snippet: Optional[str] = None
    url: Optional[str] = None
    severity: Optional[Severity] = None
    category: Optional[Category] = None
    evidence_refs: List[str] = Field(default_factory=list)


class GroundedRecommendation(BaseModel):
    """
    Layer 4 — Grounded Recommendation.
    Prescriptive action synthesized by LLM/reasoner, strictly anchored to underlying finding and evidence.
    Cannot manufacture underlying website facts.
    """
    recommendation_id: str
    underlying_finding_id: str
    underlying_evidence_ids: List[str] = Field(default_factory=list)
    what_to_change: str = Field(..., description="Actionable change instruction")
    why: str = Field(..., description="Causal reason and impact explanation")
    how_to_change: str = Field(..., description="Concrete implementation guidance")
    example: Optional[str] = Field(default=None, description="Concrete code snippet or content example")
    target_file: Optional[str] = None
    responsible_role: str = Field(default="Developer", description="developer, seo_specialist, content_editor, analytics_owner")
    estimated_effort: str = Field(default="Low (< 2 hours)", description="Estimated effort e.g. Low (< 2 hours), Medium (1 day)")
    dependencies: List[str] = Field(default_factory=list, description="Implementation prerequisites")
    priority_rationale: Optional[str] = Field(default=None, description="Technical rationale for priority assignment")
    acceptance_criteria: Optional[str] = Field(default=None, description="Testable condition verifying resolution")
    verification_command: Optional[str] = Field(default=None, description="Concrete runnable test command (e.g. curl or selector)")


class DerivedMetric(BaseModel):
    """
    Layer 3 — Derived Intelligence Metric.
    Every derived metric must carry: formula, input evidence, algorithm version, and timestamp.
    """
    metric_id: str
    name: str = Field(..., description="e.g. topic_coverage, entity_consistency, intent_coverage, information_gain, citation_readiness")
    score: float = Field(..., ge=0.0, le=100.0, description="Normalized score 0-100")
    formula: str = Field(..., description="Explicit mathematical or deterministic formula expression")
    input_evidence_ids: List[str] = Field(default_factory=list, description="IDs of backing Layer 1 machine observations")
    algorithm_version: str = Field(default="dristik_v2.1", description="Version of derivation algorithm")
    timestamp: str = Field(default_factory=lambda: datetime.utcnow().isoformat())
    details: Dict[str, Any] = Field(default_factory=dict)


class ClaimLedgerEntry(BaseModel):
    """
    Phase 2 — Claim Ledger Record.
    Every factual statement in the report is indexed with provenance and confidence.
    """
    claim_id: str
    claim: str
    source_type: ClaimSourceType = ClaimSourceType.OBSERVED
    evidence_ids: List[str] = Field(default_factory=list)
    confidence: float = 0.0
    scope: str = "unspecified"
    created_by: str = "system"
    timestamp: str = ""
    is_valid_fact: bool = False
    rejection_reason: Optional[str] = None


class ClaimLedger(BaseModel):
    """
    Claim ledger whose certification flag is derived conservatively from its entries.
    Certification requires a trusted verifier to confirm evidence IDs resolve in the
    owning audit store. This schema cannot perform that lookup itself.
    """
    ledger_id: str
    run_id: str
    entries: List[ClaimLedgerEntry] = Field(default_factory=list)
    certified_zero_fake: bool = False
    rejected_unsupported_count: int = 0
    evidence_resolution_verified: bool = False

    @model_validator(mode="after")
    def derive_certification_state(self) -> "ClaimLedger":
        entries_are_supported = self.evidence_resolution_verified and bool(self.entries) and all(
            entry.is_valid_fact
            and bool(entry.evidence_ids)
            and bool(entry.timestamp.strip())
            and entry.scope.strip().lower() not in {"", "unspecified", "site_wide"}
            and 0 < entry.confidence <= 1
            for entry in self.entries
        )
        # Never trust a caller-provided True flag without passing the minimum gate.
        self.certified_zero_fake = (
            entries_are_supported and self.rejected_unsupported_count == 0
        )
        return self


class Finding(BaseModel):
    finding_id: str
    org_id: Optional[str] = None
    workspace_id: Optional[str] = None
    mission_id: Optional[str] = None

    @field_validator("org_id")
    @classmethod
    def check_finding_org_id(cls, v: Optional[str]) -> Optional[str]:
        return validate_tenant_org_id(v, required=False)

    @field_validator("workspace_id")
    @classmethod
    def check_finding_workspace_id(cls, v: Optional[str]) -> Optional[str]:
        return validate_tenant_workspace_id(v, required=False)

    category: Category
    subcategory: Optional[str] = None
    affected_urls: List[str] = Field(default_factory=list)
    expected_condition: Optional[str] = None
    dependencies: List[str] = Field(default_factory=list)
    status: FindingStatus = FindingStatus.OPEN
    owner: Optional[str] = "Engineering"
    severity: Severity
    classification: FindingClassification = FindingClassification.VERIFIED_DEFECT
    calibrated_impact: Optional[FindingCalibratedImpact] = None
    root_cause_id: Optional[str] = None
    sub_observations: List[str] = Field(default_factory=list)
    detailed_observations: List[SubObservation] = Field(default_factory=list)
    title: str = ""
    description: str = ""
    evidence: List[FindingEvidence] = Field(default_factory=list)
    evidence_refs: List[str] = Field(default_factory=list)
    evidence_ids: List[str] = Field(default_factory=list)
    evidence_ref_objects: List[EvidenceRef] = Field(default_factory=list)
    rule_id: Optional[str] = None
    confidence: float = Field(default=0.90, ge=0.0, le=1.0)
    confidence_label: EvidenceConfidence = EvidenceConfidence.STRONG
    impact: int = Field(default=5, ge=1, le=10)
    effort: int = Field(default=5, ge=1, le=10)
    priority: int = Field(default=5, ge=1, le=10)
    recommendation: str = ""
    grounded_recommendation: Optional[GroundedRecommendation] = None
    reasoning: Optional[str] = None
    business_impact: Optional[str] = None
    business_impact_level: Optional[str] = None  # HIGH, MEDIUM, LOW, UNKNOWN (independent of technical severity)
    verification_status: VerificationStatus = VerificationStatus.PROVISIONAL
    verification_notes: Optional[str] = None
    release_status: ReleaseStatus = ReleaseStatus.PENDING_APPROVAL
    approver: Optional[str] = None
    policy_pack: str = "enterprise_web_intel_v4"
    code_patch: Optional[CodePatch] = None
    provenance_hash: Optional[str] = None
    source_integrity_label: SourceIntegrityLabel = SourceIntegrityLabel.NOT_APPLICABLE
    claim_family: Optional[ClaimFamily] = None
    routed_to: Optional[str] = None
    finding: str = ""
    confidence_rubric: RubricConfidence = RubricConfidence.LIKELY
    confidence_basis: str = ""
    materiality: Materiality = Materiality.MINOR
    source_agreement: int = 0
    adversarial_reviewed: bool = False
    production_mode: Optional[str] = None  # code_measured | model_judgment
    verified_by: Optional[str] = None  # code_check | ai_critic
    held_from_executive: bool = False
    claim_refs: List[str] = Field(default_factory=list)
    agent_id: Optional[str] = None
    why_it_matters: Optional[str] = Field(
        default=None,
        description="Plain-language explanation of the commercial / UX / SEO consequence of this finding for a non-technical stakeholder."
    )
    validation_criteria: Optional[str] = Field(
        default=None,
        description="Concrete, checkable acceptance condition that must be true after remediation is applied. Written as a present-tense assertion."
    )
    remediation_verification: Optional[RemediationVerificationReport] = None
    retest_history: List[RemediationVerificationReport] = Field(default_factory=list)
    assignee_id: Optional[str] = None
    assigned_by: Optional[str] = None
    assigned_at: Optional[str] = None
    due_date: Optional[str] = None
    linked_consequences: List[Dict[str, Any]] = Field(default_factory=list)
    resolution_status: str = "OPEN"  # "OPEN", "RESOLVED", "VERIFYING", "REGRESSED"
    evidence_class: EvidenceClass = EvidenceClass.OBSERVED
    evidence_subtype: Optional[str] = "DOM"
    epistemic_level: Optional[str] = None
    evidence_scope: Optional[str] = None
    scope_hit_count: Optional[int] = None
    scope_sample_size: Optional[int] = None
    cro_dissection: Optional[CroEvidenceDissection] = None
    surfaces_affected: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Consolidated surfaces affected by this root-cause defect (e.g. [{'surface': 'H1 Heading', 'url': '/', 'selector': 'h1'}])"
    )
    # Zero-Fabrication Evidence Contract (v3)
    scope: Optional[str] = None
    affected_url_count: Optional[int] = None
    observed_value: Optional[str] = None
    diagnosis: Optional[str] = None
    recommended_action: Optional[str] = None
    first_detected_at: Optional[str] = None
    last_verified_at: Optional[str] = None
    source_method: Optional[str] = None
    limitations: Optional[str] = None
    deduplication_key: Optional[str] = None

    # Industry-Standard SEO Diagnostic Specification Fields
    audit_id: Optional[str] = None
    audit_run_id: Optional[str] = None
    is_root_cause: bool = True
    finding_title: Optional[str] = None
    concise_summary: Optional[str] = None
    detailed_diagnosis: Optional[str] = None
    business_context: Optional[str] = None
    affected_templates: List[str] = Field(default_factory=list)
    evidence_references: List[str] = Field(default_factory=list)
    evidence_source: Optional[str] = None
    evidence_timestamp: Optional[str] = None
    observed_values: Optional[Any] = None
    expected_or_reference_behavior: Optional[str] = None
    scope_classification: Optional[str] = None  # PAGE_VERIFIED, SAMPLE_VERIFIED, SITE_INFERRED, NOT_MEASURED, NOT_APPLICABLE
    sample_size: Optional[int] = None
    affected_sample_count: Optional[int] = None
    affected_percentage: Optional[float] = None
    root_cause: Optional[str] = None
    secondary_symptoms: List[str] = Field(default_factory=list)
    recommended_solution: Optional[str] = None
    implementation_steps: List[str] = Field(default_factory=list)
    relevant_code_or_configuration_example: Optional[str] = None
    implementation_dependencies: List[str] = Field(default_factory=list)
    acceptance_criteria: Optional[str] = None
    verification_method: Optional[str] = None
    data_limitations: Optional[str] = None
    estimated_effort: Optional[str] = None
    raw_observation: Optional[str] = None
    difference_observed_expected: Optional[str] = None
    technical_explanation: Optional[str] = None
    user_experience_impact: Optional[str] = None
    risk_of_inaction: Optional[str] = None
    implementation_detail: Optional[str] = None
    change_history: List[Dict[str, Any]] = Field(default_factory=list)

    # Master Standard Causal Reasoning & Integrity Fields
    causal_mechanism: Optional[str] = None
    alternative_explanations: List[str] = Field(default_factory=list)
    diagnostic_gap: Optional[str] = None
    outcome_metric: Optional[str] = None
    severity_justification: Optional[str] = None
    root_cause_status: str = "confirmed"  # confirmed, strongly_supported, hypothesized, diagnostic_gap

    # Canonical 5-Point Pipeline Fields (Single Source of Truth across all 6 PDFs)
    owning_chapter: Optional[str] = Field(
        default=None,
        description="Single canonical chapter that renders this finding in full (seo, geo, aeo, cro, crawl).",
    )
    algo_trace: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Structured rule engine trace rows: [{rule_id, input, threshold, observed, status}].",
    )
    ai_understanding: Optional[str] = Field(
        default=None,
        description="Block 3: 2-3 sentences explaining what the AI believes is happening and why.",
    )
    ai_analysis: Optional[str] = Field(
        default=None,
        description="Block 4: 3-5 sentences covering business impact, root cause, confidence, and what is unknown.",
    )
    fix_prompt: Optional[str] = Field(
        default=None,
        description="Block 5: Paste-ready Claude Code / Cursor fix prompt (<= 60 words).",
    )
    quality_gate: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Quality control outcome (finding_quality.v1): APPROVED | NEEDS_REVISION | INSUFFICIENT_EVIDENCE | "
                    "REJECTED | MANUAL_REVIEW_REQUIRED, with the eight standard checks and the independent verification method.",
    )
    structured_analysis: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "Standard finding analysis (finding_analysis.v2), same shape for all pillars: problem, observation, "
            "evidence [{evidence_id, proves, does_not_prove}], diagnosis, root_cause, business_context, "
            "impact {observed, measured, potential}, recommendation, implementation {steps, code_or_copy}, "
            "expected_outcome, verification {retest, steps, cannot_verify_without}, limitations, "
            "confidence {level, explanation}, critique, priority."
        ),
    )
    fix_verification: Optional[Dict[str, Any]] = Field(
        default=None,
        description=(
            "Fix check before display: {status: verified|revised|needs_manual_check|unchecked|ai_unavailable, "
            "checks: [str], risks: [str], problems: [str], notes: str}."
        ),
    )
    connector_effect: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Connector verdict: {resolves_issue: YES|PARTIAL|CANNOT_CONFIRM, needs_connector: str|None, why: str}.",
    )
    verified_state: str = Field(
        default="UNVERIFIED",
        description="Canonical verification state: VERIFIED | UNVERIFIED | UNMEASURED.",
    )

    # Mandatory Plain-English Structured Fields
    plain_english_summary: Optional[str] = Field(default=None, description="Everyday language explanation for business owners.")
    what_was_checked: Optional[str] = Field(default=None, description="The test Dristik actually performed.")
    observed_result: Optional[str] = Field(default=None, description="The measured or observed result.")
    who_affected: Optional[str] = Field(default=None, description="Who is affected: Visitors, Business Owners, Search Engines, AI Engines, Developers.")
    developer_instructions: Optional[str] = Field(default=None, description="Technical implementation details, separated from plain-English explanation.")
    verification_steps: List[str] = Field(default_factory=list, description="Concrete retest steps required to verify the fix.")
    scope_status: Optional[str] = Field(default=None, description="PAGE_VERIFIED, SAMPLE_VERIFIED, DOMAIN_WIDE, NOT_MEASURED.")
    expected_outcome: Optional[str] = Field(default=None, description="Plausible qualitative outcome or evidence-backed quantitative estimate. Never guaranteed traffic/rankings.")
    responsible_role: Optional[str] = Field(default=None, description="Assigned role: Developer, SEO Specialist, Content Editor, Analytics Owner")
    verification_command: Optional[str] = Field(default=None, description="Concrete runnable retest command (e.g. curl or selector test)")
    priority_rationale: Optional[str] = Field(default=None, description="Causal justification for the assigned priority level")

    # v2: Lifecycle and display fields
    lifecycle_state: FindingLifecycle = Field(
        default=FindingLifecycle.OPEN,
        description="Current lifecycle stage of this finding in the canonical registry."
    )
    confidence_display_label: Optional[str] = Field(
        default=None,
        description="Customer-facing confidence label. Never exposes 'GUESSING'. "
                    "Auto-derived from confidence_rubric.customer_label if not set explicitly."
    )

    def get_confidence_display(self) -> str:
        """Return the customer-facing confidence label, never GUESSING."""
        if self.confidence_display_label:
            return self.confidence_display_label
        rubric = self.confidence_rubric
        if hasattr(rubric, "customer_label"):
            return rubric.customer_label
        return str(rubric.value) if rubric else "Unknown"

    @property
    def id(self) -> str:
        return self.finding_id

    @model_validator(mode="after")
    def sync_evidence_ids_and_refs(self) -> "Finding":
        if self.finding_title and not self.title:
            self.title = self.finding_title
        elif self.title and not self.finding_title:
            self.finding_title = self.title

        if self.concise_summary and not self.description:
            self.description = self.concise_summary
        elif self.description and not self.concise_summary:
            self.concise_summary = self.description

        if self.detailed_diagnosis and not self.diagnosis:
            self.diagnosis = self.detailed_diagnosis
        elif self.diagnosis and not self.detailed_diagnosis:
            self.detailed_diagnosis = self.diagnosis

        if self.technical_explanation and not self.detailed_diagnosis:
            self.detailed_diagnosis = self.technical_explanation
            self.diagnosis = self.technical_explanation
        elif self.detailed_diagnosis and not self.technical_explanation:
            self.technical_explanation = self.detailed_diagnosis

        if self.raw_observation and not self.observed_value:
            self.observed_value = self.raw_observation
        elif self.observed_value and not self.raw_observation:
            self.raw_observation = self.observed_value

        if self.difference_observed_expected and not self.diagnosis:
            self.diagnosis = self.difference_observed_expected
        elif self.diagnosis and not self.difference_observed_expected:
            self.difference_observed_expected = self.diagnosis

        if self.user_experience_impact and not self.business_context:
            self.business_context = self.user_experience_impact
        elif self.business_context and not self.user_experience_impact:
            self.user_experience_impact = self.business_context

        if self.recommended_solution and not self.recommendation:
            self.recommendation = self.recommended_solution
        elif self.recommendation and not self.recommended_solution:
            self.recommended_solution = self.recommendation

        if self.evidence_ids and not self.evidence_refs:
            self.evidence_refs = list(self.evidence_ids)
        elif self.evidence_refs and not self.evidence_ids:
            self.evidence_ids = list(self.evidence_refs)

        if self.evidence_references and not self.evidence_refs:
            self.evidence_refs = list(self.evidence_references)
        elif self.evidence_refs and not self.evidence_references:
            self.evidence_references = list(self.evidence_refs)

        if self.scope and not self.evidence_scope:
            self.evidence_scope = self.scope
        elif self.evidence_scope and not self.scope:
            self.scope = self.evidence_scope

        if self.scope_classification and not self.scope:
            self.scope = self.scope_classification
            self.evidence_scope = self.scope_classification
        elif self.scope and not self.scope_classification:
            self.scope_classification = self.scope

        if self.sample_size is not None and self.scope_sample_size is None:
            self.scope_sample_size = self.sample_size
        elif self.scope_sample_size is not None and self.sample_size is None:
            self.sample_size = self.scope_sample_size

        if self.affected_sample_count is not None and self.scope_hit_count is None:
            self.scope_hit_count = self.affected_sample_count
        elif self.scope_hit_count is not None and self.affected_sample_count is None:
            self.affected_sample_count = self.scope_hit_count

        if self.recommended_action and not self.recommendation:
            self.recommendation = self.recommended_action
        elif self.recommendation and not self.recommended_action:
            self.recommended_action = self.recommendation

        if self.recommended_solution and not self.recommendation:
            self.recommendation = self.recommended_solution
        elif self.recommendation and not self.recommended_solution:
            self.recommended_solution = self.recommendation

        if self.diagnosis and not self.description:
            self.description = self.diagnosis
        elif self.description and not self.diagnosis:
            self.diagnosis = self.description

        # Backfill and deduplicate affected_urls from validated evidence, detailed_observations, and surfaces_affected
        seen_urls: List[str] = []
        for u in list(self.affected_urls or []):
            if isinstance(u, str) and u.strip() and u.strip() not in seen_urls:
                seen_urls.append(u.strip())
        for ev in list(self.evidence or []):
            ev_url = getattr(ev, "url", None) if not isinstance(ev, dict) else ev.get("url")
            if isinstance(ev_url, str) and ev_url.strip() and ev_url.strip() not in seen_urls:
                seen_urls.append(ev_url.strip())
            if not isinstance(ev, dict):
                ev_id = getattr(ev, "evidence_id", None)
                if isinstance(ev_id, str) and ev_id.strip() and ev_id.strip() not in self.evidence_ids:
                    self.evidence_ids.append(ev_id.strip())
                if isinstance(ev_id, str) and ev_id.strip() and ev_id.strip() not in self.evidence_refs:
                    self.evidence_refs.append(ev_id.strip())
        for obs in list(self.detailed_observations or []):
            obs_url = getattr(obs, "url", None) if not isinstance(obs, dict) else obs.get("url")
            if isinstance(obs_url, str) and obs_url.strip() and obs_url.strip() not in seen_urls:
                seen_urls.append(obs_url.strip())
        for surf in list(self.surfaces_affected or []):
            surf_url = surf.get("url") if isinstance(surf, dict) else getattr(surf, "url", None)
            if isinstance(surf_url, str) and surf_url.strip() and surf_url.strip() not in seen_urls:
                seen_urls.append(surf_url.strip())
        self.affected_urls = seen_urls

        if self.affected_urls:
            self.affected_url_count = len(self.affected_urls)
        elif self.affected_url_count is None:
            self.affected_url_count = 0

        if self.affected_sample_count is None and self.affected_urls:
            self.affected_sample_count = len(self.affected_urls)
        elif self.affected_sample_count == 0 and self.affected_urls:
            self.affected_sample_count = len(self.affected_urls)
        if self.scope_hit_count is None and self.affected_sample_count is not None:
            self.scope_hit_count = self.affected_sample_count
        elif self.scope_hit_count == 0 and self.affected_urls:
            self.scope_hit_count = len(self.affected_urls)

        if self.affected_percentage is None and self.sample_size and self.affected_sample_count is not None:
            self.affected_percentage = round((self.affected_sample_count / max(1, self.sample_size)) * 100.0, 1)

        if self.acceptance_criteria and not self.validation_criteria:
            self.validation_criteria = self.acceptance_criteria
        elif self.validation_criteria and not self.acceptance_criteria:
            self.acceptance_criteria = self.validation_criteria

        if self.data_limitations and not self.limitations:
            self.limitations = self.data_limitations
        elif self.limitations and not self.data_limitations:
            self.data_limitations = self.limitations

        if self.observed_values is not None and self.observed_value is None:
            self.observed_value = str(self.observed_values)
        elif self.observed_value is not None and self.observed_values is None:
            self.observed_values = self.observed_value

        if self.expected_or_reference_behavior and not self.expected_condition:
            self.expected_condition = self.expected_or_reference_behavior
        elif self.expected_condition and not self.expected_or_reference_behavior:
            self.expected_or_reference_behavior = self.expected_condition

        if self.implementation_dependencies and not self.dependencies:
            self.dependencies = list(self.implementation_dependencies)
        elif self.dependencies and not self.implementation_dependencies:
            self.implementation_dependencies = list(self.dependencies)

        if self.root_cause and not self.root_cause_id:
            self.root_cause_id = self.root_cause
        elif self.root_cause_id and not self.root_cause:
            self.root_cause = self.root_cause_id

        if self.business_context and not self.why_it_matters:
            self.why_it_matters = self.business_context
        elif self.why_it_matters and not self.business_context:
            self.business_context = self.why_it_matters

        # Plain-English Auto-Sync
        if self.observed_result and not self.description:
            self.description = self.observed_result
        elif self.description and not self.observed_result:
            self.observed_result = self.description

        if self.plain_english_summary and not self.why_it_matters:
            self.why_it_matters = self.plain_english_summary
        elif self.why_it_matters and not self.plain_english_summary:
            self.plain_english_summary = self.why_it_matters

        if self.business_impact and not self.why_it_matters:
            self.why_it_matters = self.business_impact
        elif self.why_it_matters and not self.business_impact:
            self.business_impact = self.why_it_matters

        if self.scope_status and not self.scope:
            self.scope = self.scope_status
        elif self.scope and not self.scope_status:
            self.scope_status = self.scope

        if self.developer_instructions and not self.implementation_detail:
            self.implementation_detail = self.developer_instructions
        elif self.implementation_detail and not self.developer_instructions:
            self.developer_instructions = self.implementation_detail

        if not self.verification_steps and self.validation_criteria:
            self.verification_steps = [self.validation_criteria]

        if not self.deduplication_key:
            cat_name = self.category.value if hasattr(self.category, "value") else str(self.category)
            self.deduplication_key = f"{cat_name}:{self.title.lower().strip()}"

        if not self.business_impact_level:
            if self.calibrated_impact and getattr(self.calibrated_impact, "business_impact", None):
                self.business_impact_level = str(getattr(self.calibrated_impact.business_impact, "value", self.calibrated_impact.business_impact)).upper()
            elif self.impact >= 8:
                self.business_impact_level = "HIGH"
            elif self.impact >= 4:
                self.business_impact_level = "MEDIUM"
            elif self.impact >= 1:
                self.business_impact_level = "LOW"
            else:
                self.business_impact_level = "UNKNOWN"

        if self.root_cause and "template markup or http configuration omission" in self.root_cause.lower():
            self.root_cause = (
                "Root cause not confirmed. The observed defect is present in the rendered page, "
                "but the responsible template or deployment configuration has not been isolated."
            )
            self.root_cause_status = "diagnostic_gap"

        aff_urls = [u for u in (self.affected_urls or []) if u]
        ev_cnt = len(self.evidence_ids or self.evidence_refs or self.evidence or [])
        if len(aff_urls) > 1 and ev_cnt > 0:
            ev_urls = {getattr(ev, "url", None) for ev in (self.evidence or []) if getattr(ev, "url", None)}
            verified_url_cnt = len(ev_urls) if ev_urls else min(ev_cnt, len(aff_urls))
            if verified_url_cnt < len(aff_urls):
                self.scope = "SAMPLE_VERIFIED"
                self.scope_status = "SAMPLE_VERIFIED"
                self.scope_classification = "SAMPLE_VERIFIED"
                disclosure = (
                    f"Sample verified on {verified_url_cnt} of {len(aff_urls)} affected URLs; "
                    "remaining URLs extrapolated from shared template/pattern."
                )
                existing_lim = (self.limitations or "").strip()
                if "sample verified on" not in existing_lim.lower():
                    self.limitations = f"{existing_lim} {disclosure}".strip() if existing_lim else disclosure
                    self.data_limitations = self.limitations

        return self

    def to_developer_ticket(self) -> dict[str, Any]:
        """Export finding as a consulting-grade 11-part diagnostic + Jira/Linear/Markdown payload."""
        sev_str = self.severity.value if hasattr(self.severity, "value") else str(self.severity)
        cat_str = self.category.value if hasattr(self.category, "value") else str(self.category)
        status_str = self.status.value if hasattr(self.status, "value") else str(self.status)
        root_cause_text = self.root_cause or (
            "Root cause not confirmed. The observed defect is present in the rendered page, "
            "but the responsible template or deployment configuration has not been isolated."
        )
        sections_11 = {
            "01_what_was_found": self.observed_result or self.description or self.title,
            "02_what_does_this_mean": self.plain_english_summary or self.concise_summary or self.description,
            "03_why_does_it_matter": self.why_it_matters or self.business_impact or "Potential search/UX impact.",
            "04_where_was_it_found": list(self.affected_urls),
            "05_root_cause": root_cause_text,
            "06_recommended_solution": self.recommended_solution or self.recommendation,
            "07_developer_implementation": self.developer_instructions or self.implementation_detail or self.recommendation,
            "08_acceptance_criteria": self.acceptance_criteria or self.validation_criteria or "Verified resolved on re-crawl.",
            "09_retest_procedure": list(self.verification_steps) or [self.verification_command or "Re-crawl affected URLs and verify assertion passes."],
            "10_confidence_and_limitations": self.limitations or f"Confidence: {self.get_confidence_display()} ({self.scope or 'SAMPLE_VERIFIED'})",
            "11_expected_outcome": self.expected_outcome or "Resolves verified defect without promising unmeasured revenue or ranking lift.",
        }
        md_lines = [
            f"# [{sev_str}] {self.title} (`{self.finding_id}`)",
            f"- **Technical Severity:** {sev_str} | **Business Impact:** {self.business_impact_level or 'MEDIUM'} | **Status:** {status_str}",
            f"- **Owner:** {self.owner or 'Engineering'} | **Estimated Effort:** {self.estimated_effort or f'{self.effort} pts (estimate)'}",
            f"- **Affected URLs ({len(self.affected_urls)}):** {', '.join(self.affected_urls[:5]) or 'N/A'}",
            f"\n## 1. What Was Found\n{sections_11['01_what_was_found']}",
            f"\n## 2. Root Cause\n{sections_11['05_root_cause']}",
            f"\n## 3. Recommended Solution & Implementation\n{sections_11['07_developer_implementation']}",
            f"\n## 4. Acceptance Criteria & Retest\n- {sections_11['08_acceptance_criteria']}",
        ]
        return {
            "finding_id": self.finding_id,
            "title": self.title,
            "category": cat_str,
            "technical_severity": sev_str,
            "business_impact": self.business_impact_level or "MEDIUM",
            "status": status_str,
            "owner": self.owner or "Engineering",
            "estimated_effort": self.estimated_effort or f"{self.effort} pts (estimate)",
            "affected_urls": list(self.affected_urls),
            "evidence_ids": list(self.evidence_ids or self.evidence_refs),
            "sections": sections_11,
            "jira_payload": {
                "summary": f"[{sev_str}] {self.title}",
                "issuetype": {"name": "Bug" if sev_str in ("CRITICAL", "HIGH") else "Task"},
                "priority": {"name": "Highest" if sev_str == "CRITICAL" else ("High" if sev_str == "HIGH" else "Medium")},
                "labels": ["dristik-audit", cat_str.lower()],
                "description": "\n".join(md_lines),
            },
            "linear_payload": {
                "title": f"[{sev_str}] {self.title}",
                "priority": 1 if sev_str == "CRITICAL" else (2 if sev_str == "HIGH" else 3),
                "description": "\n".join(md_lines),
            },
            "markdown": "\n".join(md_lines),
            "qa_checklist": [
                sections_11["08_acceptance_criteria"],
                *sections_11["09_retest_procedure"],
            ],
        }

    def to_layer2_json(self) -> dict[str, Any]:
        """Layer 2 canonical JSON schema: finding_id, rule_id, evidence_ids, confidence."""
        conf_str = "certain" if self.confidence >= 0.99 or str(self.confidence_rubric).upper() in ["VERIFIED", "CERTAIN", "RUBRICCONFIDENCE.VERIFIED"] else "high"
        return {
            "finding_id": self.finding_id,
            "rule_id": self.rule_id or "RULE_CUSTOM_001",
            "evidence_ids": list(self.evidence_ids or self.evidence_refs or []),
            "confidence": conf_str,
        }

    def emission_contract(self) -> dict:
        """Exact agent-emission schema required of every finding."""
        return {
            "finding": self.finding or self.title,
            "evidence": list(self.evidence_refs or []),
            "confidence": self.confidence_rubric.value if hasattr(self.confidence_rubric, "value") else str(self.confidence_rubric),
            "confidence_basis": self.confidence_basis,
            "materiality": self.materiality.value if hasattr(self.materiality, "value") else str(self.materiality),
            "source_agreement": int(self.source_agreement or 0),
        }

    @property
    def recommended_fix(self) -> str:
        return self.recommended_action or self.recommendation or ""


class AuditFinding(BaseModel):
    id: str
    audit_run_id: str = ""
    discipline: str = "SEO"
    category: str = "TECHNICAL_SEO"
    title: str
    description: str = ""
    severity: str = "HIGH"
    confidence: str = "HIGH"
    evidence_status: str = "OBSERVED"
    verification_status: str = "OBSERVED"
    affected_urls: List[str] = Field(default_factory=list)
    evidence_ids: List[str] = Field(default_factory=list)
    root_cause: Optional[str] = None
    root_cause_confidence: Optional[str] = None
    business_impact: Optional[str] = None
    impact_basis: Optional[str] = "INFERRED"
    recommended_fix: str = ""
    owner: Optional[str] = "Engineering"
    estimated_effort: Optional[str] = "MEDIUM"
    acceptance_criteria: List[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    model_config = ConfigDict(extra="ignore")

    def to_finding(self) -> "Finding":
        from app.domain.enums import Severity, Category
        sev = getattr(Severity, self.severity.upper(), Severity.MEDIUM)
        cat = getattr(Category, self.category.upper(), Category.TECHNICAL_SEO)
        return Finding(
            finding_id=self.id,
            audit_run_id=self.audit_run_id,
            audit_id=self.audit_run_id,
            title=self.title,
            description=self.description,
            severity=sev,
            category=cat,
            affected_urls=self.affected_urls,
            evidence_ids=self.evidence_ids,
            recommendation=self.recommended_fix,
            recommended_action=self.recommended_fix,
            root_cause_id=self.root_cause,
            business_impact=self.business_impact,
            owner=self.owner,
            validation_criteria="; ".join(self.acceptance_criteria) if self.acceptance_criteria else None,
        )


class ClaimEvidenceLink(BaseModel):
    link_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    claim_id: str
    evidence_id: str
    audit_run_id: Optional[str] = None
    support_role: str = "PRIMARY"  # PRIMARY, CORROBORATING, CONTRADICTING
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class Claim(BaseModel):
    id: str
    claim_id: Optional[str] = None
    audit_run_id: Optional[str] = None
    agent_id: str = "orchestrator"
    statement: str
    claim_text: Optional[str] = None
    claim_type: Any = ClaimType.OBSERVED
    category: Optional[Category] = None
    scope: Optional[str] = None
    limitations: Optional[str] = None
    created_by: Optional[str] = None
    created_at: Optional[str] = None
    severity: Severity = Severity.MEDIUM
    evidence_refs: List[str] = Field(default_factory=list)
    evidence_ref_objects: List[EvidenceRef] = Field(default_factory=list)
    supporting_agents: List[str] = Field(default_factory=list)
    contradicting_agents: List[str] = Field(default_factory=list)
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    verification_status: VerificationStatus = VerificationStatus.PROVISIONAL
    claim_state: ClaimState = ClaimState.CREATED
    evidence_level: EvidenceLevel = EvidenceLevel.E3_DETERMINISTIC
    observation_type: ObservationType = ObservationType.OBSERVED
    provenance_hash: Optional[str] = None
    verification_notes: Optional[str] = None
    recommendation: Optional[str] = None
    why_it_matters: Optional[str] = None
    validation_criteria: Optional[str] = None
    impact: int = 5
    effort: int = 5
    source_integrity_label: SourceIntegrityLabel = SourceIntegrityLabel.NOT_APPLICABLE
    ground_truth_relation: GroundTruthRelation = GroundTruthRelation.NOT_APPLICABLE
    claim_family: Optional[ClaimFamily] = None
    confidence_band: Optional[ConfidenceBand] = None
    routed_to: Optional[str] = None
    confidence_rubric: Optional[RubricConfidence] = None
    confidence_basis: Optional[str] = None
    materiality: Optional[Materiality] = None
    source_agreement: int = 0
    adversarial_reviewed: bool = False
    production_mode: Optional[str] = None  # code_measured | model_judgment
    verified_by: Optional[str] = None  # code_check | ai_critic
    held_from_executive: bool = False

    @model_validator(mode="before")
    @classmethod
    def _sync_claim_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "claim_id" in data and "id" not in data:
                data["id"] = data["claim_id"]
            elif "id" in data and not data.get("claim_id"):
                data["claim_id"] = data["id"]
            if "claim_text" in data and "statement" not in data:
                data["statement"] = data["claim_text"]
            elif "statement" in data and not data.get("claim_text"):
                data["claim_text"] = data["statement"]
            if not data.get("created_by") and data.get("agent_id"):
                data["created_by"] = data["agent_id"]
            if not data.get("created_at"):
                data["created_at"] = datetime.now(timezone.utc).isoformat()
        return data

class Observation(BaseModel):
    id: str
    agent_id: str
    category: Category
    key: str
    value: Any
    evidence_refs: List[str] = Field(default_factory=list)
    severity: Severity = Severity.INFO

class RootCauseLink(BaseModel):
    root_cause_id: str
    canonical_observation: str
    primary_category: Category = Category.TECHNICAL_SEO
    affected_urls: List[str] = Field(default_factory=list)
    evidence_ids: List[str] = Field(default_factory=list)
    discipline_consequences: Dict[str, str] = Field(default_factory=dict)
    finding_ids: List[str] = Field(default_factory=list)


class Contradiction(BaseModel):
    id: str
    claim_a_id: str = ""
    claim_b_id: str = ""
    description: str = ""
    resolution: str = ""
    winner_claim_id: Optional[str] = None
    routed_to: Optional[str] = None
    question_text: Optional[str] = None
    statement_a: Optional[str] = None
    statement_b: Optional[str] = None
    source_url_a: Optional[str] = None
    source_url_b: Optional[str] = None
    evidence_id_a: Optional[str] = None
    evidence_id_b: Optional[str] = None
    disputed_fact: Optional[str] = None
    conflict_explanation: Optional[str] = None
    authoritative_correction: Optional[str] = None

    @model_validator(mode="after")
    def populate_precision_defaults(self) -> "Contradiction":
        if not self.conflict_explanation and self.description:
            self.conflict_explanation = self.description
        if not self.description and self.conflict_explanation:
            self.description = self.conflict_explanation
        if not self.authoritative_correction and self.resolution:
            self.authoritative_correction = self.resolution
        if not self.resolution and self.authoritative_correction:
            self.resolution = self.authoritative_correction
        if not self.evidence_id_a and self.claim_a_id:
            self.evidence_id_a = self.claim_a_id
        if not self.evidence_id_b and self.claim_b_id:
            self.evidence_id_b = self.claim_b_id
        return self


class ContradictionReport(BaseModel):
    id: str
    contradiction_type: str = "identity_conflict" # "user_vs_evidence", "inter_agent_conflict", "navigation_vs_content"
    declared_type: Optional[str] = None
    detected_type: Optional[str] = None
    confidence: float = 0.85
    reason: str = ""
    evidence: List[FindingEvidence] = Field(default_factory=list)
    question_text: Optional[str] = None
    statement_a: Optional[str] = None
    statement_b: Optional[str] = None
    source_url_a: Optional[str] = None
    source_url_b: Optional[str] = None
    evidence_id_a: Optional[str] = None
    evidence_id_b: Optional[str] = None
    disputed_fact: Optional[str] = None
    conflict_explanation: Optional[str] = None
    authoritative_correction: Optional[str] = None

    @model_validator(mode="after")
    def sync_contradiction_report_fields(self) -> "ContradictionReport":
        if not self.statement_a and self.declared_type:
            self.statement_a = self.declared_type
        if not self.statement_b and self.detected_type:
            self.statement_b = self.detected_type
        if not self.conflict_explanation and self.reason:
            self.conflict_explanation = self.reason
        if not self.reason and self.conflict_explanation:
            self.reason = self.conflict_explanation
        if not self.disputed_fact:
            self.disputed_fact = self.contradiction_type.replace("_", " ").title()
        if self.evidence:
            if not self.source_url_a and getattr(self.evidence[0], "url", None):
                self.source_url_a = self.evidence[0].url
            if not self.evidence_id_a and getattr(self.evidence[0], "evidence_id", None):
                self.evidence_id_a = self.evidence[0].evidence_id
            if len(self.evidence) > 1:
                if not self.source_url_b and getattr(self.evidence[1], "url", None):
                    self.source_url_b = self.evidence[1].url
                if not self.evidence_id_b and getattr(self.evidence[1], "evidence_id", None):
                    self.evidence_id_b = self.evidence[1].evidence_id
        return self

class SemanticBusinessRepresentation(BaseModel):
    industry: str = "Unknown"
    sub_industry: Optional[str] = None
    business_model: str = "Unknown"
    secondary_business_models: List[str] = Field(default_factory=list)
    website_type: str = "Unknown"
    primary_intent: str = "Unknown"
    secondary_intents: List[str] = Field(default_factory=list)
    target_audience: List[str] = Field(default_factory=list)
    geography: List[str] = Field(default_factory=list)
    products: List[str] = Field(default_factory=list)
    services: List[str] = Field(default_factory=list)
    product_categories: List[str] = Field(default_factory=list)
    service_categories: List[str] = Field(default_factory=list)
    journey_stages: List[str] = Field(default_factory=list)
    conversion_events: List[str] = Field(default_factory=list)
    friction_points: List[str] = Field(default_factory=list)
    confidence: float = 0.80
    evidence: List[FindingEvidence] = Field(default_factory=list)
    consensus_summary: Optional[str] = None
    is_disputed: bool = False
    contradiction: Optional[ContradictionReport] = None
    source_provenance: Dict[str, str] = Field(default_factory=dict)
    llm_status: str = "ok"  # ok | failed
    llm_failure_reason: Optional[str] = None

class ResolvedEntity(BaseModel):
    name: str = Field(..., description="Canonical entity/brand name (never 'Unknown Business')")
    brand_name: Optional[str] = Field(None, description="Canonical or displayed brand name alias")
    legal_name: Optional[str] = Field(None, description="Registered corporate/legal entity name")
    domain: str = Field(..., description="Canonical website domain")
    clean_host: Optional[str] = Field(None, description="Normalized hostname")
    description: Optional[str] = Field(None, description="One-sentence entity identity & core offering")
    logo: Optional[str] = Field(None, description="URL or asset path to the official entity logo")
    category: Optional[str] = Field(None, description="Industry sector or business category")
    location: Optional[str] = Field(None, description="Headquarters geography or service area")
    same_as: List[str] = Field(default_factory=list, description="Authoritative external entity URLs (Wikidata, Wikipedia, LinkedIn, etc.)")
    confidence: float = Field(0.85, ge=0.0, le=1.0)
    extraction_source: str = "DOMAIN_HEURISTIC"  # "ORGANIZATION_SCHEMA" | "OG_SITE_NAME" | "DOM_BRANDING" | "PAGE_TITLE" | "DOMAIN_TOKEN"
    niche: Optional[str] = None
    value_proposition: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _reconcile_brand_name(cls, data: Any) -> Any:
        if isinstance(data, dict):
            name_val = data.get("name") or data.get("brand_name")
            if name_val:
                data["name"] = name_val
                if not data.get("brand_name"):
                    data["brand_name"] = name_val
        return data


class BusinessProfile(BaseModel):
    profile_version: str = "4.0"
    business_name: str = ""
    industry: Optional[str] = None
    niche: Optional[str] = None
    sub_niche: Optional[str] = None
    products: List[str] = Field(default_factory=list)
    services: List[str] = Field(default_factory=list)
    target_audience: Optional[str] = None
    personas: List[str] = Field(default_factory=list)
    pain_points: List[str] = Field(default_factory=list)
    geography: Optional[str] = None
    business_model: Optional[str] = None
    value_proposition: Optional[str] = None
    positioning: Optional[str] = None
    competitors: List[str] = Field(default_factory=list)
    verified_assumptions: List[str] = Field(default_factory=list)
    unverified_assumptions: List[str] = Field(default_factory=list)
    primary_cta: Optional[str] = None
    secondary_cta: Optional[str] = None
    primary_intent: Optional[BusinessIntent] = None
    secondary_intents: List[BusinessIntent] = Field(default_factory=list)
    confidence: Optional[float] = None
    economic_buyer_title: Optional[str] = None
    target_org_scale: Optional[str] = None
    defensible_moat_type: Optional[str] = None
    five_second_clarity_score: Optional[int] = None
    cac_impact_risk: Optional[str] = None
    copy_rewrite: Optional[Dict[str, str]] = None
    evidence_status: str = "insufficient_evidence"

class ThreeWayComparison(BaseModel):
    human_visitor_perspective: str
    search_engine_perspective: str
    ai_answer_engine_perspective: str

class AiSearchQueryEvaluation(BaseModel):
    model_config = ConfigDict(protected_namespaces=())
    query: str
    question_type: str # e.g. "Identity", "Offering", "Target Audience", "Differentiation", "Pricing"
    evidence_quality: str # "Excellent", "Good", "Moderate", "Weak", "Missing"
    score: Optional[int] = None # 1 - 10
    detected_answer: str
    evidence_snippet: Optional[str] = None
    gap_analysis: Optional[str] = None
    citation_probability: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    hallucination_vulnerability_risk: Optional[str] = None
    recommended_remediation: Optional[str] = None
    after_score: Optional[int] = None # 1 - 10 post-patch
    after_answer: Optional[str] = None # post-patch grounded answer
    delta: Optional[int] = None # after_score - before_score
    before_evidence_status: Optional[str] = None # "VERIFIED" | "AMBIGUOUS" | "MISSING"
    is_simulated: bool = True
    provenance_mode: str = "simulation"
    provenance_label: str = "MODEL_PREDICTED" # "MODEL_PREDICTED" | "LIVE_QUERIED"
    model_version: Optional[str] = "gemini-2.0-flash"
    queried_at: Optional[str] = None

class CommercialQueryEvaluation(BaseModel):
    question_key: str # "identity" | "icp" | "pricing" | "alternatives" | "trust" | "roi"
    question_title: str
    buyer_query: str
    before_score: int # 1 - 10
    before_answer: str
    before_evidence_status: str # "VERIFIED" | "AMBIGUOUS" | "MISSING"
    after_score: Optional[int] = None # 1 - 10 post-patch
    after_answer: Optional[str] = None # post-patch grounded answer
    delta: Optional[int] = None # after_score - before_score
    patch_citation_gain: Optional[float] = None
    evidence_snippet: Optional[str] = None
    gap_analysis: Optional[str] = None

    # Compatibility attributes & computed defaults
    query: Optional[str] = None
    detected_intent: Optional[str] = None
    target_url: Optional[str] = None
    is_aligned: Optional[bool] = None
    satisfaction_score: Optional[int] = None

    @model_validator(mode="after")
    def populate_compat_fields(self) -> "CommercialQueryEvaluation":
        if not self.query:
            self.query = self.buyer_query
        if not self.detected_intent:
            self.detected_intent = self.question_title or self.question_key
        if not self.target_url:
            self.target_url = "/"
        if self.is_aligned is None:
            self.is_aligned = (self.before_evidence_status == "VERIFIED") or (self.before_score >= 7)
        if self.satisfaction_score is None:
            self.satisfaction_score = self.before_score * 10
        return self


class DynamicSandboxQuestionEvaluation(BaseModel):
    question_id: str                    # e.g. "Q-001" to "Q-100"
    facet: str                          # e.g. "Pricing, Packaging & Commercial Model"
    generated_question: str             # bespoke AI-generated inquiry from crawled business context
    buyer_intent: str                   # rationale why buyers or AI engines ask this
    is_answerable: bool                 # whether crawled pages supply enough evidence
    answerability_status: str = "ANSWERABLE"  # ANSWERABLE | PARTIAL | UNANSWERABLE | CONFLICTING
    crawled_answer: str                 # passage retrieved from the crawl, or an abstention when none exists
    rag_answer: Optional[str] = None    # answer written only from crawled passages
    evidence_url: Optional[str] = None
    evidence_snippet: Optional[str] = None
    gap_analysis: Optional[str] = None  # KIE-generated gap explanation with answer risk label
    recommended_answer: Optional[str] = None  # authoritative post-remediation answer
    citability_score: int = 5           # 1–10 (= grounding_ratio × 10, floor 2)
    projected_patch_gain: Optional[float] = None  # modelled gain from measured grounding; None when not modelled
    # KIE Phase 6 fields
    grounding_ratio: Optional[float] = None          # 0.0–1.0 from GroundedAnswerSimulator
    answer_risk: Optional[str] = None                # HIGH | MEDIUM | LOW
    claim_decomposition: Optional[List[Dict[str, Any]]] = None  # per-claim verification
    retrieval_evidence_count: Optional[int] = None   # how many evidence chunks were retrieved
    missing_aspects: Optional[List[str]] = None      # unanswered question aspects for partials
    evaluation_trace: Optional[Dict[str, Any]] = None  # transparent evaluation debug trace
    # Granular Source & Section Update Attribution
    source_url: Optional[str] = None
    source_page_title: Optional[str] = None
    source_section: Optional[str] = None
    target_update_page: Optional[str] = None
    target_update_section: Optional[str] = None
    section_update_recommendation: Optional[str] = None
    requires_owner_confirmation: Optional[bool] = False
    owner_confirmation_brief: Optional[str] = None
    retrieval_status: Optional[str] = "RETRIEVED"
    ai_thinking_steps: Optional[List[Dict[str, Any]]] = None
    # AI provenance — lets the UI separate AI-written output from deterministic output
    question_source: Optional[str] = None     # ai_main_brain | template
    question_failure_reason: Optional[str] = None  # why the question came from a template instead of AI
    answer_source: Optional[str] = None       # ai_main_brain | deterministic
    ai_failure_reason: Optional[str] = None   # exact reason the main brain did not write the answer
    ai_provider: Optional[str] = None         # main-brain provider/model used for this run


class CompetitorBakeoffItem(BaseModel):
    question_key: str
    question_title: str
    target_answer: str
    target_score: Optional[int] = None
    target_status: str # "Answerable" | "Ambiguous" | "Blind"
    competitor_answer: str
    competitor_score: Optional[int] = None
    competitor_status: str # "Answerable" | "Ambiguous" | "Blind"
    winner: str # "target" | "competitor" | "tie" | "unmeasured"
    commercial_takeaway: str
    reason_competitor_won: Optional[str] = None
    answerability_gap: Optional[str] = None

class CompetitorBakeoffResult(BaseModel):
    competitor_domain: str
    status: str = "AVAILABLE"
    message: Optional[str] = None
    evaluations: List[CompetitorBakeoffItem] = Field(default_factory=list)
    target_wins: int = 0
    competitor_wins: int = 0
    ties: int = 0
    executive_takeaway: str = ""

class EvidenceItem(BaseModel):
    url: Optional[str] = None
    selector: Optional[str] = None
    text: str
    evidence_type: str = "body_text"  # service_specification, heading, schema_declaration, case_study, pricing_table
    location_weight: float = 1.0       # main/article/heading: 0.9-1.0; nav/footer: 0.05-0.1
    strength: float = 1.0              # 0.0-1.0 quality of match


class CanonicalEntityFact(BaseModel):
    entity_type: str                  # Company, Service, Product, Pricing, Security, Leadership
    attribute: str
    value: str
    source_type: str = "DOM"          # DOM, SCHEMA, EXTERNAL
    source_url: Optional[str] = None
    verified: bool = True
    contradictions: List[str] = Field(default_factory=list)


class AiClaimRecord(BaseModel):
    prompt_id: str
    engine: str
    raw_claim: str
    claim_status: str = "UNVERIFIED"  # VERIFIED | UNVERIFIED | CONTRADICTION
    evidence_match: Optional[str] = None


class BenchmarkPromptDefinition(BaseModel):
    prompt_id: str
    tier: str = "CANONICAL"           # CANONICAL | ADAPTIVE
    funnel_stage: str = "decision"     # awareness | consideration | decision
    intent: str
    template: str


class GeoQuestionEvidence(BaseModel):
    question_key: str
    question: str
    category: str = "General"
    status: str
    answer: Optional[str] = None
    answer_snippet: Optional[str] = None
    evidence_url: Optional[str] = None
    evidence_snippet: Optional[str] = None
    why: str = ""
    recommended_answer: Optional[str] = None
    confidence: float = 0.8
    evidence_set: List[EvidenceItem] = Field(default_factory=list)
    remediation_type: Optional[str] = None  # ANSWER_BLOCK | INTERNAL_LINK | CONTENT_REQUIRED | NO_REMEDIATION_NEEDED


class GeoDimension(BaseModel):
    key: str
    label: str
    band: str
    summary: str
    evidence_notes: List[str] = Field(default_factory=list)


class GeoDimensionScore(BaseModel):
    """Score for a single GEO dimension with provenance."""
    key: str = Field(..., description="GeoDimensionKey enum value")
    label: str
    score: Optional[float] = Field(default=None, ge=0.0, le=100.0, description="0-100 score, or null when the dimension is unmeasured")
    band: str = Field(..., description="'high' | 'medium' | 'low'")
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    provenances: List[str] = Field(default_factory=list, description="Evidence IDs backing this score")
    summary: str = ""
    evidence_notes: List[str] = Field(default_factory=list)
    is_measured: bool = Field(
        default=False,
        description="True only when this dimension was directly measured (not inferred from HTML)."
    )
    measurement_note: Optional[str] = Field(
        default=None,
        description="If is_measured=False, explains what would be needed to measure this directly."
    )


class GeoReadinessReport(BaseModel):
    layer: str = "readiness"
    visibility_status: str = "NOT_CONFIGURED"
    visibility_message: str = ""
    entity_name: str = "Unknown"
    questions_total: int = 0
    questions_supported: int = 0
    questions_partial: int = 0
    questions_unsupported: int = 0
    questions_conflicting: int = 0
    headline: str = ""
    questions: List[GeoQuestionEvidence] = Field(default_factory=list)
    dimensions: List[GeoDimension] = Field(default_factory=list)
    # v2: Multi-dimensional scored breakdown keyed by GeoDimensionKey value
    dimension_scores: Dict[str, GeoDimensionScore] = Field(
        default_factory=dict,
        description="Scored GEO dimensions keyed by GeoDimensionKey enum values. "
                    "Populated by the multi-dimensional evaluator."
    )
    schema_types: List[str] = Field(default_factory=list)
    schema_is_evidence_layer_only: bool = True
    market_country: str = "Global"
    market_language: str = "en"
    market_note: str = "Country and language are the audit request context. They are not a live geo-rank."
    interpretation_disclaimer: str = Field(
        default=(
            "GEO Readiness measures whether AI engines can extract answers from this website. "
            "It is NOT a live citation rank. Live AI citation visibility requires a separate "
            "connector with actual engine queries and can only be reported as MEASURED when "
            "directly observed."
        ),
        description="Mandatory disclaimer surfaced on every GEO report."
    )
    # Layer 1 High-Density AI Extractability
    extractability_score: Optional[float] = None
    entity_consistency: Optional[Dict[str, Any]] = None
    claims_analysis: Optional[Dict[str, Any]] = None
    question_graph_50: Optional[Dict[str, Any]] = None
    citation_passages: Optional[Dict[str, Any]] = None
    schema_crosscheck: Optional[Dict[str, Any]] = None
    # §4.2 / §4.3
    entity_surfaces: Optional[Dict[str, Any]] = None
    crawler_policy_matrix: Optional[Dict[str, Any]] = None


# ---------------------------------------------------------------------------
# AI Visibility Record — strictly separates MEASURED from SIMULATION
# ---------------------------------------------------------------------------
class AiEngineQueryResult(BaseModel):
    """Result of a single live AI engine query."""
    engine: str = Field(..., description="Engine name: 'chatgpt', 'perplexity', 'gemini', 'claude'")
    query: str
    query_class: Optional[str] = Field(default=None, description="QueryClass enum value")
    cited: bool = Field(..., description="True if the target domain appeared in the response")
    citation_rank: Optional[int] = Field(default=None, description="1-indexed position in citations, if cited")
    response_snippet: Optional[str] = None
    queried_at: Optional[str] = None
    evidence_id: Optional[str] = Field(default=None, description="ID in the EvidenceStore for this query result")


class AiEngineSimulationResult(BaseModel):
    """Model-inferred simulation — NOT a live engine result."""
    engine: str
    query: str
    query_class: Optional[str] = None
    inferred_citability: str = Field(
        ..., description="'LIKELY_CITED' | 'UNLIKELY_CITED' | 'UNCERTAIN'"
    )
    basis: str = Field(
        ..., description="What on-page signals the model used to infer citability."
    )
    simulation_disclaimer: str = Field(
        default=(
            "This is a model inference based on on-page signals only. "
            "It is NOT a live query result. Actual citation status may differ."
        )
    )


class AiVisibilityRecord(BaseModel):
    """
    Canonical AI Search visibility record.
    Strictly separates MEASURED results from SIMULATION_ONLY inferences.
    The executive report must surface this distinction to the end user.
    """
    status: AiVisibilityStatus = AiVisibilityStatus.NOT_MEASURED
    # MEASURED results (only present when live engine was actually queried)
    measured_results: List[AiEngineQueryResult] = Field(default_factory=list)
    # SIMULATION results (model-inferred, clearly labelled)
    simulation_results: List[AiEngineSimulationResult] = Field(default_factory=list)
    # Aggregate measured metrics (only valid when status == MEASURED)
    measured_citation_rate: Optional[float] = Field(
        default=None,
        description="Fraction of live queries where the domain was cited. "
                    "None when not measured."
    )
    engines_queried: List[str] = Field(default_factory=list)
    queries_run: int = 0
    not_measured_reason: Optional[str] = Field(
        default=None,
        description="Populated when status is NOT_MEASURED or SIMULATION_ONLY to "
                    "explain why direct measurement was not performed."
    )
    measurement_disclaimer: str = Field(
        default=(
            "AI Visibility data is only reported as MEASURED when a live engine "
            "connector performed actual queries. Simulation results are model "
            "inferences and must not be presented as measured visibility."
        )
    )


class AiVisibilityScorecard(BaseModel):
    """Live multi-engine rates. None means that rate was not measured."""
    status: str = "NOT_MEASURED"
    measurement_note: str = (
        "Rates use successful API or SERP responses only. "
        "An API answer can differ from the consumer chat UI. "
        "A timeout is an error, not a failure to mention the brand."
    )
    engines_measured: int = 0
    engines_requested: int = 0
    engines_queried: List[str] = Field(default_factory=list)
    surfaces_not_queried: List[str] = Field(
        default_factory=lambda: [
            "Google AI Overviews",
            "Google AI Mode",
            "Bing Copilot",
        ]
    )
    measurement_kind: str = "NOT_MEASURED"
    queries: int = 0
    repeats: int = 1
    successful_runs: int = 0
    failed_runs: int = 0
    mention_rate_pct: Optional[float] = None
    # Headline live citation rate: unbranded discovery questions only (the buyer did not name
    # the brand). Branded questions are cited almost by default, so they are reported apart.
    citation_rate_pct: Optional[float] = None
    discovery_citation_rate_pct: Optional[float] = None
    discovery_runs: int = 0
    branded_citation_rate_pct: Optional[float] = None
    branded_runs: int = 0
    citation_accuracy_pct: Optional[float] = None
    entity_accuracy_pct: Optional[float] = None
    service_recognition_pct: Optional[float] = None
    icp_recognition_pct: Optional[float] = None
    pricing_recognition_pct: Optional[float] = None
    competitor_visibility_pct: Optional[float] = None
    hallucination_rate_pct: Optional[float] = None
    source_consistency_pct: Optional[float] = None
    not_measured_reason: Optional[str] = None
    matrix_grounding: Optional[str] = None
    observatory_records: List[Dict[str, Any]] = Field(default_factory=list)
    observatory_summary: Optional[Dict[str, Any]] = None
    # §4.5: the audit trail and the metrics that need it. None = not measured.
    query_log: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="One row per successful live answer: query, intent, engine, model, timestamp, answer, citations.",
    )
    share_of_voice_pct: Optional[float] = None
    recommendation_rate_pct: Optional[float] = None
    answer_accuracy_pct: Optional[float] = None
    citation_persistence_pct: Optional[float] = None
    query_coverage_pct: Optional[float] = None
    citations_checked: int = 0
    citation_checks: List[Dict[str, Any]] = Field(default_factory=list)
    competitor_basis: Optional[str] = None


class HonestScores(BaseModel):
    human_score: Optional[float] = None # 0 - 100
    google_score: Optional[float] = None # 0 - 100
    ai_readiness_score: Optional[float] = None # 0 - 100 (On-page structural extractability, entity, schema)
    ai_visibility_score: Optional[float] = None # 0 - 100 (Strictly empirical live engine citation measurement)
    ai_visibility_status: str = "NOT_MEASURED" # MEASURED | NOT_MEASURED | NOT_CONFIGURED
    ai_citation_score: Optional[float] = None # Deprecated alias for ai_readiness_score (retained for frontend compatibility)
    on_page_proxy_score: Optional[float] = None # 0 - 100
    live_ai_citation_score: Optional[float] = None # 0 - 100 (from live engine tracker only)
    overall_score: Optional[float] = None # composite 0 - 100
    score_band: str = "Pending Evaluation"
    human_summary: str = ""
    google_summary: str = ""
    ai_citation_summary: str = ""
    evidence_refs: List[str] = Field(default_factory=list)
    status: str = "AVAILABLE"
    ai_citation_status: str = "on_page_readiness" # "on_page_readiness" | "measured" | "not_measured"

class AgentReadinessSignal(BaseModel):
    key: str
    status: str  # PRESENT | MISSING | NOT_MEASURED
    summary: str = ""

class AgentReadinessReport(BaseModel):
    """On-site readiness for AI agents. Not a live citation rank."""
    score: Optional[float] = None
    signals: List[AgentReadinessSignal] = Field(default_factory=list)
    summary: str = ""

class CharacterSafeCopy(BaseModel):
    title: str = ""
    title_char_count: int = 0
    title_status: str = "unjudged"
    meta_description: str = ""
    meta_char_count: int = 0
    meta_status: str = "unjudged"
    hero_headline: str = ""
    hero_subhead: str = ""
    hero_word_count: int = 0
    hero_status: str = "unjudged"
    primary_cta: str = ""


class CheckEvidenceItem(BaseModel):
    url: Optional[str] = None
    snippet: Optional[str] = None
    status: str = "PASS"  # PASS | FAIL | WARNING
    detail: Optional[str] = None


class LLMJudgeRecord(BaseModel):
    model_config = ConfigDict(protected_namespaces=())
    rubric_id: str
    model: str = "gemini-2.5-flash"
    model_version: Optional[str] = None
    temperature: float = 0.0
    input_evidence: Optional[str] = None
    raw_judgment: Optional[str] = None
    normalized_score: float = 1.0
    calibration_version: str = "v5.0"


class CheckResult(BaseModel):
    check_id: str
    name: str
    score: float  # 0.0 - 1.0
    weight: float
    sample_size: int = 1
    passed: int = 1
    failed: int = 0
    coverage: float = 1.0  # 0.0 - 1.0
    status: str = "PASS"  # PASS | PARTIAL | DEFICIT | NOT_MEASURED
    confidence_interval: Optional[Tuple[float, float]] = None
    evidence: List[Dict[str, Any]] = Field(default_factory=list)
    llm_judge: Optional[LLMJudgeRecord] = None
    methodology_version: str = "5.0"


class AuditScopeInfo(BaseModel):
    plan_tier: str = "starter"
    requested_pages: int = 5
    measured_pages: int = 5
    scope_coverage: float = 1.0  # measured_pages / requested_pages
    requested_scope: Optional[str] = None
    discovered_urls: List[str] = Field(default_factory=list)
    attempted_urls: List[str] = Field(default_factory=list)
    inspected_urls: List[str] = Field(default_factory=list)
    failed_urls: List[str] = Field(default_factory=list)
    excluded_urls: List[str] = Field(default_factory=list)
    enabled_disciplines: List[str] = Field(default_factory=list)
    disabled_disciplines: List[str] = Field(default_factory=list)
    connected_integrations: List[str] = Field(default_factory=list)
    unavailable_integrations: List[str] = Field(default_factory=list)
    collection_errors: List[str] = Field(default_factory=list)
    coverage_limitations: List[str] = Field(default_factory=list)
    is_single_page_scope: bool = False


class CategoryScore(BaseModel):
    category: Category
    score: Optional[float] = None # 0 - 100 or None if unmeasured
    confidence: float = 0.90 # 0 - 1.00
    coverage: float = 1.0 # measured_weight / total_weight (>=0.60 MEASURED, 0.30-0.5999 PARTIAL, <0.30 NOT_MEASURED)
    score_interval: Optional[Tuple[float, float]] = None
    weight: float = 0.0 # 0.0 - 1.0
    weighted_score: float = 0.0 # score * weight
    strengths: List[str] = Field(default_factory=list)
    weaknesses: List[str] = Field(default_factory=list)
    summary: str = ""
    deductions: List[Dict[str, Any]] = Field(default_factory=list)
    formula_breakdown: List[Dict[str, Any]] = Field(default_factory=list)
    check_results: List[CheckResult] = Field(default_factory=list)
    status: str = "MEASURED" # "MEASURED" | "PARTIAL" | "NOT_MEASURED"
    provenance: Optional[str] = None

class ScoreDefinition(BaseModel):
    metric_id: str
    name: str
    discipline: str
    version: str = "v5.1"
    formula: str
    weights: Dict[str, float] = Field(default_factory=dict)
    direction: str = "HIGHER_IS_BETTER"
    required_tests: List[str] = Field(default_factory=list)
    minimum_coverage: Optional[float] = 0.60
    missing_data_policy: str = "DISCLOSE_UNMEASURED_NO_PENALTY"

    model_config = ConfigDict(extra="ignore")


class ScoreResult(BaseModel):
    id: str
    audit_run_id: str
    metric_id: str
    score: Optional[float] = None  # None if unmeasured
    status: str = "MEASURED"  # MEASURED | UNMEASURED | PARTIAL | NOT_CALCULATED
    coverage: Optional[float] = 1.0
    confidence: Optional[str] = "HIGH"
    evidence_ids: List[str] = Field(default_factory=list)
    formula_version: str = "v5.1"
    exclusions: List[str] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="ignore")


class OverallScoreResult(BaseModel):
    overall_score: float # 0 - 100
    overall_confidence: float = 0.90 # 0 - 1.00
    evidence_coverage: float = 0.88 # 0 - 1.00
    grade: str = "B" # A+, A, B, C, D, F
    health_label: str = "Good" # Excellent, Good, Moderate, Needs Attention, Critical
    category_scores: Dict[str, CategoryScore] = Field(default_factory=dict)
    intent_adjusted_weights: Dict[str, float] = Field(default_factory=dict)
    mathematical_derivation: List[Dict[str, Any]] = Field(default_factory=list)
    website_geo_readiness_score: Optional[float] = None
    observed_ai_visibility_score: Optional[float] = None
    aeo_readiness_score: Optional[float] = None
    cro_score: Optional[float] = None
    business_impact_score: Optional[float] = None
    maturity_score: Optional[float] = None # 0 - 100 capability maturity
    maturity_level: Optional[str] = None # Initial, Developing, Defined, Managed, Optimized
    formula_version: str = "dristik_central_scoring_v5.1"
    score_results: Dict[str, ScoreResult] = Field(default_factory=dict)

class RoadmapItem(BaseModel):
    timeframe: str # "7_days", "30_days", "90_days"
    title: str
    description: str
    impact: str # "High", "Medium", "Low"
    effort: str = "Low" # "Low", "Medium", "High"
    category: Category
    related_finding_id: Optional[str] = None
    code_snippet: Optional[str] = None
    owner_role: Optional[str] = "Technical Lead"
    estimated_hours: Optional[str] = "2-4 hours"
    verification_step: Optional[str] = None
    priority_badge: Optional[str] = "P1"

    @property
    def rationale(self) -> str:
        return self.description

class ExecutiveActionItem(BaseModel):
    rank: int
    priority: str = "P1" # "P0", "P1", "P2", "P3"
    action: str
    impact: str = "High" # "Very High", "High", "Medium", "Low"
    effort: str = "Low" # "Low", "Medium", "High"
    expected_outcome: str
    estimated_engineer_hours: int = 4
    dependencies: List[str] = Field(default_factory=list)
    validation: str = "Automated retest"
    category: Optional[Category] = None
    related_finding_id: Optional[str] = None

class ExecutiveTopActionsPlan(BaseModel):
    actions: List[ExecutiveActionItem] = Field(default_factory=list)
    total_engineer_hours: int = 0
    dependencies_flow: str = ""
    validation_mode: str = "automated_retest"

class AuditSnapshot(BaseModel):
    snapshot_id: str
    run_label: str
    date: str
    score: float
    category_scores: Dict[str, float] = Field(default_factory=dict)
    evidence_seal: str
    verified_schema_types: List[str] = Field(default_factory=list)
    findings_count: int = 0
    status: str = "HEALTHY"  # HEALTHY, IMPROVED, REGRESSION

class RegressionItem(BaseModel):
    severity: str = "HIGH"  # CRITICAL, HIGH, MEDIUM
    title: str
    category: str
    dimension_delta: Optional[float] = None
    description: str
    evidence_ref: Optional[str] = None

class RegressionReport(BaseModel):
    has_regression: bool = False
    regression_count: int = 0
    score_delta: float = 0.0 # e.g. -4.0
    baseline_run: Optional[AuditSnapshot] = None
    current_run: Optional[AuditSnapshot] = None
    regressions: List[RegressionItem] = Field(default_factory=list)
    historical_timeline: List[AuditSnapshot] = Field(default_factory=list)
    summary: str = ""
    detected_at: str = Field(default_factory=lambda: datetime.now().isoformat())

class EvidenceTaxonomyReport(BaseModel):
    total_evidence_nodes: int = 0
    epistemic_integrity_score: float = 100.0 # % of findings that are directly OBSERVED or EXTERNALLY_VERIFIED
    class_counts: Dict[str, int] = Field(default_factory=dict)
    subtype_counts: Dict[str, int] = Field(default_factory=dict)
    classes_breakdown: List[Dict[str, Any]] = Field(default_factory=list)
    description: str = ""

class ViewportInspection(BaseModel):
    device: str # "desktop", "tablet", "mobile"
    width: int
    height: int
    above_the_fold: Dict[str, Any] = Field(default_factory=dict) # value_proposition, cta, trust, hierarchy, visual_density, navigation, contrast, forms
    detected_defects: List[str] = Field(default_factory=list) # "CTA below fold", "Text over image", "Low contrast (2.8:1)", "Mobile overflow", "Layout shift", "Tiny text (< 12px)", "Inconsistent spacing", "Visual hierarchy failure"
    screenshot_url: Optional[str] = None
    dom_anchors: List[str] = Field(default_factory=list)

class VisualUxInspectionReport(BaseModel):
    inspected_at: str
    tested_devices: List[str] = Field(default_factory=lambda: ["desktop", "tablet", "mobile"])
    viewports: Dict[str, ViewportInspection] = Field(default_factory=dict)
    overall_visual_ux_score: Optional[float] = None
    critical_visual_defects: List[Dict[str, Any]] = Field(default_factory=list)
    combined_intelligence: Dict[str, Any] = Field(default_factory=dict) # DOM intelligence + screenshot intelligence + browser interaction intelligence

class GscAttributionData(BaseModel):
    queries: List[Dict[str, Any]] = Field(default_factory=list)
    impressions: int = 0
    clicks: int = 0
    ctr: float = 0.0
    average_position: float = 0.0
    pages: List[str] = Field(default_factory=list)
    countries: List[Dict[str, Any]] = Field(default_factory=list)
    devices: Dict[str, float] = Field(default_factory=dict)
    is_connected: bool = False

class Ga4AttributionData(BaseModel):
    landing_pages: List[Dict[str, Any]] = Field(default_factory=list)
    # None means no measured value was returned; zero is a real observed value.
    engagement_rate: Optional[float] = None
    conversion_rate: Optional[float] = None
    funnels: List[Dict[str, Any]] = Field(default_factory=list)
    events: List[Dict[str, Any]] = Field(default_factory=list)
    traffic_sources: List[Dict[str, Any]] = Field(default_factory=list)
    is_connected: bool = False

class CrmAttributionData(BaseModel):
    lead_source: List[Dict[str, Any]] = Field(default_factory=list)
    lead_quality_score: float = 0.0
    pipeline_value_inr: float = 0.0
    closed_revenue_inr: float = 0.0
    conversion_rate_lead_to_customer: float = 0.0
    is_connected: bool = False

class LifecycleRevenueIntelligence(BaseModel):
    domain: str
    stages: Dict[str, Any] = Field(default_factory=dict) # website -> search -> visitor -> lead -> revenue
    gsc: GscAttributionData = Field(default_factory=GscAttributionData)
    ga4: Ga4AttributionData = Field(default_factory=Ga4AttributionData)
    crm: CrmAttributionData = Field(default_factory=CrmAttributionData)
    summary: str = ""

class AgentCallRecord(BaseModel):
    call_id: str
    capability: str
    agent_id: Optional[str] = None
    model: str
    provider: str
    prompt_sha256: str
    prompt_template_sha256: str
    called_at: str
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    latency_ms: float = 0.0
    cost_usd: Optional[float] = None
    cost_basis: str = "unpriced"
    is_actual: bool = False
    actual_cost_usd: Optional[float] = None
    calculated_cost_usd: Optional[float] = None


class SubStepCostRecord(BaseModel):
    sub_step: str
    display_name: str
    capability: str = "general"
    calls_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    json_reask_count: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    models: List[str] = Field(default_factory=list)
    is_actual: bool = False
    cost_basis: str = "unpriced"
    formula_rate: Optional[str] = None


class StageCostRecord(BaseModel):
    stage: str
    display_name: str
    calls_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    json_reask_count: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    models: List[str] = Field(default_factory=list)
    sub_steps: Dict[str, SubStepCostRecord] = Field(default_factory=dict)


class TelemetryData(BaseModel):
    model_config = ConfigDict(protected_namespaces=())
    total_tokens: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    json_reask_count: int = 0
    estimated_cost_usd: float = 0.0
    actual_cost_usd: float = 0.0
    calculated_cost_usd: float = 0.0
    has_actual_costs: bool = False
    all_costs_actual: bool = False
    cost_complete: bool = True
    unpriced_calls: int = 0
    cost_basis: str = "unpriced"
    models_used: List[str] = Field(default_factory=list)
    total_latency_ms: float = 0.0
    model_calls_count: int = 0
    agent_timings: Dict[str, float] = Field(default_factory=dict)
    agent_calls: List[AgentCallRecord] = Field(default_factory=list)
    stage_costs: Dict[str, StageCostRecord] = Field(default_factory=dict)


class LabPerformanceMetrics(BaseModel):
    ttfb_ms: float = 0.0
    fcp_ms: Optional[float] = None
    lcp_indicator_ms: Optional[float] = None
    cls_risk_score: float = 0.0
    tbt_proxy_ms: Optional[float] = None
    dns_ms: float = 0.0
    tcp_ms: float = 0.0
    tls_ms: float = 0.0
    download_ms: float = 0.0
    dom_content_loaded_ms: float = 0.0
    load_event_ms: float = 0.0
    total_transferred_kb: float = 0.0
    js_payload_kb: float = 0.0
    css_payload_kb: float = 0.0
    image_payload_kb: float = 0.0
    font_payload_kb: float = 0.0
    total_requests: int = 0
    request_count_by_type: Dict[str, int] = Field(default_factory=dict)
    render_blocking_count: int = 0
    render_blocking_resources: List[Dict[str, Any]] = Field(default_factory=list)
    third_party_scripts_count: int = 0
    third_party_scripts_kb: float = 0.0
    third_party_domains: List[str] = Field(default_factory=list)
    caching_policy: str = "UNSPECIFIED"
    cache_control: Optional[str] = None
    content_encoding: str = "none"
    server: str = "unspecified"
    font_display_strategy: Optional[str] = None
    images_missing_dimensions: int = 0
    # Google Lighthouse & Core Web Vitals Suite
    lighthouse_performance_score: Optional[float] = None
    lighthouse_accessibility_score: Optional[float] = None
    lighthouse_best_practices_score: Optional[float] = None
    lighthouse_seo_score: Optional[float] = None
    lcp_ms: Optional[float] = None
    cls_score: Optional[float] = None
    tbt_ms: Optional[float] = None
    speed_index_ms: Optional[float] = None
    raw_vs_rendered_diff: Optional[Dict[str, Any]] = None
    lighthouse_audit_version: Optional[str] = None


class FieldPerformanceMetrics(BaseModel):
    has_field_data: bool = False
    origin: str = ""
    p75_lcp_ms: Optional[float] = None
    p75_inp_ms: Optional[float] = None
    p75_cls: Optional[float] = None
    p75_fcp_ms: Optional[float] = None
    p75_ttfb_ms: Optional[float] = None
    device_breakdown: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    distributions: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    status: str = "UNAVAILABLE"
    unavailability_reason: Optional[str] = None
    provenance_label: str = "NOT_CONFIGURED"


class PageSection(BaseModel):
    """Structured visible section extracted from a crawled page DOM."""
    section_id: str
    section_role: str = "body"  # header | nav | hero | features | benefits | services | product | pricing | faq | testimonials | case_study | form | cta | about | trust | blog | article | footer | body
    dom_tag: str = "section"
    heading_level: Optional[str] = None  # h1 | h2 | h3 | None
    heading_text: str = ""
    body_text: str = ""
    ctas: List[str] = Field(default_factory=list)
    list_items: List[str] = Field(default_factory=list)
    forms: List[Dict[str, Any]] = Field(default_factory=list)
    tables: List[Dict[str, Any]] = Field(default_factory=list)
    images: List[Dict[str, Any]] = Field(default_factory=list)
    word_count: int = 0
    selector: Optional[str] = None
    content_sha256: Optional[str] = None
    # Visual Website Intelligence metadata
    reading_order: int = 0
    bbox: Optional[VisualBoundingBox] = None
    screenshot_url: Optional[str] = None
    screenshot_path: Optional[str] = None
    dom_snapshot_id: Optional[str] = None
    capture_id: Optional[str] = None
    match_method: Optional[str] = None  # exact_selector | element_id | heading_text | role_structure | tag_order
    match_confidence: Optional[str] = None  # exact | high | medium | low | unresolved
    visual_elements: List[VisualElement] = Field(default_factory=list)


class PageEvidence(BaseModel):
    url: str
    status_code: int = 200
    title: Optional[str] = None
    meta_description: Optional[str] = None
    h1: List[str] = Field(default_factory=list)
    h2: List[str] = Field(default_factory=list)
    h3: List[str] = Field(default_factory=list)
    word_count: int = 0
    readability_score: float = 0.0
    canonical_url: Optional[str] = None
    robots_meta: Optional[str] = None
    viewport: Optional[str] = None
    og_tags: Dict[str, str] = Field(default_factory=dict)
    twitter_tags: Dict[str, str] = Field(default_factory=dict)
    meta_tags: Dict[str, str] = Field(default_factory=dict)
    schema_types: List[str] = Field(default_factory=list)
    raw_schema: List[Dict[str, Any]] = Field(default_factory=list)
    structured_data: List[Dict[str, Any]] = Field(default_factory=list)
    raw_html: Optional[str] = None
    rendered_html: Optional[str] = None
    rendering_discrepancy: Optional[Dict[str, Any]] = None
    internal_links: List[str] = Field(default_factory=list)
    external_links: List[str] = Field(default_factory=list)
    images_without_alt: int = 0
    total_images: int = 0
    # img / picture / svg / css_background / lazy_placeholder counts (SEO-08)
    visual_assets: Dict[str, int] = Field(default_factory=dict)
    # External origins loaded per resource kind (script/style/frame/img/font/media) for CSP (SEO-02)
    resource_origins: Dict[str, List[str]] = Field(default_factory=dict)
    inline_resource_kinds: List[str] = Field(default_factory=list)
    ttfb_ms: float = 0.0
    dom_elements_count: int = 0
    scripts_count: int = 0
    stylesheets_count: int = 0
    page_type: str = "general"
    body_text: Optional[str] = None
    text_content: Optional[str] = None
    ctas: List[str] = Field(default_factory=list)
    call_to_actions: List[str] = Field(default_factory=list)
    forms: List[Dict[str, Any]] = Field(default_factory=list)
    render_mode: str = "static"
    response_headers: Dict[str, str] = Field(default_factory=dict)
    security_headers: Dict[str, str] = Field(default_factory=dict)
    redirect_chain: List[Dict[str, Any]] = Field(default_factory=list)
    is_redirected: bool = False
    final_url: Optional[str] = None
    snapshot_id: Optional[str] = None
    snapshot_path: Optional[str] = None
    observed_at: Optional[str] = None
    image_assets: List[Dict[str, Any]] = Field(default_factory=list)
    image_assets_truncated: bool = False
    unique_image_urls: int = 0
    video_assets: List[Dict[str, Any]] = Field(default_factory=list)
    x_robots_tag: Optional[str] = None
    status_code_class: str = "2xx"
    is_indexable: bool = True
    canonical_status: str = "self"
    title_pixel_width: int = 0
    meta_pixel_width: int = 0
    title_pixel_status: str = "optimal"
    meta_pixel_status: str = "optimal"
    inlinks_count: int = 0
    outlinks_internal_count: int = 0
    outlinks_external_count: int = 0
    thin_content: bool = False
    hreflang_tags: Dict[str, str] = Field(default_factory=dict)
    html_lang: Optional[str] = None
    nap_data: Optional[Dict[str, Any]] = None
    content_authority: Optional[Dict[str, Any]] = None
    lab_performance: Optional[LabPerformanceMetrics] = None
    field_performance: Optional[FieldPerformanceMetrics] = None
    origin_http_ttfb_ms: Optional[float] = None
    instrumentation_overhead_ms: Optional[float] = None
    ttfb_outlier_reason: Optional[str] = None
    sections: List[PageSection] = Field(default_factory=list)
    nav_items: List[Dict[str, Any]] = Field(default_factory=list)
    footer_info: Dict[str, Any] = Field(default_factory=dict)
    render_status: str = "static_ok"  # static_ok | playwright_ok | firecrawl_ok | embedded_cms_ok | js_render_failed
    render_error: Optional[str] = None
    extraction_status: str = "ok"  # ok | partial | failed
    telemetry: Optional[Any] = None  # Canonical immutable PageTelemetry when available
    # Visual Website Intelligence capture metadata
    page_hash: Optional[str] = None
    capture_id: Optional[str] = None
    full_screenshot_url: Optional[str] = None
    viewport_screenshot_url: Optional[str] = None
    full_screenshot_path: Optional[str] = None
    viewport_screenshot_path: Optional[str] = None
    dom_snapshot_id: Optional[str] = None
    visual_width: Optional[int] = None
    visual_height: Optional[int] = None
    capture_timestamp: Optional[str] = None
    capture_status: Optional[str] = None  # completed | partial | failed | skipped | unavailable
    capture_error: Optional[str] = None
    # Page-credit accounting (Enterprise page packs): 1 credit per 8,000 words, max 3.
    page_credits: int = 1
    capped_fields: Dict[str, int] = Field(default_factory=dict)

class CopyIssue(BaseModel):
    area: str
    severity: str = "MEDIUM"
    issue: str
    why_it_matters: str = ""

class CopySection(BaseModel):
    section_id: str = "hero"
    section_name: str = "Hero & Primary Hook"
    status: str = "NEEDS_REWRITE"  # NEEDS_REWRITE | UPDATE_RECOMMENDED | OPTIMIZED
    current_preview: Optional[str] = None
    suggested_copy: str = ""
    purpose: str = ""
    seo_geo_notes: Optional[str] = None
    keywords: List[str] = Field(default_factory=list)
    # Visual Website Intelligence anchor metadata
    page_url: Optional[str] = None
    section_role: Optional[str] = None
    capture_id: Optional[str] = None
    visual_snapshot_url: Optional[str] = None
    visual_snapshot_path: Optional[str] = None
    full_page_screenshot_url: Optional[str] = None
    bbox: Optional[VisualBoundingBox] = None
    dom_selector: Optional[str] = None
    related_finding_id: Optional[str] = None
    visual_anchor_confidence: Optional[str] = None
    # Traceability: which audit findings / pillars this rewrite resolves
    addresses_findings: List[str] = Field(default_factory=list)
    insight_sources: List[str] = Field(default_factory=list)  # seo | aeo | geo | cro | content | trust | competitor

class CopyFaqItem(BaseModel):
    question: str
    answer: str
    target_engine: Optional[str] = "ChatGPT / Perplexity / Google AI Overviews"

class SuggestedCopy(BaseModel):
    title: str = ""
    meta_description: str = ""
    h1: str = ""
    hero: str = ""
    primary_cta: str = ""
    secondary_cta: Optional[str] = None
    supporting_points: List[str] = Field(default_factory=list)
    body_rewrite: str = ""
    geo_snippet: Optional[str] = None
    hook_3sec: Optional[str] = None
    sections: List[CopySection] = Field(default_factory=list)
    faq_items: List[CopyFaqItem] = Field(default_factory=list)
    notes: Optional[str] = None

class PageSeoAudit(BaseModel):
    score: Optional[float] = None
    title_status: str = "missing"
    title_length: int = 0
    meta_status: str = "missing"
    meta_length: int = 0
    h1_status: str = "missing"
    heading_structure: str = ""
    canonical_status: str = "missing"
    robots_status: str = "default"
    og_status: str = "missing"
    schema_status: str = "missing"
    indexability: str = "indexable"
    issues: List[str] = Field(default_factory=list)
    strengths: List[str] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)

class PageCopyAudit(BaseModel):
    score: Optional[float] = None
    copy_mode: str = "full"  # full | sections (Enterprise section-fix quota)
    voice: str = ""
    clarity: str = ""
    persuasion: str = ""
    audience_fit: str = ""
    cta_quality: str = ""
    geo_score: Optional[float] = None
    seo_score: float = 0.0
    issues: List[CopyIssue] = Field(default_factory=list)
    what_works: List[str] = Field(default_factory=list)
    analysis: str = ""
    suggested: Optional[SuggestedCopy] = None
    specialist_insights: Dict[str, str] = Field(default_factory=dict)
    llm_status: str = "pending"  # ok | failed | skipped | not_available | not_included | failed_validation
    llm_failure_reason: Optional[str] = None
    llm_failure_code: Optional[str] = None
    # Phase 6.4 explicit separation between deterministic Python extraction and AI copywriting
    extracted_content: Dict[str, Any] = Field(default_factory=dict)
    python_observations: List[str] = Field(default_factory=list)
    ai_copy_analysis: Optional[str] = None
    ai_rewritten_copy: Optional[SuggestedCopy] = None
    ai_execution_status: Optional[Dict[str, Any]] = None
    copy_validation_status: str = "not_run"  # not_run | passed | failed
    # What the copywriter read before writing (findings per pillar, AEO/AI gaps, competitors)
    analysis_inputs: Dict[str, Any] = Field(default_factory=dict)

class PageUxSignals(BaseModel):
    cta_count: int = 0
    ctas: List[str] = Field(default_factory=list)
    images_missing_alt: int = 0
    total_images: int = 0
    internal_links: int = 0
    external_links: int = 0
    ttfb_ms: float = 0.0
    readability: float = 0.0
    word_count: int = 0
    viewport: Optional[str] = None
    scripts_count: int = 0
    lab_performance: Optional[LabPerformanceMetrics] = None
    field_performance: Optional[FieldPerformanceMetrics] = None

class PageAnalysisIssue(BaseModel):
    pillar: str = "content"  # seo | aeo | geo | cro | content | trust
    area: str = "body"
    section: str = ""
    severity: str = "MEDIUM"
    issue: str
    quote: str = ""  # exact page text; checked against the page
    why_it_matters: str = ""
    fix: str = ""


class PageInDepthAnalysis(BaseModel):
    """AI analysis of one page. Copywriting is a separate step with its own limit."""
    status: str = "pending"  # ok | failed | not_available | not_included | pending
    reason: Optional[str] = None
    score: Optional[float] = None
    seo_score: Optional[float] = None
    geo_score: Optional[float] = None
    cro_score: Optional[float] = None
    summary: str = ""
    voice: str = ""
    clarity: str = ""
    persuasion: str = ""
    audience_fit: str = ""
    cta_quality: str = ""
    insights: Dict[str, str] = Field(default_factory=dict)
    what_works: List[str] = Field(default_factory=list)
    issues: List[PageAnalysisIssue] = Field(default_factory=list)
    words_read: int = 0
    words_total: int = 0
    tokens_used: int = 0
    token_limit: Optional[int] = None


class PageReport(BaseModel):
    url: str
    page_type: str = "general"
    title: Optional[str] = None
    overall_score: Optional[float] = None
    seo: PageSeoAudit = Field(default_factory=PageSeoAudit)
    ai_analysis: PageInDepthAnalysis = Field(default_factory=PageInDepthAnalysis)
    copywriting: PageCopyAudit = Field(default_factory=PageCopyAudit)
    ux: PageUxSignals = Field(default_factory=PageUxSignals)
    findings: List[str] = Field(default_factory=list)
    h1_tags: List[str] = Field(default_factory=list)
    is_homepage: bool = False
    status_code: int = 200
    word_count: int = 0

class RenderedVsRawDelta(BaseModel):
    raw_word_count: int = 0
    rendered_word_count: int = 0
    word_count_delta: int = 0
    raw_headings: List[str] = Field(default_factory=list)
    rendered_headings: List[str] = Field(default_factory=list)
    js_only_headings: List[str] = Field(default_factory=list)
    raw_internal_links: int = 0
    rendered_internal_links: int = 0
    js_only_links_count: int = 0
    js_dependency_risk: str = "LOW"  # "LOW" | "MEDIUM" | "CRITICAL"

class IndexationPageStatus(BaseModel):
    url: str
    status_code: int = 200
    crawlable: bool = True
    indexable: bool = True
    indexed_state: str = "UNVERIFIED_NO_GSC"  # "INDEXED" | "NOT_INDEXED" | "UNVERIFIED_NO_GSC"
    canonical_declared: Optional[str] = None
    canonical_selected: Optional[str] = None
    canonical_match: bool = True
    has_noindex: bool = False
    x_robots_tag: Optional[str] = None
    robots_blocked: bool = False
    is_soft_404: bool = False
    is_duplicate: bool = False
    duplicate_of_url: Optional[str] = None
    gsc_coverage_state: Optional[str] = None  # "Discovered - currently not indexed", "Crawled - currently not indexed", etc.
    alternate_canonical: Optional[str] = None
    is_redirect: bool = False
    redirect_target: Optional[str] = None
    is_js_only_content: bool = False
    blocked_resources: List[str] = Field(default_factory=list)
    render_delta: Optional[RenderedVsRawDelta] = None

class IndexationAuditRollup(BaseModel):
    total_pages_evaluated: int = 0
    crawlable_count: int = 0
    indexable_count: int = 0
    indexed_count: int = 0
    blocked_by_robots_count: int = 0
    noindex_count: int = 0
    x_robots_tag_count: int = 0
    soft_404_count: int = 0
    duplicate_count: int = 0
    canonical_mismatch_count: int = 0
    discovered_not_indexed_count: int = 0
    crawled_not_indexed_count: int = 0
    alternate_canonical_count: int = 0
    redirect_count: int = 0
    js_dependent_count: int = 0
    blocked_resources_count: int = 0
    pages: List[IndexationPageStatus] = Field(default_factory=list)
    summary: str = ""

class CoverageMetrics(BaseModel):
    discovered_total: int = 0
    eligible_total: int = 0
    excluded_total: int = 0
    tested_pages: int = 0
    failed_total: int = 0
    sample_coverage_pct: float = 0.0
    discovery_coverage_pct: Optional[float] = None
    discovery_truncated: bool = False
    sampling_status: str = "SAMPLED_AUDIT"


class TtfbStats(BaseModel):
    mean_ms: float = 0.0
    median_ms: float = 0.0
    max_ms: float = 0.0
    min_ms: float = 0.0
    p90_ms: float = 0.0
    outlier_urls: List[str] = Field(default_factory=list)
    outlier_explanation: Optional[str] = None
    page_measurements: Dict[str, float] = Field(default_factory=dict)


class CanonicalUrlEntry(BaseModel):
    url: str
    normalized_url: str
    status: str = "discovered_untested"  # tested | failed | excluded | discovered_untested
    source: str = "sitemap"              # seed | sitemap | link
    http_status: Optional[int] = None
    ttfb_ms: Optional[float] = None
    origin_http_ttfb_ms: Optional[float] = None
    evidence_ids: List[str] = Field(default_factory=list)
    finding_ids: List[str] = Field(default_factory=list)


class CanonicalUrlRegistry(BaseModel):
    entries: Dict[str, CanonicalUrlEntry] = Field(default_factory=dict)
    discovered_total: int = 0
    eligible_total: int = 0
    tested_total: int = 0
    failed_total: int = 0
    excluded_total: int = 0


class CrawlInventory(BaseModel):
    discovered_total: int = 0
    eligible_total: int = 0
    queued_total: int = 0
    fetched_total: int = 0
    rendered_total: int = 0
    analyzed_total: int = 0
    excluded_total: int = 0
    failed_total: int = 0
    untested_total: int = 0
    url_coverage_pct: Optional[float] = None
    sample_coverage_pct: Optional[float] = None
    discovery_coverage_pct: Optional[float] = None
    discovery_truncated: bool = False
    coverage_denominator: str = "eligible_total"
    discovered_via_sitemap: int = 0
    discovered_via_links: int = 0
    seed_urls_count: int = 1
    sampling_status: str = "NOT_ASSESSED"  # NOT_ASSESSED | FULL_CRAWL | SAMPLED_AUDIT | INTERRUPTED | PARTIAL
    tested_pages: int = 0  # alias for analyzed_total
    total_unique_discovered: int = 0  # alias for discovered_total
    total_crawled_tested: int = 0  # alias for analyzed_total
    urls_deeply_inspected: int = 0
    urls_tested_by_specialist: Dict[str, int] = Field(default_factory=dict)
    urls_with_verified_findings: int = 0

    def calculate_coverage(self) -> Optional[float]:
        from app.seo.audit.discovery.coverage import calculate_crawl_coverage

        denom = self.eligible_total if self.eligible_total > 0 else self.discovered_total
        tested = self.analyzed_total if self.analyzed_total > 0 else self.tested_pages
        if denom <= 0:
            return None
        return calculate_crawl_coverage(tested, denom)

class ExternalDataSource(BaseModel):
    source_name: str
    connection_status: str = "NOT_CONNECTED"  # CONNECTED, NOT_CONNECTED, NOT_CONFIGURED, UNAVAILABLE
    provider: Optional[str] = None
    last_synced_at: Optional[str] = None
    metrics_available: List[str] = Field(default_factory=list)
    limitations: Optional[str] = None

class QualityGateResult(BaseModel):
    gate_id: str
    gate_name: str
    status: str = "PASS"  # PASS, WARNING, FAIL
    passed: bool = True
    details: str = ""
    remediation_required: Optional[str] = None
    blocking: bool = True

class CrawlManifest(BaseModel):
    domain: str = ""
    base_url: str = ""
    total_pages_discovered: int = 0
    total_pages_crawled: int = 0
    pages: List[PageEvidence] = Field(default_factory=list)
    sitemap_found: bool = False
    sitemap_url: Optional[str] = None
    robots_txt_found: bool = False
    robots_txt_content: Optional[str] = None
    # Tri-state probe results. robots_txt_found=False alone cannot distinguish "404" from
    # "fetch failed / never checked"; only status MISSING means the file is absent.
    robots_txt_status: str = "NOT_MEASURED"  # PRESENT | MISSING | NOT_MEASURED
    llms_txt_status: str = "NOT_MEASURED"    # PRESENT | MISSING | NOT_MEASURED
    llms_txt_found: Optional[bool] = None    # None = not measured
    llms_txt_content: Optional[str] = None
    llms_full_txt_status: str = "NOT_MEASURED"  # PRESENT | MISSING | NOT_MEASURED
    llms_full_txt_content: Optional[str] = None
    sitemap_status: str = "NOT_MEASURED"     # PRESENT | MISSING | NOT_MEASURED (SEO-17)
    crawl_health: Dict[str, Any] = Field(default_factory=dict)
    redirect_chains: List[Dict[str, Any]] = Field(default_factory=list)
    crawl_budget: Dict[str, Any] = Field(default_factory=dict)
    sitemap_urls: List[str] = Field(default_factory=list)
    orphan_urls: List[str] = Field(default_factory=list)
    indexation_rollup: Optional[IndexationAuditRollup] = None
    crawl_inventory: Union[CrawlInventory, Dict[str, Any]] = Field(default_factory=dict)
    url_coverage_pct: Optional[float] = None
    sample_coverage_pct: Optional[float] = None
    discovery_coverage_pct: Optional[float] = None
    discovery_truncated: bool = False
    ttfb_stats: Optional[TtfbStats] = None
    sampling_status: str = "NOT_ASSESSED"  # NOT_ASSESSED | FULL_CRAWL | SAMPLED_AUDIT | INTERRUPTED | PARTIAL
    discovered_urls: List[str] = Field(default_factory=list)
    discovered_via_links: List[str] = Field(default_factory=list)
    discovered_via_sitemap: List[str] = Field(default_factory=list)
    discovered_via_pagination: List[str] = Field(default_factory=list)
    untested_discovered_urls: List[str] = Field(default_factory=list)
    duplicate_clusters: List[Dict[str, Any]] = Field(default_factory=list)
    canonical_conflicts: List[Dict[str, Any]] = Field(default_factory=list)
    template_diagnostics: List[Dict[str, Any]] = Field(default_factory=list)
    exclusion_breakdown: Dict[str, int] = Field(default_factory=dict)
    coverage_report: Optional[Dict[str, Any]] = None
    crawl_profile_used: str = "STANDARD"
    js_render_mode_used: str = "auto"
    # Enterprise page packs: credit usage, URL inventory, light checks and PDF audit.
    commercial_usage: Optional[Dict[str, Any]] = None
    url_inventory: Optional[Dict[str, Any]] = None
    light_check_summary: Optional[Dict[str, Any]] = None
    pdf_audit: Optional[Dict[str, Any]] = None
    link_check_summary: Optional[Dict[str, Any]] = None

    @field_validator("js_render_mode_used", mode="before")
    @classmethod
    def _js_render_mode_used_string(cls, value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "auto"
        return str(value)

class UntrustedObservation(BaseModel):
    id: str
    source_url: str
    content_sha256: str
    observation_type: str  # "dom_text", "script", "meta", "heading"
    sanitized_content: str
    has_pii: bool = False
    has_injection_vector: bool = False
    redacted_fields: List[str] = Field(default_factory=list)
    is_untrusted_web_input: bool = True

class ChartSpecification(BaseModel):
    id: str
    chart_type: str  # 'radar' | 'latency_curve' | 'defect_donut' | 'engine_comparison_bar' | 'journey_funnel' | 'content_depth_bar'
    title: str
    subtitle: str
    ai_insight: str
    category: str  # 'OVERALL' | 'TECHNICAL_SEO' | 'GEO' | 'UX_CONVERSION' | 'CONTENT' | 'COMMERCIAL'
    data: Dict[str, Any] = Field(default_factory=dict)
    config: Dict[str, Any] = Field(default_factory=dict)
    is_recommended: bool = True
    priority_order: int = 1

class SpotlightMetric(BaseModel):
    id: str
    label: str
    value: Union[str, int, float]
    unit: Optional[str] = None
    change_indicator: Optional[str] = None
    status: str = "neutral"  # "good" | "warning" | "bad" | "neutral"
    significance: str
    category: str

class VisualIntelligencePayload(BaseModel):
    ai_rationale: str
    audit_case_profile: str
    selected_visualizations: List[ChartSpecification] = Field(default_factory=list)
    spotlight_metrics: List[SpotlightMetric] = Field(default_factory=list)
    available_customizations: List[str] = Field(default_factory=list)
    generated_at: str

    @property
    def charts(self) -> List[ChartSpecification]:
        return self.selected_visualizations

# ===========================================================================
# 40-PAGE ENTERPRISE AUDIT ROLLUP & PARAMETER MODELS
# ===========================================================================

class MetaBucketItem(BaseModel):
    url: str
    text: Optional[str] = None
    char_length: int = 0
    pixel_length: int = 0

class MetaBucketRollup(BaseModel):
    total_pages_evaluated: int = 0
    # Titles
    missing_titles: List[MetaBucketItem] = Field(default_factory=list)
    too_short_titles: List[MetaBucketItem] = Field(default_factory=list)  # <30 chars
    optimal_titles: List[MetaBucketItem] = Field(default_factory=list)    # 50-60 chars
    too_long_titles: List[MetaBucketItem] = Field(default_factory=list)    # >60 chars
    duplicate_titles: List[MetaBucketItem] = Field(default_factory=list)  # same title across URLs
    title_issue_count: int = 0
    # Descriptions
    missing_descriptions: List[MetaBucketItem] = Field(default_factory=list)
    too_short_descriptions: List[MetaBucketItem] = Field(default_factory=list)  # <70 chars
    optimal_descriptions: List[MetaBucketItem] = Field(default_factory=list)    # 150-160 chars
    too_long_descriptions: List[MetaBucketItem] = Field(default_factory=list)   # >160 chars
    duplicate_descriptions: List[MetaBucketItem] = Field(default_factory=list)
    description_issue_count: int = 0
    # Pixel Truncation
    truncated_pixel_titles: List[MetaBucketItem] = Field(default_factory=list)  # >580px
    truncated_pixel_descriptions: List[MetaBucketItem] = Field(default_factory=list)  # >960px
    # Title / H1 Collision
    h1_title_collision_count: int = 0
    h1_title_collision_urls: List[str] = Field(default_factory=list)
    # Templated Metadata & Scaled Content Abuse (Google QRG §4.6.5)
    templated_metadata_count: int = 0
    templated_metadata_urls: List[str] = Field(default_factory=list)
    templated_metadata_findings: List[Dict[str, Any]] = Field(default_factory=list)
    site_templated_risk: str = "none"
    title_summary: str = ""
    description_summary: str = ""

class HeadingIssueItem(BaseModel):
    url: str
    headings: List[str] = Field(default_factory=list)
    issue_type: str = ""
    detail: str = ""

class HeadingHierarchyRollup(BaseModel):
    total_pages_evaluated: int = 0
    missing_h1: List[HeadingIssueItem] = Field(default_factory=list)
    multiple_h1: List[HeadingIssueItem] = Field(default_factory=list)
    short_h1: List[HeadingIssueItem] = Field(default_factory=list)  # <10 chars
    long_h1: List[HeadingIssueItem] = Field(default_factory=list)   # >70 chars
    duplicate_h1: List[HeadingIssueItem] = Field(default_factory=list)
    hierarchy_violations: List[Dict[str, Any]] = Field(default_factory=list)
    outline_tree_sample: List[Dict[str, Any]] = Field(default_factory=list)
    total_heading_issues: int = 0
    h1_health_score: float = 100.0

class RedirectHop(BaseModel):
    status: int
    url: str
    location: Optional[str] = None

class HostVariantProbeResult(BaseModel):
    origin_url: str
    final_destination: str
    status_code: int
    hops: List[RedirectHop] = Field(default_factory=list)
    hop_count: int = 0
    proper_canonical_redirect: bool = False
    error: Optional[str] = None

class RedirectAuditReport(BaseModel):
    target_domain: str
    canonical_destination: str
    host_variants: Dict[str, HostVariantProbeResult] = Field(default_factory=dict)
    proper_301_consolidation: bool = False
    has_chain_gt_1_hop: bool = False
    has_redirect_loop: bool = False
    redirects_to_4xx: bool = False
    chains_recorded: List[Dict[str, Any]] = Field(default_factory=list)
    summary: str = ""

class ClickDepthReport(BaseModel):
    homepage_url: str
    total_pages_analyzed: int = 0
    depth_1_count: int = 0
    depth_2_count: int = 0
    depth_3_count: int = 0
    depth_4_plus_count: int = 0
    max_click_depth: int = 0
    pages_by_depth: Dict[str, List[str]] = Field(default_factory=dict)
    depth_distribution_pct: Dict[str, float] = Field(default_factory=dict)
    high_depth_warning_count: int = 0
    # Crawled pages with no link path from the homepage inside the crawled sample. Their real depth
    # is unknown (the linking pages may simply not have been crawled), so they are not "depth 4+".
    unreached_in_sample_count: int = 0
    link_graph_edges: int = 0
    status: str = "MEASURED"

class OrphanPageReport(BaseModel):
    total_sitemap_urls: int = 0
    total_crawled_urls: int = 0
    orphan_urls: List[str] = Field(default_factory=list)
    orphan_count: int = 0
    orphan_percentage: float = 0.0
    summary: str = ""
    link_graph_edges: int = 0
    status: str = "MEASURED"

class AnchorTextAudit(BaseModel):
    total_links_analyzed: int = 0
    generic_anchor_count: int = 0
    low_equity_terms_found: List[Dict[str, Any]] = Field(default_factory=list)
    flagged_anchor_instances: List[Dict[str, str]] = Field(default_factory=list)
    summary: str = ""

class FormAuditItem(BaseModel):
    page_url: str
    form_id: Optional[str] = None
    form_action: Optional[str] = None
    input_count: int = 0
    missing_labels_count: int = 0
    input_types: List[str] = Field(default_factory=list)
    submit_button_text: str = ""
    has_captcha_or_honeypot: bool = False
    has_confirmation_destination: bool = False
    friction_risk: str = "LOW"  # "LOW" | "MEDIUM" | "HIGH"
    required_fields_count: int = 0
    placeholders_as_labels_count: int = 0
    autofill_supported_count: int = 0
    mobile_keyboard_optimized: bool = True
    privacy_notice_present: bool = False
    validation_messages_present: bool = False

    @property
    def action(self) -> Optional[str]:
        return self.form_action

    @property
    def url(self) -> str:
        return self.page_url

    @property
    def field_count(self) -> int:
        return self.input_count

    @property
    def cta_text(self) -> str:
        return self.submit_button_text

    @property
    def has_labels(self) -> bool:
        return self.missing_labels_count == 0

class FormAuditReport(BaseModel):
    total_forms_detected: int = 0
    forms: List[FormAuditItem] = Field(default_factory=list)
    forms_with_missing_labels: int = 0
    forms_without_captcha: int = 0
    forms_without_confirmation: int = 0
    cro_friction_grade: str = "A"
    friction_score: float = 0.0
    actionable_remedies: List[str] = Field(default_factory=list)
    forms_with_autofill_support: int = 0
    forms_with_mobile_keyboards: int = 0
    forms_with_privacy_notices: int = 0
    controlled_test_disclaimer: str = "Automated inspection only. No live customer data was submitted to external endpoints."

class CtaAuditItem(BaseModel):
    page_url: str
    cta_text: str
    element_type: str = "a"  # "a" | "button" | "input"
    target_url: Optional[str] = None
    intent_category: str = "HIGH_INTENT"  # "HIGH_INTENT" | "EXPLORATORY" | "PASSIVE_GENERIC"
    placement_zone: str = "BODY"  # "HERO" | "HEADER" | "BODY" | "FOOTER"
    is_passive_friction: bool = False
    suggested_rewrite: Optional[str] = None
    is_primary: bool = False
    contrast_ratio: Optional[float] = None
    is_accessible_touch_target: bool = True
    destination_valid: bool = True
    is_repeated: bool = False
    prominence_score: float = 75.0

    @property
    def location(self) -> str:
        return self.placement_zone or "Page DOM"

    @property
    def text(self) -> str:
        return self.cta_text

    @property
    def role(self) -> str:
        return f"{self.intent_category.replace('_', ' ').title()} ({self.element_type})"

    @property
    def intent_tier(self) -> str:
        return self.intent_category

    @property
    def assessment(self) -> str:
        if self.suggested_rewrite:
            return f"Rewrite suggestion: '{self.suggested_rewrite}'"
        return "Observed in crawled DOM."

class CtaAnalysisRollup(BaseModel):
    total_ctas_detected: int = 0
    high_intent_count: int = 0
    exploratory_count: int = 0
    passive_generic_count: int = 0
    pages_without_ctas: List[str] = Field(default_factory=list)
    has_hero_cta: bool = False
    hero_cta_text: Optional[str] = None
    ctas: List[CtaAuditItem] = Field(default_factory=list)
    action_clarity_score: float = 0.0
    primary_ctas_count: int = 0
    secondary_ctas_count: int = 0
    contrast_pass_rate: float = 100.0
    repeated_consistency_detected: bool = False

class SocialProofAuditRollup(BaseModel):
    total_testimonials: int = 0
    client_logos_detected: int = 0
    quantified_proof_claims: List[str] = Field(default_factory=list)
    trust_badges_detected: List[str] = Field(default_factory=list)
    has_privacy_policy: bool = False
    has_terms_of_service: bool = False
    trust_authority_score: float = 0.0
    risk_level: str = "LOW"

class PricingPsychologyRollup(BaseModel):
    pricing_page_detected: bool = False
    pricing_url: Optional[str] = None
    detected_tiers_count: int = 0
    has_billing_toggle: bool = False
    has_money_back_guarantee: bool = False
    has_free_trial: bool = False
    guarantee_signals: List[str] = Field(default_factory=list)
    commercial_transparency_score: float = 0.0

class ValuePropClarityAudit(BaseModel):
    hero_headline: Optional[str] = None
    hero_subhead: Optional[str] = None
    headline_word_count: int = 0
    customer_centricity_ratio: float = 0.0
    has_adjacent_cta: bool = False
    clarity_grade: str = "B"
    observations: List[str] = Field(default_factory=list)

class CroAuditReport(BaseModel):
    overall_cro_score: float = 75.0
    cro_grade: str = "B"
    cta_analysis: CtaAnalysisRollup = Field(default_factory=CtaAnalysisRollup)
    social_proof: SocialProofAuditRollup = Field(default_factory=SocialProofAuditRollup)
    pricing_psychology: PricingPsychologyRollup = Field(default_factory=PricingPsychologyRollup)
    value_prop: ValuePropClarityAudit = Field(default_factory=ValuePropClarityAudit)
    form_friction: Optional[FormAuditReport] = None
    actionable_remedies: List[str] = Field(default_factory=list)
    # Separate from overall_cro_score. The four CRO dimensions live here and are not blended into the sealed category score.
    intelligence: Optional[Dict[str, Any]] = None

    @property
    def primary_cta_text(self) -> Optional[str]:
        if self.cta_analysis and self.cta_analysis.hero_cta_text:
            return self.cta_analysis.hero_cta_text
        if self.cta_analysis and self.cta_analysis.ctas:
            return self.cta_analysis.ctas[0].cta_text
        return None

    @property
    def ctas(self) -> List[Any]:
        if self.cta_analysis and self.cta_analysis.ctas:
            return self.cta_analysis.ctas
        return []

    @property
    def cta_inventory(self) -> List[Any]:
        return self.ctas

    @property
    def trust_signals(self) -> List[Dict[str, Any]]:
        signals: List[Dict[str, Any]] = []
        if self.social_proof:
            for badge in (self.social_proof.trust_badges_detected or []):
                signals.append({"name": "Trust Badge / Certification", "detail": badge})
            for claim in (self.social_proof.quantified_proof_claims or []):
                signals.append({"name": "Quantified Proof Claim", "detail": claim})
            if self.social_proof.client_logos_detected:
                signals.append({"name": "Client / Partner Logos", "detail": f"{self.social_proof.client_logos_detected} logos detected"})
            if self.social_proof.total_testimonials:
                signals.append({"name": "Customer Testimonials", "detail": f"{self.social_proof.total_testimonials} testimonials detected"})
        if self.pricing_psychology:
            for sig in (self.pricing_psychology.guarantee_signals or []):
                signals.append({"name": "Guarantee / Risk Reversal", "detail": sig})
            if self.pricing_psychology.has_money_back_guarantee:
                signals.append({"name": "Money-Back Guarantee", "detail": "Detected in commercial copy"})
        return signals

    @property
    def form_audit(self) -> Optional[Any]:
        return self.form_friction

class MediaAssetItem(BaseModel):
    url: str
    page_url: str
    alt_text: Optional[str] = None
    has_alt: bool = True
    is_empty_alt: bool = False
    has_dimensions: bool = True
    format: str = "other"  # "png", "jpeg", "webp", "avif", "svg", etc.
    is_modern_format: bool = False
    is_insecure_http: bool = False

class MediaAssetAuditReport(BaseModel):
    total_images_analyzed: int = 0
    missing_alt_count: int = 0
    empty_alt_count: int = 0
    missing_dimensions_count: int = 0  # CLS hazard
    modern_format_count: int = 0
    non_modern_format_count: int = 0
    mixed_content_count: int = 0
    mixed_content_urls: List[str] = Field(default_factory=list)
    cls_risk_images: List[Dict[str, str]] = Field(default_factory=list)
    missing_alt_images: List[Dict[str, Any]] = Field(default_factory=list)
    flagged_images: List[MediaAssetItem] = Field(default_factory=list)
    decorative_alt_compliant_count: int = 0
    summary: str = ""



class WcagViolation(BaseModel):
    rule_id: str
    wcag_criterion: str  # e.g. "1.1.1 Non-text Content", "1.4.3 Contrast (Minimum)"
    level: str = "AA"     # "A" | "AA" | "AAA"
    principle: str = "Perceivable"  # "Perceivable" | "Operable" | "Understandable" | "Robust"
    category: str = "images"  # "contrast", "keyboard", "forms", "headings", "landmarks", "aria", "links", "tables", "navigation", "images", "viewport"
    severity: Severity = Severity.MEDIUM
    impact: ImpactLevel = ImpactLevel.MEDIUM
    description: str
    selector: Optional[str] = None
    snippet: Optional[str] = None
    url: str
    recommendation: str


class WcagCategoryScore(BaseModel):
    category: str
    name: str
    passed: int = 0
    violations: int = 0
    score: float = 100.0


class WcagAuditSummary(BaseModel):
    total_checks_performed: int = 0
    violations_count: int = 0
    passed_checks_count: int = 0
    compliance_score: float = 100.0  # 0 to 100
    conformance_status: str = "PASS"  # "PASS" | "NEEDS_ATTENTION" | "NON_COMPLIANT"
    violations: List[WcagViolation] = Field(default_factory=list)
    principle_scores: Dict[str, float] = Field(default_factory=dict)
    category_breakdown: List[WcagCategoryScore] = Field(default_factory=list)

class SecurityAuditReport(BaseModel):
    target_domain: str = ""
    score: Optional[float] = None
    grade: Optional[str] = None
    hsts_enabled: bool = False
    hsts_header: Optional[str] = None
    csp_enabled: bool = False
    csp_header: Optional[str] = None
    x_frame_options: Optional[str] = None
    x_content_type_options: Optional[str] = None
    referrer_policy: Optional[str] = None
    permissions_policy: Optional[str] = None
    information_disclosure_headers: List[Dict[str, str]] = Field(default_factory=list)
    insecure_cookies: List[str] = Field(default_factory=list)
    critical_findings: List[str] = Field(default_factory=list)
    recommended_headers: Dict[str, str] = Field(default_factory=dict)
    summary: str = ""

class SchemaIssue(BaseModel):
    url: str
    schema_type: str
    severity: str = "ERROR"  # "ERROR" (blocks rich results) | "WARNING" (missing recommended field)
    field: str
    message: str

class SchemaValidationReport(BaseModel):
    total_pages_with_schema: int = 0
    total_entities_detected: int = 0
    valid_entities_count: int = 0
    entities_with_errors_count: int = 0
    entities_with_warnings_count: int = 0
    detected_types: List[str] = Field(default_factory=list)
    issues: List[SchemaIssue] = Field(default_factory=list)
    summary: str = ""
    json_ld_blocks: int = 0
    microdata_blocks: int = 0
    syntax_valid: bool = True
    semantic_validation: str = "PASS"  # PASS | PARTIAL | FAIL | NOT_MEASURED
    evidence_ids: List[str] = Field(default_factory=list)
    canonical_inventory: Dict[str, Any] = Field(default_factory=dict)
    has_explicit_organization_schema: bool = False
    has_graph_organization_reference: bool = False

class PerEngineAiScore(BaseModel):
    engine_name: str  # "ChatGPT / SearchGPT" | "Perplexity" | "Google AI Overviews" | "Claude / Gemini"
    score: float = 0.0
    grade: str = "C"
    readiness_band: str = "medium"  # "high" | "medium" | "low"
    evaluation_type: str = "Rule-based on-page readiness (no engine queried, no AI model used)"
    strengths: List[str] = Field(default_factory=list)
    critical_gaps: List[str] = Field(default_factory=list)
    recommended_fixes: List[str] = Field(default_factory=list)

class InformationGainReport(BaseModel):
    score: Optional[float] = None
    grade: Optional[str] = None
    has_proprietary_statistics: bool = False
    has_benchmark_tables: bool = False
    has_methodology_section: bool = False
    has_executive_quotes: bool = False
    fluff_ratio_score: Optional[float] = None
    original_data_signals: List[str] = Field(default_factory=list)
    commodity_fluff_signals: List[str] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)

class AiBotDirectivesReport(BaseModel):
    robots_txt_status: str = "NOT_MEASURED"
    robots_measured: bool = False
    gptbot_allowed: bool = False
    perplexitybot_allowed: bool = False
    claudebot_allowed: bool = False
    google_extended_allowed: bool = False
    llms_txt_found: bool = False
    llms_txt_url: Optional[str] = None
    llms_txt_generated: Optional[str] = None
    recommendations: List[str] = Field(default_factory=list)

class PerEngineAiMatrix(BaseModel):
    chatgpt: PerEngineAiScore
    perplexity: PerEngineAiScore
    google_aio: PerEngineAiScore
    claude_gemini: PerEngineAiScore
    overall_engine_score: float = 0.0
    overall_engine_grade: str = "B"
    measurement_mode: str = "HEURISTIC_RULES"
    measurement_note: str = (
        "Rule-based on-page checks (keyword and structure rules). These scores are not live queries "
        "and do not use an AI model. "
        "Google AI Overviews, Google AI Mode, and Bing Copilot were not queried."
    )
    information_gain: InformationGainReport
    ai_bot_directives: AiBotDirectivesReport

class CanonicalAuditItem(BaseModel):
    url: str
    canonical_url: Optional[str] = None
    status: str = "self"  # "self" | "canonicalized" | "missing" | "broken" | "relative" | "multiple" | "cross_domain"
    detail: str = ""
    is_issue: bool = False
    severity: str = "INFO"

class CanonicalAuditRollup(BaseModel):
    total_pages_evaluated: int = 0
    self_canonical_count: int = 0
    canonicalized_count: int = 0
    missing_canonical_count: int = 0
    broken_canonical_count: int = 0
    relative_canonical_count: int = 0
    multiple_canonical_count: int = 0
    cross_domain_canonical_count: int = 0
    canonical_health_score: float = 100.0
    items: List[CanonicalAuditItem] = Field(default_factory=list)
    summary: str = ""

class HttpStatusItem(BaseModel):
    url: str
    status_code: int = 200
    status_class: str = "2xx"  # "2xx" | "3xx" | "4xx" | "5xx"
    status_text: str = "OK"
    redirect_target: Optional[str] = None
    inlinks_count: int = 0

class BrokenLinkRecord(BaseModel):
    source_url: str
    target_url: str
    anchor_text: str = ""
    status_code: int = 404
    error_type: str = "404 Not Found"

class HttpStatusBreakdown(BaseModel):
    total_urls_checked: int = 0
    count_2xx: int = 0
    count_3xx: int = 0
    count_4xx: int = 0
    count_5xx: int = 0
    status_health_score: float = 100.0
    pages_2xx: List[HttpStatusItem] = Field(default_factory=list)
    pages_3xx: List[HttpStatusItem] = Field(default_factory=list)
    pages_4xx: List[HttpStatusItem] = Field(default_factory=list)
    pages_5xx: List[HttpStatusItem] = Field(default_factory=list)
    broken_links: List[BrokenLinkRecord] = Field(default_factory=list)
    summary: str = ""

class CompetitorSeoParityProfile(BaseModel):
    domain: str
    brand_name: str
    is_target: bool = False
    pages_sampled: int = 1
    technical_health_score: Optional[int] = None
    onpage_score: Optional[int] = None
    content_depth_score: Optional[int] = None
    schema_score: Optional[int] = None
    overall_seo_score: Optional[int] = None
    avg_ttfb_ms: float = 0.0
    http_200_rate_pct: float = 100.0
    title_optimal_pct: float = 100.0
    meta_optimal_pct: float = 100.0
    h1_health_pct: float = 100.0
    avg_word_count: int = 0
    schema_types_count: int = 0
    has_breadcrumbs: bool = False
    modern_image_pct: float = 0.0
    summary_verdict: str = ""

class CompetitorSeoParityMatrix(BaseModel):
    target_domain: str
    competitors: List[CompetitorSeoParityProfile] = Field(default_factory=list)
    target_rank: int = 1
    peer_avg_seo_score: Optional[int] = None
    top_advantages: List[str] = Field(default_factory=list)
    critical_deficits: List[str] = Field(default_factory=list)
    strategic_takeaway: str = ""

class CausalDiagnosticChain(BaseModel):
    bottleneck_id: str
    title: str
    primary_category: Category
    observed_symptoms: List[str] = Field(default_factory=list)
    inferred_root_cause: str
    business_consequence: str
    prescribed_remediation: str
    expected_mechanism: str
    verification_step: str
    external_verification: str
    projected_outcome: str
    severity: Severity = Severity.HIGH
    confidence: float = 0.90
    contributing_finding_ids: List[str] = Field(default_factory=list)

class NapRecord(BaseModel):
    page_url: str
    phone_numbers: List[str] = Field(default_factory=list)
    addresses: List[str] = Field(default_factory=list)
    has_map_embed: bool = False
    map_embed_urls: List[str] = Field(default_factory=list)
    gbp_links: List[str] = Field(default_factory=list)
    citation_links: List[str] = Field(default_factory=list)

class LocalLandingPageAudit(BaseModel):
    url: str
    target_location: Optional[str] = None
    has_unique_nap: bool = False
    has_local_schema: bool = False
    has_map: bool = False
    has_local_reviews: bool = False
    status: str = "PASS"  # "PASS" | "INCOMPLETE" | "CRITICAL"
    issues: List[str] = Field(default_factory=list)

class LocalSeoAuditReport(BaseModel):
    status: str = "PASS"  # "PASS" | "NEEDS_ATTENTION" | "NOT_APPLICABLE" | "FAILED"
    nap_consistency_score: float = 100.0  # 0 - 100
    detected_company_name: Optional[str] = None
    consistent_phone: Optional[str] = None
    consistent_address: Optional[str] = None
    phone_conflicts: List[Dict[str, Any]] = Field(default_factory=list)
    address_conflicts: List[Dict[str, Any]] = Field(default_factory=list)
    has_google_business_profile: bool = False
    gbp_urls: List[str] = Field(default_factory=list)
    has_google_maps_embed: bool = False
    local_citations_found: List[str] = Field(default_factory=list)
    local_business_schema_found: bool = False
    local_schema_completeness_pct: float = 0.0
    schema_missing_fields: List[str] = Field(default_factory=list)
    local_landing_pages: List[LocalLandingPageAudit] = Field(default_factory=list)
    nap_records: List[NapRecord] = Field(default_factory=list)
    summary: str = ""

    # Compatibility aliases
    gbp_links: List[str] = Field(default_factory=list)
    has_map_embed: bool = False
    nap_consistency_pct: float = 100.0
    is_local_detected: bool = False

    @model_validator(mode="after")
    def populate_local_compat(self) -> "LocalSeoAuditReport":
        if not self.gbp_links and self.gbp_urls:
            self.gbp_links = list(self.gbp_urls)
        if not self.has_map_embed:
            self.has_map_embed = self.has_google_maps_embed
        if self.nap_consistency_pct == 100.0 and self.nap_consistency_score != 100.0:
            self.nap_consistency_pct = self.nap_consistency_score
        if not self.is_local_detected:
            self.is_local_detected = self.has_google_business_profile or bool(self.gbp_urls) or self.local_business_schema_found
        return self

class HreflangEntry(BaseModel):
    hreflang: str
    href: str

class HreflangValidationIssue(BaseModel):
    url: str
    issue_type: str  # "invalid_language_code" | "missing_return_tag" | "missing_x_default" | "canonical_conflict" | "lang_mismatch"
    severity: str    # "ERROR" | "WARNING"
    target_hreflang: Optional[str] = None
    target_url: Optional[str] = None
    message: str

class HreflangMatrixItem(BaseModel):
    url: str
    declared_lang: Optional[str] = None
    alternates_count: int = 0
    alternates: List[HreflangEntry] = Field(default_factory=list)
    has_x_default: bool = False
    return_tags_valid: bool = True
    missing_return_tags: List[str] = Field(default_factory=list)
    canonical_aligned: bool = True

class InternationalSeoAuditReport(BaseModel):
    status: str = "PASS"  # "PASS" | "WARNING" | "FAILED" | "NOT_APPLICABLE"
    is_multilingual: bool = False
    total_pages_with_hreflang: int = 0
    locales_detected: List[str] = Field(default_factory=list)
    has_x_default: bool = False
    return_tags_healthy: bool = True
    issues: List[HreflangValidationIssue] = Field(default_factory=list)
    matrix: List[HreflangMatrixItem] = Field(default_factory=list)
    summary: str = ""

    # Compatibility aliases
    detected_languages: List[str] = Field(default_factory=list)
    missing_return_tags_count: int = 0
    is_international_detected: bool = False

    @model_validator(mode="after")
    def populate_intl_compat(self) -> "InternationalSeoAuditReport":
        if not self.detected_languages and self.locales_detected:
            self.detected_languages = list(self.locales_detected)
        if not self.is_international_detected:
            self.is_international_detected = self.is_multilingual or bool(self.locales_detected)
        if self.missing_return_tags_count == 0 and self.issues:
            self.missing_return_tags_count = len([iss for iss in self.issues if getattr(iss, "issue_type", "") == "missing_return_tag"])
        return self

class CannibalizationCluster(BaseModel):
    cluster_id: str
    primary_topic: str
    urls: List[str] = Field(default_factory=list)
    similarity_score: float = 0.0  # 0.0 - 1.0
    shared_headings: List[str] = Field(default_factory=list)
    recommendation: str = ""

class PageContentAuthority(BaseModel):
    url: str
    word_count: int = 0
    topical_entities: List[str] = Field(default_factory=list)
    information_gain_score: float = 0.0  # 0 - 100
    original_data_points: int = 0
    first_party_evidence_markers: List[str] = Field(default_factory=list)
    expert_signals: List[str] = Field(default_factory=list)
    unbacked_claims: List[str] = Field(default_factory=list)
    search_intent: str = "INFORMATIONAL"  # "INFORMATIONAL" | "COMMERCIAL" | "TRANSACTIONAL" | "NAVIGATIONAL"
    intent_mismatch: bool = False
    intent_notes: str = ""

class TopicalAuthorityAuditReport(BaseModel):
    status: str = "PASS"  # "PASS" | "NEEDS_IMPROVEMENT" | "THIN_COMMODITY"
    topical_coverage_score: float = 0.0  # 0 - 100
    avg_information_gain: float = 0.0    # 0 - 100
    total_original_data_points: int = 0
    first_party_evidence_density: float = 0.0
    pages_with_expert_signals: int = 0
    unbacked_claims_total: int = 0
    cannibalization_clusters: List[CannibalizationCluster] = Field(default_factory=list)
    search_intent_distribution: Dict[str, int] = Field(default_factory=dict)
    pages: List[PageContentAuthority] = Field(default_factory=list)
    summary: str = ""

class ProductSchemaIssue(BaseModel):
    url: str
    product_name: Optional[str] = None
    missing_fields: List[str] = Field(default_factory=list)
    has_merchant_return_policy: bool = False
    has_shipping_details: bool = False

class FacetedFilterTrap(BaseModel):
    url: str
    param_keys: List[str] = Field(default_factory=list)
    has_canonical: bool = False
    canonical_target: Optional[str] = None
    is_noindexed: bool = False
    risk_level: str = "HIGH"

class EcommerceSeoAuditReport(BaseModel):
    is_ecommerce_detected: bool = False
    status: str = "NOT_APPLICABLE"  # PASS | WARNING | CRITICAL | NOT_APPLICABLE
    detection_basis: str = ""
    products_analyzed: int = 0
    product_schema_compliance_pct: float = 0.0
    products_with_issues: List[ProductSchemaIssue] = Field(default_factory=list)
    faceted_urls_found: int = 0
    faceted_traps: List[FacetedFilterTrap] = Field(default_factory=list)
    out_of_stock_handling_notes: str = ""
    summary: str = ""

class SerpSnippetPreview(BaseModel):
    url: str
    desktop_title: str = ""
    desktop_title_pixel_width: int = 0
    desktop_title_truncated: bool = False
    mobile_title_truncated: bool = False
    meta_description: str = ""
    meta_description_pixel_width: int = 0
    meta_description_truncated: bool = False
    rich_snippet_eligible: bool = False
    rich_snippet_types: List[str] = Field(default_factory=list)
    snippet_badge: Optional[str] = None
    preview_url_display: str = ""

class SerpAppearanceReport(BaseModel):
    status: str = "PASS"  # PASS | WARNING | CRITICAL
    total_urls_evaluated: int = 0
    titles_truncated_count: int = 0
    descriptions_truncated_count: int = 0
    rich_snippets_supported_count: int = 0
    rich_snippet_readiness_pct: float = 0.0
    snippets: List[SerpSnippetPreview] = Field(default_factory=list)
    summary: str = ""

# ===========================================================================
# ENTERPRISE DIAGNOSTIC INVENTORY, PAGE ASSESSMENTS & CONSISTENCY MODELS
# ===========================================================================

class DiagnosticRecord(BaseModel):
    diagnostic_id: str
    chapter_num: str  # "01" .. "20"
    chapter_title: str
    subchapter: str
    applicable_url_types: List[str] = Field(default_factory=lambda: ["all"])
    preconditions: List[str] = Field(default_factory=list)
    required_data_sources: List[str] = Field(default_factory=list)
    test_performed: str
    status: str = "NOT_TESTED"  # Controlled statuses: PASSED, FAILED, NOT_TESTED, UNAVAILABLE, INFERRED, SAMPLED
    status_reason: str = ""
    evidence_references: List[str] = Field(default_factory=list)
    observed_value: Optional[Any] = None
    expected_condition: Optional[str] = None
    test_method: Optional[str] = None
    response_status: Optional[int] = None
    affected_urls: List[str] = Field(default_factory=list)
    affected_count: int = 0
    severity: str = "INFORMATIONAL"  # CRITICAL, HIGH, MEDIUM, LOW, INFORMATIONAL
    confidence: float = 0.90
    remediation_requirement: Optional[str] = None
    validation_test: Optional[str] = None

    @model_validator(mode="after")
    def _evidence_derived_confidence(self) -> "DiagnosticRecord":
        # NOT_TESTED/UNAVAILABLE carry no confidence; INFERRED/SAMPLED are capped; a typed-in value is an upper bound.
        from app.domain.evidence.confidence_policy import diagnostic_confidence
        derived = diagnostic_confidence(
            self.status,
            requested=self.confidence,
            evidence_references=self.evidence_references,
            observed_value=self.observed_value,
            response_status=self.response_status,
            affected_count=self.affected_count,
        )
        if derived != self.confidence:
            object.__setattr__(self, "confidence", derived)
        return self

    @field_validator("status", mode="before")
    @classmethod
    def normalize_status(cls, v: Any) -> str:
        s = str(getattr(v, "value", v) or "NOT_TESTED").upper()
        if s in ("PASSED", "PASS"):
            return "PASSED"
        if s in ("FAILED", "FAIL"):
            return "FAILED"
        if s in ("SAMPLED",):
            return "SAMPLED"
        if s in ("UNAVAILABLE", "NOT_CONNECTED"):
            return "UNAVAILABLE"
        if s in ("INFERRED", "INCONCLUSIVE"):
            return "INFERRED"
        if s in ("NOT_TESTED", "NOT_APPLICABLE"):
            return "NOT_TESTED"
        if s in ("WARNING", "WARN"):
            return "FAILED"
        return "NOT_TESTED"

class DiagnosticCoverageMatrix(BaseModel):
    total_diagnostics: int = 0
    passed_count: int = 0
    failed_count: int = 0
    warning_count: int = 0
    not_tested_count: int = 0
    unavailable_count: int = 0
    not_connected_count: int = 0
    not_applicable_count: int = 0
    inconclusive_count: int = 0
    inferred_count: int = 0
    sampled_count: int = 0
    needs_manual_review_count: int = 0
    coverage_pct: float = 0.0
    inspection_coverage_pct: float = 0.0
    audit_health_score: float = 0.0
    records: List[DiagnosticRecord] = Field(default_factory=list)
    chapter_breakdown: Dict[str, Dict[str, int]] = Field(default_factory=dict)


    @property
    def diagnostics(self) -> List[DiagnosticRecord]:
        return self.records

class PageLevelAssessment(BaseModel):
    url: str
    page_purpose: str = "General Content"
    page_type: str = "general"
    http_status: int = 200
    redirect_target: Optional[str] = None
    ttfb_ms: float = 0.0
    indexable: bool = True
    indexability_evidence: str = "200 OK, indexable, noindex absent"
    canonical_declared: Optional[str] = None
    canonical_match: bool = True
    title: Optional[str] = None
    title_length: int = 0
    title_pixel_width: int = 0
    title_truncated: bool = False
    meta_description: Optional[str] = None
    meta_description_length: int = 0
    meta_description_truncated: bool = False
    h1: Optional[str] = None
    h1_count: int = 1
    heading_outline: List[str] = Field(default_factory=list)
    word_count: int = 0
    main_content_quality: str = "STANDARD"
    search_intent: str = "INFORMATIONAL"
    intent_notes: str = ""
    internal_inlinks_count: int = 0
    internal_outlinks_count: int = 0
    click_depth: int = 1
    schema_types: List[str] = Field(default_factory=list)
    schema_valid: bool = True
    rich_result_eligible: bool = False
    lcp_seconds: Optional[float] = None
    cls_score: Optional[float] = None
    mobile_viewport_ok: bool = True
    open_issues_count: int = 0
    findings: List[str] = Field(default_factory=list)
    recommended_changes: List[str] = Field(default_factory=list)

class ConsistencyAuditReport(BaseModel):
    is_consistent: bool = True
    checks_run: int = 0
    contradictions_detected: List[Dict[str, Any]] = Field(default_factory=list)
    reconciled_repairs: List[Dict[str, Any]] = Field(default_factory=list)
    inconclusive_items: List[Dict[str, Any]] = Field(default_factory=list)
    summary: str = ""

class HypothesisMatrixItem(BaseModel):
    """Structured enterprise hypothesis record surfaced in the Data Room Hypotheses Matrix."""
    id: str
    statement: str
    domain: str
    source: str = "bayesian_engine"  # bayesian_engine | exploratory_finding | contradiction
    prior_probability: float = 0.50
    posterior_confidence: float = 0.50
    confidence_delta: float = 0.0
    status: str = "untested"  # validated | falsified | inconclusive | untested
    supporting_evidence_refs: List[str] = Field(default_factory=list)
    contradicting_evidence_refs: List[str] = Field(default_factory=list)
    supporting_summaries: List[str] = Field(default_factory=list)
    contradicting_summaries: List[str] = Field(default_factory=list)
    required_telemetry: List[str] = Field(default_factory=list)
    recommended_action: Optional[str] = None


class ExecutiveReport(BaseModel):
    report_id: str
    analysis_id: Optional[str] = None
    org_id: str
    workspace_id: Optional[str] = None
    mission_id: Optional[str] = None
    website_url: str
    domain: str
    generated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @field_validator("org_id")
    @classmethod
    def check_report_org_id(cls, v: str) -> str:
        return validate_tenant_org_id(v, required=True)

    @field_validator("workspace_id")
    @classmethod
    def check_report_workspace_id(cls, v: Optional[str]) -> Optional[str]:
        return validate_tenant_workspace_id(v, required=False)

    business_profile: Optional[BusinessProfile] = None
    resolved_entity: Optional[ResolvedEntity] = None
    scores: OverallScoreResult
    story_summary: str
    what_site_gets_right: List[str] = Field(default_factory=list)
    what_is_holding_it_back: List[str] = Field(default_factory=list)
    primary_strategic_opportunity: str
    consultant_advice_what_to_ignore: str
    three_way_comparison: Optional[ThreeWayComparison] = None
    ai_search_matrix: List[AiSearchQueryEvaluation] = Field(default_factory=list)
    findings: List[Finding] = Field(default_factory=list)
    claims: List[Claim] = Field(default_factory=list)
    code_patches: List[CodePatch] = Field(default_factory=list)
    roadmap_7_days: List[RoadmapItem] = Field(default_factory=list)
    roadmap_30_days: List[RoadmapItem] = Field(default_factory=list)
    roadmap_90_days: List[RoadmapItem] = Field(default_factory=list)
    top_10_actions: Optional[ExecutiveTopActionsPlan] = None
    regression_report: Optional[RegressionReport] = None
    evidence_taxonomy: Optional[EvidenceTaxonomyReport] = None
    visual_ux: Optional[VisualUxInspectionReport] = None
    lifecycle_revenue: Optional[LifecycleRevenueIntelligence] = None
    telemetry: TelemetryData = Field(default_factory=TelemetryData)
    crawl_summary: Dict[str, Any] = Field(default_factory=dict)
    crawl_manifest: Optional[CrawlManifest] = None
    page_reports: List[PageReport] = Field(default_factory=list)
    # Exact cause when page_reports is empty (pillar excluded, tier cap, or stage produced nothing).
    page_reports_unavailable_reason: Optional[str] = None
    agent_execution_trace: List[Dict[str, Any]] = Field(default_factory=list)
    policy_pack: str = "enterprise_web_intel_v4"
    target_pillars: Optional[List[str]] = None
    sealed_evidence_snapshot_id: Optional[str] = None
    manifest_id: Optional[str] = None
    honest_scores: Optional[HonestScores] = None
    commercial_evaluations: List[CommercialQueryEvaluation] = Field(default_factory=list)
    dynamic_sandbox_evaluations: List[DynamicSandboxQuestionEvaluation] = Field(default_factory=list)
    # KIE Phase 6: Knowledge graph summary and 5-dimension AI visibility scorecard
    kie_graph_summary: Optional[Dict[str, Any]] = None
    five_dimension_ai_visibility: Optional[Dict[str, Any]] = None
    competitor_bakeoff: Optional[CompetitorBakeoffResult] = None
    character_safe_copy: Optional[CharacterSafeCopy] = None
    whatsapp_summary: Optional[str] = None
    evidence_graph: Optional[Dict[str, Any]] = None
    remediation_patches: List[RemediationPatch] = Field(default_factory=list)
    roi_estimate: Optional[RoiEstimate] = None
    semantic_business: Optional[SemanticBusinessRepresentation] = None
    geo_readiness: Optional[GeoReadinessReport] = None
    ai_visibility_scorecard: Optional[AiVisibilityScorecard] = None
    agent_readiness: Optional[AgentReadinessReport] = None
    aeo_intelligence: Optional[Dict[str, Any]] = None
    contradictions: List[ContradictionReport] = Field(default_factory=list)
    exploratory_hypotheses: List[Finding] = Field(default_factory=list)
    hypotheses_matrix: List[HypothesisMatrixItem] = Field(default_factory=list)
    scoring_rubric_version: str = "enterprise_web_intel_v4"
    visual_intelligence: Optional[VisualIntelligencePayload] = None
    evidence_ledger: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    integrity_repairs_log: List[Dict[str, Any]] = Field(default_factory=list)
    certification_status: str = "NOT_ASSESSED"  # Set to CERTIFIED only after the configured integrity gate passes.
    publication_status: PublicationStatus = PublicationStatus.DRAFT
    publication_blocking_reasons: List[str] = Field(default_factory=list)
    withheld_sections: List[Dict[str, str]] = Field(default_factory=list)
    meta_rollup: Optional[MetaBucketRollup] = None
    heading_hierarchy: Optional[HeadingHierarchyRollup] = None
    host_and_redirects: Optional[RedirectAuditReport] = None
    click_depth: Optional[ClickDepthReport] = None
    orphan_pages: Optional[OrphanPageReport] = None
    anchor_text_audit: Optional[AnchorTextAudit] = None
    form_audit: Optional[FormAuditReport] = None
    # §6: conversion routes, four-state forms, axe results, UX issues by evidence level, funnel.
    conversion_intelligence: Optional[Dict[str, Any]] = None
    cro_audit: Optional[CroAuditReport] = None
    media_assets: Optional[MediaAssetAuditReport] = None
    per_engine_geo: Optional[PerEngineAiMatrix] = None
    security_audit: Optional[SecurityAuditReport] = None
    schema_validation: Optional[SchemaValidationReport] = None
    canonical_audit: Optional[CanonicalAuditRollup] = None
    http_status_breakdown: Optional[HttpStatusBreakdown] = None
    competitor_seo_parity: Optional[CompetitorSeoParityMatrix] = None
    wcag_audit: Optional[WcagAuditSummary] = None
    external_authority: Optional[Dict[str, Any]] = None
    google_performance: Optional[Dict[str, Any]] = None
    # Visitor behaviour from the site's own tools (PostHog heatmaps, Microsoft Clarity metrics).
    behavior_analytics: Optional[Dict[str, Any]] = None
    search_demand: Optional[Dict[str, Any]] = None
    causal_diagnostic_chains: List[CausalDiagnosticChain] = Field(default_factory=list)
    scoring_explanation: Optional[str] = None
    observatory_records: List[Dict[str, Any]] = Field(default_factory=list)
    competitive_evidence_graph: Optional[Dict[str, Any]] = None
    competitive_report: Optional[Dict[str, Any]] = None
    indexation_intelligence: Optional[IndexationAuditRollup] = None
    local_seo: Optional[LocalSeoAuditReport] = None
    chapter_narratives: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    document_narratives: Dict[str, Any] = Field(default_factory=dict)
    narrative_mode: str = "deterministic_fallback"
    narrative_tier: str = "standard"
    deterministic_verifications: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    coverage_ledger: Optional[Dict[str, Any]] = None
    growth_opportunities: List[Dict[str, Any]] = Field(default_factory=list)
    evidence_gaps: List[Dict[str, Any]] = Field(default_factory=list)
    international_seo: Optional[InternationalSeoAuditReport] = None
    topical_authority: Optional[TopicalAuthorityAuditReport] = None
    seo_intelligence: Optional[Dict[str, Any]] = Field(
        default=None,
        description="SEO search-intent, content-depth, internal-linking, structured-data and competitor intelligence (seo_intelligence.v1).",
    )
    cro_intelligence: Optional[Dict[str, Any]] = Field(
        default=None,
        description="CRO conversion-experience intelligence (cro_intelligence.v1): journey stages, value proposition, trust, CTA, objections, forms, interaction reliability, mobile, navigation, visual layout, experiments.",
    )
    finding_quality: Optional[Dict[str, Any]] = Field(default=None, description="Quality-control outcome counts across findings.")
    geo_aeo_intelligence: Optional[Dict[str, Any]] = Field(
        default=None,
        description="GEO entity/claims/passages/live-citation tests and AEO buyer-question answer quality (geo_aeo_intelligence.v1).",
    )
    ecommerce_seo: Optional[EcommerceSeoAuditReport] = None
    serp_appearance: Optional[SerpAppearanceReport] = None
    derived_intelligence: List[DerivedMetric] = Field(default_factory=list)
    claim_ledger: Optional[ClaimLedger] = None
    geo_benchmark_report: Optional[Dict[str, Any]] = None
    ai_citation_dashboard: Optional[Dict[str, Any]] = None
    diagnostic_inventory: Optional[DiagnosticCoverageMatrix] = None
    page_level_assessments: List[PageLevelAssessment] = Field(default_factory=list)
    consistency_report: Optional[ConsistencyAuditReport] = None
    quality_gate_results: Optional[Dict[str, Any]] = None
    canonical_scorecard: Optional[Dict[str, Any]] = None
    canonical_crawl_inventory: Optional[CrawlInventory] = None
    url_registry: Optional[CanonicalUrlRegistry] = None
    root_cause_links: List[RootCauseLink] = Field(default_factory=list)
    scoring_methodology_appendix: Optional[Dict[str, Any]] = None
    external_data_sources: List[ExternalDataSource] = Field(default_factory=list)
    issue_ledger: Optional[Dict[str, Any]] = None

    @property
    def critical_findings(self) -> List[Finding]:
        return [f for f in (self.findings or []) if str(getattr(f, "severity", "")).upper().endswith("CRITICAL")]

class AnalysisRequest(BaseModel):
    website_url: str
    org_id: Optional[str] = None
    workspace_id: Optional[str] = None
    project_id: Optional[str] = None
    country: Optional[str] = "Global"
    language: Optional[str] = "en"
    industry: Optional[str] = None
    site_type: Optional[str] = None
    declared_site_type_notes: Optional[str] = None
    competitors: List[str] = Field(default_factory=list)
    firecrawl_api_key: Optional[str] = None
    max_crawl_pages: Optional[int] = None
    audit_tier: str = Field(default="basic", description="Selected audit tier: basic | starter | growth | premium | enterprise")
    voucher_code: Optional[str] = None
    data_residency: DataResidency = DataResidency.GLOBAL
    target_pillars: Optional[List[str]] = Field(default=None, description="Selected pillars to audit: 'seo', 'geo', 'aeo', 'cro'. If omitted, audits all pillars.")
    crawl_profile: Optional[str] = Field(default="standard", description="Crawl profile: standard | deep | full_site")
    js_render_mode: Optional[str] = Field(default="auto", description="JavaScript rendering: auto | always | off")
    excluded_paths: Optional[List[str]] = Field(default_factory=list, description="List of URL path regexes or substrings to exclude")
    max_pagination_depth: Optional[int] = Field(default=25, description="Max depth for pagination sequences")
    crawl_depth: Optional[int] = Field(default=5, description="Max crawl depth from seed URL")
    audit_depth: Literal["light", "deep"] = Field(
        default="light",
        description="light: the tier's normal audit. deep (+40%): adds light checks, PDF audit, template sampling and a large URL inventory.",
    )

    @field_validator("org_id")
    @classmethod
    def check_request_org_id(cls, v: Optional[str]) -> Optional[str]:
        return validate_tenant_org_id(v, required=False)

    @field_validator("workspace_id")
    @classmethod
    def check_request_workspace_id(cls, v: Optional[str]) -> Optional[str]:
        return validate_tenant_workspace_id(v, required=False)

class AuditRun(BaseModel):
    id: str
    tenant_id: str = "default_tenant"
    domain: str
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: Optional[datetime] = None
    crawl_snapshot_id: str = ""
    configuration_version: str = "2026.1"
    agent_manifest_version: str = "v1"
    evidence_registry_version: str = "v1"
    status: str = "completed"
    publication_status: PublicationStatus = PublicationStatus.DRAFT

    model_config = ConfigDict(extra="ignore")


class AnalysisRun(BaseModel):
    analysis_id: str
    org_id: str
    workspace_id: Optional[str] = None
    project_id: Optional[str] = None
    mission_id: str = ""
    website_url: str
    status: AnalysisStage = AnalysisStage.QUEUED
    progress_percentage: int = 0
    current_step: str = "Initialized"
    created_at: str
    updated_at: str
    error: Optional[str] = None
    report: Optional[ExecutiveReport] = None
    telemetry: TelemetryData = Field(default_factory=TelemetryData)
    is_sealed: bool = False
    manifest_id: Optional[str] = None
    report_id: Optional[str] = None
    target_pillars: Optional[List[str]] = None
    audit_tier: str = "basic"
    credits_charged: int = 0
    max_pages: int = 1  # pages ordered
    completed_at: Optional[datetime] = None

    @field_validator("org_id")
    @classmethod
    def check_run_org_id(cls, v: str) -> str:
        return validate_tenant_org_id(v, required=True)

    @field_validator("workspace_id")
    @classmethod
    def check_run_workspace_id(cls, v: Optional[str]) -> Optional[str]:
        return validate_tenant_workspace_id(v, required=False)



class TrackedKeyword(BaseModel):
    keyword_id: str
    project_id: str
    domain: str
    keyword: str
    target_url: Optional[str] = None
    intent: str = "Commercial"
    search_volume: int = 0
    cpc_usd: float = 0.0
    competition: float = 0.0
    keyword_difficulty: Optional[int] = None
    current_position: Optional[int] = None
    previous_position: Optional[int] = None
    best_position: Optional[int] = None
    position_delta: int = 0
    serp_features: List[str] = Field(default_factory=list)
    has_ai_overview: bool = False
    has_featured_snippet: bool = False
    is_active: bool = True
    tags: List[str] = Field(default_factory=list)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class TrackedKeywordCreate(BaseModel):
    project_id: str
    domain: str
    keyword: str
    target_url: Optional[str] = None
    intent: Optional[str] = "Commercial"
    tags: List[str] = Field(default_factory=list)


class KeywordSerpSnapshot(BaseModel):
    history_id: str
    keyword_id: str
    project_id: str
    domain: str
    position: Optional[int] = None
    previous_position: Optional[int] = None
    position_delta: int = 0
    ranking_url: Optional[str] = None
    serp_features: List[str] = Field(default_factory=list)
    has_ai_overview: bool = False
    has_featured_snippet: bool = False
    has_local_pack: bool = False
    snapshot_date: str
    raw_serp_ref: Optional[str] = None


class KeywordCompetitorSnapshot(BaseModel):
    comp_history_id: str
    keyword_id: str
    project_id: str
    competitor_domain: str
    position: Optional[int] = None
    ranking_url: Optional[str] = None
    snapshot_date: str


class KeywordMovementSummary(BaseModel):
    total_tracked: int = 0
    improved_count: int = 0
    declined_count: int = 0
    stable_count: int = 0
    top_3_count: int = 0
    top_10_count: int = 0
    page_1_breakouts: List[TrackedKeyword] = Field(default_factory=list)
    significant_drops: List[TrackedKeyword] = Field(default_factory=list)
    ai_overview_count: int = 0


class KeywordGapItem(BaseModel):
    keyword: str
    search_volume: int = 0
    keyword_difficulty: Optional[int] = None
    cpc_usd: float = 0.0
    competitor_domain: str
    competitor_rank: int
    target_rank: Optional[int] = None
    provider: Optional[str] = None
    gap_type: str = "MISSING_OPPORTUNITY"  # MISSING_OPPORTUNITY, WEAK_PAGE_2, SHARED_BEHIND
    estimated_monthly_visits_opportunity: int = 0
    recommended_action: str
    recommended_page_slug: str


class KeywordGapReport(BaseModel):
    target_domain: str
    competitor_domains: List[str]
    total_missing_keywords: int = 0
    total_weak_keywords: int = 0
    total_opportunity_traffic: int = 0
    opportunities: List[KeywordGapItem] = Field(default_factory=list)
    summary: str = ""


