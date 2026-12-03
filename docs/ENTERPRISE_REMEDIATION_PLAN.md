# Dristik: Enterprise Remediation Plan

Baseline: `RUN_43B3727E` (alienhousenetworks.com): Complete, SEO, GEO, AEO and CRO audit books.
Method: each contradiction in the PDFs was traced back to the code that produced it. "Status" means the state of this repository on 2026-12-02, not an aspiration.

Legend: **DONE** = fixed in this pass, with a regression test · **PARTIAL** = code exists but is unreliable or not wired in · **MISSING** = not built.

---

## 0. What the five PDFs actually show (root causes in code)

| ID | Visible defect in the PDFs | Root cause in code | Status |
|----|----------------------------|--------------------|--------|
| G-01 | Master summary: "0 page(s) inspected" beside "5 of 19 URLs" | `reports/books/data.py::_narratives` read `data["pages_crawled"]`, a key that is never set. Only `pages_inspected` exists. | **DONE** |
| G-02 / G-03 | SEO brief: "0 verified findings… 0 critical, 0 high", next to a scorecard with 5 broken and 16 at-risk findings. It also leaks "cited_finding_ids… post-critic". | The AI narrator (`ai_report_narrator.py`) only receives findings with `verified_state == "VERIFIED"` (`narrative_validator.verified_findings_for_reporting`, gate 7). The books print every non-INFO finding. **Two different finding sets feed the same page.** | **DONE (root cause)**. The only setter of `verified_state=VERIFIED` (`verify_finding_ai_blocks`) is never called, so the gated set was empty in **every** run. The narrator and its `{{count.*}}` placeholders now use `domain/canonical.publishable_findings`, the same set the books print. The publication-layer guard stays as a backstop. |
| G-04 | GEO: "0 broken · 5 at-risk" (KPI), "0·1" (scorecard), "1 High / 11 Medium" (severity table) | The KPI counted owned + linked findings, the scorecard row counted owned only, and the severity table counts *issues* (findings + diagnostics). | **DONE** for findings: one definition (owned) with linked findings shown separately. The issues-vs-findings labelling is G-09, in Phase 1. |
| G-04b | Every measured GEO capability shows the same "56" | `domain/scoring/canonical_scorecard.py`: `ai_crawler_access`, `entity_intelligence` and `content_extractability` were all set to `geo_readiness.extractability_score`, **which is the composite of every GEO dimension**. | **DONE**: each capability now uses its own `dimension_scores[...]`, or is reported UNMEASURED. |
| G-06 | CRO-01 "No lead capture… form" while §1.4 lists `contact-form` and `modal-contact-form` (5 inputs) | CRO-01 is written by an LLM agent (`cro.form_friction.v3` task card), and nothing checks it against the deterministic `form_audit` inventory. | **DONE**: `books/reconcile.py` withholds "no form" claims that the inventory contradicts and discloses this in Appendix J. Separate presence / visibility / function / submission measurement is Phase 7. |
| G-07 | GEO-01 carries "WCAG 1.3.1 heading outline" evidence | The finding itself is GEO. The book's shared evidence pool attached WCAG scan rows to any finding that shares the word "heading". | **DONE**: the pool now respects pillar ownership (`_pool_item_fits`). |
| G-11 | No gate caught any of the above | `report_integrity_gate.py` and `validation_gate.py` check structure and tokens, not meaning. | **PARTIAL**: semantic reconciliation now runs at book build time and is disclosed in Appendix J. It does not yet *block* publication (Phase 2). |
| — | Master §0.6: "27 **verified** findings" | `core/monitoring/visual_intelligence.py` called every detected defect "verified". | **DONE**: now "detected issue(s)". |
| G-05 / G-09 | Findings, diagnostics, evidence rows and URLs are all called "issues" | No shared vocabulary between `issue_register.py`, the scorecard and the narrator | **DONE** for findings: `CanonicalCounts` (findings, verified, observed, site-scope, affected URLs, evidence records, pages). Relabelling the diagnostic register is still open. |
| G-08 | SEO-01 = SEO-11 (same H1, HIGH vs MEDIUM); SEO-06 = SEO-09 = SEO-15 (duplicate meta description) | `_merge_duplicates` merged only identical titles | **DONE** within a pillar: defect-signature merge (element + quoted value or "duplicate"), keeping the higher severity. A cross-pillar root-cause graph is Phase 8. |
| G-10 | Domain-level checks (robots, sitemap) report "1 of 5 URLs" | Site-scope checks are attributed to `/` | **DONE**: `finding_scope()` marks them site-wide, and they are excluded from affected-URL counts. |
| G-12 | Appendix divider and page numbering | `books/render.py` page map and the physical/printed page offset | Phase 9 |

