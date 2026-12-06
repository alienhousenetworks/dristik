# Semrush (All 10 Toolkits) vs. Dristik — Exhaustive Feature & Gap Analysis

**Date:** 2026-12-06  
**Sources:**
- **Semrush (`semrush.com/home/`):** Direct inspection of all 8 uploaded Semrush 2026 dashboard screenshots (`SEO`, `AI Visibility`, `Traffic & Market`, `Local`, `Content`, left-rail toolkits) supplemented by Semrush official documentation (`semrush.com/features`, `semrush.com/kb`) for unexpanded toolkits (`AI PR`, `Ad`, `Social`, `Reports`, `Apps`).
- **Dristik (`dristik/`):** Direct code-level verification across `dristik/backend/app/`, `dristik/frontend/src/`, and `dristik/docs/ENTERPRISE_REMEDIATION_PLAN.md`.

---

## Status Legend

- **`DRISTIK LEADS`** — Dristik is deeper, more verifiable, or offers capabilities Semrush does not have.
- **`PARITY`** — Comparable capability exists in both Dristik backend and frontend.
- **`BACKEND ONLY (UI LAG)`** — Already implemented in `dristik/backend/app/`, but missing or stubbed (`NOT_CONFIGURED`) in `dristik/frontend/src/`.
- **`API-BUILDABLE GAP`** — Missing today, but achievable at Semrush-level by extending Dristik's existing DataForSEO (`resolve_dataforseo_credentials`), Google OAuth, or LLM pipelines.
- **`PROPRIETARY MOAT / YAGNI`** — Depends on Semrush's proprietary multi-billion-row clickstream/ad-spy crawl panel or falls outside Dristik's core Search + AI + CRO + Execution wedge; better handled via third-party estimates or intentionally skipped.

---

## Executive Summary Scorecard (All 10 Semrush Toolkits)

| # | Semrush Toolkit | Dristik Current Coverage | Can Dristik Match Semrush? | Strategic Recommendation |
|---|---|---|---|---|
| 1 | **Global Shell & Domain Dashboard** | Partial (separate pages, 6-step wizard) | **100% Yes** (pure UX/API wiring) | **P0 — Build immediately** |
| 2 | **AI Visibility Toolkit (`AI`)** | Strong backend, partial UI | **100% Yes + Surpass** | **P0 — Core wedge** |
| 3 | **SEO Toolkit (`SEO`)** | Technical audit leads; research/gaps lag | **~85% Yes** (via DataForSEO Labs + Backlinks + GSC) | **P1 — High ROI** |
| 4 | **Traffic & Market (`Traffic & Market`)** | AI referral SDK leads; competitor traffic lags | **~65% Yes** (GA4 + SDK for owned; DataForSEO for rivals) | **P1 — Focus on AI Traffic + Rival Est.** |
| 5 | **Local Toolkit (`Local`)** | Minimal (`local_seo` analyzer + GBP slot) | **~90% Yes** (DataForSEO Business Data/Maps + GBP API) | **P1 — Strong agency value** |
| 6 | **Content Toolkit (`Content`)** | `ContentStudioPipeline` exists; lacks live optimizer | **100% Yes + Surpass** (citability + JSON-LD) | **P1 — Package existing engine** |
| 7 | **AI PR Toolkit (`AI PR`)** | Manual Kanban (`AuthorityCampaignEngine`) | **~85% Yes** (auto-seed from AI-cited sources; PR DB optional) | **P1 — High GEO synergy** |
| 8 | **Reports (`My Reports`)** | **Dristik leads on depth** (5 Books + `.pptx`), lags on custom drag-and-drop builder | **100% Yes** | **P2 — Add custom report builder + schedules** |
| 9 | **Social Toolkit (`Social`)** | Not built (only `sameAs` handle checks) | **Partial** (skip full social scheduler — YAGNI) | **Skip full Social Poster; keep Entity/YouTube VSO** |
| 10 | **Advertising (`Ad`) & App Center (`Apps`)** | Not built (`Ad`); MCP/Connectors exist (`Apps`) | **No / YAGNI** (proprietary ad-spy panel) | **Skip `Ad` spy; expand MCP/Connector Hub instead** |

