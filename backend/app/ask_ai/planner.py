"""Structured Intent Recognition, Execution Planning, and Interactive Block Builder for Ask AI."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional

from app.ask_ai.capabilities import (
    AVAILABLE,
    AVAILABLE_WITH_LIMITATIONS,
    INTEGRATION_REQUIRED,
)

ExecutionPreference = Literal["AUTOMATIC", "GUIDED", "ADVANCED"]

# Secret redaction before persisting any user message (spec §18)
_SECRET_PATTERNS = (
    re.compile(r"(sk-[A-Za-z0-9_\-]{16,})"),
    re.compile(r"(AIza[0-9A-Za-z_\-]{20,})"),
    re.compile(r"(ghp_[A-Za-z0-9]{20,})"),
    re.compile(r"(Bearer\s+[A-Za-z0-9\._\-]{20,})", re.IGNORECASE),
)


def redact_secrets(text: str) -> str:
    """Strip common API key / bearer token shapes before storing chat messages."""
    out = text or ""
    for pat in _SECRET_PATTERNS:
        out = pat.sub("[REDACTED_SECRET]", out)
    return out


def detect_intent_ir(
    message: str,
    *,
    project_id: Optional[str] = None,
    domain: Optional[str] = None,
    audit_id: Optional[str] = None,
    finding_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Return a structured intermediate representation (spec §4.2) covering all 13 intents."""
    low = (message or "").lower().strip()

    rules: List[tuple[str, float, str, List[str]]] = [
        ("AUDIT", 0.96, "start_audit", ["audit my", "run audit", "run an audit", "start audit", "new audit", "scan my", "full audit", "quick audit", "retest"]),
        ("COMPARISON", 0.94, "compare_audits", ["compare", "last two audits", "previous audit", "vs last", "what changed", "fixed vs"]),
        ("INVESTIGATION", 0.92, "investigate_traffic", ["losing organic", "traffic drop", "traffic dropping", "why is my traffic", "score drop", "declining"]),
        ("REPORT", 0.94, "generate_report", ["generate a report", "generate report", "pdf report", "executive summary", "export report", "bundle", "comprehensive report"]),
        ("COMPETITOR", 0.92, "analyze_competitors", ["competitor", "rival", "benchmark", "compare with"]),
        ("RESEARCH", 0.90, "keyword_research", ["keyword", "search volume", "backlink", "position tracking", "ranking"]),
        ("INTEGRATION", 0.93, "connect_integration", ["connect google", "connect gsc", "connect ga4", "search console", "integration", "connect analytics"]),
        ("ACCOUNT", 0.95, "check_account", ["subscription", "credits", "billing", "my plan", "how many credits"]),
        ("REMEDIATION", 0.91, "plan_remediation", ["fix", "remediat", "roadmap", "90-day", "30-day", "what should we fix"]),
        ("EXPLANATION", 0.90, "explain_finding", ["explain this", "what does this mean", "explain finding", "how to fix it", "simple terms"]),
        ("CONFIGURATION", 0.88, "configure_project", ["configure", "audit settings", "monitor", "alert rule"]),
        ("ANALYSIS", 0.86, "analyze_pillar", ["seo", "geo", "aeo", "cro", "dashboard", "kpi", "chart", "analytics"]),
    ]

    matched_intent = "GENERAL"
    confidence = 0.65
    action = "answer_question"

    if finding_id and any(k in low for k in ("explain", "this", "fix", "why")):
        matched_intent, confidence, action = "EXPLANATION", 0.96, "explain_finding"
    else:
        for intent, conf, act, keywords in rules:
            if any(k in low for k in keywords):
                matched_intent, confidence, action = intent, conf, act
                break

    missing: List[str] = []
    if not project_id and matched_intent in ("AUDIT", "COMPARISON", "INVESTIGATION", "REPORT", "ANALYSIS", "REMEDIATION"):
        missing.append("project_id")

    requires_confirm = matched_intent in ("AUDIT",)
    return {
        "intent": matched_intent,
        "confidence": confidence,
        "entities": {
            "project_id": project_id,
            "website": domain,
            "audit_id": audit_id,
            "finding_id": finding_id,
        },
        "requested_action": action,
        "execution_mode": "interactive",
        "requires_confirmation": requires_confirm,
        "missing_information": missing,
        "capability_check_required": matched_intent not in ("GENERAL", "ACCOUNT"),
    }


