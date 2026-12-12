# Remediation log — 12 Dec 2026

Follow-up to `APP_AUDIT_2026-12-12.md` and `DRISTIK_ENTERPRISE_AUDIT_2026-11-30.md`. Each fix has tests.

## Fixed

| # | Issue (audit id) | Fix | Main files | Tests |
|---|---|---|---|---|
| 1 | Anyone could inject analytics events into any organization (SEC-01) | `/analytics/collect` now needs the project's site key (body or `X-Dristik-Site-Key`); `org_id` in the body is ignored; events must come from the project's hostnames; 100-event and 256 KB caps; per-key/IP rate limit. Also accepts the SDK's single-event `text/plain` beacons, which it previously rejected. | `app/analytics/ingestion_router.py`, `app/security/privacy_governance.py` | `test_analytics_collect_site_key.py` |
| 2 | Blind SSRF in the public AI crawler checker; redirect hops not re-checked (SEC-02, SEC-05) | New `safe_async_client`: every request and redirect hop passes `is_safe_url`. Used by all 18 redirect-following fetchers. `is_safe_url` now also blocks IPv4-mapped IPv6, 6to4, reserved and unspecified ranges. | `app/core/security/safe_http.py`, `app/core/security/ssrf.py` | `test_safe_http_ssrf.py` |
| 3 | No rate limiting (SEC-04) | API-wide per-IP limits: login/signup/reset 10/min, OAuth token 30/min, credential checks 20/min, public tools 30/min, everything else 1,200/min. Machine ingest is exempt (it has its own limits). Fixed an off-by-one that made the public grader key every user by the proxy's IP. Forwarded headers are trusted only from private peers. | `app/core/security/abuse_guard.py`, `app/core/security/client_ip.py` | `test_abuse_guard.py` |
| 4 | No CSRF defence beyond SameSite=Lax (SEC-06) | Cookie-authenticated POST/PUT/PATCH/DELETE must come from our own origin or an allowed frontend origin. | `app/core/security/csrf.py` | `test_csrf_origin.py` |
| 5 | Frontend served by the Vite dev server in production | Multi-stage build served by nginx (non-root, gzip, cache headers, SSE-safe proxy, security headers, health check). Vite dev proxy now forwards client IP/host. | `frontend/Dockerfile`, `frontend/nginx.conf`, `frontend/vite.config.ts` | build verified locally; image build to verify at deploy |
| 6 | API container ran as root, no health check (SEC-07) | Runs as `app`; entrypoint hands old root-owned volumes to `app` once. `HEALTHCHECK` on `/health/ready`. HF cache moved to `/home/app/.cache/huggingface`. | `Dockerfile`, `deployment/docker/api-entrypoint.sh`, `docker-compose.yml` | verify at deploy |
| 7 | `/health` always "healthy" (OPS-01) | New `/health/ready`: database probe, writable data volume with free space, worker queue, scheduler. 503 when any fails. `/health` stays a liveness probe. | `app/main.py` | `test_readiness_probe.py` |
| 8 | No error tracking, no structured logs (OPS-01) | Every response carries `X-Request-ID` (the frontend already displays it). JSON logs by default in production (`LOG_FORMAT`). Access log per request. Unhandled errors return a request id, never internals. Optional Sentry via `SENTRY_DSN`. | `app/logging_config.py`, `app/core/observability/request_context.py` | `test_request_context.py` |
| 9 | Failed AI work certified as complete (AI-01) | An audit is PARTIAL (not CERTIFIED) when: the narrative fell back, the AI budget ran out, ≥10 agents ran with zero claims, >30% of agents were unavailable, the AI review failed calibration, or most live AI engine runs failed. Each reason is shown. | `app/verification/ai_stage_health.py`, `orchestrator.py`, `reports/validation_gate.py` | `test_ai_stage_health.py` |
| 10 | AI review confirmed 50/50 findings, including false positives (AI-01) | Each review batch now carries a planted false finding contradicted by the page context. A batch whose reviewer confirms it is discarded and the audit cannot be CERTIFIED. | `orchestrator.py` `_verify_deterministic_findings_with_ai` | `test_phase3_orchestration_and_verification.py` |
| 11 | Undecryptable connections silently disappeared (SEC-03) | Shown to their organization as "reconnect required" with an explanation; never usable; reconnecting re-encrypts and clears the flag. | `app/connectors/store.py` | `test_connector_unreadable_visible.py` |
| 12 | Unreached pages reported as "click depth 4+" (DET-01) | Pages with no link path inside the sample are a separate `unreached_in_sample` group; only measured paths of 4+ clicks are findings. | `app/seo/analyzers/link_depth.py` | `test_click_depth_and_orphans.py` |
| 13 | Orphan detection ignored sitemap URLs (CRAWL-03) | Uses the URLs listed in the sitemap. Orphans are asserted only on full crawls; sampled crawls list candidates without a defect. | `link_depth.py`, `orchestrator.py` | `test_click_depth_and_orphans.py` |
| 14 | Fixed/heuristic scores (DET-02, DET-03) | Empty-text readability is "not measured" (0.0) instead of 50. Legacy competitive scorecard no longer invents the target's scores, medians or TTFB/coverage statements; H1-length "clarity" scores removed. Capability map points at the competitor engines that actually run. | `crawl/analyzers/html.py`, `app/competitive/*`, `domain/enterprise_capabilities.py` | `test_phase7_competitive_intelligence.py` |
| 15 | No SAML SSO | SAML 2.0 SP per organization: metadata, SP-initiated login, ACS with signxml verification (signed element only), issuer/audience/recipient/destination/time checks, browser-bound InResponseTo, replay protection, JIT for claimed domains (viewer/analyst), never crosses organizations; public and already-claimed domains refused. Login page "Sign in with SSO"; admin panel under Organisation → SSO. | `app/identity/saml.py`, `frontend/src/features/auth-public/SamlSignIn.tsx`, `frontend/src/features/organisation/SamlPanel.tsx` | `test_saml_sso.py` (incl. signature wrapping), `SamlSignIn.test.tsx` |
| 16 | Raw JSON shown to users (FE-04) | 14 screens now use the shared readable renderer (`components/data/DataView`). Remaining JSON views are intentional (JSON-LD, editors, downloads, LLM debug). | `frontend/src/features/*` | frontend suite |
| 18 | Agency fulfilment queue always returned 500 | Called a method that does not exist (`Authorizer.is_system_admin`); now `is_system`. | `app/api/routes/agency_desk.py` | `test_agency_desk_queue.py` |
| 19 | Blocking database work inside `async` handlers froze the event loop (REL-02) | 331 route handlers that never await are now plain `def`, so FastAPI runs them in its thread pool. Handlers that other code awaits, or that sit behind awaiting decorators (SCIM), stay `async`. | many route files | full suite + GET smoke test (175 routes, 0 errors) |
| 17 | No CI; suite hung in one process (TEST-01/02) | `.github/workflows/ci.yml`: backend (Python 3.12, pyflakes undefined-name gate, full suite with per-test timeout) and frontend (typecheck, lint, tests, build). The single-process run now completes. Three tests updated to the deliberate "partial" agent status. | `.github/workflows/ci.yml`, `tests/conftest.py` | — |

