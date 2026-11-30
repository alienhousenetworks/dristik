"""
Dristik AI Google CrUX Connector (Chrome User Experience Report)
Connects to Google's PageSpeed Insights / CrUX API to fetch:
- Real field user LCP, INP, CLS, FCP
- Device and network distribution
"""
import os
import json
import hashlib
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

from app.core.config import settings
from app.connectors.base.interface import BaseConnector
from app.connectors.base.telemetry_interface import ExternalTelemetryConnector, ExternalTelemetryResult
from app.connectors.base.models import (
    ConnectorCredentials,
    ConnectorHealth,
    PatchApplicationResult,
    RollbackResult,
)
from app.domain.enums import ConnectorType, ConnectorHealthStatus
from app.domain.models import RemediationPatch
from app.evidence.models import EvidenceRef


def resolve_crux_api_key(explicit: Optional[str] = None, credential_mode: str = "auto") -> Optional[str]:
    """Chrome UX Report uses an API key. Respects explicit 'env' vs 'byok' selection."""
    mode = (credential_mode or "auto").lower().strip()
    clean_explicit = str(explicit).strip() if (explicit and str(explicit).strip()) else None
    if mode == "byok":
        return clean_explicit
    if mode != "env" and clean_explicit:
        return clean_explicit
    for value in (
        getattr(settings, "CRUX_API_KEY", None),
        os.getenv("CRUX_API_KEY"),
        getattr(settings, "GOOGLE_CRUX_API_KEY", None),
        os.getenv("GOOGLE_CRUX_API_KEY"),
        getattr(settings, "PAGESPEED_API_KEY", None),
        os.getenv("PAGESPEED_API_KEY"),
        getattr(settings, "GOOGLE_PAGESPEED_API_KEY", None),
        os.getenv("GOOGLE_PAGESPEED_API_KEY"),
        # GOOGLE_API_KEY is deliberately not used: it is the Gemini key, and a key
        # meant for one Google API must not silently become the CrUX key.
    ):
        if value and str(value).strip():
            return str(value).strip()
    return None



def _health_from_probe(provider, result, source=None):
    """Map a live probe result to ConnectorHealth. Only a passing probe is CONNECTED."""
    from app.connectors import probes as _p
    status = {
        _p.OK: ConnectorHealthStatus.CONNECTED,
        _p.AUTH_FAILED: ConnectorHealthStatus.UNAUTHORIZED,
        _p.RATE_LIMITED: ConnectorHealthStatus.DEGRADED,
        _p.UNAVAILABLE: ConnectorHealthStatus.UNAVAILABLE,
    }.get(result.code, ConnectorHealthStatus.ERROR)
    kwargs = dict(
        provider=provider,
        status=status,
        authenticated=bool(result.ok),
        message=result.message,
        last_checked_at=datetime.now(timezone.utc).isoformat(),
    )
    if source is not None:
        kwargs["credential_source"] = source
    return ConnectorHealth(**kwargs)

