# Enterprise Value-Loop Gap Audit (SEO · GEO · AEO · CRO)

**Date:** 2026-12-15
**Test applied to every feature:** does it make the client's site measurably better (indexed, ranked, cited by AI engines, converting), and can Dristik prove it? A report or a score on its own does not pass.

Status key: **FIXED** (changed in this pass, with tests) · **GAP** (confirmed in code, still open) · **OK** (meets the bar on inspection) · **NOT YET AUDITED**

---

## 1. Loop step × pillar matrix

| Step | SEO | GEO (AI answers) | AEO | CRO |
|---|---|---|---|---|
| 1. Find | OK: crawler, 16 analyzers | OK: real engine runs, citation store | OK: 55-point taxonomy | OK: heuristics + GA4 funnel |
| 2. Analyse / prioritise | **FIXED**: priority now weighted by GSC traffic at stake per page | **FIXED**: opportunities value-ranked (consistency, intent, priority, engine share of GA4 AI visits, prominence, feasibility) | **FIXED** (same ranking) | **FIXED**: findings on revenue-carrying pages ranked first; 5 rendered checks (CTA above fold, tap targets, JS errors, contrast, keyboard) now measured instead of NOT_TESTED |
| 3. Report | **FIXED**: patch queue ordered by priority with "why"; report execution chapter opens with ranked "Fix first" | **FIXED**: opportunity list shows rank, value score and reason | same | Findings carry revenue-at-stake in "why it matters" |
| 4. Recommend (the fix itself) | **FIXED**: template titles, metas and H1s were identical on every page; 404s auto-redirected to home; any schema finding got a generic `WebSite` block | GAP: content studio drafts not checked for duplication against existing pages | **FIXED**: FAQPage, BreadcrumbList, Article and Product JSON-LD built from the page's own visible content; refused with a reason when a fact (price, date, Q&A) is not on the page | GAP: copy fix inserts the same value-prop paragraph |
| 5. Fix (apply to site) | **FIXED** on WordPress, Shopify, Webflow, Cloudflare edge and GitHub: read-back-or-fail, restore on failure, no append/guess | Via the same connectors | same | Experiments need the first-party SDK; OK when it is installed |
| 6. Verify live | **FIXED**: GitHub PR merge state, semantic JSON-LD/title/meta matching, daily retries | **FIXED** (shared verifier) | **FIXED** | **FIXED** |
| 7. Monitor | **FIXED**: after each measurement the fix is re-verified; `fix_reverted` and `fix_regression` (with rollback suggestion) alerts; Google URL Inspection tracks recrawl, outcome waits (`AWAITING_RECRAWL`) until Google has seen the fix | OK | OK | Partial |
| 8. Outcome / ROI | **FIXED**: real per-page before/after with control group | **FIXED**: AI citation rate before/after on the same prompts | **FIXED** (same as GEO) | **FIXED**: GA4 landing-page conversions/revenue before/after |

---

## 2. What was broken in the value loop, and what changed

### 2.1 Outcome measurement never ran (critical)
* `workers/scheduler.py` called `evaluate_job()` without a telemetry reader, so every T+14/30/60-day job either went to `CONNECTOR_REQUIRED` or was marked **COMPLETED with `observed: false`**. No fix ever had its search, AI or conversion effect measured.
* GSC was only ever queried as "last 28 days, top 25 rows". There was no way to compare one page before and after a date.

**Now** (`monitoring/outcome_measurement.py`):
* Equal, whole-week pre/post windows around the go-live date, respecting GSC's ~3-day lag.
* Difference-in-differences against the rest of the site (sitewide growth is not credited to the fix).
* Poisson z-test on clicks/impressions/sessions; two-proportion z-test on AI citation rate. Verdict is IMPROVED / NO_SIGNIFICANT_CHANGE / DECLINED / INSUFFICIENT_DATA.
* AI citations are counted only on prompts tracked in both windows, so adding prompts cannot fake a gain.
* Revenue only from GA4 revenue lift, or significant click lift × measured site revenue per session. Never an assumed value per click.
* Flags other fixes that went live on the same page in the window (confounding).
* Too-early jobs are re-scheduled. Linked connectors that return no data give `INCONCLUSIVE`, never `COMPLETED`.
* The growth board API returns `measured_impact`, and the UI shows net clicks, conversions, revenue, verdicts and a per-fix table.

### 2.2 The outcome clock started at the wrong time
* GitHub fixes were "DEPLOYED" when the PR **opened**. The GitHub verifier was a stub that always returned "pending", so every GitHub fix failed T+1d and was measured from a date it was not live.

