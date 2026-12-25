"""Create a store's tables once per database per process.

Stores open a connection per call. Running their CREATE statements on every open costs a round trip and a
catalogue lock per statement on PostgreSQL, so each script runs only the first time a database is seen.
"""
from __future__ import annotations

import threading
from typing import Any, Set, Tuple

_ready: Set[Tuple[str, str]] = set()
_lock = threading.Lock()


def ensure_schema(conn: Any, path: str, name: str, script: str) -> None:
    if (path, name) in _ready:
        return
    with _lock:
        if (path, name) not in _ready:
            conn.executescript(script)
            _ready.add((path, name))
