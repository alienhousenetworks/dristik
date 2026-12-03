"""Pure-Python deterministic inline SVG chart renderers for the 13-page Monthly SEO PDF."""
from __future__ import annotations

import html
import math
from typing import List, Optional, Sequence, Tuple

from app.reporting.monthly.monthly_models import AuditScorePoint, DailyPoint, MonthlyVisitsEventPoint


def render_line_chart_svg(
    primary: Sequence[DailyPoint],
    secondary: Sequence[DailyPoint] = (),
    tertiary_dashed: Sequence[DailyPoint] = (),
    width: int = 680,
    height: int = 165,
    primary_color: str = "#3b49df",
    secondary_color: str = "#cbd5e1",
    tertiary_color: str = "#9333ea",
) -> str:
    if not primary and not secondary:
        return '<div class="empty-chart">No daily time-series data available for this period.</div>'

    all_vals = [p.value for p in primary] + [p.value for p in secondary] + [p.value for p in tertiary_dashed]
    max_val = max(all_vals) if all_vals else 1.0
    if max_val <= 0:
        max_val = 1.0
    # Nice ceiling
    mag = 10 ** max(0, int(math.floor(math.log10(max_val))))
    y_max = math.ceil(max_val / mag) * mag

    pad_l, pad_r, pad_t, pad_b = 46, 14, 14, 26
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    n_pts = max(len(primary), len(secondary), len(tertiary_dashed), 2)

    def _polyline(pts: Sequence[DailyPoint], color: str, stroke_w: float, dash: str = "") -> str:
        if not pts:
            return ""
        coords = []
        for idx, pt in enumerate(pts):
            x = pad_l + (idx / max(1, n_pts - 1)) * plot_w
            y = pad_t + plot_h - (pt.value / y_max) * plot_h
            coords.append(f"{x:.1f},{y:.1f}")
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        return f'<polyline fill="none" stroke="{color}" stroke-width="{stroke_w}"{dash_attr} points="{" ".join(coords)}" />'

    grid_lines = []
    for i in range(5):
        frac = i / 4.0
        y = pad_t + plot_h - frac * plot_h
        val = int(round(y_max * frac))
        grid_lines.append(
            f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" stroke="#e2e8f0" stroke-width="1"/>'
            f'<text x="{pad_l - 8}" y="{y + 3:.1f}" text-anchor="end" font-size="9" fill="#64748b">{val:,}</text>'
        )

    x_labels = []
    ref_pts = primary or secondary
    if ref_pts:
        step = max(1, len(ref_pts) // 4)
        indices = sorted(set(list(range(0, len(ref_pts), step)) + [len(ref_pts) - 1]))
        for idx in indices:
            x = pad_l + (idx / max(1, n_pts - 1)) * plot_w
            lbl = html.escape(ref_pts[idx].date[-5:])
            x_labels.append(f'<text x="{x:.1f}" y="{height - 6}" text-anchor="middle" font-size="9" fill="#64748b">{lbl}</text>')

    return (
        f'<svg viewBox="0 0 {width} {height}" width="100%" height="{height}" xmlns="http://www.w3.org/2000/svg">'
        + "".join(grid_lines)
        + _polyline(tertiary_dashed, tertiary_color, 1.5, "4,4")
        + _polyline(secondary, secondary_color, 2.0)
        + _polyline(primary, primary_color, 2.5)
        + "".join(x_labels)
        + "</svg>"
    )


def render_bar_chart_svg(
    items: Sequence[Tuple[str, float, str]],
    width: int = 680,
    height: int = 155,
    show_values_top: bool = True,
) -> str:
    if not items:
        return '<div class="empty-chart">No data available.</div>'
    max_val = max((v for _, v, _ in items), default=1.0) or 1.0
    pad_l, pad_r, pad_t, pad_b = 30, 14, 20, 26
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    n = len(items)
    slot_w = plot_w / max(1, n)
    bar_w = max(6.0, min(64.0, slot_w * 0.65))

    bars = []
    for idx, (label, val, color) in enumerate(items):
        cx = pad_l + (idx + 0.5) * slot_w
        bh = (val / max_val) * plot_h if max_val > 0 else 0
        y = pad_t + plot_h - bh
        bars.append(
            f'<rect x="{cx - bar_w / 2:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{max(1.5, bh):.1f}" rx="3" fill="{color}" />'
        )
        if show_values_top and n <= 12:
            bars.append(
                f'<text x="{cx:.1f}" y="{y - 5:.1f}" text-anchor="middle" font-size="10" font-weight="600" fill="#0f172a">{int(round(val))}</text>'
            )
        if n <= 12 or idx % max(1, n // 5) == 0:
            bars.append(
                f'<text x="{cx:.1f}" y="{height - 6}" text-anchor="middle" font-size="9" fill="#64748b">{html.escape(label)}</text>'
            )

    baseline = f'<line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{width - pad_r}" y2="{pad_t + plot_h}" stroke="#e2e8f0" stroke-width="1"/>'
    return f'<svg viewBox="0 0 {width} {height}" width="100%" height="{height}" xmlns="http://www.w3.org/2000/svg">{baseline}{"".join(bars)}</svg>'


def render_visits_events_chart_svg(
    points: Sequence[MonthlyVisitsEventPoint],
    width: int = 680,
    height: int = 185,
) -> str:
    if not points:
        return '<div class="empty-chart">No historical monthly visits/key-events series available yet.</div>'
    max_v = max((p.visits for p in points), default=1) or 1
    pad_l, pad_r, pad_t, pad_b = 14, 14, 22, 50
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    n = len(points)
    slot_w = plot_w / max(1, n)
    bar_w = max(8.0, slot_w * 0.72)

    els = []
    for idx, pt in enumerate(points):
        cx = pad_l + (idx + 0.5) * slot_w
        bh = (pt.visits / max_v) * plot_h
        y = pad_t + plot_h - bh
        is_last = idx == n - 1
        fill = "#3b49df" if is_last else "#c7d2fe"
        els.append(f'<rect x="{cx - bar_w / 2:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{max(2.0, bh):.1f}" rx="2" fill="{fill}"/>')
        if is_last:
            els.append(f'<text x="{cx:.1f}" y="{y - 5:.1f}" text-anchor="middle" font-size="9" font-weight="700" fill="#0f172a">{pt.visits:,}</text>')
        dot_y = pad_t + plot_h + 18
        if pt.key_events > 0:
            els.append(f'<circle cx="{cx:.1f}" cy="{dot_y}" r="8" fill="#7c3aed"/>')
            els.append(f'<text x="{cx:.1f}" y="{dot_y + 3}" text-anchor="middle" font-size="8" font-weight="700" fill="#ffffff">{pt.key_events}</text>')
        else:
            els.append(f'<circle cx="{cx:.1f}" cy="{dot_y}" r="2.5" fill="#cbd5e1"/>')
        if idx % max(1, n // 6) == 0 or is_last:
            els.append(f'<text x="{cx:.1f}" y="{height - 6}" text-anchor="middle" font-size="8.5" fill="#64748b">{html.escape(pt.month_label)}</text>')

    return f'<svg viewBox="0 0 {width} {height}" width="100%" height="{height}" xmlns="http://www.w3.org/2000/svg">{"".join(els)}</svg>'


def render_donut_gauge_svg(score: Optional[float], size: int = 110) -> str:
    val = max(0.0, min(100.0, float(score))) if score is not None else 0.0
    r = 42
    circ = 2 * math.pi * r
    dash = (val / 100.0) * circ
    color = "#16a34a" if val >= 80 else ("#d97706" if val >= 50 else "#dc2626")
    label = f"{int(round(val))}" if score is not None else "—"
    return (
        f'<svg viewBox="0 0 {size} {size}" width="{size}" height="{size}" xmlns="http://www.w3.org/2000/svg">'
        f'<circle cx="{size/2}" cy="{size/2}" r="{r}" fill="none" stroke="#e2e8f0" stroke-width="10"/>'
        f'<circle cx="{size/2}" cy="{size/2}" r="{r}" fill="none" stroke="{color}" stroke-width="10" '
        f'stroke-dasharray="{dash:.1f} {circ:.1f}" stroke-linecap="round" transform="rotate(-90 {size/2} {size/2})"/>'
        f'<text x="{size/2}" y="{size/2 + 4}" text-anchor="middle" font-size="24" font-weight="800" fill="#0f172a">{label}</text>'
        f'<text x="{size/2}" y="{size/2 + 19}" text-anchor="middle" font-size="9" fill="#64748b">of 100</text>'
        f'</svg>'
    )


def render_audit_trend_svg(history: Sequence[AuditScorePoint], width: int = 340, height: int = 100) -> str:
    if not history:
        return ""
    pts = history[-7:]
    pad_l, pad_r, pad_t, pad_b = 26, 16, 18, 20
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    n = max(len(pts), 1)
    coords = []
    dots = []
    for idx, pt in enumerate(pts):
        x = pad_l + (idx / max(1, n - 1)) * plot_w if n > 1 else pad_l + plot_w / 2
        y = pad_t + plot_h - (max(0.0, min(100.0, pt.score)) / 100.0) * plot_h
        coords.append(f"{x:.1f},{y:.1f}")
        dots.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="#3b49df"/>'
            f'<text x="{x:.1f}" y="{y - 7:.1f}" text-anchor="middle" font-size="8.5" font-weight="600" fill="#0f172a">{int(round(pt.score))}</text>'
        )
    poly = f'<polyline fill="none" stroke="#818cf8" stroke-width="1.8" points="{" ".join(coords)}"/>' if len(pts) > 1 else ""
    first_lbl = html.escape(pts[0].date_label)
    last_lbl = html.escape(pts[-1].date_label)
    return (
        f'<svg viewBox="0 0 {width} {height}" width="100%" height="{height}" xmlns="http://www.w3.org/2000/svg">'
        f'<line x1="{pad_l}" y1="{pad_t}" x2="{width - pad_r}" y2="{pad_t}" stroke="#f1f5f9"/>'
        f'<line x1="{pad_l}" y1="{pad_t + plot_h/2}" x2="{width - pad_r}" y2="{pad_t + plot_h/2}" stroke="#f1f5f9"/>'
        f'<line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{width - pad_r}" y2="{pad_t + plot_h}" stroke="#e2e8f0"/>'
        f'<text x="20" y="{pad_t + 3}" text-anchor="end" font-size="8" fill="#94a3b8">100</text>'
        f'<text x="20" y="{pad_t + plot_h/2 + 3}" text-anchor="end" font-size="8" fill="#94a3b8">50</text>'
        f'<text x="20" y="{pad_t + plot_h + 3}" text-anchor="end" font-size="8" fill="#94a3b8">0</text>'
        f'{poly}{"".join(dots)}'
        f'<text x="{pad_l}" y="{height - 4}" text-anchor="start" font-size="8" fill="#64748b">{first_lbl}</text>'
        f'<text x="{width - pad_r}" y="{height - 4}" text-anchor="end" font-size="8" fill="#64748b">{last_lbl}</text>'
        f'</svg>'
    )
