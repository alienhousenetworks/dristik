# Backend API endpoints and the frontend

Every backend API operation, what it returns, and which frontend code calls it. Endpoints that exist on the backend but no screen calls are listed too, so gaps are visible.

Generated on 2026-12-16 from the running FastAPI app's route table and OpenAPI schema, matched against every API call in `frontend/src` (tests excluded). Paths below are relative to `/api/v1` unless they start with `/` outside it (root routes such as `/health`).

## Summary

| | Operations | Share |
|---|---:|---:|
| Called by a frontend screen | 720 | 58% |
| Reachable only through the generic **More capabilities** explorer (`/explore`), no dedicated screen | 351 | 28% |
| **Not reachable from the frontend at all** | 90 | 7% |
| Not meant for the UI (webhooks, OAuth callbacks, public/SDK ingestion, MCP, health, docs) | 68 | 5% |
| **Total distinct operations** | **1229** | |

- The backend also registers **1207 legacy aliases** under `/api/...` (no version). Each is a hidden copy of an `/api/v1/...` route and is not listed again here. The frontend only uses `/api/v1` (`frontend/src/api/client.ts`).
- 32 more operations are root-level copies (`/connect/...`, `/ai-connections/...`, `/mcp`, `/capabilities`) of `/api/v1` routes, mounted for external AI clients. They are merged into one row each.
- 918 API call references were found in the frontend (helper calls counted once per path they build). Every one of them resolves to a real backend route and method; **no frontend call points at a missing endpoint**.
- "Output" is the success response declared in the OpenAPI schema. Where it says *no response model declared*, the route returns a plain dict; the "Frontend expects" column then shows the TypeScript type the screen reads it as.
- How matching works: path templates (`${projectId}`) are treated as parameters, shared helpers such as `useS(pid, '/overview')` are expanded to their full path, and the HTTP method must match. Page links (`<Link to="/audits/new">`) are not counted as calls.
- Limit: a URL the backend hands back inside a response (for example `extras.executive_deck_pptx` in the Five Books panel) is followed by the browser but cannot be seen in the frontend code, so such download routes may show as unused when a screen does link to them.

## Biggest gaps

Backend work that exists but has no way in from the product today, grouped by what a user would miss:

| Gap | Endpoints with no frontend caller |
|---|---|
| Managing AI client connections (Universal AI Connect: create, validate, rotate, revoke, test, activity; Connect tasks, artifacts, providers, chat) | `/ai-connections/*`, `/connect/*`, `/connect/chat`, `/capabilities` |
| Whole-site crawl results: the Deep Crawls tab starts and lists crawls but never shows the site-wide findings or what changed between crawls | `GET /deep-crawls/{job_id}/findings`, `GET /deep-crawls/{job_id}/changes` |
| Create or edit actions behind list-only screens | `POST /cro/audits`, `POST /radar/subscriptions`, `POST`/`DELETE /intelligence/keywords`, `POST /workspaces`, `POST /geo/monitoring/schedules`, `PATCH .../journeys/conversations/{cid}`, `PATCH .../gbp/changes/{change_id}`, `POST /continuous-intelligence/profiles` |
| Exports and downloads | `/reports/{id}/export/urls.csv`, `.../remediation-tracker.csv`, `.../geo-remediation-tracker.csv`, `/analyses/{id}/whatsapp-summary`, `/cro/reports/{id}/download`, `/geo/reports/{id}/download`, `/projects/{id}/readiness/queue/export.csv`, `/connectors/wordpress/download-plugin` |
| Live progress streams other than the main audit stream | `/seo/audits/{id}/events`, `/seo/orchestrator/audits/{id}/events`, `/seo/audits/{id}/progress`, `/geo/audits/{id}/progress` |
| Privacy requests (GDPR/CCPA subject export and delete) | `GET /enterprise/privacy/dsar/{subject_id}/export`, `DELETE /enterprise/privacy/dsar/{subject_id}` |
| Older integration endpoints that newer screens replaced | `/integrations/gsc/*`, `/integrations/ga4/*`, `/integrations/status`, `/integrations/keywords`, `/integrations/backlinks`, `/integrations/crux/{domain}`, `/integrations/telemetry/{domain}` |

The full lists are below, area by area.

## Coverage by area

| Area | Total | Used by a screen | Explorer only | Not in frontend | External/machine |
|---|---:|---:|---:|---:|---:|
| Universal AI Connect | 32 | 0 | 0 | 29 | 3 |
| First-Party Analytics & External Connectors | 9 | 0 | 0 | 9 | 0 |
| Executive Reports | 24 | 14 | 6 | 4 | 0 |
| enterprise-integrations | 55 | 36 | 12 | 4 | 3 |
| Agent Pages Edge | 3 | 0 | 0 | 3 | 0 |
| CRO Enterprise Intelligence | 61 | 32 | 26 | 3 | 0 |
| GEO Enterprise Intelligence | 53 | 18 | 32 | 3 | 0 |
| Projects | 113 | 97 | 13 | 3 | 0 |
| Universal AI Connect Providers | 3 | 0 | 0 | 3 | 0 |
| Deep Crawls | 5 | 0 | 3 | 2 | 0 |
| Enterprise Intelligence | 16 | 2 | 10 | 2 | 2 |
| Integration Hub | 18 | 16 | 0 | 2 | 0 |
| Keyword Intelligence & SERP Tracking | 8 | 2 | 4 | 2 | 0 |
| SEO Unified API | 23 | 6 | 15 | 2 | 0 |
| AI Crawler Telemetry Ingestion | 3 | 0 | 0 | 1 | 2 |
| AI Files Serve | 1 | 0 | 0 | 1 | 0 |
| AI Readiness | 29 | 24 | 4 | 1 | 0 |
| AI Visibility: Sources | 23 | 20 | 2 | 1 | 0 |
| Agent Discovery | 2 | 0 | 0 | 1 | 1 |
| Analyses | 48 | 16 | 31 | 1 | 0 |
| BI Explorer | 29 | 28 | 0 | 1 | 0 |
| Continuous Website Intelligence | 8 | 3 | 4 | 1 | 0 |
| Conversation Explorer & Query Fanout | 19 | 18 | 0 | 1 | 0 |
| Dristik Connect Chat | 1 | 0 | 0 | 1 | 0 |
| Enterprise Audit Contract | 13 | 10 | 2 | 1 | 0 |
| Enterprise Workspaces | 6 | 1 | 4 | 1 | 0 |
| Payments & Pricing | 10 | 3 | 5 | 1 | 1 |
| Platform Connectors | 28 | 0 | 12 | 1 | 15 |
| Radar & Monthly Pulse | 5 | 2 | 2 | 1 | 0 |
| Root | 1 | 0 | 0 | 1 | 0 |
| SEO Orchestrator | 7 | 1 | 5 | 1 | 0 |
| Visual Intelligence & Events | 5 | 3 | 1 | 1 | 0 |
| analytics | 5 | 0 | 0 | 1 | 4 |
| .Well Known | 1 | 0 | 0 | 0 | 1 |
| AEO Intelligence | 3 | 3 | 0 | 0 | 0 |
| AI Connection Onboarding | 6 | 0 | 6 | 0 | 0 |
| AI Crawler Telemetry | 25 | 24 | 1 | 0 | 0 |
| AI Files | 24 | 23 | 1 | 0 | 0 |
| AI Shopping | 37 | 33 | 4 | 0 | 0 |
| AI Visibility | 23 | 22 | 1 | 0 | 0 |
| AI Visibility: Geography | 11 | 10 | 1 | 0 | 0 |
| AI Visibility: Perception | 13 | 13 | 0 | 0 | 0 |
| Agency Pitch Workspaces | 23 | 22 | 0 | 0 | 1 |
| Agency White-Labeling | 3 | 3 | 0 | 0 | 0 |
| Agent Pages | 36 | 35 | 1 | 0 | 0 |
| Audit Copilot | 1 | 1 | 0 | 0 | 0 |
| Auth | 14 | 11 | 2 | 0 | 1 |
| Brand Knowledge Vault | 33 | 30 | 3 | 0 | 0 |
| CRO Experimentation | 6 | 4 | 2 | 0 | 0 |
| Commercial product | 10 | 0 | 10 | 0 | 0 |
| Contact | 2 | 0 | 2 | 0 | 0 |
| Content & AEO Production Studio | 11 | 8 | 3 | 0 | 0 |
| Developer Sync Engine | 3 | 0 | 3 | 0 | 0 |
| Docs | 1 | 0 | 0 | 0 | 1 |
| Enterprise API Keys | 3 | 0 | 3 | 0 | 0 |
| Enterprise Audit Logs | 1 | 1 | 0 | 0 | 0 |
| External Authority | 21 | 1 | 17 | 0 | 3 |
| GEO Content Studio | 42 | 38 | 4 | 0 | 0 |
| GEO KPI Analytics | 1 | 0 | 1 | 0 | 0 |
| GEO/AEO Pipeline | 25 | 0 | 24 | 0 | 1 |
| Health | 2 | 0 | 0 | 0 | 2 |
| Integrations | 1 | 0 | 0 | 0 | 1 |
| Live AI Citations | 3 | 0 | 3 | 0 | 0 |
| Managed Agency Fulfillment Desk | 5 | 4 | 1 | 0 | 0 |
| Module Reports | 2 | 1 | 1 | 0 | 0 |
| Off-Page Authority & AI Citation Campaigns | 6 | 5 | 1 | 0 | 0 |
| Openapi | 2 | 0 | 0 | 0 | 2 |
| Openapi.Json | 2 | 1 | 0 | 0 | 1 |
| Organizations | 5 | 1 | 4 | 0 | 0 |
| Outcome Tracking | 5 | 1 | 4 | 0 | 0 |
| Platform Meta & Governance | 1 | 1 | 0 | 0 | 0 |
| Progressive Reports | 4 | 2 | 2 | 0 | 0 |
| Public Grader | 5 | 2 | 0 | 0 | 3 |
| Real Performance Data | 4 | 0 | 4 | 0 | 0 |
| Recurring Audits | 3 | 3 | 0 | 0 | 0 |
| Redoc | 1 | 0 | 0 | 0 | 1 |
| Remediation & Universal Patches | 20 | 16 | 4 | 0 | 0 |
| SAML SSO | 8 | 5 | 0 | 0 | 3 |
| SCIM 2.0 provisioning | 16 | 3 | 0 | 0 | 13 |
| SEO & AI Search Tools | 6 | 5 | 1 | 0 | 0 |
| SEO Connectors | 4 | 1 | 3 | 0 | 0 |
| Strategic Commercial Intelligence | 13 | 4 | 9 | 0 | 0 |
| Streaming | 1 | 1 | 0 | 0 | 0 |
| System | 14 | 1 | 13 | 0 | 0 |
| Visitor Behaviour & Heatmaps | 3 | 2 | 1 | 0 | 0 |
| Workflows | 29 | 13 | 16 | 0 | 0 |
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

#### AI Readiness (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/readiness/queue/export.csv` | Queue Csv | JSON (no response model declared) |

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

#### Analyses (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/analyses/{analysis_id}/whatsapp-summary` | Get Whatsapp Summary | JSON (no response model declared) |

#### BI Explorer (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/bi/reports/{report_id}` | Get Report | object (map) |

#### CRO Enterprise Intelligence (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/cro/artifacts/{content_hash}` | Get Lab Artifact | JSON (no response model declared) |
| POST | `/cro/audits` | Create Cro Audit | object (map) |
| GET | `/cro/reports/{report_id}/download` | Download Cro Report | JSON (no response model declared) |

#### Continuous Website Intelligence (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/continuous-intelligence/profiles` | Save Profile | JSON (no response model declared) |

#### Conversation Explorer & Query Fanout (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| PATCH | `/projects/{project_id}/journeys/conversations/{cid}` | Edit Conversation | object (map) |

#### Deep Crawls (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/deep-crawls/{job_id}/changes` | Deep Crawl Changes | JSON (no response model declared) |
| GET | `/deep-crawls/{job_id}/findings` | Deep Crawl Findings | JSON (no response model declared) |

#### Dristik Connect Chat (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/connect/chat` | Chat With Connect | JSON (no response model declared) |

#### Enterprise Audit Contract (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/audits/{analysis_id}` | Get Canonical Audit Record | object (map) |

#### Enterprise Intelligence (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| DELETE | `/enterprise/privacy/dsar/{subject_id}` | Dsar Delete | object (map) |
| GET | `/enterprise/privacy/dsar/{subject_id}/export` | Dsar Export | object (map) |

#### Enterprise Workspaces (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/workspaces` | Create Workspace | JSON (no response model declared) |

#### Executive Reports (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/reports/{analysis_id}/deck.pptx` | Get Presentation Deck Pptx | JSON (no response model declared) |
| GET | `/reports/{analysis_id}/export/geo-remediation-tracker.csv` | Export Geo Remediation Tracker Csv | JSON (no response model declared) |
| GET | `/reports/{analysis_id}/export/remediation-tracker.csv` | Export Remediation Tracker Csv | JSON (no response model declared) |
| GET | `/reports/{analysis_id}/export/urls.csv` | Export Urls Csv | JSON (no response model declared) |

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

#### GEO Enterprise Intelligence (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/geo/audits/{audit_id}/progress` | Stream Geo Progress | JSON (no response model declared) |
| POST | `/geo/monitoring/schedules` | Create Monitoring Schedule | object (map) |
| GET | `/geo/reports/{report_id}/download` | Download Geo Report | JSON (no response model declared) |

#### Integration Hub (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/integrations/connections/{integration_id}` | Get Connection | object (map) |
| GET | `/integrations/usage/budgets` | Get Budgets | object (map) |

#### Keyword Intelligence & SERP Tracking (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/intelligence/keywords` | Add Tracked Keyword | `TrackedKeyword` {keyword_id, project_id, domain, keyword, target_url, intent, search_volume, cpc_usd, competition, keyword_difficulty, +11 more} |
| DELETE | `/intelligence/keywords/{keyword_id}` | Remove Tracked Keyword | object (map) |

#### Payments & Pricing (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/payments/quote` | Get Audit Quote | JSON (no response model declared) |

