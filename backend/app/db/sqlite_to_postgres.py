"""Copy an existing SQLite deployment into PostgreSQL, with a row-count check.

    DATABASE_URL=postgresql+psycopg://... python -m app.db.sqlite_to_postgres [--data-dir /app/data] [--dry-run]
    DATABASE_URL=postgresql+psycopg://... python -m app.db.sqlite_to_postgres path/to/a.db path/to/b.db

Each SQLite file goes to the PostgreSQL schema the running application will read it from
(``app.db.compat.schema_for_path``: ``/app/data/dristik_enterprise.db`` -> ``sq_dristik_enterprise``).
Tables the audit repository and job queue keep in ``public`` on PostgreSQL are also copied there
from the file those stores used under SQLite.

Run it with the application stopped (or in maintenance mode) so no writes land in SQLite after the
copy. It is safe to re-run: rows that already exist are skipped (``ON CONFLICT DO NOTHING``).
Every table is verified afterwards: the destination must hold at least as many rows as the source.
The exit status is non-zero if any table falls short.
"""
from __future__ import annotations

import argparse
import glob
import json
import logging
import os
import sqlite3
import sys
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.db import compat

logger = logging.getLogger("dristik.sqlite_to_postgres")

BATCH = 500


def _user_tables(src: sqlite3.Connection) -> List[str]:
    rows = src.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [str(r[0]) for r in rows]


def _parent_first(src: sqlite3.Connection, tables: Sequence[str]) -> List[str]:
    """Order tables so a table's foreign-key parents are copied before it (PostgreSQL enforces them)."""
    parents: Dict[str, set] = {}
    for t in tables:
        refs = {str(r[2]) for r in src.execute(f'PRAGMA foreign_key_list("{t}")').fetchall()}
        parents[t] = {p for p in refs if p in tables and p != t}
    ordered: List[str] = []
    remaining = list(tables)
    while remaining:
        ready = [t for t in remaining if parents[t] <= set(ordered)]
        if not ready:  # a cycle: copy the rest in name order and let the row check report problems
            ready = remaining[:]
        for t in ready:
            ordered.append(t)
            remaining.remove(t)
    return ordered


def _public_tables_by_file() -> Dict[str, set]:
    """SQLite file -> tables that stores read from ``public`` when running on PostgreSQL."""
    from app.core.config import data_path, settings
    from app.db.connection import resolve_default_sqlite_path
    from app.db.repository import AuditRepository
    from app.workers.queue import DurableJobQueue

    # Instantiating the stores in PostgreSQL mode creates their public tables.
    AuditRepository()
    DurableJobQueue()
    with compat.connect_schema("public") as pub:
        public = {str(r[0]) for r in pub.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    files = {
        os.path.abspath(resolve_default_sqlite_path(getattr(settings, "AUDIT_DATABASE_PATH", data_path("dristik_audits.db")))),
        os.path.abspath(resolve_default_sqlite_path(data_path("dristik_audits.db"))),
    }
    return {f: public for f in files}


def _copy_table(src: sqlite3.Connection, dst: "compat.PgConnection", table: str, dry_run: bool) -> Dict[str, Any]:
    src_count = int(src.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
    result: Dict[str, Any] = {"table": table, "schema": dst.schema, "source_rows": src_count}
    if dry_run:
        return result

    ddl = src.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if not dst._table_columns(table):
        if not ddl or not ddl[0]:
            result["error"] = "no CREATE TABLE statement in the source"
            return result
        dst.execute(str(ddl[0]).replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1))
        dst.commit()
        dst._catalog.clear()

    dst_cols = set(dst._table_columns(table))
    src_cols = [str(r[1]) for r in src.execute(f'PRAGMA table_info("{table}")').fetchall()]
    cols = [c for c in src_cols if c.lower() in dst_cols]
    result["skipped_columns"] = [c for c in src_cols if c.lower() not in dst_cols]
    if not cols:
        result["error"] = "no shared columns"
        return result

    col_types = {
        str(r[0]).lower(): str(r[1]).lower()
        for r in dst._raw.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s",
            (dst.schema, table.lower()),
        ).fetchall()
    }
    types = [col_types.get(c.lower(), "") for c in cols]
    col_sql = ", ".join(f'"{c}"' for c in cols)
    insert = f'INSERT OR IGNORE INTO "{table}" ({col_sql}) VALUES ({", ".join("?" for _ in cols)})'
    cursor = src.execute(f'SELECT {col_sql} FROM "{table}"')
    while True:
        batch = cursor.fetchmany(BATCH)
        if not batch:
            break
        dst.execute("BEGIN")
        dst.executemany(insert, [tuple(_coerce(v, t) for v, t in zip(row, types)) for row in batch])
        dst.commit()

    _advance_sequences(dst, table)
    result["destination_rows"] = int(dst.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
    return result


def _coerce(v: Any, pg_type: str) -> Any:
    if isinstance(v, memoryview):
        return bytes(v)
    if isinstance(v, str) and pg_type in ("double precision", "real", "numeric"):
        s = v.strip()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            try:
                dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.timestamp()
            except ValueError:
                return v
    if isinstance(v, str) and pg_type in ("bigint", "integer", "smallint"):
        s = v.strip()
        if not s:
            return None
        if s.lower() in ("true", "false"):
            return 1 if s.lower() == "true" else 0
    if isinstance(v, (int, float)) and pg_type.startswith("timestamp"):
        try:
            dt = datetime.fromtimestamp(float(v), tz=timezone.utc)
            return dt.isoformat() if "time zone" in pg_type else dt.replace(tzinfo=None).isoformat()
        except (OSError, OverflowError, ValueError):
            return v
    if isinstance(v, str) and pg_type.startswith("timestamp"):
        s = v.strip()
        if not s:
            return None
        try:
            dt = datetime.fromtimestamp(float(s), tz=timezone.utc)
            return dt.isoformat() if "time zone" in pg_type else dt.replace(tzinfo=None).isoformat()
        except (OSError, OverflowError, ValueError):
            return s
    if pg_type == "boolean" and isinstance(v, (int, str)):
        if isinstance(v, int):
            return bool(v)
        s = v.strip().lower()
        if s in ("true", "1", "yes"):
            return True
        if s in ("false", "0", "no"):
            return False
        if not s:
            return None
    if pg_type in ("json", "jsonb") and isinstance(v, str) and not v.strip():
        return None
    return v


def _advance_sequences(dst: "compat.PgConnection", table: str) -> None:
    """Explicit ids were copied in; move each serial column's sequence past them."""
    raw = dst._raw
    rows = raw.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = %s AND table_name = %s AND column_default LIKE 'nextval(%%'",
        (dst.schema, table.lower()),
    ).fetchall()
    for (col,) in rows:
        qualified = f'"{dst.schema}"."{table.lower()}"'
        raw.execute(
            f"SELECT setval(pg_get_serial_sequence(%s, %s), COALESCE((SELECT MAX(\"{col}\") FROM {qualified}), 0) + 1, false)",
            (qualified, col),
        )


