"""
Dristik AI Competitor Rejection & Preference Registry
Stores rejected competitor domains per organisation and target domain so they are never re-suggested.
Thread-safe and persistent in SQLite.

Rejections are tenant data: one organisation rejecting a competitor must not change what another
organisation is shown for the same site. Rows written without an organisation (the discovery engine's
own bookkeeping) live under the empty scope and apply only to unscoped lookups.
"""
from __future__ import annotations

from app.core.config import data_path
import os
import sqlite3
from app.db.compat import connect as db_connect
import threading
from typing import List, Optional

DB_PATH = data_path("competitor_registry.db")


def _domain(value: str) -> str:
    """Bare host: no scheme, credentials, port, path or leading www."""
    v = (value or "").strip().lower()
    if "://" in v:
        v = v.split("://", 1)[1]
    v = v.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    v = v.rsplit("@", 1)[-1].split(":", 1)[0]
    return v[4:] if v.startswith("www.") else v


class CompetitorRejectionStore:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._lock = threading.RLock()
        self._init_db()

    def _init_db(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        with self._lock:
            with db_connect(self.db_path, check_same_thread=False) as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS competitor_rejections (
                        org_id TEXT NOT NULL DEFAULT '',
                        target_domain TEXT NOT NULL,
                        rejected_domain TEXT NOT NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        PRIMARY KEY (org_id, target_domain, rejected_domain)
                    )
                """)
                legacy = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='rejected_competitors'"
                ).fetchone()
                if legacy:
                    # The old table had no organisation; its rows keep the unscoped meaning they had.
                    conn.execute(
                        "INSERT OR IGNORE INTO competitor_rejections (org_id, target_domain, rejected_domain, created_at) "
                        "SELECT '', target_domain, rejected_domain, created_at FROM rejected_competitors"
                    )
                    conn.execute("DROP TABLE rejected_competitors")
                conn.commit()

    def record_rejection(self, target_domain: str, rejected_domain: str, org_id: Optional[str] = None) -> None:
        t_clean = _domain(target_domain)
        r_clean = _domain(rejected_domain)
        if not t_clean or not r_clean:
            return
        with self._lock:
            with db_connect(self.db_path, check_same_thread=False) as conn:
                conn.execute(
                    "INSERT OR IGNORE INTO competitor_rejections (org_id, target_domain, rejected_domain) VALUES (?, ?, ?)",
                    (org_id or "", t_clean, r_clean),
                )
                conn.commit()

    def get_rejected_domains(self, target_domain: str, org_id: Optional[str] = None) -> List[str]:
        t_clean = _domain(target_domain)
        if not t_clean:
            return []
        with self._lock:
            with db_connect(self.db_path, check_same_thread=False) as conn:
                rows = conn.execute(
                    "SELECT rejected_domain FROM competitor_rejections WHERE org_id = ? AND target_domain = ? ORDER BY created_at",
                    (org_id or "", t_clean),
                ).fetchall()
                return [r[0] for r in rows]

    def remove_rejection(self, target_domain: str, rejected_domain: str, org_id: Optional[str] = None) -> bool:
        with self._lock:
            with db_connect(self.db_path, check_same_thread=False) as conn:
                cur = conn.execute(
                    "DELETE FROM competitor_rejections WHERE org_id = ? AND target_domain = ? AND rejected_domain = ?",
                    (org_id or "", _domain(target_domain), _domain(rejected_domain)),
                )
                conn.commit()
                return cur.rowcount > 0


rejection_store = CompetitorRejectionStore()
