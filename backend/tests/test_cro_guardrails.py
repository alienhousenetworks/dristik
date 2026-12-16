"""Guardrails are computed from first-party events; a measured breach blocks rollout and cannot be overridden."""
import json
import random
import uuid

from app.cro import guardrails
from app.cro.experiment_orchestrator import CROExperimentOrchestrator


def _visitors(n, revenue=0.0, rev_share=0.0, err=0.0, seed=1):
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        buys = rnd.random() < rev_share
        out.append({"revenue": revenue * (0.5 + rnd.random()) if buys else 0.0, "submit_error": i < round(n * err),
                    "frustrated": False, "converted": buys, "refunded": False})
    return out


def test_significant_revenue_drop_is_a_breach():
    res = guardrails.evaluate({"control": _visitors(3000, 100, 0.05, seed=1), "variant": _visitors(3000, 60, 0.05, seed=2)})
    assert res["metrics"]["revenue_per_visitor"]["status"] == "BREACHED"
    assert res["any_breached"] and "revenue_per_visitor" in res["breached"]


def test_form_errors_rising_is_a_breach_but_noise_is_not():
    res = guardrails.evaluate({"control": _visitors(3000, err=0.01, seed=3), "variant": _visitors(3000, err=0.04, seed=4)})
    assert res["metrics"]["submit_error_rate"]["status"] == "BREACHED"
    same = guardrails.evaluate({"control": _visitors(3000, err=0.02, seed=5), "variant": _visitors(3000, err=0.02, seed=6)})
    assert same["metrics"]["submit_error_rate"]["status"] in ("OK", "WATCH")
    assert not same["any_breached"]


def test_too_little_data_is_not_measured_not_ok():
    res = guardrails.evaluate({"control": _visitors(50, err=0.5), "variant": _visitors(50, err=0.9)})
    assert all(m["status"] == "NOT_MEASURED" for m in res["metrics"].values())
    assert res["measured"] == [] and not res["any_breached"]
    assert guardrails.as_deltas(res) == {}


def test_compute_reads_exposure_errors_and_revenue_after_exposure(tmp_path):
    from app.db.enterprise_intelligence_schema import connect_enterprise_db

    db = str(tmp_path / "e.db")
    conn = connect_enterprise_db(db)
    ts, later = "2026-12-01T10:00:00Z", "2026-12-01T10:05:00Z"

    def ev(visitor, name, status=None, meta=None, at=ts):
        conn.execute(
            "INSERT INTO analytics_events (event_id, org_id, domain, visitor_id, session_id, event_name, page_url, "
            "backend_submit_status, metadata_json, event_ts_utc, ingested_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (uuid.uuid4().hex, "o", "d", visitor, "s", name, "/", status, json.dumps(meta or {}), at, at))

    for i in range(600):
        arm = "control" if i % 2 == 0 else "variant"
        vid = f"v{i}"
        ev(vid, "experiment_exposure", meta={"experiment_id": "e1", "variant": arm})
        fails = (arm == "variant" and i % 10 == 1) or (arm == "control" and i % 100 == 0)
        ev(vid, "form_submit", status=500 if fails else 200, at=later)
    conn.commit()
    conn.close()
    res = guardrails.compute("o", "e1", db_path=db)
    assert res["visitors"] == {"control": 300, "variant": 300}
    assert res["metrics"]["submit_error_rate"]["status"] == "BREACHED"
    assert res["metrics"]["revenue_per_visitor"]["status"] == "NOT_MEASURED"


def test_measured_breach_stops_the_test_and_blocks_rollout(tmp_path):
    orch = CROExperimentOrchestrator(str(tmp_path / "x.db"))
    exp = orch.create_experiment(analysis_id="a", org_id="o", name="CTA", hypothesis="h", target_url="https://a.com/")
    breach = guardrails.evaluate({"control": _visitors(3000, err=0.01, seed=3), "variant": _visitors(3000, err=0.04, seed=4)})
    out = orch.evaluate_readout(exp["exp_id"], control_visitors=40000, control_conversions=1200, variant_visitors=40000,
                                variant_conversions=1500, source="first_party_sdk", guardrails=breach)
    assert out["status"] == "STOPPED_GUARDRAIL" and "submit_error_rate" in out["readout"]["verdict"]

    exp2 = orch.create_experiment(analysis_id="a", org_id="o", name="CTA2", hypothesis="h", target_url="https://a.com/")
    orch.evaluate_readout(exp2["exp_id"], control_visitors=40000, control_conversions=1200, variant_visitors=40000,
                          variant_conversions=1500, source="first_party_sdk", guardrails=breach | {"any_breached": False})
    # Even if the status were a winner, a breach stored in the readout blocks rollout and the approver cannot override it.
    import sqlite3
    with sqlite3.connect(str(tmp_path / "x.db")) as db:
        readout = json.loads(db.execute("SELECT readout_json FROM cro_experiment_runs WHERE exp_id=?", (exp2["exp_id"],)).fetchone()[0])
        readout["guardrails"]["any_breached"] = True
        db.execute("UPDATE cro_experiment_runs SET readout_json=? WHERE exp_id=?", (json.dumps(readout), exp2["exp_id"]))
    res = orch.promote_winner_to_patch(exp2["exp_id"], approver_email="h@x.com", rollback_plan="Turn the flag off.",
                                       guardrail_breached=False, acknowledge_unmeasured_guardrails=True,
                                       patch_store=type("S", (), {"upsert_patch": lambda *a, **k: None})())
    assert res["code"] == "GUARDRAIL_BREACHED" and "cannot override" in res["message"]