---

## Toolkit 1: Global Shell, Onboarding & Domain Dashboard

*Observed in Semrush Screenshots 1–3 (`SEO Dashboard: www.alienhousenetworks.com`).*

| Semrush Feature | Dristik Actual State | Status | Gap & How to Close |
|---|---|---|---|
| **Global `"Enter website or keyword"` Instant Bar** + Country Switcher (`Worldwide / US / UK`) | No global instant-analyze bar; requires `/audits/new` 6-step wizard (`NewAuditWizardPage.tsx`) | `API-BUILDABLE GAP` | Add top-bar quick-analyze input + country selector routing to domain overview or Keyword Overview |
| **4-Step Guided Setup Banner** (`Domain → Brand Profile → Focus Areas → Competitors`) | Brand/competitor setup is buried under `/integrations` and wizard steps | `BACKEND ONLY (UI LAG)` | Wire 4-step checklist banner in `CommandCenterPage.tsx` to existing `/external-authority/brand` and `/external-authority/competitors` |
| **Unified 5-Card Top KPI Strip** (`Organic Traffic`, `Authority Score`, `AI Visibility`, `Mentions [ChatGPT / AI Overview / AI Mode / Gemini]`, `Site Health`) | `CommandCenterPage.tsx` shows 4 `ScoreRing` cards (Human UX, Google Search, AI Readiness, AI Visibility Live) without inline per-engine mention breakdown or backlink counts | `BACKEND ONLY (UI LAG)` | Upgrade KPI strip to show Organic/GSC, Authority (Ref. Domains/Backlinks), AI Visibility, per-engine Mentions row, and Site Health side by side (keeping `Not measured` honesty) |
| **Multi-Source Chart Tabs** (`[Semrush Data \| Google Analytics \| Google Search Console]`) + inline `Connect Google` CTA | GA4/GSC live on separate `/integrations` screens; no inline one-click connect inside main dashboard chart | `BACKEND ONLY (UI LAG)` | Add 3-tab unified trend chart (`Dristik Data`, `Google Analytics`, `Google Search Console`) with inline OAuth connect cards |
| **`View free example →` (`warbyparker.com`)** interactive demo | `/grader` (`PublicGraderPage.tsx`) requires entering a URL and runs no live AI check | `API-BUILDABLE GAP` | Ship `/public/example` pre-audited showcase + live 3-prompt `/grader` |

---

## Toolkit 2: AI Visibility Toolkit (`AI`)

*Observed in Semrush Screenshot 8 + Semrush KB (`Win Every Search — From Traditional SEO to AI Discovery`).*

