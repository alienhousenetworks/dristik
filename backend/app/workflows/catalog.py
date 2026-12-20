"""Node types, event types and their configuration fields, as the builder shows them.

A field is ``{key, label, type, required, default, options?, help?}``. Types: text, textarea, number, boolean,
select, multiselect, tool, tools, schema, condition, template, list, email_list, url, time.
Ports are where edges leave a node: ``out`` for most, ``true``/``false`` for conditions, ``approved``/
``rejected`` for approvals.
"""
from __future__ import annotations

from typing import Any, Dict, List

EVENT_TYPES: Dict[str, Dict[str, str]] = {
    "citation_lost": {"label": "Citation is lost", "source": "AI Visibility: a tracked prompt's latest answer stopped citing your site."},
    "citation_gained": {"label": "Citation is gained", "source": "AI Visibility: a tracked prompt's latest answer started citing your site."},
    "factcheck_contradiction": {"label": "FactCheck contradiction appears", "source": "AI answers that contain a phrase you marked incorrect or outdated."},
    "rankings_decline": {"label": "Organic rankings decline", "source": "Rank tracking: a keyword lost 3 or more positions, or dropped out of the results."},
    "backlink_lost": {"label": "Backlink is lost", "source": "Backlink monitoring: a link to your domain is no longer live."},
    "crawl_error": {"label": "Crawl error appears", "source": "AI Crawler Telemetry: crawlers receive 403, 404 or 5xx responses."},
    "product_data_error": {"label": "Product data error appears", "source": "AI Shopping: a product page fails, or lacks or mismatches its schema."},
    "new_competitor": {"label": "New competitor is detected", "source": "A competitor was added to the project."},
    "content_decay": {"label": "Content decay is detected", "source": "Search Console: a page lost 20% or more of its clicks over 28 days."},
    "scheduled_report_due": {"label": "Scheduled report is due", "source": "A recurring audit for this project's domain is due."},
}

_RETRY = [
    {"key": "retry_max", "label": "Retries after a failure", "type": "number", "default": 2, "min": 0, "max": 5},
    {"key": "retry_backoff_s", "label": "Wait between retries (seconds)", "type": "number", "default": 5, "min": 0, "max": 600},
    {"key": "timeout_s", "label": "Timeout (seconds)", "type": "number", "default": 120, "min": 5, "max": 3600},
]
_AGENT = [
    {"key": "objective", "label": "Objective", "type": "textarea", "required": True,
     "help": "What the agent must achieve, in one or two sentences."},
    {"key": "instructions", "label": "Instructions", "type": "textarea", "default": ""},
    {"key": "model", "label": "Model", "type": "model", "default": "platform"},
    {"key": "input_sources", "label": "Input sources", "type": "inputs", "default": [],
     "help": "Outputs of earlier steps the agent reads."},
    {"key": "input_schema", "label": "Input schema", "type": "schema", "default": None},
    {"key": "output_schema", "label": "Output schema", "type": "schema", "default": None,
     "help": "If set, the answer must be JSON matching it or the step fails and retries."},
    {"key": "allowed_tools", "label": "Allowed tools", "type": "tools", "default": []},
    {"key": "brand_vault", "label": "Read the approved Brand Knowledge Vault", "type": "boolean", "default": True},
    {"key": "max_tokens", "label": "Maximum tokens (input + output, all calls)", "type": "number", "default": 12000, "min": 500, "max": 200000},
    {"key": "max_cost_usd", "label": "Maximum cost (USD)", "type": "number", "default": 0.5, "min": 0.01, "max": 50},
    {"key": "max_steps", "label": "Maximum tool-use rounds", "type": "number", "default": 3, "min": 0, "max": 6},
    {"key": "require_approval", "label": "A person must approve the output", "type": "boolean", "default": False},
    *_RETRY,
]