def build_execution_plan(
    intent_ir: Dict[str, Any],
    cap_eval: Dict[str, Any],
    snapshot: Dict[str, Any],
    *,
    execution_preference: ExecutionPreference = "AUTOMATIC",
    preferred_tier: Optional[str] = None,
) -> Dict[str, Any]:
    """Produce a validated execution plan with live credit estimates and missing integrations."""
    intent = intent_ir.get("intent", "GENERAL")
    proj = snapshot.get("project") or {}
    caps = cap_eval.get("capabilities") or {}
    audit_options = cap_eval.get("audit_options") or []
    integrations = cap_eval.get("integrations") or []
    available_credits = int(cap_eval.get("available_credits") or 0)

    cap_key_map = {
        "AUDIT": "website_audit",
        "ANALYSIS": "seo_analysis",
        "INVESTIGATION": "organic_traffic_investigation",
        "REPORT": "report_generation",
        "COMPETITOR": "competitor_analysis",
        "RESEARCH": "keyword_research",
        "COMPARISON": "audit_comparison",
        "REMEDIATION": "remediation_planning",
    }
    cap_key = cap_key_map.get(intent)
    cap_info = caps.get(cap_key) if cap_key else None

    if intent == "AUDIT":
        chosen = None
        if preferred_tier:
            chosen = next((o for o in audit_options if o["tier_id"] == preferred_tier), None)
        if not chosen:
            chosen = next((o for o in audit_options if o["execution_ready"]), audit_options[0] if audit_options else None)
        est = int((chosen or {}).get("credits", {}).get("estimated_required") or 0)
        steps = [
            {"id": "discover", "label": "Website crawl and page discovery", "status": "waiting"},
            {"id": "seo", "label": "Technical & On-page SEO evaluation", "status": "waiting"},
            {"id": "geo_aeo", "label": "GEO & AEO answerability analysis", "status": "waiting"},
            {"id": "cro", "label": "CRO & content clarity evaluation", "status": "waiting"},
            {"id": "evidence", "label": "Evidence validation & report generation", "status": "waiting"},
        ]
        return {
            "plan_id": f"pln_{intent.lower()}",
            "intent": intent,
            "operation": f"{(chosen or {}).get('name', 'Website')} Audit",
            "tier_id": (chosen or {}).get("tier_id", "basic"),
            "project_id": proj.get("project_id"),
            "website": proj.get("primary_domain"),
            "execution_preference": execution_preference,
            "capability_status": (chosen or {}).get("availability", AVAILABLE),
            "estimated_credits": est,
            "available_credits": available_credits,
            "remaining_credits": max(0, available_credits - est),
            "requires_approval": True,
            "can_execute_now": bool((chosen or {}).get("execution_ready")),
            "missing_integrations": [],
            "steps": steps,
            "limitations": [(chosen or {}).get("reason")] if (chosen or {}).get("reason") else [],
        }

    missing_ints = []
    if cap_info:
        all_missing = list(cap_info.get("integrations", {}).get("missing") or []) + list(
            cap_info.get("integrations", {}).get("missing_optional") or []
        )
        for mk in all_missing:
            match = next((i for i in integrations if mk.lower() in i["provider"].lower()), None)
            if match:
                missing_ints.append(match)

    est = int((cap_info or {}).get("credits", {}).get("estimated_required") or 0)
    status = (cap_info or {}).get("availability", AVAILABLE)
    return {
        "plan_id": f"pln_{intent.lower()}",
        "intent": intent,
        "operation": (cap_info or {}).get("name", "Answer & analyze from project data"),
        "project_id": proj.get("project_id"),
        "website": proj.get("primary_domain"),
        "execution_preference": execution_preference,
        "capability_status": status,
        "estimated_credits": est,
        "available_credits": available_credits,
        "remaining_credits": max(0, available_credits - est),
        "requires_approval": est > 0,
        "can_execute_now": status in (AVAILABLE, AVAILABLE_WITH_LIMITATIONS, INTEGRATION_REQUIRED),
        "missing_integrations": missing_ints,
        "steps": [
            {"id": "context", "label": "Retrieve verified project & audit context", "status": "completed"},
            {"id": "capability", "label": "Verify plan, credits, and integration status", "status": "completed"},
            {"id": "evidence", "label": "Collect linked evidence & compute findings", "status": "completed"},
        ],
        "limitations": [cap_info["reason"]] if cap_info and cap_info.get("reason") else [],
    }