| Semrush Sub-Tool | Dristik Actual State | Status | Gap & How to Close |
|---|---|---|---|
| **Visibility Overview** (AI Visibility Score, Citations, Mentions across ChatGPT, AI Overview, AI Mode, Gemini) | `GeoWorkspacePage.tsx` + `benchmark_runner.py` (unbranded vs. branded split); **missing native Google AI Overviews** (`surfaces_not_queried` unless Bright Data set) | `API-BUILDABLE GAP` | Add `DataForSeoGoogleAioAdapter` (`serp/google/organic/live/advanced`, `load_async_ai_overview: true`) into core visibility runs |
| **Competitor Research** (side-by-side AI SOV, mentions/citations vs. rivals) | Backend `geo/live_visibility_metrics.py`, `geo/battlecards.py`, `geo/displacement_sentinel.py` exist; `CompetitorsWorkspacePage.tsx` renders only a basic table + `NOT_MEASURED` notice | `BACKEND ONLY (UI LAG)` | Wire Choice Share / SOV / Recommendation vs. Mention vs. Citation leaderboard & battlecards in `CompetitorsWorkspacePage.tsx` |
| **Prompt Research** ("keyword research for AI" — topic prompt volume, intent, top cited brands) | `geo/prompt_intelligence.py` (`generate_prompt_suite`), `geo/demand_miner.py`, `/geo/prompts/run` Prompt Test Lab exist in backend — **unwired in UI** | `BACKEND ONLY (UI LAG)` | Wire interactive Prompt Research & Prompt Test Lab UI + DataForSEO keyword volume enrichment for prompt topics |
| **Brand Performance & Perception** (sentiment, framing, strengths/weaknesses) | `geo/sentiment_engine.py` (`lexicon_with_negation_v2` + `pattern_rules_v1`) + `response_analyzer.py` LLM judge exist | `PARITY` (can deepen) | Surface full perception breakdown in `GeoWorkspacePage.tsx`; upgrade accuracy check against canonical `entity_surfaces` fact graph |
| **Narrative Drivers** (qualitative themes, angles, & cited domains shaping AI perception) | Not extracted as a structured report | `API-BUILDABLE GAP` | Add `geo/narrative_drivers.py` clustering recurring attributes + top source domains driving positive/negative AI framing |
| **Questions** (buyer questions surfaced across AI engines) | `aeo/question_intelligence.py` (50-question buyer graph + 10-dim quality + live answers) — **not rendered in AEO UI** (`ENTERPRISE_REMEDIATION_PLAN.md` §2 Phase 6) | `BACKEND ONLY (UI LAG)` | Render `question_intelligence` table in `AeoWorkspacePage.tsx` and cross-link from AI Visibility |
| **Site Audit (AI Crawler & Extractability)** | **Dristik is deeper:** 13-bot `crawler_policy_matrix.py`, `llms.txt`/`llms-full.txt`, 10-check `citation_passages.py`, `entity_surfaces.py`, AI bot server log parser (`crawler_logs.py`), 15-signal SRO lab — **but Phase 5 UI is unwired** | `DRISTIK LEADS` (backend) / `BACKEND ONLY (UI LAG)` | Wire Phase 5 crawler matrix, passages, entity surfaces, and server-log uploader into `GeoWorkspacePage.tsx` |
| **Prompt Tracking** (scheduled recurring prompt monitoring & delta alerts) | `geo/monitoring.py` (`GEOMonitoringEngine`), `/radar/subscriptions/*`, `/geo/monitoring/alerts` exist — **`IntelligenceWorkspacePage` `radar` tab & `AlertsCenterPage` are stubs** | `BACKEND ONLY (UI LAG)` | Wire `radar` tab and `AlertsCenterPage` to existing monitoring/delta endpoints |
| **Content Creation (AI-cited content)** | `ContentStudioPipeline` (`content_studio/pipeline.py`) generates Answer-First Markdown + JSON-LD + IndexNow ping | `PARITY` | Link directly from missed prompts / citation gaps to 1-click Content Studio draft |

---

## Toolkit 3: SEO Toolkit (`SEO`)

*Observed in Semrush Screenshots 1–3.*

