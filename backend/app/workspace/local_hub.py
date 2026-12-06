"""Local Search Hub reusing existing GBP & Citations authority snapshots.

Zero duplicate Google Business Profile OAuth/collectors: reads snapshots already
stored by ``app.connectors.authority.providers.{gbp,citations}`` via
``app.connectors.authority.service.get_service().store``.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.workspace.measurement import MeasurementStatus


def get_local_overview(org_id: str, project: Dict[str, Any]) -> Dict[str, Any]:
    """Assemble GBP performance + NAP directory consistency from existing authority store."""
    from app.connectors.authority.service import get_service
    from app.research import local_geogrid

    domain = project["primary_domain"]
    store = get_service().store

    gbp_snap = None
    cit_snap = None
    try:
        gbp_snap = store.latest_snapshot(org_id, "google_business_profile", domain, 28)
    except Exception:
        gbp_snap = None
    try:
        cit_snap = store.latest_snapshot(org_id, "citations", domain, 28)
    except Exception:
        cit_snap = None

    gbp_records = store.records_for_snapshot(gbp_snap["snapshot_id"]) if gbp_snap else []
    cit_records = store.records_for_snapshot(cit_snap["snapshot_id"]) if cit_snap else []

    gbp_metrics: Dict[str, Any] = {}
    for rec in gbp_records:
        name = getattr(rec, "metric_name", None) or (rec.get("metric_name") if isinstance(rec, dict) else None)
        val = getattr(rec, "value", None) or (rec.get("value") if isinstance(rec, dict) else None)
        if name:
            gbp_metrics[str(name)] = val

    listings: List[Dict[str, Any]] = []
    for rec in cit_records[:50]:
        if isinstance(rec, dict):
            listings.append(rec)
        else:
            listings.append({
                "metric_name": getattr(rec, "metric_name", None),
                "dimension": getattr(rec, "dimension_value", None),
                "value": getattr(rec, "value", None),
                "metadata": getattr(rec, "metadata", None),
            })

    return {
        "project_id": project["project_id"],
        "domain": domain,
        "gbp": {
            "status": MeasurementStatus.MEASURED.value if gbp_snap else MeasurementStatus.NOT_CONNECTED.value,
            "reason": None if gbp_snap else "Connect Google Business Profile in Integrations to inspect local search & Maps performance.",
            "observed_at": gbp_snap.get("collected_at") if gbp_snap else None,
            "metrics": gbp_metrics,
        },
        "listings": {
            "status": MeasurementStatus.MEASURED.value if cit_snap else MeasurementStatus.NOT_CONNECTED.value,
            "reason": None if cit_snap else "Connect Business Directories / DataForSEO Business Listings to audit NAP consistency.",
            "count": len(listings),
            "items": listings,
        },
        "geogrids": local_geogrid.list_geogrids(org_id, project["project_id"], limit=10),
    }
