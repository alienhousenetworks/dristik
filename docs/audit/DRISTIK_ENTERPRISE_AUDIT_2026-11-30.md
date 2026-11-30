# Dristik: Enterprise Audit Report

**Date:** 30 November 2026 · **Commit audited:** `841a353` (main, clean tree) · **Reference audit run:** `run_7fc8b9a1da` (perforacare.com, 5 of 552 URLs)

**Method.** Source code and execution are treated as ground truth. Every finding below was reproduced by reading the code, querying the running application in-process (FastAPI TestClient with an authenticated test user), inspecting stored data, rendering PDFs, or running the test suites. Status labels:

- **VERIFIED**: reproduced with code-level or execution proof.
- **PARTIALLY VERIFIED**: proof for part of the claim; the rest is noted.
- **NOT VERIFIED**: not inspected in this audit; no claim is made either way.
- **BLOCKED**: could not be verified without external access (live accounts, production).

---

## 1. Executive audit report

### Actual platform condition

Dristik is a large, ambitious system: **~274,000 lines of Python in 966 files** and **~28,400 lines of TypeScript in 133 files**, exposing **538 unique API endpoints** (1,091 counting prefix aliases) and **123 registered AI agents**. Its foundations are better than its outputs:

- A **canonical scorecard** that excludes unmeasured capabilities from denominators instead of scoring them as zero.
- A **hashed evidence ledger**: in the reference run **61 of 61** finding evidence references resolve to stored, SHA-256-hashed records.
- A **per-tenant credential store** with AES-GCM encryption, a rotatable keyring, and live credential probes before an integration is saved.
- **Frontend-to-backend contract integrity at path level**: **104 of 104** API paths called by the frontend exist in the backend with the right method.
- Frontend: **53 of 53 tests pass**, TypeScript and ESLint are clean.
- Backend: **2,098 of 2,179 tests pass** (80 failing, 1 skipped).

The problems are concentrated in **truthfulness and consistency of the output**, the exact properties the platform sells:

1. **One audit carries three different overall scores** (51.1, 50.3, 55.9), all served by the API.
2. **The AI layer degraded silently and the audit was still certified.** The model-call budget was exhausted (181/180), narratives fell back to templates, **270 of 270** live AI-engine runs failed, **68 of 74** "completed" agents produced zero claims, and AI review "confirmed" **50 of 50** findings with zero false positives even though this audit independently verified at least four false positives.
3. **Missing data is converted into defects or default scores** in several engines: unreached pages become "click depth 4+", empty inputs return fixed scores of 40–50, competitor scores are 85-or-50 by H1 length.
4. **Two security defects**: an unauthenticated endpoint lets anyone inject analytics events into any tenant, and an unauthenticated tool performs server-side requests to arbitrary hosts.
5. **Persistence is fragmented** across 9 SQLite files and 30 modules that open their own connections, which prevents multi-instance deployment regardless of `DATABASE_URL`.

### Critical production blockers

| # | Blocker | Status |
|---|---|---|
| 1 | Unauthenticated, cross-tenant analytics event injection (SEC-01) | VERIFIED |
| 2 | Multiple conflicting composite scores served to clients (DATA-01) | VERIFIED |
| 3 | Degraded / failed AI runs certified as complete (AI-01) | VERIFIED |
| 4 | Missing data presented as confirmed defects / default scores (DET-01, DET-02) | VERIFIED |
| 5 | Unauthenticated blind SSRF (SEC-02) | VERIFIED |
| 6 | 41 of 83 stored customer credentials unreadable, silently hidden (SEC-03) | VERIFIED (local data) |

### Overall enterprise-readiness assessment

**Not enterprise-ready.** The reporting/PDF layer and the evidence store are close; analysis truthfulness, AI governance, security of public endpoints, persistence and operations are not. Section 8 rates each domain.

---

## 2. Coverage checklist

