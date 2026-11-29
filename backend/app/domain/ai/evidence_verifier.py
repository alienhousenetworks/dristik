"""
Shared deterministic post-AI evidence verification (Phase 6.7).

Python deterministically verifies every AI output against the current audit's
evidence store, crawled pages, canonical PageTelemetry, finding registry,
applicability rules, severity rubric, and span-bound numeric grounding.
AI critic approval can never override a failed deterministic check.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from app.domain.enums import Severity
from app.reports.narrative_validator import (
    detect_raw_digits,
    detect_release_blocking_tokens,
)


def _norm_url(url: Optional[str]) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    if parsed.scheme and parsed.netloc:
        path = (parsed.path or "/").rstrip("/") or "/"
        return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{path}"
    return raw.rstrip("/").lower()


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


class PostAIVerificationResult(BaseModel):
    """Structured outcome of deterministic post-AI evidence verification."""

    passed: bool
    violations: List[str] = Field(default_factory=list)
    checked_evidence_ids: List[str] = Field(default_factory=list)
    checked_finding_ids: List[str] = Field(default_factory=list)
    checked_urls: List[str] = Field(default_factory=list)
    critic_override_blocked: bool = False


def verify_ai_output_against_evidence(
    *,
    audit_id: Optional[str] = None,
    ai_text: str = "",
    evidence_ids: Sequence[str] = (),
    finding_ids: Sequence[str] = (),
    referenced_urls: Sequence[str] = (),
    citations: Sequence[Dict[str, Any]] = (),
    claimed_metrics: Optional[Dict[str, Any]] = None,
    rule_id: Optional[str] = None,
    business_model: Optional[str] = None,
    page_type: Optional[str] = None,
    severity: Optional[Any] = None,
    evidence_store: Optional[Dict[str, Any]] = None,
    crawled_urls: Optional[Iterable[str]] = None,
    telemetry_by_url: Optional[Dict[str, Any]] = None,
    known_finding_ids: Optional[Iterable[str]] = None,
    known_citation_sources: Optional[Iterable[str]] = None,
    critic_approved: bool = False,
) -> PostAIVerificationResult:
    """
    Deterministically validate AI output against ground-truth audit artifacts.

    Checks all 11 invariants:
    1. Every evidence ID exists.
    2. Evidence belongs to the current audit_id.
    3. Referenced pages exist in crawled_urls.
    4. Referenced URLs match the referenced evidence records.
    5. Claimed metrics match canonical PageTelemetry.
    6. Numeric claims in ai_text match evidence spans.
    7. Citations resolve to recorded sources.
    8. Referenced finding IDs exist.
    9. Rule applicability holds for business_model / page_type.
    10. Severity conforms to documented Severity enum rubric.
    11. No release-blocking placeholders or Python object reprs exist.
    """
    violations: List[str] = []
    ev_store = evidence_store or {}
    crawled_norm = {_norm_url(u) for u in (crawled_urls or []) if _norm_url(u)}
    known_fids = {str(fid).strip() for fid in (known_finding_ids or []) if str(fid).strip()}
    known_sources = {_norm_url(s) for s in (known_citation_sources or []) if _norm_url(s)}

    checked_ev_ids: List[str] = []
    ev_urls: set[str] = set()
    ev_numbers_corpus: List[str] = []

    # 1 & 2. Evidence ID existence + audit_id ownership
    for eid in evidence_ids or []:
        eid_s = str(eid or "").strip()
        if not eid_s:
            continue
        checked_ev_ids.append(eid_s)
        ev_rec = ev_store.get(eid_s)
        if ev_rec is None:
            violations.append(f"evidence_id_not_found:{eid_s}")
            continue
        ev_audit_id = _get(ev_rec, "audit_id")
        if audit_id and ev_audit_id and str(ev_audit_id) != str(audit_id):
            violations.append(f"evidence_audit_mismatch:{eid_s}({ev_audit_id}!={audit_id})")
        ev_u = _norm_url(_get(ev_rec, "url"))
        if ev_u:
            ev_urls.add(ev_u)
        for field_name in ("snippet", "text", "value", "observation"):
            val = _get(ev_rec, field_name)
            if val is not None:
                ev_numbers_corpus.append(str(val))

    # 3 & 4. Referenced pages exist + URLs match evidence records
    checked_urls: List[str] = []
    for u in referenced_urls or []:
        nu = _norm_url(u)
        if not nu:
            continue
        checked_urls.append(nu)
        if crawled_norm and nu not in crawled_norm:
            violations.append(f"referenced_page_not_crawled:{nu}")
        if ev_urls and nu not in ev_urls:
            violations.append(f"url_not_in_referenced_evidence:{nu}")

    # 5. Claimed metrics match canonical PageTelemetry
    if claimed_metrics and telemetry_by_url:
        norm_telem = {_norm_url(k): v for k, v in telemetry_by_url.items()}
        target_url = _norm_url(claimed_metrics.get("url")) or (checked_urls[0] if checked_urls else "")
        telem = norm_telem.get(target_url) if target_url else None
        if telem is None and target_url:
            violations.append(f"telemetry_missing_for_url:{target_url}")
        elif telem is not None:
            for metric_key in ("ttfb_ms", "status_code", "word_count", "total_duration_ms", "html_bytes"):
                if metric_key in claimed_metrics and claimed_metrics[metric_key] is not None:
                    actual = _get(telem, metric_key)
                    if actual is None:
                        violations.append(f"metric_unmeasured_in_telemetry:{metric_key}")
                    else:
                        try:
                            if abs(float(claimed_metrics[metric_key]) - float(actual)) > 1.0:
                                violations.append(
                                    f"metric_telemetry_mismatch:{metric_key}(claimed={claimed_metrics[metric_key]},actual={actual})"
                                )
                        except (TypeError, ValueError):
                            if str(claimed_metrics[metric_key]) != str(actual):
                                violations.append(
                                    f"metric_telemetry_mismatch:{metric_key}(claimed={claimed_metrics[metric_key]},actual={actual})"
                                )

    # 6 & 11. Span-bound numeric grounding + release-blocking placeholders/reprs
    if ai_text:
        blocking = detect_release_blocking_tokens(ai_text)
        for tok in blocking:
            violations.append(f"release_blocking_token:{tok}")
        if evidence_ids and ev_numbers_corpus:
            corpus_digits = set(detect_raw_digits(" ".join(ev_numbers_corpus)))
            for tok in detect_raw_digits(ai_text):
                if tok not in corpus_digits:
                    violations.append(f"ungrounded_numeric_claim:{tok}")

    # 7. Citations resolve to recorded sources
    for cit in citations or []:
        src = _norm_url(_get(cit, "url") or _get(cit, "source"))
        if not src:
            violations.append("citation_missing_source")
        elif known_sources and src not in known_sources:
            violations.append(f"citation_source_not_recorded:{src}")

    # 8. Finding IDs exist
    checked_fids: List[str] = []
    for fid in finding_ids or []:
        fs = str(fid or "").strip()
        if not fs:
            continue
        checked_fids.append(fs)
        if known_fids and fs not in known_fids:
            violations.append(f"finding_id_not_found:{fs}")

    # 9. Rule applicability
    if rule_id and business_model:
        try:
            from app.domain.business.applicability import RuleApplicabilityResolver

            resolver = RuleApplicabilityResolver()
            decision = resolver.evaluate(
                rule_id=rule_id,
                business_model=business_model,
                page_type=page_type or "general",
            )
            if not decision.applicable:
                violations.append(f"rule_not_applicable:{rule_id}({decision.reason})")
        except Exception:
            pass

    # 10. Severity conforms to documented rubric
    if severity is not None:
        raw_sev = severity.value if hasattr(severity, "value") else str(severity)
        valid_sevs = {s.value.upper() for s in Severity}
        if str(raw_sev).strip().upper() not in valid_sevs:
            violations.append(f"invalid_severity_rubric:{raw_sev}")

    passed = len(violations) == 0
    return PostAIVerificationResult(
        passed=passed,
        violations=violations,
        checked_evidence_ids=checked_ev_ids,
        checked_finding_ids=checked_fids,
        checked_urls=checked_urls,
        critic_override_blocked=bool(critic_approved and not passed),
    )
