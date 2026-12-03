"""
Shared AI execution contract and failure taxonomy (Phase 6.1 & 6.2).

Every AI-required operation across calibration, page intelligence, chapter
synthesis, independent criticism, and tier gating reports an explicit
AIOperationResult with a canonical status, safe failure reason, and validation
state — never silently substituting deterministic or generic text as completed AI.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any, Literal, Optional, Tuple

from pydantic import BaseModel, Field, field_validator


class AIOperationStatus(str, Enum):
    PENDING = "pending"
    COMPLETED = "completed"
    NOT_INCLUDED = "not_included"
    NOT_AVAILABLE = "not_available"
    FAILED = "failed"
    FAILED_VALIDATION = "failed_validation"
    CANCELLED = "cancelled"


class AIFailureCode(str, Enum):
    MISSING_API_KEY = "missing_api_key"
    INVALID_API_KEY = "invalid_api_key"
    PROVIDER_NOT_CONFIGURED = "provider_not_configured"
    PROVIDER_UNREACHABLE = "provider_unreachable"
    PROVIDER_RATE_LIMIT = "provider_rate_limit"
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_SERVER_ERROR = "provider_server_error"
    MODEL_NOT_FOUND = "model_not_found"
    INVALID_MODEL_RESPONSE = "invalid_model_response"
    INVALID_OUTPUT_SCHEMA = "invalid_output_schema"
    EVIDENCE_VALIDATION_FAILED = "evidence_validation_failed"
    BUDGET_EXHAUSTED = "budget_exhausted"
    TIER_NOT_ENTITLED = "tier_not_entitled"
    UNKNOWN_ERROR = "unknown_error"


# Patterns for credentials / secret headers that must never leak into stored failure reasons.
_SECRET_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)authorization\s*[:=]\s*[^\s,;\"']+"), "Authorization: [REDACTED]"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-+/=]{8,}"), "Bearer [REDACTED]"),
    (re.compile(r"\b(?:sk|gsk|rk|pk|nvapi|or|xai)-[A-Za-z0-9_\-]{8,}\b"), "[REDACTED_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{16,}\b"), "[REDACTED_KEY]"),
    (re.compile(r"(?i)(?:api[_-]?key|x-api-key|token|secret)\s*[:=]\s*[^\s,;\"']+"), "[REDACTED_CREDENTIAL]"),
)


def utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sanitize_failure_reason(raw: Any, max_len: int = 240) -> str:
    """Return a safe, human-readable failure reason with credentials and auth headers stripped."""
    text = str(raw or "").strip()
    if not text:
        return "AI operation failed without an error detail."
    for pattern, repl in _SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 3].rstrip() + "..."
    return text


def classify_ai_exception(exc: BaseException) -> Tuple[AIFailureCode, str]:
    """Map provider/runtime exceptions into a canonical AIFailureCode and safe reason."""
    name = type(exc).__name__.lower()
    raw = str(exc or "")
    low = raw.lower()
    status_code = getattr(exc, "status_code", None)

    if "ratelimit" in name or status_code == 429 or "429" in low or "rate limit" in low or "too many requests" in low:
        return AIFailureCode.PROVIDER_RATE_LIMIT, "AI provider rate limit exceeded."
    if "timeout" in name or "timed out" in low or "timeout" in low:
        return AIFailureCode.PROVIDER_TIMEOUT, "AI provider request timed out."
    if status_code in (401, 403) or "invalid api key" in low or "unauthorized" in low or "authentication" in low:
        return AIFailureCode.INVALID_API_KEY, "AI provider rejected the configured API credentials."
    if "missing" in low and ("api_key" in low or "api key" in low):
        return AIFailureCode.MISSING_API_KEY, "Required provider API key is not configured."
    if status_code == 404 or "model_not_found" in low or "model not found" in low or "does not exist" in low:
        return AIFailureCode.MODEL_NOT_FOUND, "Configured AI model was not found by the provider."
    if "budget" in low and ("exhaust" in low or "exceed" in low or "limit" in low):
        return AIFailureCode.BUDGET_EXHAUSTED, "AI execution budget was exhausted for this audit."
    if (isinstance(status_code, int) and 500 <= status_code < 600) or any(
        tok in low for tok in ("500", "502", "503", "504", "server error", "service unavailable", "bad gateway")
    ):
        return AIFailureCode.PROVIDER_SERVER_ERROR, "AI provider returned a server error."
    if any(tok in name for tok in ("connect", "network", "dns")) or any(
        tok in low for tok in ("connection refused", "unreachable", "name or service not known", "connecterror")
    ):
        return AIFailureCode.PROVIDER_UNREACHABLE, "AI provider endpoint could not be reached."
    if "json" in name or "validationerror" in name or "schema" in low:
        return AIFailureCode.INVALID_OUTPUT_SCHEMA, f"AI output failed schema validation: {sanitize_failure_reason(raw, 160)}"
    return AIFailureCode.UNKNOWN_ERROR, sanitize_failure_reason(raw)


class AIOperationResult(BaseModel):
    """Canonical execution status record for any AI-required operation."""

    operation_id: str
    status: AIOperationStatus = AIOperationStatus.PENDING
    provider: Optional[str] = None
    model: Optional[str] = None

    @field_validator("provider", "model", mode="before")
    @classmethod
    def _identity_as_text(cls, v: Any) -> Optional[str]:
        """Clients may report provider/model as an enum, object or proxy. Recording the
        identity must never fail the AI call it describes; anything non-string is labelled."""
        if v is None or isinstance(v, str):
            return v
        val = getattr(v, "value", None)
        if isinstance(val, str):
            return val
        return None
    attempted: bool = False
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    failure_code: Optional[AIFailureCode] = None
    failure_reason: Optional[str] = None
    output_id: Optional[str] = None
    validation_status: Literal["not_run", "passed", "failed"] = "not_run"

    @classmethod
    def not_included(
        cls,
        operation_id: str,
        *,
        reason: str = "This audit plan does not include this AI operation.",
    ) -> "AIOperationResult":
        now = utc_iso_now()
        return cls(
            operation_id=operation_id,
            status=AIOperationStatus.NOT_INCLUDED,
            attempted=False,
            started_at=now,
            completed_at=now,
            failure_code=AIFailureCode.TIER_NOT_ENTITLED,
            failure_reason=sanitize_failure_reason(reason),
            validation_status="not_run",
        )

    @classmethod
    def not_available(
        cls,
        operation_id: str,
        *,
        failure_code: AIFailureCode = AIFailureCode.MISSING_API_KEY,
        reason: str = "Required provider API key is not configured.",
        provider: Optional[str] = None,
        model: Optional[str] = None,
    ) -> "AIOperationResult":
        now = utc_iso_now()
        return cls(
            operation_id=operation_id,
            status=AIOperationStatus.NOT_AVAILABLE,
            provider=provider,
            model=model,
            attempted=False,
            started_at=now,
            completed_at=now,
            failure_code=failure_code,
            failure_reason=sanitize_failure_reason(reason),
            validation_status="not_run",
        )

    @classmethod
    def failed(
        cls,
        operation_id: str,
        *,
        failure_code: AIFailureCode,
        reason: str,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        started_at: Optional[str] = None,
        attempted: bool = True,
    ) -> "AIOperationResult":
        now = utc_iso_now()
        return cls(
            operation_id=operation_id,
            status=AIOperationStatus.FAILED,
            provider=provider,
            model=model,
            attempted=attempted,
            started_at=started_at or now,
            completed_at=now,
            failure_code=failure_code,
            failure_reason=sanitize_failure_reason(reason),
            validation_status="not_run",
        )

    @classmethod
    def failed_validation(
        cls,
        operation_id: str,
        *,
        reason: str,
        failure_code: AIFailureCode = AIFailureCode.EVIDENCE_VALIDATION_FAILED,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        started_at: Optional[str] = None,
        output_id: Optional[str] = None,
    ) -> "AIOperationResult":
        now = utc_iso_now()
        return cls(
            operation_id=operation_id,
            status=AIOperationStatus.FAILED_VALIDATION,
            provider=provider,
            model=model,
            attempted=True,
            started_at=started_at or now,
            completed_at=now,
            failure_code=failure_code,
            failure_reason=sanitize_failure_reason(reason),
            output_id=output_id,
            validation_status="failed",
        )

    @classmethod
    def completed(
        cls,
        operation_id: str,
        *,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        started_at: Optional[str] = None,
        output_id: Optional[str] = None,
        validation_status: Literal["not_run", "passed", "failed"] = "passed",
    ) -> "AIOperationResult":
        now = utc_iso_now()
        return cls(
            operation_id=operation_id,
            status=AIOperationStatus.COMPLETED,
            provider=provider,
            model=model,
            attempted=True,
            started_at=started_at or now,
            completed_at=now,
            failure_code=None,
            failure_reason=None,
            output_id=output_id,
            validation_status=validation_status,
        )
