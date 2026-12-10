"""The default enterprise workflow templates. Each is a complete, valid graph a customer can use as-is or edit."""
from __future__ import annotations

import copy
from typing import Any, Dict, List


def _n(nid: str, t: str, name: str, x: int, y: int, **config: Any) -> Dict[str, Any]:
    return {"id": nid, "type": t, "name": name, "position": {"x": x, "y": y}, "config": config}


def _e(s: str, t: str, port: str = "out") -> Dict[str, Any]:
    return {"id": f"{s}__{t}__{port}", "source": s, "target": t, "port": port}


_SUMMARY_SCHEMA = {"type": "object", "required": ["headline", "findings", "actions"], "properties": {
    "headline": {"type": "string"}, "findings": {"type": "array", "items": {"type": "string"}},
    "actions": {"type": "array", "items": {"type": "object", "required": ["action", "priority"],
                                           "properties": {"action": {"type": "string"}, "priority": {"type": "string", "enum": ["high", "medium", "low"]}}}}}}

TEMPLATES: List[Dict[str, Any]] = [
    {"key": "weekly_ai_visibility_brief", "name": "Weekly AI Visibility Brief", "category": "reporting",
     "description": "Every Monday: AI visibility, citation changes, page readiness and SEO in one brief, with an AI summary, sent to your team.",
     "graph": {"nodes": [
         _n("schedule", "schedule", "Every Monday 08:00", 0, 160, frequency="weekly", weekday="0", time="08:00", timezone="UTC"),
         _n("geo", "geo_analysis", "AI visibility this week", 280, 40, period="week"),
         _n("seo", "seo_analysis", "Organic search this week", 280, 280, days=7),
         _n("analyst", "ai_agent", "Summarise the week", 560, 160,
            objective="Summarise this week's AI visibility and organic search for {{project.name}}: what changed, why it likely changed, and the 3 most valuable actions.",
            input_sources=["geo", "seo"], output_schema=_SUMMARY_SCHEMA, allowed_tools=["improvement_queue"], max_steps=2,
            max_cost_usd=0.3, max_tokens=16000),
         _n("report", "report", "Weekly brief", 840, 160, title="AI Visibility Brief: {{project.name}}", sections=["analyst", "geo", "seo"]),
         _n("notify", "notification", "Send to the team", 1120, 160, channels=["in_app"],
            subject="Weekly AI Visibility Brief: {{project.name}}",
            message="{{nodes.analyst.result.headline}}\n\nOpen the full brief in Dristik (run {{run.run_id}})."),
     ], "edges": [_e("schedule", "geo"), _e("schedule", "seo"), _e("geo", "analyst"), _e("seo", "analyst"), _e("analyst", "report"), _e("report", "notify")]}},
    {"key": "competitor_move_counter_brief", "name": "Competitor Move Counter-Brief", "category": "competitive",
     "description": "When a new competitor appears: analyse its position in AI answers and search, draft a counter-brief, and ask for approval before sharing.",
     "graph": {"nodes": [
         _n("trigger", "trigger", "New competitor detected", 0, 160, mode="event", event="new_competitor"),
         _n("competitors", "competitor_analysis", "Competitive landscape", 280, 160),
         _n("strategist", "ai_agent", "Assess the threat", 560, 160,
            objective="Assess the competitor in the trigger against {{project.name}} using the competitive data. Rate the threat and recommend counter-moves.",
            input_sources=["competitors"], allowed_tools=["ai_visibility_summary", "citation_opportunities"], max_steps=2,
            output_schema={"type": "object", "required": ["threat_level", "summary", "counter_moves"], "properties": {
                "threat_level": {"type": "string", "enum": ["high", "medium", "low"]}, "summary": {"type": "string"},
                "counter_moves": {"type": "array", "items": {"type": "string"}}}}),
         _n("is_threat", "condition", "Is it a real threat?", 840, 160, match="any",
            rules=[{"path": "nodes.strategist.result.threat_level", "op": "eq", "value": "high"},
                   {"path": "nodes.strategist.result.threat_level", "op": "eq", "value": "medium"}]),
         _n("brief", "content_generation", "Counter-brief", 1120, 60, content_type="brief", require_approval=True, length_words=600,
            topic="A counter-brief for the sales and marketing team responding to the competitor's move. Use the threat assessment.",
            input_sources=["strategist", "competitors"]),
         _n("notify", "notification", "Share the brief", 1400, 60, channels=["in_app"], subject="Counter-brief ready: {{trigger.payload.competitor.name}}",
            message="{{nodes.strategist.result.summary}}"),
         _n("log", "notification", "Note: low threat", 1120, 280, channels=["in_app"], subject="New competitor (low threat): {{trigger.payload.competitor.name}}",
            message="{{nodes.strategist.result.summary}}"),
     ], "edges": [_e("trigger", "competitors"), _e("competitors", "strategist"), _e("strategist", "is_threat"), _e("is_threat", "brief", "true"),
                  _e("brief", "notify"), _e("is_threat", "log", "false")]}},
    {"key": "content_decay_auto_refresh", "name": "Content Decay Auto-Refresh", "category": "content",
     "description": "When a page loses organic clicks: diagnose why, draft a refresh in your brand voice, fact-check it, and route it for approval.",
     "graph": {"nodes": [
         _n("trigger", "trigger", "Content decay detected", 0, 160, mode="event", event="content_decay"),
         _n("seo", "seo_analysis", "Search context", 280, 160, days=28),
         _n("diagnose", "ai_agent", "Diagnose the decline", 560, 160,
            objective="Explain why {{trigger.payload.url}} lost clicks ({{trigger.payload.reason}}) and list what the refreshed page must change.",
            input_sources=["seo"], allowed_tools=["rankings", "readiness_overview"], max_steps=2,
            output_schema={"type": "object", "required": ["cause", "changes"], "properties": {"cause": {"type": "string"},
                                                                                            "changes": {"type": "array", "items": {"type": "string"}}}}),
         _n("draft", "content_generation", "Draft the refresh", 840, 160, content_type="page_revision", require_approval=False, length_words=900,
            topic="A refreshed version of {{trigger.payload.url}} applying the diagnosis.", input_sources=["diagnose"]),
         _n("check", "fact_check", "FactCheck the draft", 1120, 160, source="upstream", input_sources=["draft"]),
         _n("approve", "human_approval", "Editor approval", 1400, 160,
            message="Approve the refresh of {{trigger.payload.url}}. FactCheck found {{nodes.check.contradictions}} contradiction(s); "
                    "{{nodes.draft.needs_facts}} fact(s) need filling in."),
         _n("notify", "notification", "Tell the editor", 1680, 100, channels=["in_app"], subject="Refresh approved: {{trigger.payload.url}}",
            message="The approved draft is in run {{run.run_id}}."),
     ], "edges": [_e("trigger", "seo"), _e("seo", "diagnose"), _e("diagnose", "draft"), _e("draft", "check"), _e("check", "approve"),
                  _e("approve", "notify", "approved")]}},
    {"key": "citation_outreach_pack", "name": "Citation Outreach Pack", "category": "outreach",
     "description": "When you lose an AI citation: find the publishers AI engines cite instead, and draft outreach for approval.",
     "graph": {"nodes": [
         _n("trigger", "trigger", "Citation lost", 0, 160, mode="event", event="citation_lost"),
         _n("prospects", "data_source", "Citation opportunities", 280, 160, tool="citation_opportunities", args={}),
         _n("plan", "ai_agent", "Pick the targets", 560, 160,
            objective="For the lost citation on “{{trigger.payload.prompt}}” ({{trigger.payload.engine}}), pick the 5 best publishers to pitch and the angle for each.",
            input_sources=["prospects"], allowed_tools=["brand_facts"], max_steps=1,
            output_schema={"type": "object", "required": ["targets"], "properties": {"targets": {"type": "array", "items": {
                "type": "object", "required": ["publisher", "angle"], "properties": {"publisher": {"type": "string"}, "angle": {"type": "string"}}}}}}),
         _n("emails", "content_generation", "Outreach emails", 840, 160, content_type="outreach_email", require_approval=True, length_words=700,
            topic="Short, specific outreach emails, one per target, offering the publisher something useful for the topic “{{trigger.payload.prompt}}”.",
            input_sources=["plan"]),
         _n("report", "report", "Outreach pack", 1120, 160, title="Citation Outreach Pack: {{trigger.payload.prompt}}", sections=["plan", "emails", "prospects"]),
     ], "edges": [_e("trigger", "prospects"), _e("prospects", "plan"), _e("plan", "emails"), _e("emails", "report")]}},
    {"key": "factcheck_hallucination_alert", "name": "FactCheck Hallucination Alert", "category": "brand_safety",
     "description": "When an AI engine contradicts your brand facts: verify, explain the impact, draft a correction plan and alert the owners.",
     "graph": {"nodes": [
         _n("trigger", "trigger", "FactCheck contradiction", 0, 160, mode="event", event="factcheck_contradiction"),
         _n("check", "fact_check", "Re-check recent answers", 280, 160, source="recent_ai_answers", days=14),
         _n("confirmed", "condition", "Still contradicted?", 560, 160, rules=[{"path": "nodes.check.contradictions", "op": "gt", "value": "0"}]),
         _n("plan", "ai_agent", "Correction plan", 840, 60,
            objective="AI answers contradict our facts. Explain the business risk and a correction plan: which pages to fix, which sources to update.",
            input_sources=["check"], allowed_tools=["brand_facts", "citation_opportunities"], brand_vault=True, max_steps=2,
            output_schema=_SUMMARY_SCHEMA),
         _n("alert", "notification", "Alert brand owners", 1120, 60, channels=["in_app", "webhook"],
            subject="AI hallucination about {{project.name}}: {{trigger.payload.phrase}}{{trigger.payload.fact}}",
            message="{{nodes.plan.result.headline}}\n\n{{nodes.check.contradictions}} contradiction(s) in recent answers."),
     ], "edges": [_e("trigger", "check"), _e("check", "confirmed"), _e("confirmed", "plan", "true"), _e("plan", "alert")]}},
    {"key": "new_market_entry_pack", "name": "New Market Entry Pack", "category": "strategy",
     "description": "Run by hand with a market and keywords: size demand, map competitors and AI visibility, and produce an entry plan.",
     "graph": {"nodes": [
         _n("trigger", "trigger", "Run with a market", 0, 160, mode="manual", inputs=["market", "keywords"]),
         _n("seo", "seo_analysis", "Demand in the market", 280, 40, days=28, country="{{inputs.market}}", keyword_markets=["{{inputs.keywords}}"]),
         _n("geo", "geo_analysis", "AI visibility today", 280, 280, period="month"),
         _n("competitors", "competitor_analysis", "Competitors", 280, 520),
         _n("planner", "ai_agent", "Entry plan", 560, 280,
            objective="Build a market entry plan for {{project.name}} entering {{inputs.market}} for: {{inputs.keywords}}.",
            input_sources=["seo", "geo", "competitors"], allowed_tools=["keyword_overview", "citation_opportunities"], brand_vault=True,
            max_steps=3, max_cost_usd=0.6, max_tokens=24000, output_schema=_SUMMARY_SCHEMA),
         _n("approve", "human_approval", "Strategy review", 840, 280, message="Review the entry plan for {{inputs.market}}: {{nodes.planner.result.headline}}"),
         _n("report", "report", "Market entry pack", 1120, 220, title="Market Entry Pack: {{inputs.market}}", sections=["planner", "seo", "geo", "competitors"],
            executive_summary=False),
     ], "edges": [_e("trigger", "seo"), _e("trigger", "geo"), _e("trigger", "competitors"), _e("seo", "planner"), _e("geo", "planner"),
                  _e("competitors", "planner"), _e("planner", "approve"), _e("approve", "report", "approved")]}},
]


def default(key: str) -> Dict[str, Any]:
    t = next((t for t in TEMPLATES if t["key"] == key), None)
    if not t:
        raise KeyError(key)
    return copy.deepcopy(t)


def public() -> List[Dict[str, Any]]:
    return [{**{k: v for k, v in t.items() if k != "graph"}, "graph": copy.deepcopy(t["graph"]), "builtin": True,
             "node_count": len(t["graph"]["nodes"])} for t in TEMPLATES]
