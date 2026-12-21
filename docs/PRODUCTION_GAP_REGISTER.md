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
- Open: two rank trackers coexist. One is `/intelligence/keywords` (the SEO workspace panel, ExternalStore); the other is `/projects/{id}/rankings` (the Position Tracking page). A keyword added to both is checked and billed twice. Choose one before merging them.

### Frontend parity (measured; open)
- `scripts/api_frontend_parity.py` → `docs/API_FRONTEND_PARITY.md`. Of 1320 routes, 855 have a frontend caller (297 of those matched by a hook fragment, which should be spot-checked). 389 customer-classified routes have no caller, plus 13 admin and 63 internal.
- Open: each customer route needs a decision: build a screen, keep it API-only (public API or MCP), or deprecate it. Building 389 screens is not a single batch.

## Not done in this pass
- Load, security and failure-injection suites (Phase 5) need a staging server.
- Live provider verification for DataForSEO, AI engines, Google and CMS writes needs real credentials and spends credits.
- Postgres cut-over on the production server.
