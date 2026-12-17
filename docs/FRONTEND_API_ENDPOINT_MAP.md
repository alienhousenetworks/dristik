# Backend API endpoints and the frontend

Every backend API operation, what it returns, and which frontend code calls it. Endpoints that exist on the backend but no screen calls are listed too, so gaps are visible.

Generated on 2026-12-16 from the running FastAPI app's route table and OpenAPI schema, matched against every API call in `frontend/src` (tests excluded). **Full endpoint inventory refreshed on 2026-12-17 (1288 live OpenAPI operations across 1155 paths — see [Complete Endpoint Inventory](#complete-endpoint-inventory) below).** Paths below are relative to `/api/v1` unless they start with `/` outside it (root routes such as `/health`).

## Summary

| | Operations | Share |
|---|---:|---:|
| Called by a frontend screen | 920 | 74% |
| Reachable only through the generic **More capabilities** explorer (`/explore`), no dedicated screen | 191 | 15% |
| **Not reachable from the frontend at all** | 65 | 5% |
| Not meant for the UI (webhooks, OAuth callbacks, public/SDK ingestion, MCP, health, docs) | 67 | 5% |
| **Total distinct operations** | **1243** | |

- The backend also registers **1 legacy aliases** under `/api/...` (no version). Each is a hidden copy of an `/api/v1/...` route and is not listed again here. The frontend only uses `/api/v1` (`frontend/src/api/client.ts`).
- 1252 more operations are root-level copies (`/connect/...`, `/ai-connections/...`, `/mcp`, `/capabilities`) of `/api/v1` routes, mounted for external AI clients. They are merged into one row each.
- 1118 API call references were found in the frontend (helper calls counted once per path they build). Every one of them resolves to a real backend route and method; **no frontend call points at a missing endpoint**.
- "Output" is the success response declared in the OpenAPI schema. Where it says *no response model declared*, the route returns a plain dict; the "Frontend expects" column then shows the TypeScript type the screen reads it as.
- How matching works: path templates (`${projectId}`) are treated as parameters, shared helpers such as `useS(pid, '/overview')` are expanded to their full path, and the HTTP method must match. Page links (`<Link to="/audits/new">`) are not counted as calls.
- Limit: a URL the backend hands back inside a response (for example `extras.executive_deck_pptx` in the Five Books panel) is followed by the browser but cannot be seen in the frontend code, so such download routes may show as unused when a screen does link to them.

## Biggest gaps

Backend work that exists but has no way in from the product today, grouped by what a user would miss:

| Gap | Endpoints with no frontend caller |
|---|---|
| Root-level copies of AI connection and Connect routes, mounted for external AI clients (the product uses `/api/v1/connect/...`) | `/ai-connections/*`, `/connect/tasks/*`, `/connect/providers/*`, `/connect/chat`, `/connect/capabilities`, `/capabilities` |
| Scheduled GEO monitoring: schedules can be stored, but no worker runs them, so there is deliberately no create button | `POST /geo/monitoring/schedules` |
| Live progress streams other than the main audit stream (screens poll the audit record instead) | `/seo/audits/{id}/events`, `/seo/orchestrator/audits/{id}/events`, `/seo/audits/{id}/progress`, `/geo/audits/{id}/progress` |
| Older integration endpoints that the Integrations Center replaced | `/integrations/gsc/*`, `/integrations/ga4/*`, `/integrations/status`, `/integrations/keywords`, `/integrations/backlinks`, `/integrations/crux/{domain}`, `/integrations/telemetry/{domain}`, `/integrations/usage/budgets` |
| Served to crawlers, edge workers or browsers by URL, not called by a screen | `/axp/edge/*`, `/ai-files/serve/{name}`, `/analyses/{id}/visuals/...`, `/cro/artifacts/{hash}`, `/telemetry/firehose/{source_id}`, `/oauth2/register`, `/oauth2/revoke` |
| Ask AI internals owned by the separate Ask AI work | `/projects/{id}/ask-ai/sessions*`, `/projects/{id}/ask-ai/artifacts/{id}` |

The full lists are below, area by area.

## Coverage by area

| Area | Total | Used by a screen | Explorer only | Not in frontend | External/machine |
|---|---:|---:|---:|---:|---:|
| Universal AI Connect | 32 | 7 | 0 | 22 | 3 |
| First-Party Analytics & External Connectors | 9 | 0 | 0 | 9 | 0 |
| enterprise-integrations | 55 | 36 | 12 | 4 | 3 |
| Agent Pages Edge | 3 | 0 | 0 | 3 | 0 |
| Ask AI | 11 | 8 | 0 | 3 | 0 |
| Universal AI Connect Providers | 3 | 0 | 0 | 3 | 0 |
| GEO Enterprise Intelligence | 53 | 42 | 9 | 2 | 0 |
| Integration Hub | 18 | 16 | 0 | 2 | 0 |
| Projects | 113 | 103 | 8 | 2 | 0 |
| SEO Unified API | 23 | 15 | 6 | 2 | 0 |
| AI Crawler Telemetry Ingestion | 3 | 0 | 0 | 1 | 2 |
| AI Files Serve | 1 | 0 | 0 | 1 | 0 |
| AI Visibility: Sources | 23 | 20 | 2 | 1 | 0 |
| Agent Discovery | 2 | 0 | 0 | 1 | 1 |
| BI Explorer | 29 | 28 | 0 | 1 | 0 |
| CRO Enterprise Intelligence | 61 | 53 | 7 | 1 | 0 |
| Conversation Explorer & Query Fanout | 19 | 18 | 0 | 1 | 0 |
| Dristik Connect Chat | 1 | 0 | 0 | 1 | 0 |
| Enterprise Audit Contract | 13 | 10 | 2 | 1 | 0 |
| Root | 1 | 0 | 0 | 1 | 0 |
| SEO Orchestrator | 7 | 1 | 5 | 1 | 0 |
| Visual Intelligence & Events | 5 | 3 | 1 | 1 | 0 |
| analytics | 5 | 0 | 0 | 1 | 4 |
| .Well Known | 1 | 0 | 0 | 0 | 1 |
| AEO Intelligence | 3 | 3 | 0 | 0 | 0 |
| AI Connection Onboarding | 6 | 3 | 3 | 0 | 0 |
| AI Crawler Telemetry | 25 | 24 | 1 | 0 | 0 |
| AI Files | 24 | 23 | 1 | 0 | 0 |
| AI Readiness | 29 | 27 | 2 | 0 | 0 |
| AI Shopping | 37 | 37 | 0 | 0 | 0 |
| AI Visibility | 23 | 22 | 1 | 0 | 0 |
| AI Visibility: Geography | 11 | 10 | 1 | 0 | 0 |
| AI Visibility: Perception | 13 | 13 | 0 | 0 | 0 |
| Agency Pitch Workspaces | 23 | 22 | 0 | 0 | 1 |
| Agency White-Labeling | 3 | 3 | 0 | 0 | 0 |
| Agent Pages | 36 | 35 | 1 | 0 | 0 |
| Analyses | 48 | 29 | 19 | 0 | 0 |
| Audit Copilot | 1 | 1 | 0 | 0 | 0 |
| Auth | 14 | 12 | 1 | 0 | 1 |
| Brand Knowledge Vault | 33 | 33 | 0 | 0 | 0 |
| CRO Experimentation | 6 | 6 | 0 | 0 | 0 |
| Commercial product | 10 | 0 | 10 | 0 | 0 |
| Contact | 2 | 0 | 2 | 0 | 0 |
| Content & AEO Production Studio | 11 | 11 | 0 | 0 | 0 |
| Continuous Website Intelligence | 8 | 5 | 3 | 0 | 0 |
| Deep Crawls | 6 | 5 | 1 | 0 | 0 |
| Developer Sync Engine | 3 | 2 | 1 | 0 | 0 |
| Docs | 1 | 0 | 0 | 0 | 1 |
| Enterprise API Keys | 3 | 0 | 3 | 0 | 0 |
| Enterprise Audit Logs | 1 | 1 | 0 | 0 | 0 |
| Enterprise Intelligence | 16 | 6 | 8 | 0 | 2 |
| Enterprise Workspaces | 6 | 6 | 0 | 0 | 0 |
| Executive Reports | 24 | 21 | 3 | 0 | 0 |
| External Authority | 21 | 17 | 2 | 0 | 2 |
| GEO Content Studio | 42 | 40 | 2 | 0 | 0 |
| GEO KPI Analytics | 1 | 0 | 1 | 0 | 0 |
| GEO/AEO Pipeline | 25 | 4 | 20 | 0 | 1 |
| Health | 2 | 0 | 0 | 0 | 2 |
| Integrations | 1 | 0 | 0 | 0 | 1 |
| Keyword Intelligence & SERP Tracking | 8 | 8 | 0 | 0 | 0 |
| Live AI Citations | 3 | 0 | 3 | 0 | 0 |
| Managed Agency Fulfillment Desk | 5 | 5 | 0 | 0 | 0 |
| Module Reports | 2 | 1 | 1 | 0 | 0 |
| Off-Page Authority & AI Citation Campaigns | 6 | 6 | 0 | 0 | 0 |
| Openapi | 2 | 0 | 0 | 0 | 2 |
| Openapi.Json | 2 | 1 | 0 | 0 | 1 |
| Organizations | 5 | 4 | 1 | 0 | 0 |
| Outcome Tracking | 5 | 5 | 0 | 0 | 0 |
| Payments & Pricing | 10 | 5 | 4 | 0 | 1 |
| Platform Connectors | 28 | 1 | 12 | 0 | 15 |
| Platform Meta & Governance | 1 | 1 | 0 | 0 | 0 |
| Progressive Reports | 4 | 2 | 2 | 0 | 0 |
| Public Grader | 5 | 2 | 0 | 0 | 3 |
| Radar & Monthly Pulse | 5 | 4 | 1 | 0 | 0 |
| Real Performance Data | 4 | 2 | 2 | 0 | 0 |
| Recurring Audits | 3 | 3 | 0 | 0 | 0 |
| Redoc | 1 | 0 | 0 | 0 | 1 |
| Remediation & Universal Patches | 20 | 19 | 1 | 0 | 0 |
| SAML SSO | 8 | 5 | 0 | 0 | 3 |
| SCIM 2.0 provisioning | 16 | 3 | 0 | 0 | 13 |
| SEO & AI Search Tools | 6 | 5 | 1 | 0 | 0 |
| SEO Connectors | 4 | 1 | 3 | 0 | 0 |
| Strategic Commercial Intelligence | 15 | 12 | 3 | 0 | 0 |
| Streaming | 1 | 1 | 0 | 0 | 0 |
| System | 14 | 1 | 13 | 0 | 0 |
| Visitor Behaviour & Heatmaps | 3 | 2 | 1 | 0 | 0 |
| Workflows | 29 | 26 | 3 | 0 | 0 |
| oauth-metadata | 3 | 0 | 0 | 0 | 3 |
| platform | 16 | 14 | 2 | 0 | 0 |

## Endpoints that exist but the frontend does not call

These are working backend endpoints with no screen. Two kinds:

1. **Not reachable at all**: no screen and not in the explorer manifest. Nothing in the product can trigger them; only direct API clients can.
2. **Explorer only**: a user can run them from *More capabilities*, which renders a generic form and raw JSON, but no screen presents the result properly.

### 1. Not reachable from the frontend

#### AI Crawler Telemetry Ingestion (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/telemetry/firehose/{source_id}` | Firehose | JSON (no response model declared) |

#### AI Files Serve (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/ai-files/serve/{name}` | Serve | JSON (no response model declared) |

#### AI Visibility: Sources (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/ai-visibility/sources/events` | Classification Events | object (map) |

#### Agent Discovery (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/llms-full.txt (root, outside /api/v1)` | Llms Full Txt Endpoint | JSON (no response model declared) |

#### Agent Pages Edge (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/axp/edge/page/{version_id}` | Edge Page | JSON (no response model declared) |
| POST | `/axp/edge/resolve` | Edge Resolve | JSON (no response model declared) |
| GET | `/axp/edge/serve` | Edge Serve | JSON (no response model declared) |

#### Ask AI (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/ask-ai/artifacts/{artifact_id}` | Get Artifact | JSON (no response model declared) |
| POST | `/projects/{project_id}/ask-ai/sessions` | Create Session | JSON (no response model declared) |
| DELETE | `/projects/{project_id}/ask-ai/sessions/{session_id}` | Delete Session | JSON (no response model declared) |

#### BI Explorer (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/bi/reports/{report_id}` | Get Report | object (map) |

#### CRO Enterprise Intelligence (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/cro/artifacts/{content_hash}` | Get Lab Artifact | JSON (no response model declared) |

#### Conversation Explorer & Query Fanout (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| PATCH | `/projects/{project_id}/journeys/conversations/{cid}` | Edit Conversation | object (map) |

#### Dristik Connect Chat (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/connect/chat` | Chat With Connect | JSON (no response model declared) |

#### Enterprise Audit Contract (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/audits/{analysis_id}` | Get Canonical Audit Record | object (map) |

