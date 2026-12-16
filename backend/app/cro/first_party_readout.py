"""Experiment readout measured from first-party SDK events.

The site reports exposure with
``DristikSDK.track('experiment_exposure', {metadata: {experiment_id: 'cro_…', variant: 'control'|'variant'}})``.
A visitor counts once, in the arm of the first exposure. Visitors seen in both arms are excluded
(their assignment is broken) and reported. A conversion counts when the same visitor recorded a
conversion event at or after their first exposure.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

ARMS = ("control", "variant")


def measure(org_id: str, exp_id: str, db_path: Optional[str] = None) -> Dict[str, Any]:
    from app.db.enterprise_intelligence_schema import connect_enterprise_db

    conn = connect_enterprise_db(db_path)
    try:
        rows = conn.execute(
            "SELECT visitor_id, lower(json_extract(metadata_json, '$.variant')) AS arm, MIN(event_ts_utc) AS first_ts "
            "FROM analytics_events WHERE org_id = ? AND event_name = 'experiment_exposure' "
            "AND json_extract(metadata_json, '$.experiment_id') = ? AND is_bot_or_internal = 0 "
            "GROUP BY visitor_id, arm", (org_id, exp_id)).fetchall()
        arms_by_visitor: Dict[str, Dict[str, str]] = {}
        for r in rows:
            if r["arm"] in ARMS:
                arms_by_visitor.setdefault(r["visitor_id"], {})[r["arm"]] = r["first_ts"]
        contaminated = [v for v, arms in arms_by_visitor.items() if len(arms) > 1]
        counts = {arm: {"visitors": 0, "conversions": 0} for arm in ARMS}
        for visitor, arms in arms_by_visitor.items():
            if len(arms) != 1:
                continue
            arm, first_ts = next(iter(arms.items()))
            counts[arm]["visitors"] += 1
            converted = conn.execute(
                "SELECT 1 FROM conversion_events WHERE org_id = ? AND visitor_id = ? AND event_ts_utc >= ? "
                "AND lower(event_name) NOT LIKE '%refund%' AND lower(event_name) NOT LIKE '%chargeback%' LIMIT 1",
                (org_id, visitor, first_ts)).fetchone()
            counts[arm]["conversions"] += int(bool(converted))
        last = conn.execute(
            "SELECT MAX(event_ts_utc) FROM analytics_events WHERE org_id = ? AND event_name = 'experiment_exposure' "
            "AND json_extract(metadata_json, '$.experiment_id') = ?", (org_id, exp_id)).fetchone()[0]
    finally:
        conn.close()
    return {"control": counts["control"], "variant": counts["variant"],
            "excluded_both_arms": len(contaminated), "last_exposure_at": last,
            "has_data": counts["control"]["visitors"] > 0 and counts["variant"]["visitors"] > 0}
