"""Tri-state resolution for site-level file probes (robots.txt, llms.txt).

A failed fetch is not evidence that a file is missing. New crawls record an explicit
PRESENT | MISSING | NOT_MEASURED status. Manifests stored before that field existed fall
back to the legacy boolean for robots.txt. llms.txt was never fetched before, so legacy
manifests report it as NOT_MEASURED rather than missing.
"""

from __future__ import annotations

from typing import Any


def _explicit(manifest: Any, field: str) -> bool:
    fs = getattr(manifest, "model_fields_set", None)
    if fs is not None:
        return field in fs
    return isinstance(manifest, dict) and field in manifest


def _get(manifest: Any, key: str, default: Any = None) -> Any:
    if isinstance(manifest, dict):
        return manifest.get(key, default)
    return getattr(manifest, key, default)


def robots_status(manifest: Any) -> str:
    if manifest is None:
        return "NOT_MEASURED"
    if _explicit(manifest, "robots_txt_status") or _get(manifest, "robots_txt_status") not in (None, "NOT_MEASURED"):
        return str(_get(manifest, "robots_txt_status") or "NOT_MEASURED")
    return "PRESENT" if _get(manifest, "robots_txt_found") else "MISSING"  # legacy manifests


def sitemap_status(manifest: Any) -> str:
    if manifest is None:
        return "NOT_MEASURED"
    if _explicit(manifest, "sitemap_status") or _get(manifest, "sitemap_status") not in (None, "NOT_MEASURED"):
        return str(_get(manifest, "sitemap_status") or "NOT_MEASURED")
    return "PRESENT" if (_get(manifest, "sitemap_found") or _get(manifest, "sitemap_urls")) else "MISSING"  # legacy


def confirmed_missing(status: str) -> bool:
    """True only when the site answered that the file does not exist. A failed fetch proves nothing."""
    return status == "MISSING"


def llms_status(manifest: Any) -> str:
    if manifest is None:
        return "NOT_MEASURED"
    st = str(_get(manifest, "llms_txt_status") or "NOT_MEASURED")
    if st != "NOT_MEASURED":
        return st
    # An explicitly recorded llms_txt_found is a measurement; an unset field is not.
    if _explicit(manifest, "llms_txt_found") and _get(manifest, "llms_txt_found") is not None:
        return "PRESENT" if _get(manifest, "llms_txt_found") else "MISSING"
    return "NOT_MEASURED"
