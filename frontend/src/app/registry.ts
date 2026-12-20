export type BackingStatus = 'B' | 'P' | 'G' | 'Local';
export type DeliveryPhase = 'P0' | 'P1' | 'P2' | 'P3' | 'P4' | 'P5' | 'P6' | 'P7';

export interface RouteRegistryEntry {
  path: string;
  title: string;
  description: string;
  group: string;
  status: BackingStatus;
  phase: DeliveryPhase;
  apiSource: string;
  staffOnly?: boolean;
  public?: boolean;
}

/**
 * Canonical route registry for Dristik Enterprise (P0–P7).
 * Static routes are strictly declared before dynamic :id routes.
 */
export const ROUTE_REGISTRY: RouteRegistryEntry[] = [
  // Module 01 — Overview & Command Center
  { path: '/dashboard', title: 'Command Center', description: 'Workspace-level operational snapshot and independent HonestScores.', group: 'overview', status: 'B', phase: 'P1', apiSource: 'GET /analyses, honest_scores, /workspaces/{id}/domains' },
  { path: '/seo/domain-overview', title: 'Domain Overview & Organic Research', description: 'Third-party organic/paid visibility, ranking keywords, competitor traffic estimates, and On-Page SEO Checker.', group: 'seo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/seo/*' },
  { path: '/seo/performance', title: 'Search Performance', description: 'Search Console and GA4 joined by page, with period comparison and rule-based opportunities.', group: 'seo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/search-performance' },
  { path: '/seo/keyword-research', title: 'Keyword Research', description: 'Keyword Overview, Keyword Magic and saved keywords (third-party estimates).', group: 'seo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/keywords/*' },
  { path: '/seo/position-tracking', title: 'Position Tracking', description: 'Scheduled live SERP checks, SERP features, AI Overview citations and competitor positions.', group: 'seo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/rankings' },
  { path: '/seo/backlink-research', title: 'Backlinks', description: 'Backlink inventory, referring domains, backlink gap prospects and audit with disavow decisions.', group: 'seo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/backlinks/*' },
  { path: '/geo/ai-overviews', title: 'AI Overviews & AI Mode', description: 'Google AI Overview presence and citations for tracked keywords, plus on-demand Google AI Mode checks.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/ai-search' },
  { path: '/geo/pr-prospects', title: 'AI PR prospects', description: 'Third-party sites cited by AI answers instead of you, and sites linking to competitors, ranked by evidence.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/pr/prospects' },
  { path: '/geo/outreach', title: 'Citation & PR Outreach', description: 'Prospect discovery from AI citation and backlink evidence, eight-factor scoring with documented selection reasons, campaign manager with recorded customer authorisation, evidence-validated drafts, approval queue, contact history, follow-ups, response tracking and publication/backlink/AI-citation verification.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/outreach/*' },
  { path: '/geo/media-monitoring', title: 'Media monitoring', description: 'Brand mentions across news, blogs and forums from a third-party web index, with provider sentiment estimates.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/media' },
  { path: '/geo/ai-visibility', title: 'AI Visibility Monitoring', description: 'Scheduled multi-engine prompt monitoring: mentions, share of voice, citations, competitors, history, geography and response evidence.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/ai-visibility/*' },
  { path: '/geo/brand-vault', title: 'Brand Knowledge Vault', description: 'Approved brand profile, knowledge documents and verified claims; FactCheck of every AI answer, contradiction and outdated-information alerts, and impersonation monitoring.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/brand-vault/*' },
  { path: '/geo/conversations', title: 'Conversations & Query Fanout', description: 'Multi-turn research journeys run with real conversation history, query fanout labelled engine-reported / observed / inferred, demand by class, competitor fanout and topic opportunities.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/journeys/*' },
  { path: '/geo/shopping', title: 'AI Shopping', description: 'Catalogue import, shopping questions on AI shopping surfaces, SKU-level visibility with evidence, product data health and Amazon listing analysis. Unexposed fields are UNOBSERVABLE.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/shopping/*' },
  { path: '/geo/agent-pages', title: 'Agent Pages', description: 'Compile pages into fact-preserving clean HTML, Markdown and JSON-LD; review, approve and publish versions; deliver them to verified AI crawlers at the CDN edge (Cloudflare, Fastly, Vercel, CloudFront) with parity, freshness and rollback.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/agent-pages/*' },
  { path: '/geo/readiness', title: 'AI Readiness & Citation Readiness', description: 'Grade real pages on crawlability, parseability, structured data, token efficiency, trust and quotability; bulk and draft grading with reproducible scores; per-prompt citation readiness against the pages engines actually cited; a citation model used only when validated; and an evidence-linked improvement queue.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/readiness/*' },
  { path: '/geo/ai-files', title: 'llms.txt & AI Robots', description: 'Generate /llms.txt and /llms-full.txt from ranked, reviewable pages; edit AI crawler policy per bot with syntax and conflict checks; deploy via Cloudflare Worker, GitHub PR, WordPress or your server; validate live files and roll back.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/ai-files/*' },
  { path: '/geo/ai-crawlers', title: 'AI Crawler Telemetry', description: 'Ingest Cloudflare Logpush, CloudFront, Fastly and Vercel logs; IP-verify AI crawlers against published ranges; classify intent with evidence; crawl, error and CDN analytics; URL explorer; alerts linked to source events.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/crawler-telemetry/*' },
  { path: '/geo/prompt-lab', title: 'Prompt Lab, Narratives & Shopping', description: 'Live AI prompt test lab, tracked prompts, narrative drivers, canonical brand facts, and shopping visibility.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/geo/*' },
  { path: '/geo/ai-traffic', title: 'AI Traffic & Revenue', description: 'Visits, conversions and revenue that AI assistants send to the site, from the first-party snippet.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/ai-traffic' },
  { path: '/geo/pages', title: 'Pages, Passages & Crawlers', description: 'Pages AI engines cite, passage citability, and AI crawler activity from access logs.', group: 'geo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/geo/pages, /ai-crawlers' },
  { path: '/content/studio', title: 'Content Optimizer & Decay', description: 'Live deterministic SEO & AI citability optimizer, draft linter, and GSC/GA4 content decay.', group: 'copywriting', status: 'B', phase: 'P1', apiSource: '/content-studio/*' },
  { path: '/bi', title: 'BI Explorer & Analyst', description: 'Composable BI over AI visibility, SEO, GEO and CRO/revenue data: documented metrics and dimensions, a visual query and chart builder, a conversational analyst with follow-ups and drill-down (no generated SQL; validated plans over tenant-scoped parameterised reads), saved reports, snapshot share links, CSV/JSON/PDF exports and query history.', group: 'reports', status: 'B', phase: 'P1', apiSource: '/bi/*, /projects/{id}/bi/*, /public/bi-reports/{token}' },
  { path: '/ask-ai', title: 'Ask AI', description: 'Project-aware conversational AI harness, dynamic interactive KPI/analytics/summary dashboard studio, specialist agent delegation, approval-gated operations, and proactive monitoring.', group: 'overview', status: 'B', phase: 'P1', apiSource: '/projects/{id}/ask-ai/*' },
  { path: '/agency/pitches', title: 'Agency Pitch Workspaces', description: 'Free seven-day prospect workspaces for agencies: permitted analyses only (AI and competitor visibility, SEO, GEO, citation and content opportunities, AI readiness, website intelligence), server-enforced prompt, engine, page, crawl, report, concurrency, cost and retention limits, white-label reports with expiring read-only links and PDF, automatic expiry and purge, and conversion to a customer workspace.', group: 'reports', status: 'B', phase: 'P1', apiSource: '/agency/*, /public/pitch-reports/{token}' },
  { path: '/content/geo-studio', title: 'GEO Content Studio', description: 'Research-first, brand-safe content in ten formats: evidence-aware generation, ten quality gates (SEO, GEO, citation readiness, Brand FactCheck, duplicate, evidence), review lifecycle with version history and attributed approvals, CMS publishing with preview, scheduling, verification and rollback, and performance feedback.', group: 'copywriting', status: 'B', phase: 'P1', apiSource: '/projects/{id}/studio/*' },
  { path: '/content/topics', title: 'Topic Finder', description: 'Subtopics, grouped questions, People Also Ask and ranking headlines for a topic, with site coverage.', group: 'copywriting', status: 'B', phase: 'P1', apiSource: '/projects/{id}/content/topics' },
  { path: '/content/youtube', title: 'YouTube SEO', description: 'YouTube keyword results, channel position and video optimisation checklist.', group: 'copywriting', status: 'B', phase: 'P1', apiSource: '/projects/{id}/youtube/*' },
  { path: '/local/profile-changes', title: 'Business Profile changes', description: 'Approval-gated Google Business Profile posts, description edits and review replies with verified publish and rollback.', group: 'seo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/gbp/*' },
  { path: '/local', title: 'Local SEO & Geo-Grid', description: 'Google Business Profile metrics, NAP listings, and 3x3/5x5/7x7 Map Rank Tracker.', group: 'seo', status: 'B', phase: 'P1', apiSource: '/projects/{id}/local/*' },
  { path: '/reports/builder', title: 'Custom Report Builder', description: 'Modular white-labeled report composer and scheduled email delivery.', group: 'reports', status: 'B', phase: 'P2', apiSource: '/projects/{id}/reports/custom*' },
  { path: '/projects', title: 'Projects', description: 'Project registry: domains, competitors, markets and brand profile.', group: 'overview', status: 'B', phase: 'P1', apiSource: 'GET/POST /projects' },
  { path: '/projects/:id', title: 'Project Settings', description: 'Domains, competitors, markets, brand and activity for one project.', group: 'overview', status: 'B', phase: 'P1', apiSource: '/projects/{id}, /competitors, /markets, /brand, /events' },
  { path: '/dashboard/portfolio', title: 'Domain Portfolio', description: 'Multi-domain health and historical delta comparison.', group: 'overview', status: 'B', phase: 'P1', apiSource: '/workspaces/{id}/domains, /history, /diff' },
  { path: '/dashboard/health', title: 'Five-Pillar Health Lanes', description: 'Technical, SEO, GEO, AEO, and CRO health breakdown.', group: 'overview', status: 'B', phase: 'P1', apiSource: 'category_scores, crawl_summary, google_performance, wcag_audit' },
  { path: '/dashboard/activity', title: 'Workspace Activity', description: 'Auditable chronological event timeline.', group: 'overview', status: 'P', phase: 'P1', apiSource: '/audit-logs, /analyses, /timeline, /connectors/audit-events' },
  { path: '/dashboard/priorities', title: 'Priorities Matrix', description: 'Impact vs effort decision prioritisation.', group: 'overview', status: 'B', phase: 'P1', apiSource: 'report.top_10_actions, findings, growth_opportunities' },
  { path: '/dashboard/score-trends', title: 'Score Trends', description: 'Longitudinal trends with formula-version continuity breaks.', group: 'overview', status: 'B', phase: 'P1', apiSource: '/workspaces/{id}/domains/{d}/history, /geo/trends, /aeo-analytics/history' },
  { path: '/dashboard/alerts', title: 'Alerts & Monitoring', description: 'Project alerts from stored audits, AI answers, Search Console and site traffic; rules, webhook and audit compare.', group: 'overview', status: 'B', phase: 'P1', apiSource: '/projects/{id}/alerts, /monitoring, /history/compare' },
  { path: '/dashboard/outcomes', title: 'Measured Outcomes & ROI', description: 'Measured outcomes and ROI assumptions.', group: 'overview', status: 'B', phase: 'P1', apiSource: 'GET /outcomes/{analysis_id}, /outcomes/benchmark/table' },

  // Module 02 — Audits (static before :id)
  { path: '/audits', title: 'Audits', description: 'Workspace audit lifecycle inventory.', group: 'audits', status: 'B', phase: 'P1', apiSource: 'GET /analyses' },
  { path: '/audits/new', title: 'New Audit Wizard', description: 'Six-step audit configuration with live quote and exact JSON preview.', group: 'audits', status: 'B', phase: 'P1', apiSource: 'POST /analyses, /payments/quote, /payments/tiers' },
  { path: '/audits/quick-scan', title: 'Quick Scan', description: 'Constrained sample audit with explicit coverage limits.', group: 'audits', status: 'B', phase: 'P1', apiSource: 'POST /analyses (quick preset)' },
  { path: '/audits/running', title: 'Running Audits', description: 'Live SSE monitoring of active audit runs.', group: 'audits', status: 'B', phase: 'P1', apiSource: 'GET /analyses?status=running, SSE /stream' },
  { path: '/audits/scheduled', title: 'Scheduled Audits', description: 'Recurring audit cadence management.', group: 'audits', status: 'B', phase: 'P5', apiSource: '/recurring-audits GET/POST/DELETE' },
  { path: '/audits/history', title: 'Audit History', description: 'Chronological domain run history.', group: 'audits', status: 'B', phase: 'P1', apiSource: 'GET /analyses' },
  { path: '/audits/compare', title: 'Compare Audits', description: 'Multi-audit score, finding, and evidence comparison.', group: 'audits', status: 'B', phase: 'P2', apiSource: '/audits/{id}/comparison, /findings/{base}/compare/{target}' },
  { path: '/audits/templates', title: 'Audit Presets', description: 'Client-side configuration presets (not stored on backend).', group: 'audits', status: 'G', phase: 'P1', apiSource: 'No templates API — client presets only' },
  { path: '/audits/:id/overview', title: 'Audit Overview', description: 'Canonical audit identity, manifest, and seal status.', group: 'audits', status: 'B', phase: 'P1', apiSource: '/audits/{id}, /analyses/{id}, /manifest, /coverage' },

  // Module 03 — Live Audit Studio & Execution
  { path: '/execution/:id', title: 'Live Audit Studio', description: 'Three-panel live execution, Playwright website inspector, and evidence panel.', group: 'execution', status: 'B', phase: 'P1', apiSource: '/analyses/{id}, SSE /stream, /events, /visuals' },
  { path: '/execution/:id/canvas', title: 'Pipeline Canvas', description: 'Interactive phase → step → agent canvas for one audit: run any phase, step or agent under DAG rules and inspect its input, prompt, model thinking, output and logs.', group: 'execution', status: 'B', phase: 'P1', apiSource: '/analyses/{id}/pipeline-canvas, /trace, /agents/{agent}/io, /agents/{agent}/run, /nodes/{node}/run-plan' },

  // Module 04 — AI Agents
  { path: '/agents/workflows', title: 'Workflows & Reasoning Agents', description: 'No-code marketing workflows: gallery, visual builder, agent configuration with permitted tools and limits, live execution monitor, node inspector, run history, approval inbox, cost dashboard and template manager; scheduled, manual and event-triggered runs with retries, checkpoints and resume.', group: 'agents', status: 'B', phase: 'P1', apiSource: '/projects/{id}/workflows*' },
  { path: '/agents', title: 'AI Agent Workforce', description: 'Audit-scoped agent overview and runtime counts.', group: 'agents', status: 'B', phase: 'P1', apiSource: '/analyses/{id}/agent-workforce, /capabilities' },
  { path: '/agents/directory', title: 'Agent Directory', description: 'Searchable audit-scoped agent directory.', group: 'agents', status: 'B', phase: 'P1', apiSource: 'Audit agent-workforce (no global catalog)' },
  { path: '/agents/orchestration', title: 'Orchestration Topology', description: 'Read-only stages, waves, and agent DAG.', group: 'agents', status: 'B', phase: 'P1', apiSource: '/analyses/{id}/graph' },
  { path: '/agents/pipeline-canvas', title: 'Pipeline Canvas', description: 'Interactive phase → step → agent canvas for the active audit: run nodes under DAG rules and inspect input, prompt, thinking, output and logs.', group: 'agents', status: 'B', phase: 'P1', apiSource: '/analyses/{id}/pipeline-canvas, /trace' },
  { path: '/agents/failures', title: 'Agent Failures', description: 'Triage failed and unavailable agents.', group: 'agents', status: 'B', phase: 'P1', apiSource: 'agent_calls errors, unavailable_reason' },
  { path: '/agents/verification', title: 'Adversarial Verification', description: 'Reviewed, demoted, and held findings.', group: 'agents', status: 'B', phase: 'P2', apiSource: 'adversarial_reviewed, held_from_executive' },
  { path: '/agents/providers', title: 'AI Providers', description: 'Provider validation, test-message, and credential lifecycle.', group: 'agents', status: 'B', phase: 'P1', apiSource: '/connect/providers, /connect/ai-connections' },

  // Module 05 & 13 — Reports & Deliverables (static BEFORE :id)
  { path: '/reports', title: 'Report Library', description: 'Workspace audit deliverables and publication status.', group: 'reports', status: 'B', phase: 'P4', apiSource: '/analyses, /audits/{id}/reports' },
  { path: '/reports/catalog', title: 'Report Catalog', description: 'Available report types and chapters.', group: 'reports', status: 'B', phase: 'P4', apiSource: '/analyses/{id}/reports/catalog' },
  { path: '/reports/generate', title: 'Generate Deliverable', description: 'Controlled report generation with quote confirmation.', group: 'reports', status: 'B', phase: 'P4', apiSource: 'POST audit/pillar report generation' },
  { path: '/reports/:id', title: 'Audit Report Workspace', description: 'Executive landing, HonestScores, integrity strip, and AI status.', group: 'reports', status: 'B', phase: 'P2', apiSource: '/analyses/{id}/report' },

  // Module 06 — Findings & Evidence
  { path: '/findings', title: 'Findings Explorer', description: 'Forensic virtualised findings table with 15-section drawer.', group: 'findings', status: 'B', phase: 'P2', apiSource: '/analyses/{id}/findings, /audits/{id}/findings' },
  { path: '/findings/critical', title: 'Critical Findings', description: 'Risk-first critical severity triage.', group: 'findings', status: 'B', phase: 'P2', apiSource: 'Findings filtered severity=CRITICAL' },
  { path: '/findings/verification', title: 'Verification Funnel', description: 'Evidence verification lifecycle.', group: 'findings', status: 'B', phase: 'P2', apiSource: 'verification_status, retest endpoints' },
  { path: '/findings/hypotheses', title: 'Exploratory Hypotheses', description: 'Hypotheses strictly separated from confirmed findings.', group: 'findings', status: 'B', phase: 'P2', apiSource: 'exploratory_hypotheses, hypotheses_matrix' },
  { path: '/findings/:id', title: 'Finding Forensic Detail', description: 'Full-page 15-section forensic finding record.', group: 'findings', status: 'B', phase: 'P2', apiSource: 'GET /findings/{finding_id}' },
  { path: '/evidence', title: 'Evidence Library', description: 'First-class forensic evidence records and hashes.', group: 'findings', status: 'B', phase: 'P2', apiSource: '/audits/{id}/evidence, /evidence-explorer' },
  { path: '/evidence/graph', title: 'Evidence Graph', description: 'Evidence, claim, finding, and score lineage graph.', group: 'findings', status: 'B', phase: 'P2', apiSource: '/analyses/{id}/evidence-graph' },
  { path: '/evidence/contradictions', title: 'Contradictions', description: 'Side-by-side conflicting evidence inspector.', group: 'findings', status: 'B', phase: 'P2', apiSource: 'ContradictionReport' },
  { path: '/evidence/integrity', title: 'Evidence Integrity', description: 'Hash verification and repair log.', group: 'findings', status: 'B', phase: 'P2', apiSource: 'evidence_integrity, integrity_repairs_log' },

  // Modules 07–14 Entry Surfaces (expanded in P3–P5)
  { path: '/seo', title: 'SEO Intelligence', description: 'Core Report vs SEO Engine workspace.', group: 'seo', status: 'B', phase: 'P3', apiSource: 'Report SEO category_scores, /seo/audits/{id}/scores' },
  { path: '/geo', title: 'GEO Intelligence', description: 'Separate Readiness vs Observed AI Visibility workspace.', group: 'geo', status: 'B', phase: 'P3', apiSource: '/geo/audits/{id}/{scores,visibility,responses,platforms,prompts,citations,entities,competitors,sources,bundle,recommendations,findings,evidence}, /geo/monitoring/{history,alerts,schedules}' },
  { path: '/aeo', title: 'AEO Intelligence', description: 'Answerability, questions, snippets, and schema workspace.', group: 'aeo', status: 'B', phase: 'P3', apiSource: '/reports/{id}/aeo-report, aeo-analytics' },
  { path: '/cro', title: 'CRO & Conversion', description: 'Funnels, journeys, CTAs, forms, WCAG, and experiments.', group: 'cro', status: 'B', phase: 'P3', apiSource: '/cro/audits, /enterprise/cro/*' },
  { path: '/copywriting', title: 'Copywriting Intelligence', description: 'Section-by-section AI copy grounded in SEO, AEO, GEO, CRO and competitor findings.', group: 'copywriting', status: 'B', phase: 'P3', apiSource: '/analyses/{id}/report → page_reports[].copywriting' },
  { path: '/competitors', title: 'Competitor Intelligence', description: 'Confirmed rivals, benchmarks, and bakeoffs.', group: 'competitors', status: 'B', phase: 'P3', apiSource: '/intelligence/competitors*' },
  { path: '/remediation', title: 'Remediation Command Centre', description: 'Findings to tasks, patches, approvals, and retests.', group: 'remediation', status: 'B', phase: 'P4', apiSource: '/remediation/patches/{analysis_id}' },
  { path: '/intelligence', title: 'Continuous Intelligence & Radar', description: 'Ongoing monitoring, radar diffs, and external authority.', group: 'intelligence', status: 'P', phase: 'P5', apiSource: 'continuous, radar, external-authority, performance-data' },

  // Module 15 — Integrations, Copilot, Organisation, Billing, Admin, Public
  { path: '/platform', title: 'Platform: Usage, Executions & Evidence', description: 'AI usage and cost per feature, workflow and execution (billed vs estimated) with budgets and job quotas; every background execution with cancel, retry and dead letters; the Evidence Explorer tracing any value to its original evidence with its classification; data-health checks; the unified entity model.', group: 'integrations', status: 'B', phase: 'P6', apiSource: '/platform/*' },
  { path: '/integrations/center', title: 'Enterprise Integrations Center', description: 'Adobe Analytics, HubSpot, Salesforce, Slack and monday.com connections with a verified lifecycle (connect, authenticate, validate, discover, sync, monitor, refresh, disconnect) and honest statuses; Slack alerts and scheduled reports; monday.com tasks; Looker Studio, Power BI and Tableau (OData) feeds; a read-only MCP server with OAuth 2.0 and API keys; connected clients, permissions, export and security logs.', group: 'integrations', status: 'B', phase: 'P6', apiSource: '/integrations-center/*, /bi-feeds/v1/*, /mcp, /oauth2/*' },
  { path: '/integrations', title: 'Integrations', description: 'Connector registry and connected services.', group: 'integrations', status: 'B', phase: 'P6', apiSource: '/connectors/registry, /connectors' },
  { path: '/copilot', title: 'Audit Copilot', description: 'Audit-grounded AI Q&A with evidence citations.', group: 'integrations', status: 'B', phase: 'P6', apiSource: 'POST /analyses/{id}/copilot' },
  { path: '/tools', title: 'Standalone Tools', description: 'SEO and GEO standalone utilities.', group: 'integrations', status: 'B', phase: 'P3', apiSource: '/tools/*' },
  { path: '/organisation', title: 'Organisation', description: 'Organisation identity, workspaces, and role governance.', group: 'organisation', status: 'B', phase: 'P6', apiSource: '/orgs/me' },
  { path: '/organisation/sso', title: 'SSO & SCIM Provisioning', description: 'SAML 2.0 SSO identity provider configuration and SCIM 2.0 user/group provisioning.', group: 'organisation', status: 'B', phase: 'P6', apiSource: '/auth/saml/*, /orgs/scim*, /scim/v2/*' },
  { path: '/billing', title: 'Billing & Credits', description: 'Plan, credit balance, and payment configuration.', group: 'organisation', status: 'B', phase: 'P7', apiSource: '/payments/config, /payments/credits/balance' },
  { path: '/admin', title: 'Staff Administration', description: 'Staff-only platform health and operations.', group: 'admin', status: 'B', phase: 'P7', apiSource: '/system/overview', staffOnly: true },

  // Public / Auth
  { path: '/login', title: 'Sign In', description: 'HttpOnly cookie authentication.', group: 'public', status: 'B', phase: 'P0', apiSource: 'POST /auth/login', public: true },
  { path: '/signup', title: 'Sign Up', description: 'Create organisation and user account.', group: 'public', status: 'B', phase: 'P7', apiSource: 'POST /auth/signup', public: true },
  { path: '/grader', title: 'Public Domain Grader', description: 'Public domain check with real measured signals only.', group: 'public', status: 'B', phase: 'P7', apiSource: 'POST /public/grade', public: true },
  { path: '/llms-txt', title: 'Public llms.txt Generator', description: 'Free rate-limited llms.txt generator from live homepage and sitemap.', group: 'public', status: 'B', phase: 'P7', apiSource: 'POST /public/llms-txt', public: true },
  { path: '/rubric', title: 'Scoring Rubric', description: 'Public scoring methodology and rubric.', group: 'public', status: 'B', phase: 'P3', apiSource: 'GET /meta/scoring-rubric', public: true },
];