| Area | What was done | Status |
|---|---|---|
| Repository discovery | Size, module map, largest files, routers, git state | VERIFIED |
| Code health scans | TODO/FIXME, broad/swallowed exceptions, randomness, hard-coded scores, mocks | VERIFIED |
| API surface | All 1,091 routes introspected from the live app; auth dependencies traced; unauthenticated routes inspected | VERIFIED |
| Frontend ↔ backend contracts | All 124 frontend API call sites matched to routes and methods | VERIFIED (paths/methods only; payload shapes NOT VERIFIED) |
| Unused backend surface | Endpoints never referenced by the frontend | PARTIALLY VERIFIED (heuristic) |
| Database / persistence | Engines, files, raw connection sites, migrations, SQL construction | VERIFIED |
| Crawl correctness | Click depth, inlinks, render counts, orphan logic on the reference run | VERIFIED (one site, sample only) |
| Extraction accuracy across CMSs | — | NOT VERIFIED (one Shopify site only) |
| Evidence provenance | Reference resolution, classes, integrity gate behaviour | VERIFIED |
| Deterministic scoring | Score sources, default-on-empty scores, heuristic scores | VERIFIED |
| AI agents | Registry vs execution trace, outcomes, claims, budget, review behaviour | PARTIALLY VERIFIED (aggregate; per-agent prompt/output review NOT VERIFIED) |
| Integrations | Catalog, probes, credential encryption, lifecycle, behaviour connectors | PARTIALLY VERIFIED (no live accounts) |
| Frontend screens | Raw-data dumps, mocks, hard-coded values; billing/CRO/finding screens reviewed visually | PARTIALLY VERIFIED |
| PDF / reports | All 5 books rebuilt and inspected page by page; legacy section exports tested | VERIFIED |
| Security | Auth coverage, SSRF, credentials, cookies, CSRF, XSS, SQL, secrets in git, rate limiting | PARTIALLY VERIFIED (no dependency CVE scan, no penetration test) |
| Infrastructure / ops | Dockerfiles, compose, CI, health checks, logging/metrics/tracing | VERIFIED |
| Tests | Full backend + frontend suites executed | VERIFIED |
| Production environment | — | BLOCKED (no access) |

---

## 3. Complete technical issue register

Severity: **P0** critical security / data integrity / platform-breaking · **P1** major functional, analytical, evidence or reporting failure · **P2** significant quality / performance / maintainability · **P3** minor.

### P0

**SEC-01: Anyone can inject analytics events into any tenant**
- **Domain:** Security / Data integrity. **Status:** Open. **VERIFIED.**
- **Where:** `backend/app/analytics/ingestion_router.py` → `collect_events` (`POST /api/v1/analytics/collect`); also `backend/app/api/routes/intelligence/enterprise_platform.py` → `ingest_behavioral_event` (`POST /enterprise/ingest/events`).
- **Evidence:** The route has no auth dependency (route introspection). `BatchEventsRequest.org_id` is taken from the request body (default `"org_default"`). There is no site key, no rate limit on `/analytics/collect` and no cap on `events` length. Events are persisted (`analytics_events` table via `ConversionAttributionEngine.ingest_event`) and read back by `compute_funnel_metrics` for the org (`enterprise_platform.py:131`). The enterprise endpoint is rate-limited but also trusts the body's `org_id`.
- **Root cause:** Public SDK ingestion designed without a per-site write key.
- **Impact:** Cross-tenant analytics poisoning, so any CRO funnel or attribution number can be fabricated by a third party. Storage-exhaustion DoS.
- **Fix:** Issue a per-site *write key* bound to (org_id, verified domain); derive `org_id` from the key, never the body; reject a domain mismatch; cap batch size (e.g. 100 events) and request size; per-key and per-IP rate limits.
- **Tests:** No key → 401; org A's key with org B's domain → 403; batch over the cap → 413; valid key → 202 and the event is visible only to org A.

**DATA-01: Three different overall scores for one audit**
- **Domain:** Scoring / Cross-layer. **Status:** Mitigated in PDFs only. **VERIFIED.**
- **Where:** `scores.overall_score` (legacy rollup) = **51.1**; `honest_scores.overall_score` = **50.3**; `canonical_scorecard.composite_health_score` = **55.9** (`backend/app/domain/scoring/canonical_scorecard.py`). `regression_report.*.score` = 51.1.
- **Evidence:** `GET /api/v1/analyses/run_7fc8b9a1da/report` returns all three values. The PDF books use 55.9. The frontend reads `score_overall` (30 references); its source was not traced (**PARTIALLY VERIFIED**).
- **Root cause:** Three independent scoring formulas persisted side by side; the regression history stores the legacy one.
- **Impact:** Clients see different headline numbers in the dashboard, PDF and history; trend lines compare different formulas.
- **Fix:** Make the canonical scorecard the only composite and pillar source; derive or delete the legacy fields; migrate stored regression history; expose a single `scores.composite` in the API.
- **Tests:** A parity test asserting the API list, report endpoint, dashboard data and PDF all show identical composite and pillar values for a fixture run.