**Now:** the real PR state is read. Open means keep checking daily (later milestones wait as `AWAITING_GO_LIVE`). Closed unmerged means the outcome jobs are cancelled. Merged and served on the live page means `live_at` = merge time and all milestones are re-dated from it.

### 2.3 WordPress fixes could damage pages or report false success
| Was | Now |
|---|---|
| Text to replace not found, so the fix was **appended to the bottom of the page** | Refused; nothing is written |
| Any patch with "meta" or "title" in its *name* wrote into meta description (e.g. "Fix duplicate H1 title") | Field chosen by explicit `seo_field`, then by the markup, then by exact phrases |
| Yoast/Rank Math keys silently ignored by REST, 200 returned, recorded as DEPLOYED | Change is read back; if it was not stored, the original is restored and the deploy fails with the reason |
| `<script>` JSON-LD stripped by kses for non-admin users, still marked success | Detected on read-back; content restored; failure explains `unfiltered_html` |
| Homepage or unmatched URL created a **junk draft post** counted as deployed | Homepage resolves the static front page; unmatched URLs fail; drafts only when explicitly requested, and a draft is never "deployed" |
| Same JSON-LD re-applied = duplicate block | No-op when already present |

### 2.4 Verification was byte-exact
Reformatted JSON-LD, escaped titles and CMS-normalised markup failed real fixes, while a stray word could pass a missing one. **Now** JSON-LD is compared as data (subset match, `@graph` aware), titles and meta by value, body changes by visible text. A fix whose replaced text is still on the page is not verified.

### 2.5 Recommended fixes created new SEO problems
`remediation/patch_engine.py` is what the client gets whenever the AI synthesizer does not cover a finding or the LLM is down:
* Every page got the same meta description, title pattern and H1 (`"{Brand} — {niche}"` with Tailwind classes the site does not have). **Now** each is built from that page's own copy and H1/title, and repeats are blocked.
* Every 404 was 301'd to the homepage and **auto-approved** (Google treats that as soft-404). **Now** it goes to the closest live page by path similarity or is blocked ("redirect to the replacement or return 410"); 5xx is never redirected.
* Any schema finding (Product, FAQ, Article…) got an auto-approved generic `WebSite` block. **Now** only Organization/WebSite are generated from the verified profile. Other types are blocked with what is needed.
* A page that could not be matched borrowed the homepage's title/H1 as the "before" snippet. **Now** only the homepage uses the default page.

### 2.6 Prioritisation ignored where the traffic is
The 9-factor engine had no demand input, so the same defect ranked equally on the top revenue page and on a dead page. **Now** with Search Console connected, 25% of the score is the measured search demand on the affected pages, and `why_first` states the clicks and impressions at stake.

---

### 2.7 Batch 2 (same day)
- **Connectors**: Shopify JSON-LD is now rendered (render tag in `layout/theme.liquid`, scoped to the page path, with rollback); products/pages/collections mapped by handle, never guessed; SEO through `global.title_tag/description_tag` metafields with read-back. Webflow never falls back to the first page, writes JSON-LD to page custom code, publishes only when `auto_publish` is set (otherwise STAGED). Cloudflare edge rules validated, inserted if the tag is missing, KV read back, field-level rollback. GitHub finds the real file by code search and refuses ambiguous edits instead of overwriting files.
- **Alerts and rollback**: declined/mixed outcomes raise `fix_regression` with a rollback suggestion; a fix no longer live raises `fix_reverted`.
- **Indexing**: sitemap resubmission after go-live (needs write scope); Google URL Inspection after go-live; the outcome is held as `AWAITING_RECRAWL` until Google has crawled the fixed page.
- **Ranking everywhere**: patch queue (search demand), AI citation opportunities (value score), CRO findings (GA4 page revenue), report "Fix first".
- **Page-specific schema**: `remediation/schema_builder.py`; page-derived markup requires human approval.
- **CRO rendered checks**: conversion-lab Playwright measurements now feed five rules that were always NOT_TESTED.

