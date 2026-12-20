"""Shared test settings.

Tests sign up many users from one client address, so the API-wide rate limiter is off by default
here; tests that cover it turn it back on with monkeypatch.
"""
import os

os.environ.setdefault("RATE_LIMIT_ENABLED", "false")
# AEO question discovery calls Google Suggest, Reddit and Serper over the network. Tests must not
# depend on what those services return today; tests that cover live discovery mock the fetchers.
os.environ.setdefault("AEO_DISABLE_LIVE_DISCOVERY", "true")


# ---------------------------------------------------------------------------------------------
# PostgreSQL test mode: DATABASE_URL=postgresql+psycopg://... runs the whole suite on PostgreSQL
# through app/db/compat.py. Fixtures that seed data with sqlite3.connect() go through the same
# layer. Stores cache "tables created" per path for the process, so schemas are not dropped
# between tests; run the suite against a fresh database.
# ---------------------------------------------------------------------------------------------
_PG_TEST_MODE = os.environ.get("DATABASE_URL", "").startswith(("postgres://", "postgresql"))

if _PG_TEST_MODE:
    import sqlite3 as _sqlite3

    from app.db import compat as _compat

    _sqlite3.connect = _compat.connect
