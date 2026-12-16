"""
Learning from measured outcomes.

Every deployed fix gets a before/after verdict (outcome_measurement). This module turns those verdicts
into a track record per *fix type* (for example "meta description rewrite" or "FAQPage schema") per
organisation, and applies it to new patches:

* a fix type that has repeatedly made things worse loses confidence and is no longer auto-applied:
  a person must approve it, and the patch explains why;
* a fix type with a measured record of wins says so, so reviewers can approve with evidence.

Only significant, measured verdicts count. "No significant change" counts as a non-win, never as harm.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional

MIN_SAMPLES = 3          # verdicts needed before the record changes anything
HARM_RATE = 0.34         # share of DECLINED/MIXED at which auto-apply is withdrawn
CONFIDENCE_FLOOR = 0.3

_FINAL = ("IMPROVED", "DECLINED", "MIXED", "NO_SIGNIFICANT_CHANGE")


def fix_type(patch: Any) -> str:
    """A stable label for the kind of change a patch makes."""
    from app.remediation.seo_fields import seo_field_for

    def g(name: str) -> Any:
        return patch.get(name) if isinstance(patch, dict) else getattr(patch, name, None)

    meta = g("metadata_payload") or {}
    cat = getattr(g("category"), "value", g("category")) or "unknown"
    op = getattr(g("operation"), "value", g("operation")) or "change"
    detail = meta.get("schema_type") if isinstance(meta, dict) and meta.get("schema_type") else None
    if not detail:
        try:
            detail = seo_field_for(patch)
        except Exception:
            detail = None
    if not detail and isinstance(meta, dict) and meta.get("redirect_destination") is not None:
        detail = "redirect"
    return f"{cat}:{detail or op}".lower()


def track_record(jobs: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Per fix type: counts of measured verdicts, using each deployment's latest measured milestone."""
    latest: Dict[str, Dict[str, Any]] = {}
    for j in jobs:
        verdict = (j.get("result") or {}).get("overall_verdict")
        if j.get("status") != "COMPLETED" or verdict not in _FINAL or not j.get("fix_type"):
            continue
        prev = latest.get(j["deployment_id"])
        if prev is None or str(j.get("due_at")) > str(prev.get("due_at")):
            latest[j["deployment_id"]] = j
    out: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"measured": 0, "improved": 0, "declined": 0,
                                                          "mixed": 0, "no_change": 0})
    for j in latest.values():
        rec = out[j["fix_type"]]
        rec["measured"] += 1
        v = j["result"]["overall_verdict"]
        rec[{"IMPROVED": "improved", "DECLINED": "declined", "MIXED": "mixed"}.get(v, "no_change")] += 1
    for rec in out.values():
        n = rec["measured"]
        rec["win_rate"] = round(rec["improved"] / n, 2) if n else None
        rec["harm_rate"] = round((rec["declined"] + rec["mixed"]) / n, 2) if n else None
    return dict(out)


def apply_track_record(patches: List[Any], record: Dict[str, Dict[str, Any]]) -> List[Any]:
    """Adjust confidence and auto-apply eligibility from the organisation's own measured outcomes."""
    from app.domain.enums import PatchApprovalStatus, PatchRiskLevel

    for p in patches:
        rec = record.get(fix_type(p))
        if not rec or rec["measured"] < MIN_SAMPLES:
            continue
        meta = dict(getattr(p, "metadata_payload", None) or {})
        meta["track_record"] = rec
        n, harm, win = rec["measured"], rec["harm_rate"] or 0.0, rec["win_rate"] or 0.0
        if harm >= HARM_RATE:
            p.confidence = max(CONFIDENCE_FLOOR, round(float(p.confidence or 0) * (1 - harm), 2)) if p.confidence else p.confidence
            if p.risk_level == PatchRiskLevel.SAFE_AUTO:
                p.risk_level = PatchRiskLevel.HUMAN_APPROVAL
            if p.approval_status == PatchApprovalStatus.APPROVED:
                p.approval_status = PatchApprovalStatus.PENDING
            meta["learning_note"] = (f"On your site this kind of fix made results worse in {rec['declined'] + rec['mixed']} "
                                     f"of {n} measured deployments, so it now needs approval and a closer look.")
        elif win >= 0.5:
            meta["learning_note"] = f"On your site this kind of fix measurably improved results in {rec['improved']} of {n} deployments."
        p.metadata_payload = meta
    return patches


def record_for_org(org_id: str) -> Dict[str, Dict[str, Any]]:
    from app.monitoring.outcome_scheduler import outcome_scheduler

    return track_record(outcome_scheduler.list_all_jobs(org_id=org_id))


def learn(patches: List[Any], org_id: Optional[str]) -> List[Any]:
    """Best effort: never blocks patch generation."""
    if not org_id:
        return patches
    try:
        return apply_track_record(patches, record_for_org(org_id))
    except Exception:
        return patches