## Deploy notes

1. Backend dependencies added: `signxml`, `sentry-sdk[fastapi]` (rebuild the API image). CI adds `pytest-timeout`.
2. Rebuild **both** images: `docker compose build api web && docker compose up -d`. The web image is now nginx; it still listens on 5173.
3. `TRUSTED_PROXY_HOPS` defaults to 1 in compose (the web container). Set 2 if a CDN or another proxy sits in front.
4. Set `FRONTEND_URL` (and `PUBLIC_API_URL` if the API has its own public origin) — SAML builds its ACS/entity URLs from them.
5. The first start of the non-root API container `chown`s the data and HF-cache volumes once.
6. Verify after deploy: `curl -fsS localhost:8000/health/ready`, a login, an audit start, and the SDK snippet on a test site.
7. Live provider check: `docker exec dristik-api-1 python -m scripts.verify_dataforseo --test-live`.

## Not done (needs a decision or more time)

| Item | Why it is not done here |
|---|---|
| One Postgres database (DB-01) | 79 modules open SQLite directly with SQLite-only SQL (`INSERT OR IGNORE`, `PRAGMA`, `?`). Needs a store-by-store port behind one connection layer; weeks, not hours. |
| Retire duplicate systems (ARCH-01/03) | The 12 Dec audit found them live; retiring needs product sign-off. |
| Live verification of DataForSEO, AI engines, GSC/GA4 (INT-01) | Needs production credentials and server access. Script above covers DataForSEO. |
| 149 silent `except Exception: pass` (REL-01) | Mechanical but broad; best done module by module with owners. |
| Domain ownership verification for SAML domains | Domains are first-come and public domains are blocked; DNS TXT verification is the next step. |