Additional Phase 1 fixes:
* **One evidence vocabulary.** `domain/canonical/states.py` resolves the nine legacy status fields into `EvidenceState` (8 values) and `LifecycleState`. AI-critic agreement never yields VERIFIED. A developer marking a finding "FIXED" never yields VERIFIED_FIXED.
* **Critic-rejected findings were printed in the books.** `build_book_data` iterated raw findings. They are now excluded and listed in Appendix J.
* **"Confidence: verified (0.95)"** on single-source findings: each finding now prints its canonical evidence state, and only VERIFIED may say "verified". The narrator prompt carries the same rule and no longer contains the "VERIFIED FINDINGS (Post-Critic Only)" wording that leaked into the SEO brief.
* **One ownership rule.** `classify_pillars` moved to `domain/canonical/ownership.py`, and the narrator's separate category-keyword filter was removed.

Tests: `tests/test_book_reconciliation.py` (11) and `tests/test_canonical_finding_layer.py` (14) reproduce each **DONE** row with the real strings from the PDFs.

---

## 1. Structural problems that must be fixed before any new features

1. **Too many status vocabularies.** `domain/enums.py` has `VerificationStatus` (14 values, including CONFLICTED, CONTESTED and CONFLICTING), `FindingStatus` (22), `DiagnosticStatus` (14) and `EvidenceStatus` (8). The word "verified" means three different things: "passed the 7 integrity gates", "corroborated by a second source" and "fix retested". This is the direct cause of G-03.
   → Collapse them to the blueprint's eight evidence states (`OBSERVED, VERIFIED, PARTIALLY_VERIFIED, INCONCLUSIVE, UNMEASURED, DATA_UNAVAILABLE, CONTRADICTED, REQUIRES_HUMAN_REVIEW`) plus a separate **lifecycle** state (`DETECTED → ASSIGNED → IN_PROGRESS → FIXED → RETESTED → VERIFIED_FIXED`). Keep the old values as read-only aliases during migration.
2. **Several "finding sets" per run.** These all filter findings differently: `report.findings`, `canonicalize_report_findings`, `verified_findings_for_reporting`, `BookData.findings`, `IssueRegister.issues` and the SEO book renderer (`seo/reporting/seo_book_renderer.py`).
   → One function, `publishable_findings(report) -> List[CanonicalFinding]`, returns every finding with its status attached. Narrators, books, decks and the API all consume it and filter only by *status*, never by re-deriving.
3. **Two book renderers.** `reports/books/*` (all five books) and `seo/reporting/seo_book_renderer.py` both write SEO content with their own counting logic. → Retire the second renderer, or make it a pure view over `BookData`.

---

## 2. Phased plan (backend first; no UI redesign until Phase 10)

### Phase 1: Canonical data model (P0, about 2 weeks)
- `app/domain/canonical/` contains `CanonicalFinding`, `EvidenceRecord`, `RootCause` and `Manifestation(pillar, finding_id)`. Each `CanonicalFinding` has exactly one `owner_pillar` and zero or more `linked_pillars`.
- Add `publishable_findings()` (see §1.2). Point `ai_report_narrator.run_*` at it, passing each finding's status so prose can say "5 high-severity findings (0 independently verified)" truthfully.
- Separate counters, each with a fixed label used everywhere:
  `findings` (unique defects) · `detections` (rule hits) · `diagnostic_issues` (register rows) · `evidence_records` · `affected_urls`.
- Scope attribution: checks have `scope ∈ {site, template, url}`. Site-scope checks never print "1 of 5 URLs" (G-10).
- Root-cause IDs: findings that share `root_cause_id` collapse into one root cause with per-pillar manifestations (fixes SEO-01/SEO-11 double counting, G-08).
- **Acceptance:** for any run, `sum(owned findings per pillar) == total findings`. Every count printed in any of the 5 PDFs, 5 decks and the API equals the value from the one counter function (property test over stored reports).

### Phase 2: Scoring and reconciliation: **DONE (2026-12-02)**
- **Proxy scores removed** (`domain/scoring/canonical_scorecard.py`). Each capability is now scored from its own measurement (`measure_indexation`, `measure_internal_linking`, `measure_accessibility`, `measure_forms`, `measure_mobile`) or is UNMEASURED and leaves the denominator:
  - SEO `crawling_and_indexation` and `internal_linking` used to reuse the technical-SEO score;
  - CRO `ux_and_accessibility`, `form_intelligence` and `mobile_intelligence` used to all be the same `cro_score` (30% of CRO weight);
  - `on_page_seo` and `content_intelligence` no longer fall back to each other.
