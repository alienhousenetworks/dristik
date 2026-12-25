"""One paid run at a time, across every API server and worker process.

A lease is a row in the registry database. It expires on its own, so a process that died mid-run blocks the
next run for at most ``TTL``; a live run renews it as it works.
"""
from __future__ import annotations

import sqlite3
import time
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.db.compat import connect as db_connect
from app.workspace.db_schema import ensure_schema

TTL = timedelta(minutes=20)
RENEW_EVERY_S = 60.0
_SCHEMA = "CREATE TABLE IF NOT EXISTS run_leases (name TEXT PRIMARY KEY, owner TEXT NOT NULL, expires_at TEXT NOT NULL);"


def _connect() -> sqlite3.Connection:
    from app.workspace.store import get_registry

    path = get_registry().db_path
    conn = db_connect(path, timeout=15)
    ensure_schema(conn, path, "run_leases", _SCHEMA)
    return conn


def _iso(offset: timedelta = timedelta(0)) -> str:
    return (datetime.now(timezone.utc) + offset).isoformat(timespec="seconds")


class Lease:
    def __init__(self, name: str, owner: str):
        self.name, self.owner = name, owner
        self._renewed = time.monotonic()

    def renew(self) -> None:
        """Call as the run makes progress; writes at most once a minute."""
        if time.monotonic() - self._renewed < RENEW_EVERY_S:
            return
        self._renewed = time.monotonic()
        with closing(_connect()) as conn:
            conn.execute("UPDATE run_leases SET expires_at = ? WHERE name = ? AND owner = ?", (_iso(TTL), self.name, self.owner))
            conn.commit()

    def release(self) -> None:
        with closing(_connect()) as conn:
            conn.execute("DELETE FROM run_leases WHERE name = ? AND owner = ?", (self.name, self.owner))
            conn.commit()


def acquire(name: str) -> Optional[Lease]:
    """The lease, or None while another run holds it."""
    owner = uuid.uuid4().hex
    with closing(_connect()) as conn:
        got = conn.execute(
            "INSERT INTO run_leases (name, owner, expires_at) VALUES (?, ?, ?) ON CONFLICT(name) DO UPDATE SET "
            "owner = excluded.owner, expires_at = excluded.expires_at WHERE run_leases.expires_at <= ?",
            (name, owner, _iso(TTL), _iso())).rowcount
        conn.commit()
    return Lease(name, owner) if got > 0 else None


def held(name: str) -> bool:
    with closing(_connect()) as conn:
        return conn.execute("SELECT 1 FROM run_leases WHERE name = ? AND expires_at > ?", (name, _iso())).fetchone() is not None
