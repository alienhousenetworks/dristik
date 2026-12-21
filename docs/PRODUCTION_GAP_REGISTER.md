# Production gap register

Verified against the code on 2026-12-21. Each line: what the assessment claimed, what the code actually does,
what changed, and how to verify. "Fixed" means code plus tests were pushed; "Open" means a decision or access
(credentials, a server) is needed.

Baseline before changes: `pytest tests` → 3383 passed, 25 skipped (SQLite). After: 3403 passed, 25 skipped; frontend vitest 309 passed, tsc clean.

## P0

### GEO schedules never ran (fixed: 2f33c93)
- Claim confirmed: `geo_monitoring_schedules` was written by `GEOMonitoringEngine.create_schedule` and read only by list endpoints. The UI even said "saved but not run".
- Now: `app/geo/schedule_runner.py` is dispatched hourly by `app/workers/scheduler.py`. Due schedules run as `monitoring`-mode GEO audits through the normal orchestrator (live adapters, budget cap, evidence, drift alerts). A compare-and-set claim gives exactly-once execution across processes, a stale RUNNING claim is retried, and every run records COMPLETED, PARTIAL or FAILED with detail.
- API: PATCH (pause, cadence, budget), DELETE, POST `/run`. The list includes `next_run_at`. Controls are in the GEO Changes section.
- Verify: `tests/geo/test_geo_schedule_runner.py`.

### Job framework (already present, no change)
- `app/workers/queue.py` already has: persistent `background_jobs`, atomic lease claiming (SQLite conditional UPDATE / Postgres), lease renewal while a job runs, exponential backoff retries, dead-letter (`failed` after max attempts), cancellation, idempotency keys, and crash recovery (`requeue_expired_leases`). Building a second framework would duplicate it.

### Worker/scheduler visibility across servers (fixed: 0b82d6b)
- The worker heartbeat was a local `/tmp` file, readable only by the container health check. The worker and scheduler now also write `ops_heartbeats` in the shared database.

### Capability registry computed from real runs (fixed: 0b82d6b, f2fcb84)
- `app/data_platform/capability_status.py` and `GET /api/v1/platform/capabilities`, shown on the Platform → Capabilities tab.
- It covers: database, worker, scheduler, jobs, email transport, site audits, position tracking, scheduled GEO, AI visibility, each integration, alerts, and remediation per CMS.
- OPERATIONAL only after a recent successful real execution. Verify: `tests/test_capability_status.py`.

### Database (partly fixed: d7d4358; open: production cut-over)
- Postgres compatibility (`app/db/compat.py`), the worker split and `python -m app.db.sqlite_to_postgres` already exist (docs/MULTI_SERVER_POSTGRES.md).
- Fixed: `scripts/backup_restore_verify.sh` backed up only `dristik.db`, which is 1 of 12 store files locally. It now backs up and integrity-checks every store, and supports `pg_dump`.
- Fixed: SQLite with `ENVIRONMENT=production` reports DEGRADED on the Capabilities tab.
- Open: switching the live server to Postgres needs a migration run and a maintenance window. The default was not changed, because forcing it would stop the current SQLite server at startup.

## P1

### Crawler restart safety (fixed: 324ab81)
- Checkpointing and resume already existed (`CrawlScheduler.checkpoint_state`, `run_id=analysis_id`), but they wrote only a local file. A retry on another worker host restarted the crawl from zero. Checkpoints now go to a `crawl_checkpoints` table, with the file as a fallback, and write failures are logged.
- Open: a load test of a 500+ page crawl and a kill-and-resume test against a real site. This needs a target site and a running server.

### GSC/GA4 and integrations (present; status now visible)
- `app/enterprise_integrations/framework.py` already refreshes OAuth tokens on 401, `scheduler.tick` runs syncs, and `ig_sync_runs` records failures. Each connection now shows on the Capabilities tab. A connection that is missing shows as NOT_CONNECTED, never as zero.
- Open: a live provider test needs real Google credentials.

### CMS remediation (levels fixed: f2fcb84)
- GitHub, WordPress, Webflow and Shopify all implement apply, rollback and verify. The patch route already enforces approval, debits credits, records the deployment, and schedules an outcome check.
- Now: each platform's level (WRITE_VERIFIED, WRITE_SUPPORTED, DRY_RUN, WRITE_FAILED, NOT_EXERCISED) is computed from real deployments. Nothing is claimed for a platform that has never deployed.

### CRO measurement (fixed: eaa1a79)
- Both funnel engines called any non-zero sample MEASURED, and a test asserted that 2 sessions meant "MEASURED, 50%". Below 30 sessions, the result is now INSUFFICIENT_DATA. Experiments already enforce required sample sizes.

### Position tracking (fixed: f38a9c4)
- Added rank-drop and lost-top-10 alerts and the ranking update email.
- Fixed 2026-12-22: one rank tracker. Position Tracking (`/projects/{id}/rankings`) is kept because it carries device, country, competitors, SERP features, AI Overview ownership, drop alerts and the update email. `app/research/rank_merge.py` moves legacy `/intelligence/keywords` keywords and their history into the project whose domain matches, once and idempotently. The daily scheduler runs the merge and no longer pays for legacy SERP checks. The legacy routes return 410 `RANK_TRACKER_MERGED` with the replacement path and any keyword that matched no project. The SEO workspace panel now reads Position Tracking data. Keyword gap (`POST /intelligence/keywords/gap`) stays.

### Frontend parity (fixed 2026-12-22: every customer route has a decision)
- `scripts/api_frontend_parity.py` → `docs/API_FRONTEND_PARITY.md`. The "389 with no screen" count was mostly a scanner limit. It missed hook base functions (`const base = (pid) => ...`), `${encodeURIComponent(..)}` paths, imported `API_BASE` links, relative export file names, and the Explore page, which renders forms for 490 operations from `capabilities.json`. With those fixed, of 1320 routes: 1031 are called by a screen, 158 are reached only from Explore, 31 are retired, 35 have a recorded decision (3 screen, 32 API-only), 65 are internal by design, and 0 are undecided.
- Screens built: YouTube "Videos cited in AI answers" (`/youtube/citation-timestamps`) and patch version history in Remediation (`/remediation/patches/{id}/versions`).
- Retired with `Deprecation`/`Sunset: 2027-03-31`/`Link: successor-version` headers (`app/api/deprecation.py`): the legacy Google integrations router (`/integrations/status|gsc|ga4|keywords|backlinks|telemetry|crux`), the unprefixed `/ai-connections*` aliases, `/analytics/platform-capabilities`, and Ask AI execution cancel. Executions finish inside the request, and cancel was relabelling finished runs as cancelled; it now returns 409.
- API-only, with a reason per rule (`scripts/route_decisions.py`): Universal AI Connect task/chat/artifact routes that AI assistants call with their own key, the capability manifest, Ask AI plan preview, CRO evidence files, and others.
- Guard: `tests/test_route_decisions.py` runs `api_frontend_parity.py --check`, which fails when a new customer route has no screen, no Explore entry, no decision and is not retired. `gen_capabilities.py` leaves retired routes off the Explore page.
- Still open: the 158 Explore-only operations work but use generic forms. Whether any of them deserves a dedicated screen is a product call, area by area.

## Not done in this pass
- Load, security and failure-injection suites (Phase 5) need a staging server.
- Live provider verification for DataForSEO, AI engines, Google and CMS writes needs real credentials and spends credits.
- Postgres cut-over on the production server.
