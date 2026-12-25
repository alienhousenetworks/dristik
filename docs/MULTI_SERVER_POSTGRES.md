# Running Dristik on PostgreSQL across more than one server

SQLite keeps each store in a file on one machine. That is fine for one server and for tests. For more than one API server, point every store at PostgreSQL and run the background jobs in their own process.

## 1. Storage: `DATABASE_URL`

```
DATABASE_URL=postgresql+psycopg://dristik:<password>@postgres:5432/dristik
```

Once this is set, **every** store uses PostgreSQL. No code changes are needed per store:

- **Audit repository, job queue, pipeline state:** use SQLAlchemy tables in the `public` schema.
- **Every other store** (about 85 modules that were written for SQLite) connects through `app/db/compat.py`.
  - Each SQLite file maps to its own PostgreSQL schema, named after the file. For example, `/app/data/dristik_enterprise.db` becomes `sq_dristik_enterprise`. The name is the same on every server.
  - The layer translates the SQL: `INSERT OR REPLACE`/`OR IGNORE` become upserts, plus SQLite functions, `PRAGMA table_info`, placeholders and types.
  - It keeps Python `sqlite3` transaction behaviour and sqlite3 exception classes.
  - `BEGIN IMMEDIATE` becomes a PostgreSQL advisory lock, so the scheduler's lease is held by one server at a time.

A test (`tests/test_sqlite_to_postgres.py::test_no_store_opens_sqlite_directly`) fails if any module calls `sqlite3.connect` directly. A store that did would quietly keep writing to a local file.

### Moving an existing SQLite deployment

Stop the application, or put it in maintenance mode, so nothing writes to SQLite during the copy. Then run:

```
docker compose run --rm -e DATABASE_URL=postgresql+psycopg://... api \
    python -m app.db.sqlite_to_postgres --dry-run      # tables and row counts, writes nothing
docker compose run --rm -e DATABASE_URL=postgresql+psycopg://... api \
    python -m app.db.sqlite_to_postgres                # copy and verify
```

What the copy does:

- Copies every `*.db` file in `DATA_DIR`, with parent tables before child tables.
- Moves id sequences past the copied rows.
- Checks every table afterwards and exits non-zero if any destination holds fewer rows than its source.
- Is safe to re-run, because existing rows are skipped.

Keep the SQLite files until you have checked the application on PostgreSQL.

## 2. Background jobs: a separate `worker` process

```
# API servers (as many as you like, behind the load balancer)
RUN_BACKGROUND_WORKERS=false

# exactly the jobs process(es)
docker compose --profile enterprise up -d worker
```

- **The `worker` service** runs `python -m app.workers.run`, which handles the job queue, the scheduler and audit reconciliation. Its health check reads the heartbeat file the worker writes every 15 seconds.
- **Job claiming:** jobs are claimed with `FOR UPDATE SKIP LOCKED`. Two workers never run the same job, and you can run more than one worker.
- **API readiness:** with `RUN_BACKGROUND_WORKERS=false`, `/ready` reports the queue and scheduler as `"mode": "external"`.
- **Jobs at once:** each worker process runs `WORKER_CONCURRENCY` jobs side by side (default 2). Raise it only when the server has memory for more browsers.
- **Default:** `RUN_BACKGROUND_WORKERS=true`, so a single server still does everything, as before.

## 3. Shared state: `REDIS_URL`

```
REDIS_URL=redis://redis:6379/0
```

- **Rate limits:** a Redis sliding window shared by every server. Without this, each server allows the full budget on its own. If Redis stops answering, each server falls back to its in-process limit and retries Redis after 10 seconds. `RATE_LIMIT_REDIS_URL` overrides the URL for rate limits only.
- **Live audit progress (SSE):** events are relayed between processes, so a browser connected to server A sees progress from a job running in the worker.

## Checks

- **CI job `backend-postgres`:** runs the whole backend suite with `DATABASE_URL` on PostgreSQL.
- **CI job `backend`:** runs it on SQLite, plus the PostgreSQL and Redis round-trip tests.
- **Run the PostgreSQL suite locally:**

```
DATABASE_URL=postgresql+psycopg://user@localhost:5432/dristik_suite \
DRISTIK_TEST_PG_URL=postgresql://user@localhost:5432/dristik_test \
DRISTIK_TEST_REDIS_URL=redis://localhost:6379/0 \
python -m pytest -q tests
```

## Known limits

- **Live audit state** is held in memory by the process that runs the audit. Other servers read progress from the database and from Redis events, not from that memory.
- **The translation layer** covers the SQL these stores use, and the PostgreSQL suite checks it. New SQLite-only SQL in a store will show up as a failure in `backend-postgres`.
