"""Canonical project registry: projects, domains, competitors, markets, brand, dashboard layouts.

This is the single source of truth every workspace (SEO, GEO, AEO, CRO, Traffic, Content, Local)
reads its domain, competitors and market from.

Tenancy: every table carries ``org_id`` and every read and write filters on it. A project id from
another organization behaves exactly like a project that does not exist (404, never 403), so ids
cannot be probed across tenants.

Storage is SQLite in WAL mode (``WORKSPACE_REGISTRY_DB``), matching the other Dristik stores.
"""
from __future__ import annotations

import json
import re
import secrets
import os
import sqlite3
from app.db.compat import connect as db_connect
import threading
import uuid
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

from app.core.config import data_path
from app.workspace.hostnames import normalize_hostname, registrable_root
from app.workspace.markets import location_code, validate_market
from app.workspace.measurement import utc_now_iso

MAX_PROJECTS_PER_ORG = int(os.getenv("WORKSPACE_MAX_PROJECTS_PER_ORG", "200"))
MAX_DOMAINS_PER_PROJECT = 25
MAX_COMPETITORS_PER_PROJECT = 10
MAX_MARKETS_PER_PROJECT = 20
MAX_ALIASES = 20

_SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    name TEXT NOT NULL,
    primary_domain TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    is_default INTEGER NOT NULL DEFAULT 0,
    site_type TEXT NOT NULL DEFAULT 'unspecified',
    created_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_projects_org ON projects(org_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS uq_projects_org_primary ON projects(org_id, primary_domain) WHERE status = 'ACTIVE';

CREATE TABLE IF NOT EXISTS project_domains (
    domain_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    hostname TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'SECONDARY',
    verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED',
    verification_method TEXT,
    verified_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(project_id, hostname)
);
CREATE INDEX IF NOT EXISTS idx_project_domains_org ON project_domains(org_id, project_id);

CREATE TABLE IF NOT EXISTS project_competitors (
    competitor_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    hostname TEXT NOT NULL,
    name TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'USER',
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TEXT NOT NULL,
    UNIQUE(project_id, hostname)
);
CREATE INDEX IF NOT EXISTS idx_project_competitors_org ON project_competitors(org_id, project_id);

CREATE TABLE IF NOT EXISTS project_markets (
    market_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    country TEXT NOT NULL,
    language TEXT NOT NULL,
    device TEXT NOT NULL,
    search_engine TEXT NOT NULL,
    location_name TEXT NOT NULL DEFAULT '',
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE(project_id, country, language, device, search_engine, location_name)
);
CREATE INDEX IF NOT EXISTS idx_project_markets_org ON project_markets(org_id, project_id);

CREATE TABLE IF NOT EXISTS project_brand (
    project_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    brand_name TEXT NOT NULL,
    aliases TEXT NOT NULL DEFAULT '[]',
    description TEXT NOT NULL DEFAULT '',
    industry TEXT NOT NULL DEFAULT '',
    focus_areas TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dashboard_layouts (
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    layout TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id, user_id)
);

CREATE TABLE IF NOT EXISTS project_properties (
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    property_id TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id, provider)
);

CREATE TABLE IF NOT EXISTS project_suggestion_rejections (
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    hostname TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id, hostname)
);

CREATE TABLE IF NOT EXISTS project_site_keys (
    site_key TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    revoked_at TEXT,
    last_seen_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_site_keys_project ON project_site_keys(org_id, project_id);

CREATE TABLE IF NOT EXISTS project_keywords (
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    keyword TEXT NOT NULL,
    country TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL DEFAULT 'manual',
    tracked INTEGER NOT NULL DEFAULT 0,
    added_by TEXT,
    added_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id, keyword, country)
);

