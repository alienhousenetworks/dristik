"""Universal measurement envelope shared by every Dristik workspace.

Every metric a workspace shows travels in a ``MetricEnvelope``. The envelope carries the value
and also how it was obtained: measurement status, evidence class, source, scope, sample and
observation time.

Rules enforced here, not left to callers:
- A value is allowed only for MEASURED, ESTIMATED, DERIVED or STALE. NOT_CONFIGURED,
  NOT_CONNECTED, NOT_MEASURED, UNAVAILABLE, FAILED and BUDGET_EXCEEDED always carry
  ``value = None``. A missing measurement is never shown as zero.
- ESTIMATED values must name their provider and their method.
- Every status without a value must give a reason a person can act on.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field, model_validator


class MeasurementStatus(str, Enum):
    MEASURED = "MEASURED"
    ESTIMATED = "ESTIMATED"
    DERIVED = "DERIVED"
    NOT_CONFIGURED = "NOT_CONFIGURED"
    NOT_CONNECTED = "NOT_CONNECTED"
    NOT_MEASURED = "NOT_MEASURED"
    UNAVAILABLE = "UNAVAILABLE"
    FAILED = "FAILED"
    STALE = "STALE"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"


VALUE_BEARING_STATUSES = frozenset(
    {MeasurementStatus.MEASURED, MeasurementStatus.ESTIMATED, MeasurementStatus.DERIVED, MeasurementStatus.STALE}
)


class EvidenceClass(str, Enum):
    OBSERVED = "OBSERVED"                    # first-party observation (crawl, GSC, GA4, live prompt)
    THIRD_PARTY_ESTIMATE = "ESTIMATED_THIRD_PARTY"  # licensed provider estimate (DataForSEO etc.)
    COMPUTED = "COMPUTED"                    # derived from other observations by a documented formula
    NONE = "NONE"                            # nothing observed


class MetricSource(BaseModel):
    provider: str = ""
    adapter: str = ""
    observation_id: Optional[str] = None
    method: Optional[str] = None


class MetricScope(BaseModel):
    org_id: Optional[str] = None
    project_id: Optional[str] = None
    domain: Optional[str] = None
    market: Optional[str] = None
    language: Optional[str] = None
    device: Optional[str] = None
    period_start: Optional[str] = None
    period_end: Optional[str] = None


class MetricSample(BaseModel):
    valid: Optional[int] = None
    attempted: Optional[int] = None
    denominator_label: Optional[str] = None


class MetricEnvelope(BaseModel):
    metric_id: str
    label: str = ""
    value: Optional[float] = None
    unit: str = ""
    measurement_status: MeasurementStatus
    evidence_class: EvidenceClass = EvidenceClass.NONE
    source: MetricSource = Field(default_factory=MetricSource)
    scope: MetricScope = Field(default_factory=MetricScope)
    sample: Optional[MetricSample] = None
    observed_at: Optional[str] = None
    reason: Optional[str] = None
    action: Optional[Dict[str, Any]] = None  # e.g. {"type": "connect", "provider": "gsc"}

    @model_validator(mode="after")
    def _enforce_honesty(self) -> "MetricEnvelope":
        status = self.measurement_status
        if status not in VALUE_BEARING_STATUSES:
            if self.value is not None:
                raise ValueError(f"{self.metric_id}: status {status.value} cannot carry a value")
            if not (self.reason or "").strip():
                raise ValueError(f"{self.metric_id}: status {status.value} needs a reason")
            self.evidence_class = EvidenceClass.NONE
        else:
            if self.value is None:
                raise ValueError(f"{self.metric_id}: status {status.value} requires a value")
            if not self.observed_at:
                raise ValueError(f"{self.metric_id}: a measured value needs observed_at")
        if status == MeasurementStatus.ESTIMATED:
            if not self.source.provider or not self.source.method:
                raise ValueError(f"{self.metric_id}: an estimate must name its provider and method")
            self.evidence_class = EvidenceClass.THIRD_PARTY_ESTIMATE
        return self


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def absent(
    metric_id: str,
    status: MeasurementStatus,
    reason: str,
    *,
    label: str = "",
    unit: str = "",
    scope: Optional[MetricScope] = None,
    action: Optional[Dict[str, Any]] = None,
    provider: str = "",
) -> MetricEnvelope:
    """Envelope for a metric that has no value (not configured, not connected, failed ...)."""
    return MetricEnvelope(
        metric_id=metric_id,
        label=label,
        unit=unit,
        measurement_status=status,
        reason=reason,
        scope=scope or MetricScope(),
        action=action,
        source=MetricSource(provider=provider),
    )


def measured(
    metric_id: str,
    value: float,
    *,
    observed_at: str,
    provider: str,
    label: str = "",
    unit: str = "",
    adapter: str = "",
    observation_id: Optional[str] = None,
    scope: Optional[MetricScope] = None,
    sample: Optional[MetricSample] = None,
    evidence_class: EvidenceClass = EvidenceClass.OBSERVED,
    status: MeasurementStatus = MeasurementStatus.MEASURED,
    method: Optional[str] = None,
    max_age_hours: Optional[float] = None,
) -> MetricEnvelope:
    """Envelope for a metric with a real value. Marks it STALE once older than ``max_age_hours``."""
    if max_age_hours is not None and status == MeasurementStatus.MEASURED and _age_hours(observed_at) > max_age_hours:
        status = MeasurementStatus.STALE
    return MetricEnvelope(
        metric_id=metric_id,
        label=label,
        value=value,
        unit=unit,
        measurement_status=status,
        evidence_class=evidence_class,
        source=MetricSource(provider=provider, adapter=adapter, observation_id=observation_id, method=method),
        scope=scope or MetricScope(),
        sample=sample,
        observed_at=observed_at,
    )


def _age_hours(iso: str) -> float:
    try:
        ts = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return float("inf")
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - ts).total_seconds() / 3600.0