**AI-01: Degraded or failed AI work is certified as a complete audit**
- **Domain:** AI / Governance. **Status:** Open (disclosed in PDFs). **VERIFIED.**
- **Evidence (reference run):**
  - The model-call budget was exhausted: `max_model_calls_reached (181/180)` on page copywriting, and every page shows "LLM skipped".
  - `narrative_mode = deterministic_fallback`.
  - `ai_visibility_scorecard`: `failed_runs = 270`, `successful_runs = 0`.
  - Agent trace: 103 entries; **74 completed, of which 68 produced 0 claims**; 27 `unavailable`/`unmeasured` with **no reason recorded**; 2 with no status.
  - `coverage_ledger`: 50 deterministic findings "AI reviewed", **50 confirmed, 0 false positives**, while this audit verified false positives (DET-01, DET-04).
  - `certification_status = CERTIFIED`, `quality_gate_results.all_passed = true`.
- **Root cause:** Quality gates check presence and format, not whether the AI stages actually ran or whether review discriminates. Budget exhaustion and provider failure are logged, not escalated.
- **Impact:** The product sells AI-verified intelligence; this run delivered mostly rule-based output stamped as certified.
- **Fix:** Track AI stage outcomes explicitly (ran / skipped-budget / failed-provider). Mark an audit **PARTIAL** when any core AI stage did not run. Require a reason on every unavailable agent. Add a review-calibration check (seeded known false positives must be rejected). Size budgets per tier and fail loudly at the cap.
- **Tests:** Forced provider failure, forced budget cap, and a seeded false positive must each produce PARTIAL status with a disclosed reason.

### P1

**SEC-02: Unauthenticated blind SSRF in the AI crawler checker**
- **Domain:** Security. **Status:** Open. **VERIFIED.**
- **Where:** `backend/app/api/routes/platform/seo_tools.py` → `ai_crawler_checker` → `backend/app/seo/seo_tools.py` `check_ai_crawlers_for_target`.
- **Evidence:** No auth dependency. Builds `{origin}/robots.txt` from user input and fetches it with `httpx.AsyncClient(follow_redirects=True)`. Does not call `app/core/security/ssrf.py:is_safe_url`, which exists and is used by 23 other modules. The response body is not echoed, but `robots_txt_present`, the allow/deny outcomes and timing act as an oracle.
- **Impact:** An anonymous attacker can make the server request internal addresses (cloud metadata, internal services), including via redirects.
- **Fix:** Validate the origin and every redirect hop with `is_safe_url` (httpx event hook, or follow redirects manually); require auth or a per-IP rate limit for `/tools/*`.
- **Tests:** Targets `127.0.0.1`, `169.254.169.254`, and a public host redirecting to a private IP → rejected.

**SEC-03: Customer credentials unreadable after a secret change; failures hidden**
- **Domain:** Security / Integrations. **Status:** Open. **VERIFIED (local database).**
- **Evidence:** `backend/.env` has `CREDENTIAL_ENCRYPTION_KEY=` (empty), and `crypto_keyring.status()` reports `configured: False`. Outside production, credentials are encrypted with a key derived from `AUTH_SECRET` (`crypto_keyring.py` legacy path). In `data/dristik.db`, **41 of 83** `connector_integrations` rows do not decrypt (all Google Analytics, across **24 organisations**). `ConnectorStore._load` excludes them with a debug log, so users simply see "not connected".
- **Root cause:** No dedicated encryption key; `AUTH_SECRET` was rotated without listing the old key; unreadable rows are dropped silently.
- **Fix:** Set `CREDENTIAL_ENCRYPTION_KEY` in every environment and re-encrypt; keep retired keys in `CREDENTIAL_ENCRYPTION_KEY_PREVIOUS`; surface an explicit `CREDENTIAL_UNREADABLE → reconnect` state per integration; make startup fail outside development without a key.
- **Tests:** A row encrypted with a retired key decrypts when the key is listed; an undecryptable row appears in the API as needing reconnection.

**SEC-04: No brute-force or abuse protection on public endpoints**
- **Status:** Open. **PARTIALLY VERIFIED.**
- **Evidence:** No application-wide rate-limit middleware (`main.py`, router). `POST /auth/login` has no attempt counting or lockout (`identity/auth.py`). `/tools/*`, `/commercial/*` (8 compute endpoints) and `/analytics/collect` are unauthenticated and unlimited. The public grader *is* rate-limited.
- **Fix:** Per-IP and per-account limits on login (with lockout or backoff), and global limits on all unauthenticated routes.