| Semrush Sub-Tool | Dristik Actual State | Status | Gap & How to Close |
|---|---|---|---|
| **Site Audit & Technical SEO** (Site Health %, Errors/Warnings, CWV, Hreflang, Canonicals, Crawlability) | **Dristik leads on rigor:** 19 SEO analyzers (`seo/analyzers/`), Playwright + HTTP crawl, crawl accounting (`crawl_accounting.py`), safe HSTS/CSP generators, sealed evidence ledger | `DRISTIK LEADS` | Keep epistemic rigor; add Semrush-style quick Errors/Warnings/Notices summary strip |
| **Position Tracking** (daily/weekly rank tracking by country/language, Visibility %, Top Keywords) | `seo/serp_tracker.py` + `api/routes/intelligence/keywords.py` (`/intelligence/keywords`, `/{id}/history`) exist in backend; **no prominent Position Tracking dashboard card** | `BACKEND ONLY (UI LAG)` | Wire Position Tracking card on Command Center & SEO Workspace with country/language filter and AI Overview presence badge |
| **Keyword Overview** (volume, KD, CPC, intent, SERP features) | `connectors/dataforseo/dataforseo_provider.py` (`KeywordMetric`) exists for basic lookup; no standalone Keyword Overview search screen | `API-BUILDABLE GAP` | Add `/intelligence/keywords/overview` via DataForSEO Labs `keyword_overview/live` + frontend search page |
| **Keyword Magic Tool & 2.0 (Topics Layer)** (millions of related keywords + topic/prompt grouping) | Not built (`search_demand.py` only inspects audit-derived demand) | `API-BUILDABLE GAP` | Add `/intelligence/keywords/magic` via DataForSEO Labs `keyword_suggestions/live` + `related_keywords/live` + AI topic/prompt clustering |
| **Keyword Strategy Builder & Saved Keywords** | Not built (only tracked keywords list in `keywords.py`) | `API-BUILDABLE GAP` | Add saved keyword lists + pillar/cluster strategy generator feeding `ContentStudioPipeline` |
| **Keyword Gap** (domain vs. up to 4 competitors: Missing, Weak, Strong, Untapped) | `KeywordGapReport` model exists in `domain/models.py`, **not powered by live domain intersection** | `API-BUILDABLE GAP` | Implement via DataForSEO Labs `domain_intersection/live` + UI comparison matrix |
| **Backlinks, Referring Domains, Backlink Gap & Backlink Audit** | `dataforseo_provider.py` has `BacklinkProfileSummary` (summary totals only); no granular backlink list, toxic audit, or competitor Backlink Gap UI | `API-BUILDABLE GAP` | Extend `dataforseo_provider.py` to DataForSEO Backlinks API (`backlinks/live`, `referring_domains/live`, `domain_intersection/live`) |
| **Link Building** | `AuthorityCampaignEngine` (`authority_growth/campaign_engine.py`) provides outreach Kanban (`PROSPECT → VERIFIED`) | `PARITY` | Auto-seed prospects from Backlink Gap & AI Citation Gaps |
| **On Page SEO Checker & Organic Traffic Insights** | 19 SEO analyzers + GSC integration (`connectors/google/search_console.py`); GSC cannibalisation/query-level insights marked open in `ENTERPRISE_REMEDIATION_PLAN.md` §2 Phase 4 | `PARITY` / `API-BUILDABLE GAP` | Expand GSC query pull beyond top 8 queries; add per-URL on-page optimization checklist |
| **SEO Writing Assistant / Topic Research / SEO Content Template** | `seo/content_brief_engine.py` exists; no live writing assistant editor | `API-BUILDABLE GAP` | Covered under Toolkit 5 (`Content Optimizer` + `Topic Finder`) |
| **Sensor (SERP Volatility), Semrush Rank, SEOquake Extension** | Not built | `PROPRIETARY MOAT / YAGNI` | Skip global `Semrush Rank` & Chrome extension initially; optional daily SERP volatility tracker only on user's tracked keywords |

---

## Toolkit 4: Traffic & Market Toolkit (`Traffic & Market`)

*Observed in Semrush Screenshot 4.*

| Semrush Sub-Tool | Dristik Actual State | Status | Gap & How to Close |
|---|---|---|---|
| **AI Traffic (Channel Distribution)** | **Dristik leads for owned sites:** `<15KB` first-party JS beacon (`dristik-events.js`) + `AiReferralEngine` (`analytics/ai_referral_engine.py`) tracking ChatGPT, Perplexity, Gemini, Claude, Copilot, Google AI Overviews + First/Last/Assisted revenue — **unwired in UI** | `DRISTIK LEADS` (backend) / `BACKEND ONLY (UI LAG)` | Build `TrafficMarketWorkspacePage.tsx` surfacing verified AI referral traffic & revenue prominently |
| **Traffic Analytics & Top Pages (Competitors)** | No competitor traffic estimation UI (`traffic_estimator.py` only returns bounded summary) | `API-BUILDABLE GAP` | Add DataForSEO Labs `domain_rank_overview/live` & `relevant_pages/live` for competitor traffic estimates (badged `ESTIMATED_THIRD_PARTY`) |
| **Subfolders, Subdomains & Page Groups** | Crawl groups URLs internally; no traffic-by-subfolder analytics view | `API-BUILDABLE GAP` | Group GA4 landing-page metrics + crawl/DataForSEO pages by URL path prefix (`/blog/`, `/products/`, etc.) |
| **Traffic Distribution** (`Referral`, `Organic`, `Paid`, `Social`, `Email`, `Display`, `Sources & Destinations`) | GA4 `query_ga4_conversion_reports` already fetches channel/source sessions & revenue for owned sites; no competitor clickstream split | `PARITY` (owned) / `PROPRIETARY MOAT / YAGNI` (competitor clickstream) | Render full GA4 channel distribution for owned domains; clearly mark competitor clickstream channels as unavailable without clickstream panel |
| **Market Overview, Regional Trends (190+ markets), Audience Insights (demographics/income/interests)** | Not built | `PROPRIETARY MOAT / YAGNI` | Cannot be replicated from code alone (requires global clickstream panel). Keep focused on search/AI share of voice across configured competitors instead |
| **Competitor Monitoring (Automated Alerts)** | `geo/monitoring.py` + `monitoring/alert_engine.py` exist — unwired in `AlertsCenterPage` | `BACKEND ONLY (UI LAG)` | Wire competitor displacement & traffic/citation alerts into `AlertsCenterPage` |

