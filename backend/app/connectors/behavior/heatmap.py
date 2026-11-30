"""
Render a click heatmap over Dristik's own full-page capture.

Input points are real visitor clicks (PostHog Heatmaps API): relative x (0-1 of the
viewport width), absolute page y in CSS px, click count, and whether the clicked
element was position:fixed. Only desktop clicks are drawn on the desktop capture;
layouts differ between devices, so mixing them would place clicks on the wrong
elements.
"""
from __future__ import annotations

import io
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image, ImageEnhance

OUT_WIDTH = 900


def _gaussian_kernel(sigma: float) -> np.ndarray:
    radius = max(1, int(3 * sigma))
    x = np.arange(-radius, radius + 1, dtype=np.float32)
    k = np.exp(-(x ** 2) / (2 * sigma * sigma))
    return k / k.sum()


def _blur(grid: np.ndarray, sigma: float) -> np.ndarray:
    k = _gaussian_kernel(sigma)
    tmp = np.apply_along_axis(lambda r: np.convolve(r, k, mode="same"), 1, grid)
    return np.apply_along_axis(lambda c: np.convolve(c, k, mode="same"), 0, tmp)


def _colorize(norm: np.ndarray) -> np.ndarray:
    """Map 0..1 intensity to RGBA: transparent -> blue -> green -> yellow -> red."""
    stops = np.array([0.0, 0.25, 0.5, 0.75, 1.0])
    colors = np.array([
        [37, 99, 235],
        [6, 182, 212],
        [34, 197, 94],
        [250, 204, 21],
        [220, 38, 38],
    ], dtype=np.float32)
    rgb = np.stack([np.interp(norm, stops, colors[:, i]) for i in range(3)], axis=-1)
    alpha = np.clip((norm - 0.04) / 0.96, 0, 1) ** 0.6 * 0.72 * 255
    alpha[norm < 0.04] = 0
    return np.dstack([rgb, alpha]).astype(np.uint8)


def render_click_heatmap(
    screenshot_path: str,
    points: List[Dict[str, Any]],
    *,
    capture_width: int,
    max_height_px: Optional[int] = None,
    out_format: str = "PNG",
) -> Optional[bytes]:
    """Draw click density over the screenshot. Returns encoded image bytes, or None."""
    if not points:
        return None
    try:
        shot = Image.open(screenshot_path).convert("RGB")
    except Exception:
        return None
    w0, h0 = shot.size
    css_to_img = w0 / float(capture_width or w0)

    deepest = max((p["y"] for p in points if not p.get("fixed")), default=0)
    crop_h = int(min(h0, (deepest + 400) * css_to_img))
    if max_height_px:
        crop_h = min(crop_h, int(max_height_px * css_to_img))
    crop_h = max(crop_h, min(h0, int(900 * css_to_img)))
    shot = shot.crop((0, 0, w0, crop_h))

    scale = OUT_WIDTH / float(w0)
    out_h = max(1, int(crop_h * scale))
    base = shot.resize((OUT_WIDTH, out_h))
    base = ImageEnhance.Brightness(ImageEnhance.Color(base).enhance(0.35)).enhance(0.92)

    cell = 3  # density grid resolution in output px
    gw, gh = OUT_WIDTH // cell + 1, out_h // cell + 1
    grid = np.zeros((gh, gw), dtype=np.float32)
    for p in points:
        x_css = p["x"] * capture_width
        y_css = p["y"]
        gx = int(x_css * css_to_img * scale / cell)
        gy = int(y_css * css_to_img * scale / cell)
        if 0 <= gx < gw and 0 <= gy < gh:
            grid[gy, gx] += float(p["n"])
    if grid.max() <= 0:
        return None
    dens = _blur(grid, sigma=6.0)
    norm = np.sqrt(dens / dens.max())
    overlay = Image.fromarray(_colorize(norm), "RGBA").resize((OUT_WIDTH, out_h), Image.BILINEAR)
    composed = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")

    buf = io.BytesIO()
    if out_format.upper() == "JPEG":
        composed.save(buf, format="JPEG", quality=78, optimize=True)
    else:
        composed.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def find_capture_for_url(analysis_id: str, url: str) -> Optional[Dict[str, Any]]:
    """Locate Dristik's desktop full-page capture for an audited URL."""
    import json
    from pathlib import Path

    from app.connectors.behavior.service import norm_url
    from app.core.config import data_path

    root = Path(data_path("runs", analysis_id, "visuals"))
    if not root.is_dir():
        return None
    want = norm_url(url)
    best = None
    for mf in root.glob("*/captures/*/manifest.json"):
        try:
            m = json.loads(mf.read_text())
        except (OSError, ValueError):
            continue
        if norm_url(m.get("url") or m.get("normalized_url") or "") != want:
            continue
        if m.get("capture_status") != "completed" or not m.get("full_page_path"):
            continue
        if best is None or str(m.get("captured_at", "")) > str(best.get("captured_at", "")):
            best = m
    return best
