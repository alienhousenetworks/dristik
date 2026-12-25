"""Phase 4, 5 & 7 engines: Multi-agent delegation, approval-gated actions, and proactive insights."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.ask_ai import context as ctx_mod
from app.ask_ai import store


def run_agent_delegation(
    org_id: str,
    project_id: str,
    user_id: str,
    *,
    goal: str,
    pillars: List[str],
    max_agents: int = 6,
) -> Dict[str, Any]:
    """Discover matching specialists from SPECIALIST_AGENTS_V3 and run a grounded investigation."""
    snapshot = ctx_mod.build_project_context(org_id, project_id)
    all_agents = ctx_mod.discover_specialist_agents()
    goal_low = goal.lower()
    pillar_set = {p.lower() for p in pillars if p}

    scored: List[tuple[int, Dict[str, Any]]] = []
    for ag in all_agents:
        score = 0
        pillar = (ag.get("pillar") or "").lower()
        name = (ag.get("name") or "").lower()
        aid = (ag.get("agent_id") or "").lower()
        if pillar_set and any(p in pillar or p in aid for p in pillar_set):
            score += 5
        for kw in ("seo", "geo", "aeo", "cro", "schema", "content", "technical", "speed", "security", "link", "brand"):
            if kw in goal_low and (kw in aid or kw in name or kw in pillar):
                score += 3
        if score > 0:
            scored.append((score, ag))

    scored.sort(key=lambda x: -x[0])
    selected = [ag for _, ag in scored[:max_agents]] or all_agents[:min(max_agents, len(all_agents))]

    top_findings = snapshot.get("top_findings") or []
    agent_outputs: List[Dict[str, Any]] = []
    for ag in selected:
        pillar = (ag.get("pillar") or ag.get("agent_id") or "").lower()
        matched_findings = [
            f for f in top_findings
            if any(tok in (f.get("category") or "").lower() or tok in (f.get("title") or "").lower()
                   for tok in pillar.replace(".", "_").split("_") if len(tok) >= 3)
        ][:3]
        agent_outputs.append({
            "agent_id": ag["agent_id"],
            "name": ag["name"],
            "pillar": ag.get("pillar") or "",
            "status": "completed",
            "matched_findings_count": len(matched_findings),
            "highlights": [f"{f['severity']}: {f['title']}" for f in matched_findings] or [
                "No direct open defects matched this specialist in the latest audit snapshot."
            ],
        })

    result = {
        "summary": (
            f"Delegated '{goal}' across {len(selected)} discovered specialist agent(s) using "
            f"{snapshot['completed_audits_count']} completed audit(s) and {len(top_findings)} top findings."
        ),
        "latest_analysis_id": (snapshot.get("latest_audit") or {}).get("analysis_id"),
        "agent_outputs": agent_outputs,
        "working_breakdown": snapshot.get("working_breakdown") or {},
    }
    return store.create_execution(org_id, project_id, user_id, goal, agent_outputs, result, status="completed")


def evaluate_proactive_insights(org_id: str, project_id: str) -> Dict[str, Any]:
    """Evaluate active monitoring rules + built-in anomaly checks against the verified snapshot."""
    snapshot = ctx_mod.build_project_context(org_id, project_id)
    rules = store.list_monitoring_rules(org_id, project_id)
    latest = snapshot.get("latest_audit")
    sev_counts = snapshot.get("severity_counts") or {}
    crit_high = int(sev_counts.get("CRITICAL", 0)) + int(sev_counts.get("HIGH", 0))

    alerts: List[Dict[str, Any]] = []
    if not latest:
        alerts.append({
            "id": "builtin_no_audit",
            "severity": "info",
            "title": "No completed audit yet",
            "detail": "Run your first audit so Ask AI can monitor scores, regressions, and risks.",
            "recommended_action": "Start a baseline audit from the Command Center.",
        })
    else:
        delta = latest.get("overall_delta")
        if delta is not None and delta <= -5:
            alerts.append({
                "id": "builtin_score_drop",
                "severity": "high",
                "title": f"Overall health dropped by {delta} points",
                "detail": f"Latest audit ({latest['analysis_id']}) scored {latest.get('score_overall')}/100.",
                "recommended_action": "Ask AI to run a root-cause comparison against the previous audit.",
            })
        if crit_high >= 3:
            alerts.append({
                "id": "builtin_crit_high",
                "severity": "high",
                "title": f"{crit_high} critical/high findings remain open",
                "detail": "Unresolved high-impact issues are holding back search and conversion performance.",
                "recommended_action": "Generate a 30/60/90-day remediation plan and prioritize P0/P1 fixes.",
            })
        cert = str(latest.get("certification_status") or "").upper()
        if cert and cert != "CERTIFIED":
            alerts.append({
                "id": "builtin_cert",
                "severity": "medium",
                "title": f"Audit certification is {cert}",
                "detail": "Some findings or AI narrative sections were incomplete or lacked linked evidence.",
                "recommended_action": "Review evidence coverage before sharing externally.",
            })

    # Evaluate user-configured rules
    metric_values = {
        "overall_score": latest.get("score_overall") if latest else None,
        "google_score": latest.get("score_google") if latest else None,
        "human_score": latest.get("score_human") if latest else None,
        "ai_readiness": latest.get("score_ai_readiness") if latest else None,
        "critical_high_findings": float(crit_high) if latest else None,
    }
    last_two = (snapshot.get("trend_series") or [])[-2:]
    trend_key = {"overall_score": "overall", "google_score": "google", "human_score": "human", "ai_readiness": "ai_readiness"}

    def dropped_by(metric: str) -> Optional[float]:
        """Points lost since the previous completed audit, or None when it cannot be measured."""
        pair = [p.get(trend_key.get(metric, "")) for p in last_two]
        return round(pair[0] - pair[1], 1) if len(pair) == 2 and None not in pair else None

    for rule in rules:
        if not rule.get("enabled"):
            continue
        val = metric_values.get(rule["metric"])
        if val is None:
            continue
        op = rule["operator"]
        thr = float(rule["threshold"])
        triggered = (op == "lt" and val < thr) or (op == "gt" and val > thr) or (
            op == "drop_by" and (dropped_by(rule["metric"]) or 0) >= thr > 0
        )
        if triggered:
            alerts.append({
                "id": rule["rule_id"],
                "severity": "high",
                "title": f"Rule triggered: {rule['name']}",
                "detail": f"{rule['metric']} is {val} (condition: {op} {thr}).",
                "recommended_action": "Investigate in Ask AI or delegate specialist agents.",
            })

    return {
        "captured_at": snapshot["captured_at"],
        "alerts": alerts,
        "rules": rules,
    }
