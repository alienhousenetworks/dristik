"""SQLite -> PostgreSQL storage: no store bypasses the compatibility layer, and the copy command
moves an existing SQLite deployment across with every row accounted for.

The copy test runs against a real PostgreSQL when DRISTIK_TEST_PG_URL is set (CI sets it)."""
from __future__ import annotations

import ast
import os
import pathlib
import sqlite3
import uuid

import pytest

from app.db import compat, sqlite_to_postgres

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
PG_URL = os.getenv("DRISTIK_TEST_PG_URL", "").strip()


def test_no_store_opens_sqlite_directly():
    """Every store goes through app.db.compat.connect, so DATABASE_URL=postgresql... moves all of
    them. A raw sqlite3.connect() would silently keep writing to a local file on one server."""
    offenders = []
    for path in APP.rglob("*.py"):
        if path.relative_to(APP).as_posix() == "db/compat.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "connect"
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "sqlite3"):
                offenders.append(f"{path.relative_to(APP)}:{node.lineno}")
    assert not offenders, (
        "Use `from app.db.compat import connect as db_connect` (or compat.connect_sqlite_file for tools "
        "that must read a real SQLite file): " + ", ".join(offenders))


def test_parent_tables_are_copied_first(tmp_path):
    src = compat.connect_sqlite_file(str(tmp_path / "fk.db"))
    src.executescript("""
        CREATE TABLE child (id TEXT PRIMARY KEY, parent_id TEXT REFERENCES parent(id));
        CREATE TABLE parent (id TEXT PRIMARY KEY, root_id TEXT REFERENCES root(id));
        CREATE TABLE root (id TEXT PRIMARY KEY);
        CREATE TABLE loose (id TEXT);
    """)
    order = sqlite_to_postgres._parent_first(src, sqlite_to_postgres._user_tables(src))
    assert order.index("root") < order.index("parent") < order.index("child")
    src.close()


def test_refuses_to_run_without_postgres(monkeypatch, tmp_path):
    monkeypatch.setattr(compat, "postgres_enabled", lambda: False)
    with pytest.raises(SystemExit):
        sqlite_to_postgres.migrate([str(tmp_path / "a.db")])


@pytest.mark.skipif(not PG_URL, reason="DRISTIK_TEST_PG_URL not set")
def test_copies_rows_verifies_counts_and_is_rerunnable(monkeypatch, tmp_path):
    monkeypatch.setattr(compat, "postgres_enabled", lambda: True)
    monkeypatch.setattr(compat, "_database_url", lambda: PG_URL)
    monkeypatch.setattr(sqlite_to_postgres, "_public_tables_by_file", lambda: {})

    path = str(tmp_path / f"legacy_{uuid.uuid4().hex[:8]}.db")
    src = compat.connect_sqlite_file(path)  # the real file, even when the suite runs on PostgreSQL
    src.executescript("""
        CREATE TABLE orgs (org_id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at REAL);
        CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT, org_id TEXT REFERENCES orgs(org_id),
                             payload BLOB, kind TEXT);
    """)
    src.executemany("INSERT INTO orgs VALUES (?,?,?)", [(f"o{i}", f"Org {i}", 1700000000.5 + i) for i in range(3)])
    src.executemany("INSERT INTO events (org_id, payload, kind) VALUES (?,?,?)",
                    [(f"o{i % 3}", bytes([i % 256]) * 4, "k") for i in range(1203)])
    src.commit()
    src.close()

    schema = compat.schema_for_path(path)
    try:
        first = sqlite_to_postgres.migrate([path])
        assert first["ok"], first
        counts = {t["table"]: (t["source_rows"], t["destination_rows"]) for t in first["files"][0]["tables"]}
        assert counts == {"orgs": (3, 3), "events": (1203, 1203)}

        again = sqlite_to_postgres.migrate([path])  # re-run: nothing duplicated, still verified
        assert again["ok"]
        assert {t["destination_rows"] for t in again["files"][0]["tables"]} == {3, 1203}

        with compat.connect(path) as conn:  # the application reads it back from the same schema
            assert conn.execute("SELECT name FROM orgs WHERE org_id = ?", ("o1",)).fetchone()[0] == "Org 1"
            assert bytes(conn.execute("SELECT payload FROM events WHERE seq = 2").fetchone()[0]) == b"\x01" * 4
            # The id sequence moved past the copied rows, so a new insert does not collide.
            cur = conn.execute("INSERT INTO events (org_id, payload, kind) VALUES (?,?,?)", ("o0", b"x", "new"))
            conn.commit()
            assert cur.lastrowid == 1204
    finally:
        compat.close_pools()
        import psycopg

        with psycopg.connect(compat._libpq_dsn(PG_URL), autocommit=True) as raw:
            raw.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        compat._SCHEMAS_READY.discard(schema)