#### First-Party Analytics & External Connectors (9)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/integrations/backlinks` | Get Backlinks | JSON (no response model declared) |
| GET | `/integrations/crux/{domain}` | Get Crux Telemetry | object (map) |
| POST | `/integrations/ga4/connect` | Connect Ga4 | JSON (no response model declared) |
| GET | `/integrations/ga4/performance` | Get Ga4 Performance | `Ga4PerformanceSummary` {connected, property_id, domain, provenance, sessions_30d, engagement_rate, bounce_rate, avg_session_duration_sec, conversions_count, conversion_… |
| POST | `/integrations/gsc/connect` | Connect Gsc | JSON (no response model declared) |
| GET | `/integrations/gsc/performance` | Get Gsc Performance | object (map) |
| GET | `/integrations/keywords` | Get Keywords | JSON (no response model declared) |
| GET | `/integrations/status` | Get Integrations Status | object (map) |
| GET | `/integrations/telemetry/{domain}` | Get Domain Telemetry | object (map) |

#### GEO Enterprise Intelligence (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/geo/audits/{audit_id}/progress` | Stream Geo Progress | JSON (no response model declared) |
| POST | `/geo/monitoring/schedules` | Create Monitoring Schedule | object (map) |

#### Integration Hub (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/integrations/connections/{integration_id}` | Get Connection | object (map) |
| GET | `/integrations/usage/budgets` | Get Budgets | object (map) |

#### Projects (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/projects/{project_id}/ai-crawlers/logs` | Upload Crawler Log | object (map) |
| GET | `/projects/{project_id}/layout` | Get Layout | object (map) |

#### Root (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/ (root, outside /api/v1)` | Root | JSON (no response model declared) |

#### SEO Orchestrator (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/seo/orchestrator/audits/{audit_id}/events` | Stream Audit Events | JSON (no response model declared) |

#### SEO Unified API (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/seo/audits/{audit_id}/events` | Stream Unified Audit Events | JSON (no response model declared) |
| GET | `/seo/audits/{audit_id}/progress` | Get Audit Progress | object (map) |

#### Universal AI Connect (22)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/ai-connections` | List Ai Connections | JSON (no response model declared) |
| POST | `/ai-connections` | Create Ai Connection | JSON (no response model declared) |
| DELETE | `/ai-connections/cleanup-revoked` | Cleanup Revoked Connections | JSON (no response model declared) |
| POST | `/ai-connections/validate` | Validate Ai Connection | JSON (no response model declared) |
| DELETE | `/ai-connections/{connection_id}` | Delete Ai Connection | JSON (no response model declared) |
| GET | `/ai-connections/{connection_id}/activity` | Get Ai Connection Activity | JSON (no response model declared) |
| POST | `/ai-connections/{connection_id}/revoke` | Revoke Ai Connection | JSON (no response model declared) |
| POST | `/ai-connections/{connection_id}/rotate` | Rotate Ai Connection | JSON (no response model declared) |
| POST | `/ai-connections/{connection_id}/test-message` | Test Ai Connection Message | JSON (no response model declared) |
| GET | `/capabilities` | List Capabilities | JSON (no response model declared) |
| POST | `/connect/ai-connections` | Create Ai Connection | JSON (no response model declared) |
| POST | `/connect/ai-connections/validate` | Validate Ai Connection | JSON (no response model declared) |
| GET | `/connect/artifacts/{artifact_id}` | Get Artifact | JSON (no response model declared) |
| GET | `/connect/capabilities` | List Capabilities | JSON (no response model declared) |
| GET | `/connect/connections` | List Connections | JSON (no response model declared) |
| POST | `/connect/connections` | Create Connection | JSON (no response model declared) |
| GET | `/connect/tasks` | List Tasks | JSON (no response model declared) |
| POST | `/connect/tasks` | Create Task | JSON (no response model declared) |
| GET | `/connect/tasks/{task_id}` | Get Task | JSON (no response model declared) |
| POST | `/connect/tasks/{task_id}/artifacts` | Upload Artifact | JSON (no response model declared) |
| POST | `/connect/tasks/{task_id}/execute-audit` | Execute Task Audit | JSON (no response model declared) |
| POST | `/connect/tasks/{task_id}/messages` | Send Message | JSON (no response model declared) |

#### Universal AI Connect Providers (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/connect/providers` | List Providers | JSON (no response model declared) |
| POST | `/connect/providers` | Create Provider | JSON (no response model declared) |
| POST | `/connect/providers/{provider_id}/invoke` | Invoke Provider | JSON (no response model declared) |

#### Visual Intelligence & Events (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/analyses/{analysis_id}/visuals/{page_hash}/{capture_id}` | Get Visual Capture Manifest | JSON (no response model declared) |

#### analytics (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/analytics/platform-capabilities` | Get Builtin Platform Capabilities | JSON (no response model declared) |

#### enterprise-integrations (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/integrations-center/connections/{cid}` | Connection | object (map) |
| GET | `/integrations-center/slack/{cid}/channels` | Slack Channels | object (map) |
| POST | `/oauth2/register` | Register | JSON (no response model declared) |
| POST | `/oauth2/revoke` | Revoke | JSON (no response model declared) |

### 2. Explorer only (no dedicated screen)

The *More capabilities* page (`/explore`, and `/workspace/explore` for workspace items) can run these: it builds a form from the endpoint's parameters and shows the result as a generic table or field list. It works, but it knows nothing about what the data means, so there are no charts, explanations or follow-up actions.

Each endpoint below has a verdict:

- **Needs a real screen**: a client or analyst acts on this, so it belongs in a purpose-built view. Priority 1 drives client results (fixing, verifying, measuring, experiments); priority 2 is an important workflow; priority 3 is nice to have.
- **Fine in the explorer**: staff administration, raw internals, machine feeds, specialist tools, or a duplicate of something a screen already covers.

| Verdict | Endpoints |
|---|---:|
| Needs a real screen, priority 1 (drives client results) | 0 |
| Needs a real screen, priority 2 (important workflow) | 0 |
| Needs a real screen, priority 3 (nice to have) | 0 |
| Fine in the explorer | 191 |

#### Fine in the explorer (191)

| Why it can stay | Endpoints |
|---|---|
| Staff / internal administration; the explorer is the right place | POST `/commercial/economics/margin`<br>POST `/commercial/economics/verified-remediations`<br>GET `/commercial/engines`<br>POST `/commercial/integrity/seal`<br>POST `/commercial/integrity/verify`<br>POST `/commercial/measurement/assess`<br>POST `/commercial/outcomes/flywheel`<br>GET `/commercial/plans/hypotheses`<br>POST `/commercial/remediation/policy`<br>POST `/commercial/workflow`<br>GET `/contact`<br>GET `/orgs`<br>GET `/payments/config`<br>POST `/payments/credits/admin-grant`<br>GET `/payments/tiers`<br>POST `/payments/verify-payment`<br>POST `/system/maintenance/cleanup`<br>POST `/system/maintenance/expire-sessions`<br>GET `/system/organizations`<br>DELETE `/system/organizations/{org_id}`<br>GET `/system/organizations/{org_id}`<br>PATCH `/system/organizations/{org_id}/active`<br>PATCH `/system/organizations/{org_id}/plan`<br>GET `/system/plans`<br>GET `/system/scheduler/status`<br>POST `/system/scheduler/trigger`<br>POST `/system/users/{user_id}/deactivate`<br>POST `/system/users/{user_id}/password`<br>POST `/system/users/{user_id}/restore` |
| Alternate SEO audit pipeline entry points; the main audit flow is used instead | POST `/seo/audits`<br>GET `/seo/audits/{audit_id}/agents`<br>GET `/seo/audits/{audit_id}/evidence`<br>GET `/seo/connectors/{provider_id}`<br>POST `/seo/connectors/{provider_id}/connect`<br>POST `/seo/connectors/{provider_id}/disconnect`<br>POST `/seo/orchestrator/audits`<br>POST `/seo/orchestrator/audits/{audit_id}/cancel`<br>POST `/seo/orchestrator/audits/{audit_id}/resume`<br>GET `/seo/orchestrator/audits/{audit_id}/status` |
| Machine feed for Power BI / OData; shown as a URL in BI settings, not a screen | GET `/bi-feeds/v1/datasets`<br>GET `/bi-feeds/v1/datasets/{key}/schema`<br>GET `/bi-feeds/v1/odata/{project_id}`<br>GET `/bi-feeds/v1/odata/{project_id}/`<br>GET `/bi-feeds/v1/odata/{project_id}/$metadata`<br>GET `/bi-feeds/v1/odata/{project_id}/{entity_set}`<br>GET `/bi-feeds/v1/projects`<br>GET `/bi-feeds/v1/projects/{project_id}/datasets/{key}/rows`<br>GET `/bi-feeds/v1/whoami` |
| Engine building block with machine input; covered by GEO prompts, readiness and crawler-access screens | POST `/geo-pipeline/access-diagnostics`<br>POST `/geo-pipeline/demand-mine`<br>POST `/geo-pipeline/fanout-cluster`<br>POST `/geo-pipeline/persona-fanout`<br>POST `/geo-pipeline/remediation-pack`<br>POST `/geo-pipeline/sro/analyze`<br>POST `/geo-pipeline/sro/bulk` |
| Raw data-warehouse tables; useful for analysts, not a client screen | GET `/projects/{project_id}/warehouse/ads`<br>GET `/projects/{project_id}/warehouse/keywords`<br>POST `/projects/{project_id}/warehouse/keywords/lookup`<br>GET `/projects/{project_id}/warehouse/link-intersect`<br>GET `/projects/{project_id}/warehouse/links`<br>GET `/projects/{project_id}/warehouse/rankings`<br>GET `/projects/{project_id}/warehouse/stats` |
| Re-running pieces of the pipeline; operator action | POST `/analyses/{analysis_id}/dynamic-sandbox`<br>POST `/analyses/{analysis_id}/nodes/{node_id}/run`<br>POST `/analyses/{analysis_id}/pillars/{pillar_key}/run`<br>POST `/analyses/{analysis_id}/re-query`<br>POST `/analyses/{analysis_id}/run-all`<br>GET `/analyses/{analysis_id}/run-all/quote`<br>POST `/analyses/{analysis_id}/sections/{section_id}/run` |
| Second API over the same connector store the Integration Hub screen already manages (/integrations/connections) | GET `/connectors`<br>POST `/connectors/connect`<br>DELETE `/connectors/{integration_id}`<br>PUT `/connectors/{integration_id}/credentials`<br>POST `/connectors/{integration_id}/reconnect`<br>POST `/connectors/{integration_id}/refresh`<br>POST `/connectors/{integration_id}/revoke` |
| Specialist GEO research tools; power users only | POST `/geo-pipeline/controlled-retrieval`<br>POST `/geo-pipeline/crawler-logs/analyze`<br>POST `/geo-pipeline/draft-lint`<br>POST `/geo-pipeline/manual-samples/import`<br>GET `/geo-pipeline/rank-signal/catalog`<br>POST `/geo-pipeline/rank-signal/run`<br>POST `/geo-pipeline/verification/declarative-check` |
| Operations and diagnostics for staff | GET `/continuous-intelligence/entitlement`<br>GET `/enterprise/ops/connectors-health`<br>POST `/enterprise/ops/dlq/{dlq_id}/replay`<br>GET `/enterprise/ops/metrics`<br>GET `/enterprise/readiness-34`<br>POST `/enterprise/reconciliation/evaluate` |
| Raw audit internals; evidence is already shown inside findings | GET `/analyses/{analysis_id}/checkpoints`<br>GET `/analyses/{analysis_id}/evidence`<br>GET `/analyses/{analysis_id}/ki-graph`<br>GET `/analyses/{analysis_id}/manifest`<br>GET `/analyses/{analysis_id}/twin`<br>GET `/analyses/{analysis_id}/visual_intelligence` |
| Already covered by the Integrations Center screens; raw reads | GET `/integrations-center/connections`<br>GET `/integrations-center/records/{entity}`<br>GET `/integrations-center/usage`<br>GET `/platform/canonical-url`<br>GET `/platform/executions/{source}/{eid}` |
| Developer-level connector inspection and raw actions | GET `/connectors/audit-events`<br>GET `/connectors/registry`<br>POST `/connectors/{integration_id}/actions`<br>GET `/connectors/{integration_id}/discover`<br>GET `/connectors/{integration_id}/resources/{resource}` |
| Takes machine-made evaluation runs as input; GEO audits compute these from stored observations | POST `/geo-pipeline/detect-displacements`<br>POST `/geo-pipeline/offpage-network`<br>POST `/geo-pipeline/sentiment-audit`<br>POST `/geo-pipeline/share-of-model`<br>POST `/geo-pipeline/verify-attribution` |
| Older citation tracker; observed citations live in GEO workspace > Citations & Sources | GET `/intelligence/ai-citations`<br>POST `/intelligence/ai-citations/dynamic-sandbox-100`<br>GET `/intelligence/ai-citations/live`<br>POST `/intelligence/ai-citations/query-bank` |
| Profile is created with the CRO audit; goal and test records come back in the audit's lists and on creation | GET `/cro/browser-tests/{test_id}`<br>GET `/cro/browser-tests/{test_id}/results`<br>POST `/cro/business-profiles/create`<br>GET `/cro/goals/{goal_id}` |
| Detail lookups; GEO sections list findings and the fix plan lists tasks | GET `/geo-analytics`<br>GET `/geo/findings/{finding_id}`<br>GET `/geo/findings/{finding_id}/tasks` |
| Duplicate of Integrations Center > API keys (/integrations-center/api-keys) | GET `/auth/api-keys`<br>POST `/auth/api-keys`<br>DELETE `/auth/api-keys/{key_id}` |
| Staged AI replies held for review; pairing (handshake) is on Integrations > MCP & Developer | POST `/connect/ai-onboarding/response`<br>GET `/connect/ai-onboarding/submissions`<br>GET `/connect/ai-onboarding/submissions/{submission_id}` |
| Canonical raw records; the report screens already present them | GET `/audits/{analysis_id}/evidence`<br>GET `/audits/{analysis_id}/findings` |
| Detail records already reachable from their list screens | GET `/projects/{project_id}/crawler-telemetry/batches/{batch_id}`<br>GET `/projects/{project_id}/readiness/queue/{rec_id}` |
| Duplicate of the remediation assign / re-test history the finding drawer uses | POST `/analyses/{analysis_id}/findings/{finding_id}/assign`<br>GET `/analyses/{analysis_id}/findings/{finding_id}/retest-history` |
| Duplicate: outreach meta carries the authorisation; prospect detail carries its history | GET `/projects/{project_id}/outreach/authorisation`<br>GET `/projects/{project_id}/outreach/prospects/{prospect_id}/history` |
| Duplicate: profile and run lists carry full records | GET `/continuous-intelligence/profiles/{profile_id}`<br>GET `/continuous-intelligence/runs/{run_id}` |
| Duplicate: the GEO experiment list returns full records | GET `/geo/experiments/{experiment_id}`<br>GET `/geo/experiments/{experiment_id}/results` |
| Duplicate: the connection list carries capabilities for every platform | GET `/geo/platforms/available`<br>GET `/geo/platforms/capabilities` |
| Duplicate: the sources dashboard and opportunity list carry these records | GET `/projects/{project_id}/ai-visibility/opportunities/{opportunity_id}`<br>GET `/projects/{project_id}/ai-visibility/sources/editorial-opportunities` |
| Editor validation and raw audit log | GET `/projects/{project_id}/workflows-audit`<br>POST `/projects/{project_id}/workflows/{workflow_id}/validate` |
| Grouping only; every task in a pack is on the Task board | GET `/cro/remediation/packs`<br>GET `/geo/remediation/packs` |
| Linked: Report workspace > PDFs > Reports by area | GET `/reports/{analysis_id}/sections/{section_key}/pdf`<br>GET `/reports/{analysis_id}/sections/{section_key}/pptx` |
| Linked: the report list downloads via /download; this returns the same record | GET `/cro/reports/{report_id}`<br>GET `/geo/reports/{report_id}` |
| Per-subphase contract JSON/PDF; internal | GET `/analyses/{analysis_id}/phases/{phase_id}/subphases/{subphase_id}/json`<br>GET `/analyses/{analysis_id}/phases/{phase_id}/subphases/{subphase_id}/pdf` |
| Status / catalogue reads | GET `/integrations/performance/status`<br>GET `/tools/weekly-checkin` |
| Takes raw page data from another tool; no user-facing input | POST `/seo/content-brief/generate`<br>POST `/seo/drift/compare` |
| Agent accuracy calibration; internal quality metric | GET `/analyses/calibration` |
| Duplicate of /seo/orchestrator/audits/{id}/link-graph used by SEO > Links | GET `/seo/orchestrator/reports/{audit_id}/internal-link-graph` |
| Duplicate: the 7/30/90-day roadmap tab reads the same plan from the report | GET `/analyses/{analysis_id}/remediation` |
| Duplicate: the CRO experiment page already shows latest_result | GET `/cro/experiments/{experiment_id}/results` |
| Duplicate: the Deep Crawls list returns the same record and is what the panel polls | GET `/deep-crawls/{job_id}` |
| Duplicate: the citation dashboard lists the latest assessment per question | GET `/projects/{project_id}/readiness/citation/assessments` |
| Duplicate: the jobs list on SEO > Backlinks carries each job | GET `/external-authority/jobs/{job_id}` |
| Duplicate: the preview screen downloads the file from the release it already holds | GET `/projects/{project_id}/ai-files/releases/{release_id}/files/{name}` |
| Duplicate: the subscription list carries full records | GET `/radar/subscriptions/{subscription_id}` |
| Duplicate: version records carry their markdown and JSON-LD | GET `/projects/{project_id}/agent-pages/versions/{version_id}/preview` |
| Endpoint passes no pages or results to the engine, so it can only return an empty report; GEO > Citation Gaps uses audit data | POST `/geo-pipeline/citation-gap` |
| Enterprise backlink store with no list screen; disavow decisions are made in Backlinks > Audit (disavow.txt) | POST `/enterprise/backlinks/{backlink_id}/disavow-review` |
| In-memory only (lost on restart); 'What changed since an earlier audit' uses score-diff | GET `/analyses/{analysis_id}/timeline` |
| Linked: CRO behaviour panel renders the heatmap_url the server returns | GET `/analyses/{analysis_id}/behavior/heatmap` |
| Linked: Node Inspector > Output artifacts (View / Download) | GET `/projects/{project_id}/workflows-artifacts/{artifact_id}` |
| Linked: SEO History > Client reports downloads | GET `/seo/monthly-reports/{report_id}` |
| Location registry lookup used by filters; reference data | GET `/projects/{project_id}/ai-visibility/geo/registry` |
| Module report index; report buttons already cover the main ones | GET `/projects/{project_id}/reports/modules` |
| Older benchmark matrix; Intelligence > Competitors uses suggestions, report and live benchmark | GET `/intelligence/competitors` |
| Onboarding status is already shown on the project dashboard | GET `/projects/{project_id}/onboarding` |
| Parallel brand-fact store; Brand Vault claims are the approved source of truth | POST `/geo/entities/approve` |
| Preview text only; real changes ship through patch apply with the GitHub connector | POST `/remediation/github/create-pr` |
| Programmable Search results, not rankings; rank tracking covers positions | GET `/integrations/performance/google-search` |
| Public contact form submission; not a workspace screen | POST `/contact` |
| QA data behind the deck and SEO book, not a reader-facing view | GET `/reports/{analysis_id}/seo/enterprise` |
| Raw audit snapshot; internal | GET `/analyses/{analysis_id}/snapshots/{snapshot_id}` |
| Raw visual capture data | GET `/analyses/{analysis_id}/visuals/{page_hash}` |
| Sales calculator with a fixed Dristik price and canned text; client ROI comes from measured outcomes | POST `/remediation/roi-estimate` |
| Session plumbing called by the client, not by a person | POST `/auth/refresh` |
| Settings are already edited (PUT) from a screen; the read is covered by that screen's load | GET `/projects/{project_id}/ai-visibility/settings` |
| Stand-alone policy check that saves nothing; the real rollout (promote) enforces rollback plan and guardrails | POST `/enterprise/experiments/{experiment_id}/authorize-rollout` |
| Superseded by GEO > Prompts > Try a question now and GEO audits | GET `/intelligence/geo-benchmark` |
| Superseded by audit overview > What changed (score-diff between two audits) | GET `/enterprise/history/compare` |
| Superseded: Integrations > Connect now mirrors authority keys into this pipeline | POST `/external-authority/connect` |

## Endpoints the frontend calls

### AEO Intelligence (3)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/reports/{analysis_id}/aeo-analytics` | JSON (no response model declared) | `AeoAnalyticsPayload` | `features/deliverables/SectionReportsPanel.tsx:46`, `features/aeo/useAeoWorkspaceData.ts:33` |
| GET | `/reports/{analysis_id}/aeo-analytics/history` | JSON (no response model declared) | `AeoHistoryPayload` | `features/aeo/useAeoWorkspaceData.ts:47` |
| GET | `/reports/{analysis_id}/aeo-intelligence` | JSON (no response model declared) | `AeoIntelligencePayload` | `features/deliverables/SectionReportsPanel.tsx:46`, `features/aeo/useAeoWorkspaceData.ts:40` |

### AI Connection Onboarding (3)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/connect/ai-onboarding/handshake/{connection_id}` | JSON (no response model declared) | `{ handshake_status?: string; ping?: { success: boolean; error?: string } }` | `features/integrations/AiConnectionsPanel.tsx:265` |
| POST | `/connect/ai-onboarding/kit` | JSON (no response model declared) | `Kit` | `features/integrations/AiConnectionsPanel.tsx:104` |
| POST | `/connect/ai-onboarding/prompt` | JSON (no response model declared) | `{ prompt: string }` | `features/integrations/AiConnectionsPanel.tsx:245` |

### AI Crawler Telemetry (24)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/crawler-telemetry/alerts` | object (map) | `{ alerts: Alert[]; rules: Record<string, string>; thresholds: Record<string, number> }` | `features/crawler-telemetry/api.ts:160` |
| POST | `/projects/{project_id}/crawler-telemetry/alerts/evaluate` | object (map) | `Record<string, never>` | `features/crawler-telemetry/OperationsViews.tsx:248` |
| POST | `/projects/{project_id}/crawler-telemetry/alerts/{alert_id}/{action}` | object (map) | `{ id: string; action: string }` | `features/crawler-telemetry/OperationsViews.tsx:247` |
| GET | `/projects/{project_id}/crawler-telemetry/batches` | object (map) | `{ batches: Batch[] }` | `features/crawler-telemetry/api.ts:158` |
| GET | `/projects/{project_id}/crawler-telemetry/bots` | object (map) | `{ bots: BotDetail[]; intents: { intent: Intent; label: string }[] }` | `features/crawler-telemetry/api.ts:144` |
| GET | `/projects/{project_id}/crawler-telemetry/errors` | object (map) | `Errors` | `features/crawler-telemetry/api.ts:152` |
| GET | `/projects/{project_id}/crawler-telemetry/events` | object (map) | `{ events: CtEvent[]; total: number }` | `features/crawler-telemetry/api.ts:155` |
| GET | `/projects/{project_id}/crawler-telemetry/events/{event_id}` | object (map) | `EventDetail` | `features/crawler-telemetry/api.ts:156` |
| GET | `/projects/{project_id}/crawler-telemetry/meta` | object (map) | `Meta` | `features/crawler-telemetry/api.ts:142` |
| GET | `/projects/{project_id}/crawler-telemetry/performance` | object (map) | `Performance` | `features/crawler-telemetry/api.ts:153` |
| GET | `/projects/{project_id}/crawler-telemetry/settings` | object (map) | `CtSettings` | `features/crawler-telemetry/api.ts:161` |
| PUT | `/projects/{project_id}/crawler-telemetry/settings` | object (map) | `Partial<CtSettings>` | `features/crawler-telemetry/AnalysisViews.tsx:157`, `features/crawler-telemetry/OperationsViews.tsx:249` |
| GET | `/projects/{project_id}/crawler-telemetry/sources` | object (map) | `{ sources: Source[]; providers: Record<Provider, string> }` | `features/crawler-telemetry/api.ts:157` |
| POST | `/projects/{project_id}/crawler-telemetry/sources` | object (map) | `Record<string, unknown>, CreatedSource` | `features/crawler-telemetry/OperationsViews.tsx:27` |
| DELETE | `/projects/{project_id}/crawler-telemetry/sources/{source_id}` | object (map) | `{ id: string }` | `features/crawler-telemetry/OperationsViews.tsx:90` |
| PATCH | `/projects/{project_id}/crawler-telemetry/sources/{source_id}` | object (map) | `{ id: string; status: string }` | `features/crawler-telemetry/OperationsViews.tsx:88` |
| POST | `/projects/{project_id}/crawler-telemetry/sources/{source_id}/pull` | object (map) | `{ id: string }, { files: number; errors: string[]; status: string }` | `features/crawler-telemetry/OperationsViews.tsx:91` |
| POST | `/projects/{project_id}/crawler-telemetry/sources/{source_id}/rotate` | object (map) | `{ id: string }, { token: string }` | `features/crawler-telemetry/OperationsViews.tsx:89` |
| POST | `/projects/{project_id}/crawler-telemetry/sources/{source_id}/upload` | object (map) | `{ id: string; file: File }, { status: string; stored: number }` | `features/crawler-telemetry/OperationsViews.tsx:92` |
| GET | `/projects/{project_id}/crawler-telemetry/summary` | object (map) | `Summary` | `features/crawler-telemetry/api.ts:143` |
| GET | `/projects/{project_id}/crawler-telemetry/timeline` | object (map) | `Timeline` | `features/crawler-telemetry/api.ts:147` |
| GET | `/projects/{project_id}/crawler-telemetry/urls` | object (map) | `{ total: number; urls: UrlRow[] }` | `features/crawler-telemetry/api.ts:149` |
| GET | `/projects/{project_id}/crawler-telemetry/urls/detail` | object (map) | `UrlDetail` | `features/crawler-telemetry/api.ts:151` |
| GET | `/projects/{project_id}/crawler-telemetry/verification` | object (map) | `VerificationStatus` | `features/crawler-telemetry/api.ts:145` |

### AI Files (23)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/ai-files/deploy/{target}/instructions` | object (map) | `Instructions` | `features/ai-files/api.ts:114` |
| POST | `/projects/{project_id}/ai-files/deploy/{target}/redeploy` | object (map) | `{ target: string }` | `features/ai-files/DeployViews.tsx:81` |
| GET | `/projects/{project_id}/ai-files/deployments` | object (map) | `{ deployments: Deployment[]; keys: PullKey[] }` | `features/ai-files/api.ts:113` |
| GET | `/projects/{project_id}/ai-files/integrations` | object (map) | `{ integrations: Integration[] }` | `features/ai-files/api.ts:115` |
| POST | `/projects/{project_id}/ai-files/keys` | object (map) | `{ label: string }, { key: string }` | `features/ai-files/DeployViews.tsx:79` |
| DELETE | `/projects/{project_id}/ai-files/keys/{key_id}` | object (map) | `{ id: string }` | `features/ai-files/DeployViews.tsx:80` |
| GET | `/projects/{project_id}/ai-files/meta` | object (map) | `Meta` | `features/ai-files/api.ts:106` |
| GET | `/projects/{project_id}/ai-files/overview` | object (map) | `Overview` | `features/ai-files/api.ts:107` |
| GET | `/projects/{project_id}/ai-files/policy` | object (map) | `PolicyEval & { source: string; live_robots_txt: string \| null }` | `features/ai-files/api.ts:109` |
| POST | `/projects/{project_id}/ai-files/policy/preview` | object (map) | `PolicyEval` | `features/ai-files/api.ts:103` |
| GET | `/projects/{project_id}/ai-files/releases` | object (map) | `{ releases: ReleaseLight[]; published_release_id: string \| null }` | `features/ai-files/api.ts:110` |
| POST | `/projects/{project_id}/ai-files/releases` | object (map) | `{ note?: string }, Release`, `{ policy: Policy; note?: string }, Release` | `features/ai-files/GeneratorViews.tsx:38`, `features/ai-files/PolicyViews.tsx:63` |
| GET | `/projects/{project_id}/ai-files/releases/{a}/diff/{b}` | object (map) | `Diff` | `features/ai-files/api.ts:112` |
| GET | `/projects/{project_id}/ai-files/releases/{release_id}` | object (map) | `Release` | `features/ai-files/api.ts:111` |
| POST | `/projects/{project_id}/ai-files/releases/{release_id}/approve` | object (map) | `{ note: string; acknowledge_conflicts: boolean }` | `features/ai-files/ReleaseViews.tsx:96` |
| POST | `/projects/{project_id}/ai-files/releases/{release_id}/publish` | object (map) | `Record<string, never>` | `features/ai-files/ReleaseViews.tsx:98` |
| POST | `/projects/{project_id}/ai-files/releases/{release_id}/reject` | object (map) | `{ note: string }` | `features/ai-files/ReleaseViews.tsx:97` |
| POST | `/projects/{project_id}/ai-files/releases/{release_id}/rollback` | object (map) | `{ id: string }` | `features/ai-files/ReleaseViews.tsx:157` |
| GET | `/projects/{project_id}/ai-files/settings` | object (map) | `Settings` | `features/ai-files/api.ts:108` |
| PUT | `/projects/{project_id}/ai-files/settings` | object (map) | `Partial<Settings>`, `Partial<Settings> & { targets: Record<string, TargetCfg> }` | `features/ai-files/GeneratorViews.tsx:37`, `features/ai-files/DeployViews.tsx:78` |
| POST | `/projects/{project_id}/ai-files/validate` | object (map) | `Record<string, never>, Validation` | `features/ai-files/ReleaseViews.tsx:234` |
| GET | `/projects/{project_id}/ai-files/validations` | object (map) | `{ validations: Validation[] }` | `features/ai-files/api.ts:116` |
| POST | `/projects/{project_id}/ai-files/webhook-secret` | object (map) | `Record<string, never>, { secret: string }` | `features/ai-files/DeployViews.tsx:19` |

### AI Readiness (27)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/readiness/bulk` | list of object (map) | `Batch[]` | `features/readiness/api.ts:148` |
| POST | `/projects/{project_id}/readiness/bulk` | object (map) | `{ source: string; urls?: string[]; limit: number }, Batch` | `features/readiness/GradeViews.tsx:123` |
| GET | `/projects/{project_id}/readiness/bulk/{batch_id}` | object (map) | `Batch` | `features/readiness/api.ts:149` |
| GET | `/projects/{project_id}/readiness/citation` | object (map) | `CitationDashboard` | `features/readiness/api.ts:150` |
| POST | `/projects/{project_id}/readiness/citation/assess` | object (map) | `Record<string, unknown>, Assessment` | `features/readiness/CitationViews.tsx:32` |
| GET | `/projects/{project_id}/readiness/citation/assessments/{assessment_id}` | object (map) | `Assessment` | `features/readiness/api.ts:151` |
| GET | `/projects/{project_id}/readiness/citation/cited` | object (map) | `Cited` | `features/readiness/CitedPages.tsx:17` |
| GET | `/projects/{project_id}/readiness/compare` | list of object (map) | `{ comparison_id: string; prompt_id: string \| null; prompt_text: string; created_at: str… | `features/readiness/api.ts:152` |
| POST | `/projects/{project_id}/readiness/compare` | object (map) | `Record<string, unknown>, Comparison` | `features/readiness/CitationViews.tsx:211` |
| GET | `/projects/{project_id}/readiness/compare/{comparison_id}` | object (map) | `Comparison` | `features/readiness/api.ts:153` |
| POST | `/projects/{project_id}/readiness/drafts` | object (map) | `Record<string, unknown>, DraftResult` | `features/readiness/GradeViews.tsx:291` |
| POST | `/projects/{project_id}/readiness/grade` | object (map) | `{ url: string }, Grade` | `features/readiness/GradeViews.tsx:69` |
| GET | `/projects/{project_id}/readiness/grades` | list of object (map) | `GradeLight[]` | `features/readiness/api.ts:145` |
| GET | `/projects/{project_id}/readiness/grades/{grade_id}` | object (map) | `Grade` | `features/readiness/api.ts:146` |
| GET | `/projects/{project_id}/readiness/grades/{grade_id}/evidence` | object (map) | `Evidence` | `features/readiness/api.ts:147` |
| POST | `/projects/{project_id}/readiness/grades/{grade_id}/reproduce` | object (map) | `void, Reproduce` | `features/readiness/GradeViews.tsx:218` |
| GET | `/projects/{project_id}/readiness/grades/{grade_id}/source` | JSON (no response model declared) | — | `features/readiness/InsightViews.tsx:81` |
| GET | `/projects/{project_id}/readiness/meta` | object (map) | `Meta` | `features/readiness/api.ts:142` |
| GET | `/projects/{project_id}/readiness/model` | object (map) | `ModelOverview` | `features/readiness/api.ts:154` |
| POST | `/projects/{project_id}/readiness/model/train` | object (map) | `void, unknown` | `features/readiness/CitationViews.tsx:145` |
| GET | `/projects/{project_id}/readiness/overview` | object (map) | `Overview` | `features/readiness/api.ts:143` |
| GET | `/projects/{project_id}/readiness/pages` | list of object (map) | `GradeLight[]` | `features/readiness/api.ts:144` |
| GET | `/projects/{project_id}/readiness/queue` | object (map) | `{ items: Rec[]; counts: Overview['queue'] }` | `features/readiness/api.ts:156` |
| GET | `/projects/{project_id}/readiness/queue/export.csv` | JSON (no response model declared) | — | `features/readiness/InsightViews.tsx:149` |
| PATCH | `/projects/{project_id}/readiness/queue/{rec_id}` | object (map) | `{ status?: string; note?: string; assignee?: string }, Rec` | `features/readiness/InsightViews.tsx:184` |
| POST | `/projects/{project_id}/readiness/queue/{rec_id}/recheck` | object (map) | `void, Rec` | `features/readiness/InsightViews.tsx:185` |
| GET | `/projects/{project_id}/readiness/trends` | object (map) | `{ series: TrendRow[]; citation?: { at: string; prompt: string; score: number \| null; as… | `features/readiness/api.ts:155` |

### AI Shopping (37)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/shopping/amazon/listings` | object (map) | `{ listings: ListingSummary[]; rufus_visibility: { status: string; reason: string } }` | `features/shopping/api.ts:140` |
| POST | `/projects/{project_id}/shopping/amazon/listings` | object (map) | `Record<string, unknown>, ListingAnalysis` | `features/shopping/ProductViews.tsx:268` |
| POST | `/projects/{project_id}/shopping/amazon/listings/import` | object (map) | `{ content: string }, { saved: number; errors: { line: number; error: string }[] }` | `features/shopping/ProductViews.tsx:269` |
| DELETE | `/projects/{project_id}/shopping/amazon/listings/{listing_id}` | object (map) | `string` | `features/shopping/ProductViews.tsx:270` |
| GET | `/projects/{project_id}/shopping/amazon/listings/{listing_id}` | object (map) | `ListingAnalysis` | `features/shopping/api.ts:141` |
| GET | `/projects/{project_id}/shopping/catalog/changes` | object (map) | `{ changes: Change[] }` | `features/shopping/api.ts:130` |
| GET | `/projects/{project_id}/shopping/catalog/connections` | object (map) | `{ connections: { integration_id: string; kind: string; target: string \| null }[]; kinds… | `features/shopping/api.ts:126` |
| GET | `/projects/{project_id}/shopping/catalog/duplicates` | object (map) | `Dupes` | `features/shopping/ShoppingExtras.tsx:74` |
| POST | `/projects/{project_id}/shopping/catalog/page-checks` | object (map) | `{ limit: number }, { status: string }` | `features/shopping/ProductViews.tsx:187` |
| GET | `/projects/{project_id}/shopping/catalog/products` | object (map) | `{ products: Product[]; total: number }` | `features/shopping/api.ts:128` |
| GET | `/projects/{project_id}/shopping/catalog/products/{product_key}` | object (map) | `Detail` | `features/shopping/ShoppingExtras.tsx:19` |
| GET | `/projects/{project_id}/shopping/catalog/sources` | object (map) | `{ sources: Source[] }` | `features/shopping/api.ts:127` |
| POST | `/projects/{project_id}/shopping/catalog/sources` | object (map) | `Record<string, unknown>, { source_id: string }` | `features/shopping/MonitorViews.tsx:192` |
| DELETE | `/projects/{project_id}/shopping/catalog/sources/{source_id}` | object (map) | `string` | `features/shopping/MonitorViews.tsx:194` |
| PATCH | `/projects/{project_id}/shopping/catalog/sources/{source_id}` | object (map) | — | `features/shopping/ShoppingExtras.tsx:135` |
| POST | `/projects/{project_id}/shopping/catalog/sources/{source_id}/sync` | JSON (no response model declared) | `{ id: string; content?: string }, { status: string; counts?: Record<string, number>; rea… | `features/shopping/MonitorViews.tsx:193` |
| GET | `/projects/{project_id}/shopping/catalog/syncs` | object (map) | `{ syncs: Sync[] }` | `features/shopping/api.ts:129` |
| GET | `/projects/{project_id}/shopping/competitors` | object (map) | `{ competitors: Competitor[]; own_presence_rate: number \| null; answered_observations: n… | `features/shopping/api.ts:138` |
| GET | `/projects/{project_id}/shopping/health` | object (map) | `Health` | `features/shopping/api.ts:139` |
| GET | `/projects/{project_id}/shopping/matches` | object (map) | `{ rows: ObsProduct[] }` | `features/shopping/api.ts:134` |
| POST | `/projects/{project_id}/shopping/matches/rematch` | object (map) | `Record<string, never>, { rows: number; matched: number }` | `features/shopping/ProductViews.tsx:28` |
| POST | `/projects/{project_id}/shopping/matches/{row_id}` | object (map) | `{ row: string; decision: string; product_key?: string }` | `features/shopping/ProductViews.tsx:27` |
| GET | `/projects/{project_id}/shopping/merchants` | object (map) | `{ merchants: Merchant[]; rows_with_merchant: number; rows_without_merchant: number }` | `features/shopping/api.ts:137` |
| GET | `/projects/{project_id}/shopping/meta` | object (map) | `Meta` | `features/shopping/api.ts:123` |
| GET | `/projects/{project_id}/shopping/observations` | object (map) | `{ observations: Observation[]; runs: Run[] }` | `features/shopping/api.ts:132` |
| GET | `/projects/{project_id}/shopping/observations/{obs_id}` | object (map) | `Observation` | `features/shopping/api.ts:133` |
| GET | `/projects/{project_id}/shopping/overview` | object (map) | `Overview` | `features/shopping/api.ts:124` |
| GET | `/projects/{project_id}/shopping/products/compare` | object (map) | `{ products: CompareRow[]; answered: Record<string, number>; prompts: { prompt_id: string… | `features/shopping/api.ts:136` |
| GET | `/projects/{project_id}/shopping/prompts` | object (map) | `{ prompts: Prompt[]; limit: number }` | `features/shopping/api.ts:131` |
| POST | `/projects/{project_id}/shopping/prompts` | object (map) | `Record<string, unknown>` | `features/shopping/MonitorViews.tsx:91` |
| DELETE | `/projects/{project_id}/shopping/prompts/{prompt_id}` | object (map) | `string` | `features/shopping/MonitorViews.tsx:93` |
| PATCH | `/projects/{project_id}/shopping/prompts/{prompt_id}` | object (map) | `{ id: string; enabled: boolean }` | `features/shopping/MonitorViews.tsx:92` |
| POST | `/projects/{project_id}/shopping/run` | object (map) | `Record<string, never>, { status: string; planned: number }`, `{ prompt_ids?: string[] },… | `features/shopping/MonitorViews.tsx:35`, `features/shopping/MonitorViews.tsx:94` |
| GET | `/projects/{project_id}/shopping/runs` | object (map) | `{ runs: RunRow[] }` | `features/shopping/ShoppingExtras.tsx:108` |
| GET | `/projects/{project_id}/shopping/settings` | object (map) | `Record<string, unknown>` | `features/shopping/api.ts:125` |
| PUT | `/projects/{project_id}/shopping/settings` | object (map) | `Record<string, unknown>` | `features/shopping/MonitorViews.tsx:95` |
| GET | `/projects/{project_id}/shopping/sku-visibility` | object (map) | `SkuVisibility` | `features/shopping/api.ts:135` |

### AI Visibility (22)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/ai-visibility/citations` | object (map) | `{ valid_responses: number; responses_with_citations: number; total_citations: number; ow… | `features/ai-visibility/api.ts:355`, `features/ai-visibility/api.ts:347` |
| GET | `/projects/{project_id}/ai-visibility/compare` | object (map) | `Comparison` | `features/ai-visibility/api.ts:343` |
| GET | `/projects/{project_id}/ai-visibility/competitors` | object (map) | `{ brand: Pick<Summary, 'brand_mention_rate' \| 'share_of_voice' \| 'citation_frequency' … | `features/ai-visibility/api.ts:337`, `features/ai-visibility/api.ts:336` |
| GET | `/projects/{project_id}/ai-visibility/engine-comparison` | object (map) | `{ engines: EngineRow[]; trend: Trend }` | `features/ai-visibility/api.ts:334` |
| GET | `/projects/{project_id}/ai-visibility/engines` | object (map) | `{ engines: EngineInfo[]; settings: MonitorSettings; collections: Record<string, string> … | `features/ai-visibility/api.ts:329` |
| GET | `/projects/{project_id}/ai-visibility/geo` | object (map) | `{ locations: LocationRow[]; trend: Trend; geo_status_legend: Record<string, string> }` | `features/ai-visibility/api.ts:345` |
| GET | `/projects/{project_id}/ai-visibility/observations` | object (map) | `{ observations: Observation[] }` | `features/ai-visibility/api.ts:357` |
| GET | `/projects/{project_id}/ai-visibility/observations/{observation_id}` | object (map) | `Observation` | `features/ai-visibility/api.ts:359` |
| GET | `/projects/{project_id}/ai-visibility/overview` | object (map) | `{ summary: Summary; engines: EngineRow[]; week: Comparison; trend: Trend; last_run: Run … | `features/ai-visibility/api.ts:332`, `features/ai-visibility/api.ts:331` |
| GET | `/projects/{project_id}/ai-visibility/prompt-performance` | object (map) | `{ prompts: PromptPerf[] }` | `features/ai-visibility/api.ts:339` |
| GET | `/projects/{project_id}/ai-visibility/prompts` | object (map) | `PromptsPayload` | `features/ai-visibility/api.ts:360` |
| POST | `/projects/{project_id}/ai-visibility/prompts` | object (map) | `Record<string, unknown>, Prompt` | `features/ai-visibility/views/PromptViews.tsx:262` |
| POST | `/projects/{project_id}/ai-visibility/prompts/bulk-enable` | object (map) | `{ ids: string[]; enabled: boolean }` | `features/ai-visibility/views/PromptViews.tsx:263` |
| POST | `/projects/{project_id}/ai-visibility/prompts/import` | object (map) | `{ items: { prompt_text: string; category: string; tags: string[] }[] }, { created: Promp… | `features/ai-visibility/views/PromptViews.tsx:148`, `features/ai-visibility/views/PromptViews.tsx:181` |
| GET | `/projects/{project_id}/ai-visibility/prompts/suggestions` | object (map) | `{ suggestions: { prompt_text: string; category: string; tags: string[] }[]; missing_prof… | `features/ai-visibility/api.ts:365` |
| DELETE | `/projects/{project_id}/ai-visibility/prompts/{prompt_id}` | object (map) | `string` | `features/ai-visibility/views/PromptViews.tsx:264` |
| GET | `/projects/{project_id}/ai-visibility/prompts/{prompt_id}` | object (map) | `{ prompt: Prompt; changes: { version: number; prompt_text: string; changed_fields: strin… | `features/ai-visibility/api.ts:363`, `features/ai-visibility/api.ts:362` |
| PATCH | `/projects/{project_id}/ai-visibility/prompts/{prompt_id}` | object (map) | `Record<string, unknown>, Prompt` | `features/ai-visibility/views/PromptViews.tsx:206` |
| POST | `/projects/{project_id}/ai-visibility/run` | object (map) | `{ status: string; planned: number; detail?: string }` | `features/ai-visibility/api.ts:389` |
| GET | `/projects/{project_id}/ai-visibility/runs` | object (map) | `{ runs: Run[] }` | `features/ai-visibility/api.ts:366` |
| PUT | `/projects/{project_id}/ai-visibility/settings` | object (map) | `Partial<MonitorSettings>, MonitorSettings` | `features/ai-visibility/views/SettingsPanel.tsx:12` |
| GET | `/projects/{project_id}/ai-visibility/trends` | object (map) | `Trend` | `features/ai-visibility/api.ts:341` |

### AI Visibility: Geography (10)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/ai-visibility/geo/capabilities` | object (map) | `{ engines: { engine_key: string; name: string; available: boolean; active_method: string… | `features/ai-visibility/api.ts:832` |
| GET | `/projects/{project_id}/ai-visibility/geo/citation-history` | object (map) | — | `features/ai-visibility/api.ts:826` |
| GET | `/projects/{project_id}/ai-visibility/geo/cities` | object (map) | `{ brand: string; locations: GeoLocation[]; country_baseline: GeoLocation[] }` | `features/ai-visibility/api.ts:819` |
| GET | `/projects/{project_id}/ai-visibility/geo/countries` | object (map) | `{ brand: string; countries: Rollup[]; languages: Rollup[] }` | `features/ai-visibility/api.ts:817` |
| GET | `/projects/{project_id}/ai-visibility/geo/execution` | object (map) | `{ rows: GeoExecutionRow[] }` | `features/ai-visibility/api.ts:830` |
| GET | `/projects/{project_id}/ai-visibility/geo/locations` | object (map) | `{ brand: string; locations: GeoLocation[] }` | `features/ai-visibility/api.ts:815` |
| GET | `/projects/{project_id}/ai-visibility/geo/opportunities` | object (map) | `GeoOpportunities & { audit_analysis_id: string \| null }` | `features/ai-visibility/api.ts:828` |
| POST | `/projects/{project_id}/ai-visibility/geo/opportunities/send-to-studio` | object (map) | `{ location_key: string }, { content_item: { item_id: string } }` | `features/ai-visibility/views/GeoViews.tsx:424` |
| GET | `/projects/{project_id}/ai-visibility/geo/prompts/{prompt_id}` | object (map) | `PromptAcross` | `features/ai-visibility/api.ts:821` |
| GET | `/projects/{project_id}/ai-visibility/geo/rankings` | object (map) | `{ brand: string; locations: Pick<GeoLocation, 'location_key' \| 'label' \| 'level' \| 'o… | `features/ai-visibility/api.ts:823` |

### AI Visibility: Perception (13)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| DELETE | `/projects/{project_id}/ai-visibility/perception/claims/{claim_id}/review` | object (map) | `{ id: string }, Claim` | `features/ai-visibility/views/PerceptionViews.tsx:87` |
| PUT | `/projects/{project_id}/ai-visibility/perception/claims/{claim_id}/review` | object (map) | `{ id: string }, Claim` | `features/ai-visibility/views/PerceptionViews.tsx:85` |
| GET | `/projects/{project_id}/ai-visibility/perception/competitors` | object (map) | `CompetitorPerception` | `features/ai-visibility/api.ts:973` |
| GET | `/projects/{project_id}/ai-visibility/perception/dashboard` | object (map) | `PerceptionDashboard` | `features/ai-visibility/api.ts:968` |
| GET | `/projects/{project_id}/ai-visibility/perception/engines` | object (map) | `EnginePerception` | `features/ai-visibility/api.ts:975` |
| GET | `/projects/{project_id}/ai-visibility/perception/evidence` | object (map) | `{ total: number; offset: number; limit: number; claims: Claim[] }` | `features/ai-visibility/api.ts:978` |
| GET | `/projects/{project_id}/ai-visibility/perception/heatmap` | object (map) | `PerceptionHeatmap` | `features/ai-visibility/api.ts:972` |
| GET | `/projects/{project_id}/ai-visibility/perception/meta` | object (map) | `PerceptionMeta` | `features/ai-visibility/api.ts:967` |
| GET | `/projects/{project_id}/ai-visibility/perception/narratives` | object (map) | `Narratives` | `features/ai-visibility/api.ts:976` |
| PUT | `/projects/{project_id}/ai-visibility/perception/narratives/status` | object (map) | `{ key: string; status: string }` | `features/ai-visibility/views/PerceptionViews.tsx:450` |
| POST | `/projects/{project_id}/ai-visibility/perception/rules` | object (map) | `Record<string, string>` | `features/ai-visibility/views/PerceptionViews.tsx:426` |
| DELETE | `/projects/{project_id}/ai-visibility/perception/rules/{rule_id}` | object (map) | `{ id: string }` | `features/ai-visibility/views/PerceptionViews.tsx:427` |
| GET | `/projects/{project_id}/ai-visibility/perception/trends` | object (map) | `PerceptionTrends` | `features/ai-visibility/api.ts:970` |

### AI Visibility: Sources (20)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/ai-visibility/citations/history` | object (map) | `CitationHistory` | `features/ai-visibility/api.ts:658` |
| GET | `/projects/{project_id}/ai-visibility/citations/records` | object (map) | `{ records: CitationRecord[] }` | `features/ai-visibility/api.ts:665` |
| GET | `/projects/{project_id}/ai-visibility/citations/retrieval` | object (map) | `RetrievalExplorer` | `features/ai-visibility/api.ts:663` |
| GET | `/projects/{project_id}/ai-visibility/citations/timeline` | object (map) | `Timeline` | `features/ai-visibility/api.ts:660` |
| GET | `/projects/{project_id}/ai-visibility/opportunities` | object (map) | `{ items: Opportunity[]; ranking_basis?: string \| null; by_engine: Record<string, number… | `features/ai-visibility/api.ts:676` |
| POST | `/projects/{project_id}/ai-visibility/opportunities/refresh` | object (map) | `void, { candidates: number }` | `features/ai-visibility/views/SourceViews.tsx:726` |
| POST | `/projects/{project_id}/ai-visibility/opportunities/{opportunity_id}/send-to-studio` | object (map) | `void, { content_item: { item_id: string } }` | `features/ai-visibility/views/SourceViews.tsx:679` |
| POST | `/projects/{project_id}/ai-visibility/opportunities/{opportunity_id}/status` | object (map) | `{ status: string; reason?: string }` | `features/ai-visibility/views/SourceViews.tsx:680` |
| POST | `/projects/{project_id}/ai-visibility/sources/classify` | object (map) | `void, { domains: number }` | `features/ai-visibility/views/SourceViews.tsx:823` |
| GET | `/projects/{project_id}/ai-visibility/sources/competitors` | object (map) | `CompetitorSources` | `features/ai-visibility/api.ts:674` |
| GET | `/projects/{project_id}/ai-visibility/sources/domains` | object (map) | `{ domains: DomainStat[] }` | `features/ai-visibility/api.ts:667` |
| GET | `/projects/{project_id}/ai-visibility/sources/domains/{domain}` | object (map) | `DomainDetail` | `features/ai-visibility/api.ts:669` |
| DELETE | `/projects/{project_id}/ai-visibility/sources/domains/{domain}/classification` | object (map) | `void` | `features/ai-visibility/views/SourceViews.tsx:488` |
| PUT | `/projects/{project_id}/ai-visibility/sources/domains/{domain}/classification` | object (map) | `{ category: string }`, `{ category: string; note: string }` | `features/ai-visibility/views/SourceViews.tsx:487`, `features/ai-visibility/views/SourceViews.tsx:801` |
| POST | `/projects/{project_id}/ai-visibility/sources/domains/{domain}/confirm` | object (map) | `void` | `features/ai-visibility/views/SourceViews.tsx:802` |
| GET | `/projects/{project_id}/ai-visibility/sources/overview` | object (map) | `SourceOverview` | `features/ai-visibility/api.ts:656` |
| GET | `/projects/{project_id}/ai-visibility/sources/ownership` | object (map) | `Ownership` | `features/ai-visibility/api.ts:672` |
| POST | `/projects/{project_id}/ai-visibility/sources/ownership` | object (map) | `{ domain: string; category: string; competitor_name: string }` | `features/ai-visibility/views/SourceViews.tsx:616` |
| DELETE | `/projects/{project_id}/ai-visibility/sources/ownership/{domain}` | object (map) | `string` | `features/ai-visibility/views/SourceViews.tsx:617` |
| GET | `/projects/{project_id}/ai-visibility/sources/review` | object (map) | `{ items: ReviewItem[]; categories: SourceCategory[]; threshold: number }` | `features/ai-visibility/api.ts:671` |

### Agency Pitch Workspaces (22)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/agency/branding` | object (map) | `{ branding: Branding; saved: Partial<Branding> }` | `features/agency-pitch/api.ts:89` |
| PUT | `/agency/branding` | object (map) | — | `features/agency-pitch/api.ts:105` |
| PUT | `/agency/caps` | object (map) | — | `features/agency-pitch/api.ts:104` |
| GET | `/agency/conversions` | object (map) | `ConversionSummary` | `features/agency-pitch/api.ts:90` |
| PUT | `/agency/mode` | object (map) | — | `features/agency-pitch/api.ts:103` |
| GET | `/agency/overview` | object (map) | `Overview` | `features/agency-pitch/api.ts:83` |
| GET | `/agency/pitches` | list of object (map) | `PitchSummary[]` | `features/agency-pitch/api.ts:84` |
| POST | `/agency/pitches` | object (map) | `PitchDetail` | `features/agency-pitch/api.ts:110` |
| GET | `/agency/pitches/{pitch_id}` | object (map) | `PitchDetail` | `features/agency-pitch/api.ts:86` |
| POST | `/agency/pitches/{pitch_id}/convert` | object (map) | `PitchDetail` | `features/agency-pitch/api.ts:116` |
| POST | `/agency/pitches/{pitch_id}/expire` | object (map) | — | `features/agency-pitch/api.ts:114` |
| POST | `/agency/pitches/{pitch_id}/jobs` | object (map) | `Job` | `features/agency-pitch/api.ts:112` |
| POST | `/agency/pitches/{pitch_id}/jobs/{job_id}/cancel` | object (map) | — | `features/agency-pitch/api.ts:113` |
| PUT | `/agency/pitches/{pitch_id}/prompts` | object (map) | — | `features/agency-pitch/api.ts:111` |
| GET | `/agency/pitches/{pitch_id}/report-preview` | object (map) | `{ sections: Section[]; branding: Branding; legend: Record<EvidenceClass, string> }` | `features/agency-pitch/api.ts:92` |
| POST | `/agency/pitches/{pitch_id}/reports` | object (map) | `ReportDetail` | `features/agency-pitch/api.ts:118` |
| GET | `/agency/pitches/{pitch_id}/reports/{report_id}` | object (map) | `ReportDetail` | `features/agency-pitch/api.ts:95` |
| GET | `/agency/pitches/{pitch_id}/reports/{report_id}/pdf` | JSON (no response model declared) | — | `features/agency-pitch/AgencyViews.tsx:469` |
| POST | `/agency/pitches/{pitch_id}/reports/{report_id}/revoke` | object (map) | `ReportDetail` | `features/agency-pitch/api.ts:119` |
| POST | `/agency/pitches/{pitch_id}/reports/{report_id}/rotate` | object (map) | `ReportDetail` | `features/agency-pitch/api.ts:120` |
| GET | `/public/pitch-reports/{token}` | object (map) | `PublicReport` | `features/agency-pitch/PublicPitchReportPage.tsx:11` |
| GET | `/public/pitch-reports/{token}/pdf` | JSON (no response model declared) | — | `features/agency-pitch/PublicPitchReportPage.tsx:31` |

### Agency White-Labeling (3)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/tenancy/white-label` | JSON (no response model declared) | `WhiteLabelConfig` | `features/organisation/WhiteLabelForm.tsx:30` |
| PUT | `/tenancy/white-label` | JSON (no response model declared) | `{ config: WhiteLabelConfig; dns_instructions: string \| null }` | `features/organisation/WhiteLabelForm.tsx:45` |
| POST | `/tenancy/white-label/verify-dns` | JSON (no response model declared) | `VerifyResult` | `features/organisation/WhiteLabelForm.tsx:49` |

### Agent Pages (35)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/agent-pages/bot-access` | object (map) | `{ enabled: boolean; robots: Record<string, string>; pages: number; bots: BotRow[]; reaso… | `features/agent-pages/api.ts:123` |
| GET | `/projects/{project_id}/agent-pages/cache-health` | object (map) | `{ policy: Record<string, string \| number>; pages: CacheRow[]; reasons: Record<string, s… | `features/agent-pages/api.ts:122` |
| GET | `/projects/{project_id}/agent-pages/candidates` | object (map) | `{ candidates: Candidate[] }` | `features/agent-pages/api.ts:111` |
| POST | `/projects/{project_id}/agent-pages/compile` | object (map) | `{ options: string[] }` | `features/agent-pages/PageViews.tsx:69` |
| GET | `/projects/{project_id}/agent-pages/delivery` | object (map) | `{ by_day: { day: string; served: number; fell_back: number }[]; by_verification: Record<… | `features/agent-pages/api.ts:119` |
| GET | `/projects/{project_id}/agent-pages/deployments` | object (map) | `{ deployments: Deployment[]; keys: EdgeKey[] }` | `features/agent-pages/api.ts:120` |
| GET | `/projects/{project_id}/agent-pages/edge/keys` | object (map) | `{ keys: EdgeKey[] }` | `features/agent-pages/api.ts:125` |
| POST | `/projects/{project_id}/agent-pages/edge/keys` | object (map) | `Record<string, never>, { key: string }` | `features/agent-pages/DeliveryViews.tsx:70` |
| DELETE | `/projects/{project_id}/agent-pages/edge/keys/{key_id}` | object (map) | `{ id: string }` | `features/agent-pages/DeliveryViews.tsx:71` |
| GET | `/projects/{project_id}/agent-pages/edge/script` | object (map) | `EdgeScript` | `features/agent-pages/api.ts:124` |
| GET | `/projects/{project_id}/agent-pages/events` | object (map) | `{ events: PageEvent[] }` | `features/agent-pages/api.ts:121` |
| GET | `/projects/{project_id}/agent-pages/meta` | object (map) | `Meta` | `features/agent-pages/api.ts:107` |
| GET | `/projects/{project_id}/agent-pages/overview` | object (map) | `Overview` | `features/agent-pages/api.ts:108` |
| GET | `/projects/{project_id}/agent-pages/pages` | object (map) | `{ pages: PageRow[] }` | `features/agent-pages/api.ts:110` |
| POST | `/projects/{project_id}/agent-pages/pages` | object (map) | `{ urls: string[] }, { added: PageRow[]; skipped: { url: string; reason: string }[] }` | `features/agent-pages/PageViews.tsx:68` |
| DELETE | `/projects/{project_id}/agent-pages/pages/{page_id}` | object (map) | `{ id: string }` | `features/agent-pages/PageViews.tsx:184` |
| GET | `/projects/{project_id}/agent-pages/pages/{page_id}` | object (map) | `PageDetail` | `features/agent-pages/api.ts:113` |
| PATCH | `/projects/{project_id}/agent-pages/pages/{page_id}` | object (map) | `{ status: string }` | `features/agent-pages/PageViews.tsx:465` |
| POST | `/projects/{project_id}/agent-pages/pages/{page_id}/check` | object (map) | `{ id: string }, { result: string }` | `features/agent-pages/DeliveryViews.tsx:158` |
| POST | `/projects/{project_id}/agent-pages/pages/{page_id}/compile` | object (map) | `{ options: string[] }, Version` | `features/agent-pages/PageViews.tsx:180` |
| POST | `/projects/{project_id}/agent-pages/pages/{page_id}/invalidate` | object (map) | `{ id: string }` | `features/agent-pages/DeliveryViews.tsx:159` |
| GET | `/projects/{project_id}/agent-pages/pages/{page_id}/performance` | object (map) | `Performance` | `features/agent-pages/api.ts:112` |
| POST | `/projects/{project_id}/agent-pages/pages/{page_id}/rollback` | object (map) | `{ version_id: string }` | `features/agent-pages/PageViews.tsx:463` |
| POST | `/projects/{project_id}/agent-pages/pages/{page_id}/verify` | object (map) | `{ id: string }, { status: string; results: { check: string; status: string; detail?: str… | `features/agent-pages/DeliveryViews.tsx:72` |
| POST | `/projects/{project_id}/agent-pages/pages/{page_id}/withdraw` | object (map) | `{ note: string }` | `features/agent-pages/PageViews.tsx:464` |
| GET | `/projects/{project_id}/agent-pages/review` | object (map) | — | `features/agent-pages/api.ts:117` |
| GET | `/projects/{project_id}/agent-pages/settings` | object (map) | `Settings` | `features/agent-pages/api.ts:109` |
| PUT | `/projects/{project_id}/agent-pages/settings` | object (map) | `Partial<Settings>` | `features/agent-pages/DeliveryViews.tsx:69`, `features/agent-pages/DeliveryViews.tsx:160`, `features/agent-pages/DeliveryViews.tsx:237` |
| POST | `/projects/{project_id}/agent-pages/simulate` | object (map) | `{ url: string; user_agent: string; ip: string; accept: string }, Decision` | `features/agent-pages/DeliveryViews.tsx:238` |
| GET | `/projects/{project_id}/agent-pages/tokens` | object (map) | `{ method: string; pages: TokenRow[]; total_original: number; total_markdown: number; tot… | `features/agent-pages/api.ts:118` |
| GET | `/projects/{project_id}/agent-pages/versions/{a}/diff/{b}` | object (map) | `{ diff: string; lines_added: number; lines_removed: number; from: { version_no: number }… | `features/agent-pages/api.ts:116` |
| GET | `/projects/{project_id}/agent-pages/versions/{version_id}` | object (map) | `Version` | `features/agent-pages/api.ts:114` |
| POST | `/projects/{project_id}/agent-pages/versions/{version_id}/approve` | object (map) | `{ id: string; note: string }` | `features/agent-pages/PageViews.tsx:181` |
| POST | `/projects/{project_id}/agent-pages/versions/{version_id}/publish` | object (map) | `{ id: string }` | `features/agent-pages/PageViews.tsx:183` |
| POST | `/projects/{project_id}/agent-pages/versions/{version_id}/reject` | object (map) | `{ id: string; note: string }` | `features/agent-pages/PageViews.tsx:182` |

### Analyses (29)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/analyses` | list of object (map) | `AnalysisSummary[]` | `features/dashboard/api.ts:215` |
| POST | `/analyses` | `AnalysisRun` {analysis_id, org_id, workspace_id, project_id, mission_id, website_url, status, progress_percentage, current_step, created_a… | `{ analysis_id: string }` | `features/audits/QuickScanPage.tsx:17`, `features/audits/NewAuditWizardPage.tsx:118` |
| DELETE | `/analyses/{analysis_id}` | JSON (no response model declared) | `{ deleted: string }` | `features/audits/DeleteAuditButton.tsx:21`, `features/audits/AuditsListPage.tsx:32` |
| GET | `/analyses/{analysis_id}` | `AnalysisRun` {analysis_id, org_id, workspace_id, project_id, mission_id, website_url, status, progress_percentage, current_step, created_a… | `AnalysisDetail` | `features/audits/AuditOverviewPage.tsx:33` |
| GET | `/analyses/{analysis_id}/adjudication` | JSON (no response model declared) | `{ queue: QueueItem[]; decided: Decision[] }` | `features/audits/AuditReviewPanel.tsx:40` |
| POST | `/analyses/{analysis_id}/adjudication` | JSON (no response model declared) | — | `features/audits/AuditReviewPanel.tsx:92` |
| GET | `/analyses/{analysis_id}/agent-workforce` | JSON (no response model declared) | `WorkforceResponse` | `features/agents/AgentsWorkforcePage.tsx:40` |
| POST | `/analyses/{analysis_id}/competitor-bakeoff` | `CompetitorBakeoffResult` {competitor_domain, status, message, evaluations, target_wins, competitor_wins, ties, executive_takeaway} | `Bakeoff` | `features/audits/AuditDeepDives.tsx:64` |
| GET | `/analyses/{analysis_id}/evidence-explorer` | JSON (no response model declared) | `EvidenceExplorerResponse` | `features/findings-evidence/EvidenceLibraryPage.tsx:35` |
| GET | `/analyses/{analysis_id}/evidence-graph` | JSON (no response model declared) | `{ nodes?: Array<Record<string, unknown>>; edges?: Array<Record<string, unknown>>; [k: st… | `features/findings-evidence/FindingsEvidenceSubPages.tsx:143` |
| GET | `/analyses/{analysis_id}/findings` | list of `Finding` | `Array<{ finding_id?: string; title: string; adversarial_reviewed?: boolean; held_from_ex… | `features/audits/AuditCompareAndAgentsPages.tsx:193`, `features/live-audit/hooks/useLiveAuditSession.ts:98`, `features/findings-evidence/FindingsEvidenceSubPages.tsx:26` +5 more |
| GET | `/analyses/{analysis_id}/graph` | JSON (no response model declared) | `Record<string, unknown>` | `features/audits/AuditCompareAndAgentsPages.tsx:137` |
| GET | `/analyses/{analysis_id}/intent-graph` | JSON (no response model declared) | `IntentPath[]` | `features/audits/AuditDeepDives.tsx:36` |
| GET | `/analyses/{analysis_id}/patch-pack/files` | JSON (no response model declared) | `PackFiles` | `features/remediation/ShipPanel.tsx:82` |
| GET | `/analyses/{analysis_id}/patch-pack/notion` | JSON (no response model declared) | `{ notion_markdown: string }` | `features/remediation/ShipPanel.tsx:88` |
| GET | `/analyses/{analysis_id}/patch-pack/zip` | JSON (no response model declared) | — | `features/remediation/ShipPanel.tsx:31` |
| POST | `/analyses/{analysis_id}/pause` | JSON (no response model declared) | — | `features/live-audit/LiveAuditStudioPage.tsx:40` |
| GET | `/analyses/{analysis_id}/publication-gate` | JSON (no response model declared) | `{ books: Record<string, Book> }` | `features/audits/AuditReviewPanel.tsx:45` |
| POST | `/analyses/{analysis_id}/publication-override` | JSON (no response model declared) | — | `features/audits/AuditReviewPanel.tsx:131` |
| GET | `/analyses/{analysis_id}/report` | `ExecutiveReport` {report_id, analysis_id, org_id, workspace_id, mission_id, website_url, domain, generated_at, business_profile, resolved_… | `AeoReportPayload`, `CopyReportPayload` | `features/report-workspace/AuditReportWorkspacePage.tsx:65`, `features/copywriting/CopywritingWorkspacePage.tsx:56`, `features/geo/useGeoWorkspaceData.ts:187` +7 more |
| POST | `/analyses/{analysis_id}/resume` | JSON (no response model declared) | — | `features/live-audit/LiveAuditStudioPage.tsx:44` |
| GET | `/analyses/{analysis_id}/score-diff` | JSON (no response model declared) | `ScoreDiff` | `features/audits/AuditInsightsPanel.tsx:151` |
| GET | `/analyses/{analysis_id}/score-explanation` | JSON (no response model declared) | `ScoreExplanation` | `features/audits/AuditInsightsPanel.tsx:71` |
| POST | `/analyses/{analysis_id}/simulate-ai-search` | JSON (no response model declared) | `{ status: string; commercial_evaluations: BuyerAnswer[] }` | `features/audits/AuditInsightsPanel.tsx:250` |
| POST | `/analyses/{analysis_id}/stop` | JSON (no response model declared) | — | `features/live-audit/LiveAuditStudioPage.tsx:48` |
| GET | `/analyses/{analysis_id}/usage` | JSON (no response model declared) | `UsagePayload` | `features/audits/AuditUsagePanel.tsx:46` |
| GET | `/analyses/{analysis_id}/visuals/{page_hash}/{capture_id}/assets/{asset_path:path}` | (not in OpenAPI schema) | — | `features/live-audit/components/LiveWebsiteInspector.tsx:105` |
| GET | `/analyses/{analysis_id}/whatsapp-summary` | JSON (no response model declared) | `{ summary_text: string; whatsapp_url: string }` | `features/deliverables/SectionReportsPanel.tsx:57` |
| GET | `/analyses/{base_analysis_id}/compare/{target_analysis_id}` | JSON (no response model declared) | `AuditComparePayload` | `features/seo/useSeoWorkspaceData.ts:148` |

### Ask AI (8)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/ask-ai/agents` | JSON (no response model declared) | `{ count: number; agents: SpecialistAgentInfo[] }` | `features/ask-ai/api.ts:236` |
| GET | `/projects/{project_id}/ask-ai/artifacts` | JSON (no response model declared) | `{ artifacts: SavedArtifactRecord[] }` | `features/ask-ai/api.ts:195` |
| POST | `/projects/{project_id}/ask-ai/artifacts` | JSON (no response model declared) | `SavedArtifactRecord` | `features/ask-ai/api.ts:203` |
| DELETE | `/projects/{project_id}/ask-ai/artifacts/{artifact_id}` | JSON (no response model declared) | `{ deleted: boolean }` | `features/ask-ai/api.ts:225` |
| POST | `/projects/{project_id}/ask-ai/artifacts/{artifact_id}/refresh` | JSON (no response model declared) | `SavedArtifactRecord` | `features/ask-ai/api.ts:214` |
| POST | `/projects/{project_id}/ask-ai/chat` | `AskAiChatResponse` {session_id, message_id, answer_markdown, intents, mode, simple_terms_glossary, follow_up_suggestions, data_coverage, e… | `AskAiChatResponse` | `features/ask-ai/api.ts:183` |
| GET | `/projects/{project_id}/ask-ai/sessions` | JSON (no response model declared) | `{ sessions: AskAiSessionSummary[] }` | `features/ask-ai/api.ts:162` |
| GET | `/projects/{project_id}/ask-ai/sessions/{session_id}` | JSON (no response model declared) | `AskAiSessionDetail` | `features/ask-ai/api.ts:170` |

### Audit Copilot (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/analyses/{analysis_id}/copilot` | `CopilotQueryResponse` {analysis_id, domain, answer, cited_evidence_ids, matched_findings, mode} | `{ answer?: string; response?: string; citations?: string[] }` | `features/copilot/AuditCopilotPage.tsx:26` |

### Auth (12)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/auth/delete-account` | JSON (no response model declared) | — | `features/account/DeleteAccountPanel.tsx:13` |
| POST | `/auth/forgot-password` | JSON (no response model declared) | `ForgotResponse` | `features/auth-public/ForgotPasswordPage.tsx:16` |
| POST | `/auth/login` | JSON (no response model declared) | `{ user: UserIdentity }` | `features/auth-public/useAuth.ts:22` |
| POST | `/auth/logout` | JSON (no response model declared) | `{ ok: boolean }` | `features/auth-public/useAuth.ts:41` |
| GET | `/auth/me` | JSON (no response model declared) | `{ user: UserIdentity \| null }` | `features/auth-public/useAuth.ts:13` |
| GET | `/auth/oauth/{provider}/authorize` | JSON (no response model declared) | — | `features/auth-public/SsoButtons.tsx:52` |
| GET | `/auth/oauth/{provider}/link` | JSON (no response model declared) | — | `features/account/AccountSecurityPage.tsx:72` |
| POST | `/auth/oauth/{provider}/unlink` | JSON (no response model declared) | `{ ok: boolean }` | `features/account/AccountSecurityPage.tsx:24` |
| GET | `/auth/providers` | JSON (no response model declared) | `{ providers: Record<string, SsoProvider> }` | `features/auth-public/SsoButtons.tsx:34` |
| POST | `/auth/reset-password` | JSON (no response model declared) | `{ ok: boolean; message: string }` | `features/auth-public/ResetPasswordPage.tsx:14` |
| GET | `/auth/sign-in-methods` | JSON (no response model declared) | `SignInMethods` | `features/account/AccountSecurityPage.tsx:20` |
| POST | `/auth/signup` | JSON (no response model declared) | `{ user: UserIdentity }` | `features/auth-public/useAuth.ts:34` |

### BI Explorer (28)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/bi/catalog` | object (map) | `Catalog` | `features/bi/api.ts:81` |
| GET | `/bi/settings` | object (map) | `Settings` | `features/bi/api.ts:82` |
| PUT | `/bi/settings` | object (map) | `Settings` | `features/bi/api.ts:146` |
| GET | `/projects/{project_id}/bi/coverage` | list of object (map) | `Coverage[]` | `features/bi/api.ts:83` |
| POST | `/projects/{project_id}/bi/dimension-values` | object (map) | `{ values: string[] }` | `features/bi/api.ts:105` |
| POST | `/projects/{project_id}/bi/drill` | object (map) | `{ records: Row[]; row: Row; note: string \| null }` | `features/bi/api.ts:103` |
| GET | `/projects/{project_id}/bi/exports` | list of object (map) | `ExportRow[]` | `features/bi/api.ts:90` |
| POST | `/projects/{project_id}/bi/exports` | object (map) | `ExportRow` | `features/bi/api.ts:142` |
| GET | `/projects/{project_id}/bi/exports/{export_id}/download` | JSON (no response model declared) | — | `features/bi/api.ts:143` |
| GET | `/projects/{project_id}/bi/history` | list of object (map) | `HistoryRow[]` | `features/bi/api.ts:92` |
| GET | `/projects/{project_id}/bi/queries` | list of object (map) | `SavedQuery[]` | `features/bi/api.ts:87` |
| POST | `/projects/{project_id}/bi/queries` | object (map) | `SavedQuery` | `features/bi/api.ts:130` |
| DELETE | `/projects/{project_id}/bi/queries/{query_id}` | object (map) | — | `features/bi/api.ts:131` |
| POST | `/projects/{project_id}/bi/query` | object (map) | `QueryResult` | `features/bi/api.ts:97`, `features/bi/api.ts:101` |
| GET | `/projects/{project_id}/bi/reports` | list of object (map) | `Report[]` | `features/bi/api.ts:88` |
| POST | `/projects/{project_id}/bi/reports` | object (map) | `Report` | `features/bi/api.ts:134` |
| DELETE | `/projects/{project_id}/bi/reports/{report_id}` | object (map) | — | `features/bi/api.ts:135` |
| PUT | `/projects/{project_id}/bi/reports/{report_id}` | object (map) | `Report` | `features/bi/api.ts:134` |
| POST | `/projects/{project_id}/bi/reports/{report_id}/run` | object (map) | `ReportRun` | `features/bi/api.ts:136` |
| POST | `/projects/{project_id}/bi/reports/{report_id}/share` | object (map) | `Share` | `features/bi/api.ts:138` |
| GET | `/projects/{project_id}/bi/sessions` | list of object (map) | `Session[]` | `features/bi/api.ts:84` |
| POST | `/projects/{project_id}/bi/sessions` | object (map) | `Session` | `features/bi/api.ts:111` |
| DELETE | `/projects/{project_id}/bi/sessions/{session_id}` | object (map) | — | `features/bi/api.ts:128` |
| GET | `/projects/{project_id}/bi/sessions/{session_id}` | object (map) | `Session & { turns: Turn[] }` | `features/bi/api.ts:86` |
| POST | `/projects/{project_id}/bi/sessions/{session_id}/ask` | object (map) | `Answer` | `features/bi/api.ts:112` |
| GET | `/projects/{project_id}/bi/shares` | list of object (map) | `Share[]` | `features/bi/api.ts:89` |
| POST | `/projects/{project_id}/bi/shares/{share_id}/revoke` | object (map) | — | `features/bi/api.ts:139` |
| GET | `/public/bi-reports/{token}` | object (map) | `PublicReport` | `features/bi/api.ts:149` |

### Brand Knowledge Vault (33)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/brand-vault/access-log` | object (map) | `{ access: { consumer: string; actor: string; profile_version: number \| null; claims: nu… | `features/brand-vault/api.ts:119` |
| PUT | `/projects/{project_id}/brand-vault/alerts/status` | object (map) | `{ key: string; status: string; note: string }` | `features/brand-vault/FactCheckViews.tsx:93` |
| GET | `/projects/{project_id}/brand-vault/alerts/{kind}` | object (map) | `{ alerts: FactAlert[]; open: number }` | `features/brand-vault/api.ts:115` |
| POST | `/projects/{project_id}/brand-vault/check-text` | object (map) | `{ results: CheckResult[]; blocking: CheckResult[] }` | `features/brand-vault/BrandToolsView.tsx:51` |
| GET | `/projects/{project_id}/brand-vault/claims` | object (map) | `{ claims: BrandClaim[]; categories: { key: string; label: string }[] }` | `features/brand-vault/api.ts:106` |
| POST | `/projects/{project_id}/brand-vault/claims` | object (map) | `Record<string, unknown>, BrandClaim` | `features/brand-vault/KnowledgeViews.tsx:319` |
| PATCH | `/projects/{project_id}/brand-vault/claims/{claim_id}` | object (map) | — | `features/brand-vault/BrandToolsView.tsx:144` |
| POST | `/projects/{project_id}/brand-vault/claims/{claim_id}/approve` | object (map) | `{ id: string; action: 'approve' \| 'reject'; note: string }`, `{ id: string; action: 're… | `features/brand-vault/KnowledgeViews.tsx:320`, `features/brand-vault/KnowledgeViews.tsx:462` |
| POST | `/projects/{project_id}/brand-vault/claims/{claim_id}/evidence` | object (map) | `{ id: string; action: 'approve' \| 'reject'; note: string }`, `{ id: string; action: 're… | `features/brand-vault/KnowledgeViews.tsx:320`, `features/brand-vault/KnowledgeViews.tsx:462`, `features/brand-vault/KnowledgeViews.tsx:463` |
| GET | `/projects/{project_id}/brand-vault/claims/{claim_id}/history` | object (map) | `{ versions: BrandClaim[]; events: ClaimEvent[] }` | `features/brand-vault/api.ts:108` |
| POST | `/projects/{project_id}/brand-vault/claims/{claim_id}/reject` | object (map) | `{ id: string; action: 'approve' \| 'reject'; note: string }`, `{ id: string; action: 're… | `features/brand-vault/KnowledgeViews.tsx:320`, `features/brand-vault/KnowledgeViews.tsx:462` |
| POST | `/projects/{project_id}/brand-vault/claims/{claim_id}/retire` | object (map) | `{ id: string; action: 'approve' \| 'reject'; note: string }`, `{ id: string; action: 're… | `features/brand-vault/KnowledgeViews.tsx:320`, `features/brand-vault/KnowledgeViews.tsx:462` |
| POST | `/projects/{project_id}/brand-vault/claims/{claim_id}/verify` | object (map) | `{ id: string; action: 'approve' \| 'reject'; note: string }`, `{ id: string; action: 're… | `features/brand-vault/KnowledgeViews.tsx:320`, `features/brand-vault/KnowledgeViews.tsx:462` |
| GET | `/projects/{project_id}/brand-vault/documents` | object (map) | `{ documents: BrandDocument[]; kinds: string[]; max_bytes: number; notion: { configured: … | `features/brand-vault/api.ts:100` |
| POST | `/projects/{project_id}/brand-vault/documents` | object (map) | `{ kind: string; filename: string; content_base64: string }, BrandDocument` | `features/brand-vault/KnowledgeViews.tsx:185` |
| POST | `/projects/{project_id}/brand-vault/documents/url` | object (map) | `{ url: string; kind: string }` | `features/brand-vault/KnowledgeViews.tsx:186` |
| DELETE | `/projects/{project_id}/brand-vault/documents/{doc_id}` | object (map) | `string` | `features/brand-vault/KnowledgeViews.tsx:187` |
| GET | `/projects/{project_id}/brand-vault/documents/{doc_id}` | object (map) | `{ document: BrandDocument; chunks: Chunk[]; claims: BrandClaim[] }` | `features/brand-vault/api.ts:102` |
| GET | `/projects/{project_id}/brand-vault/factcheck` | object (map) | `FactDashboard` | `features/brand-vault/api.ts:111` |
| GET | `/projects/{project_id}/brand-vault/factcheck/results` | object (map) | `{ results: FactResult[]; total: number }` | `features/brand-vault/api.ts:113` |
| POST | `/projects/{project_id}/brand-vault/factcheck/run` | object (map) | `Record<string, never>, { checked: number }` | `features/brand-vault/FactCheckViews.tsx:36` |
| GET | `/projects/{project_id}/brand-vault/impersonation` | object (map) | `{ candidates: Candidate[]; ai_answer_findings: FactResult[]; method: string }` | `features/brand-vault/api.ts:117` |
| POST | `/projects/{project_id}/brand-vault/impersonation/candidates` | object (map) | `{ target: string }, Candidate` | `features/brand-vault/FactCheckViews.tsx:142` |
| POST | `/projects/{project_id}/brand-vault/impersonation/check` | object (map) | `{ candidate_ids: string[] }` | `features/brand-vault/FactCheckViews.tsx:143` |
| POST | `/projects/{project_id}/brand-vault/impersonation/discover` | object (map) | `{ check_variants: boolean }, { discovered: Record<string, number>; checked: number }` | `features/brand-vault/FactCheckViews.tsx:141` |
| PUT | `/projects/{project_id}/brand-vault/impersonation/{candidate_id}/review` | object (map) | `{ id: string; status: string; note: string }` | `features/brand-vault/FactCheckViews.tsx:144` |
| GET | `/projects/{project_id}/brand-vault/knowledge` | object (map) | `Knowledge` | `features/brand-vault/BrandToolsView.tsx:94` |
| GET | `/projects/{project_id}/brand-vault/overview` | object (map) | `Overview` | `features/brand-vault/api.ts:97` |
| GET | `/projects/{project_id}/brand-vault/products` | object (map) | `{ profile_status: string; items: ProductItem[]; unlinked_claims: BrandClaim[] }` | `features/brand-vault/api.ts:104` |
| GET | `/projects/{project_id}/brand-vault/profile` | object (map) | `ProfileView` | `features/brand-vault/api.ts:98` |
| PUT | `/projects/{project_id}/brand-vault/profile` | object (map) | `{ data: ProfileData; note: string }` | `features/brand-vault/KnowledgeViews.tsx:86` |
| POST | `/projects/{project_id}/brand-vault/profile/approve` | object (map) | `{ version: number }` | `features/brand-vault/KnowledgeViews.tsx:87`, `features/brand-vault/KnowledgeViews.tsx:464` |
| GET | `/projects/{project_id}/brand-vault/review` | object (map) | `{ proposed_claims: BrandClaim[]; profile_draft: ProfileVersion \| null; due_for_reverifi… | `features/brand-vault/api.ts:110` |

### CRO Enterprise Intelligence (53)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/cro/analytics/attribution` | object (map) | `{ channel_attribution: unknown; crm_pipeline: unknown; custom_scenario_estimate?: unknow… | `features/cro/CroOperationsPanel.tsx:294` |
| GET | `/cro/analytics/connectors` | object (map) | `{ connectors?: CroConnectorItem[]; items?: CroConnectorItem[] }` | `features/cro/useCroWorkspaceData.ts:37` |
| GET | `/cro/analytics/events` | object (map) | `{ items: AnalyticsEvent[] }`, `{ items?: Array<Record<string, unknown>> }` | `features/cro/CroOperationsPanel.tsx:104`, `features/cro/useCroWorkspaceData.ts:56` |
| GET | `/cro/analytics/funnels` | object (map) | `{ items?: Array<Record<string, unknown>> }` | `features/cro/useCroWorkspaceData.ts:46` |
| GET | `/cro/analytics/segments` | object (map) | `{ device_performance: unknown }` | `features/cro/CroOperationsPanel.tsx:290` |
| GET | `/cro/audits` | object (map) | `{ items?: CroAuditListItem[] }`, `{ items?: { audit_id: string }[] }` | `features/cro/useCroWorkspaceData.ts:86`, `features/remediation/TaskBoard.tsx:43` |
| POST | `/cro/audits` | object (map) | `{ audit: { audit_id: string } }` | `features/cro/StartCroAudit.tsx:14` |
| GET | `/cro/audits/{audit_id}` | object (map) | `CroAuditDetail` | `features/cro/CroAuditDetailPage.tsx:204` |
| GET | `/cro/audits/{audit_id}/analytics` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| GET | `/cro/audits/{audit_id}/audiences` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| POST | `/cro/audits/{audit_id}/cancel` | object (map) | — | `features/cro/CroAuditDetailPage.tsx:210` |
| GET | `/cro/audits/{audit_id}/ctas` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| GET | `/cro/audits/{audit_id}/elements` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| GET | `/cro/audits/{audit_id}/evidence` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| GET | `/cro/audits/{audit_id}/findings` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| GET | `/cro/audits/{audit_id}/forms` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| GET | `/cro/audits/{audit_id}/funnels` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| GET | `/cro/audits/{audit_id}/goals` | object (map) | `Record<string, unknown>`, `{ items: Goal[] }` | `features/cro/CroOperationsPanel.tsx:101`, `features/cro/CroAuditDetailPage.tsx:180` |
| GET | `/cro/audits/{audit_id}/journeys` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| GET | `/cro/audits/{audit_id}/pages` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| GET | `/cro/audits/{audit_id}/progress` | JSON (no response model declared) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| GET | `/cro/audits/{audit_id}/recommendations` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| GET | `/cro/audits/{audit_id}/remediation` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| GET | `/cro/audits/{audit_id}/reports` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| POST | `/cro/audits/{audit_id}/resume` | object (map) | — | `features/cro/CroAuditDetailPage.tsx:211` |
| GET | `/cro/audits/{audit_id}/scores` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:180` |
| POST | `/cro/browser-tests/create` | object (map) | `{ tests: BrowserTest[] }` | `features/cro/CroOperationsPanel.tsx:325` |
| GET | `/cro/business-profiles/{profile_id}` | object (map) | `Profile` | `features/cro/CroOperationsPanel.tsx:208` |
| PUT | `/cro/business-profiles/{profile_id}/update` | object (map) | — | `features/cro/CroOperationsPanel.tsx:224` |
| GET | `/cro/experiments` | object (map) | `{ items?: CroExperimentItem[] }` | `features/cro/useCroWorkspaceData.ts:66` |
| POST | `/cro/experiments/create` | object (map) | `CroExperiment` | `features/cro/CroExperimentPages.tsx:121` |
| GET | `/cro/experiments/{experiment_id}` | object (map) | `CroExperiment` | `features/cro/CroExperimentPages.tsx:340` |
| POST | `/cro/experiments/{experiment_id}/approve` | object (map) | — | `features/cro/CroExperimentPages.tsx:345` |
| POST | `/cro/experiments/{experiment_id}/results` | object (map) | — | `features/cro/CroExperimentPages.tsx:249` |
| POST | `/cro/experiments/{experiment_id}/start` | object (map) | — | `features/cro/CroExperimentPages.tsx:346` |
| POST | `/cro/experiments/{experiment_id}/stop` | object (map) | — | `features/cro/CroExperimentPages.tsx:347` |
| POST | `/cro/experiments/{experiment_id}/variants` | object (map) | `CroExperiment` | `features/cro/CroExperimentPages.tsx:201` |
| POST | `/cro/goals/create` | object (map) | — | `features/cro/CroOperationsPanel.tsx:151` |
| POST | `/cro/goals/{goal_id}/validate` | object (map) | `Goal` | `features/cro/CroOperationsPanel.tsx:110` |
| GET | `/cro/monitoring/alerts` | object (map) | `{ items: MonitoringAlert[] }` | `features/cro/CroOperationsPanel.tsx:430` |
| GET | `/cro/monitoring/history` | object (map) | `{ audits: { audit_id: string; started_at?: string; status: string; overall_score?: numbe… | `features/cro/CroOperationsPanel.tsx:431` |
| GET | `/cro/monitoring/schedules` | object (map) | `{ items: MonitoringSchedule[] }` | `features/cro/CroOperationsPanel.tsx:429` |
| POST | `/cro/monitoring/schedules` | object (map) | — | `features/cro/CroOperationsPanel.tsx:434` |
| GET | `/cro/remediation/tasks` | object (map) | `{ items?: CroRemediationTask[] }`, `{ items?: CroTaskRaw[] }` | `features/cro/useCroWorkspaceData.ts:76`, `features/remediation/TaskBoard.tsx:60` |
| GET | `/cro/remediation/tasks/{task_id}` | object (map) | `{ verifications?: Record<string, unknown>[] }` | `features/remediation/TaskBoard.tsx:613` |
| POST | `/cro/remediation/tasks/{task_id}/approve` | object (map) | — | `features/remediation/TaskBoard.tsx:385` |
| POST | `/cro/remediation/tasks/{task_id}/deploy` | object (map) | — | `features/remediation/TaskBoard.tsx:404` |
| POST | `/cro/remediation/tasks/{task_id}/verify` | object (map) | `Record<string, unknown>` | `features/remediation/TaskBoard.tsx:539` |
| POST | `/cro/reports/create` | object (map) | `{ download_url: string }` | `features/cro/CroOperationsPanel.tsx:380` |
| GET | `/cro/reports/{report_id}/download` | JSON (no response model declared) | — | `features/cro/CroOperationsPanel.tsx:417` |
| GET | `/cro/test-authorizations` | object (map) | `{ authorizations: Authorization[] }` | `features/cro/CroOperationsPanel.tsx:496` |
| POST | `/cro/test-authorizations` | object (map) | — | `features/cro/CroOperationsPanel.tsx:504` |
| DELETE | `/cro/test-authorizations/{authorization_id}` | object (map) | — | `features/cro/CroOperationsPanel.tsx:518` |

### CRO Experimentation (6)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/cro-experiments/{analysis_id}` | JSON (no response model declared) | `{ experiments: CROExperiment[] }` | `features/remediation/CROExperimentsPanel.tsx:269` |
| POST | `/cro-experiments/{analysis_id}` | JSON (no response model declared) | — | `features/remediation/CROExperimentsPanel.tsx:277` |
| POST | `/cro-experiments/{exp_id}/evaluate` | JSON (no response model declared) | — | `features/remediation/CROExperimentsPanel.tsx:218` |
| POST | `/cro-experiments/{exp_id}/launch` | JSON (no response model declared) | — | `features/remediation/CROExperimentsPanel.tsx:159` |
| POST | `/cro-experiments/{exp_id}/measure` | JSON (no response model declared) | `{ status: string; reason?: string }` | `features/remediation/CROExperimentsPanel.tsx:291` |
| POST | `/cro-experiments/{exp_id}/promote` | JSON (no response model declared) | — | `features/remediation/CROExperimentsPanel.tsx:300` |

### Content & AEO Production Studio (11)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/content-studio/analyze` | JSON (no response model declared) | `DraftAnalysis` | `features/content/ContentOptimizerPage.tsx:62` |
| POST | `/content-studio/items/{item_id}/approve` | JSON (no response model declared) | — | `features/remediation/ContentStudioPanel.tsx:62` |
| POST | `/content-studio/items/{item_id}/draft` | JSON (no response model declared) | — | `features/remediation/ContentStudioPanel.tsx:54` |
| POST | `/content-studio/items/{item_id}/publish` | JSON (no response model declared) | `{ message?: string }` | `features/remediation/ContentStudioPanel.tsx:71` |
| POST | `/content-studio/items/{item_id}/repurpose` | JSON (no response model declared) | `RepurposeResult \| null` | `features/remediation/RepurposePanel.tsx:37` |
| PATCH | `/content-studio/items/{item_id}/schedule` | JSON (no response model declared) | — | `features/remediation/ContentStudioExtras.tsx:55` |
| GET | `/content-studio/project/{project_id}/decay` | JSON (no response model declared) | `ContentDecay` | `features/content/ContentOptimizerPage.tsx:71` |
| GET | `/content-studio/{analysis_id}` | JSON (no response model declared) | `{ items: ContentItem[] }` | `features/remediation/ContentStudioPanel.tsx:39` |
| POST | `/content-studio/{analysis_id}/calendar` | JSON (no response model declared) | — | `features/remediation/ContentStudioPanel.tsx:46` |
| POST | `/content-studio/{analysis_id}/from-aeo-question` | JSON (no response model declared) | — | `features/remediation/ContentStudioExtras.tsx:18` |
| POST | `/content-studio/{analysis_id}/items` | JSON (no response model declared) | — | `features/remediation/ContentStudioExtras.tsx:19` |

### Continuous Website Intelligence (5)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/continuous-intelligence/profiles` | JSON (no response model declared) | `{ profiles: ContinuousProfile[] }` | `features/intelligence/IntelligenceWorkspacePage.tsx:101` |
| POST | `/continuous-intelligence/profiles` | JSON (no response model declared) | — | `features/intelligence/RadarExtras.tsx:101` |
| POST | `/continuous-intelligence/profiles/{profile_id}/run` | JSON (no response model declared) | `{ run_id: string; status: string }` | `features/intelligence/IntelligenceWorkspacePage.tsx:139` |
| PATCH | `/continuous-intelligence/profiles/{profile_id}/schedule` | JSON (no response model declared) | — | `features/intelligence/RadarExtras.tsx:80` |
| GET | `/continuous-intelligence/runs` | JSON (no response model declared) | `{ runs: ContinuousRun[] }` | `features/intelligence/IntelligenceWorkspacePage.tsx:108` |

### Conversation Explorer & Query Fanout (18)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/journeys/conversations` | object (map) | `{ conversations: ConversationSummary[] }` | `features/journeys/api.ts:114` |
| POST | `/projects/{project_id}/journeys/conversations` | object (map) | `Record<string, unknown>, { conversation_id: string }` | `features/journeys/ConversationViews.tsx:43` |
| GET | `/projects/{project_id}/journeys/conversations/suggestions` | object (map) | `{ suggestions: Suggestion[] }` | `features/journeys/api.ts:116` |
| DELETE | `/projects/{project_id}/journeys/conversations/{cid}` | object (map) | `string` | `features/journeys/ConversationViews.tsx:45` |
| GET | `/projects/{project_id}/journeys/conversations/{cid}` | object (map) | `Conversation` | `features/journeys/api.ts:115` |
| POST | `/projects/{project_id}/journeys/conversations/{cid}/run` | object (map) | `string, { status: string; engine_calls?: number }` | `features/journeys/ConversationViews.tsx:44`, `features/journeys/ConversationViews.tsx:184` |
| GET | `/projects/{project_id}/journeys/demand` | object (map) | `{ questions: Question[]; by_class: Record<DemandClass, number>; classes: Record<DemandCl… | `features/journeys/api.ts:120` |
| POST | `/projects/{project_id}/journeys/demand/refresh` | object (map) | `Record<string, never>, { status: string; reason: string \| null; requested: number; foun… | `features/journeys/FanoutViews.tsx:164` |
| POST | `/projects/{project_id}/journeys/fanout/collect` | object (map) | `{ parent_text: string; sources: string[] }, { results: Record<string, { status: string; … | `features/journeys/FanoutViews.tsx:96` |
| GET | `/projects/{project_id}/journeys/fanout/competitors` | object (map) | `CompetitorFanout` | `features/journeys/api.ts:119` |
| GET | `/projects/{project_id}/journeys/fanout/graph` | object (map) | `Graph` | `features/journeys/api.ts:118` |
| GET | `/projects/{project_id}/journeys/fanout/parents` | object (map) | `{ parents: Parent[] }` | `features/journeys/api.ts:117` |
| POST | `/projects/{project_id}/journeys/fanout/track` | object (map) | `{ query_text: string }` | `features/journeys/FanoutViews.tsx:97`, `features/journeys/FanoutViews.tsx:210` |
| GET | `/projects/{project_id}/journeys/meta` | object (map) | `Meta` | `features/journeys/api.ts:113` |
| GET | `/projects/{project_id}/journeys/opportunities` | object (map) | `{ opportunities: Opportunity[]; by_type: Record<string, number>; pages: { status: string… | `features/journeys/api.ts:121` |
| POST | `/projects/{project_id}/journeys/opportunities/send-to-studio` | object (map) | `{ key: string }` | `features/journeys/FanoutViews.tsx:249` |
| PUT | `/projects/{project_id}/journeys/opportunities/status` | object (map) | `{ key: string; status: string }` | `features/journeys/FanoutViews.tsx:248` |
| GET | `/projects/{project_id}/journeys/topics` | object (map) | `{ topics: Topic[]; pages: { status: string; reason?: string }; note: string }` | `features/journeys/api.ts:122` |

### Deep Crawls (5)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/deep-crawls` | JSON (no response model declared) | `{ crawls: DeepCrawl[] }` | `features/intelligence/DeepCrawlsPanel.tsx:58` |
| POST | `/deep-crawls` | JSON (no response model declared) | `DeepCrawl` | `features/intelligence/DeepCrawlsPanel.tsx:90` |
| POST | `/deep-crawls/{job_id}/cancel` | JSON (no response model declared) | — | `features/intelligence/DeepCrawlsPanel.tsx:133` |
| GET | `/deep-crawls/{job_id}/changes` | JSON (no response model declared) | `{ new: string[]; changed: string[] }` | `features/intelligence/DeepCrawlsPanel.tsx:182` |
| GET | `/deep-crawls/{job_id}/findings` | JSON (no response model declared) | `FindingsResponse` | `features/intelligence/DeepCrawlsPanel.tsx:175` |

### Developer Sync Engine (2)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/remediation/jira/create-issue` | JSON (no response model declared) | `TicketPreview` | `components/drawers/FindingWorkPanel.tsx:236` |
| POST | `/remediation/linear/create-issue` | JSON (no response model declared) | `TicketPreview` | `components/drawers/FindingWorkPanel.tsx:236` |

### Enterprise Audit Contract (10)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/audits/{analysis_id}/assurance` | object (map) | `AuditAssuranceResponse` | `api/enterpriseAudit.ts:79` |
| GET | `/audits/{analysis_id}/comparison` | object (map) | `Record<string, unknown>` | `features/audits/AuditCompareAndAgentsPages.tsx:83` |
| GET | `/audits/{analysis_id}/coverage` | object (map) | `CoveragePayload`, `Record<string, unknown>` | `features/report-workspace/AuditReportWorkspacePage.tsx:71`, `api/enterpriseAudit.ts:71` |
| POST | `/audits/{analysis_id}/reports` | object (map) | `GeneratedManifestResponse` | `features/deliverables/DeliverablesWorkspacePage.tsx:47` |
| GET | `/audits/{analysis_id}/root-causes` | object (map) | `AuditRootCausesResponse` | `api/enterpriseAudit.ts:75` |
| GET | `/audits/{analysis_id}/scorecard` | object (map) | `Record<string, unknown>` | `api/enterpriseAudit.ts:67` |
| GET | `/findings/{finding_id}` | object (map) | `FindingDetailEnvelope \| ForensicFinding`, `{ evidence_view?: EvidenceView \| null }` | `features/findings-evidence/FindingDetailPage.tsx:31`, `components/drawers/FindingDrawer.tsx:29` |
| POST | `/findings/{finding_id}/assign` | object (map) | — | `components/drawers/FindingDetailContent.tsx:160` |
| POST | `/findings/{finding_id}/retest` | object (map) | — | `components/drawers/FindingDetailContent.tsx:164` |
| GET | `/reports/{analysis_id}/validation` | object (map) | `Record<string, unknown>` | `features/deliverables/SectionReportsPanel.tsx:46`, `api/enterpriseAudit.ts:83` |

### Enterprise Audit Logs (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/audit-logs` | JSON (no response model declared) | `Array<Record<string, unknown>> \| { logs?: Array<Record<string, unknown>> }` | `features/dashboard/DashboardSubPages.tsx:119` |

### Enterprise Intelligence (6)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/enterprise/ai-referrals/{domain}` | object (map) | `AiReferrals` | `features/dashboard/TrafficPanel.tsx:57` |
| GET | `/enterprise/attribution/{domain}` | object (map) | `Conversions` | `features/dashboard/TrafficPanel.tsx:58` |
| GET | `/enterprise/cro/behavioral-agents/{domain}` | object (map) | `Record<string, unknown>` | `features/cro/CroWorkspacePage.tsx:66` |
| GET | `/enterprise/cro/heatmaps/{domain}` | object (map) | `Record<string, unknown>` | `features/cro/CroWorkspacePage.tsx:73` |
| DELETE | `/enterprise/privacy/dsar/{subject_id}` | object (map) | `{ request_id: string; records_deleted: number }` | `features/organisation/VisitorPrivacyPanel.tsx:25` |
| GET | `/enterprise/privacy/dsar/{subject_id}/export` | object (map) | `{ request_id: string; records_exported: number }` | `features/organisation/VisitorPrivacyPanel.tsx:15` |

### Enterprise Workspaces (6)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/workspaces` | JSON (no response model declared) | `WorkspaceItem[] \| { workspaces?: WorkspaceItem[] }`, `{ workspaces: Workspace[] }` | `features/organisation/PortfolioPanel.tsx:45`, `components/shell/ContextBar.tsx:55` |
| POST | `/workspaces` | JSON (no response model declared) | `Workspace` | `features/organisation/PortfolioPanel.tsx:49` |
| GET | `/workspaces/{workspace_id}/domains` | JSON (no response model declared) | `{ domains: Domain[] }` | `features/organisation/PortfolioPanel.tsx:90` |
| POST | `/workspaces/{workspace_id}/domains` | JSON (no response model declared) | — | `features/organisation/PortfolioPanel.tsx:94` |
| GET | `/workspaces/{workspace_id}/domains/{domain_id}/diff` | JSON (no response model declared) | `Diff` | `features/organisation/PortfolioPanel.tsx:130` |
| GET | `/workspaces/{workspace_id}/domains/{domain_id}/history` | JSON (no response model declared) | `{ runs: Run[] }` | `features/organisation/PortfolioPanel.tsx:129` |

### Executive Reports (21)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/reports/{analysis_id}/aeo-report` | JSON (no response model declared) | — | `features/deliverables/SectionReportsPanel.tsx:46`, `features/aeo/AeoExtendedSections.tsx:390`, `features/aeo/AeoExtendedSections.tsx:396` +1 more |
| GET | `/reports/{analysis_id}/audit-book` | JSON (no response model declared) | — | `features/deliverables/SectionReportsPanel.tsx:46`, `features/deliverables/DeliverablesWorkspacePage.tsx:154`, `features/cro/CroExtendedSections.tsx:435` |
| GET | `/reports/{analysis_id}/books` | object (map) | `BooksCatalogResponse` | `features/deliverables/FiveBooksPanel.tsx:65`, `features/deliverables/SectionReportsPanel.tsx:46` |
| GET | `/reports/{analysis_id}/cro-report` | JSON (no response model declared) | — | `features/deliverables/SectionReportsPanel.tsx:46`, `features/cro/CroExtendedSections.tsx:423`, `features/cro/CroExtendedSections.tsx:429` |
| GET | `/reports/{analysis_id}/deck-manifest` | JSON (no response model declared) | — | `features/deliverables/SectionReportsPanel.tsx:46` |
| GET | `/reports/{analysis_id}/deck.pptx` | JSON (no response model declared) | — | `features/deliverables/SectionReportsPanel.tsx:46` |
| GET | `/reports/{analysis_id}/deliverables` | JSON (no response model declared) | — | `features/deliverables/SectionReportsPanel.tsx:46` |
| GET | `/reports/{analysis_id}/executive-deck` | JSON (no response model declared) | — | `features/deliverables/SectionReportsPanel.tsx:46` |
| GET | `/reports/{analysis_id}/export/aeo-brand-facts.csv` | JSON (no response model declared) | — | `features/aeo/AeoExtendedSections.tsx:426` |
| GET | `/reports/{analysis_id}/export/aeo-evidence-ledger.csv` | JSON (no response model declared) | — | `features/aeo/AeoExtendedSections.tsx:432` |
| GET | `/reports/{analysis_id}/export/aeo-live-benchmark.csv` | JSON (no response model declared) | — | `features/aeo/AeoExtendedSections.tsx:420` |
| GET | `/reports/{analysis_id}/export/aeo-question-dataset.csv` | JSON (no response model declared) | — | `features/aeo/AeoExtendedSections.tsx:414` |
| GET | `/reports/{analysis_id}/export/aeo-remediation-tracker.csv` | JSON (no response model declared) | — | `features/aeo/AeoExtendedSections.tsx:408` |
| GET | `/reports/{analysis_id}/export/geo-remediation-tracker.csv` | JSON (no response model declared) | — | `features/deliverables/SectionReportsPanel.tsx:0` |
| GET | `/reports/{analysis_id}/export/issue-register.csv` | JSON (no response model declared) | — | `features/findings-evidence/FindingsEvidenceSubPages.tsx:117`, `features/findings-evidence/issueRegister.tsx:866` |
| GET | `/reports/{analysis_id}/export/remediation-tracker.csv` | JSON (no response model declared) | — | `features/deliverables/SectionReportsPanel.tsx:0` |
| GET | `/reports/{analysis_id}/export/urls.csv` | JSON (no response model declared) | — | `features/deliverables/SectionReportsPanel.tsx:0` |
| GET | `/reports/{analysis_id}/geo-report` | JSON (no response model declared) | — | `features/geo/GeoWorkspacePage.tsx:153`, `features/deliverables/SectionReportsPanel.tsx:46` |
| GET | `/reports/{analysis_id}/issue-register` | object (map) | `IssueRegisterPayload` | `features/deliverables/SectionReportsPanel.tsx:46`, `features/findings-evidence/issueRegister.tsx:171` |
| GET | `/reports/{analysis_id}/issue-register/issues/{issue_id}` | object (map) | `RegisterIssue` | `features/findings-evidence/issueRegister.tsx:303` |
| GET | `/reports/{analysis_id}/seo-report` | JSON (no response model declared) | — | `features/deliverables/SectionReportsPanel.tsx:46`, `features/seo/SeoWorkspacePage.tsx:140` |

### External Authority (17)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/external-authority/brand` | object (map) | `T \| null` | `features/seo/AuthorityDataPanel.tsx:200` |
| PUT | `/external-authority/brand` | object (map) | — | `features/seo/AuthorityDataPanel.tsx:214` |
| GET | `/external-authority/competitors` | object (map) | `T \| null` | `features/seo/AuthorityDataPanel.tsx:200` |
| PUT | `/external-authority/competitors` | object (map) | — | `features/seo/AuthorityDataPanel.tsx:238` |
| GET | `/external-authority/coverage` | object (map) | `T \| null` | `features/seo/AuthorityDataPanel.tsx:200` |
| POST | `/external-authority/disconnect` | object (map) | — | `features/seo/AuthorityDataPanel.tsx:101` |
| GET | `/external-authority/findings` | object (map) | `T \| null` | `features/seo/AuthorityDataPanel.tsx:200` |
| GET | `/external-authority/health` | object (map) | `T \| null`, `{ connectors: HealthRow[] }` | `features/seo/AuthorityDataPanel.tsx:51`, `features/seo/AuthorityDataPanel.tsx:200` |
| GET | `/external-authority/jobs` | object (map) | `T \| null`, `{ jobs: Job[] }` | `features/seo/AuthorityDataPanel.tsx:145`, `features/seo/AuthorityDataPanel.tsx:200` |
| GET | `/external-authority/local-business` | object (map) | `T \| null` | `features/seo/AuthorityDataPanel.tsx:200` |
| PUT | `/external-authority/local-business` | object (map) | — | `features/seo/AuthorityDataPanel.tsx:258` |
| GET | `/external-authority/properties` | object (map) | `T \| null`, `{ properties: { property_id: string; label?: string \| null; domain?: strin… | `features/seo/AuthorityDataPanel.tsx:92`, `features/seo/AuthorityDataPanel.tsx:200` |
| POST | `/external-authority/properties/select` | object (map) | — | `features/seo/AuthorityDataPanel.tsx:97` |
| GET | `/external-authority/providers` | object (map) | `T \| null` | `features/seo/AuthorityDataPanel.tsx:200` |
| GET | `/external-authority/report` | object (map) | `ExternalAuthorityReport`, `T \| null` | `features/seo/useSeoWorkspaceData.ts:110`, `features/seo/AuthorityDataPanel.tsx:200` |
| GET | `/external-authority/snapshots` | object (map) | `T \| null`, `{ snapshots: Snapshot[] }` | `features/seo/AuthorityDataPanel.tsx:200`, `features/seo/AuthorityDataPanel.tsx:310` |
| POST | `/external-authority/sync` | object (map) | — | `features/seo/AuthorityDataPanel.tsx:150` |

### GEO Content Studio (40)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/outreach/approvals` | list of object (map) | `Message[]` | `features/geo-studio/api.ts:133` |
| DELETE | `/projects/{project_id}/outreach/authorisation` | object (map) | `Record<string, never>` | `features/geo-studio/OutreachViews.tsx:228` |
| POST | `/projects/{project_id}/outreach/authorisation` | object (map) | `Record<string, never>` | `features/geo-studio/OutreachViews.tsx:227` |
| GET | `/projects/{project_id}/outreach/campaigns` | list of object (map) | `Campaign[]` | `features/geo-studio/api.ts:132` |
| POST | `/projects/{project_id}/outreach/campaigns` | object (map) | `Record<string, never>` | `features/geo-studio/OutreachViews.tsx:263` |
| POST | `/projects/{project_id}/outreach/campaigns/{campaign_id}/close` | object (map) | `{ id: string }` | `features/geo-studio/OutreachViews.tsx:264` |
| POST | `/projects/{project_id}/outreach/discover` | object (map) | `Record<string, never>, { added: number; updated: number; reason?: string \| null }` | `features/geo-studio/OutreachViews.tsx:18` |
| PUT | `/projects/{project_id}/outreach/messages/{message_id}` | object (map) | `Record<string, never>` | `features/geo-studio/OutreachViews.tsx:144` |
| POST | `/projects/{project_id}/outreach/messages/{message_id}/decide` | object (map) | `{ id: string; action: string }` | `features/geo-studio/OutreachViews.tsx:346` |
| POST | `/projects/{project_id}/outreach/messages/{message_id}/send` | object (map) | `{ id: string }` | `features/geo-studio/OutreachViews.tsx:347` |
| GET | `/projects/{project_id}/outreach/meta` | object (map) | `OutreachMeta` | `features/geo-studio/api.ts:129` |
| GET | `/projects/{project_id}/outreach/prospects` | list of object (map) | `Prospect[]` | `features/geo-studio/api.ts:130` |
| GET | `/projects/{project_id}/outreach/prospects/{prospect_id}` | object (map) | `ProspectDetail` | `features/geo-studio/api.ts:131` |
| POST | `/projects/{project_id}/outreach/prospects/{prospect_id}/contacts` | object (map) | `{ id: string }` | `features/geo-studio/OutreachViews.tsx:73` |
| POST | `/projects/{project_id}/outreach/prospects/{prospect_id}/decide` | object (map) | `{ id: string; action: string }` | `features/geo-studio/OutreachViews.tsx:72` |
| POST | `/projects/{project_id}/outreach/prospects/{prospect_id}/draft` | object (map) | `{ id: string }, Message` | `features/geo-studio/OutreachViews.tsx:173` |
| POST | `/projects/{project_id}/outreach/prospects/{prospect_id}/inspect` | object (map) | `{ id: string }` | `features/geo-studio/OutreachViews.tsx:71` |
| POST | `/projects/{project_id}/outreach/prospects/{prospect_id}/response` | object (map) | `{ id: string }` | `features/geo-studio/OutreachViews.tsx:308` |
| POST | `/projects/{project_id}/outreach/prospects/{prospect_id}/verify` | object (map) | `{ id: string }` | `features/geo-studio/OutreachViews.tsx:376` |
| GET | `/projects/{project_id}/outreach/results` | object (map) | `{ overall: CampaignPerf; prospects: Prospect[] }` | `features/geo-studio/api.ts:134` |
| GET | `/projects/{project_id}/studio/audit` | list of object (map) | `AuditEntry[]` | `features/geo-studio/StudioActivityView.tsx:27` |
| GET | `/projects/{project_id}/studio/content` | list of object (map) | `ContentItem[]` | `features/geo-studio/api.ts:119` |
| POST | `/projects/{project_id}/studio/content` | object (map) | `typeof f, ContentDetail` | `features/geo-studio/StudioViews.tsx:14` |
| GET | `/projects/{project_id}/studio/content/{content_id}` | object (map) | `ContentDetail` | `features/geo-studio/api.ts:120` |
| PUT | `/projects/{project_id}/studio/content/{content_id}` | object (map) | `{ id: string }` | `features/geo-studio/StudioViews.tsx:223` |
| GET | `/projects/{project_id}/studio/content/{content_id}/diff` | object (map) | `Diff` | `features/geo-studio/api.ts:125` |
| POST | `/projects/{project_id}/studio/content/{content_id}/gates` | object (map) | `{ id: string }` | `features/geo-studio/StudioViews.tsx:224` |
| POST | `/projects/{project_id}/studio/content/{content_id}/generate` | object (map) | `{ id: string }` | `features/geo-studio/StudioViews.tsx:159` |
| GET | `/projects/{project_id}/studio/content/{content_id}/performance` | object (map) | `Performance` | `features/geo-studio/api.ts:123` |
| GET | `/projects/{project_id}/studio/content/{content_id}/preview` | object (map) | `Preview` | `features/geo-studio/api.ts:127` |
| POST | `/projects/{project_id}/studio/content/{content_id}/publish` | object (map) | `{ id: string }` | `features/geo-studio/StudioViews.tsx:454` |
| POST | `/projects/{project_id}/studio/content/{content_id}/research` | object (map) | `{ id: string }` | `features/geo-studio/StudioViews.tsx:158` |
| POST | `/projects/{project_id}/studio/content/{content_id}/transition` | object (map) | `{ id: string; action: string }`, `{ id: string; action: string; note?: string }` | `features/geo-studio/StudioViews.tsx:225`, `features/geo-studio/StudioViews.tsx:404` |
| GET | `/projects/{project_id}/studio/dashboard` | object (map) | `Dashboard` | `features/geo-studio/StudioActivityView.tsx:26` |
| GET | `/projects/{project_id}/studio/meta` | object (map) | `StudioMeta` | `features/geo-studio/api.ts:118` |
| GET | `/projects/{project_id}/studio/publishes` | list of object (map) | `Publish[]` | `features/geo-studio/api.ts:122` |
| POST | `/projects/{project_id}/studio/publishes/{publish_id}/cancel` | object (map) | `{ id: string; op: 'verify' \| 'rollback' \| 'cancel' }` | `features/geo-studio/StudioViews.tsx:490` |
| POST | `/projects/{project_id}/studio/publishes/{publish_id}/rollback` | object (map) | `{ id: string; op: 'verify' \| 'rollback' \| 'cancel' }` | `features/geo-studio/StudioViews.tsx:490` |
| POST | `/projects/{project_id}/studio/publishes/{publish_id}/verify` | object (map) | `{ id: string; op: 'verify' \| 'rollback' \| 'cancel' }` | `features/geo-studio/StudioViews.tsx:490` |
| GET | `/projects/{project_id}/studio/review-queue` | list of object (map) | `QueueItem[]` | `features/geo-studio/api.ts:121` |

### GEO Enterprise Intelligence (42)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/geo/audits` | object (map) | `GeoAuditListResponse`, `{ audits?: { audit_id: string }[] }` | `features/geo/useGeoWorkspaceData.ts:51`, `features/remediation/TaskBoard.tsx:50` |
| POST | `/geo/audits` | object (map) | `{ audit?: { audit_id?: string } }` | `features/geo/GeoWorkspacePage.tsx:99` |
| GET | `/geo/audits/{audit_id}` | object (map) | `GeoAuditDetail` | `features/geo/useGeoWorkspaceData.ts:73` |
| GET | `/geo/audits/{audit_id}/bundle` | object (map) | `GeoBundlePayload` | `features/geo/useGeoWorkspaceData.ts:145` |
| POST | `/geo/audits/{audit_id}/cancel` | object (map) | — | `features/geo/GeoReportsPanel.tsx:135` |
| GET | `/geo/audits/{audit_id}/citations` | object (map) | `GeoCitationsPayload` | `features/geo/useGeoWorkspaceData.ts:117` |
| GET | `/geo/audits/{audit_id}/competitors` | object (map) | `GeoCompetitorsPayload` | `features/geo/useGeoWorkspaceData.ts:131` |
| GET | `/geo/audits/{audit_id}/entities` | object (map) | `GeoEntitiesPayload` | `features/geo/useGeoWorkspaceData.ts:124` |
| GET | `/geo/audits/{audit_id}/evidence` | object (map) | `GeoEvidencePayload` | `features/geo/useGeoWorkspaceData.ts:80` |
| GET | `/geo/audits/{audit_id}/findings` | object (map) | `GeoFindingsPayload` | `features/geo/useGeoWorkspaceData.ts:159` |
| GET | `/geo/audits/{audit_id}/platforms` | object (map) | `GeoPlatformsResponse` | `features/geo/useGeoWorkspaceData.ts:102` |
| GET | `/geo/audits/{audit_id}/prompts` | object (map) | `GeoPromptsResponse`, `{ prompts: SuitePrompt[] }` | `features/geo/useGeoWorkspaceData.ts:110`, `features/geo/GeoPromptSuitePanel.tsx:48` |
| GET | `/geo/audits/{audit_id}/recommendations` | object (map) | `GeoRecommendationsPayload` | `features/geo/useGeoWorkspaceData.ts:152` |
| GET | `/geo/audits/{audit_id}/remediation` | object (map) | `{ remediation_pack: Pack \| null; verifications: unknown[] }` | `features/geo/GeoReportsPanel.tsx:94` |
| GET | `/geo/audits/{audit_id}/reports` | object (map) | `{ reports: GeoReport[]; profiles: Record<string, Profile> }` | `features/geo/GeoReportsPanel.tsx:34` |
| GET | `/geo/audits/{audit_id}/responses` | object (map) | `GeoResponsesPayload` | `features/geo/useGeoWorkspaceData.ts:94` |
| GET | `/geo/audits/{audit_id}/scores` | object (map) | `{ scorecard: Record<string, unknown> }` | `features/geo/GeoExperimentsSection.tsx:165` |
| GET | `/geo/audits/{audit_id}/sources` | object (map) | `GeoSourcesPayload` | `features/geo/useGeoWorkspaceData.ts:138` |
| GET | `/geo/audits/{audit_id}/visibility` | object (map) | `GeoVisibilityPayload` | `features/geo/useGeoWorkspaceData.ts:87` |
| GET | `/geo/experiments` | object (map) | `{ experiments: GeoExperiment[] }` | `features/geo/GeoExperimentsSection.tsx:73` |
| POST | `/geo/experiments/create` | object (map) | — | `features/geo/GeoExperimentsSection.tsx:106` |
| POST | `/geo/experiments/{experiment_id}/results` | object (map) | — | `features/geo/GeoExperimentsSection.tsx:167` |
| GET | `/geo/monitoring/alerts` | object (map) | `GeoAlertsPayload` | `features/geo/useGeoWorkspaceData.ts:173` |
| GET | `/geo/monitoring/history` | object (map) | `GeoHistoryPayload` | `features/geo/useGeoWorkspaceData.ts:166` |
| GET | `/geo/monitoring/schedules` | object (map) | `GeoSchedulesPayload` | `features/geo/useGeoWorkspaceData.ts:180` |
| GET | `/geo/platforms/connections` | object (map) | `{ connections: PlatformConnection[] }` | `features/geo/GeoPlatformConnectionsPanel.tsx:48` |
| POST | `/geo/platforms/connections` | object (map) | — | `features/geo/GeoPlatformConnectionsPanel.tsx:118` |
| DELETE | `/geo/platforms/connections/{platform_id}` | object (map) | — | `features/geo/GeoPlatformConnectionsPanel.tsx:60` |
| POST | `/geo/platforms/test` | object (map) | `TestResult` | `features/geo/GeoPlatformConnectionsPanel.tsx:53` |
| POST | `/geo/prompts/approve` | object (map) | — | `features/geo/GeoPromptSuitePanel.tsx:56`, `features/geo/GeoPromptSuitePanel.tsx:117` |
| POST | `/geo/prompts/generate` | object (map) | `{ count: number; version: number }` | `features/geo/GeoPromptSuitePanel.tsx:167` |
| POST | `/geo/prompts/run` | object (map) | `{ results: LabResult[] }` | `features/geo/GeoPromptSuitePanel.tsx:202` |
| POST | `/geo/prompts/validate` | object (map) | `{ valid: boolean; quality_flags: string[]; normalized_question: string }` | `features/geo/GeoPromptSuitePanel.tsx:114` |
| GET | `/geo/prompts/versions` | object (map) | `{ versions: { version: number; prompt_count: number }[]; total_prompts: number }` | `features/geo/GeoPromptSuitePanel.tsx:51` |
| GET | `/geo/remediation/tasks` | object (map) | `{ tasks?: GeoTaskRaw[] }` | `features/remediation/TaskBoard.tsx:67` |
| GET | `/geo/remediation/tasks/{task_id}` | object (map) | `{ verifications?: Record<string, unknown>[] }` | `features/remediation/TaskBoard.tsx:613` |
| PATCH | `/geo/remediation/tasks/{task_id}` | object (map) | — | `features/remediation/TaskBoard.tsx:396` |
| POST | `/geo/remediation/tasks/{task_id}/approve` | object (map) | — | `features/remediation/TaskBoard.tsx:385` |
| POST | `/geo/remediation/tasks/{task_id}/deploy` | object (map) | — | `features/remediation/TaskBoard.tsx:404` |
| POST | `/geo/remediation/tasks/{task_id}/verify` | object (map) | `Record<string, unknown>` | `features/remediation/TaskBoard.tsx:545` |
| POST | `/geo/reports/generate` | object (map) | — | `features/geo/GeoReportsPanel.tsx:39` |
| GET | `/geo/reports/{report_id}/download` | JSON (no response model declared) | — | `features/geo/GeoReportsPanel.tsx:81` |

### GEO/AEO Pipeline (4)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/geo-pipeline/battlecards` | JSON (no response model declared) | `Battlecards` | `features/geo/GeoTrackingPanel.tsx:149` |
| POST | `/geo-pipeline/run` | `GeoSnapshotDetail` {snapshot_id, domain, brand_name, industry, timestamp, overall_score, delta_score, total_queries, engines_measured_coun… | `SnapshotSummary` | `features/geo/GeoTrackingPanel.tsx:53` |
| GET | `/geo-pipeline/snapshots/{snapshot_id}` | `GeoSnapshotDetail` {snapshot_id, domain, brand_name, industry, timestamp, overall_score, delta_score, total_queries, engines_measured_coun… | `{ query_results: QueryRecord[] }` | `features/geo/GeoTrackingPanel.tsx:114` |
| GET | `/geo-pipeline/trends` | `GeoTrendResponse` {domain, current_score, latest_delta, total_snapshots, history, engine_trends, first_tracked, last_tracked, canonical_pr… | `Trends` | `features/geo/GeoTrackingPanel.tsx:50` |

### Integration Hub (16)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/integrations/admin/platform` | object (map) | `PlatformHealth` | `features/admin/AdminIntegrationsPage.tsx:41` |
| POST | `/integrations/admin/platform/{provider}/probe` | object (map) | — | `features/admin/AdminIntegrationsPage.tsx:46` |
| GET | `/integrations/catalog` | object (map) | `Catalog` | `api/integrations.ts:151` |
| GET | `/integrations/connections` | object (map) | `{ connections: Connection[] }` | `api/integrations.ts:152` |
| POST | `/integrations/connections` | object (map) | `ConnectResult` | `api/integrations.ts:154` |
| DELETE | `/integrations/connections/{integration_id}` | object (map) | `{ deleted: boolean; provider_revocation: string }` | `api/integrations.ts:163` |
| PUT | `/integrations/connections/{integration_id}/credentials` | object (map) | `ConnectResult` | `api/integrations.ts:159` |
| GET | `/integrations/connections/{integration_id}/data` | object (map) | `{ connection: Connection; data: DataPull }` | `api/integrations.ts:170` |
| POST | `/integrations/connections/{integration_id}/test` | object (map) | `{ connection: Connection; verification: Verification }` | `api/integrations.ts:156` |
| GET | `/integrations/github-app/start` | object (map) | `OAuthStart` | `api/integrations.ts:171` |
| POST | `/integrations/indexnow/generate-key` | object (map) | `IndexNowKey` | `api/integrations.ts:173` |
| GET | `/integrations/oauth/{provider}/start` | object (map) | `OAuthStart` | `api/integrations.ts:165` |
| GET | `/integrations/usage` | object (map) | `UsageSummary` | `api/integrations.ts:166` |
| PUT | `/integrations/usage/budgets` | object (map) | `{ budgets: UsageBudget[] }` | `api/integrations.ts:167` |
| DELETE | `/integrations/usage/budgets/{budget_id}` | 204 No Content | `void` | `api/integrations.ts:168` |
| GET | `/integrations/usage/ledger` | JSON (no response model declared) | — | `features/integrations/UsagePanel.tsx:151` |

### Keyword Intelligence & SERP Tracking (8)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/intelligence/keywords` | list of `TrackedKeyword` | `Keyword[]`, `TrackedKeywordItem[]` | `features/seo/RankTrackingPanel.tsx:55`, `features/seo/useSeoWorkspaceData.ts:95` |
| POST | `/intelligence/keywords` | `TrackedKeyword` {keyword_id, project_id, domain, keyword, target_url, intent, search_volume, cpc_usd, competition, keyword_difficulty, +11… | — | `features/seo/RankTrackingPanel.tsx:61` |
| POST | `/intelligence/keywords/gap` | `KeywordGapReport` {target_domain, competitor_domains, total_missing_keywords, total_weak_keywords, total_opportunity_traffic, opportunitie… | `Gap` | `features/seo/RankTrackingPanel.tsx:201` |
| GET | `/intelligence/keywords/movement-summary` | `KeywordMovementSummary` {total_tracked, improved_count, declined_count, stable_count, top_3_count, top_10_count, page_1_breakouts, signifi… | `KeywordMovementSummary` | `features/seo/useSeoWorkspaceData.ts:102` |
| POST | `/intelligence/keywords/sync` | object (map) | `SyncResult` | `features/seo/RankTrackingPanel.tsx:69` |
| DELETE | `/intelligence/keywords/{keyword_id}` | object (map) | — | `features/seo/RankTrackingPanel.tsx:67` |
| GET | `/intelligence/keywords/{keyword_id}/competitors` | list of object (map) | `CompRank[]` | `features/seo/RankTrackingPanel.tsx:164` |
| GET | `/intelligence/keywords/{keyword_id}/history` | list of `KeywordSerpSnapshot` | `Snapshot[]` | `features/seo/RankTrackingPanel.tsx:163` |

### Managed Agency Fulfillment Desk (5)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/agency-desk/packets/{packet_id}/revoke` | JSON (no response model declared) | — | `features/remediation/SmallActions.tsx:55` |
| GET | `/agency-desk/portal/{share_token}` | JSON (no response model declared) | `{ packet: PortalPacket }` | `features/remediation/ClientApprovalPortalPage.tsx:34` |
| POST | `/agency-desk/portal/{share_token}/decide` | JSON (no response model declared) | `{ packet: PortalPacket; cascaded_approvals: { patches: number; content_items: number } }` | `features/remediation/ClientApprovalPortalPage.tsx:42` |
| GET | `/agency-desk/queue` | JSON (no response model declared) | `{ summary: Record<string, number>; packets: ApprovalPacket[] }` | `features/remediation/AgencyDeskPanel.tsx:37` |
| POST | `/agency-desk/{analysis_id}/packets` | JSON (no response model declared) | `{ packet: ApprovalPacket }` | `features/remediation/AgencyDeskPanel.tsx:44` |

### Module Reports (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/reports/modules/{module}` | JSON (no response model declared) | — | `components/reports/ModuleReportButton.tsx:15` |

### Off-Page Authority & AI Citation Campaigns (6)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/authority-growth/targets/{campaign_id}/pitch` | JSON (no response model declared) | — | `features/remediation/AuthorityCampaignsPanel.tsx:45` |
| POST | `/authority-growth/targets/{campaign_id}/status` | JSON (no response model declared) | — | `features/remediation/AuthorityCampaignsPanel.tsx:57` |
| GET | `/authority-growth/{analysis_id}` | JSON (no response model declared) | `{ summary: Record<string, number>; targets: AuthorityTarget[] }` | `features/remediation/AuthorityCampaignsPanel.tsx:29` |
| GET | `/authority-growth/{analysis_id}/export.csv` | JSON (no response model declared) | — | `features/remediation/AuthorityCampaignsPanel.tsx:102` |
| POST | `/authority-growth/{analysis_id}/seed` | JSON (no response model declared) | — | `features/remediation/AuthorityCampaignsPanel.tsx:36` |
| POST | `/authority-growth/{analysis_id}/targets` | JSON (no response model declared) | — | `features/remediation/SmallActions.tsx:21` |

### Openapi.Json (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/openapi.json (root, outside /api/v1)` | (not in OpenAPI schema) | — | `features/integrations/IntegrationsWorkspacePage.tsx:136` |

### Organizations (4)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/orgs/me` | JSON (no response model declared) | `OrgPayload` | `features/organisation/OrganisationWorkspacePage.tsx:31` |
| POST | `/orgs/me/members` | JSON (no response model declared) | — | `features/organisation/MembersPanel.tsx:36` |
| DELETE | `/orgs/me/members/{user_id}` | JSON (no response model declared) | — | `features/organisation/MembersPanel.tsx:47` |
| PATCH | `/orgs/me/members/{user_id}` | JSON (no response model declared) | — | `features/organisation/MembersPanel.tsx:43` |

### Outcome Tracking (5)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/outcomes/benchmark/table` | JSON (no response model declared) | `{ rows: BenchmarkRow[] }` | `features/dashboard/OutcomesPage.tsx:68` |
| GET | `/outcomes/due` | JSON (no response model declared) | `{ jobs: OutcomeJob[] }` | `features/dashboard/OutcomesPage.tsx:67` |
| POST | `/outcomes/run` | JSON (no response model declared) | — | `features/dashboard/OutcomesPage.tsx:158` |
| POST | `/outcomes/schedule` | JSON (no response model declared) | — | `features/dashboard/OutcomesPage.tsx:85` |
| GET | `/outcomes/{analysis_id}` | JSON (no response model declared) | `{ jobs: OutcomeJob[]; records: OutcomeRecord[] }` | `features/dashboard/OutcomesPage.tsx:63` |

### Payments & Pricing (5)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/payments/create-order` | `OrderResponse` {order_id, amount_inr, amount_paise, currency, key_id, plan_id, plan_name, target_url, is_test_mode, gst_amount_inr, +4 mor… | `{ order_id: string; total_amount_inr: number; plan_name: string }` | `features/billing/BillingWorkspacePage.tsx:48` |
| GET | `/payments/credits/balance` | JSON (no response model declared) | `{ credits?: number; balance?: number }` | `features/audits/NewAuditWizardPage.tsx:66`, `features/billing/BillingWorkspacePage.tsx:27` |
| POST | `/payments/invoice` | `GstInvoiceResponse` {invoice_number, invoice_date, sac_code, order_id, plan_name, target_url, base_amount_inr, is_inter_state, cgst_amount… | `Invoice` | `features/billing/InvoiceForm.tsx:42` |
| GET | `/payments/plans` | JSON (no response model declared) | `PlansResponse` | `features/billing/BillingWorkspacePage.tsx:33` |
| GET | `/payments/quote` | JSON (no response model declared) | — | `features/audits/NewAuditWizardPage.tsx:0` |

### Platform Connectors (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/connectors/wordpress/download-plugin` | JSON (no response model declared) | — | `features/integrations/ConnectDialog.tsx:204` |

### Platform Meta & Governance (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/meta/scoring-rubric` | JSON (no response model declared) | `Record<string, unknown>` | `features/tools/RubricPage.tsx:10` |

### Progressive Reports (2)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/analyses/{analysis_id}/phases/{phase_id}/pdf` | JSON (no response model declared) | — | `features/deliverables/DeliverablesWorkspacePage.tsx:210`, `features/deliverables/DeliverablesWorkspacePage.tsx:219` |
| GET | `/analyses/{analysis_id}/reports/catalog` | JSON (no response model declared) | `ReportCatalogResponse` | `features/deliverables/DeliverablesWorkspacePage.tsx:40` |

### Projects (103)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects` | object (map) | `{ projects: Project[]; count: number }` | `features/projects/api.ts:168` |
| POST | `/projects` | object (map) | `Project` | `features/projects/api.ts:251` |
| GET | `/projects/markets/catalogue` | object (map) | `MarketCatalogue` | `features/projects/api.ts:214` |
| GET | `/projects/{project_id}` | object (map) | `Project` | `features/projects/api.ts:176` |
| PATCH | `/projects/{project_id}` | object (map) | `Project` | `features/projects/api.ts:253` |
| GET | `/projects/{project_id}/ai-crawlers` | object (map) | `{ status: string; reason: string \| null; uploads: CrawlerUpload[]; identity_note: strin… | `features/projects/api.ts:776` |
| DELETE | `/projects/{project_id}/ai-crawlers/logs/{upload_id}` | 204 No Content | `void` | `features/projects/api.ts:792` |
| GET | `/projects/{project_id}/ai-search` | object (map) | `AiSearchPayload` | `features/projects/api.ts:1231` |
| POST | `/projects/{project_id}/ai-search/ai-mode` | object (map) | `{ checked: { keyword: string; status: string; reason?: string }[]; blocked: { status: st… | `features/projects/api.ts:1241` |
| GET | `/projects/{project_id}/ai-traffic` | object (map) | `AiTrafficPayload` | `features/projects/api.ts:569` |
| GET | `/projects/{project_id}/alerts` | object (map) | `{ alerts: ProjectAlert[]; last_evaluated_at: string \| null; rule_labels: Record<string,… | `features/projects/api.ts:660` |
| POST | `/projects/{project_id}/alerts/evaluate` | object (map) | `EvaluationResult` | `features/projects/api.ts:670` |
| POST | `/projects/{project_id}/alerts/{alert_id}/acknowledge` | object (map) | `ProjectAlert` | `features/projects/api.ts:678` |
| POST | `/projects/{project_id}/archive` | object (map) | `Project` | `features/projects/api.ts:254` |
| GET | `/projects/{project_id}/backlinks/anchors` | object (map) | `Anchors` | `features/backlink-research/BacklinkHistory.tsx:86` |
| GET | `/projects/{project_id}/backlinks/audit` | object (map) | `BacklinkAuditPayload` | `features/projects/api.ts:1162` |
| PUT | `/projects/{project_id}/backlinks/decisions` | object (map) | `{ decisions: Record<string, BacklinkDecision> }` | `features/projects/api.ts:1171` |
| GET | `/projects/{project_id}/backlinks/disavow.txt` | JSON (no response model declared) | — | `features/backlink-research/BacklinkResearchPage.tsx:219` |
| POST | `/projects/{project_id}/backlinks/gap` | object (map) | `BacklinkGapPayload` | `features/projects/api.ts:1155` |
| GET | `/projects/{project_id}/backlinks/history` | object (map) | `History` | `features/backlink-research/BacklinkHistory.tsx:21` |
| GET | `/projects/{project_id}/backlinks/list` | object (map) | `{ status: string; reason: string \| null; rows: BacklinkRow[]; total_count: number \| nu… | `features/projects/api.ts:1147` |
| GET | `/projects/{project_id}/backlinks/referring-domains` | object (map) | `{ status: string; reason: string \| null; rows: ReferringDomainRow[]; total_count: numbe… | `features/projects/api.ts:1137` |
| GET | `/projects/{project_id}/backlinks/summary` | object (map) | `BacklinkSummaryPayload` | `features/projects/api.ts:1127` |
| POST | `/projects/{project_id}/backlinks/verify` | object (map) | `{ queued: number }` | `features/backlink-research/BacklinkHistory.tsx:23` |
| PUT | `/projects/{project_id}/brand` | object (map) | `Project` | `features/projects/api.ts:275` |
| GET | `/projects/{project_id}/competitive/battlecards` | object (map) | `BattlecardsPayload` | `features/projects/api.ts:499` |
| GET | `/projects/{project_id}/competitive/choice-share` | object (map) | `ChoiceSharePayload` | `features/projects/api.ts:491` |
| GET | `/projects/{project_id}/competitive/suggestions` | object (map) | `SuggestionsPayload` | `features/projects/api.ts:507` |
| POST | `/projects/{project_id}/competitive/suggestions/reject` | object (map) | `{ rejected: string[] }` | `features/projects/api.ts:515` |
| PUT | `/projects/{project_id}/competitors` | object (map) | `Project` | `features/projects/api.ts:263` |
| POST | `/projects/{project_id}/content/topics` | object (map) | `TopicFinderPayload` | `features/projects/api.ts:1282` |
| GET | `/projects/{project_id}/dashboard` | object (map) | `DashboardPayload` | `features/projects/api.ts:184` |
| POST | `/projects/{project_id}/default` | object (map) | `Project` | `features/projects/api.ts:256` |
| POST | `/projects/{project_id}/domains` | object (map) | `Project` | `features/projects/api.ts:258` |
| DELETE | `/projects/{project_id}/domains/{domain_id}` | object (map) | `Project` | `features/projects/api.ts:260` |
| GET | `/projects/{project_id}/events` | object (map) | `{ events: { event_id: string; action: string; actor: string \| null; payload: Record<str… | `features/projects/api.ts:204` |
| GET | `/projects/{project_id}/gbp/changes` | object (map) | `{ changes: GbpChange[] }` | `features/projects/api.ts:1402` |
| POST | `/projects/{project_id}/gbp/changes` | object (map) | `GbpChange` | `features/projects/api.ts:1416` |
| PATCH | `/projects/{project_id}/gbp/changes/{change_id}` | object (map) | `GbpChange` | `features/projects/api.ts:1417` |
| POST | `/projects/{project_id}/gbp/changes/{change_id}/approve` | object (map) | `GbpChange` | `features/projects/api.ts:1418`, `features/projects/api.ts:1420` |
| POST | `/projects/{project_id}/gbp/changes/{change_id}/publish` | object (map) | `GbpChange` | `features/projects/api.ts:1420` |
| POST | `/projects/{project_id}/gbp/changes/{change_id}/reject` | object (map) | `GbpChange` | `features/projects/api.ts:1419`, `features/projects/api.ts:1420` |
| POST | `/projects/{project_id}/gbp/changes/{change_id}/rollback` | object (map) | `GbpChange` | `features/projects/api.ts:1420` |
| POST | `/projects/{project_id}/gbp/changes/{change_id}/submit` | object (map) | `GbpChange` | `features/projects/api.ts:1420` |
| GET | `/projects/{project_id}/gbp/locations` | object (map) | `{ locations: { location: string; title: string \| null; address: string }[] }` | `features/projects/api.ts:1393` |
| GET | `/projects/{project_id}/geo/brand-facts` | object (map) | `BrandFacts` | `features/geo/GeoPromptLabPage.tsx:144` |
| POST | `/projects/{project_id}/geo/brand-facts` | object (map) | `unknown` | `features/geo/GeoPromptLabPage.tsx:149` |
| DELETE | `/projects/{project_id}/geo/brand-facts/{fact_id}` | object (map) | `{ deleted: boolean }` | `features/geo/GeoPromptLabPage.tsx:167` |
| GET | `/projects/{project_id}/geo/narrative-drivers` | object (map) | `NarrativeDrivers` | `features/geo/GeoPromptLabPage.tsx:138` |
| GET | `/projects/{project_id}/geo/pages` | object (map) | `GeoPagesPayload` | `features/projects/api.ts:767` |
| GET | `/projects/{project_id}/geo/prompts` | object (map) | `{ prompts: TrackedPrompt[] }` | `features/geo/GeoPromptLabPage.tsx:110` |
| POST | `/projects/{project_id}/geo/prompts` | object (map) | `unknown` | `features/geo/GeoPromptLabPage.tsx:115` |
| POST | `/projects/{project_id}/geo/prompts/test` | object (map) | `PromptTest` | `features/geo/GeoPromptLabPage.tsx:123` |
| DELETE | `/projects/{project_id}/geo/prompts/{prompt_id}` | object (map) | `{ deleted: boolean }` | `features/geo/GeoPromptLabPage.tsx:131` |
| GET | `/projects/{project_id}/geo/shopping-visibility` | object (map) | `ShoppingVisibility` | `features/geo/GeoPromptLabPage.tsx:176` |
| GET | `/projects/{project_id}/history/compare` | object (map) | `HistoryCompare` | `features/projects/api.ts:707` |
| GET | `/projects/{project_id}/keywords` | object (map) | `{ keywords: SavedKeyword[] }` | `features/projects/api.ts:891` |
| PATCH | `/projects/{project_id}/keywords` | object (map) | `{ keywords: SavedKeyword[] }` | `features/projects/api.ts:909` |
| POST | `/projects/{project_id}/keywords` | object (map) | `{ keywords: SavedKeyword[] }` | `features/projects/api.ts:900` |
| POST | `/projects/{project_id}/keywords/gap` | object (map) | `KeywordGapPayload` | `features/projects/api.ts:965` |
| POST | `/projects/{project_id}/keywords/magic` | object (map) | `KeywordMagicPayload` | `features/projects/api.ts:881` |
| GET | `/projects/{project_id}/keywords/overview` | object (map) | `KeywordOverviewPayload` | `features/projects/api.ts:872` |
| GET | `/projects/{project_id}/keywords/strategies` | object (map) | `{ strategies: SavedStrategy[] }` | `features/keyword-research/SavedStrategies.tsx:14` |
| POST | `/projects/{project_id}/keywords/strategies` | object (map) | — | `features/keyword-research/SavedStrategies.tsx:17` |
| POST | `/projects/{project_id}/keywords/strategy` | object (map) | `StrategyPayload` | `features/projects/api.ts:973` |
| PUT | `/projects/{project_id}/layout` | object (map) | `{ widgets: LayoutWidget[] }` | `features/projects/api.ts:281` |
| POST | `/projects/{project_id}/local/geogrid` | object (map) | `GeoGrid` | `features/local/LocalWorkspacePage.tsx:65` |
| GET | `/projects/{project_id}/local/overview` | object (map) | `LocalOverview` | `features/local/LocalWorkspacePage.tsx:60` |
| POST | `/projects/{project_id}/markets` | object (map) | `Project` | `features/projects/api.ts:267` |
| DELETE | `/projects/{project_id}/markets/{market_id}` | object (map) | `Project` | `features/projects/api.ts:272` |
| POST | `/projects/{project_id}/markets/{market_id}/default` | object (map) | `Project` | `features/projects/api.ts:270` |
| GET | `/projects/{project_id}/media` | object (map) | `MediaReport` | `features/projects/api.ts:1511` |
| POST | `/projects/{project_id}/media/check` | object (map) | `{ status: string; found: number; new: number; reason?: string }` | `features/projects/api.ts:1521` |
| GET | `/projects/{project_id}/monitoring` | object (map) | `MonitorSettings` | `features/projects/api.ts:686` |
| PUT | `/projects/{project_id}/monitoring` | object (map) | `MonitorSettings` | `features/projects/api.ts:695` |
| POST | `/projects/{project_id}/monitoring/test-webhook` | object (map) | `{ status: string; error?: string \| null }` | `features/projects/api.ts:701` |
| GET | `/projects/{project_id}/pr/prospects` | object (map) | `PrProspectsPayload` | `features/projects/api.ts:1451` |
| POST | `/projects/{project_id}/pr/prospects/add` | object (map) | `{ analysis_id: string; created: unknown[]; skipped: string[] }` | `features/projects/api.ts:1468` |
| POST | `/projects/{project_id}/pr/prospects/discover` | object (map) | `PrProspectsPayload` | `features/projects/api.ts:1459` |
| PUT | `/projects/{project_id}/properties/{provider}` | object (map) | `Project` | `features/projects/api.ts:425` |
| GET | `/projects/{project_id}/rankings` | object (map) | `RankingsPayload` | `features/projects/api.ts:1031` |
| POST | `/projects/{project_id}/rankings/check` | object (map) | `{ queued: number }` | `features/projects/api.ts:1039` |
| PUT | `/projects/{project_id}/rankings/settings` | object (map) | `RankSettings` | `features/projects/api.ts:1049` |
| GET | `/projects/{project_id}/reports/custom` | object (map) | `{ widget_catalog: CatalogEntry[]; reports: ReportDefinition[] }` | `features/reports/CustomReportsPage.tsx:49` |
| POST | `/projects/{project_id}/reports/custom` | object (map) | `ReportDefinition` | `features/reports/CustomReportsPage.tsx:53` |
| GET | `/projects/{project_id}/reports/custom/{report_id}/pdf` | JSON (no response model declared) | — | `features/reports/CustomReportsPage.tsx:139` |
| POST | `/projects/{project_id}/reports/custom/{report_id}/run` | object (map) | `ReportRun` | `features/reports/CustomReportsPage.tsx:59` |
| POST | `/projects/{project_id}/restore` | object (map) | `Project` | `features/projects/api.ts:255` |
| GET | `/projects/{project_id}/search-performance` | object (map) | `SearchPerformancePayload` | `features/projects/api.ts:403` |
| POST | `/projects/{project_id}/search-performance/sync` | object (map) | `PerformanceSyncResult` | `features/projects/api.ts:414` |
| GET | `/projects/{project_id}/seo/competitor-traffic` | object (map) | `CompetitorTraffic` | `features/seo/DomainOverviewPage.tsx:126` |
| GET | `/projects/{project_id}/seo/domain-overview` | object (map) | `DomainOverview` | `features/seo/DomainOverviewPage.tsx:108` |
| POST | `/projects/{project_id}/seo/on-page-check` | object (map) | `OnPageCheck` | `features/seo/DomainOverviewPage.tsx:131` |
| GET | `/projects/{project_id}/seo/organic-research` | object (map) | `OrganicResearch` | `features/seo/DomainOverviewPage.tsx:115` |
| GET | `/projects/{project_id}/site-keys` | object (map) | `{ keys: SiteKey[] }` | `features/projects/api.ts:580` |
| POST | `/projects/{project_id}/site-keys` | object (map) | `{ site_key: string; snippet: string }` | `features/projects/api.ts:588` |
| DELETE | `/projects/{project_id}/site-keys/{site_key}` | 204 No Content | `void` | `features/projects/api.ts:599` |
| GET | `/projects/{project_id}/trend` | object (map) | `TrendPayload` | `features/projects/api.ts:193` |
| GET | `/projects/{project_id}/youtube/channel` | object (map) | `{ channel: string \| null }` | `features/projects/api.ts:1344` |
| PUT | `/projects/{project_id}/youtube/channel` | object (map) | `{ channel: string \| null }` | `features/projects/api.ts:1352` |
| POST | `/projects/{project_id}/youtube/keyword` | object (map) | `YoutubeKeywordPayload` | `features/projects/api.ts:1359` |
| POST | `/projects/{project_id}/youtube/video-audit` | object (map) | `YoutubeAuditPayload` | `features/projects/api.ts:1365` |
| GET | `/search` | object (map) | `SearchPayload` | `features/projects/api.ts:223` |

### Public Grader (2)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/public/grader/runs` | JSON (no response model declared) | `GraderRun` | `features/auth-public/PublicGraderPage.tsx:325` |
| GET | `/public/grader/runs/{grade_id}` | JSON (no response model declared) | `GraderRun` | `features/auth-public/PublicGraderPage.tsx:310` |

### Radar & Monthly Pulse (4)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/radar/subscriptions` | list of `RadarSubscription` | `RadarSubscription[]` | `features/intelligence/IntelligenceWorkspacePage.tsx:94` |
| POST | `/radar/subscriptions` | `RadarSubscription` {subscription_id, org_id, target_url, domain, plan_id, status, frequency, saved_prompts, created_at, last_run_at, +5 mo… | — | `features/intelligence/RadarExtras.tsx:23` |
| GET | `/radar/subscriptions/{subscription_id}/latest-diff` | JSON (no response model declared) | `RadarDiff` | `features/intelligence/RadarExtras.tsx:50` |
| POST | `/radar/subscriptions/{subscription_id}/pulse` | `RadarDiffResult` {diff_id, subscription_id, domain, timestamp, previous_run_id, current_run_id, score_deltas, current_scores, dom_changes,… | `unknown` | `features/intelligence/IntelligenceWorkspacePage.tsx:134` |

### Real Performance Data (2)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/integrations/performance/crux` | JSON (no response model declared) | `Field` | `features/seo/PageSpeedPanel.tsx:46`, `features/seo/PageSpeedPanel.tsx:51` |
| POST | `/integrations/performance/pagespeed` | JSON (no response model declared) | `Lab` | `features/seo/PageSpeedPanel.tsx:45` |

### Recurring Audits (3)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/recurring-audits` | JSON (no response model declared) | `{ schedules: RecurringAudit[] }` | `features/intelligence/IntelligenceWorkspacePage.tsx:87` |
| POST | `/recurring-audits` | JSON (no response model declared) | — | `features/intelligence/IntelligenceWorkspacePage.tsx:114` |
| DELETE | `/recurring-audits/{schedule_id}` | 204 No Content | — | `features/intelligence/IntelligenceWorkspacePage.tsx:126` |

### Remediation & Universal Patches (19)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/remediation/addons` | JSON (no response model declared) | `{ addons: ExecutionAddon[]; credit_balance: number }` | `features/billing/BillingWorkspacePage.tsx:40` |
| GET | `/remediation/download-pack/{analysis_id}` | JSON (no response model declared) | — | `features/remediation/RemediationWorkspacePage.tsx:326` |
| POST | `/remediation/findings/{analysis_id}/{finding_id}/assign` | JSON (no response model declared) | — | `components/drawers/FindingWorkPanel.tsx:111` |
| GET | `/remediation/findings/{analysis_id}/{finding_id}/retest-history` | JSON (no response model declared) | `RetestHistory` | `components/drawers/FindingWorkPanel.tsx:80` |
| GET | `/remediation/growth-board/{analysis_id}` | JSON (no response model declared) | `GrowthBoardLite`, `GrowthBoardResponse` | `features/dashboard/ValueLoopPanel.tsx:47`, `features/remediation/MonthlyGrowthBoard.tsx:160` |
| POST | `/remediation/outcomes/{job_id}/run` | JSON (no response model declared) | — | `features/remediation/MonthlyGrowthBoard.tsx:165` |
| GET | `/remediation/patches/{analysis_id}` | `PatchesResponse` {analysis_id, total_patches, safe_auto_count, human_approval_count, developer_required_count, patches, diff_summaries, pr… | `PatchesResponse \| PatchLite[]`, `PatchesResponse \| RemediationPatch[]` | `features/dashboard/ValueLoopPanel.tsx:42`, `features/remediation/RemediationWorkspacePage.tsx:152` |
| POST | `/remediation/patches/{patch_id}/apply` | JSON (no response model declared) | `{ message?: string }` | `features/remediation/RemediationWorkspacePage.tsx:185`, `features/remediation/RemediationWorkspacePage.tsx:190`, `features/remediation/RemediationWorkspacePage.tsx:192` |
| POST | `/remediation/patches/{patch_id}/approve` | `RemediationPatch` {patch_id, finding_id, title, category, risk_level, target_url, target_file, operation, before_snippet, after_snippet, +… | `{ message?: string }` | `features/remediation/RemediationWorkspacePage.tsx:185`, `features/remediation/RemediationWorkspacePage.tsx:190`, `features/remediation/RemediationWorkspacePage.tsx:192` |
| POST | `/remediation/patches/{patch_id}/assign` | `RemediationPatch` {patch_id, finding_id, title, category, risk_level, target_url, target_file, operation, before_snippet, after_snippet, +… | `{ message?: string }` | `features/remediation/RemediationWorkspacePage.tsx:185`, `features/remediation/RemediationWorkspacePage.tsx:190`, `features/remediation/RemediationWorkspacePage.tsx:192` |
| POST | `/remediation/patches/{patch_id}/preview` | JSON (no response model declared) | `PreviewResponse`, `{ message?: string }` | `features/remediation/RemediationWorkspacePage.tsx:185`, `features/remediation/RemediationWorkspacePage.tsx:190`, `features/remediation/RemediationWorkspacePage.tsx:192` +1 more |
| POST | `/remediation/patches/{patch_id}/reject` | `RemediationPatch` {patch_id, finding_id, title, category, risk_level, target_url, target_file, operation, before_snippet, after_snippet, +… | `{ message?: string }` | `features/remediation/RemediationWorkspacePage.tsx:185`, `features/remediation/RemediationWorkspacePage.tsx:190`, `features/remediation/RemediationWorkspacePage.tsx:192` |
| POST | `/remediation/patches/{patch_id}/rollback` | JSON (no response model declared) | `{ message?: string }` | `features/remediation/RemediationWorkspacePage.tsx:185`, `features/remediation/RemediationWorkspacePage.tsx:190`, `features/remediation/RemediationWorkspacePage.tsx:192` |
| POST | `/remediation/patches/{patch_id}/verify` | `VerificationResult` {patch_id, target_url, is_resolved, verified_at, details, status, before_score, after_score, score_delta, live_at} | `{ message?: string }` | `features/remediation/RemediationWorkspacePage.tsx:185`, `features/remediation/RemediationWorkspacePage.tsx:190`, `features/remediation/RemediationWorkspacePage.tsx:192` |
| POST | `/remediation/sprints` | JSON (no response model declared) | — | `features/remediation/RemediationWorkspacePage.tsx:214` |
| GET | `/remediation/sprints/{analysis_id}` | JSON (no response model declared) | `SprintsResponse` | `features/remediation/RemediationWorkspacePage.tsx:158` |
| POST | `/remediation/sprints/{sprint_id}/deploy` | JSON (no response model declared) | `{ summary?: { message?: string } }` | `features/remediation/RemediationWorkspacePage.tsx:229` |
| POST | `/remediation/verify-all/{analysis_id}` | list of `RemediationVerificationReport` | — | `features/remediation/RemediationWorkspacePage.tsx:239` |
| POST | `/remediation/verify-finding` | `RemediationVerificationReport` {verification_id, finding_id, analysis_id, target_url, stage, status, before_state, after_state, checks, pa… | `VerificationReport` | `components/drawers/FindingWorkPanel.tsx:155` |

### SAML SSO (5)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/auth/saml/discover` | JSON (no response model declared) | `{ login_url: string }` | `features/auth-public/SamlSignIn.tsx:18` |
| GET | `/auth/saml/idp` | JSON (no response model declared) | `IdpConfig` | `features/organisation/SamlPanel.tsx:33` |
| PUT | `/auth/saml/idp` | JSON (no response model declared) | — | `features/organisation/SamlPanel.tsx:60` |
| PUT | `/auth/saml/settings` | JSON (no response model declared) | — | `features/organisation/SamlPanel.tsx:64` |
| GET | `/auth/saml/sp-info` | JSON (no response model declared) | `SpInfo` | `features/organisation/SamlPanel.tsx:30` |

### SCIM 2.0 provisioning (3)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/orgs/scim` | JSON (no response model declared) | `ScimStatus` | `features/organisation/ScimPanel.tsx:20` |
| POST | `/orgs/scim/tokens` | JSON (no response model declared) | `{ token_id: string; bearer_token: string; note: string }` | `features/organisation/ScimPanel.tsx:22` |
| DELETE | `/orgs/scim/tokens/{token_id}` | JSON (no response model declared) | — | `features/organisation/ScimPanel.tsx:26` |

### SEO & AI Search Tools (5)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/tools/ai-crawler-checker` | JSON (no response model declared) | `Record<string, unknown>` | `features/tools/ToolsPage.tsx:18` |
| POST | `/tools/ai-visibility-gap` | JSON (no response model declared) | `Record<string, unknown>` | `features/tools/ToolsPage.tsx:18` |
| POST | `/tools/grounded-content-draft` | JSON (no response model declared) | `Record<string, unknown>` | `features/tools/ToolsPage.tsx:18` |
| POST | `/tools/llms-txt-generator` | JSON (no response model declared) | `Record<string, unknown>` | `features/tools/ToolsPage.tsx:18` |
| POST | `/tools/llms-txt-validator` | JSON (no response model declared) | `Record<string, unknown>` | `features/tools/ToolsPage.tsx:18` |

### SEO Connectors (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/seo/connectors` | list of `ConnectorStatus` | `SeoConnectorStatus[]` | `features/seo/useSeoWorkspaceData.ts:120` |

### SEO Orchestrator (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/seo/orchestrator/audits/{audit_id}/link-graph` | object (map) | `LinkGraphPayload` | `features/seo/useSeoWorkspaceData.ts:88` |

### SEO Unified API (15)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/seo/audits/{audit_id}` | object (map) | `SeoEngineOverview` | `features/seo/useSeoWorkspaceData.ts:53` |
| GET | `/seo/audits/{audit_id}/findings` | object (map) | `SeoEngineFindingsResponse` | `features/seo/useSeoWorkspaceData.ts:67` |
| GET | `/seo/audits/{audit_id}/history` | object (map) | `SeoHistoryResponse` | `features/seo/useSeoWorkspaceData.ts:140` |
| POST | `/seo/audits/{audit_id}/monthly-report` | object (map) | `Monthly` | `features/seo/SeoReportsPanel.tsx:56` |
| GET | `/seo/audits/{audit_id}/recommendations` | object (map) | `SeoRecommendationsResponse` | `features/seo/useSeoWorkspaceData.ts:133` |
| POST | `/seo/audits/{audit_id}/reports` | object (map) | `Publication` | `features/seo/SeoReportsPanel.tsx:51` |
| GET | `/seo/audits/{audit_id}/scores` | object (map) | `SeoScorecard` | `features/seo/useSeoWorkspaceData.ts:60` |
| GET | `/seo/audits/{audit_id}/tasks` | object (map) | `{ tasks?: SeoTaskRaw[] }` | `features/remediation/TaskBoard.tsx:73` |
| GET | `/seo/audits/{audit_id}/urls` | object (map) | `SeoUrlsResponse` | `features/seo/useSeoWorkspaceData.ts:75` |
| PATCH | `/seo/findings/{finding_id}` | object (map) | — | `features/remediation/TaskBoard.tsx:649` |
| POST | `/seo/findings/{finding_id}/tasks` | object (map) | — | `features/remediation/TaskBoard.tsx:383` |
| POST | `/seo/indexnow/submit` | object (map) | `IndexNowResult` | `features/remediation/ShipPanel.tsx:162` |
| GET | `/seo/reports/{report_id}` | JSON (no response model declared) | — | `features/seo/SeoReportsPanel.tsx:85` |
| PATCH | `/seo/tasks/{task_id}` | object (map) | — | `features/remediation/TaskBoard.tsx:381`, `features/remediation/TaskBoard.tsx:397` |
| POST | `/seo/tasks/{task_id}/verify` | object (map) | `Record<string, unknown>` | `features/remediation/TaskBoard.tsx:552` |

### Strategic Commercial Intelligence (12)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/intelligence/agency` | JSON (no response model declared) | `Portfolio` | `features/organisation/ClientPortfolioPage.tsx:61` |
| POST | `/intelligence/agency/clients` | JSON (no response model declared) | `ClientRow` | `features/organisation/ClientPortfolioPage.tsx:64` |
| DELETE | `/intelligence/agency/clients/{client_id}` | JSON (no response model declared) | — | `features/organisation/ClientPortfolioPage.tsx:67` |
| POST | `/intelligence/agency/clients/{client_id}/restore` | JSON (no response model declared) | — | `features/organisation/ClientPortfolioPage.tsx:68` |
| POST | `/intelligence/competitors/benchmark` | `CompetitiveBenchmarkResult` {target_domain, competitor_1_domain, competitor_2_domain, peers, target_overall_rank, peer_average_score, targ… | `Benchmark` | `features/intelligence/CompetitorsPanel.tsx:183` |
| POST | `/intelligence/competitors/reject` | JSON (no response model declared) | — | `features/intelligence/CompetitorsPanel.tsx:85` |
| DELETE | `/intelligence/competitors/rejections` | JSON (no response model declared) | — | `features/intelligence/CompetitorsPanel.tsx:86` |
| GET | `/intelligence/competitors/rejections` | JSON (no response model declared) | `{ rejected: string[] }` | `features/intelligence/CompetitorsPanel.tsx:81` |
| GET | `/intelligence/competitors/report` | `DristikCompetitiveReport` {target_domain, target_brand, market_niche, competitors, dimension_scores, landscape_coordinates, gap_matrix, ca… | `Report` | `features/intelligence/CompetitorsPanel.tsx:126` |
| GET | `/intelligence/competitors/suggestions` | JSON (no response model declared) | `{ suggestions: Suggestion[] }` | `features/intelligence/CompetitorsPanel.tsx:80` |
| GET | `/intelligence/lead-gen` | list of `CommercialOpportunity` | `SalesPageGap[]` | `features/audits/AuditDeepDives.tsx:118` |
| GET | `/intelligence/search-console` | `SearchConsoleAttributionReport` {domain, is_connected, status, reason, total_monthly_clicks, total_monthly_impressions, average_ctr, avera… | `SearchConsole` | `features/dashboard/TrafficPanel.tsx:56` |

### Streaming (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/analyses/{analysis_id}/stream` | JSON (no response model declared) | — | `features/live-audit/hooks/useLiveAuditSession.ts:133` |

### System (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/system/overview` | JSON (no response model declared) | `Record<string, unknown>` | `features/admin/AdminWorkspacePage.tsx:17` |

### Universal AI Connect (7)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/connect/ai-connections` | JSON (no response model declared) | `{ connections: AiConnection[] }` | `features/integrations/AiConnectionsPanel.tsx:70` |
| DELETE | `/connect/ai-connections/cleanup-revoked` | JSON (no response model declared) | — | `features/integrations/AiConnectionsPanel.tsx:72` |
| DELETE | `/connect/ai-connections/{connection_id}` | JSON (no response model declared) | — | `features/integrations/AiConnectionsPanel.tsx:185` |
| GET | `/connect/ai-connections/{connection_id}/activity` | JSON (no response model declared) | `{ events: ActivityEvent[] }` | `features/integrations/AiConnectionsPanel.tsx:225` |
| POST | `/connect/ai-connections/{connection_id}/revoke` | JSON (no response model declared) | — | `features/integrations/AiConnectionsPanel.tsx:184` |
| POST | `/connect/ai-connections/{connection_id}/rotate` | JSON (no response model declared) | `IssuedKey` | `features/integrations/AiConnectionsPanel.tsx:183` |
| POST | `/connect/ai-connections/{connection_id}/test-message` | JSON (no response model declared) | `{ status?: string }` | `features/integrations/AiConnectionsPanel.tsx:182` |

### Visitor Behaviour & Heatmaps (2)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/analyses/{analysis_id}/behavior` | object (map) | `BehaviorResponse` | `features/cro/BehaviorHeatmapPanel.tsx:132` |
| POST | `/analyses/{analysis_id}/behavior/refresh` | object (map) | `BehaviorResponse` | `features/cro/BehaviorHeatmapPanel.tsx:137` |

### Visual Intelligence & Events (3)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/analyses/{analysis_id}/events` | JSON (no response model declared) | `EventsHistoryResponse` | `features/live-audit/hooks/useLiveAuditSession.ts:81` |
| GET | `/analyses/{analysis_id}/pages/render` | text/html | — | `features/live-audit/components/LiveWebsiteInspector.tsx:69` |
| GET | `/analyses/{analysis_id}/visuals` | JSON (no response model declared) | `VisualIndexResponse` | `features/live-audit/hooks/useLiveAuditSession.ts:91` |

### Workflows (26)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/workflows` | JSON (no response model declared) | `{ workflows: Workflow[] }` | `features/workflows/api.ts:86` |
| POST | `/projects/{project_id}/workflows` | JSON (no response model declared) | `{ id: string }, Workflow`, `{ id: string; decision: string }` | `features/workflows/LibraryViews.tsx:21`, `features/workflows/LibraryViews.tsx:24`, `features/workflows/LibraryViews.tsx:91` +1 more |
| GET | `/projects/{project_id}/workflows-approvals` | JSON (no response model declared) | `{ approvals: Approval[] }` | `features/workflows/api.ts:93` |
| POST | `/projects/{project_id}/workflows-approvals/{approval_id}` | JSON (no response model declared) | `{ id: string; decision: string }` | `features/workflows/RunViews.tsx:224` |
| GET | `/projects/{project_id}/workflows-costs` | JSON (no response model declared) | `Costs` | `features/workflows/api.ts:94` |
| GET | `/projects/{project_id}/workflows-events` | JSON (no response model declared) | `{ events: EventRow[]; detectors: Record<string, Detector> }` | `features/workflows/api.ts:95` |
| POST | `/projects/{project_id}/workflows-events/detect` | JSON (no response model declared) | `void, { runs_started: number }` | `features/workflows/RunViews.tsx:182` |
| POST | `/projects/{project_id}/workflows-events/test` | JSON (no response model declared) | `{ event_type: string }, { runs_started: number }` | `features/workflows/RunViews.tsx:183` |
| GET | `/projects/{project_id}/workflows-inbox` | JSON (no response model declared) | `{ notifications: Notification[] }` | `features/workflows/WorkflowExtras.tsx:79` |
| GET | `/projects/{project_id}/workflows-runs` | JSON (no response model declared) | `{ runs: Run[] }` | `features/workflows/api.ts:91` |
| GET | `/projects/{project_id}/workflows-runs/{run_id}` | JSON (no response model declared) | `RunDetail` | `features/workflows/api.ts:92` |
| POST | `/projects/{project_id}/workflows-runs/{run_id}/{action}` | JSON (no response model declared) | `{ action: string }` | `features/workflows/RunViews.tsx:62` |
| GET | `/projects/{project_id}/workflows/meta` | JSON (no response model declared) | `Meta` | `features/workflows/api.ts:85` |
| GET | `/projects/{project_id}/workflows/templates` | JSON (no response model declared) | `{ templates: Template[] }` | `features/workflows/api.ts:88` |
| DELETE | `/projects/{project_id}/workflows/templates/{template_id}` | JSON (no response model declared) | `{ id: string }` | `features/workflows/LibraryViews.tsx:90` |
| POST | `/projects/{project_id}/workflows/validate` | JSON (no response model declared) | `Validation` | `features/workflows/Builder.tsx:64` |
| GET | `/projects/{project_id}/workflows/{workflow_id}` | JSON (no response model declared) | `Workflow` | `features/workflows/api.ts:87` |
| PUT | `/projects/{project_id}/workflows/{workflow_id}` | JSON (no response model declared) | `Workflow`, `void, Workflow` | `features/workflows/Builder.tsx:124`, `features/workflows/LibraryViews.tsx:143` |
| GET | `/projects/{project_id}/workflows/{workflow_id}/audit` | JSON (no response model declared) | `{ audit: AuditRow[] }` | `features/workflows/api.ts:96` |
| POST | `/projects/{project_id}/workflows/{workflow_id}/publish` | JSON (no response model declared) | `void, Workflow` | `features/workflows/Builder.tsx:125` |
| POST | `/projects/{project_id}/workflows/{workflow_id}/runs` | JSON (no response model declared) | `{ id: string }, { run_id: string }`, `{ test: boolean }, { run_id: string }` | `features/workflows/Builder.tsx:126`, `features/workflows/LibraryViews.tsx:23` |
| POST | `/projects/{project_id}/workflows/{workflow_id}/save-as-template` | JSON (no response model declared) | `void` | `features/workflows/LibraryViews.tsx:89` |
| GET | `/projects/{project_id}/workflows/{workflow_id}/signing-secret` | JSON (no response model declared) | `{ secret: string; headers: string[] }` | `features/workflows/WorkflowExtras.tsx:20` |
| POST | `/projects/{project_id}/workflows/{workflow_id}/status` | JSON (no response model declared) | `{ id: string; status: string }` | `features/workflows/LibraryViews.tsx:22` |
| GET | `/projects/{project_id}/workflows/{workflow_id}/versions/{version}` | JSON (no response model declared) | — | `features/workflows/api.ts:69` |
| POST | `/projects/{project_id}/workflows/{workflow_id}/versions/{version}/restore` | JSON (no response model declared) | — | `features/workflows/WorkflowExtras.tsx:13` |

### enterprise-integrations (36)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/integrations-center/alerts` | object (map) | `{ alerts: Alert[] }` | `features/integrations-center/api.ts:77` |
| GET | `/integrations-center/api-keys` | object (map) | `{ keys: ApiKey[]; scopes: string[] }` | `features/integrations-center/api.ts:68` |
| POST | `/integrations-center/api-keys` | object (map) | `ApiKey` | `features/integrations-center/api.ts:104` |
| DELETE | `/integrations-center/api-keys/{token_id}` | object (map) | — | `features/integrations-center/api.ts:105` |
| GET | `/integrations-center/attribution` | object (map) | `Attribution` | `features/integrations-center/api.ts:84` |
| GET | `/integrations-center/bi` | object (map) | `BiSettings` | `features/integrations-center/api.ts:82` |
| GET | `/integrations-center/bi/looker-connector/{name}` | JSON (no response model declared) | — | `features/integrations-center/Views.tsx:496` |
| GET | `/integrations-center/connected-clients` | object (map) | `{ clients: Grant[] }` | `features/integrations-center/api.ts:70` |
| DELETE | `/integrations-center/connected-clients/{family_id}` | object (map) | — | `features/integrations-center/api.ts:108` |
| POST | `/integrations-center/connections/credentials` | object (map) | `{ connection: Connection }` | `features/integrations-center/api.ts:95` |
| POST | `/integrations-center/connections/oauth/start` | object (map) | `{ connection_id: string; authorize_url: string }` | `features/integrations-center/api.ts:93` |
| PATCH | `/integrations-center/connections/{cid}` | object (map) | `{ connection: Connection }` | `features/integrations-center/api.ts:101` |
| POST | `/integrations-center/connections/{cid}/disconnect` | object (map) | — | `features/integrations-center/api.ts:99` |
| POST | `/integrations-center/connections/{cid}/refresh` | object (map) | `{ connection: Connection }` | `features/integrations-center/api.ts:98` |
| POST | `/integrations-center/connections/{cid}/sync` | object (map) | `Run` | `features/integrations-center/api.ts:97` |
| POST | `/integrations-center/connections/{cid}/verify` | object (map) | `{ connection: Connection }` | `features/integrations-center/api.ts:96` |
| GET | `/integrations-center/deliveries` | object (map) | `{ deliveries: Delivery[] }` | `features/integrations-center/api.ts:76` |
| GET | `/integrations-center/export-log` | object (map) | `{ exports: FeedLog[] }` | `features/integrations-center/api.ts:73` |
| GET | `/integrations-center/mcp` | object (map) | `McpSettings` | `features/integrations-center/api.ts:81` |
| GET | `/integrations-center/monday/{cid}/boards` | object (map) | `{ boards: Board[]; users: { id: string; name: string }[] }` | `features/integrations-center/api.ts:80` |
| GET | `/integrations-center/oauth-clients` | object (map) | `{ clients: OAuthClient[] }` | `features/integrations-center/api.ts:69` |
| POST | `/integrations-center/oauth-clients` | object (map) | `OAuthClient` | `features/integrations-center/api.ts:106` |
| DELETE | `/integrations-center/oauth-clients/{client_id}` | object (map) | — | `features/integrations-center/api.ts:107` |
| GET | `/integrations-center/overview` | object (map) | `Overview` | `features/integrations-center/api.ts:65` |
| GET | `/integrations-center/runs` | object (map) | `{ runs: Run[] }` | `features/integrations-center/api.ts:66` |
| GET | `/integrations-center/security-log` | object (map) | `{ events: LogEvent[] }` | `features/integrations-center/api.ts:72` |
| GET | `/integrations-center/subscriptions` | object (map) | `{ subscriptions: Subscription[]; events: Record<string, string>; default_thresholds: Rec… | `features/integrations-center/api.ts:75` |
| POST | `/integrations-center/subscriptions` | object (map) | `{ subscription: Subscription }` | `features/integrations-center/api.ts:110` |
| DELETE | `/integrations-center/subscriptions/{sid}` | object (map) | — | `features/integrations-center/api.ts:112` |
| PATCH | `/integrations-center/subscriptions/{sid}` | object (map) | — | `features/integrations-center/api.ts:111` |
| POST | `/integrations-center/subscriptions/{sid}/test` | object (map) | `{ delivered: boolean; status: string \| null; error: string \| null }` | `features/integrations-center/api.ts:113` |
| GET | `/integrations-center/tasks` | object (map) | `{ tasks: TaskLink[] }` | `features/integrations-center/api.ts:78` |
| POST | `/integrations-center/tasks` | object (map) | `{ task: TaskLink & { created: boolean; unmapped_columns?: string[] } }` | `features/integrations-center/api.ts:116` |
| PATCH | `/integrations-center/tasks/{link_id}` | object (map) | `{ task: TaskLink }` | `features/integrations-center/api.ts:118` |
| GET | `/oauth2/consent` | object (map) | `Consent` | `features/integrations-center/OAuthConsentPage.tsx:18` |
| POST | `/oauth2/consent` | object (map) | `{ redirect_to: string }` | `features/integrations-center/OAuthConsentPage.tsx:22` |

### platform (14)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/platform/ai-usage` | object (map) | `Usage` | `features/platform/api.ts:60` |
| GET | `/platform/ai-usage/calls` | object (map) | `{ calls: AiCall[] }` | `features/platform/api.ts:63` |
| GET | `/platform/budgets` | object (map) | `{ budgets: Budget[]; features: Record<string, string>; job_features: string[] }` | `features/platform/api.ts:65` |
| PUT | `/platform/budgets` | object (map) | `{ budget: Budget }` | `features/platform/api.ts:84` |
| DELETE | `/platform/budgets/{budget_id}` | object (map) | `{ deleted: boolean }` | `features/platform/api.ts:85` |
| GET | `/platform/data-health` | object (map) | `{ latest: HealthRun \| null; history: HealthRun[] }` | `features/platform/api.ts:75` |
| POST | `/platform/data-health/run` | object (map) | `HealthRun` | `features/platform/api.ts:88` |
| GET | `/platform/entities` | object (map) | `{ entities: Entity[] }` | `features/platform/api.ts:76` |
| GET | `/platform/evidence/classes` | object (map) | `{ classes: { key: string; description: string; presentable_as_measurement: boolean }[]; … | `features/platform/api.ts:70` |
| GET | `/platform/evidence/{kind}` | object (map) | `{ items: { id: string; label: string; at: string \| null; status: string }[] }` | `features/platform/api.ts:72` |
| GET | `/platform/evidence/{kind}/trace` | object (map) | `Envelope` | `features/platform/api.ts:74` |
| GET | `/platform/executions` | object (map) | `Executions` | `features/platform/api.ts:68` |
| POST | `/platform/executions/{source}/{eid}/cancel` | object (map) | `{ state: string }` | `features/platform/api.ts:86` |
| POST | `/platform/executions/{source}/{eid}/retry` | object (map) | `{ state: string }` | `features/platform/api.ts:87` |

## Not meant for the UI

Called by browsers of third parties, providers, SDKs or ops tooling rather than by Dristik's own screens. Listed so the count adds up.

| Method | Path | What it does |
|---|---|---|
| GET | `/.well-known/fastly/logging/challenge (root, outside /api/v1)` |  |
| GET | `/.well-known/oauth-authorization-server (root, outside /api/v1)` | As Metadata |
| GET | `/.well-known/oauth-protected-resource (root, outside /api/v1)` | Resource Metadata |
| GET | `/.well-known/oauth-protected-resource/api/v1/mcp (root, outside /api/v1)` | Resource Metadata |
| POST | `/analytics/collect` | Collect Events |
| GET | `/analytics/health` | Analytics Health |
| GET | `/analytics/sdk/dristik-events.js` | Serve Telemetry Sdk |
| GET | `/analytics/sdk/snippet` | Get Telemetry Snippet |
| GET | `/auth/oauth/{provider}/callback` | Oauth Sso Callback |
| POST | `/auth/saml/{org_id}/acs` | Acs |
| GET | `/auth/saml/{org_id}/login` | Login |
| GET | `/auth/saml/{org_id}/metadata` | Metadata |
| GET | `/connectors/google/oauth/authorize` | Google Oauth Authorize |
| GET | `/connectors/google/oauth/callback` | Google Oauth Callback |
| POST | `/connectors/google/oauth/quick-connect` | Google Oauth Quick Connect |
| GET | `/connectors/google/oauth/status` | Google Oauth Status |
| GET | `/connectors/google_analytics/oauth/authorize` | Google Analytics Oauth Authorize |
| GET | `/connectors/oauth/callback` | Oauth Callback |
| GET | `/connectors/oauth/providers` | List Oauth Providers |
| GET | `/connectors/oauth/{provider}/authorize` | Oauth Authorize |
| POST | `/connectors/webhooks/github` | Receive Github Webhook |
| POST | `/connectors/webhooks/slack/{integration_id}` | Receive Slack Webhook |
| POST | `/connectors/webhooks/stripe` | Receive Stripe Webhook |
| POST | `/connectors/webhooks/telegram/{integration_id}` | Receive Telegram Webhook |
| GET | `/connectors/webhooks/whatsapp/{integration_id}` | Verify Whatsapp Webhook |
| POST | `/connectors/webhooks/whatsapp/{integration_id}` | Receive Whatsapp Webhook |
| GET | `/connectors/{integration_id}/health` | Check Integration Health |
| GET | `/docs (root, outside /api/v1)` |  |
| POST | `/enterprise/ingest/events` | Ingest Behavioral Event |
| GET | `/enterprise/sdk/dristik-events.js` | Serve Event Sdk |
| GET | `/external-authority/oauth/callback` | Oauth Callback |
| POST | `/external-authority/oauth/start` | Oauth Start |
| GET | `/geo-pipeline/tracked-domains` | List Geo Tracked Domains |
| GET | `/health (root, outside /api/v1)` | Health Check |
| GET | `/health/ready (root, outside /api/v1)` | Readiness Check |
| GET | `/integrations-center/oauth/callback` | Oauth Callback |
| GET | `/integrations/github-app/callback` |  |
| GET | `/llms.txt (root, outside /api/v1)` | Llms Txt Endpoint |
| GET | `/mcp` | Mcp Server Info |
| POST | `/mcp` | Mcp Json Rpc |
| GET | `/mcp/sse` | Mcp Sse |
| GET | `/oauth2/authorize` | Authorize |
| POST | `/oauth2/token` | Token |
| GET | `/openapi.json/download (root, outside /api/v1)` |  |
| GET | `/openapi/download` |  |
| GET | `/openapi/markdown` |  |
| POST | `/payments/webhooks/razorpay` | Razorpay Webhook |
| GET | `/public/grade` | Get Grade Public Website |
| POST | `/public/grade` | Grade Public Website |
| GET | `/public/grade/{domain_slug}` | Get Cached Grade By Slug |
| GET | `/public/pitch-reports/{token}/html` | Public Report Html |
| GET | `/redoc (root, outside /api/v1)` |  |
| GET | `/scim/v2/Groups` | List Groups |
| POST | `/scim/v2/Groups` | Create Group |
| DELETE | `/scim/v2/Groups/{group_id}` | Delete Group |
| GET | `/scim/v2/Groups/{group_id}` | Get Group |
| PATCH | `/scim/v2/Groups/{group_id}` | Patch Group |
| GET | `/scim/v2/ResourceTypes` | Resource Types |
| GET | `/scim/v2/ServiceProviderConfig` | Scim Service Provider Config |
| GET | `/scim/v2/Users` | List Users |
| POST | `/scim/v2/Users` | Create User |
| DELETE | `/scim/v2/Users/{user_id}` | Delete User |
| GET | `/scim/v2/Users/{user_id}` | Get User |
| PATCH | `/scim/v2/Users/{user_id}` | Patch User |
| PUT | `/scim/v2/Users/{user_id}` | Replace User |
| GET | `/telemetry/ingest/{source_id}` | Ingest Probe |
| POST | `/telemetry/ingest/{source_id}` | Ingest Endpoint |

## Complete Endpoint Inventory

Complete list of all **1288 live backend operations** across **1155 paths** extracted directly from `app.openapi()` on 2026-12-17, grouped by OpenAPI tag. Full paths (including `/api/v1` prefix where applicable) are shown.

### AEO Intelligence (7)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/reports/{analysis_id}/aeo-analytics` | Get Aeo Analytics | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/aeo-analytics/history` | Get Aeo Analytics History | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/aeo-intelligence` | Get Aeo Intelligence | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/aeo-remediations` | List Aeo Remediations | JSON (no response model declared) |
| POST | `/api/v1/reports/{analysis_id}/aeo-remediations/{proposal_id}/approve` | Approve Aeo Remediation | JSON (no response model declared) |
| POST | `/api/v1/reports/{analysis_id}/aeo-remediations/{proposal_id}/execute` | Execute Aeo Remediation | JSON (no response model declared) |
| POST | `/api/v1/reports/{analysis_id}/aeo-remediations/{proposal_id}/verify` | Verify Aeo Remediation | JSON (no response model declared) |

### Agency Pitch Workspaces (23)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/agency/branding` | Get Branding | object (map) |
| PUT | `/api/v1/agency/branding` | Set Branding | object (map) |
| PUT | `/api/v1/agency/caps` | Set Caps | object (map) |
| GET | `/api/v1/agency/conversions` | Conversions | object (map) |
| PUT | `/api/v1/agency/mode` | Set Mode | object (map) |
| GET | `/api/v1/agency/overview` | Overview | object (map) |
| GET | `/api/v1/agency/pitches` | Pitches | array (object) |
| POST | `/api/v1/agency/pitches` | Create Pitch | object (map) |
| GET | `/api/v1/agency/pitches/{pitch_id}` | Get Pitch | object (map) |
| POST | `/api/v1/agency/pitches/{pitch_id}/convert` | Convert | object (map) |
| POST | `/api/v1/agency/pitches/{pitch_id}/expire` | Expire | object (map) |
| POST | `/api/v1/agency/pitches/{pitch_id}/jobs` | Start Job | object (map) |
| POST | `/api/v1/agency/pitches/{pitch_id}/jobs/{job_id}/cancel` | Cancel Job | object (map) |
| PUT | `/api/v1/agency/pitches/{pitch_id}/prompts` | Update Prompts | object (map) |
| GET | `/api/v1/agency/pitches/{pitch_id}/report-preview` | Report Preview | object (map) |
| POST | `/api/v1/agency/pitches/{pitch_id}/reports` | Create Report | object (map) |
| GET | `/api/v1/agency/pitches/{pitch_id}/reports/{report_id}` | Get Report | object (map) |
| GET | `/api/v1/agency/pitches/{pitch_id}/reports/{report_id}/pdf` | Report Pdf | JSON (no response model declared) |
| POST | `/api/v1/agency/pitches/{pitch_id}/reports/{report_id}/revoke` | Revoke Report | object (map) |
| POST | `/api/v1/agency/pitches/{pitch_id}/reports/{report_id}/rotate` | Rotate Report | object (map) |
| GET | `/api/v1/public/pitch-reports/{token}` | Public Report | object (map) |
| GET | `/api/v1/public/pitch-reports/{token}/html` | Public Report Html | text/html |
| GET | `/api/v1/public/pitch-reports/{token}/pdf` | Public Report Pdf | JSON (no response model declared) |

### Agency White-Labeling (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/tenancy/white-label` | Get White Label Config | JSON (no response model declared) |
| PUT | `/api/v1/tenancy/white-label` | Update White Label Config | JSON (no response model declared) |
| POST | `/api/v1/tenancy/white-label/verify-dns` | Verify White Label Dns | JSON (no response model declared) |

### Agent Discovery (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/llms-full.txt` | Llms Full Txt Endpoint | JSON (no response model declared) |
| GET | `/llms.txt` | Llms Txt Endpoint | JSON (no response model declared) |

### Agent Pages (36)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects/{project_id}/agent-pages/bot-access` | Bot Access | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/cache-health` | Cache Health | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/candidates` | Candidates | object (map) |
| POST | `/api/v1/projects/{project_id}/agent-pages/compile` | Compile Many | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/delivery` | Delivery | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/deployments` | Deployments | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/edge/keys` | List Keys | object (map) |
| POST | `/api/v1/projects/{project_id}/agent-pages/edge/keys` | Create Key | object (map) |
| DELETE | `/api/v1/projects/{project_id}/agent-pages/edge/keys/{key_id}` | Revoke Key | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/edge/script` | Edge Script | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/events` | Events | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/meta` | Meta | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/overview` | Overview | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/pages` | List Pages | object (map) |
| POST | `/api/v1/projects/{project_id}/agent-pages/pages` | Add Pages | object (map) |
| DELETE | `/api/v1/projects/{project_id}/agent-pages/pages/{page_id}` | Delete Page | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/pages/{page_id}` | Get Page | object (map) |
| PATCH | `/api/v1/projects/{project_id}/agent-pages/pages/{page_id}` | Patch Page | object (map) |
| POST | `/api/v1/projects/{project_id}/agent-pages/pages/{page_id}/check` | Check Now | object (map) |
| POST | `/api/v1/projects/{project_id}/agent-pages/pages/{page_id}/compile` | Compile One | object (map) |
| POST | `/api/v1/projects/{project_id}/agent-pages/pages/{page_id}/invalidate` | Invalidate | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/pages/{page_id}/performance` | Page Performance | object (map) |
| POST | `/api/v1/projects/{project_id}/agent-pages/pages/{page_id}/rollback` | Rollback | object (map) |
| POST | `/api/v1/projects/{project_id}/agent-pages/pages/{page_id}/verify` | Verify | object (map) |
| POST | `/api/v1/projects/{project_id}/agent-pages/pages/{page_id}/withdraw` | Withdraw | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/review` | Review Queue | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/settings` | Get Settings | object (map) |
| PUT | `/api/v1/projects/{project_id}/agent-pages/settings` | Put Settings | object (map) |
| POST | `/api/v1/projects/{project_id}/agent-pages/simulate` | Simulate | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/tokens` | Tokens | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/versions/{a}/diff/{b}` | Diff | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/versions/{version_id}` | Get Version | object (map) |
| POST | `/api/v1/projects/{project_id}/agent-pages/versions/{version_id}/approve` | Approve | object (map) |
| GET | `/api/v1/projects/{project_id}/agent-pages/versions/{version_id}/preview` | Preview | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/agent-pages/versions/{version_id}/publish` | Publish | object (map) |
| POST | `/api/v1/projects/{project_id}/agent-pages/versions/{version_id}/reject` | Reject | object (map) |

### Agent Pages Edge (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/axp/edge/page/{version_id}` | Edge Page | JSON (no response model declared) |
| POST | `/api/v1/axp/edge/resolve` | Edge Resolve | JSON (no response model declared) |
| GET | `/api/v1/axp/edge/serve` | Edge Serve | JSON (no response model declared) |

### AI Connection Onboarding (6)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/connect/ai-onboarding/handshake/{connection_id}` | Pair Ai Connection | JSON (no response model declared) |
| POST | `/api/v1/connect/ai-onboarding/kit` | Create Onboarding Kit | JSON (no response model declared) |
| POST | `/api/v1/connect/ai-onboarding/prompt` | Onboarding Prompt | JSON (no response model declared) |
| POST | `/api/v1/connect/ai-onboarding/response` | Submit Ai Response | JSON (no response model declared) |
| GET | `/api/v1/connect/ai-onboarding/submissions` | List Submissions | JSON (no response model declared) |
| GET | `/api/v1/connect/ai-onboarding/submissions/{submission_id}` | Get Submission | JSON (no response model declared) |

### AI Crawler Telemetry (25)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/alerts` | List Alerts | object (map) |
| POST | `/api/v1/projects/{project_id}/crawler-telemetry/alerts/evaluate` | Evaluate | object (map) |
| POST | `/api/v1/projects/{project_id}/crawler-telemetry/alerts/{alert_id}/{action}` | Alert Action | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/batches` | List Batches | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/batches/{batch_id}` | Get Batch | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/bots` | Bots Explorer | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/errors` | Errors | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/events` | Events | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/events/{event_id}` | Event | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/meta` | Meta | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/performance` | Performance | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/settings` | Get Settings | object (map) |
| PUT | `/api/v1/projects/{project_id}/crawler-telemetry/settings` | Put Settings | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/sources` | List Sources | object (map) |
| POST | `/api/v1/projects/{project_id}/crawler-telemetry/sources` | Create Source | object (map) |
| DELETE | `/api/v1/projects/{project_id}/crawler-telemetry/sources/{source_id}` | Delete Source | object (map) |
| PATCH | `/api/v1/projects/{project_id}/crawler-telemetry/sources/{source_id}` | Patch Source | object (map) |
| POST | `/api/v1/projects/{project_id}/crawler-telemetry/sources/{source_id}/pull` | Pull Now | object (map) |
| POST | `/api/v1/projects/{project_id}/crawler-telemetry/sources/{source_id}/rotate` | Rotate | object (map) |
| POST | `/api/v1/projects/{project_id}/crawler-telemetry/sources/{source_id}/upload` | Upload | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/summary` | Summary | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/timeline` | Timeline | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/urls` | Urls | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/urls/detail` | Url Detail | object (map) |
| GET | `/api/v1/projects/{project_id}/crawler-telemetry/verification` | Verification | object (map) |

### AI Crawler Telemetry Ingestion (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/telemetry/firehose/{source_id}` | Firehose | JSON (no response model declared) |
| GET | `/api/v1/telemetry/ingest/{source_id}` | Ingest Probe | JSON (no response model declared) |
| POST | `/api/v1/telemetry/ingest/{source_id}` | Ingest Endpoint | JSON (no response model declared) |

### AI Files (24)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects/{project_id}/ai-files/deploy/{target}/instructions` | Instructions | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-files/deploy/{target}/redeploy` | Redeploy | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-files/deployments` | Deployments | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-files/integrations` | Integrations | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-files/keys` | Create Key | object (map) |
| DELETE | `/api/v1/projects/{project_id}/ai-files/keys/{key_id}` | Revoke Key | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-files/meta` | Meta | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-files/overview` | Overview | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-files/policy` | Get Policy | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-files/policy/preview` | Preview Policy | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-files/releases` | List Releases | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-files/releases` | Generate | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-files/releases/{a}/diff/{b}` | Diff | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-files/releases/{release_id}` | Get Release | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-files/releases/{release_id}/approve` | Approve | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-files/releases/{release_id}/files/{name}` | Download | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/ai-files/releases/{release_id}/publish` | Publish | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-files/releases/{release_id}/reject` | Reject | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-files/releases/{release_id}/rollback` | Rollback | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-files/settings` | Get Settings | object (map) |
| PUT | `/api/v1/projects/{project_id}/ai-files/settings` | Put Settings | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-files/validate` | Validate | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-files/validations` | Validations | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-files/webhook-secret` | Webhook Secret | object (map) |

### AI Files Serve (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/ai-files/serve/{name}` | Serve | JSON (no response model declared) |

### AI Readiness (29)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects/{project_id}/readiness/bulk` | List Bulk | array (object) |
| POST | `/api/v1/projects/{project_id}/readiness/bulk` | Start Bulk | object (map) |
| GET | `/api/v1/projects/{project_id}/readiness/bulk/{batch_id}` | Get Bulk | object (map) |
| GET | `/api/v1/projects/{project_id}/readiness/citation` | Citation Dashboard | object (map) |
| POST | `/api/v1/projects/{project_id}/readiness/citation/assess` | Assess | object (map) |
| GET | `/api/v1/projects/{project_id}/readiness/citation/assessments` | List Assessments | array (object) |
| GET | `/api/v1/projects/{project_id}/readiness/citation/assessments/{assessment_id}` | Get Assessment | object (map) |
| GET | `/api/v1/projects/{project_id}/readiness/citation/cited` | Cited | object (map) |
| GET | `/api/v1/projects/{project_id}/readiness/compare` | List Compare | array (object) |
| POST | `/api/v1/projects/{project_id}/readiness/compare` | Compare | object (map) |
| GET | `/api/v1/projects/{project_id}/readiness/compare/{comparison_id}` | Get Compare | object (map) |
| POST | `/api/v1/projects/{project_id}/readiness/drafts` | Grade Draft | object (map) |
| POST | `/api/v1/projects/{project_id}/readiness/grade` | Grade Url | object (map) |
| GET | `/api/v1/projects/{project_id}/readiness/grades` | List Grades | array (object) |
| GET | `/api/v1/projects/{project_id}/readiness/grades/{grade_id}` | Get Grade | object (map) |
| GET | `/api/v1/projects/{project_id}/readiness/grades/{grade_id}/evidence` | Grade Evidence | object (map) |
| POST | `/api/v1/projects/{project_id}/readiness/grades/{grade_id}/reproduce` | Reproduce | object (map) |
| GET | `/api/v1/projects/{project_id}/readiness/grades/{grade_id}/source` | Grade Source | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/readiness/meta` | Meta | object (map) |
| GET | `/api/v1/projects/{project_id}/readiness/model` | Model Overview | object (map) |
| POST | `/api/v1/projects/{project_id}/readiness/model/train` | Train | object (map) |
| GET | `/api/v1/projects/{project_id}/readiness/overview` | Overview | object (map) |
| GET | `/api/v1/projects/{project_id}/readiness/pages` | Latest Pages | array (object) |
| GET | `/api/v1/projects/{project_id}/readiness/queue` | Queue | object (map) |
| GET | `/api/v1/projects/{project_id}/readiness/queue/export.csv` | Queue Csv | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/readiness/queue/{rec_id}` | Get Rec | object (map) |
| PATCH | `/api/v1/projects/{project_id}/readiness/queue/{rec_id}` | Patch Rec | object (map) |
| POST | `/api/v1/projects/{project_id}/readiness/queue/{rec_id}/recheck` | Recheck | object (map) |
| GET | `/api/v1/projects/{project_id}/readiness/trends` | Trends | object (map) |

### AI Shopping (37)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects/{project_id}/shopping/amazon/listings` | List Listings | object (map) |
| POST | `/api/v1/projects/{project_id}/shopping/amazon/listings` | Save Listing | object (map) |
| POST | `/api/v1/projects/{project_id}/shopping/amazon/listings/import` | Import Listings | object (map) |
| DELETE | `/api/v1/projects/{project_id}/shopping/amazon/listings/{listing_id}` | Delete Listing | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/amazon/listings/{listing_id}` | Get Listing | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/catalog/changes` | List Changes | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/catalog/connections` | Catalog Connections | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/catalog/duplicates` | List Duplicates | object (map) |
| POST | `/api/v1/projects/{project_id}/shopping/catalog/page-checks` | Page Checks | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/catalog/products` | List Products | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/catalog/products/{product_key}` | Product Detail | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/catalog/sources` | List Sources | object (map) |
| POST | `/api/v1/projects/{project_id}/shopping/catalog/sources` | Add Source | object (map) |
| DELETE | `/api/v1/projects/{project_id}/shopping/catalog/sources/{source_id}` | Delete Source | object (map) |
| PATCH | `/api/v1/projects/{project_id}/shopping/catalog/sources/{source_id}` | Patch Source | object (map) |
| POST | `/api/v1/projects/{project_id}/shopping/catalog/sources/{source_id}/sync` | Sync Source | JSON |
| GET | `/api/v1/projects/{project_id}/shopping/catalog/syncs` | List Syncs | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/competitors` | Competitors | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/health` | Product Health | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/matches` | Matches | object (map) |
| POST | `/api/v1/projects/{project_id}/shopping/matches/rematch` | Rematch | object (map) |
| POST | `/api/v1/projects/{project_id}/shopping/matches/{row_id}` | Review Match | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/merchants` | Merchants | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/meta` | Meta | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/observations` | Observations | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/observations/{obs_id}` | Observation | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/overview` | Overview | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/products/compare` | Compare | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/prompts` | List Prompts | object (map) |
| POST | `/api/v1/projects/{project_id}/shopping/prompts` | Add Prompt | object (map) |
| DELETE | `/api/v1/projects/{project_id}/shopping/prompts/{prompt_id}` | Delete Prompt | object (map) |
| PATCH | `/api/v1/projects/{project_id}/shopping/prompts/{prompt_id}` | Patch Prompt | object (map) |
| POST | `/api/v1/projects/{project_id}/shopping/run` | Run | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/runs` | List Runs | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/settings` | Get Settings | object (map) |
| PUT | `/api/v1/projects/{project_id}/shopping/settings` | Put Settings | object (map) |
| GET | `/api/v1/projects/{project_id}/shopping/sku-visibility` | Sku Visibility | object (map) |

### AI Visibility (23)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects/{project_id}/ai-visibility/citations` | Citation Analytics | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/compare` | Compare | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/competitors` | Competitors | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/engine-comparison` | Engine Comparison | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/engines` | Engines | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/geo` | Geo | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/observations` | Observations | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/observations/{observation_id}` | Observation | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/overview` | Overview | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/prompt-performance` | Prompt Performance | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/prompts` | List Prompts | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-visibility/prompts` | Create Prompt | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-visibility/prompts/bulk-enable` | Bulk Enable | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-visibility/prompts/import` | Import Prompts | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/prompts/suggestions` | Suggestions | object (map) |
| DELETE | `/api/v1/projects/{project_id}/ai-visibility/prompts/{prompt_id}` | Archive Prompt | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/prompts/{prompt_id}` | Prompt Detail | object (map) |
| PATCH | `/api/v1/projects/{project_id}/ai-visibility/prompts/{prompt_id}` | Update Prompt | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-visibility/run` | Run Now | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/runs` | Runs | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/settings` | Get Settings | object (map) |
| PUT | `/api/v1/projects/{project_id}/ai-visibility/settings` | Put Settings | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/trends` | Trends | object (map) |

### AI Visibility: Geography (11)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects/{project_id}/ai-visibility/geo/capabilities` | Capabilities | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/geo/citation-history` | Citation History | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/geo/cities` | Cities | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/geo/countries` | Countries | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/geo/execution` | Execution | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/geo/locations` | Locations | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/geo/opportunities` | Opportunities | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-visibility/geo/opportunities/send-to-studio` | Geo Send To Studio | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/geo/prompts/{prompt_id}` | Prompt Across | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/geo/rankings` | Rankings | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/geo/registry` | Registry | object (map) |

### AI Visibility: Perception (13)

| Method | Path | What it does | Output |
|---|---|---|---|
| DELETE | `/api/v1/projects/{project_id}/ai-visibility/perception/claims/{claim_id}/review` | Clear Review | object (map) |
| PUT | `/api/v1/projects/{project_id}/ai-visibility/perception/claims/{claim_id}/review` | Review Claim | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/perception/competitors` | Competitors | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/perception/dashboard` | Dashboard | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/perception/engines` | Engines | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/perception/evidence` | Evidence | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/perception/heatmap` | Heatmap | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/perception/meta` | Meta | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/perception/narratives` | Narratives | object (map) |
| PUT | `/api/v1/projects/{project_id}/ai-visibility/perception/narratives/status` | Alert Status | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-visibility/perception/rules` | Add Rule | object (map) |
| DELETE | `/api/v1/projects/{project_id}/ai-visibility/perception/rules/{rule_id}` | Delete Rule | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/perception/trends` | Trends | object (map) |

### AI Visibility: Sources (23)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects/{project_id}/ai-visibility/citations/history` | Citation History | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/citations/records` | Citation Records | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/citations/retrieval` | Retrieval | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/citations/timeline` | Citation Timeline | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/opportunities` | List Opportunities | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-visibility/opportunities/refresh` | Refresh Opportunities | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/opportunities/{opportunity_id}` | Opportunity | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-visibility/opportunities/{opportunity_id}/send-to-studio` | Send To Studio | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-visibility/opportunities/{opportunity_id}/status` | Opportunity Status | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-visibility/sources/classify` | Classify | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/sources/competitors` | Competitor Sources | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/sources/domains` | Domains | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/sources/domains/{domain}` | Domain Detail | object (map) |
| DELETE | `/api/v1/projects/{project_id}/ai-visibility/sources/domains/{domain}/classification` | Clear Classification | object (map) |
| PUT | `/api/v1/projects/{project_id}/ai-visibility/sources/domains/{domain}/classification` | Set Classification | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-visibility/sources/domains/{domain}/confirm` | Confirm Classification | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/sources/editorial-opportunities` | Editorial | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/sources/events` | Classification Events | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/sources/overview` | Sources Overview | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/sources/ownership` | Ownership | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-visibility/sources/ownership` | Add Ownership | object (map) |
| DELETE | `/api/v1/projects/{project_id}/ai-visibility/sources/ownership/{domain}` | Remove Ownership | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-visibility/sources/review` | Review | object (map) |

### Analyses (53)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/analyses` | List Analyses | array (object) |
| POST | `/api/v1/analyses` | Start Analysis | `AnalysisRun` |
| GET | `/api/v1/analyses/calibration` | Get Agent Calibration | JSON (no response model declared) |
| DELETE | `/api/v1/analyses/{analysis_id}` | Delete Analysis | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}` | Get Analysis Status | `AnalysisRun` |
| GET | `/api/v1/analyses/{analysis_id}/adjudication` | Get Adjudication Queue | JSON (no response model declared) |
| POST | `/api/v1/analyses/{analysis_id}/adjudication` | Post Adjudication | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/agent-workforce` | Get Agent Workforce State | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/agents/{agent_id}/io` | Get Agent Io | JSON (no response model declared) |
| POST | `/api/v1/analyses/{analysis_id}/agents/{agent_id}/run` | Run Single Agent | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/checkpoints` | Get Analysis Checkpoints | JSON (no response model declared) |
| POST | `/api/v1/analyses/{analysis_id}/competitor-bakeoff` | Run Competitor Bakeoff | `CompetitorBakeoffResult` |
| POST | `/api/v1/analyses/{analysis_id}/dynamic-sandbox` | Generate Audit Dynamic Sandbox | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/evidence` | Get Analysis Evidence | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/evidence-explorer` | Get Evidence Explorer | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/evidence-graph` | Get Evidence Graph | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/findings` | Get Analysis Findings | array of `Finding` |
| POST | `/api/v1/analyses/{analysis_id}/findings/{finding_id}/assign` | Assign Analysis Finding | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/findings/{finding_id}/retest-history` | Get Analysis Finding Retest History | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/graph` | Get Analysis Graph | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/intent-graph` | Get Analysis Intent Graph | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/ki-graph` | Get Ki Graph | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/manifest` | Get Analysis Manifest | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/nodes/{node_id}/plan` | Preview Run Plan | JSON (no response model declared) |
| POST | `/api/v1/analyses/{analysis_id}/nodes/{node_id}/run` | Run Single Graph Node | JSON (no response model declared) |
| POST | `/api/v1/analyses/{analysis_id}/nodes/{node_id}/run-plan` | Run Plan | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/patch-pack/files` | Get Patch Pack Files | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/patch-pack/notion` | Get Patch Pack Notion | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/patch-pack/zip` | Download Patch Pack Zip | JSON (no response model declared) |
| POST | `/api/v1/analyses/{analysis_id}/pause` | Pause Analysis | JSON (no response model declared) |
| POST | `/api/v1/analyses/{analysis_id}/pillars/{pillar_key}/run` | Run Pipeline Pillar Endpoint | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/pipeline-canvas` | Get Pipeline Canvas | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/publication-gate` | Get Publication Gate | JSON (no response model declared) |
| POST | `/api/v1/analyses/{analysis_id}/publication-override` | Record Publication Override | JSON (no response model declared) |
| POST | `/api/v1/analyses/{analysis_id}/re-query` | Run Patch Requery | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/remediation` | Get Analysis Remediation Plan | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/report` | Get Analysis Report | `ExecutiveReport` |
| POST | `/api/v1/analyses/{analysis_id}/resume` | Resume Analysis | JSON (no response model declared) |
| POST | `/api/v1/analyses/{analysis_id}/run-all` | Run Full Pipeline Again | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/run-all/quote` | Get Full Rerun Quote | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/score-diff` | Get Score Diff | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/score-explanation` | Get Score Explanation | JSON (no response model declared) |
| POST | `/api/v1/analyses/{analysis_id}/sections/{section_id}/run` | Run Pipeline Section Endpoint | JSON (no response model declared) |
| POST | `/api/v1/analyses/{analysis_id}/simulate-ai-search` | Simulate Ai Search | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/snapshots/{snapshot_id}` | Get Analysis Snapshot | JSON (no response model declared) |
| POST | `/api/v1/analyses/{analysis_id}/stop` | Stop Analysis | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/timeline` | Get Analysis Timeline | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/trace` | Get Pipeline Trace | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/twin` | Get Analysis Digital Twin | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/usage` | Get Analysis Usage | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/visual_intelligence` | Get Visual Intelligence | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/whatsapp-summary` | Get Whatsapp Summary | JSON (no response model declared) |
| GET | `/api/v1/analyses/{base_analysis_id}/compare/{target_analysis_id}` | Compare Two Analyses | JSON (no response model declared) |

### analytics (5)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/analytics/collect` | Collect Events | JSON (no response model declared) |
| GET | `/api/v1/analytics/health` | Analytics Health | JSON (no response model declared) |
| GET | `/api/v1/analytics/platform-capabilities` | Get Builtin Platform Capabilities | JSON (no response model declared) |
| GET | `/api/v1/analytics/sdk/dristik-events.js` | Serve Telemetry Sdk | JSON (no response model declared) |
| GET | `/api/v1/analytics/sdk/snippet` | Get Telemetry Snippet | JSON (no response model declared) |

### Ask AI (22)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects/{project_id}/ask-ai/agents` | List Agents | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/ask-ai/approvals` | List Approvals | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/ask-ai/approvals` | Create Approval | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/ask-ai/approvals/{approval_id}/approve` | Approve Action | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/ask-ai/approvals/{approval_id}/reject` | Reject Action | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/ask-ai/artifacts` | List Artifacts | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/ask-ai/artifacts` | Save Artifact | JSON (no response model declared) |
| DELETE | `/api/v1/projects/{project_id}/ask-ai/artifacts/{artifact_id}` | Delete Artifact | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/ask-ai/artifacts/{artifact_id}` | Get Artifact | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/ask-ai/artifacts/{artifact_id}/refresh` | Refresh Artifact | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/ask-ai/chat` | Ask Ai Chat | `AskAiChatResponse` |
| GET | `/api/v1/projects/{project_id}/ask-ai/executions` | List Executions | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/ask-ai/executions` | Create Execution | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/ask-ai/executions/{execution_id}/cancel` | Cancel Execution | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/ask-ai/insights` | Get Proactive Insights | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/ask-ai/monitoring` | List Monitoring | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/ask-ai/monitoring` | Create Monitoring | JSON (no response model declared) |
| DELETE | `/api/v1/projects/{project_id}/ask-ai/monitoring/{rule_id}` | Delete Monitoring | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/ask-ai/sessions` | List Sessions | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/ask-ai/sessions` | Create Session | JSON (no response model declared) |
| DELETE | `/api/v1/projects/{project_id}/ask-ai/sessions/{session_id}` | Delete Session | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/ask-ai/sessions/{session_id}` | Get Session | JSON (no response model declared) |

### Audit Copilot (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/analyses/{analysis_id}/copilot` | Ask Audit Copilot | `CopilotQueryResponse` |

### Auth (14)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/auth/delete-account` | Delete Account | JSON (no response model declared) |
| POST | `/api/v1/auth/forgot-password` | Forgot Password | JSON (no response model declared) |
| POST | `/api/v1/auth/login` | Login | JSON (no response model declared) |
| POST | `/api/v1/auth/logout` | Logout | JSON (no response model declared) |
| GET | `/api/v1/auth/me` | Me | JSON (no response model declared) |
| GET | `/api/v1/auth/oauth/{provider}/authorize` | Oauth Sso Authorize | JSON (no response model declared) |
| GET | `/api/v1/auth/oauth/{provider}/callback` | Oauth Sso Callback | JSON (no response model declared) |
| GET | `/api/v1/auth/oauth/{provider}/link` | Oauth Sso Link | JSON (no response model declared) |
| POST | `/api/v1/auth/oauth/{provider}/unlink` | Oauth Sso Unlink | JSON (no response model declared) |
| GET | `/api/v1/auth/providers` | Get Auth Providers | JSON (no response model declared) |
| POST | `/api/v1/auth/refresh` | Refresh Session | JSON (no response model declared) |
| POST | `/api/v1/auth/reset-password` | Reset Password | JSON (no response model declared) |
| GET | `/api/v1/auth/sign-in-methods` | Sign In Methods | JSON (no response model declared) |
| POST | `/api/v1/auth/signup` | Signup | JSON (no response model declared) |

### BI Explorer (29)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/bi/catalog` | Get Catalog | object (map) |
| GET | `/api/v1/bi/settings` | Get Settings | object (map) |
| PUT | `/api/v1/bi/settings` | Put Settings | object (map) |
| GET | `/api/v1/projects/{project_id}/bi/coverage` | Coverage | array (object) |
| POST | `/api/v1/projects/{project_id}/bi/dimension-values` | Dimension Values | object (map) |
| POST | `/api/v1/projects/{project_id}/bi/drill` | Drill | object (map) |
| GET | `/api/v1/projects/{project_id}/bi/exports` | Exports | array (object) |
| POST | `/api/v1/projects/{project_id}/bi/exports` | Create Export | object (map) |
| GET | `/api/v1/projects/{project_id}/bi/exports/{export_id}/download` | Download | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/bi/history` | History | array (object) |
| GET | `/api/v1/projects/{project_id}/bi/queries` | Queries | array (object) |
| POST | `/api/v1/projects/{project_id}/bi/queries` | Save Query | object (map) |
| DELETE | `/api/v1/projects/{project_id}/bi/queries/{query_id}` | Delete Query | object (map) |
| POST | `/api/v1/projects/{project_id}/bi/query` | Run Query | object (map) |
| GET | `/api/v1/projects/{project_id}/bi/reports` | List Reports | array (object) |
| POST | `/api/v1/projects/{project_id}/bi/reports` | Create Report | object (map) |
| DELETE | `/api/v1/projects/{project_id}/bi/reports/{report_id}` | Delete Report | object (map) |
| GET | `/api/v1/projects/{project_id}/bi/reports/{report_id}` | Get Report | object (map) |
| PUT | `/api/v1/projects/{project_id}/bi/reports/{report_id}` | Update Report | object (map) |
| POST | `/api/v1/projects/{project_id}/bi/reports/{report_id}/run` | Run Report | object (map) |
| POST | `/api/v1/projects/{project_id}/bi/reports/{report_id}/share` | Share Report | object (map) |
| GET | `/api/v1/projects/{project_id}/bi/sessions` | Sessions | array (object) |
| POST | `/api/v1/projects/{project_id}/bi/sessions` | New Session | object (map) |
| DELETE | `/api/v1/projects/{project_id}/bi/sessions/{session_id}` | Delete Session | object (map) |
| GET | `/api/v1/projects/{project_id}/bi/sessions/{session_id}` | Get Session | object (map) |
| POST | `/api/v1/projects/{project_id}/bi/sessions/{session_id}/ask` | Ask | object (map) |
| GET | `/api/v1/projects/{project_id}/bi/shares` | Shares | array (object) |
| POST | `/api/v1/projects/{project_id}/bi/shares/{share_id}/revoke` | Revoke Share | object (map) |
| GET | `/api/v1/public/bi-reports/{token}` | Public Report | object (map) |

### Brand Knowledge Vault (33)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects/{project_id}/brand-vault/access-log` | Access Log | object (map) |
| PUT | `/api/v1/projects/{project_id}/brand-vault/alerts/status` | Alert Status | object (map) |
| GET | `/api/v1/projects/{project_id}/brand-vault/alerts/{kind}` | Fc Alerts | object (map) |
| POST | `/api/v1/projects/{project_id}/brand-vault/check-text` | Check Text | object (map) |
| GET | `/api/v1/projects/{project_id}/brand-vault/claims` | List Claims | object (map) |
| POST | `/api/v1/projects/{project_id}/brand-vault/claims` | Create Claim | object (map) |
| PATCH | `/api/v1/projects/{project_id}/brand-vault/claims/{claim_id}` | Edit Claim | object (map) |
| POST | `/api/v1/projects/{project_id}/brand-vault/claims/{claim_id}/approve` | Approve Claim | object (map) |
| POST | `/api/v1/projects/{project_id}/brand-vault/claims/{claim_id}/evidence` | Add Evidence | object (map) |
| GET | `/api/v1/projects/{project_id}/brand-vault/claims/{claim_id}/history` | Claim History | object (map) |
| POST | `/api/v1/projects/{project_id}/brand-vault/claims/{claim_id}/reject` | Reject Claim | object (map) |
| POST | `/api/v1/projects/{project_id}/brand-vault/claims/{claim_id}/retire` | Retire Claim | object (map) |
| POST | `/api/v1/projects/{project_id}/brand-vault/claims/{claim_id}/verify` | Verify Claim | object (map) |
| GET | `/api/v1/projects/{project_id}/brand-vault/documents` | Documents | object (map) |
| POST | `/api/v1/projects/{project_id}/brand-vault/documents` | Upload Document | object (map) |
| POST | `/api/v1/projects/{project_id}/brand-vault/documents/url` | Ingest Url | object (map) |
| DELETE | `/api/v1/projects/{project_id}/brand-vault/documents/{doc_id}` | Delete Document | object (map) |
| GET | `/api/v1/projects/{project_id}/brand-vault/documents/{doc_id}` | Document | object (map) |
| GET | `/api/v1/projects/{project_id}/brand-vault/factcheck` | Factcheck Dashboard | object (map) |
| GET | `/api/v1/projects/{project_id}/brand-vault/factcheck/results` | Factcheck Results | object (map) |
| POST | `/api/v1/projects/{project_id}/brand-vault/factcheck/run` | Run Factcheck | object (map) |
| GET | `/api/v1/projects/{project_id}/brand-vault/impersonation` | Impersonation List | object (map) |
| POST | `/api/v1/projects/{project_id}/brand-vault/impersonation/candidates` | Impersonation Add | object (map) |
| POST | `/api/v1/projects/{project_id}/brand-vault/impersonation/check` | Impersonation Recheck | object (map) |
| POST | `/api/v1/projects/{project_id}/brand-vault/impersonation/discover` | Impersonation Discover | object (map) |
| PUT | `/api/v1/projects/{project_id}/brand-vault/impersonation/{candidate_id}/review` | Impersonation Review | object (map) |
| GET | `/api/v1/projects/{project_id}/brand-vault/knowledge` | Get Knowledge | object (map) |
| GET | `/api/v1/projects/{project_id}/brand-vault/overview` | Overview | object (map) |
| GET | `/api/v1/projects/{project_id}/brand-vault/products` | Products | object (map) |
| GET | `/api/v1/projects/{project_id}/brand-vault/profile` | Get Profile | object (map) |
| PUT | `/api/v1/projects/{project_id}/brand-vault/profile` | Save Profile | object (map) |
| POST | `/api/v1/projects/{project_id}/brand-vault/profile/approve` | Approve Profile | object (map) |
| GET | `/api/v1/projects/{project_id}/brand-vault/review` | Review Queue | object (map) |

### Commercial product (10)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/commercial/economics/margin` | Margin | JSON (no response model declared) |
| POST | `/api/v1/commercial/economics/verified-remediations` | Count Verified | JSON (no response model declared) |
| GET | `/api/v1/commercial/engines` | List Engine Capabilities | JSON (no response model declared) |
| POST | `/api/v1/commercial/integrity/seal` | Seal Evidence | JSON (no response model declared) |
| POST | `/api/v1/commercial/integrity/verify` | Verify Evidence | JSON (no response model declared) |
| POST | `/api/v1/commercial/measurement/assess` | Assess Visibility Sample | JSON (no response model declared) |
| POST | `/api/v1/commercial/outcomes/flywheel` | Validate Flywheel | JSON (no response model declared) |
| GET | `/api/v1/commercial/plans/hypotheses` | Plan Hypotheses | JSON (no response model declared) |
| POST | `/api/v1/commercial/remediation/policy` | Remediation Policy | JSON (no response model declared) |
| POST | `/api/v1/commercial/workflow` | Project Workflow | JSON (no response model declared) |

### Contact (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/contact` | List Contacts | JSON (no response model declared) |
| POST | `/api/v1/contact` | Submit Contact | JSON (no response model declared) |

### Content & AEO Production Studio (11)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/content-studio/analyze` | Analyze Live Draft | JSON (no response model declared) |
| POST | `/api/v1/content-studio/items/{item_id}/approve` | Approve Content Item | JSON (no response model declared) |
| POST | `/api/v1/content-studio/items/{item_id}/draft` | Generate Draft | JSON (no response model declared) |
| POST | `/api/v1/content-studio/items/{item_id}/publish` | Publish Content Item | JSON (no response model declared) |
| POST | `/api/v1/content-studio/items/{item_id}/repurpose` | Repurpose Content Item | JSON (no response model declared) |
| PATCH | `/api/v1/content-studio/items/{item_id}/schedule` | Update Item Schedule | JSON (no response model declared) |
| GET | `/api/v1/content-studio/project/{project_id}/decay` | Project Content Decay | JSON (no response model declared) |
| GET | `/api/v1/content-studio/{analysis_id}` | List Content Items | JSON (no response model declared) |
| POST | `/api/v1/content-studio/{analysis_id}/calendar` | Generate Content Calendar | JSON (no response model declared) |
| POST | `/api/v1/content-studio/{analysis_id}/from-aeo-question` | Handoff Aeo Question To Studio | JSON (no response model declared) |
| POST | `/api/v1/content-studio/{analysis_id}/items` | Create Content Item | JSON (no response model declared) |

### Continuous Website Intelligence (8)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/continuous-intelligence/entitlement` | Get Entitlement | JSON (no response model declared) |
| GET | `/api/v1/continuous-intelligence/profiles` | List Profiles | JSON (no response model declared) |
| POST | `/api/v1/continuous-intelligence/profiles` | Save Profile | JSON (no response model declared) |
| GET | `/api/v1/continuous-intelligence/profiles/{profile_id}` | Get Profile | JSON (no response model declared) |
| POST | `/api/v1/continuous-intelligence/profiles/{profile_id}/run` | Run Now | JSON (no response model declared) |
| PATCH | `/api/v1/continuous-intelligence/profiles/{profile_id}/schedule` | Set Schedule | JSON (no response model declared) |
| GET | `/api/v1/continuous-intelligence/runs` | List Runs | JSON (no response model declared) |
| GET | `/api/v1/continuous-intelligence/runs/{run_id}` | Get Run | JSON (no response model declared) |

### Conversation Explorer & Query Fanout (19)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects/{project_id}/journeys/conversations` | List Conversations | object (map) |
| POST | `/api/v1/projects/{project_id}/journeys/conversations` | Create Conversation | object (map) |
| GET | `/api/v1/projects/{project_id}/journeys/conversations/suggestions` | Conversation Suggestions | object (map) |
| DELETE | `/api/v1/projects/{project_id}/journeys/conversations/{cid}` | Delete Conversation | object (map) |
| GET | `/api/v1/projects/{project_id}/journeys/conversations/{cid}` | Get Conversation | object (map) |
| PATCH | `/api/v1/projects/{project_id}/journeys/conversations/{cid}` | Edit Conversation | object (map) |
| POST | `/api/v1/projects/{project_id}/journeys/conversations/{cid}/run` | Run Conversation | object (map) |
| GET | `/api/v1/projects/{project_id}/journeys/demand` | Demand | object (map) |
| POST | `/api/v1/projects/{project_id}/journeys/demand/refresh` | Demand Refresh | object (map) |
| POST | `/api/v1/projects/{project_id}/journeys/fanout/collect` | Fanout Collect | object (map) |
| GET | `/api/v1/projects/{project_id}/journeys/fanout/competitors` | Fanout Competitors | object (map) |
| GET | `/api/v1/projects/{project_id}/journeys/fanout/graph` | Fanout Graph | object (map) |
| GET | `/api/v1/projects/{project_id}/journeys/fanout/parents` | Fanout Parents | object (map) |
| POST | `/api/v1/projects/{project_id}/journeys/fanout/track` | Track Query | object (map) |
| GET | `/api/v1/projects/{project_id}/journeys/meta` | Meta | object (map) |
| GET | `/api/v1/projects/{project_id}/journeys/opportunities` | Opportunities | object (map) |
| POST | `/api/v1/projects/{project_id}/journeys/opportunities/send-to-studio` | Send To Studio | object (map) |
| PUT | `/api/v1/projects/{project_id}/journeys/opportunities/status` | Opportunity Status | object (map) |
| GET | `/api/v1/projects/{project_id}/journeys/topics` | Topics | object (map) |

### CRO Enterprise Intelligence (61)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/cro/analytics/attribution` | Get Cro Attribution | object (map) |
| GET | `/api/v1/cro/analytics/connectors` | List Cro Connectors | object (map) |
| GET | `/api/v1/cro/analytics/events` | List Cro Analytics Events | object (map) |
| GET | `/api/v1/cro/analytics/funnels` | List Cro Funnels | object (map) |
| GET | `/api/v1/cro/analytics/segments` | Get Cro Segments | object (map) |
| GET | `/api/v1/cro/artifacts/{content_hash}` | Get Lab Artifact | JSON (no response model declared) |
| GET | `/api/v1/cro/audits` | List Cro Audits | object (map) |
| POST | `/api/v1/cro/audits` | Create Cro Audit | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}` | Get Cro Audit | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/analytics` | Get Audit Analytics | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/audiences` | Get Audit Audiences | object (map) |
| POST | `/api/v1/cro/audits/{audit_id}/cancel` | Cancel Cro Audit | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/ctas` | Get Audit Ctas | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/elements` | Get Audit Elements | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/evidence` | Get Audit Evidence | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/findings` | Get Audit Findings | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/forms` | Get Audit Forms | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/funnels` | Get Audit Funnels | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/goals` | Get Audit Goals | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/journeys` | Get Audit Journeys | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/pages` | Get Audit Pages | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/progress` | Stream Cro Audit Progress | JSON (no response model declared) |
| GET | `/api/v1/cro/audits/{audit_id}/recommendations` | Get Audit Recommendations | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/remediation` | Get Audit Remediation | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/reports` | Get Audit Reports | object (map) |
| POST | `/api/v1/cro/audits/{audit_id}/resume` | Resume Cro Audit | object (map) |
| GET | `/api/v1/cro/audits/{audit_id}/scores` | Get Audit Scores | object (map) |
| POST | `/api/v1/cro/browser-tests/create` | Create Browser Test | object (map) |
| GET | `/api/v1/cro/browser-tests/{test_id}` | Get Browser Test Results | object (map) |
| GET | `/api/v1/cro/browser-tests/{test_id}/results` | Get Browser Test Results | object (map) |
| POST | `/api/v1/cro/business-profiles/create` | Create Business Profile | object (map) |
| GET | `/api/v1/cro/business-profiles/{profile_id}` | Get Business Profile | object (map) |
| PUT | `/api/v1/cro/business-profiles/{profile_id}/update` | Update Business Profile | object (map) |
| GET | `/api/v1/cro/experiments` | List Experiments | object (map) |
| POST | `/api/v1/cro/experiments/create` | Create Experiment | object (map) |
| GET | `/api/v1/cro/experiments/{experiment_id}` | Get Experiment | object (map) |
| POST | `/api/v1/cro/experiments/{experiment_id}/approve` | Approve Experiment | object (map) |
| GET | `/api/v1/cro/experiments/{experiment_id}/results` | Get Experiment Results | object (map) |
| POST | `/api/v1/cro/experiments/{experiment_id}/results` | Evaluate Experiment Results | object (map) |
| POST | `/api/v1/cro/experiments/{experiment_id}/start` | Start Experiment | object (map) |
| POST | `/api/v1/cro/experiments/{experiment_id}/stop` | Stop Experiment | object (map) |
| POST | `/api/v1/cro/experiments/{experiment_id}/variants` | Add Experiment Variant | object (map) |
| POST | `/api/v1/cro/goals/create` | Create Goal | object (map) |
| GET | `/api/v1/cro/goals/{goal_id}` | Get Goal | object (map) |
| POST | `/api/v1/cro/goals/{goal_id}/validate` | Validate Goal | object (map) |
| GET | `/api/v1/cro/monitoring/alerts` | List Monitoring Alerts | object (map) |
| GET | `/api/v1/cro/monitoring/history` | Get Monitoring History | object (map) |
| GET | `/api/v1/cro/monitoring/schedules` | List Monitoring Schedules | object (map) |
| POST | `/api/v1/cro/monitoring/schedules` | Create Monitoring Schedule | object (map) |
| GET | `/api/v1/cro/remediation/packs` | List Remediation Packs | object (map) |
| GET | `/api/v1/cro/remediation/tasks` | List Remediation Tasks | object (map) |
| GET | `/api/v1/cro/remediation/tasks/{task_id}` | Get Remediation Task | object (map) |
| POST | `/api/v1/cro/remediation/tasks/{task_id}/approve` | Approve Remediation Task | object (map) |
| POST | `/api/v1/cro/remediation/tasks/{task_id}/deploy` | Deploy Remediation Task | object (map) |
| POST | `/api/v1/cro/remediation/tasks/{task_id}/verify` | Verify Remediation Task | object (map) |
| POST | `/api/v1/cro/reports/create` | Create Cro Report | object (map) |
| GET | `/api/v1/cro/reports/{report_id}` | Get Cro Report | object (map) |
| GET | `/api/v1/cro/reports/{report_id}/download` | Download Cro Report | JSON (no response model declared) |
| GET | `/api/v1/cro/test-authorizations` | List Test Authorizations | object (map) |
| POST | `/api/v1/cro/test-authorizations` | Create Test Authorization | object (map) |
| DELETE | `/api/v1/cro/test-authorizations/{authorization_id}` | Revoke Test Authorization | object (map) |

### CRO Experimentation (6)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/cro-experiments/{analysis_id}` | List Cro Experiments | JSON (no response model declared) |
| POST | `/api/v1/cro-experiments/{analysis_id}` | Create Cro Experiment | JSON (no response model declared) |
| POST | `/api/v1/cro-experiments/{exp_id}/evaluate` | Evaluate Cro Experiment | JSON (no response model declared) |
| POST | `/api/v1/cro-experiments/{exp_id}/launch` | Launch Cro Experiment | JSON (no response model declared) |
| POST | `/api/v1/cro-experiments/{exp_id}/measure` | Measure Cro Experiment | JSON (no response model declared) |
| POST | `/api/v1/cro-experiments/{exp_id}/promote` | Promote Cro Winner | JSON (no response model declared) |

### Deep Crawls (6)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/deep-crawls` | List Deep Crawls | JSON (no response model declared) |
| POST | `/api/v1/deep-crawls` | Create Deep Crawl | JSON (no response model declared) |
| GET | `/api/v1/deep-crawls/{job_id}` | Get Deep Crawl | JSON (no response model declared) |
| POST | `/api/v1/deep-crawls/{job_id}/cancel` | Cancel Deep Crawl | JSON (no response model declared) |
| GET | `/api/v1/deep-crawls/{job_id}/changes` | Deep Crawl Changes | JSON (no response model declared) |
| GET | `/api/v1/deep-crawls/{job_id}/findings` | Deep Crawl Findings | JSON (no response model declared) |

### Developer Sync Engine (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/remediation/github/create-pr` | Create Github Pr Endpoint | JSON (no response model declared) |
| POST | `/api/v1/remediation/jira/create-issue` | Create Jira Issue Endpoint | JSON (no response model declared) |
| POST | `/api/v1/remediation/linear/create-issue` | Create Linear Issue Endpoint | JSON (no response model declared) |

### Dristik Connect Chat (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/connect/chat` | Chat With Connect | JSON (no response model declared) |

### Enterprise API Keys (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/auth/api-keys` | Api List Keys | JSON (no response model declared) |
| POST | `/api/v1/auth/api-keys` | Api Create Key | JSON (no response model declared) |
| DELETE | `/api/v1/auth/api-keys/{key_id}` | Api Revoke Key | JSON (no response model declared) |

### Enterprise Audit Contract (13)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/audits/{analysis_id}` | Get Canonical Audit Record | object (map) |
| GET | `/api/v1/audits/{analysis_id}/assurance` | Get Audit Assurance | object (map) |
| GET | `/api/v1/audits/{analysis_id}/comparison` | Get Audit Comparison | object (map) |
| GET | `/api/v1/audits/{analysis_id}/coverage` | Get Audit Coverage | object (map) |
| GET | `/api/v1/audits/{analysis_id}/evidence` | Get Audit Evidence Manifest | object (map) |
| GET | `/api/v1/audits/{analysis_id}/findings` | Get Audit Canonical Findings | object (map) |
| POST | `/api/v1/audits/{analysis_id}/reports` | Generate Audit Deliverables Manifest | object (map) |
| GET | `/api/v1/audits/{analysis_id}/root-causes` | Get Audit Root Causes | object (map) |
| GET | `/api/v1/audits/{analysis_id}/scorecard` | Get Audit Scorecard | object (map) |
| GET | `/api/v1/findings/{finding_id}` | Get Finding Detail | object (map) |
| POST | `/api/v1/findings/{finding_id}/assign` | Assign Finding Lifecycle | object (map) |
| POST | `/api/v1/findings/{finding_id}/retest` | Retest Finding Verification | object (map) |
| GET | `/api/v1/reports/{analysis_id}/validation` | Get Report Validation Gates | object (map) |

### Enterprise Audit Logs (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/audit-logs` | Get Audit Logs | JSON (no response model declared) |

### Enterprise Intelligence (16)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/enterprise/ai-referrals/{domain}` | Get Ai Referrals | object (map) |
| GET | `/api/v1/enterprise/attribution/{domain}` | Get Conversion Attribution | object (map) |
| POST | `/api/v1/enterprise/backlinks/{backlink_id}/disavow-review` | Review Backlink Disavow | object (map) |
| GET | `/api/v1/enterprise/cro/behavioral-agents/{domain}` | Get Behavioral Agent Findings | object (map) |
| GET | `/api/v1/enterprise/cro/heatmaps/{domain}` | Get Page Heatmap | object (map) |
| POST | `/api/v1/enterprise/experiments/{experiment_id}/authorize-rollout` | Authorize Experiment Rollout | object (map) |
| GET | `/api/v1/enterprise/history/compare` | Compare Historical Runs | object (map) |
| POST | `/api/v1/enterprise/ingest/events` | Ingest Behavioral Event | object (map) |
| GET | `/api/v1/enterprise/ops/connectors-health` | Ops Connectors Health | object (map) |
| POST | `/api/v1/enterprise/ops/dlq/{dlq_id}/replay` | Ops Dlq Replay | object (map) |
| GET | `/api/v1/enterprise/ops/metrics` | Ops Metrics | JSON (no response model declared) |
| DELETE | `/api/v1/enterprise/privacy/dsar/{subject_id}` | Dsar Delete | object (map) |
| GET | `/api/v1/enterprise/privacy/dsar/{subject_id}/export` | Dsar Export | object (map) |
| GET | `/api/v1/enterprise/readiness-34` | Get Readiness 34 | object (map) |
| POST | `/api/v1/enterprise/reconciliation/evaluate` | Evaluate Reconciliation | object (map) |
| GET | `/api/v1/enterprise/sdk/dristik-events.js` | Serve Event Sdk | JSON (no response model declared) |

### Enterprise Workspaces (6)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/workspaces` | List Workspaces | JSON (no response model declared) |
| POST | `/api/v1/workspaces` | Create Workspace | JSON (no response model declared) |
| GET | `/api/v1/workspaces/{workspace_id}/domains` | List Domains | JSON (no response model declared) |
| POST | `/api/v1/workspaces/{workspace_id}/domains` | Add Domain | JSON (no response model declared) |
| GET | `/api/v1/workspaces/{workspace_id}/domains/{domain_id}/diff` | Get Domain Regression Diff | JSON (no response model declared) |
| GET | `/api/v1/workspaces/{workspace_id}/domains/{domain_id}/history` | Get Domain History | JSON (no response model declared) |

### enterprise-integrations (55)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/bi-feeds/v1/datasets` | Feed Datasets | JSON (no response model declared) |
| GET | `/api/v1/bi-feeds/v1/datasets/{key}/schema` | Feed Schema | JSON (no response model declared) |
| GET | `/api/v1/bi-feeds/v1/odata/{project_id}` | Odata Service | JSON (no response model declared) |
| GET | `/api/v1/bi-feeds/v1/odata/{project_id}/` | Odata Service | JSON (no response model declared) |
| GET | `/api/v1/bi-feeds/v1/odata/{project_id}/$metadata` | Odata Metadata | JSON (no response model declared) |
| GET | `/api/v1/bi-feeds/v1/odata/{project_id}/{entity_set}` | Odata Rows | JSON (no response model declared) |
| GET | `/api/v1/bi-feeds/v1/projects` | Feed Projects | JSON (no response model declared) |
| GET | `/api/v1/bi-feeds/v1/projects/{project_id}/datasets/{key}/rows` | Feed Rows | JSON (no response model declared) |
| GET | `/api/v1/bi-feeds/v1/whoami` | Feed Whoami | JSON (no response model declared) |
| GET | `/api/v1/integrations-center/alerts` | Recent Alerts | object (map) |
| GET | `/api/v1/integrations-center/api-keys` | Api Keys | object (map) |
| POST | `/api/v1/integrations-center/api-keys` | Create Api Key | object (map) |
| DELETE | `/api/v1/integrations-center/api-keys/{token_id}` | Revoke Api Key | object (map) |
| GET | `/api/v1/integrations-center/attribution` | Attribution | object (map) |
| GET | `/api/v1/integrations-center/bi` | Bi Settings | object (map) |
| GET | `/api/v1/integrations-center/bi/looker-connector/{name}` | Looker File | JSON (no response model declared) |
| GET | `/api/v1/integrations-center/connected-clients` | Connected Clients | object (map) |
| DELETE | `/api/v1/integrations-center/connected-clients/{family_id}` | Revoke Connected Client | object (map) |
| GET | `/api/v1/integrations-center/connections` | Connections | object (map) |
| POST | `/api/v1/integrations-center/connections/credentials` | Connect With Credentials | object (map) |
| POST | `/api/v1/integrations-center/connections/oauth/start` | Oauth Start | object (map) |
| GET | `/api/v1/integrations-center/connections/{cid}` | Connection | object (map) |
| PATCH | `/api/v1/integrations-center/connections/{cid}` | Update Connection | object (map) |
| POST | `/api/v1/integrations-center/connections/{cid}/disconnect` | Disconnect | object (map) |
| POST | `/api/v1/integrations-center/connections/{cid}/refresh` | Refresh | object (map) |
| POST | `/api/v1/integrations-center/connections/{cid}/sync` | Sync | object (map) |
| POST | `/api/v1/integrations-center/connections/{cid}/verify` | Verify | object (map) |
| GET | `/api/v1/integrations-center/deliveries` | Deliveries | object (map) |
| GET | `/api/v1/integrations-center/export-log` | Export Log | object (map) |
| GET | `/api/v1/integrations-center/mcp` | Mcp Settings | object (map) |
| GET | `/api/v1/integrations-center/monday/{cid}/boards` | Monday Boards | object (map) |
| GET | `/api/v1/integrations-center/oauth-clients` | Oauth Clients | object (map) |
| POST | `/api/v1/integrations-center/oauth-clients` | Create Oauth Client | object (map) |
| DELETE | `/api/v1/integrations-center/oauth-clients/{client_id}` | Disable Oauth Client | object (map) |
| GET | `/api/v1/integrations-center/oauth/callback` | Oauth Callback | JSON (no response model declared) |
| GET | `/api/v1/integrations-center/overview` | Overview | object (map) |
| GET | `/api/v1/integrations-center/records/{entity}` | Records | object (map) |
| GET | `/api/v1/integrations-center/runs` | Runs | object (map) |
| GET | `/api/v1/integrations-center/security-log` | Security Log | object (map) |
| GET | `/api/v1/integrations-center/slack/{cid}/channels` | Slack Channels | object (map) |
| GET | `/api/v1/integrations-center/subscriptions` | Subscriptions | object (map) |
| POST | `/api/v1/integrations-center/subscriptions` | Create Subscription | object (map) |
| DELETE | `/api/v1/integrations-center/subscriptions/{sid}` | Delete Subscription | object (map) |
| PATCH | `/api/v1/integrations-center/subscriptions/{sid}` | Patch Subscription | object (map) |
| POST | `/api/v1/integrations-center/subscriptions/{sid}/test` | Test Subscription | object (map) |
| GET | `/api/v1/integrations-center/tasks` | Tasks | object (map) |
| POST | `/api/v1/integrations-center/tasks` | Create Task | object (map) |
| PATCH | `/api/v1/integrations-center/tasks/{link_id}` | Update Task | object (map) |
| GET | `/api/v1/integrations-center/usage` | Usage | object (map) |
| GET | `/api/v1/oauth2/authorize` | Authorize | JSON (no response model declared) |
| GET | `/api/v1/oauth2/consent` | Consent Details | object (map) |
| POST | `/api/v1/oauth2/consent` | Consent Decision | object (map) |
| POST | `/api/v1/oauth2/register` | Register | JSON (no response model declared) |
| POST | `/api/v1/oauth2/revoke` | Revoke | JSON (no response model declared) |
| POST | `/api/v1/oauth2/token` | Token | JSON (no response model declared) |

### Executive Reports (24)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/reports/{analysis_id}/aeo-report` | Get Complete Aeo Report | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/audit-book` | Get Adaptive Audit Book | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/books` | List Five Main Books | object (map) |
| GET | `/api/v1/reports/{analysis_id}/cro-report` | Get Complete Cro Report | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/deck-manifest` | Get Presentation Deck Manifest | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/deck.pptx` | Get Presentation Deck Pptx | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/deliverables` | Get Audit Deliverables | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/executive-deck` | Get Executive Deck | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/export/aeo-brand-facts.csv` | Export Aeo Brand Facts Csv | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/export/aeo-evidence-ledger.csv` | Export Aeo Evidence Ledger Csv | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/export/aeo-live-benchmark.csv` | Export Aeo Live Benchmark Csv | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/export/aeo-question-dataset.csv` | Export Aeo Question Dataset Csv | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/export/aeo-remediation-tracker.csv` | Export Aeo Remediation Tracker Csv | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/export/geo-remediation-tracker.csv` | Export Geo Remediation Tracker Csv | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/export/issue-register.csv` | Export Issue Register Csv | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/export/remediation-tracker.csv` | Export Remediation Tracker Csv | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/export/urls.csv` | Export Urls Csv | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/geo-report` | Get Complete Geo Report | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/issue-register` | Get Issue Register | object (map) |
| GET | `/api/v1/reports/{analysis_id}/issue-register/issues/{issue_id}` | Get Issue Register Item | object (map) |
| GET | `/api/v1/reports/{analysis_id}/sections/{section_key}/pdf` | Get Section Pdf Report | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/sections/{section_key}/pptx` | Get Section Pptx Deck | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/seo-report` | Get Complete Seo Report | JSON (no response model declared) |
| GET | `/api/v1/reports/{analysis_id}/seo/enterprise` | Get Enterprise Seo Assessment | JSON (no response model declared) |

### External Authority (21)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/external-authority/brand` | Get Brand | object (map) |
| PUT | `/api/v1/external-authority/brand` | Save Brand | object (map) |
| GET | `/api/v1/external-authority/competitors` | Get Competitors | object (map) |
| PUT | `/api/v1/external-authority/competitors` | Save Competitors | object (map) |
| POST | `/api/v1/external-authority/connect` | Connect Api Key | object (map) |
| GET | `/api/v1/external-authority/coverage` | Coverage | object (map) |
| POST | `/api/v1/external-authority/disconnect` | Disconnect | object (map) |
| GET | `/api/v1/external-authority/findings` | Findings | object (map) |
| GET | `/api/v1/external-authority/health` | Health | object (map) |
| GET | `/api/v1/external-authority/jobs` | Jobs | object (map) |
| GET | `/api/v1/external-authority/jobs/{job_id}` | Job | object (map) |
| GET | `/api/v1/external-authority/local-business` | Get Local | object (map) |
| PUT | `/api/v1/external-authority/local-business` | Save Local | object (map) |
| GET | `/api/v1/external-authority/oauth/callback` | Oauth Callback | JSON (no response model declared) |
| POST | `/api/v1/external-authority/oauth/start` | Oauth Start | object (map) |
| GET | `/api/v1/external-authority/properties` | Properties | object (map) |
| POST | `/api/v1/external-authority/properties/select` | Select Property | object (map) |
| GET | `/api/v1/external-authority/providers` | List Providers | object (map) |
| GET | `/api/v1/external-authority/report` | Report | object (map) |
| GET | `/api/v1/external-authority/snapshots` | Snapshots | object (map) |
| POST | `/api/v1/external-authority/sync` | Sync | object (map) |

### First-Party Analytics & External Connectors (9)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/integrations/backlinks` | Get Backlinks | JSON (no response model declared) |
| GET | `/api/v1/integrations/crux/{domain}` | Get Crux Telemetry | object (map) |
| POST | `/api/v1/integrations/ga4/connect` | Connect Ga4 | JSON (no response model declared) |
| GET | `/api/v1/integrations/ga4/performance` | Get Ga4 Performance | `Ga4PerformanceSummary` |
| POST | `/api/v1/integrations/gsc/connect` | Connect Gsc | JSON (no response model declared) |
| GET | `/api/v1/integrations/gsc/performance` | Get Gsc Performance | object (map) |
| GET | `/api/v1/integrations/keywords` | Get Keywords | JSON (no response model declared) |
| GET | `/api/v1/integrations/status` | Get Integrations Status | object (map) |
| GET | `/api/v1/integrations/telemetry/{domain}` | Get Domain Telemetry | object (map) |

### GEO Content Studio (42)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects/{project_id}/outreach/approvals` | Approvals | array (object) |
| DELETE | `/api/v1/projects/{project_id}/outreach/authorisation` | Revoke | object (map) |
| GET | `/api/v1/projects/{project_id}/outreach/authorisation` | Get Authorisation | object (map) |
| POST | `/api/v1/projects/{project_id}/outreach/authorisation` | Authorise | object (map) |
| GET | `/api/v1/projects/{project_id}/outreach/campaigns` | Campaigns | array (object) |
| POST | `/api/v1/projects/{project_id}/outreach/campaigns` | Create Campaign | object (map) |
| POST | `/api/v1/projects/{project_id}/outreach/campaigns/{campaign_id}/close` | Close Campaign | object (map) |
| POST | `/api/v1/projects/{project_id}/outreach/discover` | Discover | object (map) |
| PUT | `/api/v1/projects/{project_id}/outreach/messages/{message_id}` | Edit Message | object (map) |
| POST | `/api/v1/projects/{project_id}/outreach/messages/{message_id}/decide` | Decide Message | object (map) |
| POST | `/api/v1/projects/{project_id}/outreach/messages/{message_id}/send` | Send | object (map) |
| GET | `/api/v1/projects/{project_id}/outreach/meta` | Outreach Meta | object (map) |
| GET | `/api/v1/projects/{project_id}/outreach/prospects` | Prospects | array (object) |
| GET | `/api/v1/projects/{project_id}/outreach/prospects/{prospect_id}` | Prospect | object (map) |
| POST | `/api/v1/projects/{project_id}/outreach/prospects/{prospect_id}/contacts` | Add Contact | object (map) |
| POST | `/api/v1/projects/{project_id}/outreach/prospects/{prospect_id}/decide` | Decide | object (map) |
| POST | `/api/v1/projects/{project_id}/outreach/prospects/{prospect_id}/draft` | Draft | object (map) |
| GET | `/api/v1/projects/{project_id}/outreach/prospects/{prospect_id}/history` | Prospect History | array (object) |
| POST | `/api/v1/projects/{project_id}/outreach/prospects/{prospect_id}/inspect` | Inspect | object (map) |
| POST | `/api/v1/projects/{project_id}/outreach/prospects/{prospect_id}/response` | Response | object (map) |
| POST | `/api/v1/projects/{project_id}/outreach/prospects/{prospect_id}/verify` | Verify | object (map) |
| GET | `/api/v1/projects/{project_id}/outreach/results` | Results | object (map) |
| GET | `/api/v1/projects/{project_id}/studio/audit` | Studio Audit | array (object) |
| GET | `/api/v1/projects/{project_id}/studio/content` | List Content | array (object) |
| POST | `/api/v1/projects/{project_id}/studio/content` | Create Content | object (map) |
| GET | `/api/v1/projects/{project_id}/studio/content/{content_id}` | Get Content | object (map) |
| PUT | `/api/v1/projects/{project_id}/studio/content/{content_id}` | Edit Content | object (map) |
| GET | `/api/v1/projects/{project_id}/studio/content/{content_id}/diff` | Diff | object (map) |
| POST | `/api/v1/projects/{project_id}/studio/content/{content_id}/gates` | Run Gates | object (map) |
| POST | `/api/v1/projects/{project_id}/studio/content/{content_id}/generate` | Generate Content | object (map) |
| GET | `/api/v1/projects/{project_id}/studio/content/{content_id}/performance` | Content Performance | object (map) |
| GET | `/api/v1/projects/{project_id}/studio/content/{content_id}/preview` | Preview | object (map) |
| POST | `/api/v1/projects/{project_id}/studio/content/{content_id}/publish` | Publish | object (map) |
| POST | `/api/v1/projects/{project_id}/studio/content/{content_id}/research` | Research Content | object (map) |
| POST | `/api/v1/projects/{project_id}/studio/content/{content_id}/transition` | Transition | object (map) |
| GET | `/api/v1/projects/{project_id}/studio/dashboard` | Studio Dashboard | object (map) |
| GET | `/api/v1/projects/{project_id}/studio/meta` | Studio Meta | object (map) |
| GET | `/api/v1/projects/{project_id}/studio/publishes` | List Publishes | array (object) |
| POST | `/api/v1/projects/{project_id}/studio/publishes/{publish_id}/cancel` | Cancel Publish | object (map) |
| POST | `/api/v1/projects/{project_id}/studio/publishes/{publish_id}/rollback` | Rollback Publish | object (map) |
| POST | `/api/v1/projects/{project_id}/studio/publishes/{publish_id}/verify` | Verify Publish | object (map) |
| GET | `/api/v1/projects/{project_id}/studio/review-queue` | Review Queue | array (object) |

### GEO Enterprise Intelligence (53)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/geo/audits` | List Geo Audits | object (map) |
| POST | `/api/v1/geo/audits` | Create Geo Audit | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}` | Get Geo Audit | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/bundle` | Get Geo Audit Bundle | object (map) |
| POST | `/api/v1/geo/audits/{audit_id}/cancel` | Cancel Geo Audit | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/citations` | Get Audit Citations | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/competitors` | Get Audit Competitors | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/entities` | Get Audit Entities | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/evidence` | Get Audit Evidence | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/findings` | Get Audit Findings | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/platforms` | Get Audit Platforms | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/progress` | Stream Geo Progress | JSON (no response model declared) |
| GET | `/api/v1/geo/audits/{audit_id}/prompts` | Get Audit Prompts | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/recommendations` | Get Audit Recommendations | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/remediation` | Get Audit Remediation | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/reports` | Get Audit Reports | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/responses` | Get Audit Responses | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/scores` | Get Audit Scores | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/sources` | Get Audit Sources | object (map) |
| GET | `/api/v1/geo/audits/{audit_id}/visibility` | Get Audit Visibility | object (map) |
| POST | `/api/v1/geo/entities/approve` | Approve Brand Entity Fact | object (map) |
| GET | `/api/v1/geo/experiments` | List Geo Experiments | object (map) |
| POST | `/api/v1/geo/experiments/create` | Create Geo Experiment | object (map) |
| GET | `/api/v1/geo/experiments/{experiment_id}` | Get Geo Experiment | object (map) |
| GET | `/api/v1/geo/experiments/{experiment_id}/results` | Get Geo Experiment Results | object (map) |
| POST | `/api/v1/geo/experiments/{experiment_id}/results` | Record Geo Experiment Results | object (map) |
| GET | `/api/v1/geo/findings/{finding_id}` | Get Geo Finding | object (map) |
| GET | `/api/v1/geo/findings/{finding_id}/tasks` | Get Finding Tasks | object (map) |
| GET | `/api/v1/geo/monitoring/alerts` | List Monitoring Alerts | object (map) |
| GET | `/api/v1/geo/monitoring/history` | Get Monitoring History | object (map) |
| GET | `/api/v1/geo/monitoring/schedules` | List Monitoring Schedules | object (map) |
| POST | `/api/v1/geo/monitoring/schedules` | Create Monitoring Schedule | object (map) |
| GET | `/api/v1/geo/platforms/available` | List Available Platforms | object (map) |
| GET | `/api/v1/geo/platforms/capabilities` | Get Platform Capabilities | object (map) |
| GET | `/api/v1/geo/platforms/connections` | Get Platform Connections | object (map) |
| POST | `/api/v1/geo/platforms/connections` | Connect Platform Endpoint | object (map) |
| DELETE | `/api/v1/geo/platforms/connections/{platform_id}` | Disconnect Platform Endpoint | object (map) |
| POST | `/api/v1/geo/platforms/test` | Test Platform Connection | object (map) |
| POST | `/api/v1/geo/prompts/approve` | Approve Prompt Endpoint | object (map) |
| POST | `/api/v1/geo/prompts/generate` | Generate Prompts Endpoint | object (map) |
| POST | `/api/v1/geo/prompts/run` | Run Prompt Test Lab | object (map) |
| POST | `/api/v1/geo/prompts/validate` | Validate Prompt Endpoint | object (map) |
| GET | `/api/v1/geo/prompts/versions` | List Prompt Versions | object (map) |
| GET | `/api/v1/geo/remediation/packs` | List Remediation Packs | object (map) |
| GET | `/api/v1/geo/remediation/tasks` | List Remediation Tasks | object (map) |
| GET | `/api/v1/geo/remediation/tasks/{task_id}` | Get Remediation Task | object (map) |
| PATCH | `/api/v1/geo/remediation/tasks/{task_id}` | Update Remediation Task | object (map) |
| POST | `/api/v1/geo/remediation/tasks/{task_id}/approve` | Approve Remediation Task | object (map) |
| POST | `/api/v1/geo/remediation/tasks/{task_id}/deploy` | Deploy Remediation Task | object (map) |
| POST | `/api/v1/geo/remediation/tasks/{task_id}/verify` | Verify Remediation Task | object (map) |
| POST | `/api/v1/geo/reports/generate` | Generate Geo Report | object (map) |
| GET | `/api/v1/geo/reports/{report_id}` | Get Geo Report | object (map) |
| GET | `/api/v1/geo/reports/{report_id}/download` | Download Geo Report | JSON (no response model declared) |

### GEO KPI Analytics (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/geo-analytics` | Get Geo Analytics | object (map) |

### GEO/AEO Pipeline (25)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/geo-pipeline/access-diagnostics` | Access Diagnostics Endpoint | JSON (no response model declared) |
| POST | `/api/v1/geo-pipeline/battlecards` | Generate Battlecards Endpoint | JSON (no response model declared) |
| POST | `/api/v1/geo-pipeline/citation-gap` | Analyze Citation Gaps Endpoint | `CausalCitationGapReport` |
| POST | `/api/v1/geo-pipeline/controlled-retrieval` | Controlled Retrieval Endpoint | `ControlledRetrievalReport` |
| POST | `/api/v1/geo-pipeline/crawler-logs/analyze` | Analyze Crawler Logs Endpoint | `CrawlerLogAnalysis` |
| POST | `/api/v1/geo-pipeline/demand-mine` | Demand Mine Endpoint | JSON (no response model declared) |
| POST | `/api/v1/geo-pipeline/detect-displacements` | Detect Displacements Endpoint | `DisplacementAnalysisResult` |
| POST | `/api/v1/geo-pipeline/draft-lint` | Draft Lint Endpoint | JSON (no response model declared) |
| POST | `/api/v1/geo-pipeline/fanout-cluster` | Generate Fanout Cluster Endpoint | `BenchmarkSuite` |
| POST | `/api/v1/geo-pipeline/manual-samples/import` | Manual Samples Import Endpoint | JSON (no response model declared) |
| POST | `/api/v1/geo-pipeline/offpage-network` | Analyze Offpage Network Endpoint | `OffPageCitationReport` |
| POST | `/api/v1/geo-pipeline/persona-fanout` | Generate Persona Fanout Endpoint | JSON (no response model declared) |
| GET | `/api/v1/geo-pipeline/rank-signal/catalog` | Rank Signal Catalog Endpoint | JSON (no response model declared) |
| POST | `/api/v1/geo-pipeline/rank-signal/run` | Rank Signal Run Endpoint | JSON (no response model declared) |
| POST | `/api/v1/geo-pipeline/remediation-pack` | Generate Remediation Pack Endpoint | `AeoRemediationPack` |
| POST | `/api/v1/geo-pipeline/run` | Run Geo Pipeline Snapshot | `GeoSnapshotDetail` |
| POST | `/api/v1/geo-pipeline/sentiment-audit` | Audit Sentiment Endpoint | `HallucinationAuditReport` |
| POST | `/api/v1/geo-pipeline/share-of-model` | Calculate Share Of Model Endpoint | `ShareOfModelMetric` |
| GET | `/api/v1/geo-pipeline/snapshots/{snapshot_id}` | Get Geo Snapshot Detail | `GeoSnapshotDetail` |
| POST | `/api/v1/geo-pipeline/sro/analyze` | Analyze Sro Endpoint | JSON (no response model declared) |
| POST | `/api/v1/geo-pipeline/sro/bulk` | Bulk Sro Endpoint | JSON (no response model declared) |
| GET | `/api/v1/geo-pipeline/tracked-domains` | List Geo Tracked Domains | JSON (no response model declared) |
| GET | `/api/v1/geo-pipeline/trends` | Get Geo Pipeline Trends | `GeoTrendResponse` |
| POST | `/api/v1/geo-pipeline/verification/declarative-check` | Declarative Check Endpoint | JSON (no response model declared) |
| POST | `/api/v1/geo-pipeline/verify-attribution` | Verify Attribution Endpoint | `GeoAttributionReport` |

### Health (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/health` | Health Check | JSON (no response model declared) |
| GET | `/health/ready` | Readiness Check | JSON (no response model declared) |

### Integration Hub (18)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/integrations/admin/platform` | Platform Health | object (map) |
| POST | `/api/v1/integrations/admin/platform/{provider}/probe` | Probe Platform Key | object (map) |
| GET | `/api/v1/integrations/catalog` | Get Catalog | object (map) |
| GET | `/api/v1/integrations/connections` | List Connections | object (map) |
| POST | `/api/v1/integrations/connections` | Create Connection | object (map) |
| DELETE | `/api/v1/integrations/connections/{integration_id}` | Delete Connection | object (map) |
| GET | `/api/v1/integrations/connections/{integration_id}` | Get Connection | object (map) |
| PUT | `/api/v1/integrations/connections/{integration_id}/credentials` | Update Connection Credentials | object (map) |
| GET | `/api/v1/integrations/connections/{integration_id}/data` | Pull Connection Data | object (map) |
| POST | `/api/v1/integrations/connections/{integration_id}/test` | Test Connection | object (map) |
| GET | `/api/v1/integrations/github-app/start` | Github App Start | object (map) |
| POST | `/api/v1/integrations/indexnow/generate-key` | Generate Indexnow Key | object (map) |
| GET | `/api/v1/integrations/oauth/{provider}/start` | Oauth Start | object (map) |
| GET | `/api/v1/integrations/usage` | Get Usage | object (map) |
| GET | `/api/v1/integrations/usage/budgets` | Get Budgets | object (map) |
| PUT | `/api/v1/integrations/usage/budgets` | Put Budget | object (map) |
| DELETE | `/api/v1/integrations/usage/budgets/{budget_id}` | Remove Budget | Successful Response |
| GET | `/api/v1/integrations/usage/ledger` | Get Ledger | JSON (no response model declared) |

### Keyword Intelligence & SERP Tracking (8)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/intelligence/keywords` | List Tracked Keywords | array of `TrackedKeyword` |
| POST | `/api/v1/intelligence/keywords` | Add Tracked Keyword | `TrackedKeyword` |
| POST | `/api/v1/intelligence/keywords/gap` | Evaluate Keyword Gap | `KeywordGapReport` |
| GET | `/api/v1/intelligence/keywords/movement-summary` | Get Keyword Movement Summary | `KeywordMovementSummary` |
| POST | `/api/v1/intelligence/keywords/sync` | Sync Project Keywords | object (map) |
| DELETE | `/api/v1/intelligence/keywords/{keyword_id}` | Remove Tracked Keyword | object (map) |
| GET | `/api/v1/intelligence/keywords/{keyword_id}/competitors` | Get Keyword Competitors | array (object) |
| GET | `/api/v1/intelligence/keywords/{keyword_id}/history` | Get Keyword History | array of `KeywordSerpSnapshot` |

### Live AI Citations (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/intelligence/ai-citations/dynamic-sandbox-100` | Evaluate Dynamic Sandbox 100 | JSON (no response model declared) |
| GET | `/api/v1/intelligence/ai-citations/live` | Get Live Citations Endpoint | JSON (no response model declared) |
| POST | `/api/v1/intelligence/ai-citations/query-bank` | Evaluate Query Bank Endpoint | JSON (no response model declared) |

### Managed Agency Fulfillment Desk (5)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/agency-desk/packets/{packet_id}/revoke` | Revoke Client Approval Packet | JSON (no response model declared) |
| GET | `/api/v1/agency-desk/portal/{share_token}` | View Client Approval Portal | JSON (no response model declared) |
| POST | `/api/v1/agency-desk/portal/{share_token}/decide` | Decide Client Approval Packet | JSON (no response model declared) |
| GET | `/api/v1/agency-desk/queue` | Get Agency Fulfillment Queue | JSON (no response model declared) |
| POST | `/api/v1/agency-desk/{analysis_id}/packets` | Create Client Approval Packet | JSON (no response model declared) |

### Module Reports (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects/{project_id}/reports/modules` | List Module Reports | object (map) |
| GET | `/api/v1/projects/{project_id}/reports/modules/{module}` | Module Report | JSON (no response model declared) |

### oauth-metadata (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/.well-known/oauth-authorization-server` | As Metadata | object (map) |
| GET | `/.well-known/oauth-protected-resource` | Resource Metadata | object (map) |
| GET | `/.well-known/oauth-protected-resource/api/v1/mcp` | Resource Metadata | object (map) |

### Off-Page Authority & AI Citation Campaigns (6)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/authority-growth/targets/{campaign_id}/pitch` | Generate Authority Pitch | JSON (no response model declared) |
| POST | `/api/v1/authority-growth/targets/{campaign_id}/status` | Update Authority Status | JSON (no response model declared) |
| GET | `/api/v1/authority-growth/{analysis_id}` | List Authority Targets | JSON (no response model declared) |
| GET | `/api/v1/authority-growth/{analysis_id}/export.csv` | Export Authority Csv | JSON (no response model declared) |
| POST | `/api/v1/authority-growth/{analysis_id}/seed` | Seed Authority Targets | JSON (no response model declared) |
| POST | `/api/v1/authority-growth/{analysis_id}/targets` | Create Authority Target | JSON (no response model declared) |

### Organizations (5)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/orgs` | List Orgs | JSON (no response model declared) |
| GET | `/api/v1/orgs/me` | My Org | JSON (no response model declared) |
| POST | `/api/v1/orgs/me/members` | Invite Member | JSON (no response model declared) |
| DELETE | `/api/v1/orgs/me/members/{user_id}` | Remove Member | JSON (no response model declared) |
| PATCH | `/api/v1/orgs/me/members/{user_id}` | Change Role | JSON (no response model declared) |

### Outcome Tracking (5)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/outcomes/benchmark/table` | Get Benchmark Table | JSON (no response model declared) |
| GET | `/api/v1/outcomes/due` | List Due Jobs | JSON (no response model declared) |
| POST | `/api/v1/outcomes/run` | Run Outcome Check | JSON (no response model declared) |
| POST | `/api/v1/outcomes/schedule` | Schedule Outcomes | JSON (no response model declared) |
| GET | `/api/v1/outcomes/{analysis_id}` | Get Analysis Outcomes | JSON (no response model declared) |

### Payments & Pricing (10)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/payments/config` | Get Payment Config | JSON (no response model declared) |
| POST | `/api/v1/payments/create-order` | Create Order | `OrderResponse` |
| POST | `/api/v1/payments/credits/admin-grant` | Admin Grant Credits | JSON (no response model declared) |
| GET | `/api/v1/payments/credits/balance` | Get Org Credit Balance | JSON (no response model declared) |
| POST | `/api/v1/payments/invoice` | Generate Gst Invoice | `GstInvoiceResponse` |
| GET | `/api/v1/payments/plans` | Get Plans | JSON (no response model declared) |
| GET | `/api/v1/payments/quote` | Get Audit Quote | JSON (no response model declared) |
| GET | `/api/v1/payments/tiers` | Get Audit Tiers | JSON (no response model declared) |
| POST | `/api/v1/payments/verify-payment` | Verify Payment | `VoucherResponse` |
| POST | `/api/v1/payments/webhooks/razorpay` | Razorpay Webhook | JSON (no response model declared) |

### platform (16)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/platform/ai-usage` | Ai Usage | object (map) |
| GET | `/api/v1/platform/ai-usage/calls` | Ai Calls | object (map) |
| GET | `/api/v1/platform/budgets` | Budgets | object (map) |
| PUT | `/api/v1/platform/budgets` | Put Budget | object (map) |
| DELETE | `/api/v1/platform/budgets/{budget_id}` | Del Budget | object (map) |
| GET | `/api/v1/platform/canonical-url` | Canonical | object (map) |
| GET | `/api/v1/platform/data-health` | Data Health | object (map) |
| POST | `/api/v1/platform/data-health/run` | Data Health Run | object (map) |
| GET | `/api/v1/platform/entities` | Entity Overview | object (map) |
| GET | `/api/v1/platform/evidence/classes` | Evidence Classes | object (map) |
| GET | `/api/v1/platform/evidence/{kind}` | Evidence Recent | object (map) |
| GET | `/api/v1/platform/evidence/{kind}/trace` | Evidence Trace | object (map) |
| GET | `/api/v1/platform/executions` | List Executions | object (map) |
| GET | `/api/v1/platform/executions/{source}/{eid}` | Get Execution | object (map) |
| POST | `/api/v1/platform/executions/{source}/{eid}/cancel` | Cancel Execution | object (map) |
| POST | `/api/v1/platform/executions/{source}/{eid}/retry` | Retry Execution | object (map) |

### Platform Connectors (28)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/connectors` | List Integrations | array of `Integration` |
| GET | `/api/v1/connectors/audit-events` | Connector Audit Events | JSON (no response model declared) |
| POST | `/api/v1/connectors/connect` | Connect Platform | `ConnectPlatformResponse` |
| GET | `/api/v1/connectors/google/oauth/authorize` | Google Oauth Authorize | JSON (no response model declared) |
| GET | `/api/v1/connectors/google/oauth/callback` | Google Oauth Callback | JSON (no response model declared) |
| POST | `/api/v1/connectors/google/oauth/quick-connect` | Google Oauth Quick Connect | JSON (no response model declared) |
| GET | `/api/v1/connectors/google/oauth/status` | Google Oauth Status | JSON (no response model declared) |
| GET | `/api/v1/connectors/google_analytics/oauth/authorize` | Google Analytics Oauth Authorize | JSON (no response model declared) |
| GET | `/api/v1/connectors/oauth/callback` | Oauth Callback | text/html |
| GET | `/api/v1/connectors/oauth/providers` | List Oauth Providers | JSON (no response model declared) |
| GET | `/api/v1/connectors/oauth/{provider}/authorize` | Oauth Authorize | JSON (no response model declared) |
| GET | `/api/v1/connectors/registry` | Connector Registry | JSON (no response model declared) |
| POST | `/api/v1/connectors/webhooks/github` | Receive Github Webhook | JSON (no response model declared) |
| POST | `/api/v1/connectors/webhooks/slack/{integration_id}` | Receive Slack Webhook | JSON (no response model declared) |
| POST | `/api/v1/connectors/webhooks/stripe` | Receive Stripe Webhook | JSON (no response model declared) |
| POST | `/api/v1/connectors/webhooks/telegram/{integration_id}` | Receive Telegram Webhook | JSON (no response model declared) |
| GET | `/api/v1/connectors/webhooks/whatsapp/{integration_id}` | Verify Whatsapp Webhook | JSON (no response model declared) |
| POST | `/api/v1/connectors/webhooks/whatsapp/{integration_id}` | Receive Whatsapp Webhook | JSON (no response model declared) |
| GET | `/api/v1/connectors/wordpress/download-plugin` | Download Wp Bridge Plugin | JSON (no response model declared) |
| DELETE | `/api/v1/connectors/{integration_id}` | Delete Integration | JSON (no response model declared) |
| POST | `/api/v1/connectors/{integration_id}/actions` | Execute Connector Action | JSON (no response model declared) |
| PUT | `/api/v1/connectors/{integration_id}/credentials` | Update Integration Credentials | JSON (no response model declared) |
| GET | `/api/v1/connectors/{integration_id}/discover` | Discover Integration Structure | object (map) |
| GET | `/api/v1/connectors/{integration_id}/health` | Check Integration Health | `ConnectorHealth` |
| POST | `/api/v1/connectors/{integration_id}/reconnect` | Reconnect Integration | JSON (no response model declared) |
| POST | `/api/v1/connectors/{integration_id}/refresh` | Refresh Integration Credentials | JSON (no response model declared) |
| GET | `/api/v1/connectors/{integration_id}/resources/{resource}` | Read Connector Resource | JSON (no response model declared) |
| POST | `/api/v1/connectors/{integration_id}/revoke` | Revoke Integration Credentials | JSON (no response model declared) |

### Platform Meta & Governance (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/meta/scoring-rubric` | Get Scoring Rubric | JSON (no response model declared) |

### Progressive Reports (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/analyses/{analysis_id}/phases/{phase_id}/pdf` | Download Consolidated Phase Pdf | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/phases/{phase_id}/subphases/{subphase_id}/json` | Get Subphase Contract Json | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/phases/{phase_id}/subphases/{subphase_id}/pdf` | Download Subphase Pdf | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/reports/catalog` | Get Progressive Reports Catalog | JSON (no response model declared) |

### Projects (113)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects` | List Projects | object (map) |
| POST | `/api/v1/projects` | Create Project | object (map) |
| GET | `/api/v1/projects/markets/catalogue` | Market Catalogue | object (map) |
| GET | `/api/v1/projects/{project_id}` | Get Project | object (map) |
| PATCH | `/api/v1/projects/{project_id}` | Update Project | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-crawlers` | List Crawler Logs | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-crawlers/logs` | Upload Crawler Log | object (map) |
| DELETE | `/api/v1/projects/{project_id}/ai-crawlers/logs/{upload_id}` | Delete Crawler Log | Successful Response |
| GET | `/api/v1/projects/{project_id}/ai-search` | Ai Search Report | object (map) |
| POST | `/api/v1/projects/{project_id}/ai-search/ai-mode` | Ai Mode Check | object (map) |
| GET | `/api/v1/projects/{project_id}/ai-traffic` | Project Ai Traffic | object (map) |
| GET | `/api/v1/projects/{project_id}/alerts` | Project Alerts | object (map) |
| POST | `/api/v1/projects/{project_id}/alerts/evaluate` | Evaluate Project Alerts | object (map) |
| POST | `/api/v1/projects/{project_id}/alerts/{alert_id}/acknowledge` | Acknowledge Alert | object (map) |
| POST | `/api/v1/projects/{project_id}/archive` | Archive Project | object (map) |
| GET | `/api/v1/projects/{project_id}/backlinks/anchors` | Backlink Anchors | object (map) |
| GET | `/api/v1/projects/{project_id}/backlinks/audit` | Backlink Audit | object (map) |
| PUT | `/api/v1/projects/{project_id}/backlinks/decisions` | Backlink Decisions | object (map) |
| GET | `/api/v1/projects/{project_id}/backlinks/disavow.txt` | Backlink Disavow | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/backlinks/gap` | Backlink Gap | object (map) |
| GET | `/api/v1/projects/{project_id}/backlinks/history` | Backlink History | object (map) |
| GET | `/api/v1/projects/{project_id}/backlinks/list` | Backlink List | object (map) |
| GET | `/api/v1/projects/{project_id}/backlinks/referring-domains` | Backlink Referring Domains | object (map) |
| GET | `/api/v1/projects/{project_id}/backlinks/summary` | Backlink Summary | object (map) |
| POST | `/api/v1/projects/{project_id}/backlinks/verify` | Backlink Verify | object (map) |
| PUT | `/api/v1/projects/{project_id}/brand` | Set Brand | object (map) |
| GET | `/api/v1/projects/{project_id}/competitive/battlecards` | Competitive Battlecards | object (map) |
| GET | `/api/v1/projects/{project_id}/competitive/choice-share` | Competitive Choice Share | object (map) |
| GET | `/api/v1/projects/{project_id}/competitive/suggestions` | Competitive Suggestions | object (map) |
| POST | `/api/v1/projects/{project_id}/competitive/suggestions/reject` | Reject Competitor Suggestion | object (map) |
| PUT | `/api/v1/projects/{project_id}/competitors` | Set Competitors | object (map) |
| POST | `/api/v1/projects/{project_id}/content/topics` | Topic Finder | object (map) |
| GET | `/api/v1/projects/{project_id}/dashboard` | Project Dashboard | object (map) |
| POST | `/api/v1/projects/{project_id}/default` | Set Default | object (map) |
| POST | `/api/v1/projects/{project_id}/domains` | Add Domain | object (map) |
| DELETE | `/api/v1/projects/{project_id}/domains/{domain_id}` | Remove Domain | object (map) |
| GET | `/api/v1/projects/{project_id}/events` | Project Events | object (map) |
| GET | `/api/v1/projects/{project_id}/gbp/changes` | Gbp Changes List | object (map) |
| POST | `/api/v1/projects/{project_id}/gbp/changes` | Gbp Change Create | object (map) |
| PATCH | `/api/v1/projects/{project_id}/gbp/changes/{change_id}` | Gbp Change Edit | object (map) |
| POST | `/api/v1/projects/{project_id}/gbp/changes/{change_id}/approve` | Gbp Change Approve | object (map) |
| POST | `/api/v1/projects/{project_id}/gbp/changes/{change_id}/publish` | Gbp Change Publish | object (map) |
| POST | `/api/v1/projects/{project_id}/gbp/changes/{change_id}/reject` | Gbp Change Reject | object (map) |
| POST | `/api/v1/projects/{project_id}/gbp/changes/{change_id}/rollback` | Gbp Change Rollback | object (map) |
| POST | `/api/v1/projects/{project_id}/gbp/changes/{change_id}/submit` | Gbp Change Submit | object (map) |
| GET | `/api/v1/projects/{project_id}/gbp/locations` | Gbp Locations | object (map) |
| GET | `/api/v1/projects/{project_id}/geo/brand-facts` | Project List Brand Facts | object (map) |
| POST | `/api/v1/projects/{project_id}/geo/brand-facts` | Project Upsert Brand Fact | object (map) |
| DELETE | `/api/v1/projects/{project_id}/geo/brand-facts/{fact_id}` | Project Delete Brand Fact | object (map) |
| GET | `/api/v1/projects/{project_id}/geo/narrative-drivers` | Project Narrative Drivers | object (map) |
| GET | `/api/v1/projects/{project_id}/geo/pages` | Project Geo Pages | object (map) |
| GET | `/api/v1/projects/{project_id}/geo/prompts` | Project List Prompts | object (map) |
| POST | `/api/v1/projects/{project_id}/geo/prompts` | Project Add Prompt | object (map) |
| POST | `/api/v1/projects/{project_id}/geo/prompts/test` | Project Test Prompt | object (map) |
| DELETE | `/api/v1/projects/{project_id}/geo/prompts/{prompt_id}` | Project Delete Prompt | object (map) |
| GET | `/api/v1/projects/{project_id}/geo/shopping-visibility` | Project Shopping Visibility | object (map) |
| GET | `/api/v1/projects/{project_id}/history/compare` | Compare Project Audits | object (map) |
| GET | `/api/v1/projects/{project_id}/keywords` | Saved Keywords | object (map) |
| PATCH | `/api/v1/projects/{project_id}/keywords` | Update Keywords | object (map) |
| POST | `/api/v1/projects/{project_id}/keywords` | Save Keywords | object (map) |
| POST | `/api/v1/projects/{project_id}/keywords/gap` | Keyword Gap | object (map) |
| POST | `/api/v1/projects/{project_id}/keywords/magic` | Keyword Magic | object (map) |
| GET | `/api/v1/projects/{project_id}/keywords/overview` | Keyword Overview | object (map) |
| GET | `/api/v1/projects/{project_id}/keywords/strategies` | Project List Strategies | object (map) |
| POST | `/api/v1/projects/{project_id}/keywords/strategies` | Project Save Strategy | object (map) |
| POST | `/api/v1/projects/{project_id}/keywords/strategy` | Keyword Strategy | object (map) |
| GET | `/api/v1/projects/{project_id}/layout` | Get Layout | object (map) |
| PUT | `/api/v1/projects/{project_id}/layout` | Save Layout | object (map) |
| POST | `/api/v1/projects/{project_id}/local/geogrid` | Project Run Geogrid | object (map) |
| GET | `/api/v1/projects/{project_id}/local/overview` | Project Local Overview | object (map) |
| POST | `/api/v1/projects/{project_id}/markets` | Add Market | object (map) |
| DELETE | `/api/v1/projects/{project_id}/markets/{market_id}` | Remove Market | object (map) |
| POST | `/api/v1/projects/{project_id}/markets/{market_id}/default` | Default Market | object (map) |
| GET | `/api/v1/projects/{project_id}/media` | Media Report | object (map) |
| POST | `/api/v1/projects/{project_id}/media/check` | Media Check | object (map) |
| GET | `/api/v1/projects/{project_id}/monitoring` | Monitoring Settings | object (map) |
| PUT | `/api/v1/projects/{project_id}/monitoring` | Save Monitoring Settings | object (map) |
| POST | `/api/v1/projects/{project_id}/monitoring/test-webhook` | Test Monitoring Webhook | object (map) |
| GET | `/api/v1/projects/{project_id}/onboarding` | Project Onboarding | object (map) |
| GET | `/api/v1/projects/{project_id}/pr/prospects` | Pr Prospects | object (map) |
| POST | `/api/v1/projects/{project_id}/pr/prospects/add` | Pr Prospects Add | object (map) |
| POST | `/api/v1/projects/{project_id}/pr/prospects/discover` | Pr Prospects With Links | object (map) |
| PUT | `/api/v1/projects/{project_id}/properties/{provider}` | Bind Property | object (map) |
| GET | `/api/v1/projects/{project_id}/rankings` | Rankings | object (map) |
| POST | `/api/v1/projects/{project_id}/rankings/check` | Rank Check Now | object (map) |
| PUT | `/api/v1/projects/{project_id}/rankings/settings` | Rank Settings | object (map) |
| GET | `/api/v1/projects/{project_id}/reports/custom` | Project List Custom Reports | object (map) |
| POST | `/api/v1/projects/{project_id}/reports/custom` | Project Save Custom Report | object (map) |
| GET | `/api/v1/projects/{project_id}/reports/custom/{report_id}/pdf` | Project Custom Report Pdf | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/reports/custom/{report_id}/run` | Project Run Custom Report | object (map) |
| POST | `/api/v1/projects/{project_id}/restore` | Restore Project | object (map) |
| GET | `/api/v1/projects/{project_id}/search-performance` | Search Performance | object (map) |
| POST | `/api/v1/projects/{project_id}/search-performance/sync` | Search Performance Sync | object (map) |
| GET | `/api/v1/projects/{project_id}/seo/competitor-traffic` | Project Competitor Traffic | object (map) |
| GET | `/api/v1/projects/{project_id}/seo/domain-overview` | Project Domain Overview | object (map) |
| POST | `/api/v1/projects/{project_id}/seo/on-page-check` | Project On Page Check | object (map) |
| GET | `/api/v1/projects/{project_id}/seo/organic-research` | Project Organic Research | object (map) |
| GET | `/api/v1/projects/{project_id}/site-keys` | List Site Keys | object (map) |
| POST | `/api/v1/projects/{project_id}/site-keys` | Create Site Key | object (map) |
| DELETE | `/api/v1/projects/{project_id}/site-keys/{site_key}` | Revoke Site Key | Successful Response |
| GET | `/api/v1/projects/{project_id}/trend` | Project Trend | object (map) |
| GET | `/api/v1/projects/{project_id}/warehouse/ads` | Warehouse Ads | object (map) |
| GET | `/api/v1/projects/{project_id}/warehouse/keywords` | Warehouse Keywords | object (map) |
| POST | `/api/v1/projects/{project_id}/warehouse/keywords/lookup` | Warehouse Keyword Lookup | object (map) |
| GET | `/api/v1/projects/{project_id}/warehouse/link-intersect` | Warehouse Link Intersect | object (map) |
| GET | `/api/v1/projects/{project_id}/warehouse/links` | Warehouse Links | object (map) |
| GET | `/api/v1/projects/{project_id}/warehouse/rankings` | Warehouse Rankings | object (map) |
| GET | `/api/v1/projects/{project_id}/warehouse/stats` | Warehouse Stats | object (map) |
| GET | `/api/v1/projects/{project_id}/youtube/channel` | Youtube Channel | object (map) |
| PUT | `/api/v1/projects/{project_id}/youtube/channel` | Youtube Set Channel | object (map) |
| POST | `/api/v1/projects/{project_id}/youtube/keyword` | Youtube Keyword | object (map) |
| POST | `/api/v1/projects/{project_id}/youtube/video-audit` | Youtube Video Audit | object (map) |
| GET | `/api/v1/search` | Universal Search | object (map) |

### Public Grader (5)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/public/grade` | Get Grade Public Website | `PublicGradeResult` |
| POST | `/api/v1/public/grade` | Grade Public Website | `PublicGradeResult` |
| GET | `/api/v1/public/grade/{domain_slug}` | Get Cached Grade By Slug | `PublicGradeResult` |
| POST | `/api/v1/public/grader/runs` | Create Grader Run | JSON (no response model declared) |
| GET | `/api/v1/public/grader/runs/{grade_id}` | Get Grader Run | JSON (no response model declared) |

### Radar & Monthly Pulse (5)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/radar/subscriptions` | List Subscriptions | array of `RadarSubscription` |
| POST | `/api/v1/radar/subscriptions` | Create Subscription | `RadarSubscription` |
| GET | `/api/v1/radar/subscriptions/{subscription_id}` | Get Subscription | `RadarSubscription` |
| GET | `/api/v1/radar/subscriptions/{subscription_id}/latest-diff` | Get Latest Diff | JSON (no response model declared) |
| POST | `/api/v1/radar/subscriptions/{subscription_id}/pulse` | Run Pulse Check | `RadarDiffResult` |

### Real Performance Data (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/integrations/performance/crux` | Crux Endpoint | JSON (no response model declared) |
| GET | `/api/v1/integrations/performance/google-search` | Google Search Endpoint | JSON (no response model declared) |
| POST | `/api/v1/integrations/performance/pagespeed` | Pagespeed Endpoint | JSON (no response model declared) |
| GET | `/api/v1/integrations/performance/status` | Performance Data Status | JSON (no response model declared) |

### Recurring Audits (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/recurring-audits` | List Recurring Audits | JSON (no response model declared) |
| POST | `/api/v1/recurring-audits` | Create Recurring Audit | JSON (no response model declared) |
| DELETE | `/api/v1/recurring-audits/{schedule_id}` | Cancel Recurring Audit | Successful Response |

### Remediation & Universal Patches (20)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/remediation/addons` | Get Execution Addons | JSON (no response model declared) |
| GET | `/api/v1/remediation/download-pack/{analysis_id}` | Download Remediation Patch Pack | JSON (no response model declared) |
| POST | `/api/v1/remediation/findings/{analysis_id}/{finding_id}/assign` | Assign Finding | JSON (no response model declared) |
| GET | `/api/v1/remediation/findings/{analysis_id}/{finding_id}/retest-history` | Get Finding Retest History | JSON (no response model declared) |
| GET | `/api/v1/remediation/growth-board/{analysis_id}` | Get Monthly Growth Board | JSON (no response model declared) |
| POST | `/api/v1/remediation/outcomes/{job_id}/run` | Run Outcome Attribution Job | JSON (no response model declared) |
| GET | `/api/v1/remediation/patches/{analysis_id}` | Get Remediation Patches | `PatchesResponse` |
| POST | `/api/v1/remediation/patches/{patch_id}/apply` | Apply Patch | JSON (no response model declared) |
| POST | `/api/v1/remediation/patches/{patch_id}/approve` | Approve Patch | `RemediationPatch` |
| POST | `/api/v1/remediation/patches/{patch_id}/assign` | Assign Patch | `RemediationPatch` |
| POST | `/api/v1/remediation/patches/{patch_id}/preview` | Preview Patch Deployment | JSON (no response model declared) |
| POST | `/api/v1/remediation/patches/{patch_id}/reject` | Reject Patch | `RemediationPatch` |
| POST | `/api/v1/remediation/patches/{patch_id}/rollback` | Rollback Patch | JSON (no response model declared) |
| POST | `/api/v1/remediation/patches/{patch_id}/verify` | Verify Patch | `VerificationResult` |
| POST | `/api/v1/remediation/roi-estimate` | Calculate Roi Estimate | `RoiEstimate` |
| POST | `/api/v1/remediation/sprints` | Create Remediation Sprint | JSON (no response model declared) |
| GET | `/api/v1/remediation/sprints/{analysis_id}` | List Remediation Sprints | JSON (no response model declared) |
| POST | `/api/v1/remediation/sprints/{sprint_id}/deploy` | Deploy Remediation Sprint | JSON (no response model declared) |
| POST | `/api/v1/remediation/verify-all/{analysis_id}` | Verify All Findings Remediation | array of `RemediationVerificationReport` |
| POST | `/api/v1/remediation/verify-finding` | Verify Finding Remediation | `RemediationVerificationReport` |

### Root (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/` | Root | JSON (no response model declared) |

### SAML SSO (8)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/auth/saml/discover` | Discover | JSON (no response model declared) |
| GET | `/api/v1/auth/saml/idp` | Get Idp | JSON (no response model declared) |
| PUT | `/api/v1/auth/saml/idp` | Put Idp | JSON (no response model declared) |
| PUT | `/api/v1/auth/saml/settings` | Put Settings | JSON (no response model declared) |
| GET | `/api/v1/auth/saml/sp-info` | Sp Info | JSON (no response model declared) |
| POST | `/api/v1/auth/saml/{org_id}/acs` | Acs | JSON (no response model declared) |
| GET | `/api/v1/auth/saml/{org_id}/login` | Login | JSON (no response model declared) |
| GET | `/api/v1/auth/saml/{org_id}/metadata` | Metadata | JSON (no response model declared) |

### SCIM 2.0 provisioning (16)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/orgs/scim` | Scim Status | JSON (no response model declared) |
| POST | `/api/v1/orgs/scim/tokens` | Scim Create Token | JSON (no response model declared) |
| DELETE | `/api/v1/orgs/scim/tokens/{token_id}` | Scim Revoke Token | JSON (no response model declared) |
| GET | `/api/v1/scim/v2/Groups` | List Groups | JSON (no response model declared) |
| POST | `/api/v1/scim/v2/Groups` | Create Group | JSON (no response model declared) |
| DELETE | `/api/v1/scim/v2/Groups/{group_id}` | Delete Group | JSON (no response model declared) |
| GET | `/api/v1/scim/v2/Groups/{group_id}` | Get Group | JSON (no response model declared) |
| PATCH | `/api/v1/scim/v2/Groups/{group_id}` | Patch Group | JSON (no response model declared) |
| GET | `/api/v1/scim/v2/ResourceTypes` | Resource Types | JSON (no response model declared) |
| GET | `/api/v1/scim/v2/ServiceProviderConfig` | Scim Service Provider Config | JSON (no response model declared) |
| GET | `/api/v1/scim/v2/Users` | List Users | JSON (no response model declared) |
| POST | `/api/v1/scim/v2/Users` | Create User | JSON (no response model declared) |
| DELETE | `/api/v1/scim/v2/Users/{user_id}` | Delete User | JSON (no response model declared) |
| GET | `/api/v1/scim/v2/Users/{user_id}` | Get User | JSON (no response model declared) |
| PATCH | `/api/v1/scim/v2/Users/{user_id}` | Patch User | JSON (no response model declared) |
| PUT | `/api/v1/scim/v2/Users/{user_id}` | Replace User | JSON (no response model declared) |

### SEO & AI Search Tools (6)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/tools/ai-crawler-checker` | Ai Crawler Checker | JSON (no response model declared) |
| POST | `/api/v1/tools/ai-visibility-gap` | Ai Visibility Gap | JSON (no response model declared) |
| POST | `/api/v1/tools/grounded-content-draft` | Grounded Content Draft | JSON (no response model declared) |
| POST | `/api/v1/tools/llms-txt-generator` | Llms Txt Generator | JSON (no response model declared) |
| POST | `/api/v1/tools/llms-txt-validator` | Llms Txt Validator | JSON (no response model declared) |
| GET | `/api/v1/tools/weekly-checkin` | Weekly Checkin | JSON (no response model declared) |

### SEO Connectors (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/seo/connectors` | List Connectors | array of `ConnectorStatus` |
| GET | `/api/v1/seo/connectors/{provider_id}` | Get Connector | `ConnectorStatus` |
| POST | `/api/v1/seo/connectors/{provider_id}/connect` | Connect Connector | `ConnectorStatus` |
| POST | `/api/v1/seo/connectors/{provider_id}/disconnect` | Disconnect Connector | object (map) |

### SEO Orchestrator (7)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/seo/orchestrator/audits` | Start Seo Audit | object (map) |
| POST | `/api/v1/seo/orchestrator/audits/{audit_id}/cancel` | Cancel Audit | object (map) |
| GET | `/api/v1/seo/orchestrator/audits/{audit_id}/events` | Stream Audit Events | JSON (no response model declared) |
| GET | `/api/v1/seo/orchestrator/audits/{audit_id}/link-graph` | Get Internal Link Graph | object (map) |
| POST | `/api/v1/seo/orchestrator/audits/{audit_id}/resume` | Resume Audit | object (map) |
| GET | `/api/v1/seo/orchestrator/audits/{audit_id}/status` | Get Audit Status | `AuditStatusResponse` |
| GET | `/api/v1/seo/orchestrator/reports/{audit_id}/internal-link-graph` | Get Internal Link Graph | object (map) |

### SEO Unified API (23)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/seo/audits` | Start Seo Audit | object (map) |
| GET | `/api/v1/seo/audits/{audit_id}` | Get Audit Overview | object (map) |
| GET | `/api/v1/seo/audits/{audit_id}/agents` | Get Agent Execution Results | object (map) |
| GET | `/api/v1/seo/audits/{audit_id}/events` | Stream Unified Audit Events | JSON (no response model declared) |
| GET | `/api/v1/seo/audits/{audit_id}/evidence` | Get Audit Evidence | object (map) |
| GET | `/api/v1/seo/audits/{audit_id}/findings` | Get Audit Findings | object (map) |
| GET | `/api/v1/seo/audits/{audit_id}/history` | Get Audit History | object (map) |
| POST | `/api/v1/seo/audits/{audit_id}/monthly-report` | Generate Monthly Seo Report | object (map) |
| GET | `/api/v1/seo/audits/{audit_id}/progress` | Get Audit Progress | object (map) |
| GET | `/api/v1/seo/audits/{audit_id}/recommendations` | Get Recommendations And Tasks | object (map) |
| POST | `/api/v1/seo/audits/{audit_id}/reports` | Generate Publication Report | object (map) |
| GET | `/api/v1/seo/audits/{audit_id}/scores` | Get Audit Scores | object (map) |
| GET | `/api/v1/seo/audits/{audit_id}/tasks` | Get Recommendations And Tasks | object (map) |
| GET | `/api/v1/seo/audits/{audit_id}/urls` | Get Audit Urls | object (map) |
| POST | `/api/v1/seo/content-brief/generate` | Generate Content Brief Endpoint | object (map) |
| POST | `/api/v1/seo/drift/compare` | Compare Seo Drift Endpoint | object (map) |
| PATCH | `/api/v1/seo/findings/{finding_id}` | Update Finding State | object (map) |
| POST | `/api/v1/seo/findings/{finding_id}/tasks` | Create Remediation Task | object (map) |
| POST | `/api/v1/seo/indexnow/submit` | Submit Indexnow Endpoint | object (map) |
| GET | `/api/v1/seo/monthly-reports/{report_id}` | Get Monthly Seo Report | JSON (no response model declared) |
| GET | `/api/v1/seo/reports/{report_id}` | Get Report Content | JSON (no response model declared) |
| PATCH | `/api/v1/seo/tasks/{task_id}` | Update Remediation Task | object (map) |
| POST | `/api/v1/seo/tasks/{task_id}/verify` | Run Task Verification | object (map) |

### Strategic Commercial Intelligence (15)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/intelligence/agency` | Get Agency Workspace | JSON (no response model declared) |
| POST | `/api/v1/intelligence/agency/clients` | Add Agency Client | JSON (no response model declared) |
| DELETE | `/api/v1/intelligence/agency/clients/{client_id}` | Delete Agency Client | JSON (no response model declared) |
| POST | `/api/v1/intelligence/agency/clients/{client_id}/restore` | Restore Agency Client | JSON (no response model declared) |
| GET | `/api/v1/intelligence/ai-citations` | Get Real Ai Citations | `AiCitationTrackingDashboard` |
| GET | `/api/v1/intelligence/competitors` | Get Competitor Benchmark | `CompetitorBenchmarkMatrix` |
| POST | `/api/v1/intelligence/competitors/benchmark` | Run Live Competitor Benchmark | `CompetitiveBenchmarkResult` |
| POST | `/api/v1/intelligence/competitors/reject` | Record Competitor Rejection | JSON (no response model declared) |
| DELETE | `/api/v1/intelligence/competitors/rejections` | Undo Competitor Rejection | JSON (no response model declared) |
| GET | `/api/v1/intelligence/competitors/rejections` | List Competitor Rejections | JSON (no response model declared) |
| GET | `/api/v1/intelligence/competitors/report` | Get Unified Competitive Report | `DristikCompetitiveReport` |
| GET | `/api/v1/intelligence/competitors/suggestions` | Get Competitor Suggestions | JSON (no response model declared) |
| GET | `/api/v1/intelligence/geo-benchmark` | Run Live Geo Benchmark | `GeoBenchmarkReport` |
| GET | `/api/v1/intelligence/lead-gen` | Get Commercial Opportunities | array of `CommercialOpportunity` |
| GET | `/api/v1/intelligence/search-console` | Get Search Console Attribution | `SearchConsoleAttributionReport` |

### Streaming (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/analyses/{analysis_id}/stream` | Stream Analysis Progress | JSON (no response model declared) |

### System (14)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/api/v1/system/maintenance/cleanup` | Cleanup | JSON (no response model declared) |
| POST | `/api/v1/system/maintenance/expire-sessions` | Expire Sessions | JSON (no response model declared) |
| GET | `/api/v1/system/organizations` | Organizations | JSON (no response model declared) |
| DELETE | `/api/v1/system/organizations/{org_id}` | Delete Organization | JSON (no response model declared) |
| GET | `/api/v1/system/organizations/{org_id}` | Organization | JSON (no response model declared) |
| PATCH | `/api/v1/system/organizations/{org_id}/active` | Set Active | JSON (no response model declared) |
| PATCH | `/api/v1/system/organizations/{org_id}/plan` | Set Plan | JSON (no response model declared) |
| GET | `/api/v1/system/overview` | Overview | JSON (no response model declared) |
| GET | `/api/v1/system/plans` | Plans | JSON (no response model declared) |
| GET | `/api/v1/system/scheduler/status` | Scheduler Status | JSON (no response model declared) |
| POST | `/api/v1/system/scheduler/trigger` | Trigger Scheduler Tick | JSON (no response model declared) |
| POST | `/api/v1/system/users/{user_id}/deactivate` | Deactivate User | JSON (no response model declared) |
| POST | `/api/v1/system/users/{user_id}/password` | Set User Password | JSON (no response model declared) |
| POST | `/api/v1/system/users/{user_id}/restore` | Restore User | JSON (no response model declared) |

### Universal AI Connect (64)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/ai-connections` | List Ai Connections | JSON (no response model declared) |
| POST | `/ai-connections` | Create Ai Connection | JSON (no response model declared) |
| DELETE | `/ai-connections/cleanup-revoked` | Cleanup Revoked Connections | JSON (no response model declared) |
| POST | `/ai-connections/validate` | Validate Ai Connection | JSON (no response model declared) |
| DELETE | `/ai-connections/{connection_id}` | Delete Ai Connection | JSON (no response model declared) |
| GET | `/ai-connections/{connection_id}/activity` | Get Ai Connection Activity | JSON (no response model declared) |
| POST | `/ai-connections/{connection_id}/revoke` | Revoke Ai Connection | JSON (no response model declared) |
| POST | `/ai-connections/{connection_id}/rotate` | Rotate Ai Connection | JSON (no response model declared) |
| POST | `/ai-connections/{connection_id}/test-message` | Test Ai Connection Message | JSON (no response model declared) |
| GET | `/api/v1/ai-connections` | List Ai Connections | JSON (no response model declared) |
| POST | `/api/v1/ai-connections` | Create Ai Connection | JSON (no response model declared) |
| DELETE | `/api/v1/ai-connections/cleanup-revoked` | Cleanup Revoked Connections | JSON (no response model declared) |
| POST | `/api/v1/ai-connections/validate` | Validate Ai Connection | JSON (no response model declared) |
| DELETE | `/api/v1/ai-connections/{connection_id}` | Delete Ai Connection | JSON (no response model declared) |
| GET | `/api/v1/ai-connections/{connection_id}/activity` | Get Ai Connection Activity | JSON (no response model declared) |
| POST | `/api/v1/ai-connections/{connection_id}/revoke` | Revoke Ai Connection | JSON (no response model declared) |
| POST | `/api/v1/ai-connections/{connection_id}/rotate` | Rotate Ai Connection | JSON (no response model declared) |
| POST | `/api/v1/ai-connections/{connection_id}/test-message` | Test Ai Connection Message | JSON (no response model declared) |
| GET | `/api/v1/capabilities` | List Capabilities | JSON (no response model declared) |
| GET | `/api/v1/connect/ai-connections` | List Ai Connections | JSON (no response model declared) |
| POST | `/api/v1/connect/ai-connections` | Create Ai Connection | JSON (no response model declared) |
| DELETE | `/api/v1/connect/ai-connections/cleanup-revoked` | Cleanup Revoked Connections | JSON (no response model declared) |
| POST | `/api/v1/connect/ai-connections/validate` | Validate Ai Connection | JSON (no response model declared) |
| DELETE | `/api/v1/connect/ai-connections/{connection_id}` | Delete Ai Connection | JSON (no response model declared) |
| GET | `/api/v1/connect/ai-connections/{connection_id}/activity` | Get Ai Connection Activity | JSON (no response model declared) |
| POST | `/api/v1/connect/ai-connections/{connection_id}/revoke` | Revoke Ai Connection | JSON (no response model declared) |
| POST | `/api/v1/connect/ai-connections/{connection_id}/rotate` | Rotate Ai Connection | JSON (no response model declared) |
| POST | `/api/v1/connect/ai-connections/{connection_id}/test-message` | Test Ai Connection Message | JSON (no response model declared) |
| GET | `/api/v1/connect/artifacts/{artifact_id}` | Get Artifact | JSON (no response model declared) |
| GET | `/api/v1/connect/capabilities` | List Capabilities | JSON (no response model declared) |
| GET | `/api/v1/connect/connections` | List Connections | JSON (no response model declared) |
| POST | `/api/v1/connect/connections` | Create Connection | JSON (no response model declared) |
| GET | `/api/v1/connect/tasks` | List Tasks | JSON (no response model declared) |
| POST | `/api/v1/connect/tasks` | Create Task | JSON (no response model declared) |
| GET | `/api/v1/connect/tasks/{task_id}` | Get Task | JSON (no response model declared) |
| POST | `/api/v1/connect/tasks/{task_id}/artifacts` | Upload Artifact | JSON (no response model declared) |
| POST | `/api/v1/connect/tasks/{task_id}/execute-audit` | Execute Task Audit | JSON (no response model declared) |
| POST | `/api/v1/connect/tasks/{task_id}/messages` | Send Message | JSON (no response model declared) |
| GET | `/api/v1/mcp` | Mcp Server Info | JSON (no response model declared) |
| POST | `/api/v1/mcp` | Mcp Json Rpc | JSON (no response model declared) |
| GET | `/api/v1/mcp/sse` | Mcp Sse | JSON (no response model declared) |
| GET | `/capabilities` | List Capabilities | JSON (no response model declared) |
| GET | `/connect/ai-connections` | List Ai Connections | JSON (no response model declared) |
| POST | `/connect/ai-connections` | Create Ai Connection | JSON (no response model declared) |
| DELETE | `/connect/ai-connections/cleanup-revoked` | Cleanup Revoked Connections | JSON (no response model declared) |
| POST | `/connect/ai-connections/validate` | Validate Ai Connection | JSON (no response model declared) |
| DELETE | `/connect/ai-connections/{connection_id}` | Delete Ai Connection | JSON (no response model declared) |
| GET | `/connect/ai-connections/{connection_id}/activity` | Get Ai Connection Activity | JSON (no response model declared) |
| POST | `/connect/ai-connections/{connection_id}/revoke` | Revoke Ai Connection | JSON (no response model declared) |
| POST | `/connect/ai-connections/{connection_id}/rotate` | Rotate Ai Connection | JSON (no response model declared) |
| POST | `/connect/ai-connections/{connection_id}/test-message` | Test Ai Connection Message | JSON (no response model declared) |
| GET | `/connect/artifacts/{artifact_id}` | Get Artifact | JSON (no response model declared) |
| GET | `/connect/capabilities` | List Capabilities | JSON (no response model declared) |
| GET | `/connect/connections` | List Connections | JSON (no response model declared) |
| POST | `/connect/connections` | Create Connection | JSON (no response model declared) |
| GET | `/connect/tasks` | List Tasks | JSON (no response model declared) |
| POST | `/connect/tasks` | Create Task | JSON (no response model declared) |
| GET | `/connect/tasks/{task_id}` | Get Task | JSON (no response model declared) |
| POST | `/connect/tasks/{task_id}/artifacts` | Upload Artifact | JSON (no response model declared) |
| POST | `/connect/tasks/{task_id}/execute-audit` | Execute Task Audit | JSON (no response model declared) |
| POST | `/connect/tasks/{task_id}/messages` | Send Message | JSON (no response model declared) |
| GET | `/mcp` | Mcp Server Info | JSON (no response model declared) |
| POST | `/mcp` | Mcp Json Rpc | JSON (no response model declared) |
| GET | `/mcp/sse` | Mcp Sse | JSON (no response model declared) |

### Universal AI Connect Providers (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/connect/providers` | List Providers | JSON (no response model declared) |
| POST | `/api/v1/connect/providers` | Create Provider | JSON (no response model declared) |
| POST | `/api/v1/connect/providers/{provider_id}/invoke` | Invoke Provider | JSON (no response model declared) |

### Visitor Behaviour & Heatmaps (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/analyses/{analysis_id}/behavior` | Get Behavior | object (map) |
| GET | `/api/v1/analyses/{analysis_id}/behavior/heatmap` | Get Heatmap | JSON (no response model declared) |
| POST | `/api/v1/analyses/{analysis_id}/behavior/refresh` | Refresh Behavior | object (map) |

### Visual Intelligence & Events (6)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/analyses/{analysis_id}/events` | List Execution Events | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/pages/render` | Render Audited Page Iframe | text/html |
| GET | `/api/v1/analyses/{analysis_id}/visuals` | Get Visual Capture Index | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/visuals/{page_hash}` | Get Page Visual Captures | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/visuals/{page_hash}/{capture_id}` | Get Visual Capture Manifest | JSON (no response model declared) |
| GET | `/api/v1/analyses/{analysis_id}/visuals/{page_hash}/{capture_id}/assets/{asset_path}` | Get Visual Asset | JSON (no response model declared) |

### Workflows (29)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/api/v1/projects/{project_id}/workflows` | List Workflows | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/workflows` | Create | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/workflows-approvals` | Approvals | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/workflows-approvals/{approval_id}` | Decide | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/workflows-artifacts/{artifact_id}` | Artifact | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/workflows-audit` | Audit | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/workflows-costs` | Costs | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/workflows-events` | List Events | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/workflows-events/detect` | Detect | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/workflows-events/test` | Test Event | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/workflows-inbox` | Inbox | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/workflows-runs` | List Runs | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/workflows-runs/{run_id}` | Run Detail | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/workflows-runs/{run_id}/{action}` | Control | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/workflows/meta` | Meta | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/workflows/templates` | List Templates | JSON (no response model declared) |
| DELETE | `/api/v1/projects/{project_id}/workflows/templates/{template_id}` | Delete Template | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/workflows/validate` | Validate Graph | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/workflows/{workflow_id}` | Get Workflow | JSON (no response model declared) |
| PUT | `/api/v1/projects/{project_id}/workflows/{workflow_id}` | Save | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/workflows/{workflow_id}/audit` | Workflow Audit | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/workflows/{workflow_id}/publish` | Publish | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/workflows/{workflow_id}/runs` | Start Run | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/workflows/{workflow_id}/save-as-template` | Save As Template | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/workflows/{workflow_id}/signing-secret` | Signing Secret | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/workflows/{workflow_id}/status` | Set Status | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/workflows/{workflow_id}/validate` | Check | JSON (no response model declared) |
| GET | `/api/v1/projects/{project_id}/workflows/{workflow_id}/versions/{version}` | Version | JSON (no response model declared) |
| POST | `/api/v1/projects/{project_id}/workflows/{workflow_id}/versions/{version}/restore` | Restore | JSON (no response model declared) |
