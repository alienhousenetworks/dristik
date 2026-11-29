"""
Visual Snapshot Store — Versioned Playwright Screenshot & Section Crop Storage.

Persists immutable, capture-versioned visual evidence under:
    data/runs/{analysis_id}/visuals/{page_hash}/captures/{capture_id}/
        full.webp
        viewport.webp
        sections/{section_id}.webp
        manifest.json
        dom/{dom_snapshot_id}.json

Uses Pillow to crop section previews from a single full-page capture using
explicit CSS-pixel to screenshot-pixel scaling (never assuming 1:1).
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from app.core.config import data_path, settings

logger = logging.getLogger("dristik.visual_snapshots")

_PAGE_HASH_RE = re.compile(r"^[a-f0-9]{12}$")
_CAPTURE_ID_RE = re.compile(r"^cap_[a-f0-9]{10,16}$")
_SAFE_SEGMENT_RE = re.compile(r"^[a-zA-Z0-9_.-]+$")
_ALLOWED_ASSET_EXTS = {".webp", ".png", ".jpg", ".jpeg", ".json"}


def normalize_visual_url(url: str) -> str:
    """Canonical URL key used to pair pages, captures, and findings."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parts = urlsplit(raw)
    scheme = (parts.scheme or "https").lower()
    netloc = (parts.netloc or "").lower()
    path = parts.path or "/"
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def page_url_hash(url: str) -> str:
    """Stable 12-character hex identifier for a normalized page URL."""
    norm = normalize_visual_url(url)
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12]


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sanitize_section_id(section_id: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", str(section_id or "sec"))
    return (cleaned[:64] or "sec").strip("_") or "sec"


def build_asset_url(analysis_id: str, page_hash: str, capture_id: str, asset_rel_path: str) -> str:
    clean_rel = asset_rel_path.lstrip("/")
    return f"/api/v1/analyses/{analysis_id}/visuals/{page_hash}/{capture_id}/assets/{clean_rel}"


def _open_pillow_image(image_bytes: bytes):
    from PIL import Image

    img = Image.open(io.BytesIO(image_bytes))
    img.load()
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGB")
    return img


def _encode_webp(img, quality: int = 80) -> bytes:
    buf = io.BytesIO()
    save_img = img.convert("RGB") if img.mode == "RGBA" else img
    save_img.save(buf, format="WEBP", quality=quality, method=4)
    return buf.getvalue()


def _clamp_crop_box(
    *,
    x: float,
    y: float,
    width: float,
    height: float,
    doc_width: float,
    doc_height: float,
    img_width: int,
    img_height: int,
    padding_px: int = 16,
) -> Optional[Tuple[int, int, int, int]]:
    """Map CSS-pixel bbox into clamped pixel coordinates on the actual screenshot."""
    if img_width <= 0 or img_height <= 0 or width <= 1 or height <= 1:
        return None
    scale_x = (img_width / doc_width) if doc_width > 0 else 1.0
    scale_y = (img_height / doc_height) if doc_height > 0 else 1.0
    # Guard against extreme scaling distortion if full-page capture was height-clamped
    if scale_y > scale_x * 1.5 or scale_y < scale_x * 0.5:
        scale_y = scale_x

    left = max(0, int(round(x * scale_x)) - padding_px)
    top = max(0, int(round(y * scale_y)) - padding_px)
    right = min(img_width, int(round((x + width) * scale_x)) + padding_px)
    bottom = min(img_height, int(round((y + height) * scale_y)) + padding_px)

    if right - left < 8 or bottom - top < 8:
        return None
    return (left, top, right, bottom)


class VisualSnapshotStore:
    """Manages immutable, capture-versioned visual artifacts for an audit run."""

    def __init__(self, analysis_id: str, storage_root: Optional[Path] = None):
        self.analysis_id = str(analysis_id)
        self.storage_root = Path(storage_root) if storage_root else Path(data_path("runs", self.analysis_id, "visuals"))

    def _capture_dir(self, page_hash: str, capture_id: str) -> Path:
        return self.storage_root / page_hash / "captures" / capture_id

    def save_page_capture(
        self,
        *,
        url: str,
        full_image_bytes: Optional[bytes] = None,
        viewport_image_bytes: Optional[bytes] = None,
        viewport_width: int = 1440,
        viewport_height: int = 900,
        document_width: int = 1440,
        document_height: int = 900,
        section_boxes: Optional[List[Dict[str, Any]]] = None,
        dom_boxes: Optional[List[Dict[str, Any]]] = None,
        visual_elements: Optional[List[Dict[str, Any]]] = None,
        capture_id: Optional[str] = None,
        capture_status: str = "completed",
        capture_error: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Validate, optimize, crop sections, and persist an immutable page visual capture."""
        p_hash = page_url_hash(url)
        cap_id = capture_id or f"cap_{uuid4().hex[:12]}"
        dom_snap_id = f"dom_{uuid4().hex[:10]}"
        captured_at = datetime.now(timezone.utc).isoformat()
        quality = int(getattr(settings, "VISUAL_CAPTURE_IMAGE_QUALITY", 80) or 80)
        max_bytes = int(getattr(settings, "VISUAL_MAX_IMAGE_BYTES", 8 * 1024 * 1024) or 8 * 1024 * 1024)
        max_sec_width = int(getattr(settings, "VISUAL_CAPTURE_SECTION_MAX_WIDTH", 960) or 960)
        padding_px = int(getattr(settings, "VISUAL_CAPTURE_SECTION_PADDING_PX", 16) or 16)
        make_sections = bool(getattr(settings, "VISUAL_CAPTURE_SECTION_PREVIEWS", True))

        cap_dir = self._capture_dir(p_hash, cap_id)
        sections_dir = cap_dir / "sections"
        dom_dir = cap_dir / "dom"
        sections_dir.mkdir(parents=True, exist_ok=True)
        dom_dir.mkdir(parents=True, exist_ok=True)

        full_img = None
        img_width = viewport_width
        img_height = viewport_height
        asset_hashes: Dict[str, str] = {}
        full_url: Optional[str] = None
        full_path: Optional[str] = None
        viewport_url: Optional[str] = None
        viewport_path: Optional[str] = None

        if full_image_bytes:
            if len(full_image_bytes) > max_bytes * 2:
                logger.warning("Full-page screenshot for %s exceeded raw byte guard (%d bytes)", url, len(full_image_bytes))
            try:
                full_img = _open_pillow_image(full_image_bytes)
                img_width, img_height = full_img.size
                full_webp = _encode_webp(full_img, quality=quality)
                if len(full_webp) <= max_bytes:
                    fp = cap_dir / "full.webp"
                    fp.write_bytes(full_webp)
                    full_path = str(fp)
                    full_url = build_asset_url(self.analysis_id, p_hash, cap_id, "full.webp")
                    asset_hashes["full.webp"] = _sha256_bytes(full_webp)
                else:
                    capture_status = "partial"
                    capture_error = f"full_screenshot_exceeded_max_bytes:{len(full_webp)}"
            except Exception as exc:
                logger.warning("Failed decoding full screenshot for %s: %s", url, exc)
                capture_status = "failed"
                capture_error = f"full_image_decode_failed:{exc}"

        # Viewport capture: use explicit viewport bytes if provided, else crop top of full_img
        vp_img = None
        if viewport_image_bytes:
            try:
                vp_img = _open_pillow_image(viewport_image_bytes)
            except Exception as exc:
                logger.warning("Failed decoding viewport screenshot for %s: %s", url, exc)
        elif full_img is not None:
            vp_box = _clamp_crop_box(
                x=0,
                y=0,
                width=float(viewport_width),
                height=float(viewport_height),
                doc_width=float(document_width or viewport_width),
                doc_height=float(document_height or viewport_height),
                img_width=img_width,
                img_height=img_height,
                padding_px=0,
            )
            if vp_box:
                vp_img = full_img.crop(vp_box)

        if vp_img is not None:
            try:
                vp_webp = _encode_webp(vp_img, quality=quality)
                vp_file = cap_dir / "viewport.webp"
                vp_file.write_bytes(vp_webp)
                viewport_path = str(vp_file)
                viewport_url = build_asset_url(self.analysis_id, p_hash, cap_id, "viewport.webp")
                asset_hashes["viewport.webp"] = _sha256_bytes(vp_webp)
            except Exception as exc:
                logger.warning("Failed saving viewport screenshot for %s: %s", url, exc)

        # Crop per-section previews from full_img
        section_records: List[Dict[str, Any]] = []
        if make_sections and full_img is not None and section_boxes:
            for item in section_boxes:
                sec_id = _sanitize_section_id(item.get("section_id") or "sec")
                bbox = item.get("bbox") or {}
                crop_box = _clamp_crop_box(
                    x=float(bbox.get("x", 0.0)),
                    y=float(bbox.get("y", 0.0)),
                    width=float(bbox.get("width", 0.0)),
                    height=float(bbox.get("height", 0.0)),
                    doc_width=float(document_width or viewport_width),
                    doc_height=float(document_height or viewport_height),
                    img_width=img_width,
                    img_height=img_height,
                    padding_px=padding_px,
                )
                if not crop_box:
                    continue
                try:
                    cropped = full_img.crop(crop_box)
                    if cropped.width > max_sec_width:
                        ratio = max_sec_width / float(cropped.width)
                        new_h = max(1, int(round(cropped.height * ratio)))
                        from PIL import Image
                        cropped = cropped.resize((max_sec_width, new_h), Image.Resampling.LANCZOS)
                    sec_bytes = _encode_webp(cropped, quality=quality)
                    rel_asset = f"sections/{sec_id}.webp"
                    sec_file = sections_dir / f"{sec_id}.webp"
                    sec_file.write_bytes(sec_bytes)
                    sec_url = build_asset_url(self.analysis_id, p_hash, cap_id, rel_asset)
                    asset_hashes[rel_asset] = _sha256_bytes(sec_bytes)
                    section_records.append(
                        {
                            "section_id": item.get("section_id") or sec_id,
                            "role": item.get("role") or item.get("section_role") or "body",
                            "heading": item.get("heading") or item.get("heading_text") or "",
                            "selector": item.get("selector"),
                            "bbox": {
                                **bbox,
                                "coordinate_space": "document_css_px",
                                "viewport_width": viewport_width,
                                "viewport_height": viewport_height,
                                "document_width": document_width,
                                "document_height": document_height,
                                "screenshot_width": img_width,
                                "screenshot_height": img_height,
                            },
                            "crop_box_px": list(crop_box),
                            "screenshot_url": sec_url,
                            "screenshot_path": str(sec_file),
                            "match_method": item.get("match_method"),
                            "match_confidence": item.get("match_confidence"),
                        }
                    )
                except Exception as exc:
                    logger.debug("Section crop failed for %s (%s): %s", sec_id, url, exc)

        # Persist DOM geometry snapshot
        dom_payload = {
            "dom_snapshot_id": dom_snap_id,
            "analysis_id": self.analysis_id,
            "page_hash": p_hash,
            "capture_id": cap_id,
            "url": url,
            "captured_at": captured_at,
            "viewport_width": viewport_width,
            "viewport_height": viewport_height,
            "document_width": document_width,
            "document_height": document_height,
            "screenshot_width": img_width,
            "screenshot_height": img_height,
            "dom_boxes": dom_boxes or [],
            "visual_elements": visual_elements or [],
        }
        dom_file = dom_dir / f"{dom_snap_id}.json"
        dom_bytes = json.dumps(dom_payload, indent=2).encode("utf-8")
        dom_file.write_bytes(dom_bytes)
        asset_hashes[f"dom/{dom_snap_id}.json"] = _sha256_bytes(dom_bytes)

        manifest = {
            "analysis_id": self.analysis_id,
            "page_hash": p_hash,
            "url": url,
            "normalized_url": normalize_visual_url(url),
            "capture_id": cap_id,
            "dom_snapshot_id": dom_snap_id,
            "captured_at": captured_at,
            "capture_status": capture_status if (full_url or viewport_url) else ("failed" if capture_error else "unavailable"),
            "capture_error": capture_error,
            "viewport_width": viewport_width,
            "viewport_height": viewport_height,
            "document_width": document_width,
            "document_height": document_height,
            "screenshot_width": img_width,
            "screenshot_height": img_height,
            "full_page_url": full_url,
            "full_page_path": full_path,
            "viewport_url": viewport_url,
            "viewport_path": viewport_path,
            "sections": section_records,
            "visual_elements": visual_elements or [],
            "asset_sha256": asset_hashes,
        }
        manifest_file = cap_dir / "manifest.json"
        manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return manifest

    def list_pages(self) -> List[Dict[str, Any]]:
        """Return latest capture manifest summary for every visually captured page in this audit."""
        if not self.storage_root.exists():
            return []
        pages: List[Dict[str, Any]] = []
        for page_dir in sorted(self.storage_root.iterdir()):
            if not page_dir.is_dir() or not _PAGE_HASH_RE.match(page_dir.name):
                continue
            captures = self.list_page_captures(page_dir.name)
            if captures:
                latest = captures[-1]
                pages.append(
                    {
                        "page_hash": page_dir.name,
                        "url": latest.get("url"),
                        "capture_id": latest.get("capture_id"),
                        "capture_count": len(captures),
                        "capture_status": latest.get("capture_status"),
                        "captured_at": latest.get("captured_at"),
                        "viewport_url": latest.get("viewport_url"),
                        "full_page_url": latest.get("full_page_url"),
                        "viewport_width": latest.get("viewport_width"),
                        "viewport_height": latest.get("viewport_height"),
                        "document_width": latest.get("document_width"),
                        "document_height": latest.get("document_height"),
                        "screenshot_width": latest.get("screenshot_width"),
                        "screenshot_height": latest.get("screenshot_height"),
                        "sections": [
                            {
                                "section_id": s.get("section_id"),
                                "role": s.get("role"),
                                "heading": s.get("heading"),
                                "selector": s.get("selector"),
                                "bbox": s.get("bbox"),
                                "screenshot_url": s.get("screenshot_url"),
                                "match_method": s.get("match_method"),
                                "match_confidence": s.get("match_confidence"),
                            }
                            for s in (latest.get("sections") or [])
                        ],
                    }
                )
        return pages

    def list_page_captures(self, page_hash: str) -> List[Dict[str, Any]]:
        if not _PAGE_HASH_RE.match(page_hash or ""):
            return []
        captures_dir = self.storage_root / page_hash / "captures"
        if not captures_dir.exists():
            return []
        manifests: List[Dict[str, Any]] = []
        for cap_dir in sorted(captures_dir.iterdir()):
            mfile = cap_dir / "manifest.json"
            if cap_dir.is_dir() and mfile.is_file():
                try:
                    manifests.append(json.loads(mfile.read_text(encoding="utf-8")))
                except Exception:
                    continue
        manifests.sort(key=lambda m: str(m.get("captured_at") or ""))
        return manifests

    def get_manifest(self, page_hash: str, capture_id: str) -> Optional[Dict[str, Any]]:
        if not _PAGE_HASH_RE.match(page_hash or "") or not _CAPTURE_ID_RE.match(capture_id or ""):
            return None
        mfile = self._capture_dir(page_hash, capture_id) / "manifest.json"
        if not mfile.is_file():
            return None
        try:
            return json.loads(mfile.read_text(encoding="utf-8"))
        except Exception:
            return None

    def resolve_asset_path(self, page_hash: str, capture_id: str, asset_rel_path: str) -> Optional[Path]:
        """Safely resolve a requested visual asset inside the authorized audit capture directory."""
        if not _PAGE_HASH_RE.match(page_hash or "") or not _CAPTURE_ID_RE.match(capture_id or ""):
            return None
        clean = (asset_rel_path or "").strip().lstrip("/")
        if not clean or ".." in clean or "\\" in clean:
            return None
        parts = [p for p in clean.split("/") if p]
        if not parts or len(parts) > 2:
            return None
        if not all(_SAFE_SEGMENT_RE.match(p) for p in parts):
            return None
        if Path(parts[-1]).suffix.lower() not in _ALLOWED_ASSET_EXTS:
            return None

        cap_root = self._capture_dir(page_hash, capture_id).resolve()
        candidate = (cap_root.joinpath(*parts)).resolve()
        try:
            candidate.relative_to(cap_root)
        except ValueError:
            return None
        if not candidate.is_file():
            return None
        return candidate