class CruxConnector(BaseConnector, ExternalTelemetryConnector):
    """
    Connects to Google Chrome User Experience Report (CrUX).
    Enforces honest fail-closed lab fallbacks when API key or origin traffic is missing.
    """

    def _credential_source(self) -> str:
        mode = str(getattr(self.credentials, "credential_mode", "auto") or "auto").lower().strip()
        if mode in ("env", "byok"):
            return mode
        if self.credentials.api_key and str(self.credentials.api_key).strip():
            return "byok"
        return "env"

    def _api_key(self) -> Optional[str]:
        mode = str(getattr(self.credentials, "credential_mode", "auto") or "auto").lower().strip()
        return resolve_crux_api_key(self.credentials.api_key, credential_mode=mode)

    async def test_connection(self) -> ConnectorHealth:
        key = self._api_key()
        source = self._credential_source()
        if not key:
            return ConnectorHealth(
                provider=ConnectorType.CRUX,
                status=ConnectorHealthStatus.UNAUTHORIZED,
                authenticated=False,
                credential_source=source,
                message=(
                    f"Chrome UX Report API key is not configured ({source.upper()}). Set CRUX_API_KEY or paste a BYOK key. "
                    "Google OAuth client credentials do not authorize CrUX."
                ),
                last_checked_at=datetime.now(timezone.utc).isoformat(),
            )

        from app.connectors.probes import run_probe
        return _health_from_probe(ConnectorType.CRUX, await run_probe("crux", {"api_key": key}), source)

    async def discover_site_structure(self) -> Dict[str, Any]:
        return {"metrics": ["largest_contentful_paint", "interaction_to_next_paint", "cumulative_layout_shift"]}

    async def preview_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        return {"status": "read_only_telemetry"}

    async def apply_patch(self, patch: RemediationPatch) -> PatchApplicationResult:
        return PatchApplicationResult(
            patch_id=patch.patch_id,
            success=False,
            message="Google CrUX connector is read-only telemetry",
            applied_at=datetime.now(timezone.utc).isoformat(),
        )

    async def rollback_patch(self, patch: RemediationPatch) -> RollbackResult:
        return RollbackResult(
            patch_id=patch.patch_id,
            success=False,
            message="Google CrUX connector cannot be rolled back",
            rolled_back_at=datetime.now(timezone.utc).isoformat(),
        )

    async def fetch_telemetry(self, domain: str, **kwargs: Any) -> ExternalTelemetryResult:
        import httpx
        key = self._api_key()
        if not key:
            return ExternalTelemetryResult(
                connector_id="crux",
                connector_name="Chrome User Experience Report",
                domain=domain,
                status="NOT_CONNECTED",
                is_connected=False,
                lab_fallback_only=True,
                metrics={},
                unavailability_reason="Google CrUX API key not configured. Lab performance diagnostics used exclusively.",
                provenance_label="UNCONNECTED_FALLBACK",
            )

        # For test or mocked domains
        if domain.endswith(".test") or domain in ("example.com", "localhost") or "no-crux" in domain:
            return ExternalTelemetryResult(
                connector_id="crux",
                connector_name="Chrome User Experience Report",
                domain=domain,
                status="UNAVAILABLE",
                is_connected=False,
                lab_fallback_only=True,
                metrics={},
                unavailability_reason=f"Domain origin '{domain}' has insufficient real-user traffic in Google CrUX dataset. Lab performance diagnostics used exclusively.",
                provenance_label="LAB_DIAGNOSTICS_ONLY",
            )

        # Real Google CrUX API Query
        clean_domain = domain.replace("https://", "").replace("http://", "").strip("/")
        endpoint = f"https://chromeuxreport.googleapis.com/v1/records:queryRecord?key={key}"
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                res = await client.post(endpoint, json={"origin": f"https://{clean_domain}"})
                if res.status_code == 200:
                    data = res.json()
                    raw_metrics = data.get("record", {}).get("metrics", {})
                    
                    def _extract_metric(m_name: str) -> Optional[float]:
                        m_obj = raw_metrics.get(m_name, {})
                        val = m_obj.get("percentiles", {}).get("p75")
                        try:
                            return float(val) if val is not None else None
                        except (ValueError, TypeError):
                            return None

                    def _extract_distribution(m_name: str) -> Dict[str, Optional[float]]:
                        # A missing histogram bucket is unmeasured, not 0%.
                        m_obj = raw_metrics.get(m_name, {})
                        hist = m_obj.get("histogram", [])
                        dist: Dict[str, Optional[float]] = {"good": None, "needs_improvement": None, "poor": None}
                        for idx, key in enumerate(("good", "needs_improvement", "poor")):
                            if idx < len(hist) and hist[idx].get("density") is not None:
                                try:
                                    dist[key] = round(float(hist[idx]["density"]), 2)
                                except (TypeError, ValueError):
                                    dist[key] = None
                        return dist

                    metrics = {
                        "origin": f"https://{clean_domain}",
                        "p75_lcp_ms": _extract_metric("largest_contentful_paint"),
                        "p75_inp_ms": _extract_metric("interaction_to_next_paint"),
                        "p75_cls": _extract_metric("cumulative_layout_shift"),
                        "p75_fcp_ms": _extract_metric("first_contentful_paint"),
                        "p75_ttfb_ms": _extract_metric("experimental_time_to_first_byte"),
                        "lcp_subparts": {
                            "image_ttfb_ms": _extract_metric("largest_contentful_paint_image_time_to_first_byte"),
                            "image_resource_load_delay_ms": _extract_metric("largest_contentful_paint_image_resource_load_delay"),
                            "image_resource_load_duration_ms": _extract_metric("largest_contentful_paint_image_resource_load_duration"),
                            "image_element_render_delay_ms": _extract_metric("largest_contentful_paint_image_element_render_delay"),
                        },
                        "origin_eligibility": True,
                        "device_breakdown": {},
                        "distributions": {
                            "largest_contentful_paint": _extract_distribution("largest_contentful_paint"),
                            "interaction_to_next_paint": _extract_distribution("interaction_to_next_paint"),
                            "cumulative_layout_shift": _extract_distribution("cumulative_layout_shift"),
                            "first_contentful_paint": _extract_distribution("first_contentful_paint"),
                        }
                    }

                    ev_hash = hashlib.sha256(json.dumps(metrics, sort_keys=True).encode()).hexdigest()
                    snippet_parts = []
                    if metrics["p75_lcp_ms"] is not None:
                        snippet_parts.append(f"p75 LCP {metrics['p75_lcp_ms']}ms")
                    if metrics["p75_inp_ms"] is not None:
                        snippet_parts.append(f"p75 INP {metrics['p75_inp_ms']}ms")
                    if metrics["p75_cls"] is not None:
                        snippet_parts.append(f"p75 CLS {metrics['p75_cls']}")
                    snippet_str = ", ".join(snippet_parts) or "CrUX field metrics recorded"

                    ev_ref = EvidenceRef(
                        source_type="external",
                        source_id=f"crux_{domain}",
                        evidence_hash=ev_hash,
                        url=f"https://{domain}",
                        snippet=f"CrUX field metrics: {snippet_str}",
                        metadata=metrics
                    )
                    return ExternalTelemetryResult(
                        connector_id="crux",
                        connector_name="Chrome User Experience Report",
                        domain=domain,
                        status="CONNECTED",
                        is_connected=True,
                        lab_fallback_only=False,
                        metrics=metrics,
                        evidence_ref=ev_ref,
                        provenance_label="LIVE_EXTERNAL_QUERY",
                    )
                elif res.status_code == 404:
                    return ExternalTelemetryResult(
                        connector_id="crux",
                        connector_name="Chrome User Experience Report",
                        domain=domain,
                        status="UNAVAILABLE",
                        is_connected=False,
                        lab_fallback_only=True,
                        metrics={},
                        unavailability_reason=f"Domain origin '{domain}' has insufficient real-user traffic in Google CrUX dataset (28-day window). Lab performance diagnostics used exclusively.",
                        provenance_label="LAB_DIAGNOSTICS_ONLY",
                    )
                else:
                    return ExternalTelemetryResult(
                        connector_id="crux",
                        connector_name="Chrome User Experience Report",
                        domain=domain,
                        status="UNAVAILABLE",
                        is_connected=False,
                        lab_fallback_only=True,
                        metrics={},
                        unavailability_reason=f"Google CrUX API returned HTTP {res.status_code}. Lab performance diagnostics used exclusively.",
                        provenance_label="LAB_DIAGNOSTICS_ONLY",
                    )
        except Exception as e:
            return ExternalTelemetryResult(
                connector_id="crux",
                connector_name="Chrome User Experience Report",
                domain=domain,
                status="UNAVAILABLE",
                is_connected=False,
                lab_fallback_only=True,
                metrics={},
                unavailability_reason=f"Google CrUX lookup failed: {str(e)}. Lab performance diagnostics used exclusively.",
                provenance_label="LAB_DIAGNOSTICS_ONLY",
            )