#### Platform Connectors (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/connectors/wordpress/download-plugin` | Download Wp Bridge Plugin | JSON (no response model declared) |

#### Projects (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/projects/{project_id}/ai-crawlers/logs` | Upload Crawler Log | object (map) |
| PATCH | `/projects/{project_id}/gbp/changes/{change_id}` | Gbp Change Edit | object (map) |
| GET | `/projects/{project_id}/layout` | Get Layout | object (map) |

#### Radar & Monthly Pulse (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/radar/subscriptions` | Create Subscription | `RadarSubscription` {subscription_id, org_id, target_url, domain, plan_id, status, frequency, saved_prompts, created_at, last_run_at, +5 more} |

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

#### Universal AI Connect (29)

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

#### AI Connection Onboarding (6)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/connect/ai-onboarding/handshake/{connection_id}` | Pair Ai Connection | JSON (no response model declared) |
| POST | `/connect/ai-onboarding/kit` | Create Onboarding Kit | JSON (no response model declared) |
| POST | `/connect/ai-onboarding/prompt` | Onboarding Prompt | JSON (no response model declared) |
| POST | `/connect/ai-onboarding/response` | Submit Ai Response | JSON (no response model declared) |
| GET | `/connect/ai-onboarding/submissions` | List Submissions | JSON (no response model declared) |
| GET | `/connect/ai-onboarding/submissions/{submission_id}` | Get Submission | JSON (no response model declared) |

#### AI Crawler Telemetry (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/crawler-telemetry/batches/{batch_id}` | Get Batch | object (map) |

#### AI Files (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/ai-files/releases/{release_id}/files/{name}` | Download | JSON (no response model declared) |

#### AI Readiness (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/readiness/citation/assessments` | List Assessments | list of object (map) |
| GET | `/projects/{project_id}/readiness/citation/cited` | Cited | object (map) |
| GET | `/projects/{project_id}/readiness/grades/{grade_id}/source` | Grade Source | JSON (no response model declared) |
| GET | `/projects/{project_id}/readiness/queue/{rec_id}` | Get Rec | object (map) |

#### AI Shopping (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/shopping/catalog/duplicates` | List Duplicates | object (map) |
| GET | `/projects/{project_id}/shopping/catalog/products/{product_key}` | Product Detail | object (map) |
| PATCH | `/projects/{project_id}/shopping/catalog/sources/{source_id}` | Patch Source | object (map) |
| GET | `/projects/{project_id}/shopping/runs` | List Runs | object (map) |

#### AI Visibility (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/ai-visibility/settings` | Get Settings | object (map) |

#### AI Visibility: Geography (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/ai-visibility/geo/registry` | Registry | object (map) |

#### AI Visibility: Sources (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/ai-visibility/opportunities/{opportunity_id}` | Opportunity | object (map) |
| GET | `/projects/{project_id}/ai-visibility/sources/editorial-opportunities` | Editorial | object (map) |

#### Agent Pages (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/agent-pages/versions/{version_id}/preview` | Preview | JSON (no response model declared) |

#### Analyses (31)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/analyses/calibration` | Get Agent Calibration | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/adjudication` | Get Adjudication Queue | JSON (no response model declared) |
| POST | `/analyses/{analysis_id}/adjudication` | Post Adjudication | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/checkpoints` | Get Analysis Checkpoints | JSON (no response model declared) |
| POST | `/analyses/{analysis_id}/competitor-bakeoff` | Run Competitor Bakeoff | `CompetitorBakeoffResult` {competitor_domain, status, message, evaluations, target_wins, competitor_wins, ties, executive_takeaway} |
| POST | `/analyses/{analysis_id}/dynamic-sandbox` | Generate Audit Dynamic Sandbox | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/evidence` | Get Analysis Evidence | JSON (no response model declared) |
| POST | `/analyses/{analysis_id}/findings/{finding_id}/assign` | Assign Analysis Finding | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/findings/{finding_id}/retest-history` | Get Analysis Finding Retest History | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/intent-graph` | Get Analysis Intent Graph | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/ki-graph` | Get Ki Graph | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/manifest` | Get Analysis Manifest | JSON (no response model declared) |
| POST | `/analyses/{analysis_id}/nodes/{node_id}/run` | Run Single Graph Node | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/patch-pack/files` | Get Patch Pack Files | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/patch-pack/notion` | Get Patch Pack Notion | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/patch-pack/zip` | Download Patch Pack Zip | JSON (no response model declared) |
| POST | `/analyses/{analysis_id}/pillars/{pillar_key}/run` | Run Pipeline Pillar Endpoint | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/publication-gate` | Get Publication Gate | JSON (no response model declared) |
| POST | `/analyses/{analysis_id}/publication-override` | Record Publication Override | JSON (no response model declared) |
| POST | `/analyses/{analysis_id}/re-query` | Run Patch Requery | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/remediation` | Get Analysis Remediation Plan | JSON (no response model declared) |
| POST | `/analyses/{analysis_id}/run-all` | Run Full Pipeline Again | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/run-all/quote` | Get Full Rerun Quote | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/score-diff` | Get Score Diff | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/score-explanation` | Get Score Explanation | JSON (no response model declared) |
| POST | `/analyses/{analysis_id}/sections/{section_id}/run` | Run Pipeline Section Endpoint | JSON (no response model declared) |
| POST | `/analyses/{analysis_id}/simulate-ai-search` | Simulate Ai Search | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/snapshots/{snapshot_id}` | Get Analysis Snapshot | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/timeline` | Get Analysis Timeline | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/twin` | Get Analysis Digital Twin | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/visual_intelligence` | Get Visual Intelligence | JSON (no response model declared) |

#### Auth (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/auth/delete-account` | Delete Account | JSON (no response model declared) |
| POST | `/auth/refresh` | Refresh Session | JSON (no response model declared) |

#### Brand Knowledge Vault (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/projects/{project_id}/brand-vault/check-text` | Check Text | object (map) |
| PATCH | `/projects/{project_id}/brand-vault/claims/{claim_id}` | Edit Claim | object (map) |
| GET | `/projects/{project_id}/brand-vault/knowledge` | Get Knowledge | object (map) |

#### CRO Enterprise Intelligence (26)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/cro/analytics/attribution` | Get Cro Attribution | object (map) |
| GET | `/cro/analytics/segments` | Get Cro Segments | object (map) |
| POST | `/cro/browser-tests/create` | Create Browser Test | object (map) |
| GET | `/cro/browser-tests/{test_id}` | Get Browser Test Results | object (map) |
| GET | `/cro/browser-tests/{test_id}/results` | Get Browser Test Results | object (map) |
| POST | `/cro/business-profiles/create` | Create Business Profile | object (map) |
| GET | `/cro/business-profiles/{profile_id}` | Get Business Profile | object (map) |
| PUT | `/cro/business-profiles/{profile_id}/update` | Update Business Profile | object (map) |
| GET | `/cro/experiments/{experiment_id}/results` | Get Experiment Results | object (map) |
| POST | `/cro/goals/create` | Create Goal | object (map) |
| GET | `/cro/goals/{goal_id}` | Get Goal | object (map) |
| POST | `/cro/goals/{goal_id}/validate` | Validate Goal | object (map) |
| GET | `/cro/monitoring/alerts` | List Monitoring Alerts | object (map) |
| GET | `/cro/monitoring/history` | Get Monitoring History | object (map) |
| GET | `/cro/monitoring/schedules` | List Monitoring Schedules | object (map) |
| POST | `/cro/monitoring/schedules` | Create Monitoring Schedule | object (map) |
| GET | `/cro/remediation/packs` | List Remediation Packs | object (map) |
| GET | `/cro/remediation/tasks/{task_id}` | Get Remediation Task | object (map) |
| POST | `/cro/remediation/tasks/{task_id}/approve` | Approve Remediation Task | object (map) |
| POST | `/cro/remediation/tasks/{task_id}/deploy` | Deploy Remediation Task | object (map) |
| POST | `/cro/remediation/tasks/{task_id}/verify` | Verify Remediation Task | object (map) |
| POST | `/cro/reports/create` | Create Cro Report | object (map) |
| GET | `/cro/reports/{report_id}` | Get Cro Report | object (map) |
| GET | `/cro/test-authorizations` | List Test Authorizations | object (map) |
| POST | `/cro/test-authorizations` | Create Test Authorization | object (map) |
| DELETE | `/cro/test-authorizations/{authorization_id}` | Revoke Test Authorization | object (map) |

#### CRO Experimentation (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/cro-experiments/{exp_id}/evaluate` | Evaluate Cro Experiment | JSON (no response model declared) |
| POST | `/cro-experiments/{exp_id}/launch` | Launch Cro Experiment | JSON (no response model declared) |

#### Commercial product (10)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/commercial/economics/margin` | Margin | JSON (no response model declared) |
| POST | `/commercial/economics/verified-remediations` | Count Verified | JSON (no response model declared) |
| GET | `/commercial/engines` | List Engine Capabilities | JSON (no response model declared) |
| POST | `/commercial/integrity/seal` | Seal Evidence | JSON (no response model declared) |
| POST | `/commercial/integrity/verify` | Verify Evidence | JSON (no response model declared) |
| POST | `/commercial/measurement/assess` | Assess Visibility Sample | JSON (no response model declared) |
| POST | `/commercial/outcomes/flywheel` | Validate Flywheel | JSON (no response model declared) |
| GET | `/commercial/plans/hypotheses` | Plan Hypotheses | JSON (no response model declared) |
| POST | `/commercial/remediation/policy` | Remediation Policy | JSON (no response model declared) |
| POST | `/commercial/workflow` | Project Workflow | JSON (no response model declared) |

#### Contact (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/contact` | List Contacts | JSON (no response model declared) |
| POST | `/contact` | Submit Contact | JSON (no response model declared) |

#### Content & AEO Production Studio (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| PATCH | `/content-studio/items/{item_id}/schedule` | Update Item Schedule | JSON (no response model declared) |
| POST | `/content-studio/{analysis_id}/from-aeo-question` | Handoff Aeo Question To Studio | JSON (no response model declared) |
| POST | `/content-studio/{analysis_id}/items` | Create Content Item | JSON (no response model declared) |

#### Continuous Website Intelligence (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/continuous-intelligence/entitlement` | Get Entitlement | JSON (no response model declared) |
| GET | `/continuous-intelligence/profiles/{profile_id}` | Get Profile | JSON (no response model declared) |
| PATCH | `/continuous-intelligence/profiles/{profile_id}/schedule` | Set Schedule | JSON (no response model declared) |
| GET | `/continuous-intelligence/runs/{run_id}` | Get Run | JSON (no response model declared) |

#### Deep Crawls (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/deep-crawls` | Create Deep Crawl | JSON (no response model declared) |
| GET | `/deep-crawls/{job_id}` | Get Deep Crawl | JSON (no response model declared) |
| POST | `/deep-crawls/{job_id}/cancel` | Cancel Deep Crawl | JSON (no response model declared) |

#### Developer Sync Engine (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/remediation/github/create-pr` | Create Github Pr Endpoint | JSON (no response model declared) |
| POST | `/remediation/jira/create-issue` | Create Jira Issue Endpoint | JSON (no response model declared) |
| POST | `/remediation/linear/create-issue` | Create Linear Issue Endpoint | JSON (no response model declared) |

#### Enterprise API Keys (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/auth/api-keys` | Api List Keys | JSON (no response model declared) |
| POST | `/auth/api-keys` | Api Create Key | JSON (no response model declared) |
| DELETE | `/auth/api-keys/{key_id}` | Api Revoke Key | JSON (no response model declared) |

#### Enterprise Audit Contract (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/audits/{analysis_id}/evidence` | Get Audit Evidence Manifest | object (map) |
| GET | `/audits/{analysis_id}/findings` | Get Audit Canonical Findings | object (map) |

#### Enterprise Intelligence (10)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/enterprise/ai-referrals/{domain}` | Get Ai Referrals | object (map) |
| GET | `/enterprise/attribution/{domain}` | Get Conversion Attribution | object (map) |
| POST | `/enterprise/backlinks/{backlink_id}/disavow-review` | Review Backlink Disavow | object (map) |
| POST | `/enterprise/experiments/{experiment_id}/authorize-rollout` | Authorize Experiment Rollout | object (map) |
| GET | `/enterprise/history/compare` | Compare Historical Runs | object (map) |
| GET | `/enterprise/ops/connectors-health` | Ops Connectors Health | object (map) |
| POST | `/enterprise/ops/dlq/{dlq_id}/replay` | Ops Dlq Replay | object (map) |
| GET | `/enterprise/ops/metrics` | Ops Metrics | JSON (no response model declared) |
| GET | `/enterprise/readiness-34` | Get Readiness 34 | object (map) |
| POST | `/enterprise/reconciliation/evaluate` | Evaluate Reconciliation | object (map) |

#### Enterprise Workspaces (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/workspaces/{workspace_id}/domains` | List Domains | JSON (no response model declared) |
| POST | `/workspaces/{workspace_id}/domains` | Add Domain | JSON (no response model declared) |
| GET | `/workspaces/{workspace_id}/domains/{domain_id}/diff` | Get Domain Regression Diff | JSON (no response model declared) |
| GET | `/workspaces/{workspace_id}/domains/{domain_id}/history` | Get Domain History | JSON (no response model declared) |

#### Executive Reports (6)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/reports/{analysis_id}/deck-manifest` | Get Presentation Deck Manifest | JSON (no response model declared) |
| GET | `/reports/{analysis_id}/deliverables` | Get Audit Deliverables | JSON (no response model declared) |
| GET | `/reports/{analysis_id}/executive-deck` | Get Executive Deck | JSON (no response model declared) |
| GET | `/reports/{analysis_id}/sections/{section_key}/pdf` | Get Section Pdf Report | JSON (no response model declared) |
| GET | `/reports/{analysis_id}/sections/{section_key}/pptx` | Get Section Pptx Deck | JSON (no response model declared) |
| GET | `/reports/{analysis_id}/seo/enterprise` | Get Enterprise Seo Assessment | JSON (no response model declared) |