CREATE TABLE IF NOT EXISTS project_events (
    event_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT,
    actor TEXT,
    action TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_project_events_org ON project_events(org_id, project_id, created_at DESC);
"""


MAX_SITE_KEYS = 5
MAX_PROJECT_KEYWORDS = 5000
MAX_TRACKED_KEYWORDS = 500
_EURO = {"DE", "FR", "ES", "IT", "NL", "IE", "AT", "BE", "FI", "PT", "GR", "LU", "SK", "SI", "EE", "LV", "LT", "HR", "CY", "MT"}
_COUNTRY_CURRENCY = {"IN": "INR", "US": "USD", "GB": "GBP", "CA": "CAD", "AU": "AUD", "JP": "JPY", "SG": "SGD",
                     "AE": "AED", "CH": "CHF", "SE": "SEK", "NO": "NOK", "DK": "DKK", "NZ": "NZD", "BR": "BRL",
                     "MX": "MXN", "ZA": "ZAR", "SA": "SAR", "KR": "KRW", "CN": "CNY", "HK": "HKD", "ID": "IDR"}


def default_currency(country: Optional[str]) -> str:
    code = (country or "").upper()
    return "EUR" if code in _EURO else _COUNTRY_CURRENCY.get(code, "USD")


def _row_get(row: sqlite3.Row, key: str) -> Any:
    return row[key] if key in row.keys() else None


BINDABLE_PROVIDERS = ("google_search_console", "google_analytics_4", "bing_webmaster")


class ProjectNotFound(LookupError):
    pass


class RegistryConflict(ValueError):
    pass


class RegistryLimit(ValueError):
    pass


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _require_org(org_id: str) -> str:
    org = (org_id or "").strip()
    if not org or org in ("org_default", "default"):
        raise PermissionError("A valid organization is required.")
    return org


class ProjectRegistry:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path or os.getenv("WORKSPACE_REGISTRY_DB") or data_path("dristik_projects.db")
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        with self._conn() as conn:
            conn.executescript(_SCHEMA)
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(projects)").fetchall()}
            if "reporting_currency" not in cols:
                conn.execute("ALTER TABLE projects ADD COLUMN reporting_currency TEXT")

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = db_connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # ------------------------------------------------------------------ events
    def _event(self, conn: sqlite3.Connection, org_id: str, project_id: Optional[str], actor: Optional[str],
               action: str, payload: Dict[str, Any]) -> None:
        conn.execute(
            "INSERT INTO project_events (event_id, org_id, project_id, actor, action, payload, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (_new_id("pev"), org_id, project_id, actor, action, json.dumps(payload, sort_keys=True), utc_now_iso()),
        )

    def record_event(self, org_id: str, project_id: str, actor: Optional[str], action: str,
                     payload: Dict[str, Any]) -> None:
        """Audit-log an action taken on a project by a feature outside the registry."""
        org = _require_org(org_id)
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            self._event(conn, org, project_id, actor, action[:60], payload)

    def list_events(self, org_id: str, project_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        org = _require_org(org_id)
        self.get_project(org, project_id)
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM project_events WHERE org_id = ? AND project_id = ? ORDER BY created_at DESC LIMIT ?",
                (org, project_id, max(1, min(limit, 500))),
            ).fetchall()
        return [{**dict(r), "payload": json.loads(r["payload"])} for r in rows]

    # ------------------------------------------------------------------ projects
    def create_project(
        self,
        org_id: str,
        *,
        primary_domain: str,
        name: Optional[str] = None,
        site_type: str = "unspecified",
        country: str = "US",
        language: Optional[str] = None,
        device: str = "desktop",
        actor: Optional[str] = None,
    ) -> Dict[str, Any]:
        org = _require_org(org_id)
        host = normalize_hostname(primary_domain)
        cc, lang, dev, engine = validate_market(country, language, device, "google")
        now = utc_now_iso()
        project_id = _new_id("prj")
        with self._lock, self._conn() as conn:
            active = conn.execute(
                "SELECT COUNT(*) FROM projects WHERE org_id = ? AND status = 'ACTIVE'", (org,)
            ).fetchone()[0]
            if active >= MAX_PROJECTS_PER_ORG:
                raise RegistryLimit(f"Organization project limit ({MAX_PROJECTS_PER_ORG}) reached.")
            if conn.execute(
                "SELECT 1 FROM projects WHERE org_id = ? AND primary_domain = ? AND status = 'ACTIVE'", (org, host)
            ).fetchone():
                raise RegistryConflict(f"A project for {host} already exists.")
            is_default = 1 if active == 0 else 0
            conn.execute(
                "INSERT INTO projects (project_id, org_id, name, primary_domain, status, is_default, site_type, "
                "created_by, created_at, updated_at) VALUES (?, ?, ?, ?, 'ACTIVE', ?, ?, ?, ?, ?)",
                (project_id, org, (name or host).strip()[:120], host, is_default, site_type[:40], actor, now, now),
            )
            conn.execute(
                "INSERT INTO project_domains (domain_id, org_id, project_id, hostname, role, created_at) "
                "VALUES (?, ?, ?, ?, 'PRIMARY', ?)",
                (_new_id("pdm"), org, project_id, host, now),
            )
            conn.execute(
                "INSERT INTO project_markets (market_id, org_id, project_id, country, language, device, "
                "search_engine, is_default, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
                (_new_id("mkt"), org, project_id, cc, lang, dev, engine, now),
            )
            self._event(conn, org, project_id, actor, "project.created", {"primary_domain": host})
        return self.get_project(org, project_id)

    def _project_row(self, conn: sqlite3.Connection, org: str, project_id: str) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM projects WHERE org_id = ? AND project_id = ?", (org, project_id)
        ).fetchone()
        if row is None:
            raise ProjectNotFound(project_id)
        return row

    def get_project(self, org_id: str, project_id: str) -> Dict[str, Any]:
        org = _require_org(org_id)
        with self._conn() as conn:
            row = self._project_row(conn, org, project_id)
            return self._hydrate(conn, row)

    def _hydrate(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Dict[str, Any]:
        org, pid = row["org_id"], row["project_id"]
        doms = conn.execute(
            "SELECT domain_id, hostname, role, verification_status, verification_method, verified_at, created_at "
            "FROM project_domains WHERE org_id = ? AND project_id = ? ORDER BY role = 'PRIMARY' DESC, hostname",
            (org, pid),
        ).fetchall()
        comps = conn.execute(
            "SELECT competitor_id, hostname, name, source, status, created_at FROM project_competitors "
            "WHERE org_id = ? AND project_id = ? AND status = 'ACTIVE' ORDER BY created_at",
            (org, pid),
        ).fetchall()
        mkts = conn.execute(
            "SELECT * FROM project_markets WHERE org_id = ? AND project_id = ? ORDER BY is_default DESC, created_at",
            (org, pid),
        ).fetchall()
        brand = conn.execute(
            "SELECT * FROM project_brand WHERE org_id = ? AND project_id = ?", (org, pid)
        ).fetchone()
        props = conn.execute(
            "SELECT provider, property_id, label, updated_at FROM project_properties WHERE org_id = ? AND project_id = ?",
            (org, pid),
        ).fetchall()
        return {
            "project_id": pid,
            "org_id": org,
            "name": row["name"],
            "primary_domain": row["primary_domain"],
            "status": row["status"],
            "is_default": bool(row["is_default"]),
            "site_type": row["site_type"],
            "reporting_currency": _row_get(row, "reporting_currency") or default_currency(
                next((m["country"] for m in mkts if m["is_default"]), None)),
            "created_by": row["created_by"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "archived_at": row["archived_at"],
            "domains": [dict(d) for d in doms],
            "competitors": [dict(c) for c in comps],
            "markets": [self._market_dict(m) for m in mkts],
            "brand": self._brand_dict(brand),
            "properties": {p["provider"]: {"property_id": p["property_id"], "label": p["label"],
                                           "updated_at": p["updated_at"]} for p in props},
        }

    @staticmethod
    def _market_dict(m: sqlite3.Row) -> Dict[str, Any]:
        d = {k: m[k] for k in ("market_id", "country", "language", "device", "search_engine", "location_name", "created_at")}
        d["is_default"] = bool(m["is_default"])
        d["location_code"] = location_code(m["country"])
        return d

    @staticmethod
    def _brand_dict(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        if row is None:
            return None
        return {
            "brand_name": row["brand_name"],
            "aliases": json.loads(row["aliases"]),
            "description": row["description"],
            "industry": row["industry"],
            "focus_areas": json.loads(row["focus_areas"]),
            "updated_at": row["updated_at"],
        }

    def list_projects(self, org_id: str, *, include_archived: bool = False) -> List[Dict[str, Any]]:
        org = _require_org(org_id)
        sql = "SELECT * FROM projects WHERE org_id = ?"
        if not include_archived:
            sql += " AND status = 'ACTIVE'"
        sql += " ORDER BY is_default DESC, created_at"
        with self._conn() as conn:
            return [self._hydrate(conn, r) for r in conn.execute(sql, (org,)).fetchall()]

    def update_project(self, org_id: str, project_id: str, *, name: Optional[str] = None,
                       site_type: Optional[str] = None, reporting_currency: Optional[str] = None,
                       actor: Optional[str] = None) -> Dict[str, Any]:
        org = _require_org(org_id)
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            changes: Dict[str, Any] = {}
            if reporting_currency is not None:
                code = reporting_currency.strip().upper()
                if not re.fullmatch(r"[A-Z]{3}", code):
                    raise ValueError("Reporting currency must be a 3-letter ISO 4217 code.")
                changes["reporting_currency"] = code
            if name is not None and name.strip():
                changes["name"] = name.strip()[:120]
            if site_type is not None and site_type.strip():
                changes["site_type"] = site_type.strip()[:40]
            if changes:
                sets = ", ".join(f"{k} = ?" for k in changes)
                conn.execute(
                    f"UPDATE projects SET {sets}, updated_at = ? WHERE org_id = ? AND project_id = ?",
                    (*changes.values(), utc_now_iso(), org, project_id),
                )
                self._event(conn, org, project_id, actor, "project.updated", changes)
        return self.get_project(org, project_id)

    def archive_project(self, org_id: str, project_id: str, *, actor: Optional[str] = None) -> Dict[str, Any]:
        org = _require_org(org_id)
        with self._lock, self._conn() as conn:
            row = self._project_row(conn, org, project_id)
            if row["status"] == "ARCHIVED":
                return self._hydrate(conn, row)
            now = utc_now_iso()
            conn.execute(
                "UPDATE projects SET status = 'ARCHIVED', is_default = 0, archived_at = ?, updated_at = ? "
                "WHERE org_id = ? AND project_id = ?",
                (now, now, org, project_id),
            )
            if row["is_default"]:
                nxt = conn.execute(
                    "SELECT project_id FROM projects WHERE org_id = ? AND status = 'ACTIVE' ORDER BY created_at LIMIT 1",
                    (org,),
                ).fetchone()
                if nxt:
                    conn.execute("UPDATE projects SET is_default = 1 WHERE project_id = ?", (nxt["project_id"],))
            self._event(conn, org, project_id, actor, "project.archived", {})
            return self._hydrate(conn, self._project_row(conn, org, project_id))

    def restore_project(self, org_id: str, project_id: str, *, actor: Optional[str] = None) -> Dict[str, Any]:
        org = _require_org(org_id)
        with self._lock, self._conn() as conn:
            row = self._project_row(conn, org, project_id)
            if row["status"] == "ACTIVE":
                return self._hydrate(conn, row)
            if conn.execute(
                "SELECT 1 FROM projects WHERE org_id = ? AND primary_domain = ? AND status = 'ACTIVE'",
                (org, row["primary_domain"]),
            ).fetchone():
                raise RegistryConflict(f"An active project for {row['primary_domain']} already exists.")
            has_default = conn.execute(
                "SELECT 1 FROM projects WHERE org_id = ? AND status = 'ACTIVE' AND is_default = 1", (org,)
            ).fetchone()
            conn.execute(
                "UPDATE projects SET status = 'ACTIVE', archived_at = NULL, is_default = ?, updated_at = ? "
                "WHERE org_id = ? AND project_id = ?",
                (0 if has_default else 1, utc_now_iso(), org, project_id),
            )
            self._event(conn, org, project_id, actor, "project.restored", {})
            return self._hydrate(conn, self._project_row(conn, org, project_id))

    def set_default_project(self, org_id: str, project_id: str, *, actor: Optional[str] = None) -> Dict[str, Any]:
        org = _require_org(org_id)
        with self._lock, self._conn() as conn:
            row = self._project_row(conn, org, project_id)
            if row["status"] != "ACTIVE":
                raise RegistryConflict("Archived projects cannot be the default.")
            conn.execute("UPDATE projects SET is_default = 0 WHERE org_id = ?", (org,))
            conn.execute("UPDATE projects SET is_default = 1 WHERE org_id = ? AND project_id = ?", (org, project_id))
            self._event(conn, org, project_id, actor, "project.default_set", {})
        return self.get_project(org, project_id)

    def default_project(self, org_id: str) -> Optional[Dict[str, Any]]:
        org = _require_org(org_id)
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM projects WHERE org_id = ? AND status = 'ACTIVE' ORDER BY is_default DESC, created_at LIMIT 1",
                (org,),
            ).fetchone()
            return self._hydrate(conn, row) if row else None

    def find_project_for_host(self, org_id: str, hostname: str) -> Optional[Dict[str, Any]]:
        org = _require_org(org_id)
        host = normalize_hostname(hostname)
        with self._conn() as conn:
            row = conn.execute(
                "SELECT p.* FROM projects p JOIN project_domains d ON d.project_id = p.project_id "
                "WHERE p.org_id = ? AND d.org_id = ? AND d.hostname = ? AND p.status = 'ACTIVE' LIMIT 1",
                (org, org, host),
            ).fetchone()
            return self._hydrate(conn, row) if row else None

    # ------------------------------------------------------------------ domains
    def add_domain(self, org_id: str, project_id: str, hostname: str, *, actor: Optional[str] = None) -> Dict[str, Any]:
        org = _require_org(org_id)
        host = normalize_hostname(hostname)
        with self._lock, self._conn() as conn:
            proj = self._project_row(conn, org, project_id)
            count = conn.execute(
                "SELECT COUNT(*) FROM project_domains WHERE org_id = ? AND project_id = ?", (org, project_id)
            ).fetchone()[0]
            if count >= MAX_DOMAINS_PER_PROJECT:
                raise RegistryLimit(f"A project can hold {MAX_DOMAINS_PER_PROJECT} domains.")
            if conn.execute(
                "SELECT 1 FROM project_domains WHERE project_id = ? AND hostname = ?", (project_id, host)
            ).fetchone():
                raise RegistryConflict(f"{host} is already in this project.")
            role = "SUBDOMAIN" if registrable_root(host) == registrable_root(proj["primary_domain"]) else "SECONDARY"
            conn.execute(
                "INSERT INTO project_domains (domain_id, org_id, project_id, hostname, role, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (_new_id("pdm"), org, project_id, host, role, utc_now_iso()),
            )
            self._event(conn, org, project_id, actor, "domain.added", {"hostname": host, "role": role})
        return self.get_project(org, project_id)

    def remove_domain(self, org_id: str, project_id: str, domain_id: str, *, actor: Optional[str] = None) -> Dict[str, Any]:
        org = _require_org(org_id)
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            row = conn.execute(
                "SELECT hostname, role FROM project_domains WHERE org_id = ? AND project_id = ? AND domain_id = ?",
                (org, project_id, domain_id),
            ).fetchone()
            if row is None:
                raise ProjectNotFound(domain_id)
            if row["role"] == "PRIMARY":
                raise RegistryConflict("The primary domain cannot be removed; archive the project instead.")
            conn.execute("DELETE FROM project_domains WHERE domain_id = ? AND org_id = ?", (domain_id, org))
            self._event(conn, org, project_id, actor, "domain.removed", {"hostname": row["hostname"]})
        return self.get_project(org, project_id)

    def mark_domain_verified(self, org_id: str, project_id: str, hostname: str, method: str,
                             *, actor: Optional[str] = None) -> Dict[str, Any]:
        """Record verified ownership (e.g. Search Console property). Never set from user input alone."""
        org = _require_org(org_id)
        host = normalize_hostname(hostname)
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            cur = conn.execute(
                "UPDATE project_domains SET verification_status = 'VERIFIED', verification_method = ?, verified_at = ? "
                "WHERE org_id = ? AND project_id = ? AND hostname = ?",
                (method[:40], utc_now_iso(), org, project_id, host),
            )
            if cur.rowcount == 0:
                raise ProjectNotFound(host)
            self._event(conn, org, project_id, actor, "domain.verified", {"hostname": host, "method": method})
        return self.get_project(org, project_id)

    # ------------------------------------------------------------------ competitors
    def set_competitors(self, org_id: str, project_id: str, competitors: List[Dict[str, Any]],
                        *, source: str = "USER", actor: Optional[str] = None) -> Dict[str, Any]:
        """Replace the active competitor set. Removed competitors are kept as REMOVED for history."""
        org = _require_org(org_id)
        cleaned: Dict[str, str] = {}
        for item in competitors:
            host = normalize_hostname(str(item.get("domain") or item.get("hostname") or ""))
            cleaned[host] = (str(item.get("name") or "").strip() or host)[:120]
        if len(cleaned) > MAX_COMPETITORS_PER_PROJECT:
            raise RegistryLimit(f"Track up to {MAX_COMPETITORS_PER_PROJECT} competitors per project.")
        with self._lock, self._conn() as conn:
            proj = self._project_row(conn, org, project_id)
            own = {r["hostname"] for r in conn.execute(
                "SELECT hostname FROM project_domains WHERE project_id = ?", (project_id,)).fetchall()}
            clash = sorted(set(cleaned) & (own | {proj["primary_domain"]}))
            if clash:
                raise RegistryConflict(f"{clash[0]} is one of this project's own domains.")
            existing = {r["hostname"]: r for r in conn.execute(
                "SELECT * FROM project_competitors WHERE org_id = ? AND project_id = ?", (org, project_id)).fetchall()}
            now = utc_now_iso()
            for host, name in cleaned.items():
                if host in existing:
                    conn.execute(
                        "UPDATE project_competitors SET name = ?, status = 'ACTIVE' WHERE competitor_id = ?",
                        (name, existing[host]["competitor_id"]),
                    )
                else:
                    conn.execute(
                        "INSERT INTO project_competitors (competitor_id, org_id, project_id, hostname, name, source, "
                        "status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'ACTIVE', ?)",
                        (_new_id("cmp"), org, project_id, host, name, source[:20], now),
                    )
            for host, row in existing.items():
                if host not in cleaned and row["status"] == "ACTIVE":
                    conn.execute("UPDATE project_competitors SET status = 'REMOVED' WHERE competitor_id = ?",
                                 (row["competitor_id"],))
            self._event(conn, org, project_id, actor, "competitors.set", {"competitors": sorted(cleaned)})
        return self.get_project(org, project_id)

    # ------------------------------------------------------------------ markets
    def add_market(self, org_id: str, project_id: str, *, country: str, language: Optional[str] = None,
                   device: str = "desktop", search_engine: str = "google", location_name: str = "",
                   make_default: bool = False, actor: Optional[str] = None) -> Dict[str, Any]:
        org = _require_org(org_id)
        cc, lang, dev, engine = validate_market(country, language, device, search_engine)
        loc = (location_name or "").strip()[:120]
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            count = conn.execute(
                "SELECT COUNT(*) FROM project_markets WHERE org_id = ? AND project_id = ?", (org, project_id)
            ).fetchone()[0]
            if count >= MAX_MARKETS_PER_PROJECT:
                raise RegistryLimit(f"A project can hold {MAX_MARKETS_PER_PROJECT} markets.")
            try:
                market_id = _new_id("mkt")
                conn.execute(
                    "INSERT INTO project_markets (market_id, org_id, project_id, country, language, device, "
                    "search_engine, location_name, is_default, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)",
                    (market_id, org, project_id, cc, lang, dev, engine, loc, utc_now_iso()),
                )
            except sqlite3.IntegrityError as exc:
                raise RegistryConflict("That market is already configured.") from exc
            if make_default:
                conn.execute("UPDATE project_markets SET is_default = 0 WHERE project_id = ?", (project_id,))
                conn.execute("UPDATE project_markets SET is_default = 1 WHERE market_id = ?", (market_id,))
            self._event(conn, org, project_id, actor, "market.added",
                        {"country": cc, "language": lang, "device": dev, "search_engine": engine, "location": loc})
        return self.get_project(org, project_id)

    def set_default_market(self, org_id: str, project_id: str, market_id: str, *, actor: Optional[str] = None) -> Dict[str, Any]:
        org = _require_org(org_id)
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            if not conn.execute("SELECT 1 FROM project_markets WHERE org_id = ? AND project_id = ? AND market_id = ?",
                                (org, project_id, market_id)).fetchone():
                raise ProjectNotFound(market_id)
            conn.execute("UPDATE project_markets SET is_default = 0 WHERE project_id = ?", (project_id,))
            conn.execute("UPDATE project_markets SET is_default = 1 WHERE market_id = ?", (market_id,))
            self._event(conn, org, project_id, actor, "market.default_set", {"market_id": market_id})
        return self.get_project(org, project_id)

    def remove_market(self, org_id: str, project_id: str, market_id: str, *, actor: Optional[str] = None) -> Dict[str, Any]:
        org = _require_org(org_id)
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            row = conn.execute("SELECT is_default FROM project_markets WHERE org_id = ? AND project_id = ? AND market_id = ?",
                               (org, project_id, market_id)).fetchone()
            if row is None:
                raise ProjectNotFound(market_id)
            if row["is_default"]:
                raise RegistryConflict("Choose another default market before removing this one.")
            conn.execute("DELETE FROM project_markets WHERE market_id = ? AND org_id = ?", (market_id, org))
            self._event(conn, org, project_id, actor, "market.removed", {"market_id": market_id})
        return self.get_project(org, project_id)

    # ------------------------------------------------------------------ brand
    def set_brand(self, org_id: str, project_id: str, *, brand_name: str, aliases: Optional[List[str]] = None,
                  description: str = "", industry: str = "", focus_areas: Optional[List[str]] = None,
                  actor: Optional[str] = None) -> Dict[str, Any]:
        org = _require_org(org_id)
        name = (brand_name or "").strip()[:120]
        if not name:
            raise ValueError("Brand name is required.")
        alias_list: List[str] = []
        for a in aliases or []:
            a = str(a).strip()[:120]
            if a and a.lower() != name.lower() and a.lower() not in {x.lower() for x in alias_list}:
                alias_list.append(a)
        if len(alias_list) > MAX_ALIASES:
            raise RegistryLimit(f"Up to {MAX_ALIASES} brand aliases.")
        focus = [str(f).strip()[:60] for f in (focus_areas or []) if str(f).strip()][:12]
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            conn.execute(
                "INSERT INTO project_brand (project_id, org_id, brand_name, aliases, description, industry, focus_areas, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(project_id) DO UPDATE SET "
                "brand_name = excluded.brand_name, aliases = excluded.aliases, description = excluded.description, "
                "industry = excluded.industry, focus_areas = excluded.focus_areas, updated_at = excluded.updated_at",
                (project_id, org, name, json.dumps(alias_list), description.strip()[:1000], industry.strip()[:80],
                 json.dumps(focus), utc_now_iso()),
            )
            self._event(conn, org, project_id, actor, "brand.set", {"brand_name": name, "aliases": alias_list})
        return self.get_project(org, project_id)

    # ------------------------------------------------------------------ data-source properties
    def set_property(self, org_id: str, project_id: str, provider: str, property_id: Optional[str], *,
                     label: str = "", actor: Optional[str] = None) -> Dict[str, Any]:
        """Bind (or with ``property_id=None`` unbind) one provider property to this project."""
        org = _require_org(org_id)
        if provider not in BINDABLE_PROVIDERS:
            raise ValueError(f"Properties cannot be chosen for {provider}.")
        prop = (property_id or "").strip()
        if len(prop) > 300:
            raise ValueError("Property id is too long.")
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            if prop:
                conn.execute(
                    "INSERT INTO project_properties (org_id, project_id, provider, property_id, label, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(org_id, project_id, provider) DO UPDATE SET "
                    "property_id = excluded.property_id, label = excluded.label, updated_at = excluded.updated_at",
                    (org, project_id, provider, prop, (label or prop)[:200], utc_now_iso()),
                )
            else:
                conn.execute("DELETE FROM project_properties WHERE org_id = ? AND project_id = ? AND provider = ?",
                             (org, project_id, provider))
            self._event(conn, org, project_id, actor, "property.set" if prop else "property.cleared",
                        {"provider": provider, "property_id": prop or None})
        return self.get_project(org, project_id)

    # ------------------------------------------------------------------ competitor suggestions
    def reject_suggestion(self, org_id: str, project_id: str, hostname: str, *, actor: Optional[str] = None) -> List[str]:
        org = _require_org(org_id)
        host = normalize_hostname(hostname)
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            conn.execute(
                "INSERT OR IGNORE INTO project_suggestion_rejections (org_id, project_id, hostname, created_at) "
                "VALUES (?, ?, ?, ?)", (org, project_id, host, utc_now_iso()))
            self._event(conn, org, project_id, actor, "competitor_suggestion.rejected", {"hostname": host})
        return self.rejected_suggestions(org, project_id)

    def rejected_suggestions(self, org_id: str, project_id: str) -> List[str]:
        org = _require_org(org_id)
        with self._conn() as conn:
            self._project_row(conn, org, project_id)
            rows = conn.execute("SELECT hostname FROM project_suggestion_rejections WHERE org_id = ? AND project_id = ? "
                                "ORDER BY hostname", (org, project_id)).fetchall()
        return [r["hostname"] for r in rows]

    def all_active_projects(self, limit: int = 200) -> List[Dict[str, Any]]:
        """Active projects across organizations, least recently updated first. Scheduler use only."""
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM projects WHERE status = 'ACTIVE' AND org_id NOT IN ('org_default', 'default') "
                                "ORDER BY updated_at LIMIT ?", (limit,)).fetchall()
            return [self._hydrate(conn, r) for r in rows]

    # ------------------------------------------------------------------ saved keywords
    def add_keywords(self, org_id: str, project_id: str, keywords: List[str], *, country: str,
                     tags: Optional[List[str]] = None, source: str = "manual", track: bool = False,
                     actor: Optional[str] = None) -> List[Dict[str, Any]]:
        org = _require_org(org_id)
        clean_tags = sorted({t.strip()[:40] for t in (tags or []) if t and t.strip()})[:10]
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            existing = conn.execute("SELECT COUNT(*) FROM project_keywords WHERE org_id = ? AND project_id = ?",
                                    (org, project_id)).fetchone()[0]
            if existing + len(keywords) > MAX_PROJECT_KEYWORDS:
                raise RegistryLimit(f"A project can hold up to {MAX_PROJECT_KEYWORDS} saved keywords.")
            now = utc_now_iso()
            for kw in keywords:
                conn.execute(
                    "INSERT INTO project_keywords (org_id, project_id, keyword, country, tags, source, tracked, added_by, "
                    "added_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(org_id, project_id, keyword, country) DO UPDATE "
                    "SET tags = excluded.tags, tracked = MAX(project_keywords.tracked, excluded.tracked)",
                    (org, project_id, kw, country.upper(), json.dumps(clean_tags), source[:20], int(track), actor, now))
            self._event(conn, org, project_id, actor, "keywords.added", {"count": len(keywords), "country": country})
        return self.list_keywords(org, project_id)

    def list_keywords(self, org_id: str, project_id: str, *, tracked_only: bool = False) -> List[Dict[str, Any]]:
        org = _require_org(org_id)
        with self._conn() as conn:
            self._project_row(conn, org, project_id)
            sql = "SELECT * FROM project_keywords WHERE org_id = ? AND project_id = ?"
            if tracked_only:
                sql += " AND tracked = 1"
            rows = conn.execute(sql + " ORDER BY added_at DESC, keyword", (org, project_id)).fetchall()
        return [{"keyword": r["keyword"], "country": r["country"], "tags": json.loads(r["tags"]), "source": r["source"],
                 "tracked": bool(r["tracked"]), "added_at": r["added_at"]} for r in rows]

    def update_keywords(self, org_id: str, project_id: str, keywords: List[Dict[str, str]], *,
                        tracked: Optional[bool] = None, remove: bool = False, actor: Optional[str] = None) -> List[Dict[str, Any]]:
        org = _require_org(org_id)
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            for k in keywords:
                args = (org, project_id, k["keyword"], k["country"].upper())
                if remove:
                    conn.execute("DELETE FROM project_keywords WHERE org_id = ? AND project_id = ? AND keyword = ? "
                                 "AND country = ?", args)
                elif tracked is not None:
                    if tracked:
                        count = conn.execute("SELECT COUNT(*) FROM project_keywords WHERE org_id = ? AND project_id = ? "
                                             "AND tracked = 1", (org, project_id)).fetchone()[0]
                        if count >= MAX_TRACKED_KEYWORDS:
                            raise RegistryLimit(f"Up to {MAX_TRACKED_KEYWORDS} tracked keywords per project.")
                    conn.execute("UPDATE project_keywords SET tracked = ? WHERE org_id = ? AND project_id = ? AND keyword = ? "
                                 "AND country = ?", (int(tracked), *args))
            self._event(conn, org, project_id, actor, "keywords.removed" if remove else "keywords.updated",
                        {"count": len(keywords)})
        return self.list_keywords(org, project_id)

    # ------------------------------------------------------------------ first-party site keys
    def create_site_key(self, org_id: str, project_id: str, *, label: str = "", actor: Optional[str] = None) -> Dict[str, Any]:
        """A public write key for the browser SDK. It only authorises events for this project's domains."""
        org = _require_org(org_id)
        key = "dsk_" + secrets.token_urlsafe(18)
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            active = conn.execute("SELECT COUNT(*) FROM project_site_keys WHERE org_id = ? AND project_id = ? "
                                  "AND revoked_at IS NULL", (org, project_id)).fetchone()[0]
            if active >= MAX_SITE_KEYS:
                raise RegistryLimit(f"Up to {MAX_SITE_KEYS} active site keys per project. Revoke one first.")
            conn.execute("INSERT INTO project_site_keys (site_key, org_id, project_id, label, created_at) "
                         "VALUES (?, ?, ?, ?, ?)", (key, org, project_id, label.strip()[:80], utc_now_iso()))
            self._event(conn, org, project_id, actor, "site_key.created", {"key_suffix": key[-6:]})
        return {"site_key": key, "label": label.strip()[:80]}

    def list_site_keys(self, org_id: str, project_id: str) -> List[Dict[str, Any]]:
        org = _require_org(org_id)
        with self._conn() as conn:
            self._project_row(conn, org, project_id)
            rows = conn.execute("SELECT site_key, label, created_at, revoked_at, last_seen_at FROM project_site_keys "
                                "WHERE org_id = ? AND project_id = ? ORDER BY created_at DESC", (org, project_id)).fetchall()
        return [dict(r) for r in rows]

    def revoke_site_key(self, org_id: str, project_id: str, site_key: str, *, actor: Optional[str] = None) -> None:
        org = _require_org(org_id)
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            cur = conn.execute("UPDATE project_site_keys SET revoked_at = ? WHERE org_id = ? AND project_id = ? "
                               "AND site_key = ? AND revoked_at IS NULL", (utc_now_iso(), org, project_id, site_key))
            if cur.rowcount == 0:
                raise ProjectNotFound("Site key not found.")
            self._event(conn, org, project_id, actor, "site_key.revoked", {"key_suffix": site_key[-6:]})

    def resolve_site_key(self, site_key: str) -> Optional[Dict[str, Any]]:
        """``project`` for an active key of an active project, else None. Records last use (hourly)."""
        if not site_key or not site_key.startswith("dsk_") or len(site_key) > 64:
            return None
        with self._conn() as conn:
            row = conn.execute("SELECT org_id, project_id, last_seen_at FROM project_site_keys WHERE site_key = ? "
                               "AND revoked_at IS NULL", (site_key,)).fetchone()
            if not row:
                return None
            project = conn.execute("SELECT * FROM projects WHERE org_id = ? AND project_id = ? AND status = 'ACTIVE'",
                                   (row["org_id"], row["project_id"])).fetchone()
            if not project:
                return None
            now = utc_now_iso()
            if not row["last_seen_at"] or row["last_seen_at"][:13] != now[:13]:
                conn.execute("UPDATE project_site_keys SET last_seen_at = ? WHERE site_key = ?", (now, site_key))
            return self._hydrate(conn, project)

    # ------------------------------------------------------------------ dashboard layout
    def get_layout(self, org_id: str, project_id: str, user_id: str) -> Optional[List[Dict[str, Any]]]:
        org = _require_org(org_id)
        with self._conn() as conn:
            self._project_row(conn, org, project_id)
            row = conn.execute(
                "SELECT layout FROM dashboard_layouts WHERE org_id = ? AND project_id = ? AND user_id = ?",
                (org, project_id, user_id),
            ).fetchone()
        return json.loads(row["layout"]) if row else None

    def save_layout(self, org_id: str, project_id: str, user_id: str, layout: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        org = _require_org(org_id)
        with self._lock, self._conn() as conn:
            self._project_row(conn, org, project_id)
            conn.execute(
                "INSERT INTO dashboard_layouts (org_id, project_id, user_id, layout, updated_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(org_id, project_id, user_id) DO UPDATE SET layout = excluded.layout, updated_at = excluded.updated_at",
                (org, project_id, user_id, json.dumps(layout), utc_now_iso()),
            )
        return layout


_registry: Optional[ProjectRegistry] = None
_registry_lock = threading.Lock()


def get_registry() -> ProjectRegistry:
    global _registry
    with _registry_lock:
        wanted = os.getenv("WORKSPACE_REGISTRY_DB") or data_path("dristik_projects.db")
        if _registry is None or _registry.db_path != wanted:
            _registry = ProjectRegistry(wanted)
        return _registry
