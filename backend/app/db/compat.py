"""SQLite-compatible connections backed by SQLite or PostgreSQL.

Every store in Dristik was written against Python's ``sqlite3`` API. ``connect()`` keeps that API
and decides the backend from ``DATABASE_URL``:

* SQLite URL (default, local development and tests): returns a real ``sqlite3.Connection``.
  Behaviour is byte-for-byte what the stores had before.
* PostgreSQL URL (production, several API/worker servers): returns a ``PgConnection`` that speaks
  the ``sqlite3`` interface over psycopg and translates SQLite SQL to PostgreSQL.

Each SQLite file path maps to its own PostgreSQL schema (``sq_<file name>``), so tables that two
stores both called ``events`` never collide, exactly as when they lived in separate files.

What the translator covers (everything the codebase uses; see tests/test_db_compat.py):
``?`` placeholders, ``INSERT OR REPLACE`` / ``REPLACE INTO`` / ``INSERT OR IGNORE``, SQLite column
types and ``datetime('now')`` defaults in DDL, ``ALTER TABLE ADD COLUMN`` (idempotent),
``PRAGMA table_info`` (emulated) and other PRAGMAs (ignored), ``sqlite_master`` (a view),
``executescript``, ``rowid``, ``json_extract``, ``GROUP_CONCAT``, two-argument ``MAX``/``MIN``,
``char()``, case-insensitive ``LIKE``, ``BEGIN IMMEDIATE`` (a per-schema advisory lock, so
read-then-write sections stay serialized across servers), Python's implicit-transaction
semantics, ``lastrowid``, and ``sqlite3`` exception classes.

Parameters are sent as untyped literals so PostgreSQL coerces them to the column type, matching
SQLite's loose typing (``WHERE count_col = '5'`` and ``WHERE text_col = 5`` both work).
"""
from __future__ import annotations

import datetime as _dt
import decimal
import hashlib
import logging
import os
import re
import select
import sqlite3
import threading
from functools import lru_cache
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger("dristik.db.compat")

SCHEMA_PREFIX = os.getenv("DRISTIK_PG_SCHEMA_PREFIX", "sq_")
_sqlite_connect = sqlite3.connect  # the real one, even if a test harness patches sqlite3.connect


# --------------------------------------------------------------------------------------------
# Backend selection
# --------------------------------------------------------------------------------------------

def _database_url() -> str:
    from app.db.connection import get_database_url

    return get_database_url()


def postgres_enabled() -> bool:
    from app.db.connection import is_postgres_url

    return is_postgres_url()


def connect(database: Any, timeout: float = 5.0, **kwargs: Any):
    """Drop-in replacement for ``sqlite3.connect``."""
    if str(database) == ":memory:" or not postgres_enabled():
        return _sqlite_connect(database, timeout=timeout, **kwargs)
    return PgConnection(schema_for_path(str(database)), isolation_level=kwargs.get("isolation_level", ""))


def tables_ready(conn: Any, key: Any, ready: set, table: str) -> bool:
    """True when this process already created a store's tables (``key`` in ``ready``), so the DDL can be skipped.

    A SQLite file can be deleted and recreated under the same path (restores, tests), hence the cheap look for ``table``.
    """
    if key not in ready:
        return False
    return postgres_enabled() or conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is not None


_scripts_run: set = set()


def ensure_schema(conn: Any, path: Any, script: str) -> bool:
    """Run a CREATE ... IF NOT EXISTS script once per process and database. True when it ran just now.

    Running it on every connection costs one round trip per statement on PostgreSQL, for every query of the caller.
    """
    key = (postgres_enabled(), str(path), hash(script))
    last_table = re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", script)[-1]
    if tables_ready(conn, key, _scripts_run, last_table):
        return False
    conn.executescript(script)
    _scripts_run.add(key)
    return True


def connect_sqlite_file(path: str, **kwargs: Any) -> sqlite3.Connection:
    """Always the real SQLite file, whatever DATABASE_URL says: for migration and backup tools."""
    return _sqlite_connect(path, **kwargs)


def connect_schema(schema: str = "public", url: Optional[str] = None, isolation_level: Optional[str] = "") -> "PgConnection":
    """A sqlite3-style connection to a named PostgreSQL schema: for stores whose tables live in the
    shared schema the SQLAlchemy models use (``public``) rather than a per-file schema."""
    return PgConnection(schema, isolation_level=isolation_level, url=url)


def _data_dir() -> str:
    from app.core.config import data_path

    return os.path.dirname(os.path.abspath(data_path("x.db")))


def schema_for_path(path: str) -> str:
    """Stable schema name for a SQLite file path.

    Files directly in DATA_DIR get readable names (``/app/data/dristik_enterprise.db`` ->
    ``sq_dristik_enterprise``) that are identical on every server. Other paths get a hash suffix.
    """
    absolute = os.path.abspath(path)
    stem = os.path.splitext(os.path.basename(absolute))[0].lower()
    base = re.sub(r"[^a-z0-9_]", "_", stem).strip("_") or "db"
    if os.path.dirname(absolute) == _data_dir():
        return f"{SCHEMA_PREFIX}{base}"[:63]
    digest = hashlib.sha1(absolute.encode("utf-8")).hexdigest()[:10]
    return f"{SCHEMA_PREFIX}{base[:40]}_{digest}"


# --------------------------------------------------------------------------------------------
# Connection pool
# --------------------------------------------------------------------------------------------