#### External Authority (17)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/external-authority/brand` | Get Brand | object (map) |
| PUT | `/external-authority/brand` | Save Brand | object (map) |
| GET | `/external-authority/competitors` | Get Competitors | object (map) |
| PUT | `/external-authority/competitors` | Save Competitors | object (map) |
| POST | `/external-authority/connect` | Connect Api Key | object (map) |
| GET | `/external-authority/coverage` | Coverage | object (map) |
| POST | `/external-authority/disconnect` | Disconnect | object (map) |
| GET | `/external-authority/findings` | Findings | object (map) |
| GET | `/external-authority/jobs` | Jobs | object (map) |
| GET | `/external-authority/jobs/{job_id}` | Job | object (map) |
| GET | `/external-authority/local-business` | Get Local | object (map) |
| PUT | `/external-authority/local-business` | Save Local | object (map) |
| GET | `/external-authority/properties` | Properties | object (map) |
| POST | `/external-authority/properties/select` | Select Property | object (map) |
| GET | `/external-authority/providers` | List Providers | object (map) |
| GET | `/external-authority/snapshots` | Snapshots | object (map) |
| POST | `/external-authority/sync` | Sync | object (map) |

#### GEO Content Studio (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/outreach/authorisation` | Get Authorisation | object (map) |
| GET | `/projects/{project_id}/outreach/prospects/{prospect_id}/history` | Prospect History | list of object (map) |
| GET | `/projects/{project_id}/studio/audit` | Studio Audit | list of object (map) |
| GET | `/projects/{project_id}/studio/dashboard` | Studio Dashboard | object (map) |

#### GEO Enterprise Intelligence (32)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/geo/audits/{audit_id}/cancel` | Cancel Geo Audit | object (map) |
| GET | `/geo/audits/{audit_id}/remediation` | Get Audit Remediation | object (map) |
| GET | `/geo/audits/{audit_id}/reports` | Get Audit Reports | object (map) |
| GET | `/geo/audits/{audit_id}/scores` | Get Audit Scores | object (map) |
| POST | `/geo/entities/approve` | Approve Brand Entity Fact | object (map) |
| GET | `/geo/experiments` | List Geo Experiments | object (map) |
| POST | `/geo/experiments/create` | Create Geo Experiment | object (map) |
| GET | `/geo/experiments/{experiment_id}` | Get Geo Experiment | object (map) |
| GET | `/geo/experiments/{experiment_id}/results` | Get Geo Experiment Results | object (map) |
| POST | `/geo/experiments/{experiment_id}/results` | Record Geo Experiment Results | object (map) |
| GET | `/geo/findings/{finding_id}` | Get Geo Finding | object (map) |
| GET | `/geo/findings/{finding_id}/tasks` | Get Finding Tasks | object (map) |
| GET | `/geo/platforms/available` | List Available Platforms | object (map) |
| GET | `/geo/platforms/capabilities` | Get Platform Capabilities | object (map) |
| GET | `/geo/platforms/connections` | Get Platform Connections | object (map) |
| POST | `/geo/platforms/connections` | Connect Platform Endpoint | object (map) |
| DELETE | `/geo/platforms/connections/{platform_id}` | Disconnect Platform Endpoint | object (map) |
| POST | `/geo/platforms/test` | Test Platform Connection | object (map) |
| POST | `/geo/prompts/approve` | Approve Prompt Endpoint | object (map) |
| POST | `/geo/prompts/generate` | Generate Prompts Endpoint | object (map) |
| POST | `/geo/prompts/run` | Run Prompt Test Lab | object (map) |
| POST | `/geo/prompts/validate` | Validate Prompt Endpoint | object (map) |
| GET | `/geo/prompts/versions` | List Prompt Versions | object (map) |
| GET | `/geo/remediation/packs` | List Remediation Packs | object (map) |
| GET | `/geo/remediation/tasks` | List Remediation Tasks | object (map) |
| GET | `/geo/remediation/tasks/{task_id}` | Get Remediation Task | object (map) |
| PATCH | `/geo/remediation/tasks/{task_id}` | Update Remediation Task | object (map) |
| POST | `/geo/remediation/tasks/{task_id}/approve` | Approve Remediation Task | object (map) |
| POST | `/geo/remediation/tasks/{task_id}/deploy` | Deploy Remediation Task | object (map) |
| POST | `/geo/remediation/tasks/{task_id}/verify` | Verify Remediation Task | object (map) |
| POST | `/geo/reports/generate` | Generate Geo Report | object (map) |
| GET | `/geo/reports/{report_id}` | Get Geo Report | object (map) |

#### GEO KPI Analytics (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/geo-analytics` | Get Geo Analytics | object (map) |