- **Published denominators.** Each pillar has `measured_weight`/`total_weight`, `unmeasured_capabilities`, a `confidence` band (HIGH/MEDIUM/LOW from measured weight and URL coverage) and per-capability `formula`. The scorecard has `score_basis` (SAMPLE vs FULL_SITE), `composite_confidence` and `composite_formula`. The API listing exposes these, and the audit list shows them under each score.
- **Score diff** (`domain/scoring/score_diff.py`) classifies every change as METHODOLOGY_CHANGED, COVERAGE_CHANGED, NEWLY_MEASURED, NO_LONGER_MEASURED or SCORE_CHANGED, and names which capabilities moved a pillar. It is exposed at `GET /analyses/{id}/score-diff?against={prev}` and attached to monthly continuous-audit comparisons.
- **Publication gate** (`reports/books/publication_gate.py`). The PDF export refuses (HTTP 422 with reasons) when count invariants break, internal pipeline wording appears anywhere in the rendered book, or the run date is missing or in the future. The HTML preview shows a red banner instead, so reviewers can inspect it. A reviewer with `findings:approve` can record an override at `POST /analyses/{id}/publication-override`. The override is bound to the exact blockers reviewed, and new blockers invalidate it. Status is at `GET /analyses/{id}/publication-gate`.
- **The no-op gate is now real.** Check #10 in `reports/validation_gate.py` ("severity count parity") counted severities and always passed. It now reconciles every AI document narrative against the canonical findings.
- **High-severity findings without resolvable evidence** are shown as unconfirmed (at risk), not "broken", and are disclosed in Appendix J.
- **Still open.** The 20-site regression corpus for "zero contradictions". `technical_seo` still uses the TECHNICAL_SEO category score, falling back to `honest.google_score`. `publication_status.py` still has its own six-level verification vocabulary and should map onto `EvidenceState`.

### Phase 3: Evidence and AI assurance: **DONE (2026-12-02)**
- **"Missing" now requires an explicit 404/410.**
  - The crawler treated a failed robots.txt fetch (timeout or network error) as "missing", and llms.txt was **never fetched**: `CrawlManifest` had no `llms_txt_found` field, so every reader's `getattr(..., False)` reported it missing on every run.
  - The crawler now probes both and records `PRESENT | MISSING | NOT_MEASURED` (`crawl/probe_status.py`). The specialist, reasoner and GEO readiness only report absence on MISSING.
- **Claim-vs-measurement validator** (`verification/claim_inventory.py`). This generalises the CRO-01 fix.
  - Absence claims covered: lead-capture forms, robots.txt, llms.txt, sitemap, FAQPage schema, any structured data, H1, HSTS, privacy policy and CTAs.
  - Each claim is compared with the measured inventory **before narratives are written**: present → CONTRADICTED (withheld); explicitly absent → VERIFIED by `code_check`. This is the first path that yields VERIFIED from an independent deterministic source.
  - Absence is never corroborated from a defaulted boolean.
- **Placeholder evidence bindings labelled.** Records like "pages_inspected=5 selector=robots.txt" describe where a check looked, not an observation. They are tagged `inspection_scope` and printed as such.
- **Sealed evidence ledger** (`domain/evidence/ledger_seal.py`). Each entry has a hash computed over its JSON-normalised form (stable across persistence), and the run has a ledger root hash. Entries now carry `captured_at`, and evidence older than 30 days is flagged stale. The pipeline records the verification result, and the publication gate blocks when entries changed after sealing.
- **Adjudication and calibration** (`verification/adjudication.py`).
  - The review queue covers CONTRADICTED, contested, unresolved-evidence and unverified HIGH/CRITICAL findings.
  - CONFIRM gives VERIFIED via `human_review`; REJECT withholds the finding everywhere. Decisions are append-only.
  - Calibration measures per-agent precision from those outcomes, with a flag when there are fewer than 20.
  - API: `GET/POST /analyses/{id}/adjudication`, `GET /analyses/calibration`.