class _Pool:
    def __init__(self, dsn: str, max_idle: int) -> None:
        self.dsn = dsn
        self.max_idle = max_idle
        self._idle: List[Any] = []
        self._lock = threading.Lock()

    def get(self):
        import psycopg

        while True:
            with self._lock:
                raw = self._idle.pop() if self._idle else None
            if raw is None:
                break
            if _is_alive(raw) and raw.info.transaction_status == psycopg.pq.TransactionStatus.IDLE:
                return raw
            _close_quietly(raw)
        raw = psycopg.connect(self.dsn, autocommit=True, cursor_factory=psycopg.ClientCursor)
        _install_dumpers(raw)
        lock_timeout_ms = int(float(os.getenv("DRISTIK_PG_LOCK_TIMEOUT_SECONDS", "15")) * 1000)
        raw.execute(f"SET lock_timeout = {lock_timeout_ms}")
        raw._dristik_search_path = None  # type: ignore[attr-defined]
        return raw

    def put(self, raw) -> None:
        import psycopg

        if raw.closed:
            return
        try:
            if raw.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                raw.rollback()
        except Exception:
            _close_quietly(raw)
            return
        with self._lock:
            if len(self._idle) < self.max_idle:
                self._idle.append(raw)
                return
        _close_quietly(raw)

    def close_all(self) -> None:
        with self._lock:
            idle, self._idle = self._idle, []
        for raw in idle:
            _close_quietly(raw)


def _close_quietly(raw) -> None:
    try:
        raw.close()
    except Exception:
        pass


def _is_alive(raw) -> bool:
    """False when the server dropped this idle connection (PostgreSQL restart, failover, idle timeout).

    An idle connection has nothing to read; readable means the server closed it or sent a notice. Only then
    is a query spent on finding out, so the usual cost is one ``poll`` call.
    """
    if raw.closed:
        return False
    try:
        poller = select.poll()
        poller.register(raw.fileno(), select.POLLIN)
        if poller.poll(0):
            raw.execute("SELECT 1")
        return True
    except Exception:
        return False


_POOLS: Dict[str, _Pool] = {}
_POOLS_LOCK = threading.Lock()


def _pool(url: Optional[str] = None) -> _Pool:
    dsn = _libpq_dsn(url or _database_url())
    pool = _POOLS.get(dsn)
    if pool is None:
        with _POOLS_LOCK:
            pool = _POOLS.get(dsn)
            if pool is None:
                pool = _Pool(dsn, max_idle=int(os.getenv("DRISTIK_PG_POOL_IDLE", "16")))
                _POOLS[dsn] = pool
    return pool


def close_pools() -> None:
    with _POOLS_LOCK:
        pools = list(_POOLS.values())
        _POOLS.clear()
    for pool in pools:
        pool.close_all()


def _libpq_dsn(url: str) -> str:
    return re.sub(r"^postgres(?:ql)?(?:\+\w+)?://", "postgresql://", url.strip())


def _install_dumpers(raw) -> None:
    """Send Python values as untyped literals, so PostgreSQL infers the type from context."""
    from psycopg.adapt import Dumper

    class _Untyped(Dumper):
        oid = 0

        def dump(self, obj):
            return str(obj).encode("utf-8")

    class _BoolUntyped(Dumper):
        oid = 0

        def dump(self, obj):
            return b"1" if obj else b"0"

    class _DateTimeUntyped(Dumper):
        oid = 0

        def dump(self, obj):
            return obj.isoformat(" ").encode("utf-8")  # sqlite3's default datetime adapter

    class _IsoUntyped(Dumper):
        oid = 0

        def dump(self, obj):
            return obj.isoformat().encode("utf-8")

    from psycopg.adapt import Loader

    class _SqliteNumberLoader(Loader):
        """numeric -> int when whole, else float: what SQLite returns for SUM(), ROUND() and the like."""

        def load(self, data):
            text = bytes(data).decode("ascii")
            if text in ("NaN", "Infinity", "-Infinity"):
                return float(text)
            if "." not in text and "e" not in text.lower():
                return int(text)
            return float(text)

    adapters = raw.adapters
    adapters.register_loader("numeric", _SqliteNumberLoader)
    for cls in (int, float, decimal.Decimal):
        adapters.register_dumper(cls, _Untyped)
    adapters.register_dumper(bool, _BoolUntyped)
    adapters.register_dumper(_dt.datetime, _DateTimeUntyped)
    adapters.register_dumper(_dt.date, _IsoUntyped)
    adapters.register_dumper(_dt.time, _IsoUntyped)


# --------------------------------------------------------------------------------------------
# Rows
# --------------------------------------------------------------------------------------------

@lru_cache(maxsize=2048)
def _name_index(keys: Tuple[str, ...]) -> Dict[str, int]:
    return {k.lower(): i for i, k in reversed(list(enumerate(keys)))}


class Row(Sequence):
    """Behaves like ``sqlite3.Row``: index or case-insensitive name access, ``keys()``."""

    __slots__ = ("_values", "_keys", "_index")

    def __init__(self, keys: Tuple[str, ...], values: Tuple[Any, ...]) -> None:
        self._keys = keys
        self._values = values
        self._index = _name_index(keys)  # shared by every row of a result

    def keys(self) -> List[str]:
        return list(self._keys)

    def __getitem__(self, item):
        if isinstance(item, str):
            try:
                return self._values[self._index[item.lower()]]
            except KeyError:
                raise IndexError("No item with that key") from None
        return self._values[item]

    def __len__(self) -> int:
        return len(self._values)

    def __iter__(self) -> Iterator[Any]:
        return iter(self._values)

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, Row):
            return self._keys == other._keys and self._values == other._values
        return False

    def __hash__(self) -> int:
        return hash((self._keys, self._values))

    def __repr__(self) -> str:
        return f"<Row {dict(zip(self._keys, self._values))!r}>"


# --------------------------------------------------------------------------------------------
# Exceptions: psycopg errors surface as the sqlite3 classes the stores already catch
# --------------------------------------------------------------------------------------------