def migrate(paths: Iterable[str], dry_run: bool = False) -> Dict[str, Any]:
    if not compat.postgres_enabled():
        raise SystemExit("DATABASE_URL must point at PostgreSQL (postgresql+psycopg://...).")
    public_by_file = {} if dry_run else _public_tables_by_file()
    report: Dict[str, Any] = {"files": [], "short_tables": []}
    for path in paths:
        absolute = os.path.abspath(path)
        src = compat.connect_sqlite_file(absolute)
        try:
            tables = _parent_first(src, _user_tables(src))
            targets: List[Tuple[str, Optional[set]]] = [(compat.schema_for_path(absolute), None)]
            if absolute in public_by_file:
                targets.append(("public", public_by_file[absolute]))
            entry: Dict[str, Any] = {"file": absolute, "tables": []}
            for schema, only in targets:
                with compat.connect_schema(schema) as dst:
                    if not dry_run:
                        # Legacy SQLite stores ran without PRAGMA foreign_keys=ON and may hold orphan child rows.
                        try:
                            dst._raw.execute("SET session_replication_role = 'replica'")
                        except Exception:
                            logger.warning("Could not set session_replication_role=replica for %s; strict FK checks remain active.", schema)
                    for table in tables:
                        if only is not None and table.lower() not in only:
                            continue
                        res = _copy_table(src, dst, table, dry_run)
                        entry["tables"].append(res)
                        if not dry_run and (res.get("error") or res.get("destination_rows", 0) < res["source_rows"]):
                            report["short_tables"].append(f"{schema}.{table}")
            report["files"].append(entry)
        finally:
            src.close()
    report["ok"] = not report["short_tables"]
    return report


def _default_paths(data_dir: str) -> List[str]:
    found = []
    for pattern in ("*.db", "*.sqlite", "*.sqlite3"):
        found.extend(glob.glob(os.path.join(data_dir, pattern)))
    return sorted(p for p in set(found) if os.path.getsize(p) > 0)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", help="SQLite files (default: every *.db in --data-dir)")
    parser.add_argument("--data-dir", default=None, help="directory holding the SQLite files (default: DATA_DIR)")
    parser.add_argument("--dry-run", action="store_true", help="list tables and row counts; write nothing")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if args.files:
        paths = args.files
    else:
        data_dir = args.data_dir or compat._data_dir()
        paths = _default_paths(data_dir)
    if not paths:
        print("No SQLite files found.", file=sys.stderr)
        return 1

    report = migrate(paths, dry_run=args.dry_run)
    for entry in report["files"]:
        print(entry["file"])
        for t in entry["tables"]:
            dest = "" if args.dry_run else f" -> {t.get('destination_rows', '?')}"
            note = f"  [{t['error']}]" if t.get("error") else ""
            skipped = f"  (columns not in destination: {', '.join(t['skipped_columns'])})" if t.get("skipped_columns") else ""
            print(f"  {t['schema']}.{t['table']}: {t['source_rows']}{dest}{note}{skipped}")
    if args.dry_run:
        return 0
    if report["ok"]:
        print("All tables verified: every destination holds at least the source's rows.")
        return 0
    print("Row check failed for: " + ", ".join(report["short_tables"]), file=sys.stderr)
    print(json.dumps(report["short_tables"]), file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
