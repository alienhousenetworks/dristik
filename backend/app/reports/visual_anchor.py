"""
Shared Visual Evidence & Finding Anchor Resolver.

Deterministically links SEO, GEO, AEO, CRO findings and Copywriting sections
to real Playwright-captured PageSections and screenshots, recording explicit
matching provenance and anchor confidence (`exact | high | medium | low | unresolved`).

Rules:
- Never fabricate a visual anchor for domain-wide / off-page findings.
- Never represent a low-confidence fallback as exact evidence.
- Works uniformly on Pydantic models and plain dict payloads.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.crawl.visual_snapshots import normalize_visual_url

_DOMAIN_WIDE_KEYWORDS = (
    "robots.txt",
    "sitemap.xml",
    "dns",
    "ssl",
    "tls",
    "hsts",
    "backlink",
    "referring domain",
    "domain authority",
    "google search console",
    "ga4",
    "bing webmaster",
    "llms.txt",
    "whois",
)

_ROLE_KEYWORD_MAP: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("hero", ("hero", "above the fold", "above-the-fold", "h1", "headline", "opening hook", "value prop", "primary cta")),
    ("pricing", ("pricing", "plan", "tier", "billing", "subscription", "price", "cost")),
    ("faq", ("faq", "frequently asked", "question", "q&a", "answer engine", "direct answer")),
    ("form", ("form", "lead capture", "signup", "sign up", "sign-up", "contact form", "input field", "checkout")),
    ("testimonials", ("testimonial", "review", "social proof", "customer quote", "rating")),
    ("trust", ("trust", "security", "compliance", "soc 2", "gdpr", "guarantee", "badge", "authority", "author", "e-e-a-t")),
    ("about", ("about", "brand", "entity", "organization", "company", "who we are", "mission")),
    ("features", ("feature", "benefit", "product", "service", "capability", "solution", "how it works")),
    ("nav", ("navigation", "navbar", "header", "menu", "top bar", "breadcrumb")),
    ("footer", ("footer", "nap", "contact info", "legal", "privacy policy", "copyright")),
)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _set(obj: Any, key: str, value: Any) -> None:
    if obj is None:
        return
    if isinstance(obj, dict):
        obj[key] = value
    else:
        try:
            setattr(obj, key, value)
        except Exception:
            pass


def _norm(text: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


def _is_domain_wide_finding(finding: Any, urls: List[str]) -> bool:
    scope = str(_get(finding, "scope_classification", "") or "").lower()
    if scope in ("domain_wide", "site_wide", "external", "off_page") and not urls:
        return True
    blob = " ".join(
        str(_get(finding, k, "") or "") for k in ("title", "category", "description", "finding_id")
    ).lower()
    if not urls and any(k in blob for k in _DOMAIN_WIDE_KEYWORDS):
        return True
    return False


def _extract_finding_urls(finding: Any) -> List[str]:
    urls: List[str] = []
    for key in ("affected_urls", "urls"):
        raw = _get(finding, key, None) or []
        if isinstance(raw, str):
            raw = [raw]
        for u in raw:
            s = str(u or "").strip()
            if s and s not in urls:
                urls.append(s)
    for ev in (_get(finding, "evidence", None) or []):
        u = str(_get(ev, "url", "") or "").strip()
        if u and u not in urls:
            urls.append(u)
    page_url = str(_get(finding, "page_url", "") or "").strip()
    if page_url and page_url not in urls:
        urls.insert(0, page_url)
    return urls


def _build_page_index(pages: Sequence[Any]) -> Dict[str, Any]:
    index: Dict[str, Any] = {}
    for p in pages or []:
        url = str(_get(p, "url", "") or "").strip()
        if not url:
            continue
        norm = normalize_visual_url(url)
        if norm:
            index[norm] = p
        final_url = str(_get(p, "final_url", "") or "").strip()
        if final_url:
            norm_f = normalize_visual_url(final_url)
            if norm_f and norm_f not in index:
                index[norm_f] = p
    return index


def _find_matching_section(
    *,
    page: Any,
    section_id: Optional[str] = None,
    element_id: Optional[str] = None,
    selector: Optional[str] = None,
    heading_hint: Optional[str] = None,
    text_blob: str = "",
) -> Tuple[Optional[Any], Optional[Any], str, str]:
    """Return (PageSection, VisualElement|None, method, confidence)."""
    sections: List[Any] = list(_get(page, "sections", None) or [])
    if not sections:
        return None, None, "unresolved", "unresolved"

    # 1. Exact element_id match
    if element_id:
        for sec in sections:
            for el in (_get(sec, "visual_elements", None) or []):
                if str(_get(el, "element_id", "") or "") == str(element_id):
                    return sec, el, "exact_element_id", "exact"

    # 2. Exact section_id match
    if section_id:
        sid_low = str(section_id).strip().lower()
        for sec in sections:
            if str(_get(sec, "section_id", "") or "").strip().lower() == sid_low:
                return sec, None, "exact_section_id", "exact"

    # 3. Exact CSS selector match (element-level first, then section-level)
    if selector:
        sel_low = selector.strip().lower()
        for sec in sections:
            for el in (_get(sec, "visual_elements", None) or []):
                if str(_get(el, "selector", "") or "").strip().lower() == sel_low:
                    return sec, el, "exact_element_selector", "exact"
        for sec in sections:
            if str(_get(sec, "selector", "") or "").strip().lower() == sel_low:
                return sec, None, "exact_section_selector", "exact"

    # 4. Heading text match
    norm_head = _norm(heading_hint)
    if norm_head and len(norm_head) >= 4:
        for sec in sections:
            sh = _norm(_get(sec, "heading_text", None) or _get(sec, "heading", None))
            if sh and len(sh) >= 4 and (sh == norm_head or norm_head in sh or sh in norm_head):
                return sec, None, "heading_text", "high"

    # 5. Pillar / keyword -> section_role match
    blob_low = _norm(text_blob)
    if blob_low:
        for role, keywords in _ROLE_KEYWORD_MAP:
            if any(k in blob_low for k in keywords):
                for sec in sections:
                    if str(_get(sec, "section_role", "") or "").lower() == role and _get(sec, "screenshot_url", None):
                        return sec, None, f"role_keyword:{role}", "medium"
                for sec in sections:
                    if str(_get(sec, "section_role", "") or "").lower() == role:
                        return sec, None, f"role_keyword:{role}", "medium"

    return None, None, "unresolved", "unresolved"


def resolve_finding_visual_anchor(
    finding: Any,
    page_index: Dict[str, Any],
) -> Dict[str, Any]:
    """Resolve the best visual anchor for a single Finding without fabricating associations."""
    urls = _extract_finding_urls(finding)
    if _is_domain_wide_finding(finding, urls):
        return {
            "visual_anchor_confidence": "unresolved",
            "visual_anchor_method": "domain_wide_no_section",
        }

    page = None
    matched_url = None
    for u in urls:
        cand = page_index.get(normalize_visual_url(u))
        if cand is not None:
            page = cand
            matched_url = u
            break

    if page is None:
        return {
            "visual_anchor_confidence": "unresolved",
            "visual_anchor_method": "page_not_captured",
        }

    ev_list = list(_get(finding, "evidence", None) or [])
    first_ev = ev_list[0] if ev_list else None
    ev_section_id = _get(first_ev, "section_id", None) if first_ev is not None else None
    ev_element_id = _get(first_ev, "element_id", None) if first_ev is not None else None
    ev_selector = _get(first_ev, "selector", None) if first_ev is not None else None
    text_blob = " ".join(
        str(x or "")
        for x in (
            _get(finding, "title", ""),
            _get(finding, "category", ""),
            _get(finding, "description", ""),
            _get(first_ev, "element", "") if first_ev is not None else "",
            _get(first_ev, "description", "") if first_ev is not None else "",
        )
    )

    sec, el, method, confidence = _find_matching_section(
        page=page,
        section_id=ev_section_id,
        element_id=ev_element_id,
        selector=ev_selector,
        heading_hint=_get(finding, "title", None),
        text_blob=text_blob,
    )

    page_hash = _get(page, "page_hash", None)
    capture_id = _get(page, "capture_id", None)
    dom_snapshot_id = _get(page, "dom_snapshot_id", None)
    full_url = _get(page, "full_screenshot_url", None)
    vp_url = _get(page, "viewport_screenshot_url", None)
    vp_path = _get(page, "viewport_screenshot_path", None)

    if sec is not None and (_get(sec, "screenshot_url", None) or _get(sec, "bbox", None)):
        bbox = _get(el, "bbox", None) if el is not None else _get(sec, "bbox", None)
        return {
            "page_url": matched_url or _get(page, "url", None),
            "page_hash": page_hash,
            "capture_id": _get(sec, "capture_id", None) or capture_id,
            "dom_snapshot_id": _get(sec, "dom_snapshot_id", None) or dom_snapshot_id,
            "section_id": _get(sec, "section_id", None),
            "section_role": _get(sec, "section_role", None),
            "element_id": _get(el, "element_id", None) if el is not None else None,
            "visual_snapshot_url": _get(sec, "screenshot_url", None) or vp_url,
            "visual_snapshot_path": _get(sec, "screenshot_path", None) or vp_path,
            "full_page_screenshot_url": full_url,
            "bbox": bbox,
            "visual_anchor_confidence": confidence,
            "visual_anchor_method": method,
        }

    # Page-level fallback: only when the page itself has a real viewport screenshot
    if vp_url or vp_path:
        return {
            "page_url": matched_url or _get(page, "url", None),
            "page_hash": page_hash,
            "capture_id": capture_id,
            "dom_snapshot_id": dom_snapshot_id,
            "section_id": None,
            "section_role": "viewport",
            "element_id": None,
            "visual_snapshot_url": vp_url,
            "visual_snapshot_path": vp_path,
            "full_page_screenshot_url": full_url,
            "bbox": None,
            "visual_anchor_confidence": "low",
            "visual_anchor_method": "page_viewport_fallback",
        }

    return {
        "page_url": matched_url or _get(page, "url", None),
        "page_hash": page_hash,
        "visual_anchor_confidence": "unresolved",
        "visual_anchor_method": "no_visual_capture_available",
    }


def _apply_anchor_to_finding(finding: Any, anchor: Dict[str, Any]) -> None:
    """Attach resolved visual anchor fields onto finding.evidence[0] without mutating evidence IDs."""
    ev_list = _get(finding, "evidence", None)
    if isinstance(ev_list, list) and ev_list:
        target = ev_list[0]
        for field in (
            "section_id",
            "section_role",
            "capture_id",
            "page_hash",
            "dom_snapshot_id",
            "element_id",
            "visual_snapshot_url",
            "visual_snapshot_path",
            "full_page_screenshot_url",
            "bbox",
            "visual_anchor_confidence",
            "visual_anchor_method",
        ):
            if field in anchor and anchor[field] is not None:
                _set(target, field, anchor[field])
            elif field == "visual_anchor_confidence" and _get(target, field, None) is None:
                _set(target, field, anchor.get(field))
    elif isinstance(finding, dict):
        finding["visual_anchor"] = anchor


def attach_visual_anchors(
    report: Any,
    pages: Optional[Sequence[Any]] = None,
    analysis_id: Optional[str] = None,
) -> Dict[str, int]:
    """Attach visual anchors across all findings and CopySections in an audit report.

    Returns summary counts: {"anchored": N, "unresolved": M, "copy_sections_anchored": K}.
    """
    del analysis_id
    if pages is None and report is not None:
        manifest = _get(report, "crawl_manifest", None)
        pages = _get(manifest, "pages", None) or _get(report, "pages", None) or []
    page_index = _build_page_index(pages or [])

    anchored = 0
    unresolved = 0
    copy_anchored = 0

    findings = list(_get(report, "findings", None) or [])
    for finding in findings:
        anchor = resolve_finding_visual_anchor(finding, page_index)
        _apply_anchor_to_finding(finding, anchor)
        if anchor.get("visual_anchor_confidence") in ("exact", "high", "medium", "low") and (
            anchor.get("visual_snapshot_url") or anchor.get("visual_snapshot_path")
        ):
            anchored += 1
        else:
            unresolved += 1

    # Anchor Copywriting sections inside page_reports[].suggested_copy.sections
    page_reports = list(_get(report, "page_reports", None) or [])
    for pr in page_reports:
        pr_url = str(_get(pr, "url", "") or "").strip()
        page = page_index.get(normalize_visual_url(pr_url)) if pr_url else None
        if page is None:
            continue
        suggested = _get(pr, "suggested_copy", None)
        copy_sections = list(_get(suggested, "sections", None) or []) if suggested is not None else []
        for cs in copy_sections:
            sec, _, _, conf = _find_matching_section(
                page=page,
                section_id=_get(cs, "section_id", None),
                selector=_get(cs, "dom_selector", None),
                heading_hint=_get(cs, "section_name", None),
                text_blob=f"{_get(cs, 'section_name', '')} {_get(cs, 'purpose', '')}",
            )
            _set(cs, "page_url", pr_url)
            if sec is not None and (_get(sec, "screenshot_url", None) or _get(sec, "screenshot_path", None)):
                _set(cs, "section_role", _get(sec, "section_role", None))
                _set(cs, "capture_id", _get(sec, "capture_id", None) or _get(page, "capture_id", None))
                _set(cs, "visual_snapshot_url", _get(sec, "screenshot_url", None))
                _set(cs, "visual_snapshot_path", _get(sec, "screenshot_path", None))
                _set(cs, "full_page_screenshot_url", _get(page, "full_screenshot_url", None))
                _set(cs, "bbox", _get(sec, "bbox", None))
                _set(cs, "dom_selector", _get(sec, "selector", None))
                _set(cs, "visual_anchor_confidence", conf)
                copy_anchored += 1
            elif _get(page, "viewport_screenshot_url", None):
                _set(cs, "capture_id", _get(page, "capture_id", None))
                _set(cs, "visual_snapshot_url", _get(page, "viewport_screenshot_url", None))
                _set(cs, "visual_snapshot_path", _get(page, "viewport_screenshot_path", None))
                _set(cs, "full_page_screenshot_url", _get(page, "full_screenshot_url", None))
                _set(cs, "visual_anchor_confidence", "low")
                copy_anchored += 1
            else:
                _set(cs, "visual_anchor_confidence", "unresolved")

    return {
        "anchored": anchored,
        "unresolved": unresolved,
        "copy_sections_anchored": copy_anchored,
    }