def _translate_error(exc: Exception) -> sqlite3.Error:
    import psycopg.errors as e

    msg = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    if isinstance(exc, e.UniqueViolation):
        return sqlite3.IntegrityError(f"UNIQUE constraint failed: {msg}")
    if isinstance(exc, e.NotNullViolation):
        return sqlite3.IntegrityError(f"NOT NULL constraint failed: {msg}")
    if isinstance(exc, e.ForeignKeyViolation):
        return sqlite3.IntegrityError(f"FOREIGN KEY constraint failed: {msg}")
    if isinstance(exc, e.CheckViolation):
        return sqlite3.IntegrityError(f"CHECK constraint failed: {msg}")
    if isinstance(exc, e.IntegrityConstraintViolation):
        return sqlite3.IntegrityError(msg)
    if isinstance(exc, e.UndefinedTable):
        return sqlite3.OperationalError(f"no such table: {msg}")
    if isinstance(exc, e.UndefinedColumn):
        return sqlite3.OperationalError(f"no such column: {msg}")
    if isinstance(exc, e.DuplicateColumn):
        return sqlite3.OperationalError(f"duplicate column name: {msg}")
    if isinstance(exc, (e.LockNotAvailable, e.QueryCanceled, e.DeadlockDetected)):
        return sqlite3.OperationalError(f"database is locked: {msg}")
    if isinstance(exc, (e.DataError,)):
        return sqlite3.DataError(msg)
    if isinstance(exc, (e.SyntaxError, e.ProgrammingError, e.OperationalError, e.InternalError)):
        return sqlite3.OperationalError(msg)
    return sqlite3.DatabaseError(msg)


# --------------------------------------------------------------------------------------------
# SQL translation
# --------------------------------------------------------------------------------------------

_NOW_SQL = "(to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'))"
_LIT_RE = re.compile(r"'(?:[^']|'')*'")


