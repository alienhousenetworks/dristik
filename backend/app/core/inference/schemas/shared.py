"""
Dristik AI Shared Schema Primitives & Sanitization Engine
Strict typing for evidence-bound claims, copy rewrites, qualitative bands,
and deterministic span-bound numeric claim validation.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple, Union

from pydantic import BaseModel, Field

from app.domain.evidence.serializer import serialize_evidence_list

EvidenceStatus = Literal["supported", "inferred", "not_in_evidence"]
Severity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
ImpactBand = Literal["none", "low", "moderate", "high", "severe"]
ClarityBand = Literal["strong", "adequate", "weak", "failing", "unknown"]


class Claim(BaseModel):
    statement: str
    severity: Severity = "MEDIUM"
    evidence_refs: List[str] = Field(default_factory=list)
    evidence_status: EvidenceStatus = "supported"
    impact_band: ImpactBand = "moderate"
    effort: Literal[1, 2, 3, 4, 5] = 2
    recommendation: str = ""


class CopyRewrite(BaseModel):
    field: Literal["title", "meta_description", "h1", "hero", "primary_cta", "secondary_cta", "subhead"]
    before: Optional[str] = None
    after: Optional[str] = None
    char_count_after: Optional[int] = None


class NumericClaimSpan(BaseModel):
    """A single numeric claim extracted with its unit, currency, date/period, and claim context."""

    raw_text: str
    numeric_value: str
    unit_kind: Literal["currency", "percent", "duration", "date", "multiplier", "count"]
    currency_symbol: Optional[str] = None
    unit_token: Optional[str] = None
    claim_context: str = ""
    context_keywords: List[str] = Field(default_factory=list)


class EvidenceSpanMatch(BaseModel):
    """Result of checking a numeric claim against structured evidence records and spans."""

    claim: NumericClaimSpan
    supported: bool
    evidence_id: Optional[str] = None
    matched_span: Optional[str] = None
    reason: str = ""
    status: Literal["SUPPORTED", "NOT_IN_EVIDENCE"] = "NOT_IN_EVIDENCE"


# Structured numeric claim patterns (ordered from most specific to least specific)
_DATE_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s+\d{1,2},?\s+\d{4})\b",
    re.IGNORECASE,
)
_CURRENCY_RE = re.compile(
    r"(?P<sym>[\$€£¥₹]|USD|EUR|GBP|INR)\s*(?P<num>\d+(?:[.,]\d+)?)(?P<suffix>[kmb])?(?:\s*/\s*(?P<period>mo|month|yr|year|user|seat))?",
    re.IGNORECASE,
)
_PERCENT_RE = re.compile(r"(?P<num>\d+(?:[.,]\d+)?)\s*(?P<unit>%|percent\b)", re.IGNORECASE)
_DURATION_RE = re.compile(
    r"\b(?P<num>\d+(?:[.,]\d+)?)\s*[-]?\s*(?P<unit>ms|milliseconds?|seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|yrs?)\b",
    re.IGNORECASE,
)
_MULTIPLIER_RE = re.compile(r"\b(?P<num>\d+(?:[.,]\d+)?)\s*(?P<unit>x|times)\b", re.IGNORECASE)

_NUMBER_REGEX = re.compile(
    r"(?:[\$€£¥₹]\s*\d+(?:[.,]\d+)?(?:[kmb])?(?:\s*/\s*(?:mo|month|yr|year))?|"
    r"\b(?:USD|EUR|GBP|INR)\s*\d+(?:[.,]\d+)?(?:[kmb])?|"
    r"\b\d+(?:[.,]\d+)?\s*(?:%|percent\b)|"
    r"\b\d+(?:[.,]\d+)?\s*[-]?\s*(?:ms|milliseconds?|seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|yrs?|x|times)\b|"
    r"\b\d{4}-\d{2}-\d{2}\b)",
    re.IGNORECASE,
)

_STOPWORDS = frozenset({
    "a", "an", "the", "of", "in", "on", "at", "to", "for", "with", "by", "from", "and", "or",
    "is", "are", "was", "were", "be", "been", "has", "have", "had", "that", "this", "these",
    "those", "it", "its", "as", "up", "per", "over", "under", "about", "within", "all", "no",
    "not", "your", "our", "we", "they", "their", "you", "can", "will", "may", "into", "than",
})

_UNIT_CANONICAL = {
    "ms": "ms", "millisecond": "ms", "milliseconds": "ms",
    "s": "sec", "sec": "sec", "secs": "sec", "second": "sec", "seconds": "sec",
    "min": "min", "mins": "min", "minute": "min", "minutes": "min",
    "hr": "hour", "hrs": "hour", "hour": "hour", "hours": "hour",
    "day": "day", "days": "day",
    "week": "week", "weeks": "week",
    "mo": "month", "month": "month", "months": "month",
    "yr": "year", "yrs": "year", "year": "year", "years": "year",
    "%": "percent", "percent": "percent",
    "x": "multiplier", "times": "multiplier",
}

_CURRENCY_CANONICAL = {
    "$": "usd", "usd": "usd",
    "€": "eur", "eur": "eur",
    "£": "gbp", "gbp": "gbp",
    "₹": "inr", "inr": "inr",
    "¥": "jpy",
}

# Semantic claim anchors: when a numeric claim appears alongside one of these
# commercial/technical nouns, the supporting evidence span MUST corroborate that anchor too.
_CLAIM_ANCHOR_FAMILIES: Tuple[Tuple[str, ...], ...] = (
    ("guarantee", "money-back", "refund", "warranty"),
    ("trial", "free trial"),
    ("uptime", "availability", "sla"),
    ("roi", "return", "lift", "increase", "improvement", "conversion", "revenue", "cac", "traffic"),
    ("price", "pricing", "plan", "subscription", "cost", "fee", "starting", "tier", "month", "year"),
    ("latency", "load", "ttfb", "lcp", "inp", "response", "speed", "delivery"),
    ("discount", "off", "save", "savings"),
    ("users", "customers", "clients", "companies", "teams", "reviews"),
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def _norm_number(val: str) -> str:
    cleaned = val.replace(",", "").strip()
    if "." in cleaned:
        cleaned = cleaned.rstrip("0").rstrip(".")
    return cleaned


def _extract_context_keywords(text: str, start: int, end: int) -> Tuple[str, List[str]]:
    left = text[max(0, start - 60):start]
    right = text[end:min(len(text), end + 60)]
    window = f"{left}{text[start:end]}{right}".strip()
    tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9_-]{2,}", f"{left} {right}".lower())
    keywords = [t for t in tokens if t not in _STOPWORDS and t not in _UNIT_CANONICAL]
    return window, list(dict.fromkeys(keywords))


def extract_numeric_claim_spans(text: str) -> List[NumericClaimSpan]:
    """Extract numeric claims with exact unit, currency, date/period, and local context."""
    if not text:
        return []
    claims: List[NumericClaimSpan] = []
    seen_ranges: List[Tuple[int, int]] = []

    def _overlaps(s: int, e: int) -> bool:
        return any(not (e <= rs or s >= re_) for rs, re_ in seen_ranges)

    for m in _DATE_RE.finditer(text):
        if _overlaps(m.start(), m.end()):
            continue
        seen_ranges.append((m.start(), m.end()))
        win, kw = _extract_context_keywords(text, m.start(), m.end())
        claims.append(NumericClaimSpan(
            raw_text=m.group(0),
            numeric_value=m.group(0).strip().lower(),
            unit_kind="date",
            unit_token="date",
            claim_context=win,
            context_keywords=kw,
        ))

    for m in _CURRENCY_RE.finditer(text):
        if _overlaps(m.start(), m.end()):
            continue
        seen_ranges.append((m.start(), m.end()))
        win, kw = _extract_context_keywords(text, m.start(), m.end())
        sym = _CURRENCY_CANONICAL.get(m.group("sym").lower(), m.group("sym").lower())
        period = _UNIT_CANONICAL.get((m.group("period") or "").lower())
        num = _norm_number(m.group("num")) + (m.group("suffix") or "").lower()
        claims.append(NumericClaimSpan(
            raw_text=m.group(0),
            numeric_value=num,
            unit_kind="currency",
            currency_symbol=sym,
            unit_token=period,
            claim_context=win,
            context_keywords=kw,
        ))

    for m in _PERCENT_RE.finditer(text):
        if _overlaps(m.start(), m.end()):
            continue
        seen_ranges.append((m.start(), m.end()))
        win, kw = _extract_context_keywords(text, m.start(), m.end())
        claims.append(NumericClaimSpan(
            raw_text=m.group(0),
            numeric_value=_norm_number(m.group("num")),
            unit_kind="percent",
            unit_token="percent",
            claim_context=win,
            context_keywords=kw,
        ))

    for m in _DURATION_RE.finditer(text):
        if _overlaps(m.start(), m.end()):
            continue
        seen_ranges.append((m.start(), m.end()))
        win, kw = _extract_context_keywords(text, m.start(), m.end())
        unit = _UNIT_CANONICAL.get(m.group("unit").lower(), m.group("unit").lower())
        claims.append(NumericClaimSpan(
            raw_text=m.group(0),
            numeric_value=_norm_number(m.group("num")),
            unit_kind="duration",
            unit_token=unit,
            claim_context=win,
            context_keywords=kw,
        ))

    for m in _MULTIPLIER_RE.finditer(text):
        if _overlaps(m.start(), m.end()):
            continue
        seen_ranges.append((m.start(), m.end()))
        win, kw = _extract_context_keywords(text, m.start(), m.end())
        claims.append(NumericClaimSpan(
            raw_text=m.group(0),
            numeric_value=_norm_number(m.group("num")),
            unit_kind="multiplier",
            unit_token="multiplier",
            claim_context=win,
            context_keywords=kw,
        ))

    return claims


def _normalize_evidence_spans(
    evidence: Union[str, Sequence[Any], None],
) -> List[Tuple[Optional[str], str]]:
    """Return a list of (evidence_id, span_text) pairs split into local sentences/records."""
    spans: List[Tuple[Optional[str], str]] = []
    if not evidence:
        return spans
    if isinstance(evidence, str):
        for seg in _SENTENCE_SPLIT_RE.split(evidence):
            s = seg.strip()
            if s:
                spans.append((None, s))
        return spans

    serialized = serialize_evidence_list(evidence)
    for rec in serialized:
        ev_id = rec.get("evidence_id")
        parts = [
            str(rec.get("observed_value") or ""),
            str(rec.get("expected_condition") or ""),
            str(rec.get("url") or ""),
        ]
        blob = " ".join(p for p in parts if p).strip()
        if not blob:
            continue
        for seg in _SENTENCE_SPLIT_RE.split(blob):
            s = seg.strip()
            if s:
                spans.append((ev_id, s))
    return spans


def _anchor_families_for_context(context_lower: str) -> List[Tuple[str, ...]]:
    matched: List[Tuple[str, ...]] = []
    for fam in _CLAIM_ANCHOR_FAMILIES:
        if any(term in context_lower for term in fam):
            matched.append(fam)
    return matched


def _claim_matches_evidence_span(claim: NumericClaimSpan, span_text: str) -> bool:
    """Verify exact value, unit/currency/date, and claim-context anchor within the SAME evidence span."""
    ev_claims = extract_numeric_claim_spans(span_text)
    unit_matched = False
    for ev_c in ev_claims:
        if ev_c.unit_kind != claim.unit_kind:
            continue
        if ev_c.numeric_value != claim.numeric_value:
            continue
        if claim.unit_kind == "currency" and ev_c.currency_symbol != claim.currency_symbol:
            continue
        if claim.unit_token and ev_c.unit_token and ev_c.unit_token != claim.unit_token:
            continue
        unit_matched = True
        break

    if not unit_matched:
        return False

    # Require semantic anchor corroboration in the same span when the claim has commercial/metric anchors
    span_low = span_text.lower()
    claim_low = claim.claim_context.lower()
    required_families = _anchor_families_for_context(claim_low)
    if required_families:
        for fam in required_families:
            if not any(term in span_low for term in fam):
                return False
    return True


def validate_numeric_claims_against_evidence(
    text: str,
    evidence: Union[str, Sequence[Any], None],
) -> Tuple[str, List[EvidenceSpanMatch]]:
    """Validate every numeric claim in *text* against specific evidence records & spans.

    Unsupported numeric claims cause their enclosing sentence to be removed cleanly
    (never injecting ``[metric not in evidence]`` into publishable prose).
    """
    if not text:
        return "", []
    ev_spans = _normalize_evidence_spans(evidence)
    matches: List[EvidenceSpanMatch] = []
    kept_sentences: List[str] = []

    for raw_sent in _SENTENCE_SPLIT_RE.split(text.strip()):
        sent = raw_sent.strip()
        if not sent:
            continue
        sent_claims = extract_numeric_claim_spans(sent)
        if not sent_claims:
            kept_sentences.append(sent)
            continue

        sent_valid = True
        for claim in sent_claims:
            found_ev_id: Optional[str] = None
            found_span: Optional[str] = None
            for ev_id, span_text in ev_spans:
                if _claim_matches_evidence_span(claim, span_text):
                    found_ev_id = ev_id
                    found_span = span_text[:200]
                    break
            if found_span is not None:
                matches.append(EvidenceSpanMatch(
                    claim=claim,
                    supported=True,
                    evidence_id=found_ev_id,
                    matched_span=found_span,
                    reason="corroborated_in_evidence_span",
                    status="SUPPORTED",
                ))
            else:
                sent_valid = False
                matches.append(EvidenceSpanMatch(
                    claim=claim,
                    supported=False,
                    reason=f"unsupported_numeric_claim:{claim.raw_text} ({claim.unit_kind})",
                    status="NOT_IN_EVIDENCE",
                ))

        if sent_valid:
            kept_sentences.append(sent)

    return " ".join(kept_sentences).strip(), matches


def strip_ungrounded_numbers(
    data: Any,
    evidence_text: Union[str, Sequence[Any], None],
) -> Any:
    """Deterministically reject ungrounded numerical claims across nested structures.

    Validates exact units, currencies, percentages, dates, and time periods against
    specific evidence records and spans. Never injects ``[metric not in evidence]``
    placeholders into output strings.
    """
    ev_spans = _normalize_evidence_spans(evidence_text)

    if isinstance(data, str):
        cleaned, _ = validate_numeric_claims_against_evidence(data, evidence_text)
        return cleaned

    if isinstance(data, dict):
        result: Dict[str, Any] = {}
        for k, v in data.items():
            if k in (
                "numeric_estimate",
                "estimated_cac_inflation_pct",
                "five_second_clarity_score",
            ) and isinstance(v, (int, float)) and not isinstance(v, bool):
                num_str = _norm_number(str(v))
                unit_hint = "percent" if k.endswith("_pct") else None
                supported = False
                for _, span_text in ev_spans:
                    if unit_hint == "percent":
                        if any(
                            c.unit_kind == "percent" and c.numeric_value == num_str
                            for c in extract_numeric_claim_spans(span_text)
                        ):
                            supported = True
                            break
                    else:
                        if re.search(rf"\b{re.escape(num_str)}\b", span_text):
                            supported = True
                            break
                if not supported:
                    result[k] = None
                    if "evidence_status" in data:
                        result["evidence_status"] = "not_in_evidence"
                    continue
            result[k] = strip_ungrounded_numbers(v, evidence_text)
        return result

    if isinstance(data, list):
        return [strip_ungrounded_numbers(item, evidence_text) for item in data]

    return data
