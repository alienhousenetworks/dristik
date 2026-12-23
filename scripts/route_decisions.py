"""Product decisions for customer API routes that no screen calls.

scripts/api_frontend_parity.py reads this file. Every customer route must end up in one of:
  - called by a screen (found in frontend/src),
  - exposed on the Explore page (frontend/src/features/explore/capabilities.json, a generated form),
  - retired (marked `deprecated` in OpenAPI; app/api/deprecation.py adds Deprecation/Sunset headers),
  - or matched by a rule below.

`python scripts/api_frontend_parity.py --check` exits non-zero if a customer route is in none of
these, so a new endpoint cannot ship without a decision.

Decisions:
  screen    a screen calls it, but the call is built in a way the scanner cannot follow (say where)
  api_only  kept for API keys, MCP or connected AI assistants; a screen does not need it (say why)

Rules match METHOD and a regex over the full OpenAPI path. The first matching rule wins.
"""
from __future__ import annotations

from typing import List, Tuple

# (method or "*", path regex, decision, reason)
RULES: List[Tuple[str, str, str, str]] = [
    # --- Universal AI Connect: the API that connected AI assistants (ChatGPT, Claude, Gemini) call with their key.
    ("*", r"^(/api/v1)?/connect/(tasks|artifacts|chat|providers/[^/]+/invoke)", "api_only",
     "Universal AI Connect: called by a connected AI assistant with its own key, not by a person in the app."),
    ("*", r"^(/api/v1)?/connect/(capabilities|connections)$", "api_only",
     "Universal AI Connect discovery and session registration for AI assistants; people manage keys on Integrations > AI connections."),
    ("*", r"^(/api/v1)?/connect/ai-connections/validate$", "api_only",
     "Key check an AI assistant runs on its own key before first use (rate-limited by abuse_guard)."),
    ("GET", r"^(/api/v1)?/capabilities$", "api_only",
     "Capability manifest that AI assistants and MCP clients read to see which tools exist."),

    # --- Ask AI
    ("POST", r"/ask-ai/approvals/\{approval_id\}/reject$", "screen",
     "Ask AI approvals panel: features/ask-ai/api.ts builds approvals/{id}/{decision} for approve and reject."),
    ("POST", r"/ask-ai/plan$", "api_only",
     "Dry-run plan preview for API and MCP clients; the Ask AI screen plans inside a chat session."),
    ("GET", r"/ask-ai/integrations$", "api_only",
     "Connector readiness for API clients; the Ask AI screen reads the same facts from its capabilities call."),

    # --- Downloads and files that other screens link to by URL from a response payload
    ("GET", r"^/api/v1/cro/artifacts/\{content_hash\}$", "api_only",
     "Evidence file (screenshot, DOM snapshot) served by hash; CRO evidence payloads link to it directly."),

    # --- Privacy
    ("GET", r"^/api/v1/enterprise/privacy/dsar/\{subject_id\}/export$", "screen",
     "Organisation > Visitor privacy requests (features/organisation/VisitorPrivacyPanel.tsx) calls `${path}/export`."),

    # --- Public tools
    ("POST", r"^/api/v1/tools/llms-txt-validator$", "screen",
     "Free tools page (features/tools/ToolsPage.tsx) posts to /tools/${tool}."),
    ("POST", r"^/api/v1/tools/llms-txt-generator$", "api_only",
     "Stateless generator for API users; in the app, AI files (features/ai-files) generates and releases llms.txt per project."),

    # --- Findings
    ("POST", r"^/api/v1/findings/\{finding_id\}/retest$", "api_only",
     "Live re-check of a finding for API users; in the app, 'Verify the fix' on the finding does this."),

    # --- Lists a screen already gets another way
    ("GET", r"^/api/v1/geo-pipeline/tracked-domains$", "api_only",
     "Domain list for GEO pipeline API users; in the app every project is a tracked domain."),
    ("GET", r"^/api/v1/integrations-center/slack/\{cid\}/channels$", "api_only",
     "The Slack alert form reads channels from the connection's discovery data in the overview call."),
]