- **Also fixed while completing Phase 3:**
  - **SEO-08 false defect.** "No image elements…" was reported as a verified defect when the site delivers visuals without `<img>`. The DOM analyser now counts img, picture, svg, CSS backgrounds and lazy placeholders. The claim validator contradicts "no images" when other visuals exist, and treats a page with no visuals as not applicable, not a defect.
  - **SEO-02 unsafe advice.** Ten places recommended `includeSubDomains`/`preload` unconditionally. One policy (`remediation/hsts_policy.py`) now recommends `max-age=31536000` and stages the rest behind a subdomain HTTPS check, and a test guards against regressions.
  - **TTFB vs Core Web Vitals.** The SEO performance capability is PARTIAL unless field (CrUX) or lab LCP/INP/CLS exist.
  - **Paid long pages truncated.** The text extractor capped every page at 100,000 characters (≈13,300 words) while 3-credit pages are sold as 24,000 words. The cap is now aligned with the page policy. This also fixes an order-dependent flaky crawler test.
- **Still open.** Agents do not yet declare `consumed_evidence_ids` / `MEASURING|INTERPRETING` in their output schema. The claim validator enforces the important consequence (interpreting agents cannot assert absence that a measurement contradicts), but the schema field itself is not added. Calibrated precision is not yet fed back into displayed confidence (needs ≥20 outcomes per agent).

### Phase 4: SEO: **DONE (2026-12-02)**
Scope note: SEO-01…SEO-18 *content* rewrites (the H1, titles, meta descriptions, OpenGraph, schema) are changes to the audited client site. Dristik's responsibility is to detect them accurately, avoid double-counting, and recommend safe fixes. That is what changed here.

| Finding | Engine change |
|---|---|
| SEO-02 | HSTS: one safe default with staged `includeSubDomains`/`preload` (`remediation/hsts_policy.py`). **CSP**: the DOM analyser records the external origins each page loads for scripts, styles, frames, images, fonts and media, plus any inline code. The recommendation is a site-specific **report-only** policy (`remediation/csp_policy.py`) with a rollout note, and never uses blanket `https:` sources. |
| SEO-05 | robots.txt "missing" only on an explicit 404/410 (Phase 3). |
| SEO-06/09/15 | Merged into one finding by defect signature (Phase 1). |
| SEO-08 | Visual-asset inventory and claim check (Phase 3). |
| SEO-11 | Merged into SEO-01 (Phase 1). |
| SEO-17 | Sitemap status `PRESENT/MISSING/NOT_MEASURED`. "Missing" requires a 404/410 and no sitemap declared in robots.txt. Severity is contextual: LOW and advisory when the site has ≤50 URLs and no orphans, MEDIUM otherwise. |

Scoring (§3.4):
* Separate capabilities: technical, crawling & indexation, on-page, content, structured data, internal linking, performance, **International SEO** (new), authority, search analytics.
* International SEO is NOT_APPLICABLE on single-locale sites and leaves the denominator.
* Every capability shows its **data source** (crawler / Search Console / CrUX / provider / live engines / analytics), its **affected URLs** (from canonical findings; site-wide findings are not URL counts) and its **method**. These appear in the scorecard and the book capability table.
* Methodology version is now `dristik_enterprise_v4.1`.

Acceptance (§3.5):
* **Crawl accounting** (`seo/crawl_accounting.py`): discovered = analysed + excluded + failed + deferred. Any gap, or exclusions without a reason, is disclosed in the scorecard and as a publication-gate warning.
* **No unverified indexability claims.** "noindex / not indexable" claims are checked against each page's meta robots and X-Robots-Tag.
* **Search Console vs crawler.** GSC-derived data is labelled by source.
* **Sample vs full site.** Scores are labelled `score_basis` SAMPLE/FULL_SITE (Phase 2).
* **Deterministic scores.** Covered by a SHA-reproducibility test (Phase 2).

Still open (need connectors or larger work):
* §3.3 keyword intelligence: GSC queries, cannibalisation and ranking changes need a connected Search Console.
* Competitor keyword gaps.
* Field CWV beyond CrUX availability.
* Hreflang reciprocity is scored from the existing international audit's issue list; return-tag fetching across locales is not expanded.

### Phase 5: GEO: **DONE (2026-12-03)**
Readiness (can engines extract and attribute answers), access (can they retrieve the pages) and visibility (do they actually mention and cite the brand) are measured independently. Methodology version is now `dristik_enterprise_v4.2`.

- **Ten independent GEO capabilities (§4.6).** These are computed in `domain/scoring/geo_capabilities.py`:
  - entity clarity, claim verifiability, knowledge coverage, content extractability, citation readiness, structured data, AI crawler accessibility, external authority, live retrieval visibility and citation quality;
  - each is scored from its own measurement, or is UNMEASURED / NOT_CONNECTED and leaves the denominator;
  - the readiness composite is no longer used as a fallback for content extractability;
  - content extractability no longer takes 40% of its value from the passage score, so it no longer double-counts citation readiness;
  - `rendering_compatibility`, `competitor_intelligence` and `citation_monitoring_and_verification` were removed. JavaScript parity is now in the crawler matrix. Competitor share of voice and persistence are now visibility metrics.
