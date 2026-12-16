"""
Experiment guardrails computed from first-party events, not reported by the user.

A variant can raise clicks on a button while losing money, breaking a form or frustrating visitors.
Rolling it out on the strength of the primary metric alone ships that damage to everyone. Before this
module, "a guardrail was breached" was a checkbox the approver ticked, or a percentage they typed in.

For every visitor counted in an arm (first exposure only, visitors in both arms excluded, exactly as
the primary readout), and only for events at or after that exposure:

  revenue_per_visitor   sum of conversion value (base currency); refunds subtract
  submit_error_rate     share of visitors with a form submission answered by HTTP >= 400
  frustration_rate      share of visitors with a rage click or a dead click
  refund_rate           share of converting visitors with a refund / chargeback event

A guardrail is BREACHED when the variant is worse by more than the tolerance AND the difference is
statistically significant (one-sided, p < 0.05 / 4: four guardrails are
tested together, so each gets a quarter of the false-alarm budget). Worse but not significant is WATCH; too little data is
NOT_MEASURED, which is reported as such and never as "no breach".
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

ARMS = ("control", "variant")
ALPHA = 0.05
N_METRICS = 4               # four guardrails are tested at once: Bonferroni keeps false stops at <= ALPHA overall
MIN_VISITORS = 200          # per arm, for any guardrail
MIN_EVENTS = 5              # per metric, both arms together
TOLERANCE_PCT = 5.0         # relative change tolerated before a significant change counts as harm
_REFUND = ("refund", "chargeback", "order_refunded", "return_processed")


def _phi(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def _rate_worse(n_c: int, x_c: int, n_v: int, x_v: int) -> float:
    """One-sided p that the variant's rate is higher (worse) than control's."""
    if n_c <= 0 or n_v <= 0:
        return 1.0
    pooled = (x_c + x_v) / (n_c + n_v)
    se = math.sqrt(max(1e-12, pooled * (1 - pooled) * (1 / n_c + 1 / n_v)))
    return 1.0 - _phi((x_v / n_v - x_c / n_c) / se)


def _mean_lower(c: List[float], v: List[float]) -> float:
    """One-sided Welch p that the variant's mean is lower than control's (normal approximation)."""
    n_c, n_v = len(c), len(v)
    if n_c < 2 or n_v < 2:
        return 1.0
    m_c, m_v = sum(c) / n_c, sum(v) / n_v
    var_c = sum((x - m_c) ** 2 for x in c) / (n_c - 1)
    var_v = sum((x - m_v) ** 2 for x in v) / (n_v - 1)
    se = math.sqrt(max(1e-12, var_c / n_c + var_v / n_v))
    return _phi((m_v - m_c) / se)


def _status(delta_pct: Optional[float], p_worse: float, enough: bool, higher_is_worse: bool) -> str:
    if not enough or delta_pct is None:
        return "NOT_MEASURED"
    harm = delta_pct >= TOLERANCE_PCT if higher_is_worse else delta_pct <= -TOLERANCE_PCT
    if harm and p_worse < ALPHA / N_METRICS:
        return "BREACHED"
    worse = delta_pct > 0 if higher_is_worse else delta_pct < 0
    return "WATCH" if worse and p_worse < 0.2 else "OK"


def _rel(c: float, v: float) -> Optional[float]:
    if c == 0:
        return None if v == 0 else (100.0 if v > 0 else -100.0)
    return round((v - c) / abs(c) * 100.0, 2)


def evaluate(per_visitor: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    """``per_visitor[arm]`` = one dict per visitor: revenue, submit_error, frustrated, converted, refunded."""
    c, v = per_visitor.get("control") or [], per_visitor.get("variant") or []
    n_c, n_v = len(c), len(v)
    big = n_c >= MIN_VISITORS and n_v >= MIN_VISITORS
    out: Dict[str, Dict[str, Any]] = {}

    rev_c, rev_v = [r["revenue"] for r in c], [r["revenue"] for r in v]
    has_rev = sum(1 for x in rev_c + rev_v if x) >= MIN_EVENTS
    rpv_c, rpv_v = (sum(rev_c) / n_c if n_c else 0.0), (sum(rev_v) / n_v if n_v else 0.0)
    d = _rel(rpv_c, rpv_v)
    p = _mean_lower(rev_c, rev_v) if has_rev else 1.0
    out["revenue_per_visitor"] = {"control": round(rpv_c, 4), "variant": round(rpv_v, 4), "delta_pct": d,
                                  "p_worse": round(p, 5), "status": _status(d, p, big and has_rev, higher_is_worse=False)}

    for key, field in (("submit_error_rate", "submit_error"), ("frustration_rate", "frustrated")):
        x_c, x_v = sum(1 for r in c if r[field]), sum(1 for r in v if r[field])
        r_c, r_v = (x_c / n_c if n_c else 0.0), (x_v / n_v if n_v else 0.0)
        d = _rel(r_c, r_v)
        p = _rate_worse(n_c, x_c, n_v, x_v)
        out[key] = {"control": round(r_c, 5), "variant": round(r_v, 5), "delta_pct": d, "p_worse": round(p, 5),
                    "status": _status(d, p, big and (x_c + x_v) >= MIN_EVENTS, higher_is_worse=True)}

    conv_c, conv_v = [r for r in c if r["converted"]], [r for r in v if r["converted"]]
    x_c, x_v = sum(1 for r in conv_c if r["refunded"]), sum(1 for r in conv_v if r["refunded"])
    r_c = x_c / len(conv_c) if conv_c else 0.0
    r_v = x_v / len(conv_v) if conv_v else 0.0
    d = _rel(r_c, r_v)
    p = _rate_worse(len(conv_c), x_c, len(conv_v), x_v)
    out["refund_rate"] = {"control": round(r_c, 5), "variant": round(r_v, 5), "delta_pct": d, "p_worse": round(p, 5),
                          "status": _status(d, p, len(conv_c) >= MIN_EVENTS and len(conv_v) >= MIN_EVENTS
                                            and (x_c + x_v) >= MIN_EVENTS, higher_is_worse=True)}

    breached = [k for k, g in out.items() if g["status"] == "BREACHED"]
    measured = [k for k, g in out.items() if g["status"] != "NOT_MEASURED"]
    return {
        "metrics": out,
        "breached": breached,
        "measured": measured,
        "any_breached": bool(breached),
        "source": "first_party_sdk",
        "rule": f"BREACHED = variant worse by >= {TOLERANCE_PCT:g}% and one-sided p < {ALPHA}/{N_METRICS}; "
                f"needs >= {MIN_VISITORS} visitors per arm.",
    }


def compute(org_id: str, exp_id: str, db_path: Optional[str] = None) -> Dict[str, Any]:
    """Guardrails for one experiment from ``analytics_events`` and ``conversion_events``."""
    from app.db.enterprise_intelligence_schema import connect_enterprise_db

    conn = connect_enterprise_db(db_path)
    try:
        rows = conn.execute(
            "SELECT visitor_id, lower(json_extract(metadata_json, '$.variant')) AS arm, MIN(event_ts_utc) AS first_ts "
            "FROM analytics_events WHERE org_id = ? AND event_name = 'experiment_exposure' "
            "AND json_extract(metadata_json, '$.experiment_id') = ? AND is_bot_or_internal = 0 "
            "GROUP BY visitor_id, arm", (org_id, exp_id)).fetchall()
        arms: Dict[str, Dict[str, str]] = {}
        for r in rows:
            if r["arm"] in ARMS:
                arms.setdefault(r["visitor_id"], {})[r["arm"]] = r["first_ts"]
        per_visitor: Dict[str, List[Dict[str, Any]]] = {a: [] for a in ARMS}
        for visitor, seen in arms.items():
            if len(seen) != 1:
                continue
            arm, ts = next(iter(seen.items()))
            behaviour = conn.execute(
                "SELECT MAX(CASE WHEN backend_submit_status >= 400 THEN 1 ELSE 0 END), "
                "MAX(CASE WHEN is_rage_click = 1 OR is_dead_click = 1 THEN 1 ELSE 0 END) "
                "FROM analytics_events WHERE org_id = ? AND visitor_id = ? AND event_ts_utc >= ? AND is_bot_or_internal = 0",
                (org_id, visitor, ts)).fetchone()
            money = conn.execute(
                "SELECT event_name, COALESCE(normalized_value_base, monetary_value, 0) AS v FROM conversion_events "
                "WHERE org_id = ? AND visitor_id = ? AND event_ts_utc >= ?", (org_id, visitor, ts)).fetchall()
            refunds = [m for m in money if any(k in str(m["event_name"]).lower() for k in _REFUND)]
            sales = [m for m in money if m not in refunds]
            per_visitor[arm].append({
                "revenue": float(sum(m["v"] or 0 for m in sales)) - float(sum(abs(m["v"] or 0) for m in refunds)),
                "submit_error": bool(behaviour and behaviour[0]),
                "frustrated": bool(behaviour and behaviour[1]),
                "converted": bool(sales),
                "refunded": bool(refunds),
            })
    finally:
        conn.close()
    result = evaluate(per_visitor)
    result["visitors"] = {a: len(per_visitor[a]) for a in ARMS}
    return result


def as_deltas(result: Dict[str, Any]) -> Dict[str, float]:
    """Signed deltas where negative means worse, for engines that take ``{name: delta_pct}``."""
    out = {}
    for key, g in (result.get("metrics") or {}).items():
        if g["status"] == "NOT_MEASURED" or g["delta_pct"] is None:
            continue
        worse_is_higher = key != "revenue_per_visitor"
        delta = -g["delta_pct"] if worse_is_higher else g["delta_pct"]
        # Only a significant change counts; a noisy -7% must not stop a test, a significant one must.
        out[key] = round(delta, 2) if g["status"] == "BREACHED" else max(round(delta, 2), -4.99)
    return out