---

## Toolkit 5: Local Toolkit (`Local`)

*Observed in Semrush Screenshots 5–6.*

| Semrush Sub-Tool | Dristik Actual State | Status | Gap & How to Close |
|---|---|---|---|
| **Local Dashboard & GBP Optimization** | `local_seo` analyzer + `gbp` connector slot in `catalog.py` + `/external-authority/local-business` endpoint | `API-BUILDABLE GAP` | Build `LocalWorkspacePage.tsx` connected to GBP OAuth & DataForSEO `business_data/google/my_business_info/live` |
| **Listing Management (Directories / NAP Consistency)** | `geo/entity_surfaces.py` compares NAP/brand across `citation_summary.listing_details` | `BACKEND ONLY (UI LAG)` / `API-BUILDABLE GAP` | Surface NAP consistency table in Local Workspace + automate directory mismatch tasks |
| **Review Management** | Not built | `API-BUILDABLE GAP` | Fetch Google reviews via DataForSEO `business_data/google/reviews/task_post` or GBP API; add sentiment tagging & unanswered queue |
| **GBP AI Agent** (automated GBP posts, Q&A, review reply drafting) | Not built | `API-BUILDABLE GAP` | Build approval-gated `GBP AI Agent` in `remediation/controlled_channels.py` drafting review replies, Q&As, and GBP updates |
| **Map Rank Tracker** (geo-grid local pack heatmap) | Not built | `API-BUILDABLE GAP` | Implement configurable 3×3 / 5×5 lat-lng geo-grid tracker via DataForSEO `serp/google/maps/live/advanced` |

---

## Toolkit 6: Content Toolkit (`Content`)

*Observed in Semrush Screenshot 7.*

| Semrush Sub-Tool | Dristik Actual State | Status | Gap & How to Close |
|---|---|---|---|
| **AI Article Generator** | `ContentStudioPipeline` (`content_studio/pipeline.py`) generates Answer-First Markdown + Article/FAQPage JSON-LD + publish + IndexNow | `PARITY` | Expose standalone in dedicated Content Workspace alongside Remediation |
| **SEO Brief Generator** | `seo/content_brief_engine.py` + `ContentStudioPipeline` briefs exist | `PARITY` | Connect directly to Keyword Magic & AEO unanswered questions |
| **Topic Finder** | No standalone Topic Finder UI (AEO `question_intelligence.py` + `demand_miner.py` exist in backend) | `BACKEND ONLY (UI LAG)` | Combine AEO unanswered questions + DataForSEO Keyword Suggestions into a `Topic Finder` tab |
| **Content Optimizer** (real-time draft scoring against top competitors) | `geo/citation_passages.py` (10-point passage citability) + `geo/draft_linter.py` exist in backend, **not wired to a live editor** | `BACKEND ONLY (UI LAG)` | Build split-pane live editor calling `citation_passages.py` + `draft_linter.py` + readability/schema checks on edit |
| **Content Repurposing** (turn article into social/video/FAQ assets) | Not built | `API-BUILDABLE GAP` | Add 1-click repurpose action in `ContentStudioPipeline` (Article → FAQPage JSON-LD, LinkedIn thread, YouTube VSO script + description) |
| **My Content** (library & lifecycle tracking) | `ContentStudioPanel.tsx` tracks drafts/published items + T+1/14/30/60d attribution | `PARITY` | Add performance tracking columns (GSC clicks + AI citations earned per published URL) |

