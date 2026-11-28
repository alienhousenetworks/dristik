"""
AI Referral Attribution & Engine Telemetry.

Identifies, verifies, and attributes website visitors arriving from AI platforms
including ChatGPT, Perplexity, Claude, Gemini, and Microsoft Copilot.

Attribution status definitions:
- VERIFIED_REFERRAL: Cryptographically or token-verified referral from an AI engine.
- OBSERVED_REFERRAL: Real HTTP referrer or explicit AI campaign UTM observed in session.
- INFERRED: Probabilistic correlation (e.g. prompt citation timestamp alignment).
- DIRECT_OR_UNKNOWN: Traditional direct traffic with no identifiable AI footprint.
"""
from __future__ import annotations

from enum import Enum
import logging
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class AttributionStatus(str, Enum):
    VERIFIED_REFERRAL = "VERIFIED_REFERRAL"
    OBSERVED_REFERRAL = "OBSERVED_REFERRAL"
    INFERRED = "INFERRED"
    DIRECT_OR_UNKNOWN = "DIRECT_OR_UNKNOWN"


AI_PLATFORM_DOMAINS: Dict[str, str] = {
    "chatgpt.com": "ChatGPT",
    "chat.openai.com": "ChatGPT",
    "perplexity.ai": "Perplexity",
    "labs.perplexity.ai": "Perplexity",
    "claude.ai": "Claude",
    "anthropic.com": "Claude",
    "gemini.google.com": "Gemini",
    "bard.google.com": "Gemini",
    "copilot.microsoft.com": "Copilot",
    "edgeservices.bing.com": "Copilot",
    "poe.com": "Poe",
    "you.com": "You.com",
    "phind.com": "Phind",
    "kagi.com": "Kagi",
    "meta.ai": "Meta AI",
}

AI_UTM_MAPPINGS: Dict[str, str] = {
    "chatgpt": "ChatGPT",
    "openai": "ChatGPT",
    "perplexity": "Perplexity",
    "claude": "Claude",
    "anthropic": "Claude",
    "gemini": "Gemini",
    "copilot": "Copilot",
    "google_ai_overviews": "Google AI Overviews",
    "ai_overview": "Google AI Overviews",
}


class AiReferralSession(BaseModel):
    session_id: str
    target_domain: str
    landing_url: str
    http_referrer: Optional[str] = None
    utm_source: Optional[str] = None
    utm_medium: Optional[str] = None
    ai_platform: Optional[str] = None
    attribution_status: AttributionStatus = AttributionStatus.DIRECT_OR_UNKNOWN
    confidence: float = 0.0
    converted: bool = False
    conversion_value: Optional[float] = None


class AiReferralSummary(BaseModel):
    domain: str
    total_sessions_analyzed: int = 0
    ai_referral_sessions_count: int = 0
    verified_referrals_count: int = 0
    observed_referrals_count: int = 0
    inferred_referrals_count: int = 0
    by_platform: Dict[str, int] = Field(default_factory=dict)
    attribution_state: str = "MEASURED"
    methodology_note: str = (
        "Strict non-hallucination policy: Citing an entity in an LLM response does not prove "
        "a visitor clicked the citation. Only sessions with concrete HTTP referrer headers or "
        "first-party UTM telemetry are attributed as observed/verified."
    )


def classify_ai_referral(
    http_referrer: Optional[str] = None,
    utm_source: Optional[str] = None,
    utm_medium: Optional[str] = None,
    landing_page: Optional[str] = None,
    is_signed_token: bool = False,
) -> Tuple[Optional[str], AttributionStatus, float]:
    """Classify traffic with exact provenance according to Manual §4."""
    # 1. Cryptographically / token verified referrals
    if is_signed_token and http_referrer:
        host = (urlsplit(http_referrer).hostname or http_referrer.split("/")[0]).lower().lstrip(".")
        for dom, platform in AI_PLATFORM_DOMAINS.items():
            if host == dom or host.endswith("." + dom):
                return platform, AttributionStatus.VERIFIED_REFERRAL, 1.0

    # 2. Observed HTTP referrers
    ref = (http_referrer or "").strip()
    if ref:
        host = (urlsplit(ref).hostname or ref.split("/")[0]).lower().lstrip(".")
        for dom, platform in AI_PLATFORM_DOMAINS.items():
            if host == dom or host.endswith("." + dom):
                return platform, AttributionStatus.OBSERVED_REFERRAL, 0.98

        if "google." in host and landing_page and "#:~:text=" in landing_page:
            return "Google AI Overviews", AttributionStatus.OBSERVED_REFERRAL, 0.75

    # 3. Observed campaign UTM parameters
    src = (utm_source or "").strip().lower()
    if src in AI_UTM_MAPPINGS:
        return AI_UTM_MAPPINGS[src], AttributionStatus.OBSERVED_REFERRAL, 0.92

    med = (utm_medium or "").strip().lower()
    if med in {"ai", "ai_referral", "llm", "answer_engine"} and src:
        return src.title(), AttributionStatus.OBSERVED_REFERRAL, 0.85

    # 4. Inferred (e.g. landing page has unique citation fragment without direct referrer)
    if landing_page and ("aio_source=" in landing_page or "ai_ref=" in landing_page):
        return "AI Answer Engine", AttributionStatus.INFERRED, 0.60

    return None, AttributionStatus.DIRECT_OR_UNKNOWN, 0.0


def analyze_ai_referrals(sessions: List[Dict[str, Any]], domain: str) -> AiReferralSummary:
    """Analyze a batch of session telemetry records and aggregate AI referral intelligence."""
    summary = AiReferralSummary(domain=domain, total_sessions_analyzed=len(sessions))
    platform_counts: Dict[str, int] = {}

    for s in sessions:
        platform, status, conf = classify_ai_referral(
            http_referrer=s.get("http_referrer") or s.get("referrer"),
            utm_source=s.get("utm_source"),
            utm_medium=s.get("utm_medium"),
            landing_page=s.get("landing_page") or s.get("url"),
            is_signed_token=bool(s.get("is_signed_token")),
        )
        if status == AttributionStatus.VERIFIED_REFERRAL:
            summary.verified_referrals_count += 1
            summary.ai_referral_sessions_count += 1
        elif status == AttributionStatus.OBSERVED_REFERRAL:
            summary.observed_referrals_count += 1
            summary.ai_referral_sessions_count += 1
        elif status == AttributionStatus.INFERRED:
            summary.inferred_referrals_count += 1
            summary.ai_referral_sessions_count += 1

        if platform:
            platform_counts[platform] = platform_counts.get(platform, 0) + 1

    summary.by_platform = platform_counts
    if summary.total_sessions_analyzed == 0:
        summary.attribution_state = "NO_DATA"
    return summary


# Re-export GeoAttributionEngine and types for backwards compatibility
try:
    from app.geo.attribution_engine import GeoAttributionEngine, GeoAttributionReport, QueryAttributionDelta
except ImportError:
    pass