#### GEO/AEO Pipeline (24)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/geo-pipeline/access-diagnostics` | Access Diagnostics Endpoint | JSON (no response model declared) |
| POST | `/geo-pipeline/battlecards` | Generate Battlecards Endpoint | JSON (no response model declared) |
| POST | `/geo-pipeline/citation-gap` | Analyze Citation Gaps Endpoint | `CausalCitationGapReport` {target_domain, brand_name, status, competitors_analyzed, total_queries_evaluated, citation_gap_count, target_citation_rate_pct, competitor_cit… |
| POST | `/geo-pipeline/controlled-retrieval` | Controlled Retrieval Endpoint | `ControlledRetrievalReport` {query_text, source_url, total_chunks, qualifying_chunks_count, top_chunk_similarity, threshold_pass_rate_pct, average_chunk_similarity, meth… |
| POST | `/geo-pipeline/crawler-logs/analyze` | Analyze Crawler Logs Endpoint | `CrawlerLogAnalysis` {total_lines_parsed, total_ai_bot_hits, bot_breakdown, status_code_breakdown, blocked_bot_hits, top_crawled_paths, bot_health_score, recommendations} |
| POST | `/geo-pipeline/demand-mine` | Demand Mine Endpoint | JSON (no response model declared) |
| POST | `/geo-pipeline/detect-displacements` | Detect Displacements Endpoint | `DisplacementAnalysisResult` {target_domain, brand_name, total_queries_compared, net_displacement_score, displacements_suffered, conquests_achieved, critical_alerts, all… |
| POST | `/geo-pipeline/draft-lint` | Draft Lint Endpoint | JSON (no response model declared) |
| POST | `/geo-pipeline/fanout-cluster` | Generate Fanout Cluster Endpoint | `BenchmarkSuite` {suite_id, domain, brand_name, industry, total_queries, queries, matrix_grounding, matrix_confidence, total_fan_out_queries} |
| POST | `/geo-pipeline/manual-samples/import` | Manual Samples Import Endpoint | JSON (no response model declared) |
| POST | `/geo-pipeline/offpage-network` | Analyze Offpage Network Endpoint | `OffPageCitationReport` {target_domain, brand_name, total_external_citations, unique_authority_domains, third_party_coverage_score, top_authority_hubs, hub_type_distribu… |
| POST | `/geo-pipeline/persona-fanout` | Generate Persona Fanout Endpoint | JSON (no response model declared) |
| GET | `/geo-pipeline/rank-signal/catalog` | Rank Signal Catalog Endpoint | JSON (no response model declared) |
| POST | `/geo-pipeline/rank-signal/run` | Rank Signal Run Endpoint | JSON (no response model declared) |
| POST | `/geo-pipeline/remediation-pack` | Generate Remediation Pack Endpoint | `AeoRemediationPack` {brand_name, target_domain, total_evaluated, answer_block_patches, faq_schema_json_ld, faq_schema_question_count, content_required_advisories, inter… |
| POST | `/geo-pipeline/run` | Run Geo Pipeline Snapshot | `GeoSnapshotDetail` {snapshot_id, domain, brand_name, industry, timestamp, overall_score, delta_score, total_queries, engines_measured_count, engine_scores, +2 more} |
| POST | `/geo-pipeline/sentiment-audit` | Audit Sentiment Endpoint | `HallucinationAuditReport` {total_evaluated, clean_responses, hallucinated_responses, hallucination_rate_pct, detected_distortions, overall_sentiment_distribution, top_a… |
| POST | `/geo-pipeline/share-of-model` | Calculate Share Of Model Endpoint | `ShareOfModelMetric` {target_domain, brand_name, total_evaluated_queries, share_of_model_pct, funnel_weighted_som_pct, first_party_citation_share_pct, recommendation_ran… |
| GET | `/geo-pipeline/snapshots/{snapshot_id}` | Get Geo Snapshot Detail | `GeoSnapshotDetail` {snapshot_id, domain, brand_name, industry, timestamp, overall_score, delta_score, total_queries, engines_measured_count, engine_scores, +2 more} |
| POST | `/geo-pipeline/sro/analyze` | Analyze Sro Endpoint | JSON (no response model declared) |
| POST | `/geo-pipeline/sro/bulk` | Bulk Sro Endpoint | JSON (no response model declared) |
| GET | `/geo-pipeline/trends` | Get Geo Pipeline Trends | `GeoTrendResponse` {domain, current_score, latest_delta, total_snapshots, history, engine_trends, first_tracked, last_tracked, canonical_prompts} |
| POST | `/geo-pipeline/verification/declarative-check` | Declarative Check Endpoint | JSON (no response model declared) |
| POST | `/geo-pipeline/verify-attribution` | Verify Attribution Endpoint | `GeoAttributionReport` {target_domain, brand_name, pre_patch_run_id, post_patch_run_id, pre_mention_rate_pct, post_mention_rate_pct, mention_rate_delta_pct, pre_citation… |

#### Keyword Intelligence & SERP Tracking (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/intelligence/keywords/gap` | Evaluate Keyword Gap | `KeywordGapReport` {target_domain, competitor_domains, total_missing_keywords, total_weak_keywords, total_opportunity_traffic, opportunities, summary} |
| POST | `/intelligence/keywords/sync` | Sync Project Keywords | object (map) |
| GET | `/intelligence/keywords/{keyword_id}/competitors` | Get Keyword Competitors | list of object (map) |
| GET | `/intelligence/keywords/{keyword_id}/history` | Get Keyword History | list of `KeywordSerpSnapshot` |

#### Live AI Citations (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/intelligence/ai-citations/dynamic-sandbox-100` | Evaluate Dynamic Sandbox 100 | JSON (no response model declared) |
| GET | `/intelligence/ai-citations/live` | Get Live Citations Endpoint | JSON (no response model declared) |
| POST | `/intelligence/ai-citations/query-bank` | Evaluate Query Bank Endpoint | JSON (no response model declared) |

#### Managed Agency Fulfillment Desk (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/agency-desk/packets/{packet_id}/revoke` | Revoke Client Approval Packet | JSON (no response model declared) |

#### Module Reports (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/reports/modules` | List Module Reports | object (map) |

#### Off-Page Authority & AI Citation Campaigns (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/authority-growth/{analysis_id}/targets` | Create Authority Target | JSON (no response model declared) |

#### Organizations (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/orgs` | List Orgs | JSON (no response model declared) |
| POST | `/orgs/me/members` | Invite Member | JSON (no response model declared) |
| DELETE | `/orgs/me/members/{user_id}` | Remove Member | JSON (no response model declared) |
| PATCH | `/orgs/me/members/{user_id}` | Change Role | JSON (no response model declared) |

#### Outcome Tracking (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/outcomes/benchmark/table` | Get Benchmark Table | JSON (no response model declared) |
| GET | `/outcomes/due` | List Due Jobs | JSON (no response model declared) |
| POST | `/outcomes/run` | Run Outcome Check | JSON (no response model declared) |
| POST | `/outcomes/schedule` | Schedule Outcomes | JSON (no response model declared) |

#### Payments & Pricing (5)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/payments/config` | Get Payment Config | JSON (no response model declared) |
| POST | `/payments/credits/admin-grant` | Admin Grant Credits | JSON (no response model declared) |
| POST | `/payments/invoice` | Generate Gst Invoice | `GstInvoiceResponse` {invoice_number, invoice_date, sac_code, order_id, plan_name, target_url, base_amount_inr, is_inter_state, cgst_amount_inr, sgst_amount_inr, +5 more} |
| GET | `/payments/tiers` | Get Audit Tiers | JSON (no response model declared) |
| POST | `/payments/verify-payment` | Verify Payment | `VoucherResponse` {success, voucher_code, plan_id, plan_name, target_url, payment_id, timestamp, message, credits_added, new_credit_balance} |

#### Platform Connectors (12)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/connectors` | List Integrations | list of `Integration` |
| GET | `/connectors/audit-events` | Connector Audit Events | JSON (no response model declared) |
| POST | `/connectors/connect` | Connect Platform | `ConnectPlatformResponse` {success, integration, health, message} |
| GET | `/connectors/registry` | Connector Registry | JSON (no response model declared) |
| DELETE | `/connectors/{integration_id}` | Delete Integration | JSON (no response model declared) |
| POST | `/connectors/{integration_id}/actions` | Execute Connector Action | JSON (no response model declared) |
| PUT | `/connectors/{integration_id}/credentials` | Update Integration Credentials | JSON (no response model declared) |
| GET | `/connectors/{integration_id}/discover` | Discover Integration Structure | object (map) |
| POST | `/connectors/{integration_id}/reconnect` | Reconnect Integration | JSON (no response model declared) |
| POST | `/connectors/{integration_id}/refresh` | Refresh Integration Credentials | JSON (no response model declared) |
| GET | `/connectors/{integration_id}/resources/{resource}` | Read Connector Resource | JSON (no response model declared) |
| POST | `/connectors/{integration_id}/revoke` | Revoke Integration Credentials | JSON (no response model declared) |

#### Progressive Reports (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/analyses/{analysis_id}/phases/{phase_id}/subphases/{subphase_id}/json` | Get Subphase Contract Json | JSON (no response model declared) |
| GET | `/analyses/{analysis_id}/phases/{phase_id}/subphases/{subphase_id}/pdf` | Download Subphase Pdf | JSON (no response model declared) |

#### Projects (13)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/backlinks/anchors` | Backlink Anchors | object (map) |
| GET | `/projects/{project_id}/backlinks/history` | Backlink History | object (map) |
| POST | `/projects/{project_id}/backlinks/verify` | Backlink Verify | object (map) |
| GET | `/projects/{project_id}/keywords/strategies` | Project List Strategies | object (map) |
| POST | `/projects/{project_id}/keywords/strategies` | Project Save Strategy | object (map) |
| GET | `/projects/{project_id}/onboarding` | Project Onboarding | object (map) |
| GET | `/projects/{project_id}/warehouse/ads` | Warehouse Ads | object (map) |
| GET | `/projects/{project_id}/warehouse/keywords` | Warehouse Keywords | object (map) |
| POST | `/projects/{project_id}/warehouse/keywords/lookup` | Warehouse Keyword Lookup | object (map) |
| GET | `/projects/{project_id}/warehouse/link-intersect` | Warehouse Link Intersect | object (map) |
| GET | `/projects/{project_id}/warehouse/links` | Warehouse Links | object (map) |
| GET | `/projects/{project_id}/warehouse/rankings` | Warehouse Rankings | object (map) |
| GET | `/projects/{project_id}/warehouse/stats` | Warehouse Stats | object (map) |

#### Radar & Monthly Pulse (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/radar/subscriptions/{subscription_id}` | Get Subscription | `RadarSubscription` {subscription_id, org_id, target_url, domain, plan_id, status, frequency, saved_prompts, created_at, last_run_at, +5 more} |
| GET | `/radar/subscriptions/{subscription_id}/latest-diff` | Get Latest Diff | JSON (no response model declared) |

#### Real Performance Data (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/integrations/performance/crux` | Crux Endpoint | JSON (no response model declared) |
| GET | `/integrations/performance/google-search` | Google Search Endpoint | JSON (no response model declared) |
| POST | `/integrations/performance/pagespeed` | Pagespeed Endpoint | JSON (no response model declared) |
| GET | `/integrations/performance/status` | Performance Data Status | JSON (no response model declared) |

#### Remediation & Universal Patches (4)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/remediation/findings/{analysis_id}/{finding_id}/assign` | Assign Finding | JSON (no response model declared) |
| GET | `/remediation/findings/{analysis_id}/{finding_id}/retest-history` | Get Finding Retest History | JSON (no response model declared) |
| POST | `/remediation/roi-estimate` | Calculate Roi Estimate | `RoiEstimate` {is_available, status, message, monthly_visitors, avg_deal_size_inr, current_monthly_leads, current_annual_revenue_inr, projected_annual_revenue_inr, annua… |
| POST | `/remediation/verify-finding` | Verify Finding Remediation | `RemediationVerificationReport` {verification_id, finding_id, analysis_id, target_url, stage, status, before_state, after_state, checks, passed_checks_count, +13 more} |

#### SEO & AI Search Tools (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/tools/weekly-checkin` | Weekly Checkin | JSON (no response model declared) |

#### SEO Connectors (3)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/seo/connectors/{provider_id}` | Get Connector | `ConnectorStatus` {provider_id, label, category, status, credential_source, env_available, scopes_granted, scopes_required, daily_quota_limit, daily_quota_used, +4 more} |
| POST | `/seo/connectors/{provider_id}/connect` | Connect Connector | `ConnectorStatus` {provider_id, label, category, status, credential_source, env_available, scopes_granted, scopes_required, daily_quota_limit, daily_quota_used, +4 more} |
| POST | `/seo/connectors/{provider_id}/disconnect` | Disconnect Connector | object (map) |

#### SEO Orchestrator (5)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/seo/orchestrator/audits` | Start Seo Audit | object (map) |
| POST | `/seo/orchestrator/audits/{audit_id}/cancel` | Cancel Audit | object (map) |
| POST | `/seo/orchestrator/audits/{audit_id}/resume` | Resume Audit | object (map) |
| GET | `/seo/orchestrator/audits/{audit_id}/status` | Get Audit Status | `AuditStatusResponse` {audit_id, domain, mode, status, current_stage, completed_tasks, failed_tasks, total_tasks, elapsed_time_sec} |
| GET | `/seo/orchestrator/reports/{audit_id}/internal-link-graph` | Get Internal Link Graph | object (map) |

#### SEO Unified API (15)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/seo/audits` | Start Seo Audit | object (map) |
| GET | `/seo/audits/{audit_id}/agents` | Get Agent Execution Results | object (map) |
| GET | `/seo/audits/{audit_id}/evidence` | Get Audit Evidence | object (map) |
| POST | `/seo/audits/{audit_id}/monthly-report` | Generate Monthly Seo Report | object (map) |
| POST | `/seo/audits/{audit_id}/reports` | Generate Publication Report | object (map) |
| GET | `/seo/audits/{audit_id}/tasks` | Get Recommendations And Tasks | object (map) |
| POST | `/seo/content-brief/generate` | Generate Content Brief Endpoint | object (map) |
| POST | `/seo/drift/compare` | Compare Seo Drift Endpoint | object (map) |
| PATCH | `/seo/findings/{finding_id}` | Update Finding State | object (map) |
| POST | `/seo/findings/{finding_id}/tasks` | Create Remediation Task | object (map) |
| POST | `/seo/indexnow/submit` | Submit Indexnow Endpoint | object (map) |
| GET | `/seo/monthly-reports/{report_id}` | Get Monthly Seo Report | JSON (no response model declared) |
| GET | `/seo/reports/{report_id}` | Get Report Content | JSON (no response model declared) |
| PATCH | `/seo/tasks/{task_id}` | Update Remediation Task | object (map) |
| POST | `/seo/tasks/{task_id}/verify` | Run Task Verification | object (map) |

#### Strategic Commercial Intelligence (9)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/intelligence/ai-citations` | Get Real Ai Citations | `AiCitationTrackingDashboard` {target_domain, total_queries_tracked, overall_ai_citation_score, discovery_citation_rate, discovery_mention_rate, branded_mention_rate, br… |
| GET | `/intelligence/competitors` | Get Competitor Benchmark | `CompetitorBenchmarkMatrix` {target_domain, target_brand, market_niche, target_scale_score, target_scale_tier, target_motto, target_buyer_persona, status, message, compe… |
| POST | `/intelligence/competitors/benchmark` | Run Live Competitor Benchmark | `CompetitiveBenchmarkResult` {target_domain, competitor_1_domain, competitor_2_domain, peers, target_overall_rank, peer_average_score, target_vs_peer_avg_delta, competit… |
| POST | `/intelligence/competitors/reject` | Record Competitor Rejection | JSON (no response model declared) |
| GET | `/intelligence/competitors/report` | Get Unified Competitive Report | `DristikCompetitiveReport` {target_domain, target_brand, market_niche, competitors, dimension_scores, landscape_coordinates, gap_matrix, causal_explanations, evidence_ta… |
| GET | `/intelligence/competitors/suggestions` | Get Competitor Suggestions | JSON (no response model declared) |
| GET | `/intelligence/geo-benchmark` | Run Live Geo Benchmark | `GeoBenchmarkReport` {benchmark_id, target_domain, brand_name, locale, run_date, total_queries, engines_tested, engines_requested, engines_attempted, engines_configured,… |
| GET | `/intelligence/lead-gen` | Get Commercial Opportunities | list of `CommercialOpportunity` |
| GET | `/intelligence/search-console` | Get Search Console Attribution | `SearchConsoleAttributionReport` {domain, is_connected, status, reason, total_monthly_clicks, total_monthly_impressions, average_ctr, average_position, top_ranking_keywo… |

#### System (13)

| Method | Path | What it does | Output |
|---|---|---|---|
| POST | `/system/maintenance/cleanup` | Cleanup | JSON (no response model declared) |
| POST | `/system/maintenance/expire-sessions` | Expire Sessions | JSON (no response model declared) |
| GET | `/system/organizations` | Organizations | JSON (no response model declared) |
| DELETE | `/system/organizations/{org_id}` | Delete Organization | JSON (no response model declared) |
| GET | `/system/organizations/{org_id}` | Organization | JSON (no response model declared) |
| PATCH | `/system/organizations/{org_id}/active` | Set Active | JSON (no response model declared) |
| PATCH | `/system/organizations/{org_id}/plan` | Set Plan | JSON (no response model declared) |
| GET | `/system/plans` | Plans | JSON (no response model declared) |
| GET | `/system/scheduler/status` | Scheduler Status | JSON (no response model declared) |
| POST | `/system/scheduler/trigger` | Trigger Scheduler Tick | JSON (no response model declared) |
| POST | `/system/users/{user_id}/deactivate` | Deactivate User | JSON (no response model declared) |
| POST | `/system/users/{user_id}/password` | Set User Password | JSON (no response model declared) |
| POST | `/system/users/{user_id}/restore` | Restore User | JSON (no response model declared) |

#### Visitor Behaviour & Heatmaps (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/analyses/{analysis_id}/behavior/heatmap` | Get Heatmap | JSON (no response model declared) |

#### Visual Intelligence & Events (1)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/analyses/{analysis_id}/visuals/{page_hash}` | Get Page Visual Captures | JSON (no response model declared) |

#### Workflows (16)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/projects/{project_id}/workflows-approvals` | Approvals | JSON (no response model declared) |
| POST | `/projects/{project_id}/workflows-approvals/{approval_id}` | Decide | JSON (no response model declared) |
| GET | `/projects/{project_id}/workflows-artifacts/{artifact_id}` | Artifact | JSON (no response model declared) |
| GET | `/projects/{project_id}/workflows-audit` | Audit | JSON (no response model declared) |
| GET | `/projects/{project_id}/workflows-costs` | Costs | JSON (no response model declared) |
| GET | `/projects/{project_id}/workflows-events` | List Events | JSON (no response model declared) |
| POST | `/projects/{project_id}/workflows-events/detect` | Detect | JSON (no response model declared) |
| POST | `/projects/{project_id}/workflows-events/test` | Test Event | JSON (no response model declared) |
| GET | `/projects/{project_id}/workflows-inbox` | Inbox | JSON (no response model declared) |
| GET | `/projects/{project_id}/workflows-runs` | List Runs | JSON (no response model declared) |
| GET | `/projects/{project_id}/workflows-runs/{run_id}` | Run Detail | JSON (no response model declared) |
| POST | `/projects/{project_id}/workflows-runs/{run_id}/{action}` | Control | JSON (no response model declared) |
| POST | `/projects/{project_id}/workflows/validate` | Validate Graph | JSON (no response model declared) |
| GET | `/projects/{project_id}/workflows/{workflow_id}/signing-secret` | Signing Secret | JSON (no response model declared) |
| POST | `/projects/{project_id}/workflows/{workflow_id}/validate` | Check | JSON (no response model declared) |
| POST | `/projects/{project_id}/workflows/{workflow_id}/versions/{version}/restore` | Restore | JSON (no response model declared) |

#### enterprise-integrations (12)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/bi-feeds/v1/datasets` | Feed Datasets | JSON (no response model declared) |
| GET | `/bi-feeds/v1/datasets/{key}/schema` | Feed Schema | JSON (no response model declared) |
| GET | `/bi-feeds/v1/odata/{project_id}` | Odata Service | JSON (no response model declared) |
| GET | `/bi-feeds/v1/odata/{project_id}/` | Odata Service | JSON (no response model declared) |
| GET | `/bi-feeds/v1/odata/{project_id}/$metadata` | Odata Metadata | JSON (no response model declared) |
| GET | `/bi-feeds/v1/odata/{project_id}/{entity_set}` | Odata Rows | JSON (no response model declared) |
| GET | `/bi-feeds/v1/projects` | Feed Projects | JSON (no response model declared) |
| GET | `/bi-feeds/v1/projects/{project_id}/datasets/{key}/rows` | Feed Rows | JSON (no response model declared) |
| GET | `/bi-feeds/v1/whoami` | Feed Whoami | JSON (no response model declared) |
| GET | `/integrations-center/connections` | Connections | object (map) |
| GET | `/integrations-center/records/{entity}` | Records | object (map) |
| GET | `/integrations-center/usage` | Usage | object (map) |

#### platform (2)

| Method | Path | What it does | Output |
|---|---|---|---|
| GET | `/platform/canonical-url` | Canonical | object (map) |
| GET | `/platform/executions/{source}/{eid}` | Get Execution | object (map) |

## Endpoints the frontend calls

### AEO Intelligence (3)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/reports/{analysis_id}/aeo-analytics` | JSON (no response model declared) | `AeoAnalyticsPayload` | `features/aeo/useAeoWorkspaceData.ts:33` |
| GET | `/reports/{analysis_id}/aeo-analytics/history` | JSON (no response model declared) | `AeoHistoryPayload` | `features/aeo/useAeoWorkspaceData.ts:47` |
| GET | `/reports/{analysis_id}/aeo-intelligence` | JSON (no response model declared) | `AeoIntelligencePayload` | `features/aeo/useAeoWorkspaceData.ts:40` |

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

### AI Readiness (24)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/readiness/bulk` | list of object (map) | `Batch[]` | `features/readiness/api.ts:148` |
| POST | `/projects/{project_id}/readiness/bulk` | object (map) | `{ source: string; urls?: string[]; limit: number }, Batch` | `features/readiness/GradeViews.tsx:123` |
| GET | `/projects/{project_id}/readiness/bulk/{batch_id}` | object (map) | `Batch` | `features/readiness/api.ts:149` |
| GET | `/projects/{project_id}/readiness/citation` | object (map) | `CitationDashboard` | `features/readiness/api.ts:150` |
| POST | `/projects/{project_id}/readiness/citation/assess` | object (map) | `Record<string, unknown>, Assessment` | `features/readiness/CitationViews.tsx:30` |
| GET | `/projects/{project_id}/readiness/citation/assessments/{assessment_id}` | object (map) | `Assessment` | `features/readiness/api.ts:151` |
| GET | `/projects/{project_id}/readiness/compare` | list of object (map) | `{ comparison_id: string; prompt_id: string \| null; prompt_text: string; created_at: str… | `features/readiness/api.ts:152` |
| POST | `/projects/{project_id}/readiness/compare` | object (map) | `Record<string, unknown>, Comparison` | `features/readiness/CitationViews.tsx:203` |
| GET | `/projects/{project_id}/readiness/compare/{comparison_id}` | object (map) | `Comparison` | `features/readiness/api.ts:153` |
| POST | `/projects/{project_id}/readiness/drafts` | object (map) | `Record<string, unknown>, DraftResult` | `features/readiness/GradeViews.tsx:291` |
| POST | `/projects/{project_id}/readiness/grade` | object (map) | `{ url: string }, Grade` | `features/readiness/GradeViews.tsx:69` |
| GET | `/projects/{project_id}/readiness/grades` | list of object (map) | `GradeLight[]` | `features/readiness/api.ts:145` |
| GET | `/projects/{project_id}/readiness/grades/{grade_id}` | object (map) | `Grade` | `features/readiness/api.ts:146` |
| GET | `/projects/{project_id}/readiness/grades/{grade_id}/evidence` | object (map) | `Evidence` | `features/readiness/api.ts:147` |
| POST | `/projects/{project_id}/readiness/grades/{grade_id}/reproduce` | object (map) | `void, Reproduce` | `features/readiness/GradeViews.tsx:218` |
| GET | `/projects/{project_id}/readiness/meta` | object (map) | `Meta` | `features/readiness/api.ts:142` |
| GET | `/projects/{project_id}/readiness/model` | object (map) | `ModelOverview` | `features/readiness/api.ts:154` |
| POST | `/projects/{project_id}/readiness/model/train` | object (map) | `void, unknown` | `features/readiness/CitationViews.tsx:137` |
| GET | `/projects/{project_id}/readiness/overview` | object (map) | `Overview` | `features/readiness/api.ts:143` |
| GET | `/projects/{project_id}/readiness/pages` | list of object (map) | `GradeLight[]` | `features/readiness/api.ts:144` |
| GET | `/projects/{project_id}/readiness/queue` | object (map) | `{ items: Rec[]; counts: Overview['queue'] }` | `features/readiness/api.ts:156` |
| PATCH | `/projects/{project_id}/readiness/queue/{rec_id}` | object (map) | `{ status?: string; note?: string; assignee?: string }, Rec` | `features/readiness/InsightViews.tsx:184` |
| POST | `/projects/{project_id}/readiness/queue/{rec_id}/recheck` | object (map) | `void, Rec` | `features/readiness/InsightViews.tsx:185` |
| GET | `/projects/{project_id}/readiness/trends` | object (map) | `{ series: TrendRow[]; citation?: { at: string; prompt: string; score: number \| null; as… | `features/readiness/api.ts:155` |

### AI Shopping (33)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/shopping/amazon/listings` | object (map) | `{ listings: ListingSummary[]; rufus_visibility: { status: string; reason: string } }` | `features/shopping/api.ts:140` |
| POST | `/projects/{project_id}/shopping/amazon/listings` | object (map) | `Record<string, unknown>, ListingAnalysis` | `features/shopping/ProductViews.tsx:264` |
| POST | `/projects/{project_id}/shopping/amazon/listings/import` | object (map) | `{ content: string }, { saved: number; errors: { line: number; error: string }[] }` | `features/shopping/ProductViews.tsx:265` |
| DELETE | `/projects/{project_id}/shopping/amazon/listings/{listing_id}` | object (map) | `string` | `features/shopping/ProductViews.tsx:266` |
| GET | `/projects/{project_id}/shopping/amazon/listings/{listing_id}` | object (map) | `ListingAnalysis` | `features/shopping/api.ts:141` |
| GET | `/projects/{project_id}/shopping/catalog/changes` | object (map) | `{ changes: Change[] }` | `features/shopping/api.ts:130` |
| GET | `/projects/{project_id}/shopping/catalog/connections` | object (map) | `{ connections: { integration_id: string; kind: string; target: string \| null }[]; kinds… | `features/shopping/api.ts:126` |
| POST | `/projects/{project_id}/shopping/catalog/page-checks` | object (map) | `{ limit: number }, { status: string }` | `features/shopping/ProductViews.tsx:184` |
| GET | `/projects/{project_id}/shopping/catalog/products` | object (map) | `{ products: Product[]; total: number }` | `features/shopping/api.ts:128` |
| GET | `/projects/{project_id}/shopping/catalog/sources` | object (map) | `{ sources: Source[] }` | `features/shopping/api.ts:127` |
| POST | `/projects/{project_id}/shopping/catalog/sources` | object (map) | `Record<string, unknown>, { source_id: string }` | `features/shopping/MonitorViews.tsx:191` |
| DELETE | `/projects/{project_id}/shopping/catalog/sources/{source_id}` | object (map) | `string` | `features/shopping/MonitorViews.tsx:193` |
| POST | `/projects/{project_id}/shopping/catalog/sources/{source_id}/sync` | JSON (no response model declared) | `{ id: string; content?: string }, { status: string; counts?: Record<string, number>; rea… | `features/shopping/MonitorViews.tsx:192` |
| GET | `/projects/{project_id}/shopping/catalog/syncs` | object (map) | `{ syncs: Sync[] }` | `features/shopping/api.ts:129` |
| GET | `/projects/{project_id}/shopping/competitors` | object (map) | `{ competitors: Competitor[]; own_presence_rate: number \| null; answered_observations: n… | `features/shopping/api.ts:138` |
| GET | `/projects/{project_id}/shopping/health` | object (map) | `Health` | `features/shopping/api.ts:139` |
| GET | `/projects/{project_id}/shopping/matches` | object (map) | `{ rows: ObsProduct[] }` | `features/shopping/api.ts:134` |
| POST | `/projects/{project_id}/shopping/matches/rematch` | object (map) | `Record<string, never>, { rows: number; matched: number }` | `features/shopping/ProductViews.tsx:27` |
| POST | `/projects/{project_id}/shopping/matches/{row_id}` | object (map) | `{ row: string; decision: string; product_key?: string }` | `features/shopping/ProductViews.tsx:26` |
| GET | `/projects/{project_id}/shopping/merchants` | object (map) | `{ merchants: Merchant[]; rows_with_merchant: number; rows_without_merchant: number }` | `features/shopping/api.ts:137` |
| GET | `/projects/{project_id}/shopping/meta` | object (map) | `Meta` | `features/shopping/api.ts:123` |
| GET | `/projects/{project_id}/shopping/observations` | object (map) | `{ observations: Observation[]; runs: Run[] }` | `features/shopping/api.ts:132` |
| GET | `/projects/{project_id}/shopping/observations/{obs_id}` | object (map) | `Observation` | `features/shopping/api.ts:133` |
| GET | `/projects/{project_id}/shopping/overview` | object (map) | `Overview` | `features/shopping/api.ts:124` |
| GET | `/projects/{project_id}/shopping/products/compare` | object (map) | `{ products: CompareRow[]; answered: Record<string, number>; prompts: { prompt_id: string… | `features/shopping/api.ts:136` |
| GET | `/projects/{project_id}/shopping/prompts` | object (map) | `{ prompts: Prompt[]; limit: number }` | `features/shopping/api.ts:131` |
| POST | `/projects/{project_id}/shopping/prompts` | object (map) | `Record<string, unknown>` | `features/shopping/MonitorViews.tsx:90` |
| DELETE | `/projects/{project_id}/shopping/prompts/{prompt_id}` | object (map) | `string` | `features/shopping/MonitorViews.tsx:92` |
| PATCH | `/projects/{project_id}/shopping/prompts/{prompt_id}` | object (map) | `{ id: string; enabled: boolean }` | `features/shopping/MonitorViews.tsx:91` |
| POST | `/projects/{project_id}/shopping/run` | object (map) | `Record<string, never>, { status: string; planned: number }`, `{ prompt_ids?: string[] },… | `features/shopping/MonitorViews.tsx:34`, `features/shopping/MonitorViews.tsx:93` |
| GET | `/projects/{project_id}/shopping/settings` | object (map) | `Record<string, unknown>` | `features/shopping/api.ts:125` |
| PUT | `/projects/{project_id}/shopping/settings` | object (map) | `Record<string, unknown>` | `features/shopping/MonitorViews.tsx:94` |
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

### Analyses (16)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/analyses` | list of object (map) | `AnalysisSummary[]` | `features/dashboard/api.ts:215` |
| POST | `/analyses` | `AnalysisRun` {analysis_id, org_id, workspace_id, project_id, mission_id, website_url, status, progress_percentage, current_step, created_a… | `{ analysis_id: string }` | `features/audits/QuickScanPage.tsx:17`, `features/audits/NewAuditWizardPage.tsx:118` |
| DELETE | `/analyses/{analysis_id}` | JSON (no response model declared) | `{ deleted: string }` | `features/audits/DeleteAuditButton.tsx:21`, `features/audits/AuditsListPage.tsx:32` |
| GET | `/analyses/{analysis_id}` | `AnalysisRun` {analysis_id, org_id, workspace_id, project_id, mission_id, website_url, status, progress_percentage, current_step, created_a… | `AnalysisDetail` | `features/audits/AuditOverviewPage.tsx:31` |
| GET | `/analyses/{analysis_id}/agent-workforce` | JSON (no response model declared) | `WorkforceResponse` | `features/agents/AgentsWorkforcePage.tsx:40` |
| GET | `/analyses/{analysis_id}/evidence-explorer` | JSON (no response model declared) | `EvidenceExplorerResponse` | `features/findings-evidence/EvidenceLibraryPage.tsx:35` |
| GET | `/analyses/{analysis_id}/evidence-graph` | JSON (no response model declared) | `{ nodes?: Array<Record<string, unknown>>; edges?: Array<Record<string, unknown>>; [k: st… | `features/findings-evidence/FindingsEvidenceSubPages.tsx:143` |
| GET | `/analyses/{analysis_id}/findings` | list of `Finding` | `Array<{ finding_id?: string; title: string; adversarial_reviewed?: boolean; held_from_ex… | `features/audits/AuditCompareAndAgentsPages.tsx:193`, `features/live-audit/hooks/useLiveAuditSession.ts:98`, `features/findings-evidence/FindingsEvidenceSubPages.tsx:26` +5 more |
| GET | `/analyses/{analysis_id}/graph` | JSON (no response model declared) | `Record<string, unknown>` | `features/audits/AuditCompareAndAgentsPages.tsx:137` |
| POST | `/analyses/{analysis_id}/pause` | JSON (no response model declared) | — | `features/live-audit/LiveAuditStudioPage.tsx:40` |
| GET | `/analyses/{analysis_id}/report` | `ExecutiveReport` {report_id, analysis_id, org_id, workspace_id, mission_id, website_url, domain, generated_at, business_profile, resolved_… | `AeoReportPayload`, `CopyReportPayload` | `features/report-workspace/AuditReportWorkspacePage.tsx:64`, `features/copywriting/CopywritingWorkspacePage.tsx:56`, `features/geo/useGeoWorkspaceData.ts:187` +7 more |
| POST | `/analyses/{analysis_id}/resume` | JSON (no response model declared) | — | `features/live-audit/LiveAuditStudioPage.tsx:44` |
| POST | `/analyses/{analysis_id}/stop` | JSON (no response model declared) | — | `features/live-audit/LiveAuditStudioPage.tsx:48` |
| GET | `/analyses/{analysis_id}/usage` | JSON (no response model declared) | `UsagePayload` | `features/audits/AuditUsagePanel.tsx:46` |
| GET | `/analyses/{analysis_id}/visuals/{page_hash}/{capture_id}/assets/{asset_path:path}` | (not in OpenAPI schema) | — | `features/live-audit/components/LiveWebsiteInspector.tsx:105` |
| GET | `/analyses/{base_analysis_id}/compare/{target_analysis_id}` | JSON (no response model declared) | `AuditComparePayload` | `features/seo/useSeoWorkspaceData.ts:148` |

### Audit Copilot (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/analyses/{analysis_id}/copilot` | `CopilotQueryResponse` {analysis_id, domain, answer, cited_evidence_ids, matched_findings, mode} | `{ answer?: string; response?: string; citations?: string[] }` | `features/copilot/AuditCopilotPage.tsx:26` |

### Auth (11)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/auth/forgot-password` | JSON (no response model declared) | `ForgotResponse` | `features/auth-public/ForgotPasswordPage.tsx:16` |
| POST | `/auth/login` | JSON (no response model declared) | `{ user: UserIdentity }` | `features/auth-public/useAuth.ts:22` |
| POST | `/auth/logout` | JSON (no response model declared) | `{ ok: boolean }` | `features/auth-public/useAuth.ts:41` |
| GET | `/auth/me` | JSON (no response model declared) | `{ user: UserIdentity \| null }` | `features/auth-public/useAuth.ts:13` |
| GET | `/auth/oauth/{provider}/authorize` | JSON (no response model declared) | — | `features/auth-public/SsoButtons.tsx:52` |
| GET | `/auth/oauth/{provider}/link` | JSON (no response model declared) | — | `features/account/AccountSecurityPage.tsx:71` |
| POST | `/auth/oauth/{provider}/unlink` | JSON (no response model declared) | `{ ok: boolean }` | `features/account/AccountSecurityPage.tsx:23` |
| GET | `/auth/providers` | JSON (no response model declared) | `{ providers: Record<string, SsoProvider> }` | `features/auth-public/SsoButtons.tsx:34` |
| POST | `/auth/reset-password` | JSON (no response model declared) | `{ ok: boolean; message: string }` | `features/auth-public/ResetPasswordPage.tsx:14` |
| GET | `/auth/sign-in-methods` | JSON (no response model declared) | `SignInMethods` | `features/account/AccountSecurityPage.tsx:19` |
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

### Brand Knowledge Vault (30)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/brand-vault/access-log` | object (map) | `{ access: { consumer: string; actor: string; profile_version: number \| null; claims: nu… | `features/brand-vault/api.ts:119` |
| PUT | `/projects/{project_id}/brand-vault/alerts/status` | object (map) | `{ key: string; status: string; note: string }` | `features/brand-vault/FactCheckViews.tsx:93` |
| GET | `/projects/{project_id}/brand-vault/alerts/{kind}` | object (map) | `{ alerts: FactAlert[]; open: number }` | `features/brand-vault/api.ts:115` |
| GET | `/projects/{project_id}/brand-vault/claims` | object (map) | `{ claims: BrandClaim[]; categories: { key: string; label: string }[] }` | `features/brand-vault/api.ts:106` |
| POST | `/projects/{project_id}/brand-vault/claims` | object (map) | `Record<string, unknown>, BrandClaim` | `features/brand-vault/KnowledgeViews.tsx:316` |
| POST | `/projects/{project_id}/brand-vault/claims/{claim_id}/approve` | object (map) | `{ id: string; action: 'approve' \| 'reject'; note: string }`, `{ id: string; action: 're… | `features/brand-vault/KnowledgeViews.tsx:317`, `features/brand-vault/KnowledgeViews.tsx:458` |
| POST | `/projects/{project_id}/brand-vault/claims/{claim_id}/evidence` | object (map) | `{ id: string; action: 'approve' \| 'reject'; note: string }`, `{ id: string; action: 're… | `features/brand-vault/KnowledgeViews.tsx:317`, `features/brand-vault/KnowledgeViews.tsx:458`, `features/brand-vault/KnowledgeViews.tsx:459` |
| GET | `/projects/{project_id}/brand-vault/claims/{claim_id}/history` | object (map) | `{ versions: BrandClaim[]; events: ClaimEvent[] }` | `features/brand-vault/api.ts:108` |
| POST | `/projects/{project_id}/brand-vault/claims/{claim_id}/reject` | object (map) | `{ id: string; action: 'approve' \| 'reject'; note: string }`, `{ id: string; action: 're… | `features/brand-vault/KnowledgeViews.tsx:317`, `features/brand-vault/KnowledgeViews.tsx:458` |
| POST | `/projects/{project_id}/brand-vault/claims/{claim_id}/retire` | object (map) | `{ id: string; action: 'approve' \| 'reject'; note: string }`, `{ id: string; action: 're… | `features/brand-vault/KnowledgeViews.tsx:317`, `features/brand-vault/KnowledgeViews.tsx:458` |
| POST | `/projects/{project_id}/brand-vault/claims/{claim_id}/verify` | object (map) | `{ id: string; action: 'approve' \| 'reject'; note: string }`, `{ id: string; action: 're… | `features/brand-vault/KnowledgeViews.tsx:317`, `features/brand-vault/KnowledgeViews.tsx:458` |
| GET | `/projects/{project_id}/brand-vault/documents` | object (map) | `{ documents: BrandDocument[]; kinds: string[]; max_bytes: number; notion: { configured: … | `features/brand-vault/api.ts:100` |
| POST | `/projects/{project_id}/brand-vault/documents` | object (map) | `{ kind: string; filename: string; content_base64: string }, BrandDocument` | `features/brand-vault/KnowledgeViews.tsx:183` |
| POST | `/projects/{project_id}/brand-vault/documents/url` | object (map) | `{ url: string; kind: string }` | `features/brand-vault/KnowledgeViews.tsx:184` |
| DELETE | `/projects/{project_id}/brand-vault/documents/{doc_id}` | object (map) | `string` | `features/brand-vault/KnowledgeViews.tsx:185` |
| GET | `/projects/{project_id}/brand-vault/documents/{doc_id}` | object (map) | `{ document: BrandDocument; chunks: Chunk[]; claims: BrandClaim[] }` | `features/brand-vault/api.ts:102` |
| GET | `/projects/{project_id}/brand-vault/factcheck` | object (map) | `FactDashboard` | `features/brand-vault/api.ts:111` |
| GET | `/projects/{project_id}/brand-vault/factcheck/results` | object (map) | `{ results: FactResult[]; total: number }` | `features/brand-vault/api.ts:113` |
| POST | `/projects/{project_id}/brand-vault/factcheck/run` | object (map) | `Record<string, never>, { checked: number }` | `features/brand-vault/FactCheckViews.tsx:36` |
| GET | `/projects/{project_id}/brand-vault/impersonation` | object (map) | `{ candidates: Candidate[]; ai_answer_findings: FactResult[]; method: string }` | `features/brand-vault/api.ts:117` |
| POST | `/projects/{project_id}/brand-vault/impersonation/candidates` | object (map) | `{ target: string }, Candidate` | `features/brand-vault/FactCheckViews.tsx:142` |
| POST | `/projects/{project_id}/brand-vault/impersonation/check` | object (map) | `{ candidate_ids: string[] }` | `features/brand-vault/FactCheckViews.tsx:143` |
| POST | `/projects/{project_id}/brand-vault/impersonation/discover` | object (map) | `{ check_variants: boolean }, { discovered: Record<string, number>; checked: number }` | `features/brand-vault/FactCheckViews.tsx:141` |
| PUT | `/projects/{project_id}/brand-vault/impersonation/{candidate_id}/review` | object (map) | `{ id: string; status: string; note: string }` | `features/brand-vault/FactCheckViews.tsx:144` |
| GET | `/projects/{project_id}/brand-vault/overview` | object (map) | `Overview` | `features/brand-vault/api.ts:97` |
| GET | `/projects/{project_id}/brand-vault/products` | object (map) | `{ profile_status: string; items: ProductItem[]; unlinked_claims: BrandClaim[] }` | `features/brand-vault/api.ts:104` |
| GET | `/projects/{project_id}/brand-vault/profile` | object (map) | `ProfileView` | `features/brand-vault/api.ts:98` |
| PUT | `/projects/{project_id}/brand-vault/profile` | object (map) | `{ data: ProfileData; note: string }` | `features/brand-vault/KnowledgeViews.tsx:84` |
| POST | `/projects/{project_id}/brand-vault/profile/approve` | object (map) | `{ version: number }` | `features/brand-vault/KnowledgeViews.tsx:85`, `features/brand-vault/KnowledgeViews.tsx:460` |
| GET | `/projects/{project_id}/brand-vault/review` | object (map) | `{ proposed_claims: BrandClaim[]; profile_draft: ProfileVersion \| null; due_for_reverifi… | `features/brand-vault/api.ts:110` |

### CRO Enterprise Intelligence (32)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/cro/analytics/connectors` | object (map) | `{ connectors?: CroConnectorItem[]; items?: CroConnectorItem[] }` | `features/cro/useCroWorkspaceData.ts:37` |
| GET | `/cro/analytics/events` | object (map) | `{ items?: Array<Record<string, unknown>> }` | `features/cro/useCroWorkspaceData.ts:56` |
| GET | `/cro/analytics/funnels` | object (map) | `{ items?: Array<Record<string, unknown>> }` | `features/cro/useCroWorkspaceData.ts:46` |
| GET | `/cro/audits` | object (map) | `{ items?: CroAuditListItem[] }` | `features/cro/useCroWorkspaceData.ts:86` |
| GET | `/cro/audits/{audit_id}` | object (map) | `CroAuditDetail` | `features/cro/CroAuditDetailPage.tsx:202` |
| GET | `/cro/audits/{audit_id}/analytics` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| GET | `/cro/audits/{audit_id}/audiences` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| POST | `/cro/audits/{audit_id}/cancel` | object (map) | — | `features/cro/CroAuditDetailPage.tsx:208` |
| GET | `/cro/audits/{audit_id}/ctas` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| GET | `/cro/audits/{audit_id}/elements` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| GET | `/cro/audits/{audit_id}/evidence` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| GET | `/cro/audits/{audit_id}/findings` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| GET | `/cro/audits/{audit_id}/forms` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| GET | `/cro/audits/{audit_id}/funnels` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| GET | `/cro/audits/{audit_id}/goals` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| GET | `/cro/audits/{audit_id}/journeys` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| GET | `/cro/audits/{audit_id}/pages` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| GET | `/cro/audits/{audit_id}/progress` | JSON (no response model declared) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| GET | `/cro/audits/{audit_id}/recommendations` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| GET | `/cro/audits/{audit_id}/remediation` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| GET | `/cro/audits/{audit_id}/reports` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| POST | `/cro/audits/{audit_id}/resume` | object (map) | — | `features/cro/CroAuditDetailPage.tsx:209` |
| GET | `/cro/audits/{audit_id}/scores` | object (map) | `Record<string, unknown>` | `features/cro/CroAuditDetailPage.tsx:178` |
| GET | `/cro/experiments` | object (map) | `{ items?: CroExperimentItem[] }` | `features/cro/useCroWorkspaceData.ts:66` |
| POST | `/cro/experiments/create` | object (map) | `CroExperiment` | `features/cro/CroExperimentPages.tsx:121` |
| GET | `/cro/experiments/{experiment_id}` | object (map) | `CroExperiment` | `features/cro/CroExperimentPages.tsx:340` |
| POST | `/cro/experiments/{experiment_id}/approve` | object (map) | — | `features/cro/CroExperimentPages.tsx:345` |
| POST | `/cro/experiments/{experiment_id}/results` | object (map) | — | `features/cro/CroExperimentPages.tsx:249` |
| POST | `/cro/experiments/{experiment_id}/start` | object (map) | — | `features/cro/CroExperimentPages.tsx:346` |
| POST | `/cro/experiments/{experiment_id}/stop` | object (map) | — | `features/cro/CroExperimentPages.tsx:347` |
| POST | `/cro/experiments/{experiment_id}/variants` | object (map) | `CroExperiment` | `features/cro/CroExperimentPages.tsx:201` |
| GET | `/cro/remediation/tasks` | object (map) | `{ items?: CroRemediationTask[] }` | `features/cro/useCroWorkspaceData.ts:76` |

### CRO Experimentation (4)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/cro-experiments/{analysis_id}` | JSON (no response model declared) | `{ experiments: CROExperiment[] }` | `features/remediation/CROExperimentsPanel.tsx:159` |
| POST | `/cro-experiments/{analysis_id}` | JSON (no response model declared) | — | `features/remediation/CROExperimentsPanel.tsx:167` |
| POST | `/cro-experiments/{exp_id}/measure` | JSON (no response model declared) | `{ status: string; reason?: string }` | `features/remediation/CROExperimentsPanel.tsx:181` |
| POST | `/cro-experiments/{exp_id}/promote` | JSON (no response model declared) | — | `features/remediation/CROExperimentsPanel.tsx:190` |

### Content & AEO Production Studio (8)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/content-studio/analyze` | JSON (no response model declared) | `DraftAnalysis` | `features/content/ContentOptimizerPage.tsx:62` |
| POST | `/content-studio/items/{item_id}/approve` | JSON (no response model declared) | — | `features/remediation/ContentStudioPanel.tsx:59` |
| POST | `/content-studio/items/{item_id}/draft` | JSON (no response model declared) | — | `features/remediation/ContentStudioPanel.tsx:51` |
| POST | `/content-studio/items/{item_id}/publish` | JSON (no response model declared) | `{ message?: string }` | `features/remediation/ContentStudioPanel.tsx:68` |
| POST | `/content-studio/items/{item_id}/repurpose` | JSON (no response model declared) | `RepurposeResult \| null` | `features/remediation/RepurposePanel.tsx:37` |
| GET | `/content-studio/project/{project_id}/decay` | JSON (no response model declared) | `ContentDecay` | `features/content/ContentOptimizerPage.tsx:71` |
| GET | `/content-studio/{analysis_id}` | JSON (no response model declared) | `{ items: ContentItem[] }` | `features/remediation/ContentStudioPanel.tsx:36` |
| POST | `/content-studio/{analysis_id}/calendar` | JSON (no response model declared) | — | `features/remediation/ContentStudioPanel.tsx:43` |

### Continuous Website Intelligence (3)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/continuous-intelligence/profiles` | JSON (no response model declared) | `{ profiles: ContinuousProfile[] }` | `features/intelligence/IntelligenceWorkspacePage.tsx:97` |
| POST | `/continuous-intelligence/profiles/{profile_id}/run` | JSON (no response model declared) | `{ run_id: string; status: string }` | `features/intelligence/IntelligenceWorkspacePage.tsx:135` |
| GET | `/continuous-intelligence/runs` | JSON (no response model declared) | `{ runs: ContinuousRun[] }` | `features/intelligence/IntelligenceWorkspacePage.tsx:104` |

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

### Enterprise Audit Contract (10)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/audits/{analysis_id}/assurance` | object (map) | `AuditAssuranceResponse` | `api/enterpriseAudit.ts:79` |
| GET | `/audits/{analysis_id}/comparison` | object (map) | `Record<string, unknown>` | `features/audits/AuditCompareAndAgentsPages.tsx:83` |
| GET | `/audits/{analysis_id}/coverage` | object (map) | `CoveragePayload`, `Record<string, unknown>` | `features/report-workspace/AuditReportWorkspacePage.tsx:70`, `api/enterpriseAudit.ts:71` |
| POST | `/audits/{analysis_id}/reports` | object (map) | `GeneratedManifestResponse` | `features/deliverables/DeliverablesWorkspacePage.tsx:47` |
| GET | `/audits/{analysis_id}/root-causes` | object (map) | `AuditRootCausesResponse` | `api/enterpriseAudit.ts:75` |
| GET | `/audits/{analysis_id}/scorecard` | object (map) | `Record<string, unknown>` | `api/enterpriseAudit.ts:67` |
| GET | `/findings/{finding_id}` | object (map) | `FindingDetailEnvelope \| ForensicFinding`, `{ evidence_view?: EvidenceView \| null }` | `features/findings-evidence/FindingDetailPage.tsx:31`, `components/drawers/FindingDrawer.tsx:28` |
| POST | `/findings/{finding_id}/assign` | object (map) | — | `components/drawers/FindingDetailContent.tsx:160` |
| POST | `/findings/{finding_id}/retest` | object (map) | — | `components/drawers/FindingDetailContent.tsx:164` |
| GET | `/reports/{analysis_id}/validation` | object (map) | `Record<string, unknown>` | `api/enterpriseAudit.ts:83` |

### Enterprise Audit Logs (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/audit-logs` | JSON (no response model declared) | `Array<Record<string, unknown>> \| { logs?: Array<Record<string, unknown>> }` | `features/dashboard/DashboardSubPages.tsx:120` |

### Enterprise Intelligence (2)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/enterprise/cro/behavioral-agents/{domain}` | object (map) | `Record<string, unknown>` | `features/cro/CroWorkspacePage.tsx:65` |
| GET | `/enterprise/cro/heatmaps/{domain}` | object (map) | `Record<string, unknown>` | `features/cro/CroWorkspacePage.tsx:72` |

### Enterprise Workspaces (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/workspaces` | JSON (no response model declared) | `WorkspaceItem[] \| { workspaces?: WorkspaceItem[] }` | `components/shell/ContextBar.tsx:55` |

### Executive Reports (14)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/reports/{analysis_id}/aeo-report` | JSON (no response model declared) | — | `features/aeo/AeoExtendedSections.tsx:390`, `features/aeo/AeoExtendedSections.tsx:396`, `features/aeo/AeoExtendedSections.tsx:402` |
| GET | `/reports/{analysis_id}/audit-book` | JSON (no response model declared) | — | `features/deliverables/DeliverablesWorkspacePage.tsx:154`, `features/cro/CroExtendedSections.tsx:435` |
| GET | `/reports/{analysis_id}/books` | object (map) | `BooksCatalogResponse` | `features/deliverables/FiveBooksPanel.tsx:65` |
| GET | `/reports/{analysis_id}/cro-report` | JSON (no response model declared) | — | `features/cro/CroExtendedSections.tsx:423`, `features/cro/CroExtendedSections.tsx:429` |
| GET | `/reports/{analysis_id}/export/aeo-brand-facts.csv` | JSON (no response model declared) | — | `features/aeo/AeoExtendedSections.tsx:426` |
| GET | `/reports/{analysis_id}/export/aeo-evidence-ledger.csv` | JSON (no response model declared) | — | `features/aeo/AeoExtendedSections.tsx:432` |
| GET | `/reports/{analysis_id}/export/aeo-live-benchmark.csv` | JSON (no response model declared) | — | `features/aeo/AeoExtendedSections.tsx:420` |
| GET | `/reports/{analysis_id}/export/aeo-question-dataset.csv` | JSON (no response model declared) | — | `features/aeo/AeoExtendedSections.tsx:414` |
| GET | `/reports/{analysis_id}/export/aeo-remediation-tracker.csv` | JSON (no response model declared) | — | `features/aeo/AeoExtendedSections.tsx:408` |
| GET | `/reports/{analysis_id}/export/issue-register.csv` | JSON (no response model declared) | — | `features/findings-evidence/FindingsEvidenceSubPages.tsx:117`, `features/findings-evidence/issueRegister.tsx:866` |
| GET | `/reports/{analysis_id}/geo-report` | JSON (no response model declared) | — | `features/geo/GeoWorkspacePage.tsx:147` |
| GET | `/reports/{analysis_id}/issue-register` | object (map) | `IssueRegisterPayload` | `features/findings-evidence/issueRegister.tsx:171` |
| GET | `/reports/{analysis_id}/issue-register/issues/{issue_id}` | object (map) | `RegisterIssue` | `features/findings-evidence/issueRegister.tsx:303` |
| GET | `/reports/{analysis_id}/seo-report` | JSON (no response model declared) | — | `features/seo/SeoWorkspacePage.tsx:137` |

### External Authority (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/external-authority/report` | object (map) | `ExternalAuthorityReport` | `features/seo/useSeoWorkspaceData.ts:110` |

### GEO Content Studio (38)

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
| GET | `/projects/{project_id}/studio/meta` | object (map) | `StudioMeta` | `features/geo-studio/api.ts:118` |
| GET | `/projects/{project_id}/studio/publishes` | list of object (map) | `Publish[]` | `features/geo-studio/api.ts:122` |
| POST | `/projects/{project_id}/studio/publishes/{publish_id}/cancel` | object (map) | `{ id: string; op: 'verify' \| 'rollback' \| 'cancel' }` | `features/geo-studio/StudioViews.tsx:490` |
| POST | `/projects/{project_id}/studio/publishes/{publish_id}/rollback` | object (map) | `{ id: string; op: 'verify' \| 'rollback' \| 'cancel' }` | `features/geo-studio/StudioViews.tsx:490` |
| POST | `/projects/{project_id}/studio/publishes/{publish_id}/verify` | object (map) | `{ id: string; op: 'verify' \| 'rollback' \| 'cancel' }` | `features/geo-studio/StudioViews.tsx:490` |
| GET | `/projects/{project_id}/studio/review-queue` | list of object (map) | `QueueItem[]` | `features/geo-studio/api.ts:121` |

### GEO Enterprise Intelligence (18)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/geo/audits` | object (map) | `GeoAuditListResponse` | `features/geo/useGeoWorkspaceData.ts:51` |
| POST | `/geo/audits` | object (map) | `{ audit?: { audit_id?: string } }` | `features/geo/GeoWorkspacePage.tsx:93` |
| GET | `/geo/audits/{audit_id}` | object (map) | `GeoAuditDetail` | `features/geo/useGeoWorkspaceData.ts:73` |
| GET | `/geo/audits/{audit_id}/bundle` | object (map) | `GeoBundlePayload` | `features/geo/useGeoWorkspaceData.ts:145` |
| GET | `/geo/audits/{audit_id}/citations` | object (map) | `GeoCitationsPayload` | `features/geo/useGeoWorkspaceData.ts:117` |
| GET | `/geo/audits/{audit_id}/competitors` | object (map) | `GeoCompetitorsPayload` | `features/geo/useGeoWorkspaceData.ts:131` |
| GET | `/geo/audits/{audit_id}/entities` | object (map) | `GeoEntitiesPayload` | `features/geo/useGeoWorkspaceData.ts:124` |
| GET | `/geo/audits/{audit_id}/evidence` | object (map) | `GeoEvidencePayload` | `features/geo/useGeoWorkspaceData.ts:80` |
| GET | `/geo/audits/{audit_id}/findings` | object (map) | `GeoFindingsPayload` | `features/geo/useGeoWorkspaceData.ts:159` |
| GET | `/geo/audits/{audit_id}/platforms` | object (map) | `GeoPlatformsResponse` | `features/geo/useGeoWorkspaceData.ts:102` |
| GET | `/geo/audits/{audit_id}/prompts` | object (map) | `GeoPromptsResponse` | `features/geo/useGeoWorkspaceData.ts:110` |
| GET | `/geo/audits/{audit_id}/recommendations` | object (map) | `GeoRecommendationsPayload` | `features/geo/useGeoWorkspaceData.ts:152` |
| GET | `/geo/audits/{audit_id}/responses` | object (map) | `GeoResponsesPayload` | `features/geo/useGeoWorkspaceData.ts:94` |
| GET | `/geo/audits/{audit_id}/sources` | object (map) | `GeoSourcesPayload` | `features/geo/useGeoWorkspaceData.ts:138` |
| GET | `/geo/audits/{audit_id}/visibility` | object (map) | `GeoVisibilityPayload` | `features/geo/useGeoWorkspaceData.ts:87` |
| GET | `/geo/monitoring/alerts` | object (map) | `GeoAlertsPayload` | `features/geo/useGeoWorkspaceData.ts:173` |
| GET | `/geo/monitoring/history` | object (map) | `GeoHistoryPayload` | `features/geo/useGeoWorkspaceData.ts:166` |
| GET | `/geo/monitoring/schedules` | object (map) | `GeoSchedulesPayload` | `features/geo/useGeoWorkspaceData.ts:180` |

### Integration Hub (16)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/integrations/admin/platform` | object (map) | `PlatformHealth` | `features/admin/AdminIntegrationsPage.tsx:41` |
| POST | `/integrations/admin/platform/{provider}/probe` | object (map) | — | `features/admin/AdminIntegrationsPage.tsx:46` |
| GET | `/integrations/catalog` | object (map) | `Catalog` | `api/integrations.ts:144` |
| GET | `/integrations/connections` | object (map) | `{ connections: Connection[] }` | `api/integrations.ts:145` |
| POST | `/integrations/connections` | object (map) | `{ connection: Connection; verification: Verification }` | `api/integrations.ts:147` |
| DELETE | `/integrations/connections/{integration_id}` | object (map) | `{ deleted: boolean; provider_revocation: string }` | `api/integrations.ts:156` |
| PUT | `/integrations/connections/{integration_id}/credentials` | object (map) | `{ connection: Connection; verification: Verification }` | `api/integrations.ts:152` |
| GET | `/integrations/connections/{integration_id}/data` | object (map) | `{ connection: Connection; data: DataPull }` | `api/integrations.ts:163` |
| POST | `/integrations/connections/{integration_id}/test` | object (map) | `{ connection: Connection; verification: Verification }` | `api/integrations.ts:149` |
| GET | `/integrations/github-app/start` | object (map) | `OAuthStart` | `api/integrations.ts:164` |
| POST | `/integrations/indexnow/generate-key` | object (map) | `IndexNowKey` | `api/integrations.ts:166` |
| GET | `/integrations/oauth/{provider}/start` | object (map) | `OAuthStart` | `api/integrations.ts:158` |
| GET | `/integrations/usage` | object (map) | `UsageSummary` | `api/integrations.ts:159` |
| PUT | `/integrations/usage/budgets` | object (map) | `{ budgets: UsageBudget[] }` | `api/integrations.ts:160` |
| DELETE | `/integrations/usage/budgets/{budget_id}` | 204 No Content | `void` | `api/integrations.ts:161` |
| GET | `/integrations/usage/ledger` | JSON (no response model declared) | — | `features/integrations/UsagePanel.tsx:151` |

### Keyword Intelligence & SERP Tracking (2)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/intelligence/keywords` | list of `TrackedKeyword` | `TrackedKeywordItem[]` | `features/seo/useSeoWorkspaceData.ts:95` |
| GET | `/intelligence/keywords/movement-summary` | `KeywordMovementSummary` {total_tracked, improved_count, declined_count, stable_count, top_3_count, top_10_count, page_1_breakouts, signifi… | `KeywordMovementSummary` | `features/seo/useSeoWorkspaceData.ts:102` |

### Managed Agency Fulfillment Desk (4)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/agency-desk/portal/{share_token}` | JSON (no response model declared) | `{ packet: PortalPacket }` | `features/remediation/ClientApprovalPortalPage.tsx:34` |
| POST | `/agency-desk/portal/{share_token}/decide` | JSON (no response model declared) | `{ packet: PortalPacket; cascaded_approvals: { patches: number; content_items: number } }` | `features/remediation/ClientApprovalPortalPage.tsx:42` |
| GET | `/agency-desk/queue` | JSON (no response model declared) | `{ summary: Record<string, number>; packets: ApprovalPacket[] }` | `features/remediation/AgencyDeskPanel.tsx:35` |
| POST | `/agency-desk/{analysis_id}/packets` | JSON (no response model declared) | `{ packet: ApprovalPacket }` | `features/remediation/AgencyDeskPanel.tsx:42` |

### Module Reports (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/reports/modules/{module}` | JSON (no response model declared) | — | `components/reports/ModuleReportButton.tsx:15` |

### Off-Page Authority & AI Citation Campaigns (5)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/authority-growth/targets/{campaign_id}/pitch` | JSON (no response model declared) | — | `features/remediation/AuthorityCampaignsPanel.tsx:44` |
| POST | `/authority-growth/targets/{campaign_id}/status` | JSON (no response model declared) | — | `features/remediation/AuthorityCampaignsPanel.tsx:56` |
| GET | `/authority-growth/{analysis_id}` | JSON (no response model declared) | `{ summary: Record<string, number>; targets: AuthorityTarget[] }` | `features/remediation/AuthorityCampaignsPanel.tsx:28` |
| GET | `/authority-growth/{analysis_id}/export.csv` | JSON (no response model declared) | — | `features/remediation/AuthorityCampaignsPanel.tsx:101` |
| POST | `/authority-growth/{analysis_id}/seed` | JSON (no response model declared) | — | `features/remediation/AuthorityCampaignsPanel.tsx:35` |

### Openapi.Json (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/openapi.json (root, outside /api/v1)` | (not in OpenAPI schema) | — | `features/integrations/IntegrationsWorkspacePage.tsx:135` |

### Organizations (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/orgs/me` | JSON (no response model declared) | `OrgPayload` | `features/organisation/OrganisationWorkspacePage.tsx:23` |

### Outcome Tracking (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/outcomes/{analysis_id}` | JSON (no response model declared) | `Record<string, unknown>` | `features/dashboard/DashboardSubPages.tsx:379` |

### Payments & Pricing (3)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| POST | `/payments/create-order` | `OrderResponse` {order_id, amount_inr, amount_paise, currency, key_id, plan_id, plan_name, target_url, is_test_mode, gst_amount_inr, +4 mor… | `{ order_id: string; total_amount_inr: number; plan_name: string }` | `features/billing/BillingWorkspacePage.tsx:47` |
| GET | `/payments/credits/balance` | JSON (no response model declared) | `{ credits?: number; balance?: number }` | `features/audits/NewAuditWizardPage.tsx:66`, `features/billing/BillingWorkspacePage.tsx:26` |
| GET | `/payments/plans` | JSON (no response model declared) | `PlansResponse` | `features/billing/BillingWorkspacePage.tsx:32` |

### Platform Meta & Governance (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/meta/scoring-rubric` | JSON (no response model declared) | `Record<string, unknown>` | `features/tools/RubricPage.tsx:10` |

### Progressive Reports (2)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/analyses/{analysis_id}/phases/{phase_id}/pdf` | JSON (no response model declared) | — | `features/deliverables/DeliverablesWorkspacePage.tsx:210`, `features/deliverables/DeliverablesWorkspacePage.tsx:219` |
| GET | `/analyses/{analysis_id}/reports/catalog` | JSON (no response model declared) | `ReportCatalogResponse` | `features/deliverables/DeliverablesWorkspacePage.tsx:40` |

### Projects (97)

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
| GET | `/projects/{project_id}/backlinks/audit` | object (map) | `BacklinkAuditPayload` | `features/projects/api.ts:1162` |
| PUT | `/projects/{project_id}/backlinks/decisions` | object (map) | `{ decisions: Record<string, BacklinkDecision> }` | `features/projects/api.ts:1171` |
| GET | `/projects/{project_id}/backlinks/disavow.txt` | JSON (no response model declared) | — | `features/backlink-research/BacklinkResearchPage.tsx:218` |
| POST | `/projects/{project_id}/backlinks/gap` | object (map) | `BacklinkGapPayload` | `features/projects/api.ts:1155` |
| GET | `/projects/{project_id}/backlinks/list` | object (map) | `{ status: string; reason: string \| null; rows: BacklinkRow[]; total_count: number \| nu… | `features/projects/api.ts:1147` |
| GET | `/projects/{project_id}/backlinks/referring-domains` | object (map) | `{ status: string; reason: string \| null; rows: ReferringDomainRow[]; total_count: numbe… | `features/projects/api.ts:1137` |
| GET | `/projects/{project_id}/backlinks/summary` | object (map) | `BacklinkSummaryPayload` | `features/projects/api.ts:1127` |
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
| POST | `/projects/{project_id}/gbp/changes` | object (map) | `GbpChange` | `features/projects/api.ts:1415` |
| POST | `/projects/{project_id}/gbp/changes/{change_id}/approve` | object (map) | `GbpChange` | `features/projects/api.ts:1416`, `features/projects/api.ts:1418` |
| POST | `/projects/{project_id}/gbp/changes/{change_id}/publish` | object (map) | `GbpChange` | `features/projects/api.ts:1418` |
| POST | `/projects/{project_id}/gbp/changes/{change_id}/reject` | object (map) | `GbpChange` | `features/projects/api.ts:1417`, `features/projects/api.ts:1418` |
| POST | `/projects/{project_id}/gbp/changes/{change_id}/rollback` | object (map) | `GbpChange` | `features/projects/api.ts:1418` |
| POST | `/projects/{project_id}/gbp/changes/{change_id}/submit` | object (map) | `GbpChange` | `features/projects/api.ts:1418` |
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
| POST | `/projects/{project_id}/keywords/strategy` | object (map) | `StrategyPayload` | `features/projects/api.ts:973` |
| PUT | `/projects/{project_id}/layout` | object (map) | `{ widgets: LayoutWidget[] }` | `features/projects/api.ts:281` |
| POST | `/projects/{project_id}/local/geogrid` | object (map) | `GeoGrid` | `features/local/LocalWorkspacePage.tsx:65` |
| GET | `/projects/{project_id}/local/overview` | object (map) | `LocalOverview` | `features/local/LocalWorkspacePage.tsx:60` |
| POST | `/projects/{project_id}/markets` | object (map) | `Project` | `features/projects/api.ts:267` |
| DELETE | `/projects/{project_id}/markets/{market_id}` | object (map) | `Project` | `features/projects/api.ts:272` |
| POST | `/projects/{project_id}/markets/{market_id}/default` | object (map) | `Project` | `features/projects/api.ts:270` |
| GET | `/projects/{project_id}/media` | object (map) | `MediaReport` | `features/projects/api.ts:1509` |
| POST | `/projects/{project_id}/media/check` | object (map) | `{ status: string; found: number; new: number; reason?: string }` | `features/projects/api.ts:1519` |
| GET | `/projects/{project_id}/monitoring` | object (map) | `MonitorSettings` | `features/projects/api.ts:686` |
| PUT | `/projects/{project_id}/monitoring` | object (map) | `MonitorSettings` | `features/projects/api.ts:695` |
| POST | `/projects/{project_id}/monitoring/test-webhook` | object (map) | `{ status: string; error?: string \| null }` | `features/projects/api.ts:701` |
| GET | `/projects/{project_id}/pr/prospects` | object (map) | `PrProspectsPayload` | `features/projects/api.ts:1449` |
| POST | `/projects/{project_id}/pr/prospects/add` | object (map) | `{ analysis_id: string; created: unknown[]; skipped: string[] }` | `features/projects/api.ts:1466` |
| POST | `/projects/{project_id}/pr/prospects/discover` | object (map) | `PrProspectsPayload` | `features/projects/api.ts:1457` |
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

### Radar & Monthly Pulse (2)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/radar/subscriptions` | list of `RadarSubscription` | `RadarSubscription[]` | `features/intelligence/IntelligenceWorkspacePage.tsx:90` |
| POST | `/radar/subscriptions/{subscription_id}/pulse` | `RadarDiffResult` {diff_id, subscription_id, domain, timestamp, previous_run_id, current_run_id, score_deltas, current_scores, dom_changes,… | `unknown` | `features/intelligence/IntelligenceWorkspacePage.tsx:130` |

### Recurring Audits (3)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/recurring-audits` | JSON (no response model declared) | `{ schedules: RecurringAudit[] }` | `features/intelligence/IntelligenceWorkspacePage.tsx:83` |
| POST | `/recurring-audits` | JSON (no response model declared) | — | `features/intelligence/IntelligenceWorkspacePage.tsx:110` |
| DELETE | `/recurring-audits/{schedule_id}` | 204 No Content | — | `features/intelligence/IntelligenceWorkspacePage.tsx:122` |

### Remediation & Universal Patches (16)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/remediation/addons` | JSON (no response model declared) | `{ addons: ExecutionAddon[]; credit_balance: number }` | `features/billing/BillingWorkspacePage.tsx:39` |
| GET | `/remediation/download-pack/{analysis_id}` | JSON (no response model declared) | — | `features/remediation/RemediationWorkspacePage.tsx:335` |
| GET | `/remediation/growth-board/{analysis_id}` | JSON (no response model declared) | `GrowthBoardLite`, `GrowthBoardResponse` | `features/dashboard/ValueLoopPanel.tsx:47`, `features/remediation/MonthlyGrowthBoard.tsx:160` |
| POST | `/remediation/outcomes/{job_id}/run` | JSON (no response model declared) | — | `features/remediation/MonthlyGrowthBoard.tsx:165` |
| GET | `/remediation/patches/{analysis_id}` | `PatchesResponse` {analysis_id, total_patches, safe_auto_count, human_approval_count, developer_required_count, patches, diff_summaries, pr… | `PatchesResponse \| PatchLite[]`, `PatchesResponse \| RemediationPatch[]` | `features/dashboard/ValueLoopPanel.tsx:42`, `features/remediation/RemediationWorkspacePage.tsx:162` |
| POST | `/remediation/patches/{patch_id}/apply` | JSON (no response model declared) | `{ message?: string }` | `features/remediation/RemediationWorkspacePage.tsx:195`, `features/remediation/RemediationWorkspacePage.tsx:200`, `features/remediation/RemediationWorkspacePage.tsx:202` |
| POST | `/remediation/patches/{patch_id}/approve` | `RemediationPatch` {patch_id, finding_id, title, category, risk_level, target_url, target_file, operation, before_snippet, after_snippet, +… | `{ message?: string }` | `features/remediation/RemediationWorkspacePage.tsx:195`, `features/remediation/RemediationWorkspacePage.tsx:200`, `features/remediation/RemediationWorkspacePage.tsx:202` |
| POST | `/remediation/patches/{patch_id}/assign` | `RemediationPatch` {patch_id, finding_id, title, category, risk_level, target_url, target_file, operation, before_snippet, after_snippet, +… | `{ message?: string }` | `features/remediation/RemediationWorkspacePage.tsx:195`, `features/remediation/RemediationWorkspacePage.tsx:200`, `features/remediation/RemediationWorkspacePage.tsx:202` |
| POST | `/remediation/patches/{patch_id}/preview` | JSON (no response model declared) | `PreviewResponse`, `{ message?: string }` | `features/remediation/RemediationWorkspacePage.tsx:195`, `features/remediation/RemediationWorkspacePage.tsx:200`, `features/remediation/RemediationWorkspacePage.tsx:202` +1 more |
| POST | `/remediation/patches/{patch_id}/reject` | `RemediationPatch` {patch_id, finding_id, title, category, risk_level, target_url, target_file, operation, before_snippet, after_snippet, +… | `{ message?: string }` | `features/remediation/RemediationWorkspacePage.tsx:195`, `features/remediation/RemediationWorkspacePage.tsx:200`, `features/remediation/RemediationWorkspacePage.tsx:202` |
| POST | `/remediation/patches/{patch_id}/rollback` | JSON (no response model declared) | `{ message?: string }` | `features/remediation/RemediationWorkspacePage.tsx:195`, `features/remediation/RemediationWorkspacePage.tsx:200`, `features/remediation/RemediationWorkspacePage.tsx:202` |
| POST | `/remediation/patches/{patch_id}/verify` | `VerificationResult` {patch_id, target_url, is_resolved, verified_at, details, status, before_score, after_score, score_delta, live_at} | `{ message?: string }` | `features/remediation/RemediationWorkspacePage.tsx:195`, `features/remediation/RemediationWorkspacePage.tsx:200`, `features/remediation/RemediationWorkspacePage.tsx:202` |
| POST | `/remediation/sprints` | JSON (no response model declared) | — | `features/remediation/RemediationWorkspacePage.tsx:224` |
| GET | `/remediation/sprints/{analysis_id}` | JSON (no response model declared) | `SprintsResponse` | `features/remediation/RemediationWorkspacePage.tsx:168` |
| POST | `/remediation/sprints/{sprint_id}/deploy` | JSON (no response model declared) | `{ summary?: { message?: string } }` | `features/remediation/RemediationWorkspacePage.tsx:239` |
| POST | `/remediation/verify-all/{analysis_id}` | list of `RemediationVerificationReport` | — | `features/remediation/RemediationWorkspacePage.tsx:249` |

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

### SEO Unified API (6)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/seo/audits/{audit_id}` | object (map) | `SeoEngineOverview` | `features/seo/useSeoWorkspaceData.ts:53` |
| GET | `/seo/audits/{audit_id}/findings` | object (map) | `SeoEngineFindingsResponse` | `features/seo/useSeoWorkspaceData.ts:67` |
| GET | `/seo/audits/{audit_id}/history` | object (map) | `SeoHistoryResponse` | `features/seo/useSeoWorkspaceData.ts:140` |
| GET | `/seo/audits/{audit_id}/recommendations` | object (map) | `SeoRecommendationsResponse` | `features/seo/useSeoWorkspaceData.ts:133` |
| GET | `/seo/audits/{audit_id}/scores` | object (map) | `SeoScorecard` | `features/seo/useSeoWorkspaceData.ts:60` |
| GET | `/seo/audits/{audit_id}/urls` | object (map) | `SeoUrlsResponse` | `features/seo/useSeoWorkspaceData.ts:75` |

### Strategic Commercial Intelligence (4)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/intelligence/agency` | JSON (no response model declared) | `Portfolio` | `features/organisation/ClientPortfolioPage.tsx:61` |
| POST | `/intelligence/agency/clients` | JSON (no response model declared) | `ClientRow` | `features/organisation/ClientPortfolioPage.tsx:64` |
| DELETE | `/intelligence/agency/clients/{client_id}` | JSON (no response model declared) | — | `features/organisation/ClientPortfolioPage.tsx:67` |
| POST | `/intelligence/agency/clients/{client_id}/restore` | JSON (no response model declared) | — | `features/organisation/ClientPortfolioPage.tsx:68` |

### Streaming (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/analyses/{analysis_id}/stream` | JSON (no response model declared) | — | `features/live-audit/hooks/useLiveAuditSession.ts:133` |

### System (1)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/system/overview` | JSON (no response model declared) | `Record<string, unknown>` | `features/admin/AdminWorkspacePage.tsx:17` |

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

### Workflows (13)

| Method | Path | Output | Frontend expects | Called from |
|---|---|---|---|---|
| GET | `/projects/{project_id}/workflows` | JSON (no response model declared) | `{ workflows: Workflow[] }` | `features/workflows/api.ts:86` |
| POST | `/projects/{project_id}/workflows` | JSON (no response model declared) | `{ id: string }, Workflow`, `{ id: string; decision: string }` | `features/workflows/LibraryViews.tsx:21`, `features/workflows/LibraryViews.tsx:24`, `features/workflows/LibraryViews.tsx:91` +1 more |
| GET | `/projects/{project_id}/workflows/meta` | JSON (no response model declared) | `Meta` | `features/workflows/api.ts:85` |
| GET | `/projects/{project_id}/workflows/templates` | JSON (no response model declared) | `{ templates: Template[] }` | `features/workflows/api.ts:88` |
| DELETE | `/projects/{project_id}/workflows/templates/{template_id}` | JSON (no response model declared) | `{ id: string }` | `features/workflows/LibraryViews.tsx:90` |
| GET | `/projects/{project_id}/workflows/{workflow_id}` | JSON (no response model declared) | `Workflow` | `features/workflows/api.ts:87` |
| PUT | `/projects/{project_id}/workflows/{workflow_id}` | JSON (no response model declared) | `Workflow`, `void, Workflow` | `features/workflows/Builder.tsx:120`, `features/workflows/LibraryViews.tsx:143` |
| GET | `/projects/{project_id}/workflows/{workflow_id}/audit` | JSON (no response model declared) | `{ audit: AuditRow[] }` | `features/workflows/api.ts:96` |
| POST | `/projects/{project_id}/workflows/{workflow_id}/publish` | JSON (no response model declared) | `void, Workflow` | `features/workflows/Builder.tsx:121` |
| POST | `/projects/{project_id}/workflows/{workflow_id}/runs` | JSON (no response model declared) | `{ id: string }, { run_id: string }`, `{ test: boolean }, { run_id: string }` | `features/workflows/Builder.tsx:122`, `features/workflows/LibraryViews.tsx:23` |
| POST | `/projects/{project_id}/workflows/{workflow_id}/save-as-template` | JSON (no response model declared) | `void` | `features/workflows/LibraryViews.tsx:89` |
| POST | `/projects/{project_id}/workflows/{workflow_id}/status` | JSON (no response model declared) | `{ id: string; status: string }` | `features/workflows/LibraryViews.tsx:22` |
| GET | `/projects/{project_id}/workflows/{workflow_id}/versions/{version}` | JSON (no response model declared) | — | `features/workflows/api.ts:69` |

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
| GET | `/external-authority/health` | Health |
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