- **Five headline scores in the GEO book.** Readiness, crawler access, entity consistency, external authority and live visibility (`render.geo_five_scores`).
  - Live visibility is shown only when live engine answers were recorded.
  - The old KPI read `ai_visibility_scorecard.overall_score`, a field that does not exist, so it always printed "—".
- **Readiness is never shown as visibility.**
  - `validation_gate` overwrote a measured live citation score with the query-matrix average, which is predicted citability. That branch was removed.
  - `visual_intelligence` labelled the on-site GEO score "AI Citations". It is now labelled "AI Readiness" unless a live score exists.
- **Citation-readiness engine (§4.4)** (`geo/citation_passages.py`).
  - Every passage answers the ten questions: specific claim, direct answer, factual support, identifiable source, self-contained, original information, dates and units, linked sources, quotable, not contradicted.
  - Each check is stored per passage (True/False, or None when not applicable), together with a note.
  - Score = passed / applicable checks.
  - The tech keyword list (`api`, `aws`, `saas`…) that used to award points was removed, along with the topic-word passage ordering. Bare acronyms ("AI", "API") no longer count as specifics.
  - Contradictions are found across passages: different founding years, or different counts for the same noun.
  - No passages now gives `None`, not 40.
- **Entity across surfaces (§4.2)** (`geo/entity_surfaces.py`).
  - Inventories brand, parent, subsidiaries, products, services, people, locations, categories, audiences, partners, certifications, awards, research and external references.
  - Compares name, description, category, phone, email, location, founding year and website across the website, structured data, about page, social profiles, directories and external publications.
  - Detects duplicate Organization entities, mismatched social profiles, and handles that do not resemble the brand.
  - The consistency score carries an explicit "not authority" disclaimer.
  - Directory listings come from the authority connector: `citation_summary.listing_details` was added. The comparison re-runs after the connector attaches.
- **Crawler policy matrix (§4.3)** (`geo/crawler_policy_matrix.py`). Ten signals, each with its limitation stated:
  - robots.txt is parsed, and each of 13 named AI user agents is evaluated by purpose (training / retrieval / user fetch);
  - llms.txt and llms-full.txt are checked for validity (H1, links, soft-404 HTML) and accuracy (linked pages checked against the crawl);
  - HTML access, raw/rendered parity, canonicals, structured data, WAF/auth and freshness.
  - The crawler now probes `/llms-full.txt` and keeps both files' contents. It keeps robots.txt up to 100 kB (it was 2,000 characters, which could cut off the AI-crawler group being evaluated).
- **Live retrieval and citation tracking (§4.5).**
  - Every adapter response now records its `query`, via a wrapper on `execute_query` in `BaseGeoEngineAdapter`.
  - The visibility scorecard stores a per-answer `query_log` (query, intent, engine, model, timestamp, answer + SHA-256, citations, mentioned, cited, recommended).
  - Added metrics (`geo/live_visibility_metrics.py`): share of voice against configured competitors, using the same answers to the same queries; citation accuracy (each cited first-party URL checked against its crawled page); answer accuracy; citation persistence against the previous stored snapshot; query coverage.
  - Live visibility counts as MEASURED only when the query log exists. Rates without it are PARTIAL and fail acceptance.
- **GEO-01.** Heading-outline / WCAG 1.3.1 findings are owned by CRO. GEO is linked only when the title says the structure blocks extraction. The SEO fallback no longer links every "heading" finding to GEO.

Tests: `tests/geo/test_geo_phase5.py` (20).

Still open:
* Social profile pages are not fetched. Only the handles and the site-vs-sameAs link sets are compared.
* No connector supplies external publications yet, so that surface is always NOT_CONNECTED.
* Google AI Overviews and AI Mode are not queried. They are listed in `surfaces_not_queried`.
* Answer accuracy uses the observatory's rule-based claim judgement. It is not yet checked against the canonical entity facts.
* Citation persistence needs a previous snapshot in `geo_pipeline_store`. A first run reports it unmeasured.
* The frontend GEO workspace does not yet show the crawler matrix, entity surfaces, per-passage checks or the query log. They are in the API payload and the GEO book.

