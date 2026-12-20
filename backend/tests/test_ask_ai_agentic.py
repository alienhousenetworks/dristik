"""Unit tests for Ask AI global agentic capabilities, intent IR, planner, secret redaction, and safe blocks."""
from __future__ import annotations

from app.ask_ai.capabilities import AVAILABLE, AVAILABLE_WITH_LIMITATIONS
from app.ask_ai.planner import build_execution_plan, build_response_blocks, detect_intent_ir, redact_secrets


def test_redact_secrets_strips_keys_and_bearer():
    raw = "my key is sk-1234567890abcdefghijklmnop and Bearer eyJhbGciOiJIUzI1NiJ9.abcdef123456"
    cleaned = redact_secrets(raw)
    assert "sk-1234567890" not in cleaned
    assert "eyJhbGciOi" not in cleaned
    assert cleaned.count("[REDACTED_SECRET]") >= 2


def test_detect_intent_ir_covers_key_intents():
    assert detect_intent_ir("Audit my website", project_id="prj_1")["intent"] == "AUDIT"
    assert detect_intent_ir("Check why my website is losing organic traffic", project_id="prj_1")["intent"] == "INVESTIGATION"
    assert detect_intent_ir("Compare my last two audits", project_id="prj_1")["intent"] == "COMPARISON"
    assert detect_intent_ir("Generate a comprehensive report", project_id="prj_1")["intent"] == "REPORT"
    assert detect_intent_ir("How many credits do I have?", project_id="prj_1")["intent"] == "ACCOUNT"
    assert detect_intent_ir("Explain this and fix it", project_id="prj_1", finding_id="F-1")["intent"] == "EXPLANATION"


def test_build_execution_plan_and_blocks_for_audit():
    intent_ir = detect_intent_ir("Audit my website", project_id="prj_1", domain="example.com")
    cap_eval = {
        "plan": "starter",
        "available_credits": 100,
        "capabilities": {},
        "audit_options": [
            {
                "id": "audit_tier:basic",
                "tier_id": "basic",
                "name": "Basic",
                "tagline": "Fast baseline",
                "availability": AVAILABLE,
                "plan_eligible": True,
                "permission_granted": True,
                "credits": {"available": 100, "estimated_required": 10, "remaining_after": 90},
                "execution_ready": True,
            }
        ],
        "integrations": [],
    }
    plan = build_execution_plan(intent_ir, cap_eval, {"project": {"project_id": "prj_1", "primary_domain": "example.com"}})
    assert plan["requires_approval"] is True
    assert plan["estimated_credits"] == 10
    assert plan["remaining_credits"] == 90
    blocks = build_response_blocks(
        answer_markdown="Choose an audit:",
        intent_ir=intent_ir,
        cap_eval=cap_eval,
        plan=plan,
        snapshot={"project": {"project_id": "prj_1"}},
    )
    types = [b["type"] for b in blocks]
    assert "text" in types
    assert "capability_options" in types
    assert "execution_preview" in types


def test_investigation_surfaces_missing_integrations_without_blocking():
    intent_ir = detect_intent_ir("Check why my website is losing organic traffic", project_id="prj_1")
    cap_eval = {
        "plan": "starter",
        "available_credits": 50,
        "capabilities": {
            "organic_traffic_investigation": {
                "capability": "organic_traffic_investigation",
                "name": "Organic Traffic Investigation",
                "availability": AVAILABLE_WITH_LIMITATIONS,
                "credits": {"available": 50, "estimated_required": 0, "remaining_after": 50},
                "integrations": {"required": [], "optional": ["google_search_console"], "missing": [], "missing_optional": ["google_search_console"]},
                "reason": "Connect google_search_console for live telemetry.",
            }
        },
        "audit_options": [],
        "integrations": [
            {
                "provider": "google_search_console",
                "name": "Google Search Console",
                "connected": False,
                "required": False,
                "description": "Clicks and impressions",
                "permissions": ["read-only"],
                "connect_url": "/api/v1/integrations/hub/oauth/google_search_console/start",
                "settings_path": "/integrations",
            }
        ],
    }
    plan = build_execution_plan(intent_ir, cap_eval, {"project": {"project_id": "prj_1"}})
    assert plan["can_execute_now"] is True
    blocks = build_response_blocks(
        answer_markdown="Checking available data.",
        intent_ir=intent_ir,
        cap_eval=cap_eval,
        plan=plan,
        snapshot={"project": {"project_id": "prj_1"}},
    )
    assert any(b["type"] == "integration_card" for b in blocks)
