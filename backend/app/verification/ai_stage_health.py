"""Did the AI stages of an audit actually run? A report is CERTIFIED only if they did.

Quality gates that check presence and format let a run whose AI work silently failed (provider
down, budget hit, agents returning nothing) be stamped CERTIFIED. This module looks at what ran
and returns the reasons the run must be downgraded to PARTIAL instead. Each reason is shown to
the customer, so it names the stage and the numbers.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

FALLBACK_NARRATIVE_MODES = ("deterministic_fallback", "budget_exhausted", "unavailable", "failed")

# An audit with at least this many executed agents that yields no claims did not really run AI.
MIN_AGENTS_FOR_CLAIM_CHECK = 10
# More than this share of executed agents unavailable/failed means a core stage did not run.
MAX_UNAVAILABLE_SHARE = 0.30
# Live AI visibility: more than this share of failed engine runs means the measurement failed.
MAX_FAILED_RUN_SHARE = 0.50
_PLACEHOLDER_REASONS = {"", "unavailable", "failed", "error", "none"}


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def assess(report: Any, coverage: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Return ``{"ok": bool, "reasons": [{"stage", "reason"}], "unexplained_unavailable": [...]}``."""
    reasons: List[Dict[str, str]] = []
    if coverage is None:
        gates = _get(report, "quality_gate_results") or {}
        coverage = _get(gates, "execution_coverage") or {}

    narr = str(_get(report, "narrative_mode", "") or "").strip().lower()
    if narr in FALLBACK_NARRATIVE_MODES:
        reasons.append({"stage": "AI Executive Narrative",
                        "reason": f"NOT GENERATED ({narr}): AI synthesis did not complete."})

    tel = _get(report, "telemetry")
    if bool(_get(tel, "budget_exceeded", False)):
        reasons.append({"stage": "AI budget", "reason": "The AI budget was exhausted during the run; later AI stages were skipped."})

    executed = _int(_get(coverage, "executed_agents"))
    claims = _int(_get(coverage, "claims_generated"))
    unavailable = _int(_get(coverage, "unavailable_agents")) + _int(_get(coverage, "failed_agents"))
    if executed >= MIN_AGENTS_FOR_CLAIM_CHECK and claims == 0:
        reasons.append({"stage": "Specialist agents",
                        "reason": f"{executed} specialist agents ran but produced no claims; the findings are rule-based only."})
    if executed and unavailable / executed > MAX_UNAVAILABLE_SHARE:
        reasons.append({"stage": "Specialist agents",
                        "reason": f"{unavailable} of {executed} specialist agents were unavailable or failed."})

    unexplained = sorted(
        aid for aid, why in (_get(coverage, "unavailable_reasons") or {}).items()
        if str(why or "").strip().lower() in _PLACEHOLDER_REASONS
    )

    review = _get(coverage, "review_ledger") or _get(report, "coverage_ledger") or {}
    cal = _get(review, "calibration") or {}
    if _int(_get(cal, "missed")):
        reasons.append({"stage": "AI review of findings",
                        "reason": f"The AI reviewer confirmed {_int(_get(cal, 'missed'))} planted false finding(s); "
                                  "its verdicts in those batches were discarded."})
    if str(_get(review, "ai_review_status", "") or "").lower() in ("unavailable", "uncalibrated") \
            and _int(_get(review, "deterministic_findings_total")):
        reasons.append({"stage": "AI review of findings",
                        "reason": "No rule-based finding was independently reviewed by AI."})

    sc = _get(report, "ai_visibility_scorecard")
    ok_runs, failed_runs = _int(_get(sc, "successful_runs")), _int(_get(sc, "failed_runs"))
    total = ok_runs + failed_runs
    if total and ok_runs == 0:
        reasons.append({"stage": "Live AI visibility",
                        "reason": f"All {failed_runs} live AI engine runs failed; AI visibility was not measured."})
    elif total and failed_runs / total > MAX_FAILED_RUN_SHARE:
        reasons.append({"stage": "Live AI visibility",
                        "reason": f"{failed_runs} of {total} live AI engine runs failed; visibility rates are unreliable."})

    return {"ok": not reasons, "reasons": reasons, "unexplained_unavailable": unexplained}