def _protect_literals(sql: str) -> Tuple[str, List[str]]:
    """Replace string literals and comments with opaque tokens; returns (code, literals)."""
    out: List[str] = []
    literals: List[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'":
                    if j + 1 < n and sql[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            literals.append(sql[i:j + 1])
            out.append(f"\x01{len(literals) - 1}\x02")
            i = j + 1
        elif ch == "-" and sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j
        elif ch == "/" and sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(ch)
            i += 1
    return "".join(out), literals


def _restore_literals(code: str, literals: List[str]) -> str:
    return re.sub(r"\x01(\d+)\x02", lambda m: literals[int(m.group(1))], code)


def _literal_value(token: str, literals: List[str]) -> Optional[str]:
    m = re.fullmatch(r"\s*\x01(\d+)\x02\s*", token)
    if not m:
        return None
    return literals[int(m.group(1))][1:-1].replace("''", "'")


def _split_top_level(s: str, sep: str = ",") -> List[str]:
    parts, depth, cur = [], 0, []
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return parts


def _matching_paren(s: str, open_idx: int) -> int:
    depth = 0
    for k in range(open_idx, len(s)):
        if s[k] == "(":
            depth += 1
        elif s[k] == ")":
            depth -= 1
            if depth == 0:
                return k
    return -1


def _rewrite_calls(code: str, name: str, fn) -> str:
    """Rewrite every call ``name(args)`` (case-insensitive) with ``fn(args_text) -> str or None``."""
    pattern = re.compile(r"\b" + name + r"\s*\(", re.I)
    pos = 0
    while True:
        m = pattern.search(code, pos)
        if not m:
            return code
        open_idx = m.end() - 1
        close_idx = _matching_paren(code, open_idx)
        if close_idx < 0:
            return code
        replacement = fn(code[open_idx + 1:close_idx])
        if replacement is None:
            pos = m.end()
            continue
        code = code[:m.start()] + replacement + code[close_idx + 1:]
        pos = m.start() + len(replacement)


_TYPE_MAP = [
    (re.compile(r"\bINTEGER\s+PRIMARY\s+KEY(?:\s+AUTOINCREMENT)?\b", re.I), "BIGSERIAL PRIMARY KEY"),
    (re.compile(r"\bAUTOINCREMENT\b", re.I), ""),
    (re.compile(r"\bUNSIGNED\s+BIG\s+INT\b|\bBIGINT\b|\bINTEGER\b|\bINT\b|\bSMALLINT\b|\bTINYINT\b|\bMEDIUMINT\b", re.I), "BIGINT"),
    (re.compile(r"\bDOUBLE\s+PRECISION\b|\bDOUBLE\b|\bREAL\b|\bFLOAT\b", re.I), "DOUBLE PRECISION"),
    (re.compile(r"\bBLOB\b", re.I), "BYTEA"),
    (re.compile(r"\bNUMERIC\b|\bDECIMAL\b", re.I), "NUMERIC"),
]
_DDL_ONLY_TYPE_MAP = [
    (re.compile(r"\bDATETIME\b(?!\s*\()|\bTIMESTAMP\b(?!\s*\()|\bDATE\b(?!\s*\()|\bJSON\b|\bVARCHAR\s*\(\s*\d+\s*\)|\bCHAR\s*\(\s*\d+\s*\)|\bCLOB\b|\bSTRING\b", re.I), "TEXT"),
    (re.compile(r"\bBOOLEAN\b|\bBOOL\b", re.I), "BIGINT"),
]
_COLUMN_CONSTRAINT_WORDS = {"primary", "not", "null", "unique", "check", "default", "references", "collate", "generated", "constraint"}


def _map_type_clause(text: str) -> str:
    """Map SQLite types and defaults inside one column definition (without its name)."""
    for rx, rep in _TYPE_MAP + _DDL_ONLY_TYPE_MAP:
        text = rx.sub(rep, text)
    text = re.sub(r"\bDEFAULT\s+CURRENT_TIMESTAMP\b", "DEFAULT " + _NOW_SQL, text, flags=re.I)
    text = re.sub(r"\bDEFAULT\s+TRUE\b", "DEFAULT 1", text, flags=re.I)
    text = re.sub(r"\bDEFAULT\s+FALSE\b", "DEFAULT 0", text, flags=re.I)
    return re.sub(r"\bCOLLATE\s+NOCASE\b", "", text, flags=re.I)


def _map_column_def(col: str) -> str:
    """``name TYPE constraints`` -> PostgreSQL; a column with no type becomes TEXT."""
    stripped = col.strip()
    if not stripped or re.match(r"(?:primary|unique|check|foreign|constraint)\b", stripped, re.I):
        return col
    lead = col[: len(col) - len(col.lstrip())]
    trail = col[len(col.rstrip()):]
    m = re.match(r'("[^"]+"|`[^`]+`|\[[^\]]+\]|\w+)(.*)$', stripped, re.S)
    if not m:
        return col
    name, rest = m.group(1), m.group(2)
    first = re.match(r"\s*([a-z]+)", rest, re.I)
    if not rest.strip() or (first and first.group(1).lower() in _COLUMN_CONSTRAINT_WORDS):
        rest = " TEXT" + rest
    return f"{lead}{name}{_map_type_clause(rest)}{trail}"


def _map_ddl(code: str) -> str:
    m = re.search(r"CREATE\s+(?:TEMP(?:ORARY)?\s+)?TABLE(?:\s+IF\s+NOT\s+EXISTS)?\s+[\w\".]+\s*\(", code, re.I)
    if m:
        open_idx = m.end() - 1
        close_idx = _matching_paren(code, open_idx)
        if close_idx > 0:
            cols = _split_top_level(code[open_idx + 1:close_idx])
            return code[:open_idx + 1] + ",".join(_map_column_def(c) for c in cols) + code[close_idx:]
        return code
    m = re.match(r"(\s*ALTER\s+TABLE\s+[\w\".]+\s+ADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?)(.*)$", code, re.I | re.S)
    if m:
        return m.group(1) + _map_column_def(m.group(2)).lstrip()
    return code


def _map_cast_types(code: str) -> str:
    """Types used in queries: CAST(x AS INTEGER) and friends."""
    def rep(m: "re.Match[str]") -> str:
        return m.group(1) + _map_type_clause(" " + m.group(2)).strip()
    return re.sub(r"(\bAS\s+)(INTEGER|INT|REAL|FLOAT|DOUBLE|BLOB|BOOLEAN)\b", rep, code, flags=re.I)


def _rewrite_functions(code: str, literals: List[str]) -> str:
    def json_extract(args: str) -> Optional[str]:
        parts = _split_top_level(args)
        if len(parts) != 2:
            return None
        path = _literal_value(parts[1], literals)
        if path is None or not path.startswith("$"):
            return None
        keys = [k for k in re.split(r"\.|\[(\d+)\]", path[1:]) if k]
        literals.append("'{" + ",".join(keys).replace("'", "''") + "}'")
        return f"(CAST({parts[0].strip()} AS jsonb) #>> \x01{len(literals) - 1}\x02)"

    def group_concat(args: str) -> str:
        parts = _split_top_level(args)
        expr = parts[0].strip()
        distinct = ""
        if re.match(r"DISTINCT\s", expr, re.I):
            distinct, expr = "DISTINCT ", expr[len("DISTINCT "):].strip()
        sep = parts[1].strip() if len(parts) > 1 else None
        if sep is None:
            literals.append("','")
            sep = f"\x01{len(literals) - 1}\x02"
        return f"string_agg({distinct}CAST({expr} AS TEXT), {sep})"

    def scalar(name: str):
        def inner(args: str) -> Optional[str]:
            return f"{name}({args})" if len(_split_top_level(args)) >= 2 else None
        return inner

    def sqlite_datetime(args: str) -> Optional[str]:
        parts = [_literal_value(p, literals) for p in _split_top_level(args)]
        if parts and parts[0] == "now" and all(p in ("utc", "localtime") or p is None for p in parts[1:]):
            return _NOW_SQL
        return None

    def sqlite_round(args: str) -> Optional[str]:
        parts = _split_top_level(args)
        if len(parts) != 2 or parts[0].strip().upper().startswith("CAST("):
            return None
        return f"ROUND(CAST({parts[0].strip()} AS NUMERIC), {parts[1].strip()})"

    _cmp = re.compile(r"(?:<>|!=|<=|>=|=|<|>|\bIS\b|\bLIKE\b|\bIN\s*\(|\bBETWEEN\b)", re.I)

    def bool_sum(name: str):
        def inner(args: str) -> Optional[str]:
            flat = re.sub(r"\([^()]*\)", "", args)  # comparisons inside nested calls do not count
            if re.match(r"\s*(?:DISTINCT\s|CASE\b)", args, re.I) or not _cmp.search(flat):
                return None
            return f"{name}(CASE WHEN {args.strip()} THEN 1 ELSE 0 END)"
        return inner

    code = _rewrite_calls(code, "round", sqlite_round)
    code = _rewrite_calls(code, "sum", bool_sum("SUM"))
    code = _rewrite_calls(code, "avg", bool_sum("AVG"))
    code = _rewrite_calls(code, "total", lambda a: f"COALESCE(SUM({a}), 0.0)")
    code = _rewrite_calls(code, "json_extract", json_extract)
    code = _rewrite_calls(code, "group_concat", group_concat)
    code = _rewrite_calls(code, "max", scalar("GREATEST"))
    code = _rewrite_calls(code, "min", scalar("LEAST"))
    code = _rewrite_calls(code, "datetime", sqlite_datetime)
    code = re.sub(r"\bchar\s*\(", "chr(", code, flags=re.I)
    code = re.sub(r"\bIFNULL\s*\(", "COALESCE(", code, flags=re.I)
    code = re.sub(r"\browid\b", "ctid", code, flags=re.I)
    code = re.sub(r"\bNOT\s+LIKE\b", "NOT ILIKE", code, flags=re.I)
    code = re.sub(r"(?<!NOT )\bLIKE\b", "ILIKE", code, flags=re.I)
    return code


_KEYWORD_ALIASES = ("day", "month", "year", "hour", "minute", "second", "filter", "over", "within")
_NO_ALIAS_BEFORE = {"BY", "AS", "SELECT", "DISTINCT", "AND", "OR", "WHERE", "ON", "WHEN", "THEN", "ELSE",
                    "IN", "IS", "NOT", "SET", "FROM", "JOIN", "INTO", "VALUES", "CASE", "LIKE", "ILIKE"}


def _alias_keywords(code: str) -> str:
    """``expr day`` is a valid alias in SQLite; PostgreSQL needs ``expr AS day`` for these words."""
    pattern = re.compile(r"(\S+)(\s+)(" + "|".join(_KEYWORD_ALIASES) + r")\b(?=\s*(?:,|\bFROM\b|$))", re.I)

    def fix(m: "re.Match[str]") -> str:
        prev = m.group(1)
        if prev.upper() in _NO_ALIAS_BEFORE or prev[-1] in ",(=<>+-*/":
            return m.group(0)
        return f"{prev}{m.group(2)}AS {m.group(3)}"

    return pattern.sub(fix, code)


def _select_aliases(select_list: str) -> Dict[str, str]:
    aliases: Dict[str, str] = {}
    for item in _split_top_level(select_list):
        m = re.match(r"\s*(.+?)\s+(?:AS\s+)?([A-Za-z_]\w*)\s*$", item, re.S | re.I)
        if m and "(" in m.group(1):
            aliases[m.group(2).lower()] = m.group(1).strip()
    return aliases


def _expand_having_aliases(code: str) -> str:
    """SQLite lets HAVING use a select-list alias (``HAVING n > 1``); PostgreSQL needs the expression."""
    m_having = re.search(r"\bHAVING\b", code, re.I)
    if not m_having:
        return code
    m_sel = re.match(r"\s*SELECT\s+(?:DISTINCT\s+)?", code, re.I)
    if not m_sel:
        return code
    depth, from_idx = 0, -1
    for k in range(m_sel.end(), len(code)):
        ch = code[k]
        depth += ch == "("
        depth -= ch == ")"
        if depth == 0 and re.match(r"\bFROM\b", code[k:k + 5], re.I) and (k == 0 or not code[k - 1].isalnum()):
            from_idx = k
            break
    if from_idx < 0:
        return code
    aliases = _select_aliases(code[m_sel.end():from_idx])
    if not aliases:
        return code
    tail = code[m_having.end():]
    end = re.search(r"\b(?:ORDER\s+BY|LIMIT|OFFSET|UNION|WINDOW)\b", tail, re.I)
    clause, rest = (tail[:end.start()], tail[end.start():]) if end else (tail, "")
    clause = re.sub(r"(?<![\w.])([A-Za-z_]\w*)\b(?!\s*\()",
                    lambda mm: f"({aliases[mm.group(1).lower()]})" if mm.group(1).lower() in aliases else mm.group(1),
                    clause)
    return code[:m_having.end()] + clause + rest


_SQL_WORDS = {"excluded", "null", "and", "or", "not", "case", "when", "then", "else", "end", "is", "in",
              "coalesce", "greatest", "least", "true", "false", "cast", "as", "like", "ilike", "between"}


def _qualify_upsert_set(code: str, conn: Optional["PgConnection"]) -> str:
    """In ``ON CONFLICT ... DO UPDATE SET n = n + 1`` SQLite reads ``n`` as the existing row's value;
    PostgreSQL calls it ambiguous (target row or EXCLUDED). Qualify it with the table name."""
    m_tab = re.match(r"\s*INSERT\s+INTO\s+([\w\"]+)", code, re.I)
    m_set = re.search(r"\bDO\s+UPDATE\s+SET\b", code, re.I)
    if not m_tab or not m_set:
        return code
    table = m_tab.group(1).strip('"')
    columns = set(conn._table_columns(table)) if conn is not None else set()
    head, tail = code[:m_set.end()], code[m_set.end():]

    def qualify(expr: str, extra: set) -> str:
        names = columns | extra
        return re.sub(
            r"(?<![\w.\x01])\b([A-Za-z_]\w*)\b(?!\s*\()(?!\s*\.)",
            lambda mm: f"{table}.{mm.group(1)}" if mm.group(1).lower() in names and mm.group(1).lower() not in _SQL_WORDS else mm.group(1),
            expr,
        )

    where_m = re.search(r"\bWHERE\b", tail, re.I)
    set_part, where_part = (tail[:where_m.start()], tail[where_m.start():]) if where_m else (tail, "")
    out = []
    for assign in _split_top_level(set_part):
        lhs, eq, rhs = assign.partition("=")
        if not eq:
            out.append(assign)
            continue
        out.append(f"{lhs}={qualify(rhs, {lhs.strip().strip(chr(34)).lower()})}")
    if where_part:
        where_part = "WHERE" + qualify(where_part[len("WHERE"):], set())
    return head + ",".join(out) + (" " + where_part if where_part else "")


class _Translated:
    __slots__ = ("sql", "kind", "table")

    def __init__(self, sql: str, kind: str = "sql", table: Optional[str] = None) -> None:
        self.sql = sql
        self.kind = kind   # sql | pragma_table_info | noop | begin | begin_immediate | commit | rollback
        self.table = table


def _first_word(code: str) -> str:
    m = re.match(r"\s*(\w+)", code)
    return m.group(1).upper() if m else ""


def translate(sql: str, conn: Optional["PgConnection"] = None, *, has_params: bool = False,
              named: bool = False) -> _Translated:
    """Translate one SQLite statement to PostgreSQL. ``conn`` is used for catalog lookups."""
    code, literals = _protect_literals(sql.strip().rstrip(";").strip())
    word = _first_word(code)

    if word == "PRAGMA":
        m = re.match(r"\s*PRAGMA\s+table_info\s*\(\s*[\"'`\[]?(\w+)[\"'`\]]?\s*\)", _restore_literals(code, literals), re.I)
        if m:
            return _Translated("", "pragma_table_info", m.group(1).lower())
        return _Translated("", "noop")
    if word == "BEGIN":
        return _Translated("", "begin_immediate" if re.match(r"\s*BEGIN\s+(IMMEDIATE|EXCLUSIVE)", code, re.I) else "begin")
    if word in ("COMMIT", "END"):
        return _Translated("", "commit")
    if word == "ROLLBACK" and not re.match(r"\s*ROLLBACK\s+TO\b", code, re.I):
        return _Translated("", "rollback")
    if word in ("VACUUM", "ANALYZE", "REINDEX", "DETACH", "ATTACH"):
        return _Translated("", "noop")
    if re.fullmatch(r"\s*SELECT\s+(?:changes|total_changes)\s*\(\s*\)(?:\s+(?:AS\s+)?\w+)?\s*", code, re.I):
        return _Translated("", "changes")

    if word in ("CREATE", "ALTER"):
        code = _map_ddl(code)
    code = _map_cast_types(code)
    if word == "CREATE":
        code = re.sub(r"^\s*CREATE\s+(?:TEMP(?:ORARY)?\s+)?VIEW\s+IF\s+NOT\s+EXISTS\b", "CREATE OR REPLACE VIEW", code, flags=re.I)
    if word == "ALTER":
        code = re.sub(r"\bADD\s+COLUMN\s+(?!IF\s+NOT\s+EXISTS)", "ADD COLUMN IF NOT EXISTS ", code, flags=re.I)
        code = re.sub(r"\bADD\s+(?!COLUMN\b|CONSTRAINT\b|PRIMARY\b|UNIQUE\b|CHECK\b|FOREIGN\b)(\w+)", r"ADD COLUMN IF NOT EXISTS \1", code, flags=re.I)

    code = _rewrite_functions(code, literals)

    if word in ("INSERT", "REPLACE"):
        code = _rewrite_insert(code, conn)
        code = _qualify_upsert_set(code, conn)
    if word in ("SELECT", "WITH"):
        code = _alias_keywords(code)
        code = _expand_having_aliases(code)

    # Placeholders: ? (or :name with mapping params) -> psycopg style; escape literal % for interpolation.
    if named:
        code = re.sub(r"(?<!:):(\w+)", "\x03\\1\x04", code)
    else:
        code = code.replace("?", "\x03")
    out = _restore_literals(code, literals)
    if has_params:
        out = out.replace("%", "%%")
    out = re.sub(r"\x03(\w+)\x04", r"%(\1)s", out) if named else out.replace("\x03", "%s")
    return _Translated(out)


_INSERT_RE = re.compile(
    r"^\s*(?:INSERT\s+OR\s+(REPLACE|IGNORE|ABORT|FAIL|ROLLBACK)|(REPLACE))\s+INTO\s+([\w\"]+)\s*(\(([^()]*)\))?",
    re.I,
)


def _rewrite_insert(code: str, conn: Optional["PgConnection"]) -> str:
    m = _INSERT_RE.match(code)
    if not m:
        return code
    mode = (m.group(1) or m.group(2) or "").upper()
    table = m.group(3).strip('"')
    cols_text = m.group(5)
    rest = " " + code[m.end():].lstrip()
    head = f"INSERT INTO {m.group(3)}" + (f" ({cols_text})" if cols_text is not None else "")
    if mode in ("ABORT", "FAIL", "ROLLBACK"):
        return head + rest
    if mode == "IGNORE":
        return head + rest + " ON CONFLICT DO NOTHING"
    # REPLACE: upsert on the primary key (or first unique index) of the table.
    if conn is None:
        return head + rest + " ON CONFLICT DO NOTHING"
    columns = [c.strip().strip('"').lower() for c in cols_text.split(",")] if cols_text else conn._table_columns(table)
    target = conn._conflict_target(table)
    if not target:
        return head + rest
    updates = [c for c in columns if c not in target]
    conflict = ", ".join(target)
    if not updates:
        return head + rest + f" ON CONFLICT ({conflict}) DO NOTHING"
    sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in updates)
    return head + rest + f" ON CONFLICT ({conflict}) DO UPDATE SET {sets}"


def split_script(script: str) -> List[str]:
    """Split a SQL script on top-level semicolons (outside literals and comments)."""
    code, literals = _protect_literals(script)
    statements: List[str] = []
    buf: List[str] = []
    for piece in code.split(";"):
        buf.append(piece)
        joined = ";".join(buf)
        # A trigger body (BEGIN ... END) contains semicolons; keep it in one statement.
        if re.search(r"\bCREATE\s+TRIGGER\b", joined, re.I) and not re.search(r"\bEND\s*$", joined.strip(), re.I):
            continue
        if joined.strip():
            statements.append(_restore_literals(joined, literals))
        buf = []
    if buf and ";".join(buf).strip():
        statements.append(_restore_literals(";".join(buf), literals))
    return statements


# --------------------------------------------------------------------------------------------
# Connection and cursor
# --------------------------------------------------------------------------------------------

_SCHEMAS_READY: set = set()
_SCHEMAS_LOCK = threading.Lock()
_DML_WORDS = {"INSERT", "UPDATE", "DELETE", "REPLACE"}


class PgConnection:
    """``sqlite3.Connection`` look-alike over a pooled psycopg connection."""

    def __init__(self, schema: str, isolation_level: Optional[str] = "", url: Optional[str] = None) -> None:
        self.schema = schema
        self.isolation_level = isolation_level
        self.row_factory: Any = None
        self._pool = _pool(url)
        self._raw = self._pool.get()
        self._in_txn = False
        self._closed = False
        self._last_changes = 0
        self._catalog: Dict[Tuple[str, str], Any] = {}
        self._prepare_schema()

    # -- setup -------------------------------------------------------------------------------
    def _prepare_schema(self) -> None:
        import psycopg.errors as e

        if self.schema not in _SCHEMAS_READY:
            with _SCHEMAS_LOCK:
                if self.schema not in _SCHEMAS_READY:
                    for stmt in (
                        f'CREATE SCHEMA IF NOT EXISTS "{self.schema}"',
                        f'''CREATE OR REPLACE VIEW "{self.schema}".sqlite_master AS
                            SELECT 'table'::text AS type, table_name::text AS name, table_name::text AS tbl_name,
                                   NULL::text AS sql
                              FROM information_schema.tables
                             WHERE table_schema = '{self.schema}' AND table_type = 'BASE TABLE'
                            UNION ALL
                            SELECT 'index'::text, indexname::text, tablename::text, indexdef::text
                              FROM pg_indexes WHERE schemaname = '{self.schema}' ''',
                    ):
                        try:
                            self._raw.execute(stmt)
                        except (e.UniqueViolation, e.DuplicateSchema, e.DuplicateObject):
                            pass  # another process created it first
                    _SCHEMAS_READY.add(self.schema)
        if getattr(self._raw, "_dristik_search_path", None) != self.schema:
            self._raw.execute(f'SET search_path TO "{self.schema}"')
            self._raw._dristik_search_path = self.schema

    # -- catalog -----------------------------------------------------------------------------
    def _catalog_query(self, sql: str, params: Sequence[Any]) -> List[Tuple]:
        return self._raw.execute(sql, params).fetchall()

    def _table_columns(self, table: str) -> List[str]:
        key = ("cols", table.lower())
        if key not in self._catalog:
            rows = self._catalog_query(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = %s AND table_name = %s "
                "ORDER BY ordinal_position", (self.schema, table.lower()))
            self._catalog[key] = [r[0] for r in rows]
        return self._catalog[key]

    def _conflict_target(self, table: str) -> List[str]:
        key = ("pk", table.lower())
        if key not in self._catalog:
            rows = self._catalog_query(
                """SELECT i.indisprimary, array_agg(a.attname ORDER BY k.ord) AS cols
                     FROM pg_index i
                     JOIN pg_class c ON c.oid = i.indrelid
                     JOIN pg_namespace n ON n.oid = c.relnamespace
                     CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord)
                     JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.attnum
                    WHERE n.nspname = %s AND c.relname = %s AND i.indisunique AND i.indpred IS NULL
                    GROUP BY i.indexrelid, i.indisprimary
                    ORDER BY i.indisprimary DESC, i.indexrelid""", (self.schema, table.lower()))
            self._catalog[key] = list(rows[0][1]) if rows else []
        return self._catalog[key]

    def _pragma_table_info(self, table: str) -> Tuple[List[str], List[Tuple]]:
        rows = self._catalog_query(
            """SELECT c.ordinal_position - 1, c.column_name, upper(c.data_type),
                      CASE WHEN c.is_nullable = 'NO' THEN 1 ELSE 0 END, c.column_default,
                      COALESCE(array_position(pk.cols, c.column_name::name), 0)
                 FROM information_schema.columns c
                 LEFT JOIN (SELECT array_agg(a.attname ORDER BY k.ord) AS cols
                              FROM pg_index i
                              JOIN pg_class t ON t.oid = i.indrelid
                              JOIN pg_namespace n ON n.oid = t.relnamespace
                              CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord)
                              JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum
                             WHERE n.nspname = %s AND t.relname = %s AND i.indisprimary) pk ON TRUE
                WHERE c.table_schema = %s AND c.table_name = %s
                ORDER BY c.ordinal_position""", (self.schema, table, self.schema, table))
        return ["cid", "name", "type", "notnull", "dflt_value", "pk"], [tuple(r) for r in rows]

    def _forget_catalog(self) -> None:
        self._catalog.clear()

    # -- execution ---------------------------------------------------------------------------
    def _begin(self, immediate: bool = False) -> None:
        if not self._in_txn:
            self._raw.execute("BEGIN")
            self._in_txn = True
        if immediate:
            # SQLite's BEGIN IMMEDIATE takes the database write lock; this takes the same lock for
            # this schema across every server until the transaction ends.
            import psycopg

            try:
                self._raw.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (self.schema,))
            except psycopg.Error as exc:  # lock_timeout: what SQLite reports as "database is locked"
                try:
                    self.rollback()
                except psycopg.Error:
                    pass
                raise _translate_error(exc) from exc

    def _ensure_live(self) -> None:
        """Replace a connection the server dropped. Only between transactions: some stores keep one
        connection for the life of the process, and must survive a database restart."""
        if not self._in_txn and not _is_alive(self._raw):
            _close_quietly(self._raw)
            self._raw = self._pool.get()
            self._forget_catalog()
            self._prepare_schema()

    def _run(self, cursor: "PgCursor", sql: str, params: Any) -> None:
        if self._closed:
            raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
        self._ensure_live()
        named = isinstance(params, Mapping)
        has_params = bool(params)
        t = translate(sql, self, has_params=has_params, named=named)
        cursor._reset()
        if t.kind == "noop":
            return
        if t.kind == "pragma_table_info":
            cursor._set_result(*self._pragma_table_info(t.table))
            return
        if t.kind == "changes":
            cursor._set_result(["changes()"], [(self._last_changes,)])
            return
        if t.kind in ("begin", "begin_immediate"):
            self._begin(immediate=t.kind == "begin_immediate")
            return
        if t.kind == "commit":
            self.commit()
            return
        if t.kind == "rollback":
            self.rollback()
            return

        word = _first_word(t.sql)
        if word in _DML_WORDS and not self._in_txn and self.isolation_level is not None:
            self._begin()
        if word in ("CREATE", "ALTER", "DROP"):
            self._forget_catalog()
        bind = (dict(params) if named else tuple(params)) if has_params else None
        self._execute_raw(cursor, t.sql, bind, word)

    def _execute_raw(self, cursor: "PgCursor", sql: str, bind: Any, word: str) -> None:
        import psycopg
        import psycopg.errors as e

        savepoint = self._in_txn
        try:
            if savepoint:
                self._raw.execute("SAVEPOINT dristik_stmt")
            pg_cur = self._raw.execute(sql, bind)
            if savepoint:
                cursor._capture(pg_cur, word, self)
                self._raw.execute("RELEASE SAVEPOINT dristik_stmt")
            else:
                cursor._capture(pg_cur, word, self)
        except psycopg.Error as exc:
            if savepoint:
                try:
                    self._raw.execute("ROLLBACK TO SAVEPOINT dristik_stmt")
                except psycopg.Error:
                    pass
            ignorable = isinstance(exc, (e.DuplicateTable, e.DuplicateObject, e.UniqueViolation)) and re.match(
                r"\s*CREATE\s+(?:UNIQUE\s+)?(?:TABLE|INDEX|VIEW|TRIGGER)\s+IF\s+NOT\s+EXISTS", sql, re.I)
            if ignorable:
                return  # concurrent CREATE ... IF NOT EXISTS from another process
            raise _translate_error(exc) from exc

    # -- sqlite3.Connection API --------------------------------------------------------------
    def cursor(self) -> "PgCursor":
        return PgCursor(self)

    def execute(self, sql: str, parameters: Any = ()) -> "PgCursor":
        cur = PgCursor(self)
        cur.execute(sql, parameters)
        return cur

    def executemany(self, sql: str, seq_of_parameters: Iterable[Any]) -> "PgCursor":
        cur = PgCursor(self)
        cur.executemany(sql, seq_of_parameters)
        return cur

    def executescript(self, script: str) -> "PgCursor":
        if self._in_txn:
            self.commit()
        cur = PgCursor(self)
        for stmt in split_script(script):
            self._run(cur, stmt, ())
        if self._in_txn:
            self.commit()
        return cur

    def commit(self) -> None:
        if self._in_txn:
            try:
                self._raw.execute("COMMIT")
            except Exception as exc:
                self._in_txn = False
                raise _translate_error(exc) from exc
            self._in_txn = False

    def rollback(self) -> None:
        if self._in_txn:
            try:
                self._raw.execute("ROLLBACK")
            finally:
                self._in_txn = False

    @property
    def in_transaction(self) -> bool:
        return self._in_txn

    @property
    def total_changes(self) -> int:
        return 0

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._in_txn:
                # sqlite3.Connection.close() discards uncommitted changes.
                self._raw.execute("ROLLBACK")
        except Exception:
            pass
        self._in_txn = False
        self._pool.put(self._raw)

    def __enter__(self) -> "PgConnection":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        return False

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def create_function(self, *args: Any, **kwargs: Any) -> None:
        raise sqlite3.NotSupportedError("create_function is not available on PostgreSQL.")