---

## Toolkit 7: AI PR Toolkit (`AI PR`)

*Observed in Semrush Left Rail + Semrush KB.*

| Semrush Sub-Tool | Dristik Actual State | Status | Gap & How to Close |
|---|---|---|---|
| **AI-Cited Media Discovery** (outlets, subreddits, domains most cited by LLMs in your category) | `query_log` already records every third-party URL cited by LLMs across benchmark runs, **but doesn't aggregate into a Media/Subreddit Outreach Leaderboard** | `BACKEND ONLY (UI LAG)` | Aggregate top third-party cited domains & subreddits from `query_log` and auto-seed `AuthorityCampaignEngine` |
| **Email Pitch Campaigns** (draft, send, track) | `AuthorityCampaignEngine` (`authority_growth/campaign_engine.py`) has `pitch_subject`, `pitch_body`, and Kanban statuses (`PROSPECT → VERIFIED`) — no SMTP/email send or open/click tracking | `API-BUILDABLE GAP` | Add optional SMTP/Resend/Gmail OAuth send + follow-up scheduling to `AuthorityCampaignEngine` |
| **Media Monitoring & Competitive Share** | `geo/monitoring.py` tracks LLM mentions; no general web/news media monitoring firehose | `API-BUILDABLE GAP` | Track brand/competitor citations in LLM answers + optional web news/RSS alerts |
| **Journalist Media Database & Contact Search** | Not built | `PROPRIETARY MOAT / YAGNI` | Requires licensed journalist contact database (e.g., Muck Rack/Prowly/Hunter). Integrate optional BYOK contact enrichment API (Hunter/Apollo) rather than building a proprietary journalist DB |

---

## Toolkit 8: Reports (`My Reports`)

| Semrush Sub-Tool | Dristik Actual State | Status | Gap & How to Close |
|---|---|---|---|
| **Executive PDF & Presentation Deliverables** | **Dristik leads heavily:** 5 domain Audit Books (Master, SEO, GEO, AEO, CRO) with blocking `publication_gate.py`, HTML & `.pptx` executive decks, client sign-off portal `/portal/:token` | `DRISTIK LEADS` | Complete Phase 9 (Master book deduplication & deck standardization) |
| **Custom Drag-and-Drop Report Builder & Scheduled Email Reports** | Fixed book templates only; no custom widget composer or automated weekly/monthly emailed PDF delivery | `API-BUILDABLE GAP` | Add modular section picker + scheduled PDF email delivery tied to `/recurring-audits` |
| **White-Label Branding & Custom Domain** | `white_label.py` stores brand name + accent color in a **process-local `dict`** (lost on restart; no CNAME resolution) | `API-BUILDABLE GAP` | Persist `white_label_configs` in SQLite (`AUTH_DATABASE_PATH`) + add CNAME host resolution for `/portal/:token` |

---

## Toolkit 9 & 10: Social (`Social`), Advertising (`Ad`) & App Center (`Apps`)

| Semrush Toolkit | What Semrush Offers | Dristik Actual State | Status & Strategic Call |
|---|---|---|---|
| **Social Toolkit** | Social Poster (multi-channel scheduler for FB/IG/LI/TikTok/Pinterest/GBP), Social Tracker, Social Analytics, Influencer Analytics | Only `sameAs` handle checks in `entity_surfaces.py` (no live social page fetching or posting) | **`PROPRIETARY MOAT / YAGNI` for full social scheduler.** Do *not* build a Buffer/Hootsuite clone. Instead, build **YouTube VSO** + **live social/directory entity fetching** (`LinkedIn`, `YouTube`, `GBP`, `Wikipedia`, `Crunchbase`) because those directly impact AI citations. |
| **Advertising (`Ad`) Toolkit** | PPC competitor spy, PLA/Shopping ad history, Display/AdClarity ad creatives, PPC keyword tool | Not built | **`PROPRIETARY MOAT / YAGNI`.** Requires massive global ad-crawl archive. Stay focused on **Organic + AI Discovery + CRO** (where Dristik wins). Optional: surface GA4/Google Ads conversion tag health via existing `cro/gtm_inspector.py`. |
| **App Center (`Apps`)** | Curated iframe/JS-SDK marketplace with unified billing | `connectors/catalog.py` (29 providers) + `universal_connect.py` (`/mcp` & `/connect/*`) | **`PARITY` (different model).** Dristik's MCP server + 29-provider Connector Hub is better suited for AI agents than an iframe marketplace; finish unimplemented capabilities (`shopify` `theme_write`, `webflow` `publish`, `stripe`/`hubspot`/`salesforce` `revenue_sync`, `bing_webmaster` OAuth). |