### Phase 6: AEO: **DONE (2026-12-03)**
AEO is scored question by question: what buyers ask, whether the site answers it, and whether answer engines surface that answer. Methodology version is now `dristik_enterprise_v4.3`.

- **Buyer question intelligence (§5.2)** (`aeo/question_intelligence.py`).
  - Questions come from named sources, each reported OBSERVED or NOT_CONNECTED: site question headings, FAQ/QAPage schema, the offering (profile services and products), Search Console queries, search suggestions, support conversations, sales objections, competitor FAQs, industry questions and customer research.
  - The 50-question buyer graph is included as a labelled *template* source. When nothing else supplies questions, `template_only` is set and question coverage is PARTIAL, not accepted.
  - Each question records its intent (informational / commercial / transactional / navigational / comparative / troubleshooting) and audience.
  - It also records the expected answer elements, the best canonical URL (with the reason), competing URLs, the existing answer, missing information, supporting evidence and competitor coverage (only when competitor FAQs are supplied).
  - Business value comes from intent, demand source, the offering and Search Console impressions.
  - Near-duplicates are consolidated, with the strongest demand source supplying the wording.
  - Unanswered questions are ranked by business value.
- **Answer quality (§5.3).** Ten dimensions per located answer: directness, completeness (intent-specific elements), factual accuracy (against first-party evidence and cross-page contradictions; no external fact-checking), clarity, readability (Flesch), specificity, evidence quality, freshness (history years such as "since 2019" do not count), question alignment and extractability. A dimension that cannot be judged is `None`.
- **Answer structure (§5.4).** Each canonical answer page is checked for FAQ/QAPage, HowTo, offering, Organization and Breadcrumb schema, author and dates, and a self canonical. It also checks whether FAQ schema questions are visible on the page. The disclaimer says schema does not guarantee enhanced results.
- **Live evaluation (§5.5).**
  - The highest-value non-template questions are put into the live suite verbatim (up to a third of the query budget; `audit_monitor._suite_with_aeo_questions`).
  - Live answers attach only to questions that were actually asked. Each records engine, timestamp, answer excerpt, whether the site appears, the cited page, whether that page is the canonical one, correctness against the crawled page, and competitors mentioned.
  - **Fixed:** the AEO suite was fed `blackboard.ai_search_evaluations`, which are SIMULATED answers from the simulator worker, and marked them CONNECTED. They were dropped only because the field names did not match. Live evaluation now reads only the recorded live query log.
- **Six separate measurements:** on-site coverage (crawl), search-result visibility (Search Console top-10 only), AI answer visibility, citation presence, citation correctness (live engine) and referral traffic (analytics). Each has its own denominator and source, and none is combined with another.
- **History.** Per-question status, canonical URL and quality are stored per run (`aeo_analytics_history`, version `aeo-question-coverage-v1`). Each run reports newly answered, lost and moved questions against the previous one.
- **AEO-01 (deterministic).** Question-like headings that state no question, and question headings with no answer beneath them, become `aeo_question_heading_*` findings. Each names the canonical answer URL where another page answers it. The pre-pass runs whenever AEO is selected, independent of GEO.
- **Scorecard.**
  - AEO capabilities are question coverage, intent classification, answer quality, answer structure, search-result visibility, AI answer visibility (per question), citation presence, answer accuracy, AI referral and persistence.
  - `multi_engine_execution` and `brand_mention_and_sov` were removed: they reused GEO's brand-level rates, so one observation was counted in two pillars.
  - GEO live visibility now uses the mean of the mention and citation rates, so a measured zero citation rate still counts.

Tests: `tests/test_aeo_phase6.py` (12).

Still open:
* There are no connectors yet for search suggestions, support conversations, sales objections, competitor FAQs or industry questions. `build_question_intelligence(external_sources=…, competitor_faqs=…)` accepts them, but the pipeline does not supply them.
* Search-result visibility uses only the 8 top Search Console queries that `google_report` exposes, and only exact question matches.
* Google AI Overviews / AI Mode are not queried.
* Question matching and answer location are lexical (term overlap). Semantic matching through the existing embedding clusterer is not wired in.
* The frontend AEO workspace does not show the question table yet. It is in `aeo_intelligence.question_intelligence` and the AEO book.

### Phase 7: CRO: **DONE (2026-12-03)**
CRO now tests whether visitors can become customers, and grades every issue by its evidence. Methodology version is now `dristik_enterprise_v4.4`.

