"""The SQLite-compatible PostgreSQL layer (app/db/compat.py).

Translation tests always run. Round-trip tests run against a real PostgreSQL server when
DRISTIK_TEST_PG_URL is set (CI sets it with a postgres service), and are skipped otherwise.
"""
from __future__ import annotations

import os
import sqlite3
import threading
import uuid

import pytest

from app.db import compat
from app.db.compat import split_script, translate

PG_URL = os.getenv("DRISTIK_TEST_PG_URL", "").strip()
needs_pg = pytest.mark.skipif(not PG_URL, reason="DRISTIK_TEST_PG_URL not set")


# ---------------------------------------------------------------------------- translation only

def t(sql: str, **kw) -> str:
    return translate(sql, None, **kw).sql


def test_placeholders_and_percent_escaping():
    assert t("SELECT * FROM x WHERE a = ? AND b LIKE '%z%'", has_params=True) == (
        "SELECT * FROM x WHERE a = %s AND b ILIKE '%%z%%'"
    )
    assert t("SELECT '?' FROM x WHERE a = ?", has_params=True) == "SELECT '?' FROM x WHERE a = %s"
    assert t("SELECT * FROM x WHERE a = :a", has_params=True, named=True) == "SELECT * FROM x WHERE a = %(a)s"


def test_ddl_types_defaults_and_typeless_columns():
    sql = t("""CREATE TABLE IF NOT EXISTS ev (
        id INTEGER PRIMARY KEY AUTOINCREMENT, n INTEGER NOT NULL DEFAULT 0, score REAL, raw BLOB,
        payload, flag BOOLEAN DEFAULT FALSE, at TEXT DEFAULT (datetime('now', 'utc')),
        made DATETIME DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY_UNUSED_GUARD TEXT)""")
    assert "id BIGSERIAL PRIMARY KEY" in sql
    assert "n BIGINT NOT NULL DEFAULT 0" in sql
    assert "score DOUBLE PRECISION" in sql and "raw BYTEA" in sql
    assert "payload TEXT" in sql
    assert "flag BIGINT DEFAULT 0" in sql
    assert "at TEXT DEFAULT ((to_char(now() AT TIME ZONE 'UTC'" in sql
    assert "datetime(" not in sql and "TEXT(" not in sql
    assert "made TEXT DEFAULT" in sql


def test_alter_add_column_is_idempotent():
    assert t("ALTER TABLE x ADD COLUMN c INTEGER DEFAULT 0") == "ALTER TABLE x ADD COLUMN IF NOT EXISTS c BIGINT DEFAULT 0"


def test_functions():
    assert "#>>" in t("SELECT json_extract(meta, '$.variant') FROM e")
    assert "'{variant}'" in t("SELECT json_extract(meta, '$.variant') FROM e")
    assert t("SELECT GROUP_CONCAT(DISTINCT bot) FROM e") == "SELECT string_agg(DISTINCT CAST(bot AS TEXT), ',') FROM e"
    assert t("SELECT GROUP_CONCAT(u, char(31)) FROM e") == "SELECT string_agg(CAST(u AS TEXT), chr(31)) FROM e"
    assert t("SELECT MAX(a, b), MAX(c) FROM e") == "SELECT GREATEST(a, b), MAX(c) FROM e"
    assert t("SELECT * FROM e ORDER BY at, rowid") == "SELECT * FROM e ORDER BY at, ctid"
    assert t("SELECT * FROM e WHERE a NOT LIKE 'x%'") == "SELECT * FROM e WHERE a NOT ILIKE 'x%'"


def test_control_statements():
    assert translate("PRAGMA journal_mode=WAL").kind == "noop"
    assert translate("PRAGMA table_info(users)").kind == "pragma_table_info"
    assert translate("BEGIN IMMEDIATE").kind == "begin_immediate"
    assert translate("COMMIT").kind == "commit"


def test_insert_or_ignore():
    assert t("INSERT OR IGNORE INTO x (a) VALUES (?)", has_params=True) == "INSERT INTO x (a) VALUES (%s) ON CONFLICT DO NOTHING"


def test_split_script_keeps_literals():
    parts = split_script("CREATE TABLE a (x TEXT DEFAULT ';'); CREATE INDEX i ON a(x);\n")
    assert len(parts) == 2 and "';'" in parts[0]


def test_sqlite_mode_returns_real_sqlite(tmp_path, monkeypatch):
    monkeypatch.setattr(compat, "postgres_enabled", lambda: False)
    conn = compat.connect(str(tmp_path / "x.db"))
    assert isinstance(conn, sqlite3.Connection)
    conn.close()


def test_schema_names_are_stable_in_data_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(compat, "_data_dir", lambda: str(tmp_path))
    assert compat.schema_for_path(str(tmp_path / "dristik_enterprise.db")) == "sq_dristik_enterprise"
    other = compat.schema_for_path("/elsewhere/dristik_enterprise.db")
    assert other.startswith("sq_dristik_enterprise_") and len(other) <= 63


# ---------------------------------------------------------------------------- PostgreSQL round trips

@pytest.fixture
def pg(monkeypatch, tmp_path):
    monkeypatch.setattr(compat, "postgres_enabled", lambda: True)
    monkeypatch.setattr(compat, "_database_url", lambda: PG_URL)
    path = str(tmp_path / f"compat_{uuid.uuid4().hex[:8]}.db")
    conns = []

    def open_conn(**kw):
        c = compat.connect(path, **kw)
        conns.append(c)
        return c

    yield open_conn
    for c in conns:
        c.close()
    schema = compat.schema_for_path(path)
    c = compat.PgConnection(schema)
    c._raw.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
    c.close()
    compat._SCHEMAS_READY.discard(schema)