def build_response_blocks(
    *,
    answer_markdown: str,
    intent_ir: Dict[str, Any],
    cap_eval: Dict[str, Any],
    plan: Dict[str, Any],
    snapshot: Dict[str, Any],
    comparison: Optional[Dict[str, Any]] = None,
    followups: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Build strictly-typed, validated UI blocks (never raw HTML/JS from an LLM)."""
    blocks: List[Dict[str, Any]] = [{"type": "text", "content": answer_markdown}]
    intent = intent_ir.get("intent")

    if intent == "AUDIT":
        blocks.append({
            "type": "capability_options",
            "title": "Choose an audit (live subscription & credit check)",
            "options": cap_eval.get("audit_options") or [],
        })
        blocks.append({
            "type": "execution_preview",
            "plan": plan,
        })

    if intent in ("INVESTIGATION", "INTEGRATION") or (
        intent == "ANALYSIS" and plan.get("missing_integrations")
    ):
        missing = plan.get("missing_integrations") or [
            i for i in (cap_eval.get("integrations") or []) if not i.get("connected")
        ][:2]
        if missing:
            blocks.append({
                "type": "integration_card",
                "title": "Optional live data integrations",
                "integrations": missing,
                "can_continue_without": True,
            })

    if intent == "REPORT":
        latest = snapshot.get("latest_audit")
        aid = latest.get("analysis_id") if latest else None
        blocks.append({
            "type": "report_options",
            "analysis_id": aid,
            "options": [
                {"id": "executive_summary", "label": "Executive Summary", "available": bool(aid)},
                {"id": "master_report", "label": "Master Audit Report (PDF)", "available": bool(aid)},
                {"id": "seo_report", "label": "SEO Report", "available": bool(aid)},
                {"id": "geo_report", "label": "GEO & AI Visibility Report", "available": bool(aid)},
                {"id": "aeo_report", "label": "AEO Answerability Report", "available": bool(aid)},
                {"id": "cro_report", "label": "CRO Report", "available": bool(aid)},
            ],
        })

    if intent == "ACCOUNT":
        blocks.append({
            "type": "usage_card",
            "plan": cap_eval.get("plan"),
            "available_credits": cap_eval.get("available_credits"),
            "estimated_credits": plan.get("estimated_credits", 0),
        })

    if intent in ("EXPLANATION", "REMEDIATION", "INVESTIGATION") and snapshot.get("top_findings"):
        blocks.append({
            "type": "finding_cards",
            "title": "Evidence-linked findings",
            "findings": [
                {
                    "finding_id": f.get("finding_id"),
                    "title": f.get("title"),
                    "severity": f.get("severity"),
                    "category": f.get("category"),
                    "evidence_type": "MEASURED" if (f.get("evidence_count") or 0) > 0 else "NOT_MEASURED",
                    "evidence_count": f.get("evidence_count") or 0,
                    "summary": (f.get("plain_english_summary") or f.get("recommendation") or "")[:200],
                }
                for f in (snapshot.get("top_findings") or [])[:4]
            ],
        })

    if comparison and comparison.get("comparable"):
        blocks.append({
            "type": "comparison_summary",
            "latest_audit_id": comparison.get("latest_audit_id"),
            "previous_audit_id": comparison.get("previous_audit_id"),
            "score_delta": comparison.get("score_delta"),
            "fixed_count": len(comparison.get("fixed") or []),
            "persistent_count": len(comparison.get("persistent") or []),
            "new_count": len(comparison.get("new") or []),
            "fixed": (comparison.get("fixed") or [])[:5],
            "new": (comparison.get("new") or [])[:5],
        })

    if followups:
        blocks.append({"type": "suggested_actions", "actions": followups[:4]})

    return blocks
