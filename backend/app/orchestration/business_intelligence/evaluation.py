"""Part 12 evaluation metrics against a hand-labelled gold set.

A gold record (one per audited site) looks like::

    {"offerings": ["Acme Pro", "Acme Cloud"],
     "prices": [{"package_name": "Pro", "amount": "49", "currency": "$", "billing_unit": "per_user",
                 "billing_frequency": "monthly"}],
     "segments": [{"name": "Enterprises", "segment_type": "B2B"}],
     "seeded_conflicts": ["customer_model_mismatch"],
     "routing": {"agent_4_commercial": ["pg_..."]}}

``evaluate_run`` compares a canonical profile + validator report (+ optional routing plan and run log)
with it and returns the metrics named in Part 12.3.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence

from app.orchestration.business_intelligence.contracts import CanonicalBusinessProfile, ValidatorReport
from app.orchestration.business_intelligence.schemas import AGENT_2, AGENT_3, AGENT_4, iter_list, norm_enum
from app.orchestration.business_intelligence.validator import grounding_summary


def _n(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _amount(value: Any) -> str:
    try:
        v = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return ""
    return str(int(v)) if v == int(v) else f"{v:.2f}"


def precision_recall(predicted: Iterable[str], gold: Iterable[str]) -> Dict[str, Optional[float]]:
    p, g = {_n(x) for x in predicted if _n(x)}, {_n(x) for x in gold if _n(x)}
    tp = len(p & g)
    precision = tp / len(p) if p else None
    recall = tp / len(g) if g else None
    f1 = (2 * precision * recall / (precision + recall)) if precision and recall else (0.0 if p and g else None)
    return {"precision": precision, "recall": recall, "f1": f1, "true_positives": tp}


def price_accuracy(predicted: Sequence[Dict[str, Any]], gold: Sequence[Dict[str, Any]]) -> Optional[float]:
    """Exact match on package + amount + unit + frequency (Part 12.3)."""
    if not gold:
        return None

    def key(r: Dict[str, Any]) -> tuple:
        return (_n(r.get("package_name")), _amount(r.get("amount")), norm_enum(r.get("billing_unit")),
                norm_enum(r.get("billing_frequency")))

    pred = {key(r) for r in predicted}
    return sum(1 for g in gold if key(g) in pred) / len(gold)


def evaluate_run(canonical: CanonicalBusinessProfile, report: ValidatorReport, gold: Dict[str, Any], *,
                 routing: Optional[Dict[str, Any]] = None, run_log: Optional[List[Dict[str, Any]]] = None,
                 cost_usd: Optional[float] = None, latency_s: Optional[float] = None) -> Dict[str, Any]:
    a2 = report.corrected_outputs.get(AGENT_2) or {}
    a3 = report.corrected_outputs.get(AGENT_3) or {}
    a4 = report.corrected_outputs.get(AGENT_4) or {}
    offerings = [o.get("name") for o in canonical.canonical_offerings] or [o.get("name") for o in iter_list(a2, "offerings")]
    records = [r for r in (canonical.pricing_structure or {}).get("records") or [] if isinstance(r, dict)] or list(iter_list(a4, "pricing_records"))
    segments = canonical.canonical_customer_segments or list(iter_list(a3, "customer_segments"))

    seg_pred = {(_n(s.get("name")), norm_enum(s.get("segment_type"))) for s in segments}
    seg_gold = [(_n(s.get("name")), norm_enum(s.get("segment_type"))) for s in gold.get("segments") or []]
    seg_agreement = (sum(1 for s in seg_gold if s in seg_pred) / len(seg_gold)) if seg_gold else None

    seeded = set(gold.get("seeded_conflicts") or [])
    found = {c.conflict_type for c in report.conflicts}
    contradiction_recall = (len(seeded & found) / len(seeded)) if seeded else None

    routing_metrics: Dict[str, Any] = {}
    if routing and gold.get("routing"):
        for agent_key, gold_pages in gold["routing"].items():
            routed = set(((routing.get("semantic_routing_table") or {}).get(agent_key) or {}).get("page_ids") or [])
            routing_metrics[agent_key] = {
                "recall": len(routed & set(gold_pages)) / len(gold_pages) if gold_pages else None,
                "noise_ratio": len(routed - set(gold_pages)) / len(routed) if routed else None,
            }

    completeness = canonical.completeness_scores.get("overall")
    correct_parts = [x for x in (precision_recall(offerings, gold.get("offerings") or []).get("f1"),
                                 price_accuracy(records, gold.get("prices") or []), seg_agreement) if x is not None]
    correctness = sum(correct_parts) / len(correct_parts) if correct_parts else None

    return {
        "offerings": precision_recall(offerings, gold.get("offerings") or []),
        "price_accuracy": price_accuracy(records, gold.get("prices") or []),
        "segment_agreement": seg_agreement,
        "contradiction_recall": contradiction_recall,
        **grounding_summary(report),
        "routing": routing_metrics or report.routing_quality_report,
        "evidence_requests": report.routing_quality_report.get("total_evidence_requests"),
        "completeness_calibration": {"reported": completeness, "measured_correctness": correctness,
                                     "gap": (round(completeness - correctness, 3)
                                             if completeness is not None and correctness is not None else None)},
        "agent_calls": len(run_log or []),
        "cost_usd": cost_usd,
        "latency_s": latency_s,
    }


def aggregate(results: Sequence[Dict[str, Any]]) -> Dict[str, Optional[float]]:
    """Mean of each numeric top-level metric across a gold-set run."""
    keys = ("price_accuracy", "segment_agreement", "contradiction_recall", "grounding_pass_rate",
            "hallucinated_evidence_id_rate")
    out: Dict[str, Optional[float]] = {}
    for k in keys:
        vals = [r[k] for r in results if isinstance(r.get(k), (int, float))]
        out[k] = round(sum(vals) / len(vals), 3) if vals else None
    f1s = [r["offerings"]["f1"] for r in results if isinstance((r.get("offerings") or {}).get("f1"), (int, float))]
    out["offering_f1"] = round(sum(f1s) / len(f1s), 3) if f1s else None
    gaps = [abs(r["completeness_calibration"]["gap"]) for r in results
            if isinstance((r.get("completeness_calibration") or {}).get("gap"), (int, float))]
    out["completeness_calibration_error"] = round(sum(gaps) / len(gaps), 3) if gaps else None
    return out