@needs_pg
def test_pg_roundtrip_rows_upsert_and_pragma(pg):
    conn = pg()
    assert isinstance(conn, compat.PgConnection)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT, n INTEGER DEFAULT 0, flag BOOLEAN DEFAULT 0);
        CREATE INDEX IF NOT EXISTS idx_kv_v ON kv(v);
    """)
    conn.execute("INSERT INTO kv (k, v, n) VALUES (?, ?, ?)", ("a", "one", 1))
    conn.execute("INSERT OR REPLACE INTO kv (k, v, n) VALUES (?, ?, ?)", ("a", "uno", 2))
    conn.execute("INSERT OR IGNORE INTO kv (k, v) VALUES (?, ?)", ("a", "ignored"))
    conn.execute("REPLACE INTO kv VALUES (?, ?, ?, ?)", ("b", "two", "5", True))
    conn.commit()
    row = conn.execute("SELECT * FROM kv WHERE k = ?", ("a",)).fetchone()
    assert row["v"] == "uno" and row["N"] == 2 and row[0] == "a" and dict(row)["k"] == "a"
    assert conn.execute("SELECT n, flag FROM kv WHERE k = ?", ("b",)).fetchone() == compat.Row(("n", "flag"), (5, 1))
    # Loose typing: a string compared to an integer column and an int to a text column.
    assert conn.execute("SELECT COUNT(*) FROM kv WHERE n = ?", ("5",)).fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM kv WHERE k = ? OR ? IS NULL", (1, None)).fetchone()[0] == 2
    cols = [r[1] for r in conn.execute("PRAGMA table_info(kv)").fetchall()]
    assert cols == ["k", "v", "n", "flag"]
    assert conn.execute("PRAGMA table_info(kv)").fetchone()[5] == 1  # pk flag
    conn.execute("ALTER TABLE kv ADD COLUMN extra TEXT")
    conn.execute("ALTER TABLE kv ADD COLUMN extra TEXT")  # idempotent, like a guarded SQLite migration
    names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    assert "kv" in names


@needs_pg
def test_pg_transactions_match_sqlite3_semantics(pg):
    a, b = pg(), pg()
    a.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    a.execute("INSERT INTO t (v) VALUES (?)", ("x",))  # implicit BEGIN
    assert b.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0  # not committed yet
    a.commit()
    assert b.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 1
    # A failed statement inside a transaction does not poison the rest of it.
    a.execute("INSERT INTO t (id, v) VALUES (?, ?)", (100, "y"))
    with pytest.raises(sqlite3.IntegrityError):
        a.execute("INSERT INTO t (id, v) VALUES (?, ?)", (100, "dup"))
    a.execute("INSERT INTO t (id, v) VALUES (?, ?)", (101, "z"))
    a.commit()
    assert b.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3
    # Context manager commits on success and rolls back on error.
    with pytest.raises(RuntimeError):
        with a:
            a.execute("DELETE FROM t")
            raise RuntimeError
    assert b.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 3
    cur = a.execute("INSERT INTO t (v) VALUES (?)", ("serial",))
    assert isinstance(cur.lastrowid, int) and cur.lastrowid > 0
    a.commit()
    with pytest.raises(sqlite3.OperationalError):
        a.execute("SELECT * FROM missing_table")


@needs_pg
def test_pg_begin_immediate_serializes_writers_across_connections(pg):
    setup = pg()
    setup.execute("CREATE TABLE lock_t (k TEXT PRIMARY KEY, owner TEXT)")
    setup.commit()
    winners = []

    def claim(name):
        c = pg(isolation_level=None)
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT owner FROM lock_t WHERE k = 'job'").fetchone()
        if row is None:
            c.execute("INSERT INTO lock_t (k, owner) VALUES ('job', ?)", (name,))
            winners.append(name)
        c.execute("COMMIT")

    threads = [threading.Thread(target=claim, args=(f"w{i}",)) for i in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert len(winners) == 1


@needs_pg
def test_pg_json_extract_group_concat_and_scalar_max(pg):
    c = pg()
    c.execute("CREATE TABLE e (id INTEGER PRIMARY KEY, bot TEXT, meta TEXT, a INTEGER, b INTEGER)")
    c.executemany("INSERT INTO e (bot, meta, a, b) VALUES (?, ?, ?, ?)",
                  [("gpt", '{"variant": "B", "experiment_id": "x1"}', 1, 5), ("claude", '{"variant": "A"}', 9, 2),
                   ("gpt", "{}", 3, 3)])
    c.commit()
    assert c.execute("SELECT json_extract(meta, '$.variant') FROM e WHERE json_extract(meta, '$.experiment_id') = ?",
                     ("x1",)).fetchone()[0] == "B"
    assert sorted(c.execute("SELECT GROUP_CONCAT(DISTINCT bot) FROM e").fetchone()[0].split(",")) == ["claude", "gpt"]
    assert [r[0] for r in c.execute("SELECT MAX(a, b) FROM e ORDER BY id").fetchall()] == [5, 9, 3]
    assert c.execute("SELECT COUNT(*) FROM e WHERE bot LIKE 'GP%'").fetchone()[0] == 2  # case-insensitive like SQLite