### 2.8 Batch 3
- **Whole-site crawl** (`crawl/site_index.py`, `api/routes/audits/deep_crawls.py`): the deep crawl now stores title, meta, canonical, noindex, H1s, word count and a content hash for every page; opens nested and gzipped sitemaps; fetches 6 URLs at a time (1 when robots.txt sets a crawl delay); re-crawls incrementally (ETag / Last-Modified → 304, links carried over); and reports 13 site-wide checks over every page (duplicate titles/metas/content, thin, orphans, noindex/non-200/canonicalised URLs in the sitemap, broken pages), ranked by Search Console clicks at stake. `GET /deep-crawls/{id}/findings` and `/changes`. Weekly automatic re-crawl from the scheduler.
- **Learning** (`remediation/learning.py`): each outcome job records the fix type; after 3+ measured outcomes, a fix type that made results worse in ≥34% of them loses confidence and is no longer auto-applied, with the reason shown in the fix queue and on the dashboard.
- **GEO drafts**: new "Competing pages on your site" gate: Search Console pages already earning impressions for the target query, plus same-topic pages from the site index. A ranking page fails the gate (advisory) and the draft is pointed at updating that page.
- **AEO answer blocks**: answers are quoted from the site's own content (or an approved brand fact whose whole key matches); no grounding → a clearly marked brief that is not deployable. HTML is escaped, schema is `FAQPage`, and the re-test checks that the answer itself is now on the page (not just the question's words).
- **CRO winner rollout**: never deploys a placeholder comment; with a control snippet the winner replaces the original markup; with no stored variant it becomes a blocked developer task.
- **Dashboard**: "Fix first" and "Measured impact of fixes" on the Command Center.
- **Live validation script** (`backend/scripts/live_validation.py`): read-only end-to-end check of crawl, Search Console, URL Inspection, write scope, GA4, demand, every connector, the verifier and an outcome dry run on a real site; exit code = number of failures.

### 2.9 Batch 4
- **CRO fixes are page-specific** (`remediation/cro_copy.py`): every conversion/content finding used to get the business profile's value proposition as `<p class="value-prop">` replacing `<!-- Vague copy -->` (present on no page, so unappliable). Now each finding gets one concrete change located in the page's own source, one patch per element so each is applied and read back on its own: vague CTA labels renamed from where the link goes or what the form does ("Learn more" → "See pricing", "Submit" → "Send message"); form fields given `autocomplete`, `type=email/tel` and accessible names; the site's own guarantee / returns / rating sentence quoted next to the primary CTA (never invented: no proof on the site → blocked); a skip link first in `<body>`; a `:focus-visible` style; a GA4 `generate_lead` / `cta_click` tracker; a broken CTA pointed at the closest live page; and the hero sub-headline placed under the real H1. Behaviour defects (dead buttons, failing forms, menus) become developer tasks with no markup.
- **Guardrails are computed** (`cro/guardrails.py`): revenue per visitor, form-submit error rate, rage/dead-click rate and refund rate per arm, from first-party events after each visitor's exposure. BREACHED = worse by ≥5% and one-sided p < 0.05/4 (Bonferroni over four guardrails); too little data is NOT_MEASURED, never "OK". A measured breach stops the test (`STOPPED_GUARDRAIL`) and blocks rollout; the approver cannot override it. With no measured guardrail, rollout needs an explicit confirmation. The other experiment flow replaces typed-in deltas with measured ones and labels each guardrail's source. The rollout screen shows the guardrail table instead of a "got worse" checkbox.
- **Deep crawl → audit** (`crawl/audit_sampling.py`): the audit reads first (up to 60% of its page budget) the pages the latest deep crawl ranks highest: most Search Console traffic, changed since the previous crawl, the worst-traffic example of each site-wide defect, and recently updated sitemap pages. Site-wide defects measured over every page join the audit's findings, so they reach the report, the priority plan and the fix queue (sitemap, orphan, duplicate-content and rendering defects as briefs; broken pages as redirects). The report states which pages were chosen from the deep crawl and why.
- **Rendered pass**: a page whose HTML is an empty JavaScript shell is rendered in headless Chromium (2 at a time, 500 per job by default, `DEEP_CRAWL_MAX_RENDERED`); its rendered title, H1, text and links are used, so JavaScript apps are crawled past the home page. New checks: "content appears only after JavaScript runs" (AI crawlers do not run JavaScript) and "JavaScript pages that did not render".

## 3. Open gaps, in priority order

1. **Pilot on a real site** (most important): run `scripts/live_validation.py` until it has no FAILs, then deploy 3–5 fixes through the connectors and let them reach the T+30d milestone. Only then is the loop proven.
2. **Search Console write scope**: decide whether to request `webmasters` (not read-only) at connect time so sitemaps can be resubmitted after fixes.
3. **CRO copy rewrites** beyond labels and placement (a new headline or offer) still need a person: Dristik places and renames what the site already says, it does not write new claims.
4. **Guardrails need the SDK**: they are computed only when the site sends `experiment_exposure` and conversion events; experiments run purely in an external tool still rely on the approver's confirmation.
5. **Deep-crawl screen**: site-wide findings reach the audit report and fix queue, but the Deep Crawls tab does not list them yet.

Not yet audited in depth: per-pillar report templates beyond the roadmap chapter; frontend screens other than the Command Center, fix queue, growth board, AI opportunities and GEO studio gates.
