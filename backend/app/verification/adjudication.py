"""Human adjudication queue and confidence calibration (Phase 3, blueprint §2.4).

Queue: findings a person should look at before they are relied on.
  * CONTRADICTED          a measurement disagrees with the claim (confirm the withholding)
  * REQUIRES_HUMAN_REVIEW contested by the critic
  * INCONCLUSIVE          evidence does not resolve
  * high-severity OBSERVED single-source CRITICAL/HIGH claims not independently verified

Decisions: CONFIRM marks the finding VERIFIED by ``human_review`` (an independent source).
REJECT marks it rejected, so it is withheld from every deliverable. Each decision is appended
to ``quality_gate_results["adjudications"]`` with reviewer, time and note, and is never
overwritten.

Calibration: per detecting agent, how often its adjudicated or claim-checked findings were
confirmed. This is the measured precision that should replace self-reported confidence.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from app.domain.canonical.states import EvidenceState, resolve_evidence_state

ADJ_KEY = "adjudications"
DECISIONS = ("CONFIRM", "REJECT")


def _g(o: Any, k: str, d: Any = None) -> Any:
    if o is None:
        return d
    if isinstance(o, dict):
        return o.get(k, d)
    return getattr(o, k, d)


def _sev(f: Any) -> str:
    v = _g(f, "severity", "")
    return str(getattr(v, "value", v) or "").upper()


def _known_ids(report: Any) -> Optional[set]:
    led = _g(report, "evidence_ledger")
    return {str(k) for k in led.keys()} if isinstance(led, dict) and led else None


@dataclass
class QueueItem:
    finding_id: str
    title: str
    severity: str
    evidence_state: str
    reason: str
    agent_id: str


def review_queue(report: Any) -> List[QueueItem]:
    known = _known_ids(report)
    decided = {a.get("finding_id") for a in ((_g(report, "quality_gate_results") or {}).get(ADJ_KEY) or [])}
    out: List[QueueItem] = []
    for f in _g(report, "findings") or []:
        fid = str(_g(f, "finding_id", "") or "")
        if not fid or fid in decided or _sev(f) in ("", "INFO"):
            continue
        st = resolve_evidence_state(f, known)
        reason = {
            EvidenceState.CONTRADICTED: "A measurement contradicts this claim; confirm it should stay withheld.",
            EvidenceState.REQUIRES_HUMAN_REVIEW: "Contested by the critic.",
            EvidenceState.INCONCLUSIVE: "Referenced evidence does not resolve in the ledger.",
        }.get(st)
        if reason is None and st == EvidenceState.OBSERVED and _sev(f) in ("CRITICAL", "HIGH"):
            reason = "High-severity claim from a single source; not independently verified."
        if reason:
            out.append(QueueItem(fid, str(_g(f, "title", "") or "")[:200], _sev(f), st.value, reason, str(_g(f, "agent_id", "") or "")))
    rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    out.sort(key=lambda q: (rank.get(q.severity, 9), q.finding_id))
    return out


def _set(f: Any, key: str, value: Any) -> None:
    if isinstance(f, dict):
        f[key] = value
    else:
        try:
            setattr(f, key, value)
        except Exception:
            object.__setattr__(f, key, value)


def record_decision(report: Any, finding_id: str, decision: str, *, reviewer: str, note: str) -> Dict[str, Any]:
    from app.domain.enums import VerificationStatus

    decision = decision.upper()
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}")
    target = next((f for f in (_g(report, "findings") or []) if str(_g(f, "finding_id", "")) == finding_id), None)
    if target is None:
        raise KeyError(finding_id)
    before = resolve_evidence_state(target, _known_ids(report)).value
    if decision == "CONFIRM":
        _set(target, "verification_status", VerificationStatus.VERIFIED if not isinstance(target, dict) else "verified")
        _set(target, "verified_by", "human_review")
    else:
        _set(target, "verification_status", VerificationStatus.REJECTED if not isinstance(target, dict) else "rejected")
    prior = str(_g(target, "verification_notes") or "")
    _set(target, "verification_notes", f"[Human review: {decision}] {note.strip()} {prior}".strip())
    entry = {
        "finding_id": finding_id,
        "decision": decision,
        "reviewer": reviewer,
        "note": note.strip(),
        "agent_id": str(_g(target, "agent_id", "") or ""),
        "state_before": before,
        "decided_at": datetime.now(timezone.utc).isoformat(),
    }
    qgr = dict(_g(report, "quality_gate_results") or {})
    qgr[ADJ_KEY] = list(qgr.get(ADJ_KEY) or []) + [entry]
    if isinstance(report, dict):
        report["quality_gate_results"] = qgr
    else:
        report.quality_gate_results = qgr
    return entry


def calibration(reports: Iterable[Any]) -> Dict[str, Dict[str, Any]]:
    """Measured precision per agent from human decisions and deterministic claim checks."""
    stats: Dict[str, Dict[str, int]] = {}

    def bump(agent: str, ok: bool) -> None:
        s = stats.setdefault(agent or "unknown", {"confirmed": 0, "rejected": 0})
        s["confirmed" if ok else "rejected"] += 1

    for rep in reports:
        qgr = _g(rep, "quality_gate_results") or {}
        for a in qgr.get(ADJ_KEY) or []:
            bump(a.get("agent_id", ""), a.get("decision") == "CONFIRM")
        cc = qgr.get("claim_inventory_check") or {}
        if cc:
            by_id = {str(_g(f, "finding_id", "")): str(_g(f, "agent_id", "") or "") for f in (_g(rep, "findings") or [])}
            for c in cc.get("verified") or []:
                bump(by_id.get(c.get("finding_id"), ""), True)
            for c in cc.get("contradicted") or []:
                bump(by_id.get(c.get("finding_id"), ""), False)
    out: Dict[str, Dict[str, Any]] = {}
    for agent, s in sorted(stats.items()):
        n = s["confirmed"] + s["rejected"]
        out[agent] = {
            **s,
            "decisions": n,
            "precision": round(s["confirmed"] / n, 3) if n else None,
            # Too few outcomes to trust the ratio; reported, not used for ranking.
            "sufficient_sample": n >= 20,
        }
    return out