- **Conversion lab** (`cro/conversion_lab.py`).
  - Static discovery on up to 25 pages finds 15 conversion action types: contact, demo, quote, booking, registration, sign-up, checkout, payment, application, newsletter, download, phone, WhatsApp, email and chat.
  - It classifies every form by purpose and checks labels, autocomplete, input types, required fields, privacy notice and captcha.
  - Live Playwright runs on the homepage plus the two pages with the most lead forms or routes, at desktop and mobile.
  - Each action is scored on the ten §6.2 dimensions. A dimension the evidence cannot settle stays `None`.
- **CRO-01: four separate form states.**
  - *present* (DOM).
  - *visible* (rendered; `VISIBLE_AFTER_TRIGGER` when a modal trigger reveals it).
  - *operable* (every field has an accessible name and takes focus; a submit control exists).
  - *submits*: `VERIFIED` only in an authorised sandbox. Otherwise the probe runs with every network request blocked and records `REQUEST_BLOCKED_BY_AUDIT` (the form tried to send), `VALIDATION_BLOCKED` or `NO_RESPONSE`.
  - Empty-submit error identification is captured, and payment and checkout forms are never probed.
  - The claim validator now contradicts "no lead capture" from the lab inventory.
- **Interactive tests and evidence.** Click outcome for each CTA (navigated with HTTP status / opened dialog / changed page / no observable effect), real Tab-key focus order and focus visibility, skip link and its target, mobile menu, modal focus and Escape, sticky CTA, reflow at 320 px, and horizontal overflow. The lab also keeps:
  - highlighted screenshots of failing regions;
  - console errors and network failures;
  - a step-by-step transcript.
- **Safety.** Mutating requests and analytics/ad collection endpoints (GA4, GTM collect, Meta, Bing, Clarity, Hotjar, PostHog, Segment, Mixpanel, LinkedIn, TikTok) are blocked throughout, so an audit adds no pageviews or events to the client's analytics. Probes use `example.invalid` test values. External links are status-checked, never clicked. A test asserts that no POST reaches the server.
- **Accessibility (§6.4).** axe-core 4.14.1 (WCAG 2.0/2.1/2.2 A and AA tags) is vendored at `cro/accessibility/vendor/`; its SHA-256 is checked against axe's published SRI before injection.
  - Violations list rule, impact, WCAG tags, elements and examples, with reproduction steps.
  - Eleven criteria that automation cannot settle are listed separately for manual review, with a "not a conformance claim" disclaimer.
  - The book KPI no longer prints a static-check percentage as "WCAG 2.2 AA".
- **UX and evidence levels (§6.5-6.6)** (`cro/conversion_intelligence.py`). Every issue is graded `POTENTIAL_UX_ISSUE`, `OBSERVED_FAILURE`, `MEASURED_ABANDONMENT` or `VERIFIED_REVENUE_IMPACT`. Issues covered:
  - hidden or behind-trigger forms, inoperable forms, submits with no response, missing error identification, input semantics;
  - dead buttons, broken destinations, vague CTA labels, no CTA above the fold;
  - no skip link, invisible focus, mobile menu, modal traps, reflow and overflow;
  - no customer proof, no commercial destination (CRO-04), dead-end pages, no analytics tag.
- **Funnel (§6.6).** Visitors → CTA interactions → form starts → completed leads come from GA4 sessions, events and key events. Stages without data are not estimated. Conversion rate, abandonment and revenue appear only when analytics measured them. A before/after conversion-rate comparison is stored per run (`cro-conversion-v1`).
- **Deterministic findings.** One finding per issue type, plus one per axe rule. Each carries its evidence level, every affected URL as evidence, and a WCAG reference where relevant. They replace the LLM-only CRO-01…06 judgements and are added to the final findings before the narratives are written.
- **Wiring fix.** The old orchestrator block counted `execution_mode == "live_browser"` and `status`, fields that do not exist, and passed crawl HTML so the live browser never ran. Its results were also discarded. Browser testing therefore never reached any report.
- **Scorecard.** CRO capabilities are automated accessibility (axe, impact-weighted; static checks only as PARTIAL), UX, conversion paths, interactive testing, forms (four states), mobile, funnel (measurement coverage, not performance), revenue, replay, heatmaps, experiments and remediation. `ux_and_accessibility`, which averaged UX with WCAG, was removed.

Tests: `tests/test_cro_phase7.py` (11, including a live Chromium run against `tests/fixtures/cro_site`).

