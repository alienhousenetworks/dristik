"""Canonical Immutable PageTelemetry Contract.

Single source of truth for per-page measurements consumed across SEO, CRO, AEO,
and GEO. Strictly distinguishes:
- ``0``: measurement was performed and the observed value is zero.
- ``None``: measurement was not available or not performed.
- ``"NOT_APPLICABLE"``: measurement does not apply (e.g. TLS on plain HTTP).
- ``"FAILED"``: measurement was attempted but failed.

Never converts missing values into zero.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from pydantic import BaseModel, ConfigDict, Field

MeasurementState = Literal["MEASURED", "NOT_MEASURED", "NOT_APPLICABLE", "FAILED"]

_NON_DESCRIPTIVE_ALT_EXACT = frozenset({
    "image", "img", "photo", "picture", "pic", "graphic", "icon", "logo",
    "banner", "placeholder", "thumbnail", "thumb", "avatar", "untitled",
    "screenshot", "spacer", "divider", "bullet", "arrow", "button",
})
_FILENAME_ALT_RE = re.compile(
    r"^(?:img[_-]?\d+|dsc[_-]?\d+|image[_-]?\d+|photo[_-]?\d+|screenshot[_-]?\d+|"
    r"[\w.-]+\.(?:jpg|jpeg|png|gif|webp|svg|avif|bmp))$",
    re.IGNORECASE,
)


def is_non_descriptive_alt(alt_text: Optional[str]) -> bool:
    """Return True if a non-empty alt text is generic/placeholder/filename-only."""
    if alt_text is None:
        return False
    cleaned = " ".join(alt_text.split()).strip()
    if not cleaned:
        return False
    low = cleaned.lower()
    if len(cleaned) <= 2:
        return True
    if low in _NON_DESCRIPTIVE_ALT_EXACT:
        return True
    if _FILENAME_ALT_RE.match(cleaned):
        return True
    return False


class RedirectHopTiming(BaseModel):
    """Preserved per-hop redirect timing measurement."""

    model_config = ConfigDict(frozen=True)

    from_url: str
    to_url: str
    status_code: int
    dns_ms: Optional[float] = None
    tcp_ms: Optional[float] = None
    tls_ms: Optional[float] = None
    ttfb_ms: Optional[float] = None
    total_duration_ms: Optional[float] = None


class PageTelemetry(BaseModel):
    """Canonical immutable per-page telemetry shared by SEO, CRO, AEO, and GEO."""

    model_config = ConfigDict(frozen=True)

    audit_id: str = ""
    page_id: str = ""
    url: str

    http_status: Optional[int] = None
    redirect_chain: List[str] = Field(default_factory=list)
    redirect_hops: List[RedirectHopTiming] = Field(default_factory=list)
    redirect_duration_ms: Optional[float] = None

    dns_ms: Optional[float] = None
    tcp_ms: Optional[float] = None
    tls_ms: Optional[float] = None
    ttfb_ms: Optional[float] = None
    download_duration_ms: Optional[float] = None
    total_duration_ms: Optional[float] = None

    title: Optional[str] = None
    title_char_count: Optional[int] = None
    meta_description: Optional[str] = None
    meta_char_count: Optional[int] = None
    h1_list: List[str] = Field(default_factory=list)
    h1_count: Optional[int] = None

    images_total: Optional[int] = None
    images_missing_alt: Optional[int] = None
    images_non_descriptive_alt: Optional[int] = None

    internal_links: Optional[int] = None
    external_links: Optional[int] = None
    click_depth: Optional[int] = None
    canonical_url: Optional[str] = None

    evidence_ids: List[str] = Field(default_factory=list)
    measured_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    measurement_method: str = "canonical_page_telemetry"
    metric_states: Dict[str, MeasurementState] = Field(default_factory=dict)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _opt_float(val: Any, *, zero_means_missing: bool = False) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if zero_means_missing and f <= 0.0:
        return None
    if f < 0.0:
        return None
    return round(f, 2)


def _opt_int(val: Any) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _stable_page_id(url: str) -> str:
    digest = hashlib.sha256((url or "").encode("utf-8")).hexdigest()[:12]
    return f"page_{digest}"


def _extract_dom_metrics(html: str, page_url: str) -> Dict[str, Any]:
    """Single canonical HTML DOM extractor for title, meta, H1, images, links, and canonical."""
    soup = BeautifulSoup(html, "html.parser")
    title_text = soup.title.get_text(" ", strip=True) if soup.title else None
    if title_text is not None:
        title_text = title_text.strip()

    meta_tag = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    meta_desc = (meta_tag.get("content") or "").strip() if meta_tag else None

    h1_list = [node.get_text(" ", strip=True) for node in soup.find_all("h1") if node.get_text(strip=True)]

    canon_tag = soup.find("link", attrs={"rel": lambda r: r and "canonical" in [x.lower() for x in (r if isinstance(r, list) else [r])]})
    canonical_url = (canon_tag.get("href") or "").strip() if canon_tag else None
    if canonical_url == "":
        canonical_url = None

    imgs = soup.find_all("img")
    images_total = len(imgs)
    images_missing_alt = 0
    images_non_descriptive_alt = 0
    for img in imgs:
        alt = img.get("alt")
        if alt is None or not str(alt).strip():
            images_missing_alt += 1
        elif is_non_descriptive_alt(str(alt)):
            images_non_descriptive_alt += 1

    host = urlparse(page_url or "").netloc.lower()
    internal_links = 0
    external_links = 0
    for a in soup.find_all("a", href=True):
        href = str(a.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        parsed = urlparse(href)
        if not parsed.netloc or (host and parsed.netloc.lower() == host):
            internal_links += 1
        else:
            external_links += 1

    return {
        "title": title_text,
        "title_char_count": len(title_text) if title_text is not None else 0,
        "meta_description": meta_desc,
        "meta_char_count": len(meta_desc) if meta_desc is not None else 0,
        "h1_list": h1_list,
        "h1_count": len(h1_list),
        "images_total": images_total,
        "images_missing_alt": images_missing_alt,
        "images_non_descriptive_alt": images_non_descriptive_alt,
        "internal_links": internal_links,
        "external_links": external_links,
        "canonical_url": canonical_url,
    }


def build_page_telemetry(
    page: Any = None,
    *,
    audit_id: str = "",
    page_id: str = "",
    http_result: Optional[Dict[str, Any]] = None,
    html: Optional[str] = None,
    measurement_method: str = "canonical_page_telemetry",
    evidence_ids: Optional[List[str]] = None,
) -> PageTelemetry:
    """Build or reuse a canonical immutable ``PageTelemetry`` for a page.

    If *page* already carries a valid ``PageTelemetry`` on ``page.telemetry``,
    returns it directly so every pillar observes the exact same measurements.
    """
    existing = _get(page, "telemetry")
    if isinstance(existing, PageTelemetry) and http_result is None and html is None:
        return existing

    src = http_result or {}
    url = str(src.get("url") or _get(page, "url", "") or "").strip()
    resolved_page_id = (
        page_id
        or str(_get(page, "page_id", "") or src.get("page_id") or "")
        or _stable_page_id(url)
    )
    resolved_audit_id = audit_id or str(_get(page, "audit_id", "") or src.get("audit_id") or "")

    # HTTP status
    raw_status = src.get("status_code") if "status_code" in src else _get(page, "status_code")
    http_status = _opt_int(raw_status)
    if http_status is not None and http_status <= 0:
        http_status = None

    # Redirect chain & hops
    raw_hops = src.get("redirect_chain") if "redirect_chain" in src else (_get(page, "redirect_chain") or [])
    redirect_urls: List[str] = []
    redirect_hops: List[RedirectHopTiming] = []
    for hop in raw_hops or []:
        if isinstance(hop, RedirectHopTiming):
            redirect_hops.append(hop)
            redirect_urls.append(hop.to_url)
        elif isinstance(hop, dict):
            to_u = str(hop.get("to_url") or hop.get("url") or "").strip()
            from_u = str(hop.get("from_url") or "").strip()
            sc = _opt_int(hop.get("status_code")) or 302
            if to_u:
                redirect_urls.append(to_u)
                redirect_hops.append(RedirectHopTiming(
                    from_url=from_u,
                    to_url=to_u,
                    status_code=sc,
                    dns_ms=_opt_float(hop.get("dns_ms")),
                    tcp_ms=_opt_float(hop.get("tcp_ms")),
                    tls_ms=_opt_float(hop.get("tls_ms")),
                    ttfb_ms=_opt_float(hop.get("ttfb_ms")),
                    total_duration_ms=_opt_float(hop.get("total_duration_ms")),
                ))
        elif isinstance(hop, str) and hop.strip():
            redirect_urls.append(hop.strip())

    # Isolated network timings (never convert None/missing into 0.0)
    dns_ms = _opt_float(src.get("dns_ms") if "dns_ms" in src else _get(page, "dns_ms"))
    tcp_ms = _opt_float(src.get("tcp_ms") if "tcp_ms" in src else _get(page, "tcp_ms"))
    tls_ms = _opt_float(src.get("tls_ms") if "tls_ms" in src else _get(page, "tls_ms"))
    # On legacy PageEvidence models, ttfb_ms defaults to 0.0 when unmeasured; treat <=0 as None unless explicitly from http_result
    if "ttfb_ms" in src:
        ttfb_ms = _opt_float(src.get("ttfb_ms"))
    else:
        origin_ttfb = _opt_float(_get(page, "origin_http_ttfb_ms"), zero_means_missing=True)
        ttfb_ms = origin_ttfb if origin_ttfb is not None else _opt_float(_get(page, "ttfb_ms"), zero_means_missing=True)

    download_duration_ms = _opt_float(
        src.get("download_duration_ms") if "download_duration_ms" in src else _get(page, "download_duration_ms")
    )
    total_duration_ms = _opt_float(
        src.get("total_duration_ms") if "total_duration_ms" in src else _get(page, "total_duration_ms")
    )
    redirect_duration_ms = _opt_float(
        src.get("redirect_duration_ms") if "redirect_duration_ms" in src else _get(page, "redirect_duration_ms")
    )

    # DOM / HTML extraction
    raw_html = (
        html
        or src.get("html")
        or _get(page, "rendered_html")
        or _get(page, "rendered_dom")
        or _get(page, "raw_html")
        or _get(page, "html")
    )
    dom: Dict[str, Any] = _extract_dom_metrics(raw_html, url) if raw_html else {}

    title = dom.get("title") if "title" in dom else _get(page, "title")
    if title is not None:
        title = str(title).strip()
    title_char_count = len(title) if title is not None else (0 if dom else None)

    meta_description = dom.get("meta_description") if "meta_description" in dom else _get(page, "meta_description")
    if meta_description is not None:
        meta_description = str(meta_description).strip()
    meta_char_count = len(meta_description) if meta_description is not None else (0 if dom else None)

    if "h1_list" in dom:
        h1_list = list(dom["h1_list"])
        h1_count: Optional[int] = len(h1_list)
    elif page is not None:
        raw_h1 = _get(page, "h1")
        h1_list = [str(x).strip() for x in (raw_h1 or []) if str(x).strip()] if isinstance(raw_h1, (list, tuple)) else []
        h1_count = len(h1_list) if raw_h1 is not None else None
    else:
        h1_list = []
        h1_count = None

    if "images_total" in dom:
        images_total: Optional[int] = dom["images_total"]
        images_missing_alt: Optional[int] = dom["images_missing_alt"]
        images_non_descriptive_alt: Optional[int] = dom["images_non_descriptive_alt"]
    elif page is not None:
        img_assets = _get(page, "image_assets")
        raw_total = _get(page, "total_images")
        raw_missing = _get(page, "images_without_alt")
        images_total = _opt_int(raw_total)
        images_missing_alt = _opt_int(raw_missing)
        if isinstance(img_assets, list) and img_assets:
            images_non_descriptive_alt = sum(
                1 for asset in img_assets
                if isinstance(asset, dict) and is_non_descriptive_alt(asset.get("alt"))
            )
        else:
            images_non_descriptive_alt = _opt_int(_get(page, "images_non_descriptive_alt"))
    else:
        images_total = None
        images_missing_alt = None
        images_non_descriptive_alt = None

    if "internal_links" in dom:
        internal_links: Optional[int] = dom["internal_links"]
        external_links: Optional[int] = dom["external_links"]
    elif page is not None:
        il = _get(page, "internal_links")
        el = _get(page, "external_links")
        internal_links = len(il) if isinstance(il, (list, tuple)) else _opt_int(il)
        external_links = len(el) if isinstance(el, (list, tuple)) else _opt_int(el)
    else:
        internal_links = None
        external_links = None

    click_depth = _opt_int(_get(page, "click_depth") if page is not None else src.get("click_depth"))
    canonical_url = dom.get("canonical_url") if "canonical_url" in dom else _get(page, "canonical_url")
    if canonical_url is not None:
        canonical_url = str(canonical_url).strip() or None

    # Explicit metric states (distinguishing MEASURED, NOT_MEASURED, NOT_APPLICABLE, FAILED)
    scheme = urlparse(url).scheme.lower()
    states: Dict[str, MeasurementState] = {
        "http_status": "MEASURED" if http_status is not None else "NOT_MEASURED",
        "dns_ms": "MEASURED" if dns_ms is not None else "NOT_MEASURED",
        "tcp_ms": "MEASURED" if tcp_ms is not None else "NOT_MEASURED",
        "tls_ms": (
            "NOT_APPLICABLE" if scheme == "http"
            else ("MEASURED" if tls_ms is not None else "NOT_MEASURED")
        ),
        "ttfb_ms": "MEASURED" if ttfb_ms is not None else "NOT_MEASURED",
        "download_duration_ms": "MEASURED" if download_duration_ms is not None else "NOT_MEASURED",
        "total_duration_ms": "MEASURED" if total_duration_ms is not None else "NOT_MEASURED",
        "title_char_count": "MEASURED" if title_char_count is not None else "NOT_MEASURED",
        "meta_char_count": "MEASURED" if meta_char_count is not None else "NOT_MEASURED",
        "h1_count": "MEASURED" if h1_count is not None else "NOT_MEASURED",
        "images_total": "MEASURED" if images_total is not None else "NOT_MEASURED",
        "images_missing_alt": "MEASURED" if images_missing_alt is not None else "NOT_MEASURED",
        "images_non_descriptive_alt": "MEASURED" if images_non_descriptive_alt is not None else "NOT_MEASURED",
        "internal_links": "MEASURED" if internal_links is not None else "NOT_MEASURED",
        "external_links": "MEASURED" if external_links is not None else "NOT_MEASURED",
        "click_depth": "MEASURED" if click_depth is not None else "NOT_MEASURED",
        "canonical_url": "MEASURED" if (canonical_url is not None or bool(dom)) else "NOT_MEASURED",
    }
    if src.get("fetch_failed"):
        states["http_status"] = "FAILED"
        states["ttfb_ms"] = "FAILED"

    ev_ids = list(dict.fromkeys(
        list(evidence_ids or [])
        + list(src.get("evidence_ids") or [])
        + ([str(_get(page, "snapshot_id"))] if _get(page, "snapshot_id") else [])
    ))

    measured_at = str(
        src.get("measured_at")
        or _get(page, "observed_at")
        or datetime.now(timezone.utc).isoformat()
    )

    return PageTelemetry(
        audit_id=resolved_audit_id,
        page_id=resolved_page_id,
        url=url,
        http_status=http_status,
        redirect_chain=redirect_urls,
        redirect_hops=redirect_hops,
        redirect_duration_ms=redirect_duration_ms,
        dns_ms=dns_ms,
        tcp_ms=tcp_ms,
        tls_ms=tls_ms,
        ttfb_ms=ttfb_ms,
        download_duration_ms=download_duration_ms,
        total_duration_ms=total_duration_ms,
        title=title,
        title_char_count=title_char_count,
        meta_description=meta_description,
        meta_char_count=meta_char_count,
        h1_list=h1_list,
        h1_count=h1_count,
        images_total=images_total,
        images_missing_alt=images_missing_alt,
        images_non_descriptive_alt=images_non_descriptive_alt,
        internal_links=internal_links,
        external_links=external_links,
        click_depth=click_depth,
        canonical_url=canonical_url,
        evidence_ids=ev_ids,
        measured_at=measured_at,
        measurement_method=str(src.get("measurement_method") or measurement_method),
        metric_states=states,
    )
