"""Local SEO Geo-Grid Map Rank Tracker (3x3, 5x5, 7x7).

Reuses the metered ``app.research.client.call`` DataForSEO gateway
(``/v3/serp/google/maps/live/advanced``) to execute coordinate-based local
searches and compute Share of Local Voice (SoLV).
"""
from __future__ import annotations

import json
import math
import sqlite3
from app.db.compat import connect as db_connect
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.research import client
from app.workspace.store import get_registry

ALLOWED_GRIDS = (3, 5, 7)


def generate_grid_points(center_lat: float, center_lng: float, grid_size: int = 3, radius_km: float = 5.0) -> List[Dict[str, Any]]:
    """Generate a symmetric N x N lat/lng coordinate grid centered on the business."""
    n = grid_size if grid_size in ALLOWED_GRIDS else 3
    half = n // 2
    step_km = (radius_km * 2.0) / max(n - 1, 1)
    deg_lat_per_km = 1.0 / 110.574
    deg_lng_per_km = 1.0 / (111.320 * max(math.cos(math.radians(center_lat)), 0.1))

    points: List[Dict[str, Any]] = []
    for row in range(n):
        for col in range(n):
            dy = (half - row) * step_km
            dx = (col - half) * step_km
            points.append({
                "row": row,
                "col": col,
                "lat": round(center_lat + dy * deg_lat_per_km, 6),
                "lng": round(center_lng + dx * deg_lng_per_km, 6),
            })
    return points


def _db() -> sqlite3.Connection:
    conn = db_connect(get_registry().db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS project_local_geogrids (
            grid_id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            keyword TEXT NOT NULL,
            business_name TEXT NOT NULL,
            center_lat REAL NOT NULL,
            center_lng REAL NOT NULL,
            grid_size INTEGER NOT NULL,
            radius_km REAL NOT NULL,
            solv_pct REAL,
            avg_rank REAL,
            cells_json TEXT NOT NULL,
            status TEXT NOT NULL,
            observed_at TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_local_geogrid ON project_local_geogrids(org_id, project_id, observed_at DESC)")
    return conn


def run_geogrid(
    org_id: str,
    project_id: str,
    *,
    keyword: str,
    business_name: str,
    center_lat: float,
    center_lng: float,
    grid_size: int = 3,
    radius_km: float = 5.0,
    language_code: str = "en",
    zoom: int = 14,
    timeout_seconds: float = 45.0,
) -> Dict[str, Any]:
    """Run localized Google Maps rank checks across an N x N coordinate grid."""
    kw = (keyword or "").strip()
    bname = (business_name or "").strip()
    if not kw or not bname:
        raise ValueError("keyword and business_name are required.")
    n = grid_size if grid_size in ALLOWED_GRIDS else 3
    points = generate_grid_points(center_lat, center_lng, n, radius_km)
    b_low = bname.lower()

    def _probe(pt: Dict[str, Any]) -> Dict[str, Any]:
        res = client.call(
            org_id,
            "/v3/serp/google/maps/live/advanced",
            [{
                "keyword": kw,
                "location_coordinate": f"{pt['lat']},{pt['lng']},{zoom}z",
                "language_code": language_code,
                "depth": 20,
            }],
            ttl=timedelta(hours=12),
        )
        if res["status"] != "ESTIMATED":
            return {**pt, "status": res["status"], "reason": res.get("reason"), "rank": None, "top_competitors": []}
        rank: Optional[int] = None
        top_comps: List[str] = []
        for item in client.first_items(res):
            title = str(item.get("title") or "").strip()
            r = item.get("rank_group") or item.get("rank_absolute")
            if title and len(top_comps) < 3:
                top_comps.append(title)
            if rank is None and b_low in title.lower() and isinstance(r, (int, float)):
                rank = int(r)
        return {**pt, "status": "MEASURED", "rank": rank, "in_local_pack": bool(rank and rank <= 3), "top_competitors": top_comps}

    deadline = time.monotonic() + max(timeout_seconds, 1.0)
    results_by_idx: Dict[int, Dict[str, Any]] = {}
    pool = ThreadPoolExecutor(max_workers=min(5, len(points)))
    try:
        future_to_idx = {pool.submit(_probe, pt): idx for idx, pt in enumerate(points)}
        remaining = max(0.0, deadline - time.monotonic())
        try:
            for fut in as_completed(future_to_idx, timeout=remaining):
                idx = future_to_idx[fut]
                pt = points[idx]
                try:
                    results_by_idx[idx] = fut.result(timeout=0)
                except Exception as exc:
                    results_by_idx[idx] = {
                        **pt,
                        "status": "TIMEOUT" if isinstance(exc, (TimeoutError, FuturesTimeoutError)) else "ERROR",
                        "reason": str(exc) or "Geo-grid probe failed.",
                        "rank": None,
                        "top_competitors": [],
                    }
        except (TimeoutError, FuturesTimeoutError):
            pass
        for fut, idx in future_to_idx.items():
            if idx not in results_by_idx:
                fut.cancel()
                results_by_idx[idx] = {
                    **points[idx],
                    "status": "TIMEOUT",
                    "reason": f"Geo-grid probe exceeded {int(timeout_seconds)}s overall deadline.",
                    "rank": None,
                    "top_competitors": [],
                }
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    cells = [results_by_idx[i] for i in range(len(points))]

    measured = [c for c in cells if c["status"] == "MEASURED"]
    if not measured:
        first_err = next((c for c in cells if c.get("status") != "MEASURED"), {})
        return {
            "keyword": kw,
            "business_name": bname,
            "grid_size": n,
            "radius_km": radius_km,
            "status": first_err.get("status", "NOT_CONNECTED"),
            "reason": first_err.get("reason") or "Connect DataForSEO to run Local Geo-Grid Map Rank tracking.",
            "solv_pct": None,
            "avg_rank": None,
            "cells": cells,
        }

    in_pack = sum(1 for c in measured if c.get("in_local_pack"))
    solv = round((in_pack / len(measured)) * 100.0, 1)
    ranked = [c["rank"] for c in measured if isinstance(c.get("rank"), int)]
    avg_rank = round(sum(ranked) / len(ranked), 1) if ranked else None

    gid = f"grid_{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc).isoformat()
    conn = _db()
    try:
        conn.execute(
            "INSERT INTO project_local_geogrids (grid_id, org_id, project_id, keyword, business_name, center_lat, center_lng, "
            "grid_size, radius_km, solv_pct, avg_rank, cells_json, status, observed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (gid, org_id, project_id, kw, bname, center_lat, center_lng, n, radius_km, solv, avg_rank, json.dumps(cells), "MEASURED", now),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "grid_id": gid,
        "keyword": kw,
        "business_name": bname,
        "center_lat": center_lat,
        "center_lng": center_lng,
        "grid_size": n,
        "radius_km": radius_km,
        "status": "MEASURED",
        "solv_pct": solv,
        "avg_rank": avg_rank,
        "observed_at": now,
        "cells": cells,
    }


def list_geogrids(org_id: str, project_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    conn = _db()
    try:
        rows = conn.execute(
            "SELECT * FROM project_local_geogrids WHERE org_id = ? AND project_id = ? ORDER BY observed_at DESC LIMIT ?",
            (org_id, project_id, limit),
        ).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        d["cells"] = json.loads(d.pop("cells_json") or "[]")
        out.append(d)
    return out