**Follow-up (2026-12-03): Phase 7 open items closed.**
- **GA4 events, segments and revenue.** `query_ga4_conversion_reports` runs one `batchRunReports` call with five reports (it tries `keyEvents`, then `conversions` for older properties):
  - every event with its count;
  - device and channel segments (sessions, key events, revenue);
  - landing pages with revenue and bounce rate;
  - revenue totals and transactions.
  - Failures are non-fatal, and the analytics channel now carries `events`, `devices`, `sources`, `landing_page_revenue` and `revenue`.
  - The funnel uses CTA events (`cta_click`, `button_click`, …), `form_start` and lead events (`generate_lead`, `form_submit`, …). It reports CTA click-through, form abandonment and per-segment conversion rates.
- **Revenue attribution** (`revenue_attribution`). Revenue by channel, device and landing page, only when GA4 shows transactions, purchase events or revenue; otherwise NOT_TRACKED. Observed failures on revenue-bearing pages show that page's share of attributed revenue, labelled as attribution, never as estimated impact. The `revenue_attribution` capability now scores attribution coverage.
- **GTM inspection** (`cro/gtm_inspector.py`).
  - Reads each published container (`gtm.js?id=GTM-…`, the public file browsers load) without executing it.
  - Reports GA4 measurement IDs, GA4 event names, lead events, Ads conversion and custom HTML tag counts, and auto-event listeners (form submit, clicks, visibility, scroll, history).
  - Gaps such as "lead forms but no form-submit trigger or lead event" and "CTAs but no click trigger" become observed measurement issues.
  - Verified against a real published container.
- **Test authorisations** (`cro/lab_store.py`; `POST/GET/DELETE /cro/test-authorizations`, `org:manage`, audit-logged).
  - Each authorisation covers one domain and needs an explicit attestation.
  - It lists https sandbox endpoint prefixes (on the audited domain unless third-party sandboxes are explicitly confirmed) and the journeys allowed: `lead_forms`, `booking`, `login`, `checkout`.
  - It lasts 30 days at most and can be revoked. Test-account credentials are Fernet-encrypted at rest and never returned.
  - The lab submits only to listed prefixes, and only for authorised journeys; payment-like URLs also need `checkout`. A submission is `VERIFIED` only on a 2xx/3xx sandbox response; an error response is `SUBMISSION_FAILED` (a HIGH finding).
  - `login_state` logs in with the test account and the lab then tests `post_login_urls` as `logged_in`.
- **Video and storage.** Each live viewport is recorded (WebM). Screenshots and videos are moved into content-addressed storage and indexed by organisation and analysis. They are served at `GET /cro/artifacts/{hash}` only to the owning organisation. Issues link their highlighted screenshot.

Tests: `tests/test_cro_gaps_closed.py` (11). The live tests cover a verified sandbox submission (the authorised test values arrive at the endpoint), a server error becoming SUBMISSION_FAILED, an unlisted endpoint staying blocked, the login journey and video capture.

Still open: the frontend has no screen yet for creating authorisations (API only). GTM workspace drafts and server-side tagging are not visible from the published container.

### Phase 8: Root cause and remediation (P2)
Root-cause graph from Phase 1. Priority = f(severity, business relevance, URLs/templates affected, confidence, effort, dependencies). The lifecycle state machine (`verification/state_machine.py`): a developer marking a finding "fixed" never closes it; only a retest does. Patches (`remediation/`, 6.3k lines) are framework-aware, require approval, and keep before/after snapshots and a rollback.

### Phase 9: Deliverables (P2)
The master book summarises and links to findings rather than repeating them. Every finding follows the 12-part standard (observation → limitations). Publication QA runs on the rendered PDF: printed vs physical page numbers, empty chapters, orphan headings, truncated tables, and dates matching the run. Decks (`reports/deck`, 4.3k lines): 12–16 slides per pillar and 16–22 for the complete deck, one message per slide, source footers.

### Phase 10: Frontend and platform (P2)
Rebuild only after the Phase 1 contracts are frozen: findings explorer, evidence viewer, remediation workspace, agent timeline. Add RBAC, approvals, audit logs, retention, scheduled audits and alerts.

---

## 3. Accuracy benchmark (start alongside Phase 2)
20+ sites covering different stacks and industries. A specialist audits each one blind, and we measure precision and recall per severity, evidence traceability, score reproducibility and cross-report reconciliation. Targets (engineering goals, not current results): critical/high precision ≥95%, overall ≥90%, traceability 100%, reproducibility 100%, unsupported verified claims 0, publication-blocking contradictions 0.

## 4. Not achievable from code alone
Live AI visibility, GSC/GA4 metrics, backlink authority and revenue impact all need connected credentials and real query budgets. Until those are connected the reports must say UNMEASURED. That is the honest state, not a defect to work around.