class PgCursor:
    """``sqlite3.Cursor`` look-alike."""

    arraysize = 1

    def __init__(self, connection: PgConnection) -> None:
        self.connection = connection
        self._reset()

    def _reset(self) -> None:
        self._rows: List[Tuple] = []
        self._pos = 0
        self.description: Optional[Tuple[Tuple, ...]] = None
        self.rowcount = -1
        self._lastrowid: Any = None
        self._lastrowid_pending = False

    def _set_result(self, names: List[str], rows: List[Tuple]) -> None:
        self.description = tuple((n, None, None, None, None, None, None) for n in names)
        self._rows = rows
        self.rowcount = -1

    def _capture(self, pg_cur, word: str, conn: PgConnection) -> None:
        if pg_cur.description is not None:
            names = [d.name for d in pg_cur.description]
            self._set_result(names, [tuple(r) for r in pg_cur.fetchall()])
            if word not in ("SELECT", "WITH", "VALUES"):
                self.rowcount = pg_cur.rowcount
        else:
            self.rowcount = pg_cur.rowcount
        if word in ("INSERT", "REPLACE", "UPDATE", "DELETE"):
            conn._last_changes = max(pg_cur.rowcount, 0)
        if word in ("INSERT", "REPLACE"):
            self._lastrowid_pending = True

    @property
    def lastrowid(self) -> Any:
        if self._lastrowid_pending:
            self._lastrowid_pending = False
            raw = self.connection._raw
            if not self.connection._in_txn:
                # Autocommit: a failing lastval() (no sequence used) aborts nothing.
                try:
                    self._lastrowid = raw.execute("SELECT lastval()").fetchone()[0]
                except Exception:
                    self._lastrowid = None
                return self._lastrowid
            try:
                raw.execute("SAVEPOINT dristik_lastval")
                self._lastrowid = raw.execute("SELECT lastval()").fetchone()[0]
                raw.execute("RELEASE SAVEPOINT dristik_lastval")
            except Exception:
                try:
                    raw.execute("ROLLBACK TO SAVEPOINT dristik_lastval")
                except Exception:
                    pass
                self._lastrowid = None
        return self._lastrowid

    def _make(self, values: Tuple) -> Any:
        factory = self.connection.row_factory
        if factory is None:
            return values
        if factory is sqlite3.Row or factory is Row:
            return Row(tuple(d[0] for d in self.description or ()), values)
        return factory(self, values)

    def execute(self, sql: str, parameters: Any = ()) -> "PgCursor":
        self.connection._run(self, sql, parameters)
        return self

    def executemany(self, sql: str, seq_of_parameters: Iterable[Any]) -> "PgCursor":
        conn, total, translated = self.connection, 0, None
        for params in seq_of_parameters:
            if translated is None or not params:
                conn._run(self, sql, params)
                # The first row opened the transaction; the rest reuse its translated statement.
                if params and conn._in_txn:
                    translated = translate(sql, conn, has_params=True, named=isinstance(params, Mapping))
                    if translated.kind != "sql":
                        translated = None
            else:
                self._reset()
                bind = dict(params) if isinstance(params, Mapping) else tuple(params)
                conn._execute_raw(self, translated.sql, bind, _first_word(translated.sql))
            total += max(self.rowcount, 0)
        self.rowcount = total
        return self

    def executescript(self, script: str) -> "PgCursor":
        self.connection.executescript(script)
        return self

    def fetchone(self) -> Any:
        if self._pos >= len(self._rows):
            return None
        row = self._rows[self._pos]
        self._pos += 1
        return self._make(row)

    def fetchmany(self, size: Optional[int] = None) -> List[Any]:
        size = size or self.arraysize
        out = [self._make(r) for r in self._rows[self._pos:self._pos + size]]
        self._pos += len(out)
        return out

    def fetchall(self) -> List[Any]:
        out = [self._make(r) for r in self._rows[self._pos:]]
        self._pos = len(self._rows)
        return out

    def __iter__(self) -> Iterator[Any]:
        while True:
            row = self.fetchone()
            if row is None:
                return
            yield row

    def close(self) -> None:
        self._rows = []

    def __enter__(self) -> "PgCursor":
        return self

    def __exit__(self, *exc: Any) -> bool:
        self.close()
        return False