**DET-01: Pages not reached in a sample are reported as "buried at click depth 4+"**
- **Domain:** Crawl / Deterministic. **Status:** Open. **VERIFIED.**
- **Where:** `backend/app/seo/analyzers/link_depth.py` `analyze_click_depth`: `if u not in depths: depths[u] = 4`. The finding is generated at lines ~303–324 ("N Page(s) Buried at Click Depth 4+").
- **Evidence:** Reference run: 3 of 5 sampled pages unreachable *within the 5-page link graph* get depth 4. `page_level_assessments` reports **depth 1 for all five pages**, a second conflicting calculation.
- **Impact:** A false HIGH/MEDIUM finding on sampled audits, plus contradictory depth values.
- **Fix:** Represent unreached pages as `UNREACHED_IN_SAMPLE` (no depth); only emit the finding with full link-graph coverage; use one depth computation for both outputs.
- **Tests:** A 5-page sample with no inter-links produces no depth-4 finding; a synthetic 5-level chain produces correct depths.

**DET-02: Empty inputs return fixed scores instead of "not measured"**
- **Status:** Open. **VERIFIED.**
- **Where:**
  - `backend/app/geo/claim_extractor.py:~282`: no claims → specificity 50, verifiability 40, clarity 45.
  - `backend/app/geo/entity_consistency.py:~213`: no pages → consistency 50 and category "General Technology / Digital Services".
  - `backend/app/geo/citation_passages.py:~427`: no passages → readiness 40.
- **Impact:** Unmeasured dimensions enter GEO scoring as real numbers, and the entity category is invented.
- **Fix:** Return `None` with status `UNMEASURED`, and exclude it from rollups as the canonical scorecard already does.

**DET-03: Heuristic numbers presented as scores**
- **Status:** Open. **VERIFIED.**
- **Where:** `backend/app/competitive/cro_intelligence.py:64-65` (value-prop clarity **85 if H1 > 10 chars else 50**); `backend/app/competitive/aeo_intelligence.py:107-108` (completeness **80 if FAQ present else 45**).
- **Fix:** Replace with measured comparisons or present as binary observations, not scores.

**DET-04: CRO detector false positives**
- **Status:** Mitigated in PDFs (analyst caveats); detectors Open. **VERIFIED.**
- **Evidence:**
  - "One crawled form exposes 30 fields": the forms are product filters (`mainCollectionProductFiltersForm`, 97 and 20 inputs).
  - Hero CTA = "Skip to content" (an accessibility skip link).
  - "No above-the-fold CTA" on all viewports while the capture shows an image-banner "Shop Now".
- **Fix:** Classify forms by purpose (filter/search/cart/lead); exclude skip links from CTA detection; detect image/linked banners as CTAs and flag unlabeled ones separately.

**DET-05: Contradictory analysis outputs within one run**
- **Status:** Open. **VERIFIED.**
- **Evidence:**
  - Three question sets: 6 core (2 answered), 10 product (10 "fully answered", yet answer-completeness says PARTIAL 80%), 50-question graph (19 answered).
  - Per-engine readiness claims "self-contained answer-first definition blocks detected" while 0 of 92 passages are highly citable.
  - CRO 61.8 (`cro_audit`) vs 35.7 (canonical).
  - `rendered_total = 5` vs `rendered_urls = 0`.
  - Orphan detection says "no sitemap URLs were discovered" while 500 URLs were discovered via sitemap.
- **Fix:** One question universe feeding both GEO and AEO; per-engine rules read the same passage results; one CRO score; reconcile crawl counters; feed sitemap URLs into orphan detection.