---

## Where Dristik Beats BOTH Semrush & DareAISearch (Protect This Moat)

1. **Playwright CRO Conversion Lab + WCAG (`cro/conversion_lab.py`, `axe-core 4.14.1`):** Neither Semrush nor DareAISearch runs live desktop/mobile browser probes of 15 conversion action types, 4-state form operability/submission testing, GTM container inspection, and content-addressed WebM/screenshot proof.
2. **Epistemic Integrity & Zero-Fake Contracts (`ledger_seal.py`, `claim_inventory.py`, `publication_gate.py`):** Strict separation of on-site readiness vs. live AI visibility, explicit `NOT_MEASURED` / `NOT_CONNECTED` disclosure, and cryptographic evidence sealing.
3. **Closed-Loop Technical Execution + Retest Verification (`remediation/`, `cloudflare_worker.py`, `github/`, `wordpress/`):** Semrush is read-only analytics; Dristik deploys real code/edge/CMS patches with rollback and refuses to mark a fix `VERIFIED_FIXED` until retested.
4. **First-Party AI Telemetry (`crawler_logs.py` + `ai_referral_engine.py` + `dristik-events.js`):** Actual server-log AI bot visits + actual AI referral revenue attribution, rather than clickstream guesses.

---

## Summary Implementation Priority

1. **P0 (Immediate UX & Acquisition Leap — Pure Wiring + Live Grader):**
   - Semrush-style 5-KPI Domain Command Center, 4-step setup banner, `[Dristik | GA4 | GSC]` chart tabs, and `View free example →`.
   - Live 3-prompt `/grader` with 24h SQLite/Redis cache.
   - Wire all unwired backend UIs: `IntelligenceWorkspacePage` (all 5 tabs), `CompetitorsWorkspacePage` (Choice Share/SOV), `GeoWorkspacePage` (Phase 5 matrix/passages/entities/query log/Prompt Lab/Bot Logs/AI Referrals + new `Narrative Drivers`), `AlertsCenterPage`, `AeoWorkspacePage` (`question_intelligence`), and `CroWorkspacePage` (test authorizations).
2. **P1 (DataForSEO & Multi-Surface Expansion):**
   - Native **Google AI Overviews** (`DataForSeoGoogleAioAdapter`), **ChatGPT/Google Shopping** product leaderboards, **YouTube VSO**, and **live `sameAs` entity fetching**.
   - Semrush-style **SEO Research** (`Keyword Magic`, `Keyword Gap`, `Backlink Gap`, `Referring Domains`, `Position Tracking`) and **Traffic & Market** (GA4 + `dristik-events.js` AI Traffic + DataForSEO rival traffic).
   - **Local Toolkit** (Listings, Reviews, `GBP AI Agent`, Geo-Grid `Map Rank Tracker`) and **Content Toolkit** (`Topic Finder`, live `Content Optimizer`, `Content Repurposing`).
   - **3-Layer Verified Deployment & AI PR:** Finish `shopify` `theme_write` + `webflow` `publish`, add GBP/YouTube controlled writes, auto-seed `AuthorityCampaignEngine` from AI-cited competitor domains.
3. **P2 (Enterprise SaaS & Semantic Moat):**
   - Persist `white_label.py` + CNAME resolution, implement real SAML/SCIM verification and mount `sso.py`, enable recurring subscriptions + invoice history, wire AEO semantic embeddings and canonical fact-graph answer accuracy.