NODE_TYPES: Dict[str, Dict[str, Any]] = {
    "trigger": {"label": "Trigger", "category": "start", "summary": "Start execution: by hand, from an event, or from an API call.",
                "ports": ["out"], "start": True, "fields": [
                    {"key": "mode", "label": "Starts when", "type": "select", "required": True, "default": "manual",
                     "options": [["manual", "Someone runs it"], ["event", "An event happens"]]},
                    {"key": "event", "label": "Event", "type": "select", "options": [[k, v["label"]] for k, v in EVENT_TYPES.items()],
                     "show_if": {"mode": "event"}},
                    {"key": "inputs", "label": "Inputs asked when run by hand", "type": "list", "default": [],
                     "help": "Names of values the person running it fills in, e.g. market."},
                ]},
    "schedule": {"label": "Schedule", "category": "start", "summary": "Run at a specified time.", "ports": ["out"], "start": True,
                 "fields": [
                     {"key": "frequency", "label": "Frequency", "type": "select", "required": True, "default": "weekly",
                      "options": [["hourly", "Every hour"], ["daily", "Every day"], ["weekly", "Every week"], ["monthly", "Every month"]]},
                     {"key": "time", "label": "Time", "type": "time", "default": "08:00"},
                     {"key": "weekday", "label": "Day of week", "type": "select", "default": "0",
                      "options": [[str(i), d] for i, d in enumerate(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"])],
                      "show_if": {"frequency": "weekly"}},
                     {"key": "day", "label": "Day of month", "type": "number", "default": 1, "min": 1, "max": 28, "show_if": {"frequency": "monthly"}},
                     {"key": "timezone", "label": "Time zone", "type": "text", "default": "UTC"},
                 ]},
    "data_source": {"label": "Data Source", "category": "data", "summary": "Retrieve Dristik data.", "ports": ["out"],
                    "fields": [{"key": "tool", "label": "Data", "type": "tool", "required": True},
                               {"key": "args", "label": "Options", "type": "args", "default": {}}, *_RETRY]},
    "ai_agent": {"label": "AI Agent", "category": "ai", "summary": "Perform a reasoning task with permitted tools.", "ports": ["out"], "fields": _AGENT},
    "seo_analysis": {"label": "SEO Analysis", "category": "analysis", "summary": "Analyse organic search: rankings, clicks and page decay.",
                     "ports": ["out"], "fields": [{"key": "days", "label": "Period (days)", "type": "number", "default": 28, "min": 7, "max": 180},
                                                  {"key": "keyword_markets", "label": "Keywords to size (optional)", "type": "list", "default": []},
                                                  {"key": "country", "label": "Market (country code)", "type": "text", "default": ""}, *_RETRY]},
    "geo_analysis": {"label": "GEO Analysis", "category": "analysis", "summary": "Analyse AI visibility, citations and page readiness.",
                     "ports": ["out"], "fields": [{"key": "period", "label": "Period", "type": "select", "default": "week",
                                                   "options": [["week", "Last week vs the week before"], ["month", "Last month vs the month before"]]}, *_RETRY]},
    "competitor_analysis": {"label": "Competitor Analysis", "category": "analysis", "summary": "Compare competitors in AI answers and search.",
                            "ports": ["out"], "fields": [*_RETRY]},
    "content_generation": {"label": "Content Generation", "category": "ai", "summary": "Generate content in your brand voice.", "ports": ["out"],
                           "fields": [
                               {"key": "content_type", "label": "Content", "type": "select", "required": True, "default": "brief",
                                "options": [["brief", "Brief"], ["page_revision", "Page revision"], ["outreach_email", "Outreach email(s)"],
                                            ["social_post", "Social post"], ["faq", "FAQ answers"]]},
                               {"key": "topic", "label": "Topic or instructions", "type": "template", "required": True},
                               {"key": "input_sources", "label": "Based on", "type": "inputs", "default": []},
                               {"key": "length_words", "label": "Length (words)", "type": "number", "default": 500, "min": 50, "max": 3000},
                               {"key": "model", "label": "Model", "type": "model", "default": "platform"},
                               {"key": "max_cost_usd", "label": "Maximum cost (USD)", "type": "number", "default": 0.5, "min": 0.01, "max": 50},
                               {"key": "max_tokens", "label": "Maximum tokens", "type": "number", "default": 8000, "min": 500, "max": 100000},
                               {"key": "require_approval", "label": "A person must approve the draft", "type": "boolean", "default": True},
                               *_RETRY]},
    "fact_check": {"label": "FactCheck", "category": "analysis", "summary": "Verify claims against your brand facts and approved brand profile.",
                   "ports": ["out"], "fields": [
                       {"key": "source", "label": "Check", "type": "select", "default": "recent_ai_answers",
                        "options": [["recent_ai_answers", "Recent AI answers about you"], ["upstream", "Text from an earlier step"]]},
                       {"key": "input_sources", "label": "Text from", "type": "inputs", "default": [], "show_if": {"source": "upstream"}},
                       {"key": "days", "label": "Answers from the last (days)", "type": "number", "default": 7, "min": 1, "max": 90}, *_RETRY]},
    "condition": {"label": "Condition", "category": "logic", "summary": "Branch execution on a value.", "ports": ["true", "false"],
                  "fields": [{"key": "match", "label": "Match", "type": "select", "default": "all", "options": [["all", "All rules"], ["any", "Any rule"]]},
                             {"key": "rules", "label": "Rules", "type": "condition", "required": True, "default": []}]},
    "human_approval": {"label": "Human Approval", "category": "logic", "summary": "Wait until a person approves or rejects.",
                       "ports": ["approved", "rejected"], "fields": [
                           {"key": "message", "label": "What to review", "type": "template", "required": True},
                           {"key": "approvers", "label": "Approvers (emails; empty = anyone allowed to approve)", "type": "email_list", "default": []},
                           {"key": "timeout_hours", "label": "Expire after (hours)", "type": "number", "default": 72, "min": 1, "max": 720},
                           {"key": "on_timeout", "label": "When it expires", "type": "select", "default": "reject",
                            "options": [["reject", "Treat as rejected"], ["fail", "Fail the run"]]}]},
    "integration": {"label": "Integration", "category": "output", "summary": "Send data to an external service by signed webhook.",
                    "ports": ["out"], "fields": [
                        {"key": "url", "label": "Webhook URL (https)", "type": "url", "required": True},
                        {"key": "payload", "label": "Send", "type": "inputs", "default": []}, *_RETRY]},
    "slack_message": {"label": "Slack Message", "category": "output", "summary": "Post a summary or alert to a connected Slack channel.",
                      "ports": ["out"], "fields": [
                          {"key": "channel", "label": "Channel (e.g. #seo-alerts)", "type": "template", "required": True},
                          {"key": "message", "label": "Message", "type": "template", "required": True},
                          {"key": "include_steps", "label": "Attach summaries from", "type": "inputs", "default": []}, *_RETRY]},
    "cms_publish": {"label": "CMS Stage / Publish", "category": "output", "summary": "Stage an approval-gated draft or push content to WordPress, Webflow, or Shopify.",
                    "ports": ["out"], "fields": [
                        {"key": "platform", "label": "CMS platform", "type": "select", "default": "wordpress",
                         "options": [["wordpress", "WordPress"], ["webflow", "Webflow"], ["shopify", "Shopify"]]},
                        {"key": "title", "label": "Post / page title", "type": "template", "required": True},
                        {"key": "body", "label": "Markdown body", "type": "template", "required": True},
                        {"key": "mode", "label": "Delivery mode", "type": "select", "default": "draft",
                         "options": [["draft", "Save as CMS draft"], ["publish", "Publish live"]]},
                        {"key": "require_approval", "label": "Require human approval before delivery", "type": "boolean", "default": True}, *_RETRY]},
    "notification": {"label": "Notification", "category": "output", "summary": "Send an alert by email or to the in-app inbox.", "ports": ["out"],
                     "fields": [
                         {"key": "channels", "label": "Channels", "type": "multiselect", "default": ["in_app"],
                          "options": [["in_app", "In-app inbox"], ["email", "Email"], ["webhook", "Project alert webhook"]]},
                         {"key": "recipients", "label": "Email recipients", "type": "email_list", "default": []},
                         {"key": "subject", "label": "Subject", "type": "template", "required": True},
                         {"key": "message", "label": "Message", "type": "template", "required": True}, *_RETRY]},
    "report": {"label": "Report", "category": "output", "summary": "Generate a deliverable from earlier steps.", "ports": ["out"],
               "fields": [
                   {"key": "title", "label": "Title", "type": "template", "required": True},
                   {"key": "sections", "label": "Sections (from earlier steps)", "type": "inputs", "default": []},
                   {"key": "executive_summary", "label": "Write an AI executive summary", "type": "boolean", "default": False},
                   {"key": "model", "label": "Model", "type": "model", "default": "platform"},
                   {"key": "max_cost_usd", "label": "Maximum cost (USD)", "type": "number", "default": 0.3, "min": 0.01, "max": 20},
                   {"key": "max_tokens", "label": "Maximum tokens", "type": "number", "default": 6000, "min": 500, "max": 50000}, *_RETRY]},
}
AI_NODES = {"ai_agent", "content_generation", "report"}
SIDE_EFFECT_NODES = {"notification", "integration", "slack_message", "cms_publish"}
CONDITION_OPERATORS = {"eq": "equals", "ne": "does not equal", "gt": "is greater than", "gte": "is at least", "lt": "is less than",
                       "lte": "is at most", "contains": "contains", "not_contains": "does not contain", "exists": "has a value",
                       "empty": "is empty", "not_empty": "is not empty"}


def defaults(node_type: str) -> Dict[str, Any]:
    return {f["key"]: f.get("default") for f in NODE_TYPES[node_type]["fields"] if "default" in f}


def field(node_type: str, key: str) -> Dict[str, Any]:
    return next((f for f in NODE_TYPES[node_type]["fields"] if f["key"] == key), {})


def public() -> Dict[str, Any]:
    return {"node_types": NODE_TYPES, "events": EVENT_TYPES, "operators": CONDITION_OPERATORS}


def ports(node_type: str) -> List[str]:
    return NODE_TYPES.get(node_type, {}).get("ports", ["out"])