**EV-01: Evidence attached to findings is often irrelevant; the integrity gate cannot tell**
- **Status:** Mitigated in report layer; Open at source. **VERIFIED.**
- **Evidence:** `find_001` (TTFB) cites `EV_001`, the page `<title>`. WCAG findings cite product page titles. `quality_gate_results.evidence_gate`: "22/22 findings have traceable evidence" checks existence, not relevance. Only 5 of 22 screenshot evidences are element-anchored; 17 are whole-viewport fallbacks.
- **Fix:** Attach evidence by observation type at creation time; add a relevance check to the gate (evidence analyzer/selector must match the rule's domain).

**AI-02: Malformed and wrong-industry AI/template output**
- **Status:** Mitigated (withheld in reports); generators Open. **VERIFIED.**
- **Evidence:**
  - Code patch `<img src="<img src='…'>" alt="Perfora — Digital Solutions & Infrastructure Platform Overview">`, and an H1 patch containing "their industry".
  - CRO remedies "Schedule VIP Demo", "No credit card required" on an e-commerce oral-care brand.
  - Causal chain prescribing `/solutions/...` pages.
  - One identical `expected_outcome` sentence attached to unrelated findings; 6–8 text fields per finding repeating the same sentence.
- **Fix:** Validate generated patches (parse HTML, reject placeholders, re-check against the business profile); make remedies conditional on detected business model; generate per-finding outcomes.

**INT-01: Live AI visibility measurement fails completely**
- **Status:** Open. Root cause **BLOCKED** (needs provider logs and keys).
- **Evidence:** 18 queries × 3 repeats × 5 engines = 270 runs, 0 successful.
- **Fix:** Diagnose the provider errors; surface provider-level failure reasons in the UI; mark the audit PARTIAL (see AI-01).

**PDF-05: Section PDF exports broken**
- **Status:** Open. **VERIFIED.**
- **Evidence:** `tests/test_section_exports.py` fails with `FileNotFoundError: frontend/src/report/auditIndex/catalog.json` and `.../aeoIndex/catalog.json`. These files no longer exist; the backend section exporter reads frontend source files at runtime.
- **Fix:** Move the catalogs into backend-owned data or restore them; never read frontend source from the backend at runtime.

**DB-01: Fragmented persistence prevents scale-out**
- **Status:** Open. **VERIFIED.**
- **Evidence:** 9 SQLite files in `backend/data/` (largest `dristik.db` 115 MB); **39 `sqlite3.connect` call sites in 30 files** that bypass `DATABASE_URL`; one Alembic migration (`migrations/versions`, 1 file), with the rest of the schema created ad hoc by `CREATE TABLE IF NOT EXISTS` and runtime `ALTER TABLE`; `DATABASE_URL` unset in `.env` (SQLite default).
- **Impact:** No horizontal scaling, no single backup or restore point, no transactional consistency across stores, no reliable migrations.
- **Fix:** Route all stores through one repository/session layer on PostgreSQL; consolidate schemas into Alembic; migrate data with `app/db/migrate_sqlite.py`.

**TEST-01: 80 failing backend tests**
- **Status:** Open. **VERIFIED.**
- **Evidence:** Full suite: **2,098 passed, 80 failed, 1 skipped** (8 min 05 s). Failures span ~50 files, including AI scoring calibration (6), enterprise readiness (4), DB session fail-fast (3), AI citation providers (3), section exports (2), CI guardrails (2), platform registry contract (2), DataForSEO (2).
- **Fix:** Triage each failure as a product bug or an outdated test; restore a green baseline before further feature work; add CI so it stays green.

### P2

| ID | Issue | Where / evidence | Fix | Status |
|---|---|---|---|---|
| SEC-05 | Redirect-following fetchers without SSRF re-check | `seo/indexnow.py`, `domain/evidence/enrichment.py`, `remediation/verifier.py`, `remediation/verification_loop.py`, `api/routes/integrations/performance_data.py` use `follow_redirects=True` without `is_safe_url` per hop | SSRF check on each hop | VERIFIED |
| SEC-06 | No CSRF token or Origin check; relies on SameSite=Lax cookies | `identity/auth.py` cookie flags; no CSRF middleware | Origin/Referer check on state-changing routes; no side effects on GET | VERIFIED |
| SEC-07 | Containers run as root, no healthcheck | `Dockerfile`, `backend/deployment/Dockerfile`, `frontend/Dockerfile` (no `USER`, no `HEALTHCHECK`) | Non-root user, healthchecks | VERIFIED |
| OPS-01 | `/health` always "healthy"; no error tracking, tracing or structured logs; no CI | `main.py:261`; 0 Sentry/OTel/JSON-logging references; no `.github/workflows` | Readiness probe (DB, browser, providers); Sentry; JSON logs; CI | VERIFIED |
| REL-01 | 656 `except Exception`, 116 silently `pass` | Top: `crawl/browser.py` (16), `api/routes/platform/workspaces.py` (9) | Log with context; propagate partial-failure state | VERIFIED |
| REL-02 | 81 synchronous SQLite calls inside `async` handlers | e.g. `routers/seo_orchestrator_router.py:97,288` | `asyncio.to_thread` or an async driver | VERIFIED |
| FE-04 | Raw JSON shown to users on ~15 screens | `tools/ToolsPage.tsx:107`, `tools/RubricPage.tsx:22`, `admin/AdminWorkspacePage.tsx:71`, `audits/AuditPresetsPage.tsx:58`, `audits/AuditCompareAndAgentsPages.tsx:59,70`, `findings-evidence/FindingsEvidenceSubPages.tsx:190,239,245`, `cro/CroExtendedSections.tsx:207,219,255`, `cro/CroCoreSections.tsx:227,415`, `seo/SeoCoreSections.tsx:712`, `dashboard/DashboardSubPages.tsx:430`, `geo/GeoReadinessSections.tsx:259` | Typed views per payload | VERIFIED |
| ARCH-01 | Duplicate report engines | `seo/reporting/seo_print_report.py` (4,384 lines), `seo_book_renderer.py` (3,761), `reports/adaptive_audit_book.py` (3,632), `aeo/reporting/audit_book.py` (2,653), `seo/reporting/seo_audit_book.py` (2,308), `reports/publishing_engine.py` (1,768); books now served by `reports/books/` | Retire unused engines after confirming no callers | VERIFIED |
| ARCH-02 | Oversized central modules | `orchestration/orchestrator.py` (5,062), `orchestration/runtime/task_cards.py` (4,853), `domain/models.py` (3,758) | Split by stage/domain (non-behavioural refactor) | VERIFIED |
| ARCH-03 | ~259 of 538 endpoints never referenced by the frontend; two GEO API stacks (`routers/geo_router.py`, `geo/api/routes.py`) | Route/frontend cross-reference (heuristic) | Inventory and deprecate; one GEO API | PARTIALLY VERIFIED |
| AI-03 | Cost accounting reports $0 for 666k tokens; prompt/output ratio ~40:1 | `report.telemetry` | Price table per provider/model; trim prompts | VERIFIED |
| CRAWL-03 | Orphan detection ignores discovered sitemap URLs | `orphan_pages.total_sitemap_urls = 0` vs `discovered_via_sitemap = 500` | Feed the sitemap list into orphan analysis | VERIFIED |
| INFRA-01 | Python version skew (Docker 3.12, local venv 3.14) | Dockerfiles vs `venv/lib/python3.14` | Pin one version | VERIFIED |

### P3

| ID | Issue | Status |
|---|---|---|
| CFG-01 | `backend/.env` defines `CLARITY_API_TOKEN` twice (empty, then a real token); the legacy `MicrosoftClarityConnector` falls back to that platform-wide token, which makes `test_phase4_cro_behavioral` environment-dependent. The legacy connector has no production callers (no current tenant leak). | VERIFIED |
| DET-06 | All 22 findings carry owner "Engineering" | VERIFIED (re-routed in reports) |
| TEST-02 | No `pytest-xdist` / `pytest-timeout`; the suite runs serially in 8 minutes | VERIFIED |
| AEO-01 | AEO pillar marked UNMEASURED although on-site answer coverage is measured; a design decision to document clearly in the UI | VERIFIED |

---

## 4. AI and evidence audit

### Agents

| Metric (reference run) | Value |
|---|---|
| Registered agents (`AGENT_REGISTRY`) | 123 (specialists 103, GEO 18, AEO 17, copywriting 5, deck 3; overlapping groups) |
| Registered agents present in the execution trace | 100 |
| Trace agents not in the registry | 3 (`agent_page_intelligence`, `worker_critic`, `worker_simulator`) |
| Trace outcomes | 74 completed · 18 unavailable · 9 unmeasured · 2 no status |
| Completed agents that produced ≥1 claim | **6 of 74** |
| Unavailable/unmeasured with a recorded reason | **0 of 27** |
| Tokens | 666,087 (649,905 in / 16,182 out); cost recorded $0.00 |
| AI review of deterministic findings | 50 reviewed, 50 confirmed, 0 false positives |

**Assessment.** Registration does not mean execution, and execution does not mean output. In this run the specialist workforce mostly ran without producing claims, and the critic did not discriminate. A per-agent review (prompt, input contract, output schema, validation, tests) for all 123 agents was **NOT VERIFIED** in this audit and is the first item of AI remediation.

### Grounding and hallucination risk

- **Low** for deterministic facts: titles, status codes, TTFB, WCAG checks, schema types and SERP widths come from code with hashed evidence.
- **High** for generated text: patches, remedies, causal chains and outcomes contained wrong-industry boilerplate and malformed HTML (AI-02). These now pass through sanitisation in the books, but the generators are unchanged.
- **Uncertainty is represented** in the canonical scorecard (unmeasured is excluded), but **not** in several engines (DET-01, DET-02, DET-03).

### Deterministic vs LLM responsibilities

Correctly deterministic: crawl, extraction, scoring, accessibility checks, SERP measurement. Should not need an LLM: owner routing, outcome text per rule type, evidence attachment. Benefits from an LLM, with validation: narrative synthesis, copy rewrites, patch generation, competitor reasoning.

### Evidence store

- **61 of 61** finding evidence references resolve to the ledger (117 entries; source types html, dom, http_header, schema, meta, link_graph, performance, security, external, crawl…).
- Content is SHA-256 hashed per record, with snapshot IDs.
- Gaps: relevance of attached evidence (EV-01), element anchoring of screenshots (5 of 22), and an integrity gate that checks presence rather than support.

---

## 5. Frontend and PDF gap analysis

### Frontend

| Screen / area | Finding | Status |
|---|---|---|
| All API calls | 104 of 104 call paths exist in the backend | VERIFIED |
| Billing → Plans & Tiers | Was raw JSON; replaced with tier cards, comparison table, packs and plans | Fixed this session |
| Finding drawer / detail | Evidence showed IDs and hashes only; now shows snippets, captures, patches and verification via the same model as the PDF | Fixed this session |
| CRO → Behavioural | Added PostHog/Clarity behaviour and heatmap panel | Fixed this session |
| Tools, Rubric, Admin, Presets, Audit compare, Findings evidence, SEO/CRO performance, CRO segments/forms/events, Dashboard sub-pages, GEO readiness evidence | Raw JSON dumps (FE-04) | Open |
| Mocks / fake data / hard-coded percentages | None found | VERIFIED |
| Charts and React Flow crawl graph (commit `841a353`) | — | NOT VERIFIED |
| Responsiveness, keyboard and screen-reader accessibility of the app | — | NOT VERIFIED |

### PDF / reports

- All five books (Complete, SEO, GEO, AEO, CRO) are generated from one data model (`backend/app/reports/books/`) shared with the frontend drill-down (`evidence_view`), so finding text, evidence and fixes cannot drift between the two. **VERIFIED.**
- Pages rendered and inspected; no raw enums, list reprs or `True/False/None` leaks (automated text scan). **VERIFIED.**
- PDFs inherit upstream defects: they now disclose or caveat them (failed live AI runs, filter-form caveat, CTA capture note), but cannot fix the source numbers (DATA-01, DET-05).
- Legacy per-section PDF export is broken (PDF-05).

### Cross-layer consistency matrix (reference run)

| Quantity | Stored report | API | Frontend | PDF | Consistent? |
|---|---|---|---|---|---|
| Composite score | 51.1 / 50.3 / 55.9 | All three | `score_overall` (source not traced) | 55.9 | **No** |
| CRO score | 61.8 (`cro_audit`) / 35.7 (canonical) | Both | Not traced | 35.7 | **No** |
| Click depth (3 product/collection pages) | 1 (assessments) / 4+ (depth report) | Both | Not traced | Finding text | **No** |
| Pages rendered | 5 (inventory) / 0 (scorecard, snapshot) | Both | — | — | **No** |
| Question coverage | 2/6, 10/10, 19/50 | All | AEO screens | Labelled separately | **Partially** |
| Live AI visibility | 270/270 failed; audit CERTIFIED | Both | — | Disclosed as failed | **No** (status) |
| Finding evidence references | 61/61 resolve | Same | Same (drill-down) | Same | **Yes** |
| Finding text / fix / verification | — | `evidence_view` | Drill-down | Books | **Yes** |

---

## 6. Remediation roadmap

| Order | ID(s) | Work | Depends on | Complexity | Done when |
|---|---|---|---|---|---|
| 1 | SEC-01 | Site write keys for event ingestion; org from key; caps and limits | — | M | Tests in SEC-01 pass |
| 2 | SEC-02, SEC-05 | SSRF validation on every hop; auth/limits on `/tools/*` | — | S | Private targets and redirects rejected |
| 3 | SEC-03 | Dedicated credential key, re-encryption, visible "reconnect" state | Secret management | S | No silently hidden integrations |
| 4 | SEC-04 | Login lockout/backoff; global rate limits | — | S | Brute-force test throttled |
| 5 | DATA-01, DET-05 (CRO score) | Single canonical score source; migrate history | — | M | Parity test green across API, frontend, PDF |
| 6 | AI-01, INT-01 | Explicit AI stage outcomes; PARTIAL status; reasons; review calibration; diagnose the 270 failures | Provider access | M–L | Forced-failure tests produce PARTIAL |
| 7 | DET-01–04 | Fix detectors and default-on-empty scores | — | M | Regression fixtures per false positive |
| 8 | EV-01 | Typed evidence attachment; relevance-aware gate | — | M | Gate fails a finding with unrelated evidence |
| 9 | AI-02 | Patch/remedy validation and business-model gating | — | M | Malformed and wrong-industry outputs rejected in tests |
| 10 | TEST-01, PDF-05 | Restore a green suite; fix section exports | — | M | 0 failing tests |
| 11 | OPS-01, SEC-07, INFRA-01 | CI, readiness probe, Sentry, JSON logs, non-root containers, one Python version | — | M | CI enforces tests; probe reflects dependencies |
| 12 | DB-01 | Consolidate persistence on PostgreSQL + Alembic | 10, 11 | L | One database; migrations reproducible; two instances run |
| 13 | FE-04, ARCH-01–03, REL-01–02 | Replace JSON dumps; retire dead engines and endpoints; logging; async-safe DB | 10 | M–L | No raw JSON screens; dead code removed |
| 14 | Per-agent AI audit | Prompt, contract, validation and tests for all 123 agents | 6 | L | Each agent rated operational / degraded / remove |

---

## 7. Implementation summary (changes already made in this working period)

**Fixed and verified:**
- GEO HTML report crash (`geo/reporting/geo_report_generator.py`, `geo_audit_book.py`).
- All five PDF books rebuilt on one data model with six-part findings, evidence relevance filtering, patch sanitisation, analyst caveats, PwC-style editorial layout and two-pass page numbering: `backend/app/reports/books/{data,render,theme}.py`; routing and versioned cache in `backend/app/reports/pdf_generator.py`; header/footer support in `backend/app/crawl/browser.py`.
- Unified finding drill-down: `evidence_view` in `backend/app/api/routes/audits/enterprise_contract.py`; `frontend/src/components/drawers/EvidenceDrilldown.tsx`, wired into `FindingDrawer.tsx` and `FindingDetailPage.tsx`.
- Billing Plans view: `frontend/src/features/billing/PlansCatalog.tsx`.
- Visitor behaviour and heatmaps (PostHog, Clarity): `backend/app/connectors/behavior/`, `backend/app/api/routes/audits/behavior.py`, `ExecutiveReport.behavior_analytics`, scorecard capability logic, CRO PDF subchapter, `frontend/src/features/cro/BehaviorHeatmapPanel.tsx`.

**Tests added:** `backend/tests/test_behavior_analytics.py` (9), `frontend/src/features/cro/BehaviorHeatmapPanel.test.tsx` (3). Six endpoint tests updated for the new book template.

**Test results (this audit):** backend **2,098 passed / 80 failed / 1 skipped**; frontend **53/53 passed**; TypeScript and ESLint clean. The failures inspected in areas touched this period trace to pre-existing causes (catalog count change, missing frontend catalog files, the legacy renderer, environment-dependent Clarity token), not to these changes. The remaining failures were not individually triaged.

**No fixes for the P0/P1 items in section 3 have been made yet**, except where marked "Mitigated".

---

## 8. Final enterprise-readiness assessment

| Domain | Rating | Basis |
|---|---|---|
| Backend architecture | **Not ready** | Very large central modules, duplicate engines, ~48% of endpoints unused, 116 swallowed exceptions, blocking DB calls in async code |
| AI intelligence | **Not ready** | Silent degradation certified as complete; 6 of 74 completed agents produced output; non-discriminating review; per-agent audit pending |
| Evidence gathering | **Partially ready** | Hashed, fully resolvable ledger; weak relevance and anchoring |
| Deterministic analysis | **Not ready** | Conflicting scores; missing data turned into defects or default scores; detector false positives |
| Integrations | **Partially ready** | Sound credential store and probes; key misconfiguration hides 41 connections; live AI search failing; behaviour connectors not live-tested |
| Frontend | **Partially ready** | Contracts intact, tests green; ~15 screens show raw JSON; charts and graph not audited |
| PDF / reporting | **Ready with caveats** | Rebuilt, consistent with the drill-down, inspected; depends on upstream data quality; section export broken |
| Security | **Not ready** | Cross-tenant event injection, unauthenticated SSRF, no login throttling, root containers |
| Infrastructure | **Not ready** | SQLite across 9 files, no CI, static health check, no non-root containers |
| Testing and observability | **Not ready** | 80 failing tests, no CI gate, no error tracking, tracing or structured logs |

### Remaining risks and untested areas

- **NOT VERIFIED:** extraction across CMSs other than Shopify; per-agent AI quality; frontend charts and graph; app accessibility; dependency vulnerability scan; production configuration and data; backup and restore.
- **BLOCKED:** live PostHog/Clarity validation, the cause of the 270 live-AI failures, and production database state (no access).
- **Incident note:** during this audit a command meant to mask `.env` values printed the local `CLARITY_API_TOKEN` into the session output. Rotate that token in Microsoft Clarity (Settings → Data Export) and update `backend/.env`.
