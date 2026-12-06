"""Experiment readouts measured from first-party SDK events."""
from __future__ import annotations

import uuid

from app.analytics.conversion_attribution import ConversionAttributionEngine
from app.analytics.ai_referral_engine import AiReferralEngine
from app.cro import first_party_readout


def _expose(db, org, visitor, arm, exp_id, ts="2026-12-01T10:00:00+00:00"):
    ConversionAttributionEngine.ingest_event(org_id=org, domain="shop.com", db_path=db, payload={
        "event_id": uuid.uuid4().hex, "visitor_id": visitor, "session_id": visitor, "event_name": "experiment_exposure",
        "event_ts_utc": ts, "metadata": {"experiment_id": exp_id, "variant": arm}})


def _convert(db, org, visitor, ts="2026-12-01T11:00:00+00:00"):
    AiReferralEngine.record_conversion_and_attribute(org_id=org, domain="shop.com", db_path=db, event_id=uuid.uuid4().hex,
                                                     visitor_id=visitor, session_id=visitor, event_name="purchase",
                                                     event_ts_utc=ts)


def test_counts_first_arm_excludes_contaminated_and_pre_exposure_conversions(tmp_path):
    db = str(tmp_path / "ent.db")
    org, exp = "org_x", "cro_abc"
    for i in range(4):
        _expose(db, org, f"c{i}", "control", exp)
    for i in range(3):
        _expose(db, org, f"v{i}", "variant", exp)
    _convert(db, org, "c0")
    _convert(db, org, "v0")
    _convert(db, org, "v1")
    _convert(db, org, "c1", ts="2026-11-30T00:00:00+00:00")  # before exposure: not counted
    _expose(db, org, "both", "control", exp)
    _expose(db, org, "both", "variant", exp)
    _expose(db, "org_other", "c9", "control", exp)  # another tenant
    _expose(db, org, "z", "control", "cro_other")  # another experiment

    out = first_party_readout.measure(org, exp, db_path=db)
    assert out["control"] == {"visitors": 4, "conversions": 1}
    assert out["variant"] == {"visitors": 3, "conversions": 2}
    assert out["excluded_both_arms"] == 1 and out["has_data"] is True


def test_no_exposures_has_no_data(tmp_path):
    out = first_party_readout.measure("org_y", "cro_none", db_path=str(tmp_path / "e.db"))
    assert out["has_data"] is False and out["control"]["visitors"] == 0
