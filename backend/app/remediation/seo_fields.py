"""
Which SEO field a fix sets, and its plain value. Shared by every CMS connector so that a fix is
written to the same field on WordPress, Shopify, Webflow or an edge worker.
"""
from __future__ import annotations

import html as html_lib
import re
from typing import Optional

from app.domain.models import RemediationPatch

_TITLE_TAG = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_META_DESC_TAG = re.compile(r"<meta\s+[^>]*name=[\"']description[\"'][^>]*content=[\"'](.*?)[\"']", re.I | re.S)


def seo_field_for(patch: RemediationPatch) -> Optional[str]:
    """Which SEO field a patch sets: "title", "description" or None (a content change).

    Decided by an explicit field, then by the markup the fix contains, then by a precise phrase in its
    title. A loose word such as "title" in "Fix duplicate H1 title" is not enough.
    """
    explicit = str((patch.metadata_payload or {}).get("seo_field") or "").lower()
    if explicit in ("title", "meta_title", "seo_title"):
        return "title"
    if explicit in ("description", "meta_description"):
        return "description"
    after = patch.after_snippet or ""
    if _TITLE_TAG.search(after):
        return "title"
    if _META_DESC_TAG.search(after):
        return "description"
    if "<" in after:
        return None
    name = (patch.title or "").lower()
    if "meta description" in name:
        return "description"
    if any(p in name for p in ("title tag", "meta title", "seo title", "page title")):
        return "title"
    return None


def seo_value(snippet: str, field: str) -> str:
    match = (_TITLE_TAG if field == "title" else _META_DESC_TAG).search(snippet or "")
    value = match.group(1) if match else snippet
    return html_lib.unescape(re.sub(r"\s+", " ", value or "")).strip()


def _strip(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


